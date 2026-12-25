"""Staff computations of the rule commander (2026-12-17). Generic: no country, province or save
constant appears here.

Inputs are the capture document as the deciders see it (decide_v0.load_input: "world", "_ext" =
commander_ext, "meta"), the order-of-battle view (plan_orders.view) and the static map table
(map_geometry). A `world` adapter answers what the capture does not hold (who controls a province
deep in enemy land, how many divisions an enemy has); doctrine.py and the language model read the
numbers produced here.

Calibrations (records/claude_c13):
  * DEEP_TARGET_DEPTH: the user's two demonstrations (27 and 26 days) aimed the main thrust at a
    point past the enemy capital, 2.33 times the distance front -> capital from the front centre
    (1.33 times past the capital), straight on; an exclave army aimed at the same depth.
  * execution mode by force ratio: the user's rule (2026-12-16) "clearly stronger -> execute the
    plan and push the whole line; about equal or weaker -> no general offensive".
"""
from __future__ import annotations

import math
from collections import Counter

import commander_view as cv
import map_geometry as mg

DEEP_TARGET_DEPTH = 1.33          # past the capital, in units of the distance front centre -> capital
ARMY_MAX = 24                     # divisions one general commands at full effect
GROUP_MAX = 5                     # armies one field marshal commands
DEFENSE_MARGIN_PER = 4            # one extra division per this many defended border provinces
CAREFUL_MAX_FORT = 5              # the game's PLAN_EXECUTE_CAREFUL_MAX_FORT and its AI's ...
FORTIFIED_SHARE = 0.5             # ... FORTIFIED_RATIO_TO_CONSIDER_A_FRONT_FORTIFIED
RUSH_RATIO = 1.5                  # force ratio from which plans run in rush mode (the user's 26-day
                                  # demo ran rush at 104 against 64 divisions, value ratio 1.65)
                                  # ... below: careful, the attacks are ours to concentrate (focus.py). In balanced
                                  # mode the plans of Japan in China (ratio 1.4) attacked by themselves in 54 places
                                  # with 1.5 divisions each: 843 division days for 4 provinces
WEAKER_RATIO = 0.8           # with less than this part of his strength we are the weaker side
FAR_WEAKER_RATIO = 0.5       # ... and with less than this no attack on defended ground pays: Poland against Germany (0.39),
                             # 28 days: at 3 to 6 against one our divisions took 0.8 a day each and lost 2.7, one against
                             # one 0.8 and 15; all attacks took 194 points and cost 2053, the whole defence cost 2440
OFFENSIVE_MIN_RATIO = 1.15        # about equal or weaker: no general offensive (the user's rule)

# Rough offensive value of a line battalion (infantry = 1). Vanilla AI force concentration weighs
# breakthrough, attack and armour high (defines AIFC_UNIT_SCORE_*); the capture gives battalion
# types only, so the weights are per type.
BATTALION_VALUE = {
    "infantry": 1.0, "mountaineers": 1.1, "marine": 1.1, "paratrooper": 1.0, "cavalry": 0.9,
    "camelry": 0.8, "motorized": 1.3, "mechanized": 1.7, "amphibious_mechanized": 1.6,
    "light_armor": 3.0, "medium_armor": 4.0, "heavy_armor": 5.0, "modern_armor": 5.5,
    "super_heavy_armor": 6.0, "amphibious_armor": 3.0, "artillery_brigade": 1.2,
    "anti_tank_brigade": 1.0, "anti_air_brigade": 0.6, "rocket_artillery_brigade": 1.3,
    "motorized_rocket_brigade": 1.5, "militia": 0.6, "irregular_infantry": 0.6,
}
HP_PER_BATTALION = 25.0           # an enemy division seen only by its hit points
SAMPLE_MIN = 3                    # enemy divisions seen from which the others of that army are judged


