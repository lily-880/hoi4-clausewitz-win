#!/usr/bin/env python3
"""Sets a test up: a save with another country to play, made from a save of ours. The game need not run.

    python -I scripts/make_start_save.py CC_GER_1939_08_14_base POL CC_POL_1939_08_14_start

A save names its player twice in its first bytes: `player` and the entry of `player_countries`. The copy names the
other country there, nothing else is changed; when it is loaded the former player's country is the AI's. The first
save is only read, and an existing save is never overwritten."""
from __future__ import annotations

import sys
from pathlib import Path

SAVES = Path(__file__).resolve().parents[2] / "save games"
TEXT = b"\x0f\x00\x03\x00"                                        # a quoted text of three letters follows
PLAYER = b"HOI4bin\x35\x2a\x01\x00" + TEXT                        # player="...
ENTRY = b"\x67\x35\x01\x00\x03\x00" + TEXT                        # player_countries={ "...
HEAD = 4096                                                       # both stand at the very beginning


def played_by(data: bytes, tag: str) -> bytes:
    """The save with `tag` as its player."""
    new = tag.upper().encode("ascii")
    if len(new) != 3 or not new.isalnum():
        raise ValueError(f"not a country: {tag!r}")
    at = data.find(ENTRY, 0, HEAD)
    if not data.startswith(PLAYER) or at < 0:
        raise ValueError("not a binary save as this version of the game writes it")
    first, second = len(PLAYER), at + len(ENTRY)
    if data[first:first + 3] != data[second:second + 3]:
        raise ValueError("a save of a game with several players")
    out = bytearray(data)
    out[first:first + 3] = out[second:second + 3] = new
    return bytes(out)


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    base, tag, name = sys.argv[1:4]
    target = SAVES / f"{name}.hoi4"
    if target.exists():
        print("已有同名存档，不覆盖")
        return 1
    if not name.startswith("CC_"):
        print("名字要以 CC_ 开头，好和用户自己的存档分开")
        return 1
    target.write_bytes(played_by((SAVES / f"{base}.hoi4").read_bytes(), tag))
    print(f"已存为 {name}：玩家是 {tag.upper()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
