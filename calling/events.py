"""Events on which the hybrid commander asks the language model, with the options the rules
prepare for each (2026-12-17, records/claude_c13, c14). Generic: every option is built from the
staff's numbers; option 0 is always what the rule commander does anyway (the fallback).

Each event: {"id", "kind", "text", "facts", "options": [{"id", "text", "effect"}], "default": 0}.
An assault is offered with the number of divisions that can join it now, where most can; an event
with nothing to choose besides option 0 is not asked.
Effects (applied by decide_hybrid, then carried out by the doctrine or as division orders):
  {"kind": "keep"}
  {"kind": "add_line", "formation": "leader:<id>", "target": pid}       one more arrow
  {"kind": "retarget", "formation": "leader:<id>", "target": pid}       replace the arrows
  {"kind": "assault", "target": pid, "divisions": n, "hours": h}        concentrated attack
  {"kind": "assault_block", "formation": id, "line_target": pid, "enemy": tag, "divisions": n,
   "hours": h}                                                          ... on the enemy province
                                                                        in the way toward pid
  {"kind": "effort", "target": pid, "hours": h}                         the concentrated attacks
                                                                        (focus.py) favour this city
  {"kind": "cut", "cut": [pid, ...]}                                    encircle: take this chain of
                                                                        provinces (encircle.py)
  {"kind": "no_cut", "hours": h}                                        no encirclement for a while
  {"kind": "retake", "divisions": n}                                    per lost home province
  {"kind": "mode", "formation": "leader:<id>", "mode": "rush|balanced|careful"}
  {"kind": "air", "leader_id": id}                                      air force to this army
"""
from __future__ import annotations

from datetime import datetime

import commander_view as cv
import doctrine
import focus
import grab
import map_geometry as mg

EARLY_STALL_DAYS = 3          # ask when the surrender progress rose less than EARLY_STALL_GAIN
EARLY_STALL_GAIN = 3.0        # points in this many days (the rules act at 5 days / 2 points)
ASK_COOLDOWN_H = 96           # the same kind of question again only after this
REVIEW_EVERY_H = 168          # a general review when nothing else was asked for a week
GAP_MIN = 3                   # enemy border provinces without a defender seen, side by side
ASSAULT_SIZES = (6, 12)
ASSAULT_MIN_READY = 2         # an assault is offered only when this many divisions can join it now
ASSAULT_SCAN = 30             # provinces of a gap or pocket tried as the assault's target
EFFORT_HOURS = 96             # a main effort lasts this long
CUT_CHOICES = 3               # encirclements offered at once
EFFORT_CHOICES = 3            # cities offered as the main effort
REMEMBER = 3                  # earlier answers sent along when a question comes again


def _cool(state: dict, key: str, now: datetime | None, hours: float = ASK_COOLDOWN_H) -> bool:
    last = (state.get("asked") or {}).get(key)
    return doctrine._hours_between(last, now) >= hours


def _use(pview: dict, fid: int) -> dict:
    for a in list(pview.get("armies", [])) + list(pview.get("army_groups", [])):
        if a.get("army_id") == fid:
            return a.get("divisions_use") or {}
    return {}


def _holders(table: dict) -> list[dict]:
    return [f for f in table.values() if f["role"] == "offensive" and f["unit_ids"] and f["enemy"]
            and doctrine.plan_holder(f, table)]


def _lines(f: dict) -> list[int]:
    return [l["path"][-1] for x in f["fronts"] for l in x.get("offensive_lines", []) if l.get("path")]


def _vp_text(c: dict) -> str:
    return (f"{c['province_id']}（胜利点 {c['victory_points']}，拿下后投降进度 +{c.get('surrender_gain_pct')}%，"
            f"附近敌军 {c['defenders']} 个师，离前线中心约 {c['distance']:.0f} 个地图单位）")


def _line_text(line: dict | None) -> str:
    """The supply line of a city (supply_lines.lines) in words; nothing for a small city."""
    if not line:
        return ""
    if line["missing"]:
        return f"；附近的补给枢纽 {line['hub']} 还没通车，铁路上还缺 {len(line['missing'])} 个省：{'、'.join(map(str, line['missing']))}"
    if line["opens"]:
        return f"；附近的补给枢纽 {line['hub']} 的铁路已全部拿下，{line['opens'][5:10]} 起供给"
    return f"；附近的补给枢纽 {line['hub']} 已通车"