def unit_value(u: dict) -> float:
    """Offensive value of one of our divisions: battalion weights x strength x organisation."""
    bats = (u.get("template") or {}).get("battalions") or []
    base = sum(BATTALION_VALUE.get(b.get("type"), 1.0) * (b.get("count") or 1) for b in bats)
    if not base:
        base = ((u.get("strength") or {}).get("current") or 0) / HP_PER_BATTALION
    st = u.get("strength") or {}
    ratio = (st.get("current") / st["max"]) if st.get("max") else (st.get("equipment_ratio") or 1.0)
    org = u.get("organization") or 0
    return base * max(0.2, min(1.0, ratio)) * (0.5 + 0.5 * min(1.0, org / 60.0))


def is_armor(u: dict) -> bool:
    return cv.unit_kind(u) == "armor"


# ------------------------------------------------------------------ geography
def own_region(doc: dict, pid) -> int | None:
    reg = ((doc.get("_ext") or {}).get("topology") or {}).get("region_of_province") or {}
    r = reg.get(str(pid), reg.get(pid))
    return int(r) if r is not None else None


def sections(doc: dict) -> list[dict]:
    """Border sections of our land: one per (country, land region). role "offensive" (an enemy
    at war) or "home_defense" (a likely enemy, or an enemy that is not a primary target, on the
    home region). Neutral borders are left out (no garrison needed)."""
    out = []
    foreign = {b["province_id"] for b in (doc.get("_ext") or {}).get("own_border") or [] if b.get("friendly_controller")}
    for s in cv.border_sections(doc):
        if s["role"] == "neutral_no_garrison_needed":
            continue
        provs = [p["prov"] for p in s["provinces"]]
        tag = str(s["enemy"]).split("(")[0]
        row = {"key": f"{tag}/{s['region']}", "enemy": tag, "region": s["region"], "role": s["role"],
               "provinces": provs, "divisions_now": s["divisions"], "at_war": "(" not in str(s["enemy"])}
        row["own"] = sum(1 for p in provs if p not in foreign)
        row["centre"] = mg.centre(provs)
        row["axis"] = _axis(provs)
        out.append(row)
    return out


def fronts(doc: dict) -> list[dict]:
    """The sections an army can have a front on: those with ground of our own in them. A border that runs on
    an ally's or a subject's ground from end to end has none (the game refuses it: Japan facing Xinjiang from
    Mengjiang, 2026-12-24); the divisions there belong to the nearest front and may still attack from where
    they stand. With no ground of our own at any enemy (a force sent abroad): all sections."""
    rows = sections(doc)
    return [s for s in rows if s.get("own", 1)] or rows


def _axis(provs: list[int]) -> tuple[float, float]:
    """Principal direction of a border section (unit vector), to order divisions along it."""
    pts = [p for p in (mg.xy(x) for x in provs) if p]
    if len(pts) < 2:
        return (1.0, 0.0)
    mx = sum(p[0] for p in pts) / len(pts)
    my = sum(p[1] for p in pts) / len(pts)
    sxx = sum((p[0] - mx) ** 2 for p in pts)
    syy = sum((p[1] - my) ** 2 for p in pts)
    sxy = sum((p[0] - mx) * (p[1] - my) for p in pts)
    ang = 0.5 * math.atan2(2 * sxy, sxx - syy)
    return (math.cos(ang), math.sin(ang))


def position_on(sec: dict, pid) -> float:
    p = mg.xy(pid)
    c = sec.get("centre")
    if not p or not c:
        return 0.0
    ax = sec["axis"]
    return (p[0] - c[0]) * ax[0] + (p[1] - c[1]) * ax[1]


def distance_to(sec: dict, pid) -> float:
    p = mg.xy(pid)
    if not p:
        return 1e9
    best = 1e9
    for q in sec["provinces"]:
        qq = mg.xy(q)
        if qq:
            best = min(best, math.hypot(p[0] - qq[0], p[1] - qq[1]))
    return best


# ------------------------------------------------------------------ forces
def own_divisions(doc: dict) -> dict[int, dict]:
    return {u["unit_id"]: u for u in (doc.get("world") or {}).get("own_units", [])}


