"""Doctrine of the rule commander (2026-12-17): the routine decisions as fixed, generic rules on
the staff's numbers (staff.py), at the level of battle plans.

No per-division micro orders except retaking lost home provinces: manual orders cost the planning
bonus, and the per-division rule staff of v0-v3 took 62 days. What the user's 26-27 day games and
the 40-day "user opening, then hands off" replay showed (records/claude_c12, c13):
  * one army group per enemy front, one front along the whole border on our own soil, one deep
    arrow past the enemy capital; an exclave army aims at the same point (pincer);
  * defended borders (likely enemies) held by their own army group with a front, never executed;
  * plans executed at once when clearly stronger, in rush mode;
  * all usable air wings on one army of the main effort, fighters on air superiority, bombers on
    close air support; leaders get traits by a fixed priority; then leave the plans alone.

decide(...) returns plan orders in the plan_orders format. Orders may name formations created
earlier in the same beat: "ref" on create_army / create_army_group, "@ref" in army_id / army_ids
(resolved by plan_orders.resolve_refs while the beat is carried out).
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path

import commander_view as cv
import map_geometry as mg
import plan_orders as po
import reserve
import staff

HERE = Path(__file__).resolve().parent
STATE_FILE = HERE / "tables" / "rules_state.json"

NEW_ARMY_MIN = 4             # free divisions that form a new army of their own
STALL_DAYS = 10              # an arrow without progress this long gets another target (vanilla
                             # force concentration drops a target after ~45 days; ours are deep)
RETARGET_COOLDOWN_H = 72     # no second change of target for the same formation within this
ASSAULT_DIVISIONS = 6        # divisions sent to retake one lost home province
CAMPAIGN_STALL_DAYS = 5      # the war against a country counts as stalled when its surrender
CAMPAIGN_STALL_GAIN = 2.0    # progress rose less than this many points over that many days (rules
                             # run 1, 2026-12-17: redrawing a deep arrow after 10 days without line
                             # progress, while the campaign was moving, turned it into a frontal
                             # attack on the capital and the run stalled; the arrows are now kept)
OPENING_GRACE_DAYS = 10      # no stall is declared in the first days of a war: the opening
                             # offensive needs about a week to break through (rules run 2: the
                             # first 5 days of the war gave 0.5 points and a stall was declared)
MAX_LINES = 3                # arrows per formation at most
MOPUP_COOLDOWN_H = 96        # one added arrow per formation at most this often
LOW_SUPPLY = 0.8             # divisions below this get supply by truck (the vanilla AI's own
                             # threshold, NAI.DIVISION_SUPPLY_RATIO_TO_MOTORIZE)


# ------------------------------------------------------------------ state
def game_time(doc: dict) -> datetime | None:
    """The game counts the hours of a day 1 to 24. (Taken for no time at all, the beats at 24h found every
    cooldown expired: the commander was asked the same question again, hybrid run 2, 2026-12-22.)"""
    gt = (doc.get("meta") or {}).get("game_time") or {}
    try:
        return datetime(gt["year"], gt["month"], gt["day"]) + timedelta(hours=gt.get("hour") or 0)
    except (KeyError, TypeError, ValueError):
        return None


def load_state(doc: dict) -> dict:
    """What the commander remembers of this run. An earlier date, another country or another campaign than
    last time is a new run (a later save of another war would inherit leaders and targets of the last one)."""
    now = game_time(doc)
    campaign = [((doc.get("meta") or {}).get("player_country") or {}).get("tag"), cv.SCENARIO.get("name")]
    try:
        st = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        last = datetime.fromisoformat(st["last"])
        start = datetime.fromisoformat(st["start"]) if st.get("start") else None
        # an earlier save, or the start save again (reloaded on the very date a broken run began
        # and stopped, 2026-12-18: that run's records leaked into the next one)
        if now is not None and (now < last or (start is not None and now <= start)):
            raise ValueError("an earlier save was loaded: new run")
        if (st.get("campaign") or campaign) != campaign:
            raise ValueError("another country or campaign: new run")
    except (OSError, ValueError, KeyError, TypeError):
        st = {"start": now.isoformat() if now else None, "by_leader": {}, "targets": {}, "events": [],
              "new_run": True}
    st["last"] = now.isoformat() if now else st.get("last")
    st["campaign"] = campaign
    return st


def save_state(st: dict) -> None:
    st.pop("new_run", None)
    st["events"] = st.get("events", [])[-60:]
    STATE_FILE.write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")


def _hours_between(a: str | None, b: datetime | None) -> float:
    if not a or b is None:
        return 1e9
    try:
        return (b - datetime.fromisoformat(a)).total_seconds() / 3600
    except ValueError:
        return 1e9


# ------------------------------------------------------------------ formations
def guard_army(doc: dict, state: dict) -> int | None:
    """The army that guards home provinces (home.py): the one nobody but guards belongs to. It has no
    front and no plan: a plan would take its divisions along."""
    members = set((state.get("guards") or {}).get("members") or [])
    if not members:
        return None
    count: dict[int, list[int]] = {}
    for u in (doc.get("world") or {}).get("own_units", []):
        a = (u.get("formation") or {}).get("army_id")
        if a is not None:
            row = count.setdefault(a, [0, 0])
            row[0] += 1
            row[1] += u["unit_id"] in members
    return max((a for a, (n, k) in count.items() if n == k), key=lambda a: (count[a][0], -a), default=None)


def formation_table(doc: dict, pview: dict, state: dict) -> dict[int, dict]:
    """Armies and army groups with their role (offensive / defensive / guard) and enemy. Role and
    enemy come from what the commander set up (by leader), else from the remembered front, else from
    where the divisions stand."""
    try:
        remembered = json.loads(po.FRONTS_FILE.read_text(encoding="utf-8")).get("armies", {})
    except (OSError, ValueError, AttributeError):
        remembered = {}
    secs = staff.fronts(doc)
    units = staff.own_divisions(doc)
    attacked = {s["enemy"] for s in secs if s["role"] == "offensive"} & set(attack_targets(doc))
    guards = guard_army(doc, state)
    out = {}

    def nearest(ids, among):
        """The section most of these divisions stand closest to."""
        near = {}
        for i in ids:
            pid = (units.get(i) or {}).get("province_id")
            s_ = min(among, key=lambda s: staff.distance_to(s, pid), default=None) if pid is not None else None
            if s_:
                near[s_["key"]] = near.get(s_["key"], 0) + 1
        return next(s for s in secs if s["key"] == max(near, key=near.get)) if near else None

    groups = {g["army_group_id"]: g for g in pview.get("army_groups", [])}
    for f in list(pview.get("armies", [])) + list(groups.values()):
        fid = f["army_id"]
        is_group = bool(f.get("is_army_group"))
        info = state.get("by_leader", {}).get(str(f.get("leader_id"))) or {}
        enemy = info.get("enemy") or (remembered.get(str(fid)) or {}).get("enemy")
        role = info.get("role")
        if is_group:
            ids = [u for a in pview.get("armies", []) if a["army_id"] in (f.get("army_ids") or [])
                   for u in _army_units(doc, a["army_id"])]
        else:
            ids = _army_units(doc, fid)
        if fid == guards and not is_group:
            role, enemy = "guard", None
        elif role is None or enemy is None:
            s_ = nearest(ids, secs)  # where its divisions stand
            if s_:
                role = role or ("offensive" if s_["role"] == "offensive" else "defensive")
                enemy = enemy or s_["enemy"]
        if role == "offensive" and enemy not in attacked and attacked:
            # he gave up, or our border with him is gone: the army turns to the enemy nearest to it
            enemy = (nearest(ids, [s for s in secs if s["role"] == "offensive" and s["enemy"] in attacked]) or {}).get("enemy")
            if info.get("enemy") and enemy:
                info["enemy"] = enemy  # and stays with him
        out[fid] = {"id": fid, "is_group": is_group, "name": f.get("name"), "leader_id": f.get("leader_id"),
                    "leader_rank": f.get("leader_rank"), "role": role or "offensive", "enemy": enemy,
                    "unit_ids": ids, "fronts": f.get("fronts") or [], "execution_type": f.get("execution_type"),
                    "army_group_id": f.get("army_group_id"), "army_ids": f.get("army_ids") or []}
    return out


def defensive_units(doc: dict, pview: dict, state: dict) -> set[int]:
    """Divisions of the armies that hold a defended border (never sent into an attack). On the beat
    that builds the first armies the order of battle does not show them yet: the opening left the
    list in the state."""
    table = formation_table(doc, pview, state)
    if not table:
        return set(state.get("defense_units") or [])
    return {u for f in table.values() if f["role"] != "offensive" for u in f["unit_ids"]}


def no_attack_from(doc: dict, world, enemy: str) -> set[int]:
    """Provinces next to the enemy where our divisions may stand but cannot attack it from: ground
    of a country that is not at war with it (military access, a subject that stayed out). The game
    sends a division ordered to attack from there round through our own ground (rules run 4, first
    beat: 9 of 27 attack orders made detours of up to five provinces). Offline such a country
    counts as not at war."""
    return {b["province_id"] for b in (doc.get("_ext") or {}).get("own_border") or []
            if b.get("friendly_controller")
            and not (hasattr(world, "at_war") and world.at_war(b["friendly_controller"], enemy))}


def _army_units(doc: dict, army_id: int) -> list[int]:
    return [u["unit_id"] for u in (doc.get("world") or {}).get("own_units", [])
            if (u.get("formation") or {}).get("army_id") == army_id]


def attack_targets(doc: dict) -> list[str]:
    """Enemies at war that we border, primary targets of the scenario first."""
    ext = doc.get("_ext") or {}
    at_war = sorted({(e.get("controller") or {}).get("tag") for e in ext.get("enemy_border", [])} - {None})
    prim = [t for t in sorted(cv.PRIMARY_TARGETS) if t in at_war]
    return prim + [t for t in at_war if t not in prim]


def _forts(doc: dict, enemy: str) -> list[int]:
    """The levels of the forts in this enemy's provinces next to ours, 0 where there is none."""
    return [e.get("fort_level") or 0 for e in (doc.get("_ext") or {}).get("enemy_border", [])
            if (e.get("controller") or {}).get("tag") == enemy]


