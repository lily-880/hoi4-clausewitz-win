"""Order of battle: theatres, armies (COrdersGroup), army groups (CArmyGroup),
leaders, plans (COrderInstance) and the commands that change them.

Read side and command layouts come from the t192/t193/t198 live research on
1.19.5 (records in research/t19x_checkpoint.md):
  country +0x168  theatres (CTheatre*), handle {67, id}
    theatre +0x68  divisions (CArmy*), +0x80 armies, +0x98 army groups, +0xC8 theater groups
  COrdersGroup / CArmyGroup: handle {53, id} at +0x8; name msvc string +0x160;
    +0x50 members (interface ptr; CArmy = ptr - 0xB8), +0x88 leader (CArmyLeader*),
    +0x98 / +0xB0 / +0xC8 COrderInstance* arrays, +0x1B8 parent CArmyGroup* (army)
  CArmyGroup +0x230 child armies
  CArmy +0xC0 its COrdersGroup*
  country +0xFF0 -> +0x70 leaders (CArmyLeader*, handle {4713, id} at +0x8),
    leader +0x1048 assignment handle {53, group id}
  COrderInstance +0x244 id, +0x30 type, +0x70 path (u32 provinces), +0x210 scheduled
    members, +0x248 can_execute, +0x258 seed edge (NewRoot)

Commands (factory RVA, object size, vtable RVA, IsValid RVA):
  COrderGroupCommand     0x18D0140 0x60 0x2A84560 0x18DF050  create army
      +0x28 flag 0, +0x30 vector<handle{0x33,unit}>, +0x48 theatre {67,id}, +0x50/+0x58 0
      (2026-12-22, from its Execute 0x18D6560: +0x50 {53,id} = put the divisions into that existing
      army instead of a new one; +0x58 {53,id} = put the new army into that army group at once)
  CArmyGroupCommand      0x18CF780 0x80 0x2A846E0 0x18DDFE0  create army group
      +0x28 theatre {67,id}, +0x30 vector<handle{53,army}>, +0x48 stride-24 array 0, +0x60 0
  CSetArmyLeaderCommand  0x18D0C10 0x40 0x2A85E20 0x18E0540  appoint
      +0x28 leader {4713,id}, +0x30 group {53,id}, +0x38 deploy_hq 0
  COrderNewRootCommand   0x18D0440 0x70 0x2A856A0 0x18DF5E0  new root plan (front line)
      +0x28 group {53,id}, +0x48/+0x4C seed edge (own province, enemy province)
"""
from __future__ import annotations

import struct
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

T_UNIT, T_GROUP, T_THEATRE, T_LEADER = 0x33, 53, 67, 4713

