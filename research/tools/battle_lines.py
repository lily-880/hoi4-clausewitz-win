"""Who fights and who only waits: for every land battle of the running game with divisions of ours, the front line and the
reserve of both sides, as the game keeps them. Read only.

    python -I research/tools/battle_lines.py [seconds to repeat]

Divisions that arrive while a battle goes on enter its reserve and step into the front line by chance only, 2 % an hour
(REINFORCE_CHANCE); in the reserve they neither fight nor rest. (CLandCombatant: +0xe8 front, +0x100 reserve, +0x118
retreating; +0x20 all of them.)"""
import struct
import sys

sys.path[:0] = ["calling", "scripts"]
sys.stdout.reconfigure(encoding="utf-8")
import live_trial as lt  # noqa: E402


def handles(s, at):
    data, _, n = struct.unpack("<QII", s.p.read(at, 16))
    if not n or n > 256 or data < 0x10000:
        return []
    return [struct.unpack("<ii", s.p.read(q, 8))[1] for q in
            (ptr + 0x18 for ptr in struct.unpack(f"<{n}Q", s.p.read(data, 8 * n)))]


def battles(s):
    """combat id -> (province, {side: {"all", "front", "reserve", "retreat": [division ids]}})"""
    out = {}
    data, _, n = struct.unpack("<QII", s.p.read(s.gs + 0x268, 16))
    for cp in struct.unpack(f"<{n}Q", s.p.read(data, 8 * n)) if n else ():
        sp = cp + 0x10
        try:
            if s.i32(sp + 8) != 62:
                continue
            sides = {name: {part: handles(s, s.q(sp + off) + at) for part, at in
                            (("all", 0x20), ("front", 0xe8), ("reserve", 0x100), ("retreat", 0x118))}
                     for name, off in (("attacker", 0x18), ("defender", 0x20))}
            out[s.i32(sp + 0xc)] = (s.i32(s.q(sp + 0x28) + 0xa4), sides)
        except Exception:  # sea and air battles are in the same list
            continue
    return out


if __name__ == "__main__":
    s = lt.Session(check_sha=False)
    ours = set(s.own_divisions()) if hasattr(s, "own_divisions") else None
    print(s.clock())
    for cid, (pid, sides) in sorted(battles(s).items(), key=lambda x: x[1][0]):
        a, d = sides["attacker"], sides["defender"]
        print(pid, "进攻", len(a["all"]), "前排", a["front"], "预备", a["reserve"], "撤", len(a["retreat"]),
              "｜防守", len(d["all"]), "前排", len(d["front"]), "预备", len(d["reserve"]), "撤", len(d["retreat"]))