def _city_text(r: dict) -> str:
    """One city of focus.outlook in words."""
    head = f"{r['province_id']}（拿下后投降进度 +{r['surrender_gain_pct']}%，"
    if not r["next_to_us"]:
        return head + f"离我方领土 {r['hops']} 个省，估计要 {r['days']} 天{_line_text(r.get('line'))}）"
    return head + (f"紧挨我军，守军 {r['defenders']} 个师、组织度合计 {r['enemy_org']}，我方 {r['attacking']} 个师在打，"
                   f"旁边共有我军 {r['near']} 个师，其中 {r['free']} 个有空，全用上估计 {r['days']} 天{_line_text(r.get('line'))}）")


def _cut_text(o: dict) -> str:
    """One encirclement of focus.cuts in words."""
    cities = "、".join(f"{p}（+{g:g}%）" for p, g in o["cities"].items())
    return (f"沿 {'–'.join(str(p) for p in o['cut'])} 切断，约困住 {o['trapped']:g} 个师（{len(o['pocket'])} 个省），"
            f"估计 {o['days']:g} 天合拢；切断线上看得见的守军 {o['defenders']} 个师，我方能参加的 {o['forces']} 个师；"
            + (f"切断线上和包围圈里的城市：{cities}" if cities else "里面没有城市"))


def _ready(doc: dict, provinces: list[int], want: int) -> tuple[int, int] | None:
    """Of `provinces`, the one where an assault of up to `want` divisions gathers the most
    divisions now, by the choice the order itself makes (decide_llm.expand_assaults: fit divisions
    next to the target attack, those one province behind move up): (province, divisions), or None
    when fewer than ASSAULT_MIN_READY could join. (Hybrid run 1, 1939-08-27: the commander chose a
    6-division assault into a gap with 3 divisions near it, all in other battles; nothing was
    ordered.)"""
    import decide_llm as dl
    best = None
    for p in provinces[:ASSAULT_SCAN]:
        _, rep = dl.expand_assaults(doc, [{"target": p, "divisions": want}])
        n = sum(rep[0].get(k) or 0 for k in ("already_attacking", "new_attacks", "moving_up")) if rep else 0
        if best is None or n > best[1]:
            best = (p, n)
    return best if best and best[1] >= ASSAULT_MIN_READY else None


def _block(doc: dict, f: dict, line_target: int, enemy: str) -> int | None:
    import decide_hybrid as dh  # the province the effect will attack
    return dh.block_target(doc, f["unit_ids"], line_target, enemy)


def _gaps(doc: dict, enemy: str, world=None) -> list[list[int]]:
    """Runs of at least GAP_MIN enemy border provinces, side by side, with no defender seen
    (doctrine.front_seen: the stacks next to our ground are read live, as a player sees them)."""
    seen = doctrine.front_seen(doc, world, enemy)
    border = {e["province_id"] for e in (doc.get("_ext") or {}).get("enemy_border", [])
              if (e.get("controller") or {}).get("tag") == enemy}
    empty = {p for p in border if not seen.get(p)}
    out, done = [], set()
    for p in sorted(empty):
        if p in done:
            continue
        comp, stack = set(), [p]
        while stack:
            q = stack.pop()
            if q in comp:
                continue
            comp.add(q)
            stack += [n for n in mg.land_neighbours(q) if n in empty and n not in comp]
        done |= comp
        if len(comp) >= GAP_MIN:
            out.append(sorted(comp))
    return sorted(out, key=len, reverse=True)