def _has_front(f: dict) -> bool:
    return any(x.get("front_provinces") for x in f.get("fronts") or [])


def plan_holder(f: dict, table: dict) -> bool:
    """Does this formation carry a plan of its own (and so needs a front, an arrow, execution)?
    A group does when it has a front, or when none of its armies has one (the group plan is the
    default); an army does when it has its own front (an exclave army), or when its group does
    not carry the plan. The guards of home provinces have none."""
    if f["role"] == "guard":
        return False
    if f["is_group"]:
        if _has_front(f):
            return True
        members = [table[i] for i in f.get("army_ids") or [] if i in table]
        return bool(members) and not any(_has_front(m) for m in members)
    if _has_front(f):
        return True
    g = table.get(f.get("army_group_id"))
    return g is None or not plan_holder(g, table)


# ------------------------------------------------------------------ opening
def opening(doc: dict, pview: dict, world, state: dict, notes: list) -> list[dict]:
    """Order of battle from scratch: every division to the border section it stands at, armies
    of neighbours, army groups under field marshals, fronts, deep arrows, execution, air."""
    secs = staff.fronts(doc)
    free = staff.free_division_ids(doc, pview)
    if not secs or not free:
        return []
    asg = staff.assign_to_sections(doc, free, secs)
    for m in reserve.spread(doc, asg, world):
        notes.append({"reserve": m})
    units = staff.own_divisions(doc)
    targets = attack_targets(doc)
    # armies per section
    armies = []  # {"ref", "units", "section", "role", "enemy"}
    for s in sorted(secs, key=lambda s: (s["role"] != "offensive", -len(asg.get(s["key"], [])))):
        ids = asg.get(s["key"]) or []
        if not ids:
            continue
        if s["role"] == "offensive" and s["enemy"] in targets:
            chunks = staff.split_into_armies(doc, s, ids)
            role = "offensive"
        else:
            chunks = staff.split_into_armies(doc, s, ids)
            role = "defensive"
        for c in chunks:
            armies.append({"ref": f"A{len(armies) + 1}", "units": c, "section": s["key"], "role": role,
                           "enemy": s["enemy"], "region": s["region"]})
    state["defense_units"] = sorted(u for a in armies if a["role"] != "offensive" for u in a["units"])
    # army groups: per enemy; the attack's main section first, exclaves join while there is room
    groups = []
    main_of = {}
    for enemy in dict.fromkeys(a["enemy"] for a in armies):
        mine = [a for a in armies if a["enemy"] == enemy]
        role = mine[0]["role"]
        main_sec = main_of[enemy] = max((s for s in secs if s["enemy"] == enemy), key=lambda s: len(s["provinces"]))
        mine.sort(key=lambda a: a["section"] != main_sec["key"])
        for k in range(0, len(mine), staff.GROUP_MAX):
            groups.append({"ref": f"G{len(groups) + 1}", "armies": mine[k:k + staff.GROUP_MAX], "role": role,
                           "enemy": enemy, "main_section": main_sec["key"]})
    # a group of one attacking army costs a field marshal (a promotion 40 command power) and does nothing for it:
    # the army joins another attacking group that has room, one whose armies have fronts of their own first
    for g in [g for g in groups if g["role"] == "offensive"]:
        room = [x for x in groups if x is not g and x["role"] == "offensive" and len(x["armies"]) < staff.GROUP_MAX]
        if room and len(g["armies"]) == 1:  # another may have joined it in the meantime
            to = min(room, key=lambda x: (any(a["section"] == x["main_section"] for a in x["armies"]), len(x["armies"])))
            to["armies"].extend(g["armies"])
            groups.remove(g)
    # leaders
    scores = staff.leader_scores(doc)
    pool = [l for l in pview.get("unassigned_leaders", []) if l.get("leader_id") in scores]
    marshals = [l["leader_id"] for l in pool if l.get("rank") == "field_marshal"]
    generals = [l["leader_id"] for l in pool if l.get("rank") == "general"]
    orders = []
    for g in sorted(groups, key=lambda g: g["role"] != "offensive"):
        key = "marshal" if g["role"] == "offensive" else "defense"
        if marshals:
            best = max(marshals, key=lambda i: scores[i][key])
            marshals.remove(best)
        elif generals:
            best = max(generals, key=lambda i: scores[i][key])
            generals.remove(best)
            orders.append({"type": "promote", "leader_id": best,
                           "reason": f"规则：{g['enemy']} 方向的集团军群需要元帅，晋升评分最高的将军"})
        else:
            best = None
        g["leader_id"] = best
    off_armies = [a for a in armies if a["role"] == "offensive"]
    off_armies.sort(key=lambda a: -staff.armor_share(doc, a["units"]))
    for a in off_armies + [a for a in armies if a["role"] != "offensive"]:
        if not generals:
            a["leader_id"] = None
            continue
        if a["role"] == "offensive":
            want_armor = staff.armor_share(doc, a["units"]) >= 0.1
            best = max(generals, key=lambda i: (scores[i]["armor"] and want_armor, scores[i]["attack"]))
        else:
            best = max(generals, key=lambda i: scores[i]["defense"])
        generals.remove(best)
        a["leader_id"] = best
    for a in armies:
        orders.append({"type": "create_army", "ref": a["ref"], "unit_ids": a["units"], "leader_id": a["leader_id"],
                       "reason": f"规则：{a['section']} 段边境附近的 {len(a['units'])} 个师就近编成集团军"
                                 f"（{'进攻' if a['role'] == 'offensive' else '防守'}）"})
        if a["leader_id"] is not None:
            state["by_leader"][str(a["leader_id"])] = {"role": a["role"], "enemy": a["enemy"], "section": a["section"],
                                                       "kind": "army"}
    for g in groups:
        orders.append({"type": "create_army_group", "ref": g["ref"], "army_ids": ["@" + a["ref"] for a in g["armies"]],
                       "leader_id": g["leader_id"],
                       "reason": f"规则：{g['enemy']} 方向的 {len(g['armies'])} 个集团军编成集团军群"})
        if g["leader_id"] is not None:
            state["by_leader"][str(g["leader_id"])] = {"role": g["role"], "enemy": g["enemy"],
                                                       "section": g["main_section"], "kind": "group"}
    # per enemy: one deep target, and the force ratio of all our divisions facing it
    deep, ratios = {}, {}
    for enemy in dict.fromkeys(a["enemy"] for a in armies if a["role"] == "offensive"):
        deep[enemy] = staff.deep_target(doc, _own_front_provinces(doc, main_of[enemy]), enemy, world)
        ratios[enemy] = staff.force_ratio(doc, enemy, [u for a in armies if a["role"] == "offensive" and a["enemy"] == enemy
                                                       for u in a["units"]], world)
        notes.append({"force_ratio": ratios[enemy]})
        if deep[enemy]:
            notes.append({"deep_target": dict(deep[enemy], enemy=enemy)})
        else:
            notes.append({"warning": f"{enemy} 找不到纵深目标"})
        if ratios[enemy].get("ratio") is not None and ratios[enemy]["ratio"] < staff.OFFENSIVE_MIN_RATIO:
            notes.append({"hold": f"{enemy} 方向兵力比 {ratios[enemy]['ratio']}，不发起全线进攻"})
    state["weaker"], state["far_weaker"] = staff.outnumbered(ratios), staff.far_outnumbered(ratios)
    # fronts, arrows, execution: the group's plan covers its armies on the main section; an army on other ground
    # or against another enemy has a plan of its own, and a group of such armies only has none
    for g in groups:
        if g["enemy"] in state["weaker"]:
            continue  # we hold our line: every division gets its own post (hold.py), a plan would take it away
        others = [a for a in g["armies"] if a["section"] != g["main_section"]]
        holders = [("@" + g["ref"], g["enemy"], g["leader_id"], "deep")] if len(others) < len(g["armies"]) else []
        if holders:
            orders.append({"type": "front_line", "remember": False, "army_id": "@" + g["ref"], "enemy": g["enemy"],
                           "reason": "规则：集团军群一条前线，沿本国领土上的整段边境"})
        for a in others:
            orders.append({"type": "front_line", "remember": False, "army_id": "@" + a["ref"], "enemy": a["enemy"], "section": "near_units",
                           "reason": "规则：不在主战线上的集团军沿它所在的那段边境画自己的前线"})
            holders.append(("@" + a["ref"], a["enemy"], a["leader_id"], "deep_pincer"))
        if g["role"] != "offensive":
            continue
        for h, enemy, leader, how in holders:
            tgt, ratio = deep[enemy], ratios[enemy].get("ratio")
            if not tgt:
                continue
            orders.append({"type": "offensive_line", "army_id": h, "path": [tgt["target"]],
                           "reason": f"规则：进攻线指向敌方首都（{tgt['capital']}）后方纵深的 {tgt['target']}"
                                     + ("，与主攻钳形会合" if how != "deep" else "")})
            state["targets"]["leader:" + str(leader)] = {"target": tgt["target"], "enemy": enemy, "set": state["last"], "how": how}
            mode = staff.execution_mode(ratio, _forts(doc, enemy))
            state.setdefault("modes", {})[enemy] = mode
            orders.append({"type": "execution_type", "army_id": h, "mode": mode,
                           "reason": f"规则：对 {enemy} 的兵力比 {ratio}，执行模式 {mode}"})
            if ratio is None or ratio >= staff.OFFENSIVE_MIN_RATIO:
                orders.append({"type": "execute", "army_id": h, "on": True,
                               "reason": "规则：我方明显占优，立即执行计划，全线推进"})
    # air: every usable wing on the main attack's army with the most armour
    wings = [w for w in pview.get("air_wings", []) if isinstance(w, dict) and w.get("wing_id") is not None]
    split = staff.air_split(wings)
    main_off = [a for a in off_armies if any(g["role"] == "offensive" and a in g["armies"] and
                                            a["section"] == g["main_section"] for g in groups)]
    if main_off and (split["air_superiority"] or split["cas"]):
        target_army = max(main_off, key=lambda a: (staff.armor_share(doc, a["units"]), len(a["units"])))
        ids = split["air_superiority"] + split["cas"]
        orders.append({"type": "air_attach", "army_id": "@" + target_army["ref"], "wing_ids": ids,
                       "reason": "规则：全部可用联队集中支援主攻方向装甲最多的集团军"})
        if split["air_superiority"]:
            orders.append({"type": "air_mission", "wing_ids": split["air_superiority"], "mission": "air_superiority",
                           "reason": "规则：战斗机执行制空"})
        if split["cas"]:
            orders.append({"type": "air_mission", "wing_ids": split["cas"], "mission": "cas",
                           "reason": "规则：对地攻击机执行近距离空中支援"})
        state["air"] = {"leader_id": target_army.get("leader_id"), "set": state["last"]}
    state["events"].append({"at": state["last"], "kind": "opening",
                            "armies": len(armies), "groups": len(groups)})
    return orders