def free_division_ids(doc: dict, pview: dict) -> list[int]:
    free = pview.get("divisions_not_in_any_army")
    if free is None:
        free = [u["unit_id"] for u in (doc.get("world") or {}).get("own_units", [])
                if (u.get("formation") or {}).get("army_id") is None]
    return list(free)


def defense_need(sec: dict, min_per_province: int | None = None) -> int:
    k = cv.DEFENSE_MIN if min_per_province is None else min_per_province
    n = len(sec["provinces"])
    return k * n + math.ceil(n / DEFENSE_MARGIN_PER)


def assign_to_sections(doc: dict, unit_ids: list[int], secs: list[dict]) -> dict[str, list[int]]:
    """Every division to the border section it stands closest to, on its own land region when
    that region has a section (an exclave keeps its own troops); defended sections get exactly
    their need: the divisions standing on the border or nearest to it stay, armour and the ones
    further back go to the attack. (Until 2026-12-22 the weakest stayed: at the 1939 start that
    sent 17 divisions standing on the French border to Poland and brought 17 others from the
    interior to replace them; the player kept those on the border.)"""
    units = own_divisions(doc)
    out: dict[str, list[int]] = {s["key"]: [] for s in secs}
    if not secs:
        return out
    by_region: dict = {}
    for s in secs:
        by_region.setdefault(s["region"], []).append(s)
    offensive = [s for s in secs if s["role"] == "offensive"]
    for uid in unit_ids:
        u = units.get(uid) or {}
        pid = u.get("province_id")
        route = (u.get("order") or {}).get("path_province_ids") or []
        where = route[-1] if route else pid
        cands = by_region.get(own_region(doc, where)) or secs
        best = min(cands, key=lambda s: distance_to(s, where))
        out[best["key"]].append(uid)
    # defended sections: exactly their need
    main_off = max(offensive, key=lambda s: len(s["provinces"]), default=None)
    for s in secs:
        if s["role"] != "home_defense":
            continue
        need = defense_need(s)
        mine = sorted(out[s["key"]], key=lambda i: (is_armor(units.get(i) or {}),
                                                    round(distance_to(s, (units.get(i) or {}).get("province_id")) / 5.0),
                                                    unit_value(units.get(i) or {})))
        if len(mine) > need and main_off is not None:
            keep, spare = mine[:need], mine[need:]
            out[s["key"]] = keep
            out[main_off["key"]].extend(spare)
        elif len(mine) < need:
            short = need - len(mine)
            donors = [(distance_to(s, (units.get(i) or {}).get("province_id")), unit_value(units.get(i) or {}), i, k)
                      for k, ids in out.items() if k != s["key"] and _role(secs, k) == "offensive"
                      for i in ids]
            donors.sort()
            for _, _, i, k in donors[:short]:
                out[k].remove(i)
                out[s["key"]].append(i)
    return out


def _role(secs, key):
    return next((s["role"] for s in secs if s["key"] == key), None)


def split_into_armies(doc: dict, sec: dict, unit_ids: list[int]) -> list[list[int]]:
    """Contiguous stretches of the section, at most ARMY_MAX divisions each, sizes balanced:
    an army built from neighbours starts fighting days earlier than one gathered from all over
    (exams 5, 6, 10)."""
    if not unit_ids:
        return []
    units = own_divisions(doc)
    order = sorted(unit_ids, key=lambda i: position_on(sec, (units.get(i) or {}).get("province_id")))
    n = math.ceil(len(order) / ARMY_MAX)
    size = math.ceil(len(order) / n)
    return [order[k:k + size] for k in range(0, len(order), size)]


