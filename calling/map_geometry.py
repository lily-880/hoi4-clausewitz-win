"""Province geometry from the game's own map files (read only): centroid, terrain, land/sea.

The commander's staff needs directions ("past the enemy capital, seen from our front"), which
the memory reads (adjacency, controller) do not give. map/provinces.bmp paints every province in
the colour listed in map/definition.csv; the mean pixel of a colour is the province centre.

  python -I calling/map_geometry.py build      # writes tables/province_map.json, tables/supply_nodes.json
                                               # and tables/river_borders.json (once per game version)

Coordinates are image pixels: x to the east, y to the SOUTH (bitmap rows top-down). The world map
wraps east-west; distances here ignore the wrap (fine for one theatre, not across the date line).
"""
from __future__ import annotations

import json
import math
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
TABLE = HERE / "tables" / "province_map.json"
SUPPLY_TABLE = HERE / "tables" / "supply_nodes.json"
RIVER_TABLE = HERE / "tables" / "river_borders.json"
GAME_DIR = Path(os.environ.get("HOI4_GAME_DIR", r"D:\STEAM\steam\steamapps\common\Hearts of Iron IV"))

_cache: dict | None = None
_supply: dict | None = None
_rivers: dict | None = None


def build(game_dir: Path = GAME_DIR) -> dict:
    import numpy as np
    from PIL import Image

    rows = {}
    for line in (game_dir / "map" / "definition.csv").read_text(encoding="utf-8", errors="replace").splitlines():
        parts = line.split(";")
        if len(parts) < 7 or not parts[0].isdigit():
            continue
        pid, r, g, b = (int(x) for x in parts[:4])
        if pid == 0:
            continue
        rows[(r << 16) | (g << 8) | b] = (pid, parts[4], parts[6])
    img = np.asarray(Image.open(game_dir / "map" / "provinces.bmp").convert("RGB"), dtype=np.uint32)
    h, w, _ = img.shape
    key = (img[:, :, 0] << 16) | (img[:, :, 1] << 8) | img[:, :, 2]
    flat = key.ravel()
    uniq, inv, counts = np.unique(flat, return_inverse=True, return_counts=True)
    ys, xs = np.divmod(np.arange(flat.size, dtype=np.int64), w)
    sx = np.bincount(inv, weights=xs, minlength=uniq.size)
    sy = np.bincount(inv, weights=ys, minlength=uniq.size)
    out = {}
    for k, n, x, y in zip(uniq.tolist(), counts.tolist(), sx.tolist(), sy.tolist()):
        row = rows.get(k)
        if row is None:
            continue
        pid, kind, terrain = row
        out[str(pid)] = [round(x / n, 1), round(y / n, 1), terrain, kind, n, []]
    # neighbours: provinces whose pixels touch (4-neighbourhood, east-west wrap). Straits and
    # other special links of map/adjacencies.csv are not included.
    pairs = set()
    for a, b in ((key[:, :-1], key[:, 1:]), (key[:-1, :], key[1:, :]), (key[:, -1:], key[:, :1])):
        m = a != b
        if m.any():
            ab = np.stack([a[m], b[m]], axis=1)
            ab.sort(axis=1)
            for x_, y_ in np.unique(ab, axis=0).tolist():
                pairs.add((x_, y_))
    closed = impassable(game_dir)
    for x_, y_ in pairs:
        ra, rb = rows.get(x_), rows.get(y_)
        if ra and rb and str(ra[0]) in out and str(rb[0]) in out and frozenset((ra[0], rb[0])) not in closed:
            out[str(ra[0])][5].append(rb[0])
            out[str(rb[0])][5].append(ra[0])
    for v in out.values():
        v[5].sort()
    return {"source": "map/provinces.bmp + map/definition.csv (mean pixel per province colour; "
                      "neighbours = touching pixels)",
            "width": w, "height": h, "fields": ["x", "y", "terrain", "type", "pixels", "neighbours"],
            "provinces": out}


def impassable(game_dir: Path = GAME_DIR) -> set[frozenset]:
    """Pairs of provinces that touch and cannot be crossed (map/adjacencies.csv)."""
    out = set()
    for line in (game_dir / "map" / "adjacencies.csv").read_text(encoding="utf-8", errors="replace").splitlines():
        a, b, kind = (line.split(";") + ["", "", ""])[:3]
        if kind == "impassable" and a.isdigit() and b.isdigit():
            out.add(frozenset((int(a), int(b))))
    return out


def build_supply(game_dir: Path = GAME_DIR) -> dict:
    """Supply hubs and railways of the start of the game (map/supply_nodes.txt: "level province";
    map/railways.txt: "level count province province ..."). What is built during a campaign is not in it."""
    def rows(name):
        return [[int(x) for x in line.split()] for line in
                (game_dir / "map" / name).read_text(encoding="utf-8").splitlines() if line.split()]
    return {"source": "map/supply_nodes.txt, map/railways.txt",
            "provinces": sorted({r[1] for r in rows("supply_nodes.txt") if len(r) >= 2}),
            "railways": [[r[0], *r[2:]] for r in rows("railways.txt") if len(r) >= 4]}