def _own_front_provinces(doc: dict, sec: dict) -> list[int]:
    """The section's provinces on our own soil (a front is never drawn on another country's)."""
    ext = doc.get("_ext") or {}
    foreign = {b["province_id"] for b in ext.get("own_border", []) if b.get("friendly_controller")}
    own = [p for p in sec["provinces"] if p not in foreign]
    return own or list(sec["provinces"])


# ------------------------------------------------------------------ routine beats
def routine(doc: dict, pview: dict, world, state: dict, paths: dict, notes: list) -> list[dict]:
    orders: list[dict] = []
    state["modes"] = {}  # enemy -> how the plans against him attack (rush when one of them does), for focus.py
    table = formation_table(doc, pview, state)
    now = game_time(doc)
    # force ratio per enemy: all our attacking divisions against that enemy's whole army
    # (one army alone against the whole enemy army looked like inferiority and stopped attacks)
    ratios = {}
    for enemy in {f["enemy"] for f in table.values() if f["role"] == "offensive" and f["enemy"]}:
        ids = sorted({u for f in table.values() if not f["is_group"] and f["role"] == "offensive"
                      and f["enemy"] == enemy for u in f["unit_ids"]})
        ratios[enemy] = staff.force_ratio(doc, enemy, ids, world)
        notes.append({"force_ratio": ratios[enemy]})
    state["weaker"], state["far_weaker"] = staff.outnumbered(ratios), staff.far_outnumbered(ratios)
    camps = {e: campaign_progress(state, e, now) for e in attack_targets(doc)}
    notes.append({"campaign": camps})
    aimed = {l["path"][-1] for f in table.values() for x in f["fronts"]
             for l in x.get("offensive_lines", []) if l.get("path")}
    # targets the commander chose this beat (hybrid) are not given to another formation as well
    aimed |= set((state.get("force_add") or {}).values()) | set((state.get("force_target") or {}).values())
    for f in table.values():
        if not f["unit_ids"] or not plan_holder(f, table):
            continue
        if not f["enemy"]:
            continue
        has_front = any(x.get("front_provinces") for x in f["fronts"])
        if not has_front:
            if f["enemy"] in state["weaker"] or f["role"] == "offensive" and f["enemy"] not in attack_targets(doc):
                continue
            orders.append({"type": "front_line", "remember": False, "army_id": f["id"], "enemy": f["enemy"],
                           **({} if f["is_group"] else {"section": "near_units"}),
                           "reason": "规则：没有前线的部队按原作战对象、在它的部队所在的那段边境重画前线"})
            continue
        if f["role"] != "offensive":
            continue
        orders += _offensive_upkeep(doc, f, world, state, paths, notes, now, ratios.get(f["enemy"]) or {},
                                    camps.get(f["enemy"]) or {}, aimed)
    orders += _supply_trucks(doc, pview, table)
    orders += _traits(doc, pview, table, state)
    orders += _air(doc, pview, table, state)
    orders += _new_armies(doc, pview, table, world, state, notes)
    return orders