CMD = {
    "group": dict(factory=0x18D0140, size=0x60, vt=0x2A84560, isvalid=0x18DF050),
    # COrderAssignCommand: +0x28 vector of unit handles, +0x40 army {T_GROUP,id}, +0x48 u32 plan id,
    # +0x4C u8 "the plan with the fewest divisions". Execute 0x18D4220 first adds the divisions to the army
    # (0xC45630), then puts them on the plan if there is one. (COrderGroupCommand always makes a new army;
    # its +0x50 only says next to which one it is listed.)
    "assign": dict(factory=0x18CFD10, size=0x50, vt=0x2A84CE0, isvalid=0x18DE970),
    "army_group": dict(factory=0x18CF780, size=0x80, vt=0x2A846E0, isvalid=0x18DDFE0),
    "leader": dict(factory=0x18D0C10, size=0x40, vt=0x2A85E20, isvalid=0x18E0540),
    "new_root": dict(factory=0x18D0440, size=0x70, vt=0x2A856A0, isvalid=0x18DF5E0),
    # IsValid 0x18DF550: +0x28 group handle, +0x30 optional handle, +0x50 path (size +0x5C),
    # +0x68 parent plan id (must exist in the group's instance tree), +0x6D/+0x6E flags not both set
    "new_front": dict(factory=0x18D03B0, size=0x70, vt=0x2A853A0, isvalid=0x18DF550),
    # +0x28 group, +0x30 plan id, +0x34 execute (1) / stop (0), +0x35 flag
    "execute": dict(factory=0x18D00E0, size=0x38, vt=0x2A85D60, isvalid=0x18DEFB0),
    # +0x28 group, +0x30 plan id (any plan of that group, e.g. an offensive line)
    "delete": dict(factory=0x18D0010, size=0x38, vt=0x2A84C20, isvalid=0x18DEF50),
    # CPromoteUnitLeaderCommand: +0x28 leader {4713,id}. Execute 0x13FD0F0 turns a general
    # (CArmyLeader+0xE7C == 1) into a field marshal; costs command power.
    "promote": dict(factory=0x13FB150, size=0x30, vt=0x2A2DDA0, isvalid=0x1400CA0),
    # CSetOrderGroupExecutionTypeCommand (2026-11-27): +0x28 group {T_GROUP,id}, +0x30 u32 mode,
    # written to group +0x1A4 (0 careful, 1 balanced, 2 rush; UI texts PLAN_EXECUTE_*); on an
    # army group (+0x39) also to each army (+0x230). The user's 26-day demo used rush; plans
    # the commander created stayed balanced (40 days for the same deployment).
    "execution_type": dict(factory=0x18D0D40, size=0x38, vt=0x2A84320, isvalid=0x18DE360),
    # CSetOrderGroupCohesionTypeCommand: same layout, written to group +0x1A8
    # (0 loose, 1 balanced, 2 strict, 3 immobile; UI texts PLAN_COHESION_*). The user's groups
    # were balanced, groups the commander created stayed loose.
    "cohesion_type": dict(factory=0x18D0CE0, size=0x38, vt=0x2A843E0, isvalid=0x18DE360),
    # CSetOrderGroupMotorizationCommand (2026-12-22): +0x28 group {T_GROUP,id}, +0x30 u8 priority,
    # written by Execute 0x18DB840 to group +0x38 and, for an army group (+0x39 set), to each of its
    # armies (+0x230) and their divisions. Game text ARMY_MOTORIZATION_PRIORITY: out of supply range,
    # the hubs of this army get trucks from the stock first, which carries supply further (defines:
    # hub flow 2.8, + 2.2 when fully motorized, 60 trucks a hub). Three levels; the default "low"
    # uses no trucks at all, and every army of ours stood on it until 2026-12-22.
    "motorization": dict(factory=0x18D0E70, size=0x38, vt=0x2A841A0, isvalid=0x18DE360),
    # CTriggerAbilityCommand (2026-12-22): +0x28 u32 index of our country, +0x30 std::string name of
    # the ability (common/abilities), +0x50 vector of leader handles, +0x68 optional pointer 0, +0x70 u8
    # 0 = start / 1 = cancel. IsValid only looks at the name and that the leaders exist; Execute asks
    # 0x7254D0 (allowed, enough command power, not running yet) and drops the order silently when that
    # fails, so ability() compares the command power before and after.
    "ability": dict(factory=0x11DA560, size=0x78, vt=0x2A12F88, isvalid=0x11F3F10),
}
EXECUTION_TYPES = {"careful": 0, "balanced": 1, "rush": 2}
MOTORIZATION = {"low": 0, "medium": 1, "high": 2}  # how far an army may take trucks for its supply
COHESION_TYPES = {"loose": 0, "balanced": 1, "strict": 2, "immobile": 3}


def promote(leader_id: int, live=True) -> dict:
    return post("promote", [(0x28, struct.pack("<II", T_LEADER, leader_id))], [], live)


def delete_plan(group_id: int, plan_id: int, live=True) -> dict:
    return post("delete", [(0x28, struct.pack("<II", T_GROUP, group_id)), (0x30, struct.pack("<I", plan_id))],
                [], live)


def _ptr(x):
    return type(x) is int and 0x10000 < x < 0x7FFFFFFFFFFF