# ------------------------------------------------------------------ leaders
def leader_scores(doc: dict) -> dict[int, dict]:
    out = {}
    for l in (doc.get("world") or {}).get("leaders", []):
        a, d, p, g, s = (l.get(k) or 0 for k in ("attack", "defense", "planning", "logistics", "skill"))
        traits = set(l.get("traits") or [])
        out[l["leader_id"]] = {
            "attack": 2 * a + 1.5 * p + g + 0.5 * d + s,
            "defense": 2 * d + p + g + s,
            # a field marshal passes half of his skills to every army; "brilliant_strategist"
            # opens the aggressive_assaulter trait
            "marshal": a + d + p + g + 2 * s + (2 if "brilliant_strategist" in traits else 0),
            "armor": bool(traits & {"armor_officer", "panzer_leader", "panzer_expert"}),
            "name": l.get("name")}
    return out


# ------------------------------------------------------------------ enemy and targets
def key_targets(doc: dict, tag: str) -> list[dict]:
    return [k for k in (((doc.get("_ext") or {}).get("topology") or {}).get("key_targets") or [])
            if k.get("owner") == tag]


def capital_proxy(doc: dict, tag: str, world=None) -> int | None:
    """The enemy's capital, else its most valuable province (most victory points)."""
    if world is not None:
        try:
            cap = world.capital(tag)
            if cap:
                return cap
        except Exception:
            pass
    kt = key_targets(doc, tag)
    if not kt:
        return None
    best = max(kt, key=lambda k: (k["victory_points"], -k.get("hops_from_our_land", 99)))
    return best["province_id"]


def deep_point(front_provs: list[int], capital: int, depth: float = DEEP_TARGET_DEPTH):
    c = mg.centre(front_provs)
    k = mg.xy(capital)
    if not c or not k:
        return None
    return (k[0] + (k[0] - c[0]) * depth, k[1] + (k[1] - c[1]) * depth)


def nearest_enemy_province(point, is_enemy, limit: int = 400) -> int | None:
    """The land province of the enemy closest to a map point (candidates by distance)."""
    if point is None:
        return None
    rows = []
    for pid_s, row in mg.table().items():
        if row[3] != "land":
            continue
        rows.append(((row[0] - point[0]) ** 2 + (row[1] - point[1]) ** 2, int(pid_s)))
    rows.sort()
    for _, pid in rows[:limit]:
        if is_enemy(pid):
            return pid
    return None


def deep_target(doc: dict, front_provs: list[int], tag: str, world) -> dict | None:
    cap = capital_proxy(doc, tag, world)
    if cap is None:
        return None
    pt = deep_point(front_provs, cap)
    tgt = nearest_enemy_province(pt, lambda p: world.controller_tag(p) == tag)
    if tgt is None:
        return None
    return {"target": tgt, "capital": cap, "point": [round(pt[0], 1), round(pt[1], 1)],
            "depth": DEEP_TARGET_DEPTH}


# ------------------------------------------------------------------ force ratio
def enemy_ground(doc: dict) -> dict[int, str | None]:
    """Enemy provinces next to ground we hold -> the country that controls them."""
    return {e["province_id"]: (e.get("controller") or {}).get("tag") for e in (doc.get("_ext") or {}).get("enemy_border") or []}


def enemy_sample(doc: dict, tag: str, world=None) -> list[tuple[float, float]]:
    """(hit points, organisation) of the divisions a player sees on the ground of `tag`: those standing next to
    ground we hold, his allies' too, both bars of their counters (read live), and his own fighting us elsewhere."""
    ground = enemy_ground(doc)
    border = {p for p, t in ground.items() if t == tag}
    rows: list[tuple[float, float]] = []
    reader = getattr(world, "bars_in", None)
    if reader and border:
        try:
            rows = [r for v in reader(tag, border).values() for r in v]
        except Exception:  # noqa: BLE001 - those in our battles are known anyway
            rows = []
    at = set(ground) if rows else set()
    return rows + [((u.get("strength") or {}).get("current") or 0, u.get("organization") or 0)
                   for u in (doc.get("world") or {}).get("visible_units", [])
                   if (u.get("owner") or {}).get("tag") == tag and u.get("province_id") not in at]