def _target_key(f: dict) -> str:
    return "leader:" + str(f.get("leader_id"))


def _front_of(doc: dict, f: dict, paths: dict) -> list[int]:
    return max((p for p in (paths.get(f["id"]) or {}).values() if p), key=len, default=None) or _front_proxy(doc, f)


def front_seen(doc: dict, world, enemy: str) -> dict[int, int]:
    """Divisions on the ground of this enemy, his own and those of his allies, per province as a player
    sees them: those fighting us (the capture shows only these) anywhere, and every stack standing next
    to ground we hold (the map draws them across the front; read live: on 1939-08-14 the capture showed
    none of the 37 divisions on the Polish border, the user's screenshots show their stacks). Deeper
    provinces stay unknown."""
    cache = doc.setdefault("_front_seen", {})
    if enemy in cache:
        return cache[enemy]
    out: dict[int, int] = {}
    ground = staff.enemy_ground(doc)
    for u in (doc.get("world") or {}).get("visible_units") or []:
        p = u.get("province_id")
        if ground.get(p, (u.get("owner") or {}).get("tag")) == enemy:
            out[p] = out.get(p, 0) + 1
    border = [p for p, tag in ground.items() if tag == enemy]
    reader = getattr(world, "divisions_in", None)
    if reader and border:
        try:
            for pid, n in reader(enemy, border).items():
                out[pid] = max(out.get(pid, 0), n)
        except Exception:
            pass
    cache[enemy] = out
    return out