class Reader:
    def __init__(self, session):
        self.s = session
        self.p = session.p
        self._cls = {}

    def q(self, a):
        return struct.unpack("<Q", self.p.read(a, 8))[0]

    def u32(self, a):
        return struct.unpack("<I", self.p.read(a, 4))[0]

    def arr(self, a, bound=4096):
        data, cap, size = struct.unpack("<QII", self.p.read(a, 16))
        if not (0 <= size <= cap <= bound) or (size and not _ptr(data)):
            return []
        return list(struct.unpack("<" + "Q" * size, self.p.read(data, 8 * size))) if size else []

    def u32arr(self, a, bound=4096):
        data, cap, size = struct.unpack("<QII", self.p.read(a, 16))
        if not (0 <= size <= cap <= bound) or (size and not _ptr(data)):
            return []
        return list(struct.unpack("<" + "I" * size, self.p.read(data, 4 * size))) if size else []

    def cls(self, a):
        from gamestate import _rtti_name_from_vtable
        if not _ptr(a):
            return None
        try:
            vt = self.q(a) - self.p.base
        except OSError:
            return None
        if not 0 < vt < 0x4000000:
            return None
        if vt not in self._cls:
            try:
                self._cls[vt] = _rtti_name_from_vtable(self.s.pe, vt)
            except Exception:
                self._cls[vt] = None
        return self._cls[vt]

    def string(self, a):
        blob = self.p.read(a, 32)
        n, cap = struct.unpack_from("<QQ", blob, 16)
        if not 0 <= n <= 1024 or cap < n:
            return None
        raw = blob[:n] if cap <= 15 else self.p.read(struct.unpack_from("<Q", blob)[0], n)
        return raw.decode("utf-8", "replace")

    def handle(self, a):
        return struct.unpack("<II", self.p.read(a + 0x8, 8))

    def instance(self, ip, depth=0):
        row = {"plan_id": self.u32(ip + 0x244), "type": self.u32(ip + 0x30),
               "path": self.u32arr(ip + 0x70), "can_execute": self.p.read(ip + 0x248, 1)[0],
               "seed": list(struct.unpack("<II", self.p.read(ip + 0x258, 8))),
               "members": len(self.arr(ip + 0x210)), "class": self.cls(ip),
               "flag_299": self.p.read(ip + 0x299, 1)[0]}
        # +0x210: member interfaces; the division (CArmy) is at ptr - 0xB8, its id at +0x1C
        # (read on a running game 2026-12-17: all 104 members of a plan resolved to known divisions)
        row["member_ids"] = [self.u32(m - 0xB8 + 0x1C) for m in self.arr(ip + 0x210) if _ptr(m)]
        # +0x1F8: the type-1 instances built with each front segment; the divisions hang on THESE.
        # Executing only the root (+0x248) leaves them at 0 and nobody attacks (exam 3, 2026-11-25).
        subs = [c for c in self.arr(ip + 0x1F8, 64) if _ptr(c)]
        row["sub_executing"] = [self.p.read(c + 0x248, 1)[0] for c in subs]
        row["sub_members"] = [len(self.arr(c + 0x210)) for c in subs]
        if depth < 4:  # +0x2D0 children (front segments / offensive lines), +0x2B8 parents
            row["children"] = [self.instance(c, depth + 1) for c in self.arr(ip + 0x2D0, 256) if _ptr(c)]
        return row

    def group(self, gp):
        t, gid = self.handle(gp)
        lp = self.q(gp + 0x88)
        members = []
        for mp in self.arr(gp + 0x50):
            ap = mp - 0xB8
            if self.cls(ap) == ".?AVCArmy@@":
                members.append(self.u32(ap + 0x1C))
        plans = []
        for off in (0x98, 0xB0, 0xC8):
            for ip in self.arr(gp + off, 256):
                if _ptr(ip):
                    plans.append(dict(self.instance(ip), slot=hex(off)))
        mode = self.u32(gp + 0x1A4)  # plan execution type (CSetOrderGroupExecutionTypeCommand)
        row = {"id": gid, "handle_type": t, "class": self.cls(gp), "name": self.string(gp + 0x160),
               "execution_type": {0: "careful", 1: "balanced", 2: "rush"}.get(mode, mode),
               "cohesion_type": {0: "loose", 1: "balanced", 2: "strict", 3: "immobile"}.get(
                   self.u32(gp + 0x1A8), self.u32(gp + 0x1A8)),
               "supply_trucks": {v: k for k, v in MOTORIZATION.items()}.get(self.p.read(gp + 0x38, 1)[0]),
               "leader_id": self.handle(lp)[1] if _ptr(lp) else None,
               "unit_ids": members, "plans": plans}
        if row["class"] == ".?AVCArmyGroup@@":
            row["army_ids"] = [self.handle(x)[1] for x in self.arr(gp + 0x230, 256) if _ptr(x)]
        else:
            parent = self.q(gp + 0x1B8)
            row["army_group_id"] = self.handle(parent)[1] if _ptr(parent) else None
        return row

    def theatres(self):
        out = []
        for tp in self.arr(self.s.country + 0x168, 64):
            if not _ptr(tp):
                continue
            t, tid = self.handle(tp)
            out.append({"id": tid, "handle_type": t, "name": self.string(tp + 0x18),
                        "unit_ids": [self.u32(a + 0x1C) for a in self.arr(tp + 0x68) if _ptr(a)],
                        "armies": [self.group(g) for g in self.arr(tp + 0x80, 256) if _ptr(g)],
                        "army_groups": [self.group(g) for g in self.arr(tp + 0x98, 256) if _ptr(g)],
                        "theater_groups": len(self.arr(tp + 0xC8, 256))})
        return out

    def leaders(self):
        cc = self.q(self.s.country + 0xFF0)
        out = []
        for lp in self.arr(cc + 0x70, 1024):
            if not _ptr(lp):
                continue
            t, lid = self.handle(lp)
            at = struct.unpack("<II", self.p.read(lp + 0x1048, 8))
            # rank: the game's own triggers read CArmyLeader+0xE7C —
            # CIsFieldMarshal (0x4610a0) tests == 0, CIsCorpsCommander (0x460d80) tests == 1
            role = struct.unpack("<i", self.p.read(lp + 0xE7C, 4))[0]
            # (+0xE74 is -1 for generals and 5 for every field marshal, including freshly promoted
            # ones; it is not an availability flag.)
            out.append({"leader_id": lid, "handle_type": t, "key": self.string(lp + 0x20),
                        "rank": {0: "field_marshal", 1: "general"}.get(role, f"unknown_{role}"),
                        "assigned_group": at[1] if at[0] == T_GROUP else None})
        return out


