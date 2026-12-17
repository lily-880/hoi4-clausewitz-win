"""Events on which the hybrid commander asks the language model, with the options the rules
prepare for each (2026-12-17, records/claude_c13). Generic: every option is built from the staff's
numbers; the default option is what the rule commander would do anyway.

Each event: {"id", "kind", "text", "facts", "options": [{"id", "text", "effect"}], "default"}.
Effects (applied by decide_hybrid through the rule state, then carried out by the doctrine):
  {"kind": "keep"}
  {"kind": "retarget", "formation": "leader:<id>", "target": pid}
  {"kind": "assault", "target": pid, "divisions": n, "hours": h}
  {"kind": "mode", "formation": "leader:<id>", "mode": "rush|balanced|careful"}
  {"kind": "air", "leader_id": id}
"""
from __future__ import annotations

from datetime import datetime

import doctrine
import map_geometry as mg
import staff

STALL_ASK_DAYS = 5            # ask about a thrust this long without progress (rules act at 10)
ASK_COOLDOWN_H = 96           # the same question again only after this
REVIEW_EVERY_H = 168          # a general review when nothing else happened for a week
ASSAULT_SIZES = (6, 12)


def _days_since(text: str | None, now: datetime | None) -> int | None:
    if not text or now is None:
        return None
    try:
        return (now - datetime.strptime(text.split(" ")[0], "%Y-%m-%d")).days
    except ValueError:
        return None


def _cool(state: dict, key: str, now: datetime | None, hours: float = ASK_COOLDOWN_H) -> bool:
    last = (state.get("asked") or {}).get(key)
    return doctrine._hours_between(last, now) >= hours


def _use(pview: dict, fid: int) -> dict:
    for a in list(pview.get("armies", [])) + list(pview.get("army_groups", [])):
        if a.get("army_id") == fid:
            return a.get("divisions_use") or {}
    return {}


def _vp_option(doc, world, enemy, front, exclude=()) -> list[dict]:
    out = []
    for r in staff.best_remaining_targets(doc, enemy, front, n=6):
        pid = r["province_id"]
        if pid in exclude or world.controller_tag(pid) != enemy:
            continue
        out.append({"target": pid, "victory_points": r["victory_points"], "gain": r.get("surrender_gain_pct"),
                    "distance": r["distance"], "terrain": mg.terrain(pid)})
        if len(out) >= 3:
            break
    return out