def all_seen(doc: dict, world) -> dict[int, int]:
    """front_seen of all enemies next to us."""
    return {p: n for tag in set(staff.enemy_ground(doc).values()) - {None} for p, n in front_seen(doc, world, tag).items()}


def front_org(doc: dict, world, enemy: str) -> dict[int, float]:
    """Organisation of the enemy stacks next to ground we hold, all divisions of a stack together (the
    green bars of their counters). A fresh division has 55 to 65, one that was just beaten under 10,
    and it needs a week to recover: that is the time to strike it again. Empty when it cannot be read."""
    cache = doc.setdefault("_front_org", {})
    if enemy not in cache:
        border = [p for p, tag in staff.enemy_ground(doc).items() if tag == enemy]
        reader = getattr(world, "stacks_in", None)
        try:
            cache[enemy] = {p: round(sum(v), 1) for p, v in reader(enemy, border).items()} if reader and border else {}
        except Exception:  # noqa: BLE001 - the estimate per division is used instead
            cache[enemy] = {}
    return cache[enemy]


def _defenders_near(doc: dict, pid: int, enemy: str, world=None) -> int:
    seen = {**front_seen(doc, world, enemy), **all_seen(doc, world)}
    return sum(seen.get(q, 0) for q in {pid, *mg.land_neighbours(pid)})


def _vp_targets(doc: dict, world, enemy: str, front: list[int], exclude=(), n: int = 3) -> list[dict]:
    """Remaining victory-point provinces by surrender gain per distance, discounted by the enemy
    divisions seen in and next to them (go round a strongly held city, take the weakly held ones)."""
    out = []
    for r in staff.best_remaining_targets(doc, enemy, front, n=15):
        pid = r["province_id"]
        if pid in exclude or world.controller_tag(pid) != enemy:
            continue
        d = _defenders_near(doc, pid, enemy, world)
        out.append(dict(r, defenders=d, value=round(r["score"] / (1.0 + d / 4.0), 3)))
    out.sort(key=lambda r: -r["value"])
    return out[:n]


def _choose_target(doc: dict, f: dict, world, state: dict, paths: dict, exclude=(), prefer: str = "deep") -> dict | None:
    """A deep point past the enemy's most valuable remaining province, seen from this formation's
    front; later in the campaign (prefer="victory_points"), the remaining victory-point province
    with the best surrender gain per distance and fewest defenders."""
    front = _front_of(doc, f, paths)
    if not front:
        return None
    if prefer == "deep":
        tgt = staff.deep_target(doc, front, f["enemy"], world)
        if tgt and tgt["target"] not in exclude:
            return dict(tgt, how="deep")
    c = _vp_targets(doc, world, f["enemy"], front, exclude, n=1)
    if c:
        return {"target": c[0]["province_id"], "how": "victory_points", "score": c[0]["value"],
                "defenders": c[0]["defenders"]}
    return None


def _front_proxy(doc: dict, f: dict, k: int = 8) -> list[int]:
    """Our border provinces facing this formation's enemy nearest to its divisions (when the plan
    path cannot be read)."""
    ext = doc.get("_ext") or {}
    ctrl = {e["province_id"]: (e.get("controller") or {}).get("tag") for e in ext.get("enemy_border", [])}
    border = [b["province_id"] for b in ext.get("own_border", [])
              if any(ctrl.get(n) == f["enemy"] for n in b.get("enemy_neighbors", []))]
    units = staff.own_divisions(doc)
    c = mg.centre([(units.get(i) or {}).get("province_id") for i in f["unit_ids"]])
    if not border or not c:
        return border[:k]
    border.sort(key=lambda p: (mg.xy(p)[0] - c[0]) ** 2 + (mg.xy(p)[1] - c[1]) ** 2 if mg.xy(p) else 1e12)
    return border[:k]


def _pocket_in_front(doc: dict, seg: list[int], enemy: str) -> int | None:
    """If the enemy provinces this front segment faces are all inside an encircled pocket, the
    pocket province it faces (the arrow then attacks the pocket, not the far target)."""
    if not seg:
        return None
    top = (doc.get("_ext") or {}).get("topology") or {}
    pocket = {p for pk in top.get("enemy_pockets", []) if pk.get("owner") == enemy
              for p in (pk.get("province_ids") or pk.get("sample") or [])}
    if not pocket:
        return None
    segset = set(seg)
    facing = {n for p in seg for n in mg.land_neighbours(p) if n not in segset}
    ext = doc.get("_ext") or {}
    enemy_border = {e["province_id"] for e in ext.get("enemy_border", [])
                    if (e.get("controller") or {}).get("tag") == enemy}
    facing &= enemy_border | pocket
    if facing and facing <= pocket:
        return min(facing)
    return None


def track_progress(doc: dict, state: dict) -> None:
    """Remember each attack target's surrender progress per beat (the campaign's own measure)."""
    now = game_time(doc)
    if now is None:
        return
    sur = (doc.get("_ext") or {}).get("surrender") or {}
    hist = state.setdefault("progress", {})
    for tag in attack_targets(doc):
        pct = (sur.get(tag) or {}).get("progress_pct")
        if pct is None:
            continue
        h = hist.setdefault(tag, [])
        if not h or h[-1][0] != now.isoformat():
            h.append([now.isoformat(), pct])
        del h[:-90]


