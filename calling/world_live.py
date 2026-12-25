"""Live answers for the staff that the capture does not hold (read only, 1.19.5 layouts).

  controller_tag(pid)   who controls a province anywhere on the map (one pass over every
                        country's controller-area list, then one read per province, cached)
  division_count(tag)   divisions of a country (its theatres' division lists, as for ours)
  bars_in(tag, provs)   the enemy divisions standing there, those of its allies too
  capital(tag)          None: not located yet; the staff falls back to the most valuable province

Layouts as used by live_input / orbat: CProvince+0xD0 controller area, found in a country's
+0x548 list; country +0x168 theatres, theatre +0x68 divisions.
"""
from __future__ import annotations

import struct
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE.parent / "scripts") not in sys.path:
    sys.path.insert(0, str(HERE.parent / "scripts"))


def _ptr(x):
    return type(x) is int and 0x10000 < x < 0x7FFFFFFFFFFF


class LiveWorld:
    def __init__(self, session=None):
        import live_trial as lt
        self.s = session or lt.Session(check_sha=False)
        self.p = self.s.p
        self._area_owner = None
        self._own_state = None
        self._ctrl: dict[int, int | None] = {}
        self._tags: dict[int, str | None] = {}
        self._index_of: dict[str, int] = {}
        self._enemies: list[str] | None = None
        self._bars_of: dict[str, list[tuple[int, float, float]]] = {}

    def q(self, a):
        return struct.unpack("<Q", self.p.read(a, 8))[0]

    def _areas(self):
        if self._area_owner is None:
            self._area_owner = {}
            for cidx, co in enumerate(self.s.countries()):
                if not _ptr(co):
                    continue
                data, cap, size = struct.unpack("<QII", self.p.read(co + 0x548, 16))
                if 0 < size <= cap <= 4096 and _ptr(data):
                    for a in struct.unpack("<" + "Q" * size, self.p.read(data, size * 8)):
                        self._area_owner[a] = cidx
        return self._area_owner

    def owner_tag(self, pid: int):
        """Who owns a province (occupied land stays the enemy's until the peace): the country whose list of
        owned states (+0x478) holds the province's state (+0xC0); +0x460 is the list of states it controls.
        The owner areas (province +0xD8, country +0x560) do not tell: in a game loaded in the middle of a
        war they gave us the whole enemy country (2026-12-22)."""
        if self._own_state is None:
            self._own_state = {}
            for cidx, co in enumerate(self.s.countries()):
                if not _ptr(co):
                    continue
                data, cap, size = struct.unpack("<QII", self.p.read(co + 0x478, 16))
                if 0 < size <= cap <= 4096 and _ptr(data):
                    for st in struct.unpack("<" + "Q" * size, self.p.read(data, size * 8)):
                        self._own_state[st] = cidx
        try:
            pp = self.s.province_ptr(pid)
            return self.tag(self._own_state.get(self.q(pp + 0xC0))) if pp else None
        except Exception:  # noqa: BLE001 - unknown is better than no beat
            return None

    def tag(self, idx):
        if idx is None:
            return None
        if idx not in self._tags:
            self._tags[idx] = self.s.tag(idx)
        return self._tags[idx]

    def index(self, tag):
        if not self._index_of:
            for i in range(len(self.s.countries())):
                t = self.tag(i)
                if t:
                    self._index_of.setdefault(t, i)
        return self._index_of.get(tag)

    def controller_index(self, pid: int):
        if pid not in self._ctrl:
            try:
                pp = self.s.province_ptr(pid)
                self._ctrl[pid] = self._areas().get(self.q(pp + 0xD0)) if pp else None
            except Exception:
                self._ctrl[pid] = None
        return self._ctrl[pid]

    def controller_tag(self, pid: int):
        return self.tag(self.controller_index(pid))

    def victory_points(self, pid: int) -> int:
        """Victory points of any province (CProvince+0x38). The capture has them only for the provinces near our
        divisions: a city we took and left was worth nothing to it."""
        try:
            pp = self.s.province_ptr(pid)
            value = struct.unpack("<i", self.p.read(pp + 0x38, 4))[0] if pp else 0
        except Exception:  # noqa: BLE001 - unknown is better than no beat
            return 0
        return value if 0 <= value <= 1000 else 0

    def at_war(self, a: str, b: str) -> bool | None:
        """Are these two countries at war? The fields Session.at_war_with reads for the player, for
        any pair: country +0xF88 diplomacy, its table +8 by country index, relation +0x2E8 the
        war, war +0x49 = 0. None when it cannot be read."""
        ia, ib = self.index(a), self.index(b)
        if ia is None or ib is None:
            return None
        try:
            table = self.q(self.q(self.s.countries()[ia] + 0xF88) + 8)
            rel = self.q(table + 8 * ib)
            if not _ptr(rel):
                return False
            war = self.q(rel + 0x2E8)
            return bool(_ptr(war) and self.p.read(war + 0x49, 1)[0] == 0)
        except Exception:
            return None

    def enemies(self) -> list[str]:
        """Every country at war with us (the fields of at_war, for the player and all others at once)."""
        if self._enemies is None:
            self._enemies = []
            try:
                n = len(self.s.countries())
                table = self.q(self.q(self.s.country + 0xF88) + 8)
                rows = struct.unpack("<" + "Q" * n, self.p.read(table, 8 * n))
            except Exception:  # noqa: BLE001 - then only the country asked for is read
                return self._enemies
            for idx, rel in enumerate(rows):
                try:
                    war = self.q(rel + 0x2E8) if _ptr(rel) else 0
                    if _ptr(war) and self.p.read(war + 0x49, 1)[0] == 0 and self.tag(idx):
                        self._enemies.append(self.tag(idx))
                except Exception:  # noqa: BLE001
                    continue
        return self._enemies

    def division_count(self, tag: str):
        idx = self.index(tag)
        if idx is None:
            return None
        co = self.s.countries()[idx]
        if not _ptr(co):
            return None
        n = 0
        data, cap, size = struct.unpack("<QII", self.p.read(co + 0x168, 16))
        if not (0 <= size <= cap <= 64) or (size and not _ptr(data)):
            return None
        for k in range(size):
            th = self.q(data + 8 * k)
            if not _ptr(th):
                continue
            d2, c2, n2 = struct.unpack("<QII", self.p.read(th + 0x68, 16))
            if 0 <= n2 <= c2 <= 5000:
                n += n2
        return n

    def _division_ptrs(self, tag: str) -> list[int]:
        """The country's divisions (CArmy objects of its theatres' division lists)."""
        idx = self.index(tag)
        if idx is None:
            return []
        co = self.s.countries()[idx]
        if not _ptr(co):
            return []
        out = []
        data, cap, size = struct.unpack("<QII", self.p.read(co + 0x168, 16))
        if not (0 <= size <= cap <= 64) or (size and not _ptr(data)):
            return []
        for k in range(size):
            th = self.q(data + 8 * k)
            if not _ptr(th):
                continue
            d2, c2, n2 = struct.unpack("<QII", self.p.read(th + 0x68, 16))
            if 0 < n2 <= c2 <= 5000 and _ptr(d2):
                out += [a for a in struct.unpack("<" + "Q" * n2, self.p.read(d2, n2 * 8)) if _ptr(a)]
        return out

    def _bars(self, tag: str) -> list[tuple[int, float, float]]:
        """(province, strength in hit points, organisation) of each of the country's divisions (CArmy +0x28
        province, +0x420 strength, +0x428 organisation, as live_input reads them); read once."""
        if tag not in self._bars_of:
            rows = self._bars_of[tag] = []
            for a in self._division_ptrs(tag):
                try:
                    hp, org = struct.unpack("<qq", self.p.read(a + 0x420, 16))
                    rows.append((struct.unpack("<I", self.p.read(a + 0x28, 4))[0], hp / 1e5, org / 1e5))
                except Exception:  # noqa: BLE001
                    continue
        return self._bars_of[tag]

    def bars_in(self, tag: str, provinces) -> dict[int, list[tuple[float, float]]]:
        """(strength in hit points, organisation) of each enemy division in the given provinces of `tag`, the
        two bars of its counter: his own and those of his allies, all who are at war with us. (Japan against
        China, 1939-09-24: China's divisions held eight of Guangxi's nine provinces next to us, its own none.
        They looked empty, single divisions were sent in and turned round every beat.)
        Fog: a player sees the units in the provinces next to its own front (their stacks are drawn
        there), so callers pass only provinces that touch ground we hold; deeper provinces stay as
        unknown as before."""
        want = set(provinces)
        out: dict[int, list[tuple[float, float]]] = {}
        for owner in dict.fromkeys([tag, *self.enemies()]) if want else ():
            for pid, hp, org in self._bars(owner):
                if pid in want:
                    out.setdefault(pid, []).append((hp, org))
        return out

    def stacks_in(self, tag: str, provinces) -> dict[int, list[float]]:
        """The organisation of each of these divisions (the green bar of a counter)."""
        return {p: [org for _, org in v] for p, v in self.bars_in(tag, provinces).items()}

    def divisions_in(self, tag: str, provinces) -> dict[int, int]:
        """How many enemy divisions stand in each of the given provinces of `tag` (see bars_in)."""
        return {p: len(v) for p, v in self.stacks_in(tag, provinces).items()}

    def owners_in(self, provinces) -> dict[int, dict[str, int]]:
        """Whose they are: province -> {country: divisions}."""
        want, out = set(provinces), {}
        for owner in self.enemies():
            for pid, _, _ in self._bars(owner):
                if pid in want:
                    there = out.setdefault(pid, {})
                    there[owner] = there.get(owner, 0) + 1
        return out

    def capital(self, tag: str):
        return None


class MapWorld:
    """Offline stand-in for tests: controllers from a dict (province -> tag)."""

    def __init__(self, controllers: dict[int, str], divisions: dict[str, int] | None = None):
        self.ctrl = controllers
        self.div = divisions or {}

    def controller_tag(self, pid):
        return self.ctrl.get(pid)

    def division_count(self, tag):
        return self.div.get(tag)

    def capital(self, tag):
        return None
