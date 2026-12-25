# read only: what the game's own capitulation check (0x729270) looks at, for the given countries (default: all with losses or a flag set)
import struct, sys
sys.path[:0] = ["calling", "scripts"]
sys.stdout.reconfigure(encoding="utf-8")
import live_trial as lt
s = lt.Session(check_sha=False); p = s.p; want = set(sys.argv[1:]); C = s.countries()
g = s.q(p.base + 0x33DD6B0)
print(s.clock(), "| 全局对象相同" if g == s.gs else "| 全局对象不同", "| 正在进行的和会", s.i32(g + 0x4e0 + 0x14))
for i, co in enumerate(C):
    tag = s.tag(i) if co else None
    if not tag: continue
    try:
        held, _, total, _ = struct.unpack("<4i", p.read(co + 0x1338, 16)); provinces = s.i32(co + 0x434)
        conf = p.read(co + 0x1458, 3); d = s.q(co + 0xf88); flag, wars = p.read(d + 0x328, 1)[0], s.i32(d + 0xa4); gone = p.read(co + 0x13d0, 1)[0]; occ = s.i32(co + 0xc); states = s.i32(co + 0x484)
    except Exception as e:
        continue
    if (want and tag in want) or (not want and (conf[:2] != b"\0\0" or occ or gone or flag or wars)):
        print(tag, "投降点", held, "/", total, "省", provinces, "和会标志", conf[:2].hex(), "主要国家", conf[2], "投降标志", flag, "在打的战争", wars, "已消失", gone, "+0xc", occ, "州", states)