def campaign_progress(state: dict, enemy: str, now: datetime | None) -> dict:
    """Surrender progress gained against `enemy` over the last CAMPAIGN_STALL_DAYS days; stalled
    below CAMPAIGN_STALL_GAIN points (a drop is a stall too)."""
    h = (state.get("progress") or {}).get(enemy) or []
    if now is None or not h:
        return {"stalled": False, "why": "没有进度记录"}
    if (now - datetime.fromisoformat(h[0][0])).days < OPENING_GRACE_DAYS:
        return {"stalled": False, "why": f"开战不满 {OPENING_GRACE_DAYS} 天", "now": h[-1][1]}
    cutoff = now - timedelta(days=CAMPAIGN_STALL_DAYS)
    old = [pct for t, pct in h if datetime.fromisoformat(t) <= cutoff]
    if not old:
        return {"stalled": False, "why": "记录不足", "now": h[-1][1]}
    gain = round(h[-1][1] - old[-1], 1)
    return {"stalled": gain < CAMPAIGN_STALL_GAIN, "gain": gain, "days": CAMPAIGN_STALL_DAYS, "now": h[-1][1]}


def _spare_line(lines: list[dict], cur: dict) -> dict:
    """The arrow to give up when there are too many: the one without progress for longest, never
    the main thrust while another is there (hybrid run 1, 1939-09-07: an arrow at a 3-point city
    was added and the deep one deleted for it)."""
    side = [l for l in lines if l["path"][-1] != cur.get("target")] or lines
    return min(side, key=lambda l: l.get("no_progress_since") or "9999")


def _offensive_upkeep(doc, f, world, state, paths, notes, now, ratio: dict, camp: dict, aimed: set) -> list[dict]:
    """Keep each arrow until its target is ours: no redraw while the campaign moves (a redraw
    costs the plan's preparation and turns a deep thrust into a frontal one). A formation without
    an arrow gets back the target it had; once the campaign stalls, one more arrow at the best
    remaining victory-point province, at most every MOPUP_COOLDOWN_H hours."""
    orders = []
    key = _target_key(f)
    cur = dict(state["targets"].get(key) or {})
    lines = [l for x in f["fronts"] for l in x.get("offensive_lines", []) if l.get("path")]
    forced = (state.get("force_target") or {}).pop(key, None)  # the commander's choice (hybrid)
    if forced is not None and world.controller_tag(forced) == f["enemy"]:
        for l in lines:
            if l["path"][-1] != forced:
                orders.append({"type": "delete_offensive_line", "army_id": f["id"], "plan_id": l["plan_id"],
                               "reason": "总司令：改换进攻目标"})
        if not any(l["path"][-1] == forced for l in lines):
            orders.append({"type": "offensive_line", "army_id": f["id"], "path": [forced],
                           "reason": f"总司令：进攻目标改为 {forced}"})
        state["targets"][key] = {"target": forced, "enemy": f["enemy"], "set": state["last"], "how": "commander"}
        state["events"].append({"at": state["last"], "kind": "retarget", "formation": f["name"], "target": forced,
                                "why": "总司令选择"})
        aimed.add(forced)
        orders.append({"type": "execute", "army_id": f["id"], "on": True, "reason": "总司令：新目标，保持进攻"})
        return orders
    need_exec = False
    add = (state.get("force_add") or {}).pop(key, None)  # the commander's choice (hybrid)
    if add is not None and world.controller_tag(add) == f["enemy"] and add not in {l["path"][-1] for l in lines}:
        if len(lines) >= MAX_LINES:
            worst = _spare_line(lines, cur)
            orders.append({"type": "delete_offensive_line", "army_id": f["id"], "plan_id": worst["plan_id"],
                           "reason": f"总司令：箭头已有 {MAX_LINES} 支，删掉主攻以外停滞最久的一支"})
            lines = [l for l in lines if l is not worst]
        orders.append({"type": "offensive_line", "army_id": f["id"], "path": [add],
                       "reason": f"总司令：加一支箭头打 {add}"})
        aimed.add(add)
        cur["mopup"] = state["last"]
        state["targets"][key] = dict(cur, enemy=f["enemy"])
        state["events"].append({"at": state["last"], "kind": "add_line", "formation": f["name"], "target": add,
                                "why": "总司令选择"})
        need_exec = True
    lost = []
    for l in lines:
        holder = world.controller_tag(l["path"][-1])
        # taken by us, or now held by a third country; an unreadable controller (None) is no reason
        if l.get("target_taken") or (holder is not None and holder != f["enemy"]):
            lost.append(l)
    keep = [l for l in lines if l not in lost]
    for l in lost:
        orders.append({"type": "delete_offensive_line", "army_id": f["id"], "plan_id": l["plan_id"],
                       "reason": f"规则：进攻目标 {l['path'][-1]} 已不在敌方手中"})
    if not keep and not need_exec:
        t = cur.get("target")
        if not lost and t and world.controller_tag(t) == f["enemy"]:
            tgt, why = {"target": t, "how": cur.get("how") or "kept"}, "前线被游戏重建或箭头消失，沿用本部队原来的目标"
        else:
            tgt = _choose_target(doc, f, world, state, paths, exclude=aimed | {l["path"][-1] for l in lost},
                                 prefer="victory_points" if (lost or cur) else "deep")
            why = "原目标已拿下" if lost else "没有进攻线"
        if tgt is None:
            notes.append({"warning": f"{f['name']} 找不到新的进攻目标"})
        else:
            orders.append({"type": "offensive_line", "army_id": f["id"], "path": [tgt["target"]],
                           "reason": f"规则：进攻目标 {tgt['target']}（{tgt['how']}），{why}"})
            aimed.add(tgt["target"])
            if tgt["target"] != cur.get("target"):
                state["targets"][key] = dict(cur, target=tgt["target"], enemy=f["enemy"], set=state["last"], how=tgt["how"])
                state["events"].append({"at": state["last"], "kind": "retarget" if lost else "new_line",
                                        "formation": f["name"], "target": tgt["target"], "why": why})
            need_exec = True
    elif camp.get("stalled") and _hours_between(cur.get("mopup"), now) >= MOPUP_COOLDOWN_H:
        cands = _vp_targets(doc, world, f["enemy"], _front_of(doc, f, paths) or [], exclude=aimed, n=1)
        if cands:
            c = cands[0]
            if len(keep) >= MAX_LINES:
                worst = _spare_line(keep, cur)
                orders.append({"type": "delete_offensive_line", "army_id": f["id"], "plan_id": worst["plan_id"],
                               "reason": f"规则：箭头已有 {MAX_LINES} 支，删掉主攻以外停滞最久的一支"})
            orders.append({"type": "offensive_line", "army_id": f["id"], "path": [c["province_id"]],
                           "reason": f"规则：对 {f['enemy']} 的攻势 {camp['days']} 天投降进度只涨了 {camp['gain']} 点，"
                                     f"加一支箭头打剩下最划算的胜利点 {c['province_id']}"
                                     f"（胜利点 {c['victory_points']}，附近敌军 {c['defenders']} 个师）"})
            aimed.add(c["province_id"])
            state["targets"][key] = dict(cur, mopup=state["last"], enemy=f["enemy"])
            state["events"].append({"at": state["last"], "kind": "mopup", "formation": f["name"],
                                    "target": c["province_id"], "why": f"{camp['days']} 天进度 +{camp['gain']}"})
            need_exec = True
    # a front segment split off around a pocket: one arrow into the pocket, once per segment
    done = state.setdefault("pocket_segments", [])
    for x in f["fronts"]:
        if not x.get("front_provinces") or x.get("offensive_lines") or x.get("plan_id") in done:
            continue
        seg = (paths.get(f["id"]) or {}).get(x["plan_id"]) or []
        pocket = _pocket_in_front(doc, seg, f["enemy"])
        if pocket:
            orders.append({"type": "offensive_line", "army_id": f["id"], "front_plan_id": x["plan_id"],
                           "path": [pocket], "reason": "规则：被拆出的前线段面对包围圈，进攻包围圈"})
            done.append(x["plan_id"])
            need_exec = True
    executing = any(x.get("executing") for x in f["fronts"])
    r, forts = ratio.get("ratio"), _forts(doc, f["enemy"])
    mode = staff.execution_mode(r, forts)
    if f.get("execution_type") == "rush" and r is not None and r >= 0.8 * staff.RUSH_RATIO and not staff.fortified(forts):
        mode = "rush"  # hysteresis: no flapping around the threshold
    mode = (state.get("mode_override") or {}).get(key) or mode  # the commander's choice (hybrid)
    if state.setdefault("modes", {}).get(f["enemy"]) != "rush":
        state["modes"][f["enemy"]] = mode
    if f.get("execution_type") and f["execution_type"] != mode:
        orders.append({"type": "execution_type", "army_id": f["id"], "mode": mode,
                       "reason": f"规则：兵力比 {ratio.get('ratio')}，执行模式改为 {mode}"})
    attack_ok = ratio.get("ratio") is None or ratio["ratio"] >= staff.OFFENSIVE_MIN_RATIO
    if attack_ok and (need_exec or not executing):
        orders.append({"type": "execute", "army_id": f["id"], "on": True,
                       "reason": "规则：画了新箭头或计划没在执行，执行计划"})
    return orders