def detect(doc: dict, pview: dict, world, state: dict, paths: dict) -> list[dict]:
    now = doctrine.game_time(doc)
    table = doctrine.formation_table(doc, pview, state)
    events: list[dict] = []
    targets = doctrine.attack_targets(doc)
    # 1. a thrust without progress
    for f in table.values():
        if f["role"] != "offensive" or not f["unit_ids"] or not doctrine.plan_holder(f, table):
            continue
        for x in f["fronts"]:
            for l in x.get("offensive_lines", []):
                if not l.get("path"):
                    continue
                days = _days_since(l.get("no_progress_since"), now)
                key = f"stall:{f['leader_id']}:{l['path'][-1]}"
                if days is None or days < STALL_ASK_DAYS or not (l.get("provinces_to_target") or 0) or \
                        not _cool(state, key, now):
                    continue
                front = (paths.get(f["id"]) or {}).get(x["plan_id"]) or doctrine._front_proxy(doc, f)
                cands = _vp_option(doc, world, f["enemy"], front, exclude={l["path"][-1]})
                opts = [{"id": 0, "text": f"维持现有进攻线，继续推进（规则默认；到 {doctrine.STALL_DAYS} 天仍无进展时自动改打价值最高的要地）",
                         "effect": {"kind": "keep"}}]
                for c in cands:
                    opts.append({"id": len(opts),
                                 "text": f"改打 {c['target']}（胜利点 {c['victory_points']}，拿下后投降进度 +{c['gain']}%，"
                                         f"地形 {c['terrain']}，离本部前线中心约 {c['distance']:.0f} 个地图单位）",
                                 "effect": {"kind": "retarget", "formation": doctrine._target_key(f), "target": c["target"]}})
                opts.append({"id": len(opts), "text": f"不改目标，调 {ASSAULT_SIZES[1]} 个师集中进攻挡在路上的敌方省份",
                             "effect": {"kind": "assault_block", "formation": f["id"], "line_target": l["path"][-1],
                                        "enemy": f["enemy"], "divisions": ASSAULT_SIZES[1], "hours": 72}})
                events.append({"id": key, "kind": "进攻停滞",
                               "text": f"{f['name']} 的进攻线（目标 {l['path'][-1]}）已 {days} 天没有推进，离目标还有 {l.get('provinces_to_target')} 个省",
                               "facts": {"formation": f["name"], "divisions": len(f["unit_ids"]), "use": _use(pview, f["id"]),
                                         "execution_type": f.get("execution_type")},
                               "options": opts, "default": 0})
    # 2. enemy pockets
    top = (doc.get("_ext") or {}).get("topology") or {}
    for pk in top.get("enemy_pockets", []):
        if pk.get("owner") not in targets:
            continue
        sample = (pk.get("province_ids") or pk.get("sample") or [])
        if not sample:
            continue
        key = f"pocket:{pk['owner']}:{min(sample)}"
        if not _cool(state, key, now, hours=10 ** 6):
            continue
        tgt = min(sample)
        opts = [{"id": 0, "text": "交给作战计划处理（规则默认：面对包围圈的前线段会自动进攻包围圈）", "effect": {"kind": "keep"}}]
        for n in ASSAULT_SIZES:
            opts.append({"id": len(opts), "text": f"另调 {n} 个师集中进攻包围圈（从 {tgt} 打起），尽快歼灭",
                         "effect": {"kind": "assault", "target": tgt, "divisions": n, "hours": 72}})
        events.append({"id": key, "kind": "包围圈形成",
                       "text": f"{pk['owner']} 有 {pk.get('provinces')} 个省被我方切断（例如 {sample[:4]}），周围我方省份 {pk.get('our_provinces_around')} 个",
                       "facts": {"pocket_provinces": pk.get("provinces")}, "options": opts, "default": 0})
    # 3. home provinces held by the enemy
    try:
        import decide_llm as dl
        lost = dl.home_lost(doc)
    except Exception:
        lost = []
    if lost:
        key = "home_lost:" + ",".join(str(x) for x in lost[:4])
        if _cool(state, key, now, hours=48):
            opts = [{"id": 0, "text": f"附近的师就地反击夺回（规则默认：每个失地 6 个师）", "effect": {"kind": "keep"}},
                    {"id": 1, "text": "加大反击：每个失地调 12 个师", "effect": {"kind": "retake", "divisions": 12}}]
            events.append({"id": key, "kind": "本土失地", "text": f"本土有 {len(lost)} 个省被敌军占领：{lost[:8]}",
                           "facts": {"lost": lost[:12]}, "options": opts, "default": 0})
    # 4. a week without being asked: general review (execution mode, air)
    if not events and _cool(state, "review", now, hours=REVIEW_EVERY_H) and state.get("asked"):
        opts = [{"id": 0, "text": "维持现状（规则默认）", "effect": {"kind": "keep"}}]
        off = [f for f in table.values() if f["role"] == "offensive" and doctrine.plan_holder(f, table) and f["unit_ids"]]
        for f in off:
            for m in ("rush", "balanced"):
                if f.get("execution_type") and f["execution_type"] != m:
                    opts.append({"id": len(opts), "text": f"{f['name']} 的执行模式改为 {m}",
                                 "effect": {"kind": "mode", "formation": doctrine._target_key(f), "mode": m}})
        armies = [f for f in table.values() if not f["is_group"] and f["role"] == "offensive" and f["unit_ids"]]
        armies.sort(key=lambda f: -(_use(pview, f["id"]).get("attacking") or 0))
        for f in armies[:2]:
            if f.get("leader_id") != (state.get("air") or {}).get("leader_id"):
                opts.append({"id": len(opts), "text": f"空军改为支援 {f['name']}（现有 {_use(pview, f['id']).get('attacking', 0)} 个师在进攻）",
                             "effect": {"kind": "air", "leader_id": f.get("leader_id")}})
        if len(opts) > 1:
            events.append({"id": "review", "kind": "例行检查", "text": "一周没有大事，检查执行模式和空军配置",
                           "facts": {}, "options": opts, "default": 0})
    return events


def situation(doc: dict, pview: dict, state: dict, world) -> dict:
    """The fixed summary sent with every question."""
    table = doctrine.formation_table(doc, pview, state)
    gt = (doc.get("meta") or {}).get("game_time") or {}
    out = {"date": f"{gt.get('year')}-{gt.get('month', 0):02d}-{gt.get('day', 0):02d} {gt.get('hour')}时",
           "surrender": {t: {"progress_pct": r.get("progress_pct"), "units_still_needed": r.get("units_still_needed")}
                         for t, r in ((doc.get("_ext") or {}).get("surrender") or {}).items()
                         if t in doctrine.attack_targets(doc)},
           "formations": []}
    for f in table.values():
        if not f["unit_ids"]:
            continue
        lines = [l["path"][-1] for x in f["fronts"] for l in x.get("offensive_lines", []) if l.get("path")]
        out["formations"].append({"name": f["name"], "kind": "集团军群" if f["is_group"] else "集团军",
                                  "role": "进攻" if f["role"] == "offensive" else "防守", "enemy": f["enemy"],
                                  "divisions": len(f["unit_ids"]), "use": _use(pview, f["id"]),
                                  "execution_type": f.get("execution_type"), "arrow_targets": lines})
    return out