def addresses_fit(read, spec: dict) -> bool:
    """Do the addresses of a command belong together in the running game? The factory must load the vtable
    and the vtable's slot 9 must be the check. Calling a wrong address crashes the game (2026-12-22: a factory
    taken from a table of an older version). `read(rva, n)` reads the program's image."""
    code = read(spec["factory"], 256)
    loads = any(code[i:i + 3] in (b"\x48\x8d\x05", b"\x48\x8d\x0d", b"\x48\x8d\x15")
                and spec["factory"] + i + 7 + struct.unpack_from("<i", code, i + 3)[0] == spec["vt"]
                for i in range(len(code) - 7))
    end = code.find(b"\xc3\xcc")
    return loads and (end < 0 or end > 16) and read(spec["isvalid"], 1)[0] not in (0xCC, 0x00)


def post(kind: str, fields: list[tuple[int, bytes]], vectors: list[tuple[int, list[tuple[int, int]]]] = (),
         live: bool = True, strings: list[tuple[int, str]] = ()) -> dict:
    """Build one command with the game's own factory, fill fields, IsValid, then
    one gated Post. Buffers come from the game's ucrt malloc and are never freed
    (freeing posted buffers crashed the game before). Requires the game paused."""
    import os
    import time
    sys.path.insert(0, str(HERE.parent / "scripts"))
    import live_trial as lt
    import move_order as mo
    import post_abi
    from config import allow_post

    spec = CMD[kind]
    s = lt.Session(check_sha=False)
    clk = s.clock()
    rep = {"kind": kind, "clock": clk}
    if clk.get("pause") != 1:
        return dict(rep, ok=False, stop="NOT_PAUSED")
    pid, base = s.pid, s.p.base
    slot9 = struct.unpack("<Q", s.p.read(base + spec["vt"] + 72, 8))[0] - base
    if slot9 != spec["isvalid"] or not addresses_fit(lambda rva, n: s.p.read(base + rva, n), spec):
        return dict(rep, ok=False, stop="ADDRESSES_DO_NOT_FIT")
    made = mo._remote(pid, base + spec["factory"], wait_ms=5000)
    cmd = made.get("rax") or 0
    if made.get("wait") != 0 or not _ptr(cmd):
        return dict(rep, ok=False, stop="FACTORY_FAIL")
    vt = struct.unpack("<Q", s.p.read(cmd, 8))[0] - base
    if vt != spec["vt"]:
        return dict(rep, ok=False, stop="FACTORY_VT_MISMATCH", vt=hex(vt))
    for off, handles in vectors:
        buf = mo._game_malloc(pid, max(16, 8 * len(handles)))
        mo._write(pid, buf, b"".join(struct.pack("<II", a, b_) for a, b_ in handles))
        mo._write(pid, cmd + off, struct.pack("<QII", buf, len(handles), len(handles)))
    for off, text in strings:  # std::string: up to 15 characters inside it, longer ones in a buffer of its own
        raw = text.encode("ascii")
        if len(raw) <= 15:
            mo._write(pid, cmd + off, raw.ljust(16, b"\0") + struct.pack("<QQ", len(raw), 15))
        else:
            cap = len(raw) | 15
            buf = mo._game_malloc(pid, cap + 1)
            mo._write(pid, buf, raw.ljust(cap + 1, b"\0"))
            mo._write(pid, cmd + off, struct.pack("<QQQQ", buf, 0, len(raw), cap))
    for off, data in fields:
        mo._write(pid, cmd + off, data)
    # IsValid(this, std::string* reason): with a failing check the game writes the reason through
    # rdx; left unset it held a stale register value and the write crashed the game seconds later
    # (2026-11-27, CLearnTraitCommand). A null rdx makes it return false without writing.
    valid = mo._remote(pid, base + spec["isvalid"], {"rcx": cmd, "rdx": 0}, wait_ms=5000)
    ok_valid = valid.get("wait") == 0 and (valid.get("rax") or 0) & 0xFF == 1
    rep["isvalid"] = ok_valid
    if not ok_valid or not live:
        return dict(rep, ok=False if not ok_valid else True, stop=None if ok_valid else "ISVALID_FALSE", posted=False)
    if s.clock().get("pause") != 1:
        return dict(rep, ok=False, stop="UNPAUSED_BEFORE_POST")
    os.environ["CLAUSEWITZ_ALLOW_POST"] = "1"
    lt.MARKER.write_text("claude orbat: one gated Post on the user's test save.\n", encoding="utf-8")
    try:
        if not allow_post():
            return dict(rep, ok=False, stop="GATE_CLOSED")
        sess = struct.unpack("<Q", s.p.read(base + post_abi.G_SESSION, 8))[0]
        posted = mo._remote(pid, base + post_abi.FN_CMD_QUEUE_POST, {"rcx": sess, "rdx": cmd, "r8": 1}, wait_ms=8000)
    finally:
        os.environ.pop("CLAUSEWITZ_ALLOW_POST", None)
        if lt.MARKER.exists():
            lt.MARKER.unlink()
    time.sleep(0.5)
    rep["posted"] = posted.get("wait") == 0 and (posted.get("rax") or 0) & 0xFF == 1
    rep["ok"] = rep["posted"]
    return rep