def trucks_in_stock(doc: dict) -> int | None:
    """Trucks in the national stock; None when the capture does not show the number."""
    for e in ((doc.get("world") or {}).get("shortages") or {}).get("equipment") or []:
        if e.get("equipment_type") == "motorized_equipment":
            return e.get("stockpile")
    return None


def _supply_trucks(doc: dict, pview: dict, table: dict) -> list[dict]:
    """Truck priority of the armies. The game leaves every army on "low", which uses no trucks at
    all: the supply hubs then reach only a few provinces, and an army that has pushed deep into
    enemy land starves while the trucks lie in the depot (rules run 4: 175 trucks in stock, half
    of the front below a third of its supply, the attack on the capital stuck for a week).
    Attacking armies, which leave their hubs behind, and any army short of supply get "high";
    an army group is set in one order when all its armies need it."""
    if trucks_in_stock(doc) == 0:
        return []
    units = staff.own_divisions(doc)
    level = {a["army_id"]: a.get("supply_trucks") for a in list(pview.get("armies", [])) + list(pview.get("army_groups", []))}

    def supply(f):
        r = [s for u in f["unit_ids"] if (s := ((units.get(u) or {}).get("supply") or {}).get("ratio")) is not None]
        return sum(r) / len(r) if r else None

    want = {}
    for f in table.values():
        if f["is_group"] or not f["unit_ids"] or level.get(f["id"]) in (None, "high"):
            continue
        s = supply(f)
        if f["role"] == "offensive" and f["enemy"]:
            want[f["id"]] = "进攻部队会离开自己的补给枢纽"
        elif s is not None and s < LOW_SUPPLY:
            want[f["id"]] = f"平均补给只有 {s:.0%}"
    orders = []
    for g in table.values():
        ids = [i for i in g["army_ids"] if i in table and table[i]["unit_ids"]] if g["is_group"] else []
        if ids and all(i in want for i in ids):
            orders.append({"type": "supply_trucks", "army_id": g["id"], "level": "high",
                           "reason": f"规则：补给用卡车运（{want[ids[0]]}）"})
            for i in ids:
                want.pop(i)
    orders += [{"type": "supply_trucks", "army_id": i, "level": "high", "reason": f"规则：补给用卡车运（{why}）"}
               for i, why in want.items()]
    return orders


TRAIT_RETRY_H = 120  # a trait the game refused (command power, a missing requirement) waits this long


def _traits(doc: dict, pview: dict, table: dict, state: dict | None = None) -> list[dict]:
    orders = []
    now = game_time(doc)
    refused = (state if state is not None else {}).setdefault("trait_refused", {})
    for r in (doc.get("feedback") or {}).get("last_plan_orders") or []:
        o = r.get("order") or {}
        if o.get("type") == "learn_trait" and not r.get("ok") and now:
            refused[f"{o.get('leader_id')}:{o.get('trait')}"] = now.isoformat()
    by_leader = {f["leader_id"]: f for f in table.values() if f.get("leader_id") is not None}
    fighting = {u for c in (doc.get("world") or {}).get("combats") or []
                for u in (c.get("attacker_unit_ids") or []) + (c.get("defender_unit_ids") or [])}
    for c in pview.get("commanders", []) or []:
        if not isinstance(c, dict) or not c.get("learnable_traits"):
            continue
        f = by_leader.get(c.get("leader_id"))
        # command power is for the armies that attack, and for those defending a border once they have to
        if not f or f["role"] == "guard" or (f["role"] != "offensive" and not fighting & set(f["unit_ids"])):
            continue
        rank = "field_marshal" if f["is_group"] else "general"
        pri = staff.trait_priority(rank, f["role"], staff.armor_share(doc, f["unit_ids"]))
        pick = next((t for t in pri if t in c["learnable_traits"]
                     and _hours_between(refused.get(f"{c['leader_id']}:{t}"), now) >= TRAIT_RETRY_H), None)
        if pick:
            orders.append({"type": "learn_trait", "leader_id": c["leader_id"], "trait": pick,
                           "reason": f"规则：按固定顺序给{'元帅' if rank == 'field_marshal' else '将军'}学特质"})
    return orders


