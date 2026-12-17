#!/usr/bin/env python3
# SPDX-License-Identifier: CC0-1.0
"""Build original AmigaDOS Hunk executables with Python 3."""

from pathlib import Path
from struct import pack


HERE = Path(__file__).resolve().parent
HEADER, CODE, DATA, BSS = 0x3F3, 0x3E9, 0x3EA, 0x3EB
RELOC32, RELOC32SHORT, END = 0x3EC, 0x3FC, 0x3F2


def longs(*values):
    return pack(f">{len(values)}I", *values)


def multihunk():
    entry = bytes.fromhex("4eb9 00000002 4e75")  # jsr helper+2 / rts
    helper = bytes.fromhex(
        "4e71"            # nop
        "2039 00000004"   # move.l data+4,d0
        "23c0 00000000"   # move.l d0,bss
        "7000 4e75 4e71"  # moveq #0,d0 / rts / nop
    )
    # A full 64 KiB data hunk makes the file large enough to exercise LMF detection.
    data = (longs(0, 42, 0) + b"Original Amiga Hunk fixture\0").ljust(65536, b"\0")
    return b"".join([
        longs(HEADER, 0, 4, 0, 3, 2, 5, len(data) // 4, 4),
        longs(CODE, 2), entry, longs(RELOC32, 1, 1, 2, 0, END),
        longs(CODE, 5), helper, longs(RELOC32, 1, 2, 4, 1, 3, 10, 0, END),
        longs(DATA, len(data) // 4), data, longs(END),
        longs(BSS, 4, END),
    ])


def compact():
    # Load two equal values, subtract, and return zero.
    code = bytes.fromhex("2039 00000000 2239 00000004 9081 4e75")
    return b"".join([
        longs(HEADER, 0, 2, 0, 1, 4, 0xC0000003, 1),  # extended MEMF_PUBLIC
        longs(CODE, 4), code, longs(RELOC32SHORT),
        pack(">6H", 2, 1, 2, 8, 0, 0),  # two sites, terminator and padding
        longs(END, DATA, 2, 123, 123, END),  # one extra longword allocated
    ])


if __name__ == "__main__":
    (HERE / "multihunk").write_bytes(multihunk())
    (HERE / "compact").write_bytes(compact())