def create_army(theatre_id: int, unit_ids: list[int], live=True, army_group_id: int | None = None) -> dict:
    """A new army of these divisions (they leave the army they were in), if wanted at once in an army group."""
    ag = struct.pack("<II", T_GROUP, army_group_id) if army_group_id else bytes(8)
    return post("group", [(0x28, bytes(8)), (0x48, struct.pack("<II", T_THEATRE, theatre_id)), (0x50, bytes(8) + ag)],
                [(0x30, [(T_UNIT, u) for u in unit_ids])], live)


def reassign(army_id: int, unit_ids: list[int], live=True, plan_id: int = 0, spread: bool = False) -> dict:
    """Put divisions into an existing army (they leave the army they were in) and, when it has plans, on
    the plan `plan_id` or, with `spread`, on the one with the fewest divisions."""
    return post("assign", [(0x40, struct.pack("<II", T_GROUP, army_id)), (0x48, struct.pack("<IB", plan_id, int(spread)))],
                [(0x28, [(T_UNIT, u) for u in unit_ids])], live)


def _live():
    sys.path.insert(0, str(HERE.parent / "scripts"))
    import live_trial as lt
    return lt.Session(check_sha=False)


def command_power(session=None) -> float:
    """Our command power (country +0x1F0, x 100000)."""
    s = session or _live()
    return struct.unpack("<q", s.p.read(s.country + 0x1F0, 8))[0] / 1e5