def guests(doc: dict, tag: str, world=None) -> int:
    """Divisions of his allies next to us on the ground of `tag`: they hold each other's land (LiveWorld.bars_in)."""
    border, reader = [p for p, t in enemy_ground(doc).items() if t == tag], getattr(world, "owners_in", None)
    try:
        return sum(n for owners in reader(border).values() for t, n in owners.items() if t != tag) if reader and border else 0
    except Exception:  # noqa: BLE001 - his own army is known anyway
        return 0


def force_ratio(doc: dict, tag: str, our_ids: list[int], world=None) -> dict:
    """Our divisions facing `tag` against the enemy's. Enemy strength: its whole army if the
    world adapter can count it (what a player reads in the country view), with his allies' divisions on
    his ground, else the divisions seen near our border. The divisions not seen are taken for as strong as those seen, but rested.
    (Until 2026-12-24 for as strong as ours: an army of half the strength per division looked equal
    to ours, and no offensive began.)"""
    units = own_divisions(doc)
    ours = [units[i] for i in our_ids if i in units]
    our_val = sum(unit_value(u) for u in ours)
    seen = enemy_sample(doc, tag, world)
    seen_val = sum(hp / HP_PER_BATTALION * (0.5 + 0.5 * min(1.0, org / 60.0)) for hp, org in seen)
    row = {"enemy": tag, "our_divisions": len(ours), "our_value": round(our_val, 1),
           "enemy_seen": len(seen)}
    enemy_n = None
    if world is not None:
        try:
            enemy_n = world.division_count(tag)
            enemy_n = None if enemy_n is None else enemy_n + guests(doc, tag, world)
        except Exception:
            enemy_n = None
    if enemy_n and enemy_n > 0:
        if len(seen) >= SAMPLE_MIN:
            each = sum(hp for hp, _ in seen) / len(seen) / HP_PER_BATTALION
        else:  # nobody seen yet: as an average of ours (infantry-like)
            each = min((our_val / len(ours)) if ours else 9.0, 9.0)
        unseen = max(0, enemy_n - len(seen))
        row.update(enemy_divisions=enemy_n, enemy_value=round(seen_val + unseen * each, 1),
                   source="enemy army count + divisions seen")
    elif seen:
        row.update(enemy_divisions=len(seen), enemy_value=round(seen_val, 1),
                   source="divisions seen only (lower bound)")
    else:
        row.update(enemy_divisions=None, enemy_value=None, source="unknown")
    if row.get("enemy_value"):
        row["ratio"] = round(our_val / row["enemy_value"], 2)
    return row


def fortified(forts) -> bool:
    """Is a line with forts of these levels fortified as a whole? Careful plans leave the strong forts alone."""
    return bool(forts) and sum(1 for x in forts if x >= CAREFUL_MAX_FORT) >= FORTIFIED_SHARE * len(forts)


def far_outnumbered(ratios: dict) -> list[str]:
    """The same with FAR_WEAKER_RATIO: only empty ground and cut-off divisions are attacked."""
    return outnumbered(ratios, FAR_WEAKER_RATIO)


def outnumbered(ratios: dict, limit: float = WEAKER_RATIO) -> list[str]:
    """The enemies that are stronger than we are, when all of ours are clearly weaker than all of them (`ratios`: enemy ->
    force_ratio's row). Against them divisions are not spent on attacks that wear out both sides alike (focus.py, home.py).
    One front alone says nothing: Japan had 4 divisions against 7 to 11 of Guangxi (0.5 to 0.8) and took most of it."""
    rows = {e: r for e, r in ratios.items() if (r or {}).get("ratio") is not None}
    ours, his = (sum(r[k] for r in rows.values()) for k in ("our_value", "enemy_value"))
    return sorted(e for e, r in rows.items() if r["ratio"] < 1.0) if his and ours / his < limit else []