def detect(doc: dict, pview: dict, world, state: dict, paths: dict) -> list[dict]:
    now = doctrine.game_time(doc)
    table = doctrine.formation_table(doc, pview, state)
    holders = _holders(table)
    events: list[dict] = []
    aimed = {t for f in table.values() for t in _lines(f)}
    attacked = grab.offensive_enemies(doc)  # a front that is only defended has no campaign to slow down
    for enemy in doctrine.attack_targets(doc):
        if enemy not in attacked:
            continue
        mine = [f for f in holders if f["enemy"] == enemy]
        main = max(mine, key=lambda f: len(f["unit_ids"]), default=None)
        if not main:
            continue
        mkey = doctrine._target_key(main)
        front = doctrine._front_of(doc, main, paths) or []
        # 1. the campaign slows down: earlier than the rules' own stall (5 days / 2 points)
        h = (state.get("progress") or {}).get(enemy) or []
        old = [p for t, p in h if now and (now - datetime.fromisoformat(t)).days >= EARLY_STALL_DAYS]
        opened = bool(h) and now is not None and \
            (now - datetime.fromisoformat(h[0][0])).days >= doctrine.OPENING_GRACE_DAYS
        if opened and old and h[-1][1] - old[-1] < EARLY_STALL_GAIN and _cool(state, f"slow:{enemy}", now):
            gain = round(h[-1][1] - old[-1], 1)
            cands = doctrine._vp_targets(doc, world, enemy, front, exclude=aimed, n=2)
            opts = [{"id": 0, "text": "维持现有箭头（规则默认：5 天进度不足 2 点时自动加一支箭头打剩下最划算的胜利点）",
                     "effect": {"kind": "keep"}}]
            for c in cands:
                opts.append({"id": len(opts), "text": f"{main['name']} 加一支箭头打 {_vp_text(c)}，原有箭头保留",
                             "effect": {"kind": "add_line", "formation": mkey, "target": c["province_id"]}})
            for c in cands[:1]:
                opts.append({"id": len(opts), "text": f"{main['name']} 删掉现有箭头，全部改打 {_vp_text(c)}",
                             "effect": {"kind": "retarget", "formation": mkey, "target": c["province_id"]}})
                blk = _block(doc, main, c["province_id"], enemy)
                ready = _ready(doc, [blk], ASSAULT_SIZES[1]) if blk is not None else None
                if ready:
                    opts.append({"id": len(opts), "text": f"另调 {ready[1]} 个师，集中进攻通往 {c['province_id']} 的方向上"
                                                          f"挡路的敌方省份 {blk}",
                                 "effect": {"kind": "assault_block", "formation": main["id"], "line_target": c["province_id"],
                                            "enemy": enemy, "divisions": ready[1], "hours": 72}})
            cities = [r for r in focus.outlook(doc, state, world, doctrine.defensive_units(doc, pview, state))
                      if r["enemy"] == enemy]
            for r in cities[:EFFORT_CHOICES]:
                opts.append({"id": len(opts), "text": f"把集中突破的重点放在 {_city_text(r)}：{EFFORT_HOURS // 24} 天内"
                                                      f"有空的和多余的师优先派去，箭头不变",
                             "effect": {"kind": "effort", "target": r["province_id"], "hours": EFFORT_HOURS}})
            events.append({"id": f"slow:{enemy}", "kind": "攻势放缓",
                           "text": f"对 {enemy} 的投降进度 {EARLY_STALL_DAYS} 天只涨了 {gain} 点（现在 {h[-1][1]}%）",
                           "facts": {"主力": main["name"], "现有箭头": _lines(main), "主力各师状态": _use(pview, main["id"]),
                                     "剩下的城市": [_city_text(r) for r in cities[:5]]},
                           "options": opts, "default": 0})
        # 2. a gap in the enemy line
        for g in _gaps(doc, enemy, world)[:1]:
            if not _cool(state, f"gap:{enemy}", now):
                break
            vps = doctrine._vp_targets(doc, world, enemy, g, exclude=aimed, n=2)
            opts = [{"id": 0, "text": "不单独处理，交给作战计划", "effect": {"kind": "keep"}}]
            for c in vps:
                opts.append({"id": len(opts), "text": f"{main['name']} 加一支箭头，从缺口方向打 {_vp_text(c)}",
                             "effect": {"kind": "add_line", "formation": mkey, "target": c["province_id"]}})
            ready = _ready(doc, g, ASSAULT_SIZES[0])
            if ready:
                opts.append({"id": len(opts), "text": f"调附近能用的 {ready[1]} 个师立即冲进缺口（从 {ready[0]} 打起），扩大突破",
                             "effect": {"kind": "assault", "target": ready[0], "divisions": ready[1], "hours": 48}})
            if len(opts) > 1:  # nothing to choose: not asked
                events.append({"id": f"gap:{enemy}", "kind": "出现缺口",
                               "text": f"{enemy} 与我方接壤的省份中有 {len(g)} 个相连的省没有看到守军：{g[:8]}",
                               "facts": {}, "options": opts, "default": 0})
    # 3. where to encircle: the campaign's next operation
    if holders and _cool(state, "cut", now):
        cuts = focus.cuts(doc, state, world, doctrine.defensive_units(doc, pview, state), CUT_CHOICES)
        if cuts:
            opts = [{"id": 0, "text": f"规则选的：{_cut_text(cuts[0])}", "effect": {"kind": "keep"}, "cut": cuts[0]["cut"]}]
            opts += [{"id": n, "text": _cut_text(o), "effect": {"kind": "cut", "cut": o["cut"]}}
                     for n, o in enumerate(cuts[1:], 1)]
            opts.append({"id": len(opts), "text": f"{ASK_COOLDOWN_H // 24} 天内不做合围，这些师都用来打城市",
                         "effect": {"kind": "no_cut", "hours": ASK_COOLDOWN_H}})
            cities = focus.outlook(doc, state, world, doctrine.defensive_units(doc, pview, state))
            events.append({"id": "cut", "kind": "合围机会",
                           "text": f"敌方土地上有 {len(cuts)} 处可以切断敌军，选一处作为下一步的合围行动",
                           "facts": {"剩下的城市": [_city_text(r) for r in cities[:5]]}, "options": opts, "default": 0})
    # 4. enemy pockets
    top = (doc.get("_ext") or {}).get("topology") or {}
    for pk in top.get("enemy_pockets", []):
        if pk.get("owner") not in doctrine.attack_targets(doc):
            continue
        sample = pk.get("province_ids") or pk.get("sample") or []
        if not sample:
            continue
        key = f"pocket:{pk['owner']}:{min(sample)}"
        if not _cool(state, key, now, hours=10 ** 6):
            continue
        opts = [{"id": 0, "text": "交给作战计划（规则默认：面对包围圈的前线段会补一支打包围圈的箭头）",
                 "effect": {"kind": "keep"}}]
        got = 0
        for n in ASSAULT_SIZES:
            ready = _ready(doc, sample, n)
            if ready and ready[1] > got:
                got = ready[1]
                opts.append({"id": len(opts), "text": f"另调 {got} 个师集中进攻包围圈（从 {ready[0]} 打起），尽快歼灭",
                             "effect": {"kind": "assault", "target": ready[0], "divisions": got, "hours": 72}})
        if len(opts) < 2:  # nothing to choose: not asked
            continue
        events.append({"id": key, "kind": "包围圈形成",
                       "text": f"{pk['owner']} 有 {pk.get('provinces')} 个省被切断（例如 {sample[:4]}）",
                       "facts": {}, "options": opts, "default": 0})
    # 5. home provinces held by the enemy
    try:
        import decide_llm as dl
        lost = dl.home_lost(doc)
    except Exception:
        lost = []
    if lost and _cool(state, "home_lost", now, hours=48):
        opts = [{"id": 0, "text": "按规则夺回：每个失地派守军的两倍再加一个师（最多 6 个），附近不够就从五天路程内调（规则默认）", "effect": {"kind": "keep"}},
                {"id": 1, "text": "加大反击：每个失地最多派 12 个师", "effect": {"kind": "retake", "divisions": 12}}]
        events.append({"id": "home_lost", "kind": "本土失地", "text": f"本土有 {len(lost)} 个省被敌军占领：{lost[:8]}",
                       "facts": {}, "options": opts, "default": 0})
    # 6. a week without a question: execution mode and air force
    if not events and _cool(state, "review", now, hours=REVIEW_EVERY_H) and state.get("asked"):
        opts = [{"id": 0, "text": "维持现状（规则默认）", "effect": {"kind": "keep"}}]
        for f in holders:
            for m in ("rush", "careful"):
                if f.get("execution_type") and f["execution_type"] != m:
                    opts.append({"id": len(opts), "text": f"{f['name']} 的执行模式改为 {m}",
                                 "effect": {"kind": "mode", "formation": doctrine._target_key(f), "mode": m}})
        air_id = (state.get("air") or {}).get("leader_id")
        air_now = next((f for f in table.values() if not f["is_group"] and f.get("leader_id") == air_id), None) \
            if air_id is not None else None
        armies = [f for f in table.values() if not f["is_group"] and f["role"] == "offensive" and f["unit_ids"]]
        armies.sort(key=lambda f: -(_use(pview, f["id"]).get("attacking") or 0))
        for f in armies[:2]:
            if f.get("leader_id") != (state.get("air") or {}).get("leader_id"):
                opts.append({"id": len(opts), "text": f"空军改为支援 {f['name']}（现在 {_use(pview, f['id']).get('attacking', 0)} 个师在进攻）",
                             "effect": {"kind": "air", "leader_id": f.get("leader_id")}})
        if len(opts) > 1:
            facts = {"空军现在支援": f"{air_now['name']}（{_use(pview, air_now['id']).get('attacking', 0)} 个师在进攻）"
                     if air_now else "还没有分配"}
            events.append({"id": "review", "kind": "例行检查", "text": "一周没有大事，检查执行模式和空军配置",
                           "facts": facts, "options": opts, "default": 0})
    return events