def active_abilities(session=None) -> list[dict]:
    """The leader abilities now running: country +0x15B8 rows of 0x58 bytes, count +0x15C4;
    +0 the ability (its name +0x70), +0x10 the leader."""
    s = session or _live()
    r = Reader(s)
    data, _, n = struct.unpack("<QII", s.p.read(s.country + 0x15B8, 16))
    out = []
    for k in range(n if n <= 200 and _ptr(data) else 0):
        ab, lead = r.q(data + 0x58 * k), r.q(data + 0x58 * k + 0x10)
        out.append({"ability": r.string(ab + 0x70) if _ptr(ab) else None,
                    "leader_id": r.handle(lead)[1] if _ptr(lead) else None})
    return out


def ability(leader_id: int, name: str, live=True, cancel=False) -> dict:
    """Start one of a general's abilities, such as force_attack (cost: command power per battalion)."""
    s = _live()
    me = s.countries().index(s.country)
    before = command_power(s)
    res = post("ability", [(0x28, struct.pack("<I", me)), (0x68, bytes(8)), (0x70, b"\1" if cancel else b"\0")],
               [(0x50, [(T_LEADER, leader_id)])], live, [(0x30, name)])
    if res.get("ok") and live:
        after = command_power(s)
        res.update(command_power=[round(before, 2), round(after, 2)])
        if not cancel and after >= before:
            res.update(ok=False, stop="ABILITY_REFUSED")
    return res


def create_army_group(theatre_id: int, army_ids: list[int], live=True) -> dict:
    return post("army_group", [(0x28, struct.pack("<II", T_THEATRE, theatre_id)), (0x48, bytes(16)),
                               (0x60, bytes(8))],
                [(0x30, [(T_GROUP, a) for a in army_ids])], live)


def appoint(leader_id: int, group_id: int, live=True) -> dict:
    return post("leader", [(0x28, struct.pack("<II", T_LEADER, leader_id)),
                           (0x30, struct.pack("<II", T_GROUP, group_id)), (0x38, struct.pack("<I", 0))], [], live)


def front_sections(session) -> dict:
    """Border fronts by opposing country, split into sections (CFront +0x58 -> CFrontSection;
    section number at +0x8 is what COrderNewRootCommand +0x50 selects; +0x30 = our-side
    provinces in front order, the order the 0..100000 range runs along). A front faces all enemies that
    fight on one side, listed at +0x38 (Japan's against China: six countries): each of them gets the
    sections it touches, "facing" tells which of their provinces stand against it.
    {tag: [{"front_id", "section", "provinces": [...], "controllers": [...], "facing": [...] or None}]}"""
    import map_geometry as mg
    r = Reader(session)
    out = {}
    holder: dict[int, int | None] = {}

    def controller(pid: int):
        if pid not in holder:
            holder[pid] = session.controller_of(pid)
        return holder[pid]
    for tp in r.arr(session.country + 0x168, 64)[:1]:
        for fp in r.arr(tp + 0x50, 256):
            d, c, n = struct.unpack("<QII", session.p.read(fp + 0x38, 16))
            if not n:
                continue
            foes = {session.u32(d + 4 * k) for k in range(min(n, 64))}
            for sp in r.arr(fp + 0x58, 64):
                provs = [session.u32(x + 0xA4) for x in r.arr(sp + 0x30, 5000) if _ptr(x)]
                ctrl = []
                for pid in provs:
                    ci = controller(pid)
                    ctrl.append(session.tag(ci) if ci is not None else None)
                row = {"front_id": r.handle(fp)[1], "section": session.u32(sp + 0x8), "provinces": provs, "controllers": ctrl}
                if len(foes) == 1:
                    out.setdefault(session.tag(*foes), []).append(dict(row, facing=None))
                    continue
                next_to = [{controller(x) for x in mg.land_neighbours(p)} for p in provs]
                for foe in foes:
                    f = facing([foe in x for x in next_to])
                    if any(f):
                        out.setdefault(session.tag(foe), []).append(dict(row, facing=f))
    return out


