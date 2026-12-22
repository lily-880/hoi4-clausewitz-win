"""Focus targets per beat of the rules/hybrid logs since a stamp, and who controls them a beat later."""
import json, sys, glob
from pathlib import Path
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
since = sys.argv[1]; kind = sys.argv[2] if len(sys.argv) > 2 else "rules"
fs = [f for f in sorted(glob.glob(f"research/claude_live/{kind}/{kind}_*.json")) if Path(f).stem.split("_", 1)[1] >= since]
for f in fs:
    d = json.load(open(f, encoding="utf-8")); g = d.get("game") or {}
    fo = d.get("focus") or []
    print(f"{g.get('month')}-{g.get('day')} {g.get('hour')}h 计划命令{len(d.get('plan_orders') or [])} 逐师{len(d.get('unit_orders') or [])} 剔除{len(d.get('dropped') or [])}")
    for r in fo:
        print(f"     {r['target']:>6} 价值{r['value']:<6} 守{r['defenders']} 敌组织{r['enemy_org']:<4} 加{r['added']} 靠拢{r['moving_up']} 方向{r['directions']} 系数{r['pace']} 还需{r['days'][0]}→{r['days'][1]}天")