def _progress(doc: dict, key: str) -> dict:
    """Surrender progress of the enemy a question is about, or of every enemy attacked now."""
    tags = [key.split(":")[1]] if ":" in key else doctrine.attack_targets(doc)
    rows = (doc.get("_ext") or {}).get("surrender") or {}
    return {t: rows[t]["progress_pct"] for t in tags if (rows.get(t) or {}).get("progress_pct") is not None}


def remember(doc: dict, state: dict, q: dict, option: dict) -> None:
    """Keep what was chosen on a question and how the campaign stood then (a pocket is asked about only once)."""
    if q["id"].startswith("pocket:"):
        return
    rows = state.setdefault("choices", {}).setdefault(q["id"], [])
    eff = option.get("effect") or {}
    rows.append({"at": state.get("last"), "text": option["text"], "target": eff.get("target"), "cut": eff.get("cut") or option.get("cut"),
                 "progress": _progress(doc, q["id"])})
    del rows[:-REMEMBER]


def earlier(doc: dict, state: dict, q: dict, world=None) -> list[str]:
    """The last answers to the same question in words, with what came of them. (Japan, hybrid run 1, 2026-12-25: the
    same city five provinces away was chosen five times in three weeks; nothing told the commander that he had already
    tried it and that nothing had moved.)"""
    me = ((doc.get("meta") or {}).get("player_country") or {}).get("tag")
    now, out = _progress(doc, q["id"]), []
    for r in (state.get("choices") or {}).get(q["id"]) or []:
        held = world.controller_tag(r["target"]) if world is not None and type(r.get("target")) is int else None
        end = "" if held is None else "；目标已拿下" if held == me else "；目标到现在还没有拿下"
        if r.get("cut") and world is not None:
            left = [p for p in r["cut"] if world.controller_tag(p) != me]
            end = f"；切断线 {len(r['cut'])} 个省里还有 {len(left)} 个没有拿下" if left else "；切断线已全部拿下"
        moved = "，".join(f"{t} {p}% → {now[t]}%" for t, p in (r.get("progress") or {}).items() if t in now and (p or now[t]))
        out.append(f"{str(r.get('at'))[5:13].replace('T', ' ')}时选了：{r['text']}{end}" + (f"；投降进度从那时到现在：{moved}" if moved else ""))
    return out