def facing(touches: list[bool], gap: int = 2) -> list[bool]:
    """The provinces of a section that stand against one enemy: those touching his ground and the few between them."""
    out, at = list(touches), [i for i, t in enumerate(touches) if t]
    for a, b in zip(at, at[1:]):
        if b - a <= gap + 1:
            out[a:b] = [True] * (b - a)
    return out


def own_facing(row: dict, me: str) -> tuple[int, int] | None:
    """The longest run of our own provinces in a section that stand against its enemy, as a 0..100000 range."""
    f = row.get("facing") or [True] * len(row["controllers"])
    return own_range([c if x else None for c, x in zip(row["controllers"], f)], me)


def own_range(controllers: list, me: str) -> tuple[int, int] | None:
    """Longest run of our own provinces in a section, as a 0..100000 range."""
    n = len(controllers)
    best, i = None, 0
    while i < n:
        if controllers[i] == me:
            j = i
            while j < n and controllers[j] == me:
                j += 1
            if best is None or j - i > best[1] - best[0]:
                best = (i, j)
            i = j
        else:
            i += 1
    if not best:
        return None
    a, b = best
    return (0 if a == 0 else a * 100000 // n + 1, 100000 if b == n else b * 100000 // n)


def front_line(group_id: int, front_id: int, unit_ids: list[int], live=True,
               start: int | None = None, end: int | None = None, section: int = 1) -> dict:
    """Front line along a border CFront {66,id}. +0x50=1 (copied to plan +0x260) makes the
    engine lay the line along the border; without it the plan has no path and is not drawn
    (compared with a line the user drew in the UI, 2026-11-24)."""
    fields = [(0x28, struct.pack("<II", T_GROUP, group_id)),
              (0x48, struct.pack("<II", 66, front_id)), (0x50, struct.pack("<I", int(section)))]
    if start is not None or end is not None:  # +0x58/+0x60: covered range of the front, 0..100000
        fields.append((0x58, struct.pack("<qq", int(start or 0), int(100000 if end is None else end))))
    return post("new_root", fields, [(0x30, [(T_UNIT, u) for u in unit_ids])], live)


def offensive_line(group_id: int, front_plan_id: int, path: list[int], unit_ids: list[int], live=True) -> dict:
    """Offensive line (arrow) under a front line: path = enemy provinces, from one touching the
    front to the objective. Becomes a child plan (+0x2D0) with +0x299=1."""
    return new_front(group_id, front_plan_id, path, unit_ids=unit_ids, live=live)


def execute(group_id: int, plan_id: int, on: bool = True, flag_35: int = 0, live=True) -> dict:
    """COrderExecuteCommand (real Execute 0x18D64A0). plan_id 0 = the whole group, as the UI
    button does: 0x18E5D50 -> 0x10CD7B0 on every root plan, recursing into the +0x1F8 type-1
    instances that hold the divisions. A non-zero plan_id goes through 0x10CD510, which for a
    type-2 root only sets that root's flag: the plan shows as executing but no division
    attacks. flag_35=1 on an army group also executes each of its armies."""
    return post("execute", [(0x28, struct.pack("<II", T_GROUP, group_id)),
                            (0x30, struct.pack("<IBB", plan_id, 1 if on else 0, flag_35))], [], live)


def new_front(group_id: int, parent_plan_id: int, path: list[int], unit_ids: list[int] = (),
              flag_6c: int = 0, flag_6d: int = 0, flag_6e: int = 0, live=True) -> dict:
    """Child plan under a root. Path: u32 province ids (with flag_6e=0 they must belong to the
    root front's enemy area, i.e. enemy provinces). +0x38: unit handles {0x33,id}."""
    sys.path.insert(0, str(HERE.parent / "scripts"))
    import move_order as mo
    import live_trial as lt
    s = lt.Session(check_sha=False)
    buf = mo._game_malloc(s.pid, max(16, 4 * len(path)))
    mo._write(s.pid, buf, struct.pack("<" + "I" * len(path), *path))
    return post("new_front", [(0x28, struct.pack("<II", T_GROUP, group_id)), (0x30, bytes(8)),
                              (0x50, struct.pack("<QII", buf, len(path), len(path))),
                              (0x68, struct.pack("<I", parent_plan_id)),
                              (0x6C, bytes([flag_6c, flag_6d, flag_6e, 0]))],
                [(0x38, [(T_UNIT, u) for u in unit_ids])] if unit_ids else [], live)


FRONTS_FILE = HERE / "tables" / "army_fronts.json"


def front_handles(session) -> dict:
    """Border fronts of the first theatre by opposing country tag: {tag: [front ids]}."""
    r = Reader(session)
    out = {}
    for tp in r.arr(session.country + 0x168, 64)[:1]:
        for fp in r.arr(tp + 0x50, 256):
            d, c, n = struct.unpack("<QII", session.p.read(fp + 0x38, 16))
            if n:
                out.setdefault(session.tag(session.u32(d)), []).append(r.handle(fp)[1])
    return out


def ensure_fronts(live=True) -> list[dict]:
    """Plans anchored on a CFront are dropped by the engine whenever the border changes
    (observed 2026-11-24). Re-create the root plan of every army listed in
    tables/army_fronts.json ({"army_id": "ENEMY_TAG"}) that currently has none."""
    import json
    try:
        want = json.loads(FRONTS_FILE.read_text(encoding="utf-8")).get("armies", {})
    except (OSError, ValueError):
        return []
    sys.path.insert(0, str(HERE.parent / "scripts"))
    import live_trial as lt
    s = lt.Session(check_sha=False)
    snap = snapshot(s)
    import plan_orders
    done = []
    for t in snap["theatres"]:
        for a in t["armies"]:
            spec = want.get(str(a["id"]))
            if isinstance(spec, str):
                spec = {"enemy": spec}
            has_line = any(p["path"] and p["members"] for p in a["plans"])
            if not spec or has_line or not a["unit_ids"]:
                continue
            res = plan_orders.place_front(s, a["id"], spec["enemy"], spec.get("section"), spec.get("range_pct"),
                                          a["unit_ids"], live)
            done.append({"army_id": a["id"], "enemy": spec["enemy"], "ok": res.get("ok"), "stop": res.get("stop")})
    return done


def snapshot(session=None) -> dict:
    if session is None:
        sys.path.insert(0, str(HERE.parent / "scripts"))
        import live_trial as lt
        session = lt.Session(check_sha=False)
    r = Reader(session)
    return {"theatres": r.theatres(), "leaders": r.leaders()}


if __name__ == "__main__":
    import json
    snap = snapshot()
    for t in snap["theatres"]:
        print("theatre", t["id"], t["handle_type"], t["name"], "units", len(t["unit_ids"]),
              "armies", len(t["armies"]), "army_groups", len(t["army_groups"]), "theater_groups", t["theater_groups"])
    print("leaders", len(snap["leaders"]), "assigned", [l for l in snap["leaders"] if l["assigned_group"]][:5])
    print(json.dumps(snap["leaders"][:3], ensure_ascii=True))


def set_execution_type(group_id: int, mode: str, live=True) -> dict:
    """Plan execution mode of an army or army group: careful / balanced / rush."""
    return post("execution_type", [(0x28, struct.pack("<II", T_GROUP, group_id)),
                                   (0x30, struct.pack("<I", EXECUTION_TYPES[mode]))], [], live)



def set_supply_trucks(group_id: int, level: str, live=True) -> dict:
    """Truck priority of an army or army group (the truck button of its panel): low / medium / high.
    With trucks the supply hubs its divisions draw from reach further."""
    return post("motorization", [(0x28, struct.pack("<II", T_GROUP, group_id)),
                                 (0x30, struct.pack("<I", MOTORIZATION[level]))], [], live)


def set_cohesion_type(group_id: int, mode: str, live=True) -> dict:
    """Plan cohesion of an army or army group: loose / balanced / strict / immobile."""
    return post("cohesion_type", [(0x28, struct.pack("<II", T_GROUP, group_id)),
                                  (0x30, struct.pack("<I", COHESION_TYPES[mode]))], [], live)
