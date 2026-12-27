"""What we lose and what he loses in organisation where we defend, by terrain and river, and by the size of our
divisions: python -I research/tools/exchange.py <first stamp-last stamp> ... (one pair for each game)"""
import json, sys
from collections import defaultdict
from pathlib import Path
sys.stdout.reconfigure(encoding="utf-8")
sys.path[:0] = [str(Path(__file__).resolve().parents[2] / "calling")]
import map_geometry as mg  # noqa: E402
per = defaultdict(lambda: [0.0, 0.0, 0.0, 0.0])
for g, span in enumerate(sys.argv[1:]):
    a, b = span.split("-"); prev = {}
    for f in sorted(Path("research/claude_live").glob("tick_*_capture.json")):
        if not a <= f.name[5:20] <= b: continue
        c = json.loads(f.read_text(encoding="utf-8")); w = c["observation"]["world"]; U = {u["unit_id"]: u for u in w["own_units"]}; vis = {u["unit_id"]: u["province_id"] for u in w.get("visible_units") or []}; now = {}
        for q in w["combats"]:
            if not any(i in U for i in q["defender_unit_ids"]): continue
            s = q.get("casualties") or {}; p, o, e = q["province_id"], s.get("our_org_loss") or 0, s.get("enemy_org_loss") or 0
            fr = [vis[i] for i in q["attacker_unit_ids"] if i in vis]; r = sum(mg.river(p, x) == 2 for x in fr) / len(fr) if fr else None; r1 = sum(mg.river(p, x) >= 1 for x in fr) / len(fr) if fr else None
            o0, e0 = prev.get(q["combat_id"], (0, 0)); now[q["combat_id"]] = (o, e); n, m = len(q["attacker_unit_ids"]), sum(i in U for i in q["defender_unit_ids"])
            riv = "大河" if r is not None and r >= .5 else "小河" if r1 is not None and r1 >= .5 else "无河" if r is not None else "?"
            for k in (("地", mg.terrain(p), riv), ("地", mg.terrain(p), "合计"), ("比", mg.terrain(p) == "urban", min(4, int(n / max(1, m))))):
                v = per[k]; v[0] += o - o0; v[1] += e - e0; v[2] += n / 2; v[3] += m / 2
        prev = now
def line(name, v): return f"{name:22s} 我损 {v[0]:6.0f} 敌损 {v[1]:6.0f} 比 {v[0] / max(1, v[1]):5.2f}  每敌师每天 我损 {v[0] / max(.5, v[2]):5.2f} 敌损 {v[1] / max(.5, v[2]):5.2f}  我 {v[3]:.0f} 敌 {v[2]:.0f} 师天"
for k in sorted((k for k in per if k[0] == "地"), key=str): print(line(f"{k[1]} {k[2]}", per[k]))
for k in sorted((k for k in per if k[0] == "比"), key=str): print(line(f"{'城' if k[1] else '野'} 敌/我 {k[2]}+", per[k]))


per = defaultdict(lambda: [0.0] * 5)  # the same by the size of ours, only battles whose front line is all of one size
size = lambda u: (u.get("strength") or {}).get("current") or 0
def klass(ids, full): 
    s = {("大" if full[i] >= 180 else "中" if full[i] >= 110 else "小") for i in ids}
    return s.pop() if len(s) == 1 else None
for span in sys.argv[1:]:
    a, b = span.split("-"); prev, full, open_ = {}, {}, {}
    for f in sorted(Path("research/claude_live").glob("tick_*_capture.json")):
        if not a <= f.name[5:20] <= b: continue
        c = json.loads(f.read_text(encoding="utf-8")); w, x, t = c["observation"]["world"], c["commander_ext"], c["observation"]["meta"]["game_time"]; U = {u["unit_id"]: u for u in w["own_units"]}
        for i, u in U.items(): full.setdefault(i, size(u))
        now = {}
        for q in w["combats"]:
            ids = [i for i in q["defender_unit_ids"] if i in U]
            if not ids: continue
            r = x.get("combat_reserves") or {}; res = set((r.get(str(q["combat_id"])) or r.get(q["combat_id"]) or {}).get("defender") or []); fr = [i for i in ids if i not in res] or ids
            s = q.get("casualties") or {}; o, e = s.get("our_org_loss") or 0, s.get("enemy_org_loss") or 0; o0, e0 = prev.get(q["combat_id"], (0, 0)); now[q["combat_id"]] = (o, e); k = klass(fr, full)
            if not k: continue
            n, m = len(q["attacker_unit_ids"]), len(fr); g = "城" if mg.terrain(q["province_id"]) == "urban" else "野"; d = .5
            for key in ((g, k, "全部"), (g, k, f"敌/我{min(4, n // m)}")):
                v = per[key]; v[0] += o - o0; v[1] += e - e0; v[2] += n * d; v[3] += m * d; v[4] += 1
        prev = now
for k in sorted(per, key=lambda k: (k[0], k[2], k[1])):
    v = per[k]
    if v[4] >= 8: print(f"{k[0]} {k[1]}师 {k[2]:6s} 样本 {v[4]:4.0f}  每敌师每天我损 {v[0] / v[2]:5.2f}  我每师每天 损失 {v[0] / v[3]:5.2f} 打掉敌 {v[1] / v[3]:5.2f}  交换比 {v[0] / max(1, v[1]):5.2f}")
