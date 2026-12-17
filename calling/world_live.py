"""Live answers for the staff that the capture does not hold (read only, 1.19.5 layouts).

  controller_tag(pid)   who controls a province anywhere on the map (one pass over every
                        country's controller-area list, then one read per province, cached)
  division_count(tag)   divisions of a country (its theatres' division lists, as for ours)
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
        self._ctrl: dict[int, int | None] = {}
        self._tags: dict[int, str | None] = {}
        self._index_of: dict[str, int] = {}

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