def situation(doc: dict, pview: dict, state: dict, world=None) -> dict:
    """The fixed summary sent with every question (the fields hybrid_prompt.md describes)."""
    table = doctrine.formation_table(doc, pview, state)
    gt = (doc.get("meta") or {}).get("game_time") or {}
    targets = doctrine.attack_targets(doc)
    out = {"date": f"{gt.get('year')}-{gt.get('month', 0):02d}-{gt.get('day', 0):02d} {gt.get('hour')}h",
           "player_instructions": cv.SCENARIO.get("instructions"),
           "surrender": {t: {"progress_pct": r.get("progress_pct"), "units_still_needed": r.get("units_still_needed")}
                         for t, r in ((doc.get("_ext") or {}).get("surrender") or {}).items() if t in targets},
           "surrender_history": {t: [[x[0][5:13], x[1]] for x in h[-8:]]
                                 for t, h in (state.get("progress") or {}).items() if t in targets},
           "formations": []}
    for f in table.values():
        if not f["unit_ids"]:
            continue
        out["formations"].append({"name": f["name"], "kind": "army_group" if f["is_group"] else "army",
                                  "role": f["role"], "enemy": f["enemy"], "divisions": len(f["unit_ids"]),
                                  "use": _use(pview, f["id"]), "execution_type": f.get("execution_type"),
                                  "arrow_targets": _lines(f)})
    return out