def build_rivers(game_dir: Path = GAME_DIR) -> dict:
    """Neighbouring provinces with a river between them. map/rivers.bmp paints it along the border, and the colour tells
    how wide it is (index 0-6 small, 7-11 large: RIVER_SMALL_STOP_INDEX, RIVER_LARGE_STOP_INDEX in common/defines). A border
    counts when more than half of it is river: of 1514 borders the game itself had told us about (has_river_crossing in our
    captures, 2026-12-26) nine rivers were missed, and none was found where there is none."""
    import numpy as np
    from PIL import Image

    ids = {}
    for line in (game_dir / "map" / "definition.csv").read_text(encoding="utf-8", errors="replace").splitlines():
        parts = line.split(";")
        if len(parts) > 4 and parts[0].isdigit() and parts[4] == "land":
            ids[(int(parts[1]) << 16) | (int(parts[2]) << 8) | int(parts[3])] = int(parts[0])
    img = np.asarray(Image.open(game_dir / "map" / "provinces.bmp").convert("RGB"), dtype=np.uint32)
    uniq, inv = np.unique(((img[:, :, 0] << 16) | (img[:, :, 1] << 8) | img[:, :, 2]).ravel(), return_inverse=True)
    pid = np.array([ids.get(int(k), 0) for k in uniq], dtype=np.int64)[inv].reshape(img.shape[:2])
    river = np.asarray(Image.open(game_dir / "map" / "rivers.bmp"))
    wide = np.where(river <= 11, river.astype(np.int64) + 1, 0)  # 0 no river, else the index + 1
    seen: dict[tuple[int, int], list[int]] = {}  # pixels of the border, those on a river, those on a large one
    for a, b, ra, rb in ((pid[:, :-1], pid[:, 1:], wide[:, :-1], wide[:, 1:]), (pid[:-1], pid[1:], wide[:-1], wide[1:])):
        m = (a != b) & (a > 0) & (b > 0)
        for p, q, r in zip(np.minimum(a[m], b[m]).tolist(), np.maximum(a[m], b[m]).tolist(), np.maximum(ra[m], rb[m]).tolist()):
            row = seen.setdefault((p, q), [0, 0, 0])
            row[0] += 1
            row[1] += r > 0
            row[2] += r > 7
    rows = sorted((k, v) for k, v in seen.items() if 2 * v[1] > v[0])
    return {"source": "map/rivers.bmp + map/provinces.bmp (more than half of the border is river)",
            "small": [list(k) for k, v in rows if 2 * v[2] <= v[1]], "large": [list(k) for k, v in rows if 2 * v[2] > v[1]]}


def _supply_table() -> dict:
    global _supply
    if _supply is None:
        try:
            t = json.loads(SUPPLY_TABLE.read_text(encoding="utf-8"))
            links: dict[int, set[int]] = {}
            for _, *way in t["railways"]:
                for a, b in zip(way, way[1:]):
                    links.setdefault(a, set()).add(b)
                    links.setdefault(b, set()).add(a)
            _supply = {"hubs": frozenset(t["provinces"]), "links": {p: sorted(n) for p, n in links.items()}}
        except (OSError, ValueError, KeyError):
            _supply = {"hubs": frozenset(), "links": {}}
    return _supply


def supply_hubs() -> frozenset:
    """Provinces with a supply hub."""
    return _supply_table()["hubs"]


def rail_neighbours(pid: int) -> list[int]:
    """Provinces joined to this one by railway."""
    return _supply_table()["links"].get(pid, [])


def river(a: int, b: int) -> int:
    """What lies between two neighbouring provinces: 0 no river, 1 a small one, 2 a large one."""
    global _rivers
    if _rivers is None:
        try:
            t = json.loads(RIVER_TABLE.read_text(encoding="utf-8"))
            _rivers = {tuple(k): n for n, name in ((1, "small"), (2, "large")) for k in t[name]}
        except (OSError, ValueError, KeyError):
            _rivers = {}
    return _rivers.get((min(a, b), max(a, b)), 0)


def table() -> dict:
    global _cache
    if _cache is None:
        _cache = json.loads(TABLE.read_text(encoding="utf-8"))["provinces"]
    return _cache


def xy(pid: int) -> tuple[float, float] | None:
    row = table().get(str(pid))
    return (row[0], row[1]) if row else None


def terrain(pid: int) -> str | None:
    row = table().get(str(pid))
    return row[2] if row else None


def is_land(pid: int) -> bool:
    row = table().get(str(pid))
    return bool(row) and row[3] == "land"


def is_lake(pid: int) -> bool:
    """Nobody can walk there, though the game lists a lake like land among the neighbours and gives it to the
    country around it (Japan in China, 1939-08: an "enemy province without defenders" for 40 beats)."""
    row = table().get(str(pid))
    return bool(row) and row[3] == "lake"


def neighbours(pid: int) -> list[int]:
    """Provinces touching this one on the map (land and sea; no strait links)."""
    row = table().get(str(pid))
    return list(row[5]) if row and len(row) > 5 else []


def land_neighbours(pid: int) -> list[int]:
    return [n for n in neighbours(pid) if is_land(n)]


def dist(a: int, b: int) -> float | None:
    pa, pb = xy(a), xy(b)
    if pa is None or pb is None:
        return None
    return math.hypot(pa[0] - pb[0], pa[1] - pb[1])


def centre(pids) -> tuple[float, float] | None:
    pts = [p for p in (xy(x) for x in pids) if p]
    if not pts:
        return None
    return (sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts))


if __name__ == "__main__":
    if sys.argv[1:] == ["build"]:
        data = build()
        TABLE.write_text(json.dumps(data, separators=(",", ":")), encoding="utf-8")
        print("provinces", len(data["provinces"]), "->", TABLE)
    if sys.argv[1:] in (["build"], ["build-supply"]):
        data = build_supply()
        SUPPLY_TABLE.write_text(json.dumps(data, separators=(",", ":")), encoding="utf-8")
        print("supply hubs", len(data["provinces"]), "->", SUPPLY_TABLE)
    if sys.argv[1:] in (["build"], ["build-rivers"]):
        data = build_rivers()
        RIVER_TABLE.write_text(json.dumps(data, separators=(",", ":")), encoding="utf-8")
        print("borders with a river", len(data["small"]), "small,", len(data["large"]), "large ->", RIVER_TABLE)