def execution_mode(ratio: float | None, forts=()) -> str:
    """How the plans attack. `forts`: the levels of those in the enemy's provinces on this front; against a
    fortified line no lead in numbers is enough to rush (the seven provinces of France next to Germany have level 10)."""
    if fortified(forts):
        return "careful"
    if ratio is None:
        return "balanced"
    return "rush" if ratio >= RUSH_RATIO else "careful"


# ------------------------------------------------------------------ air
FIGHTERS = {"fighter", "heavy_fighter", "cv_fighter"}
GROUND_ATTACK = {"cas", "tac_bomber", "cv_cas"}


def air_split(wings: list[dict]) -> dict[str, list[int]]:
    out = {"air_superiority": [], "cas": []}
    for w in wings:
        if not w.get("can_support_army"):
            continue
        if w.get("type") in FIGHTERS:
            out["air_superiority"].append(w["wing_id"])
        elif w.get("type") in GROUND_ATTACK:
            out["cas"].append(w["wing_id"])
    return out


# ------------------------------------------------------------------ traits (fixed priority)
# Each costs 15 command power (0.4 a day come in), so only traits that do something for the role
# (common/unit_leader/00_traits.txt). Left out for the attack: planning (our plans are executed at once),
# fortress_buster (forts only), combined_arms_expert (defence of motorised battalions).
# Attack: organisation kept on the march, supply, breakthrough, recovery, reserves joining the battle.
TRAITS_MARSHAL_ATTACK = ["offensive_doctrine", "logistics_wizard", "aggressive_assaulter", "inspirational_leader",
                         "organisational_leader"]
TRAITS_MARSHAL_DEFENSE = ["defensive_doctrine", "unyielding_defender", "inspirational_leader",
                          "logistics_wizard", "organisational_leader", "thorough_planner", "expert_delegator"]
# expert_improviser: a tenth faster on every terrain; infantry_expert: a tenth more infantry attack
TRAITS_GENERAL_ARMOR = ["expert_improviser", "infantry_expert", "panzer_expert"]
TRAITS_GENERAL_INFANTRY = ["infantry_expert", "expert_improviser"]
TRAITS_GENERAL_DEFENSE = ["infantry_expert", "ambusher", "adaptable", "camouflage_expert", "scavenger"]


def trait_priority(rank: str, role: str, armor_share: float) -> list[str]:
    if rank == "field_marshal":
        return TRAITS_MARSHAL_ATTACK if role == "offensive" else TRAITS_MARSHAL_DEFENSE
    if role != "offensive":
        return TRAITS_GENERAL_DEFENSE
    return TRAITS_GENERAL_ARMOR if armor_share >= 0.25 else TRAITS_GENERAL_INFANTRY


# ------------------------------------------------------------------ surrender and remaining targets
def surrender(doc: dict, tag: str) -> dict:
    return ((doc.get("_ext") or {}).get("surrender") or {}).get(tag) or {}


def best_remaining_targets(doc: dict, tag: str, front_provs: list[int], n: int = 5) -> list[dict]:
    """Victory-point provinces of `tag` still held by it, ranked by surrender gain per distance
    from this front (vanilla force concentration: value / path cost)."""
    c = mg.centre(front_provs)
    rows = []
    for k in key_targets(doc, tag):
        p = mg.xy(k["province_id"])
        d = math.hypot(p[0] - c[0], p[1] - c[1]) if (p and c) else 50.0
        gain = k.get("surrender_gain_pct") or k["victory_points"]
        rows.append(dict(k, distance=round(d, 1), score=round(gain / (1.0 + d / 20.0), 3)))
    rows.sort(key=lambda r: -r["score"])
    return rows[:n]


def armor_share(doc: dict, unit_ids: list[int]) -> float:
    units = own_divisions(doc)
    rows = [units[i] for i in unit_ids if i in units]
    return sum(1 for u in rows if is_armor(u)) / len(rows) if rows else 0.0


def kinds(doc: dict, unit_ids: list[int]) -> dict:
    units = own_divisions(doc)
    return dict(Counter(cv.unit_kind(units[i]) for i in unit_ids if i in units))