def _air(doc: dict, pview: dict, table: dict, state: dict) -> list[dict]:
    """Wings not attached to an existing army go to the main attack's army with the most armour;
    missions by aircraft type."""
    wings = [w for w in pview.get("air_wings", []) if isinstance(w, dict) and w.get("wing_id") is not None]
    if not wings:
        return []
    armies = {f["id"]: f for f in table.values() if not f["is_group"]}
    loose = [w for w in wings if w.get("can_support_army") and w.get("army_id") not in armies]
    air = state.get("air") or {}
    if air.get("force"):  # the commander moved the air force to another army (hybrid)
        dest = next((f for f in armies.values() if f.get("leader_id") == air.get("leader_id")), None)
        air.pop("force", None)
        if dest:
            loose = [w for w in wings if w.get("can_support_army") and w.get("army_id") != dest["id"]]
    split = staff.air_split(wings)
    orders = []
    off = [f for f in armies.values() if f["role"] == "offensive" and f["unit_ids"]]
    if loose and off:
        prev = (state.get("air") or {}).get("leader_id")
        tgt = next((f for f in off if f.get("leader_id") == prev), None) or \
            max(off, key=lambda f: (staff.armor_share(doc, f["unit_ids"]), len(f["unit_ids"])))
        ids = [w["wing_id"] for w in loose if w["wing_id"] in split["air_superiority"] + split["cas"]]
        if ids:
            orders.append({"type": "air_attach", "army_id": tgt["id"], "wing_ids": ids,
                           "reason": "规则：未分配的联队支援主攻方向装甲最多的集团军"})
            state["air"] = {"leader_id": tgt.get("leader_id"), "set": state["last"]}
    for mission in ("air_superiority", "cas"):
        need = [w["wing_id"] for w in wings if w["wing_id"] in split[mission] and mission not in (w.get("missions") or [])]
        if need:
            orders.append({"type": "air_mission", "wing_ids": need, "mission": mission,
                           "reason": "规则：按机种设任务"})
    return orders


def _new_armies(doc, pview, table, world, state, notes) -> list[dict]:
    """Free divisions (new from production, or left over) form a new army that attacks next to
    where they stand, towards the main target of the enemy there; home-defense shortfalls are filled first."""
    free = staff.free_division_ids(doc, pview)
    if len(free) < NEW_ARMY_MIN:
        return []
    secs = staff.fronts(doc)
    if not secs:
        return []
    # divisions standing on a short home-defense section stay there (the hard rule)
    guard = {p["prov"] for s in cv.border_sections(doc) if s["role"] == "home_defense"
             for p in s["provinces"] if p["prov"] in (s.get("short_provinces") or [])}
    units = staff.own_divisions(doc)
    targets = attack_targets(doc)
    front = [s for s in secs if s["role"] == "offensive" and s["enemy"] in targets]
    if not front:
        return []
    near: dict[str, list[int]] = {}
    for i in free:
        p = (units.get(i) or {}).get("province_id")
        if p not in guard:
            near.setdefault(min(front, key=lambda s: staff.distance_to(s, p))["enemy"], []).append(i)
    enemy = max(near, key=lambda e: (len(near[e]), -targets.index(e)), default=None)
    if enemy in (state.get("weaker") or []):
        return []  # hold.py gives them their posts
    ids = near.get(enemy, [])[:staff.ARMY_MAX]
    if len(ids) < NEW_ARMY_MIN:
        return []
    scores = staff.leader_scores(doc)
    generals = [l["leader_id"] for l in pview.get("unassigned_leaders", []) if l.get("rank") == "general"
                and l["leader_id"] in scores]
    leader = max(generals, key=lambda i: scores[i]["attack"]) if generals else None
    ref = f"N{len(state.get('events', []))}"
    orders = [{"type": "create_army", "ref": ref, "unit_ids": ids, "leader_id": leader,
               "reason": f"规则：{len(ids)} 个不属于任何集团军的师编成新集团军投入进攻"},
              {"type": "front_line", "remember": False, "army_id": "@" + ref, "enemy": enemy, "section": "near_units",
               "reason": "规则：新集团军在它的师所在的那段边境画前线"}]
    main = next((v for k, v in state["targets"].items() if v.get("enemy") == enemy and v.get("how") == "deep"), None)
    if main:
        orders.append({"type": "offensive_line", "army_id": "@" + ref, "path": [main["target"]],
                       "reason": "规则：指向主攻的纵深目标"})
        orders.append({"type": "execute", "army_id": "@" + ref, "on": True, "reason": "规则：投入进攻"})
    if leader is not None:
        state["by_leader"][str(leader)] = {"role": "offensive", "enemy": enemy, "kind": "army"}
        if main:
            state["targets"]["leader:" + str(leader)] = dict(main, how="deep_pincer", set=state["last"])
    state["events"].append({"at": state["last"], "kind": "new_army", "divisions": len(ids)})
    return orders


# ------------------------------------------------------------------ entry
def decide(doc: dict, pview: dict, world, paths: dict, state: dict | None = None) -> dict:
    """Plan orders of this beat and notes for the record. `state`: the rule state, already loaded
    (and changed by the commander's choices) when the hybrid commander calls."""
    state = state if state is not None else load_state(doc)
    track_progress(doc, state)
    notes: list = []
    if not pview.get("armies") and staff.free_division_ids(doc, pview):
        orders = opening(doc, pview, world, state, notes)
    else:
        orders = routine(doc, pview, world, state, paths, notes)
    return {"plan_orders": orders, "notes": notes, "state": state}
