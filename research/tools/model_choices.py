# What the model was asked and chose in a hybrid run: model_choices.py <first> <last> [short]
import json, sys
from collections import Counter
from pathlib import Path
sys.stdout.reconfigure(encoding="utf-8")
R = Path("research/claude_live/hybrid"); a, b = sys.argv[1:3]; short = "short" in sys.argv; n = other = silent = 0; kinds = Counter(); tok = [0, 0]; dev_k = Counter()
for f in sorted(R.glob("hybrid_*.json")):
    s = f.name[7:22]
    if not a <= s <= b: continue
    d = json.loads(f.read_text(encoding="utf-8")); g = d["game"]; q = {x["id"]: x for x in d.get("questions") or []}
    for c in d.get("choices") or []:
        x = q.get(c.get("event_id")) or {}; n += 1; k = x.get("kind"); kinds[k] += 1; dev = c.get("option") != x.get("default"); other += dev; silent += c.get("source") != "model"
        if dev: dev_k[k] += 1
        t = next((o["text"] for o in x.get("options") or [] if o["id"] == c.get("option")), "")
        if not short: print(f"{g['month']}-{g['day']} {g['hour']:02d}", c.get("event_id"), f"选 {c.get('option')}（默认 {x.get('default')}）", "★" if dev else "", c.get("source"), t[:70], "｜", (c.get("reason") or "")[:120])
    for u in [(y.get("usage") or {}) for y in (d.get("model_call") or {}).get("attempts") or []]: tok[0] += u.get("prompt_tokens") or 0; tok[1] += u.get("completion_tokens") or 0
print(n, "题，偏离默认", other, "，没有得到回答", silent, "；按类型", dict(kinds), "，偏离的", dict(dev_k), "词元", tok)
