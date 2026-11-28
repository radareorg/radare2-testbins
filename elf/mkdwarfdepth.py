#!/usr/bin/env python3
# Writes an x86-64 ELF whose DWARF holds two chains of DEPTH + 1 pointer types
# over an int, each with five typedefs:
#   deep:    the whole chain, one pointer more than the importer follows
#   deep_fn: a function pointer taking the whole chain and the int
#   edge:    the chain without its outermost pointer, the deepest type imported
#   mid:     the three innermost pointers, an intermediate type deep shares
#   leaf:    the int, the leaf deep shares
# Chain `a` declares deep before the others and chain `b` declares it last,
# so a result kept from one walk is met by the other in both orders.
# deep_wide is WIDE function pointers that each take the next one twice, too
# deep as well: giving up on it must not cost a walk per parameter.
# loop is a function pointer taking itself, and deep_loop reaches it through
# DEPTH pointers first: loop still renders, with its parameter unknown.
# usage: mkdwarfdepth.py [out]   (default: dwarf_type_depth_shared)
import sys

import mkdwarffanout as fan

DEPTH = 64
MID = 3
WIDE = 40
PTR_SIZE = 6


def chain(body, tag, deep_first):
    int_off = fan.CU_HEADER_SIZE + len(body)
    body += bytes([fan.BASE]) + b"int\0" + bytes([4, fan.DW_ATE_signed])
    first = fan.CU_HEADER_SIZE + len(body)
    for i in range(DEPTH + 1):
        inner = first + (i - 1) * PTR_SIZE if i else int_off
        body += bytes([fan.PTR, 8]) + fan.ref(inner)

    def typedef(name, pointers):
        target = first + (pointers - 1) * PTR_SIZE if pointers else int_off
        return bytes([fan.TYPEDEF]) + name + b"_" + tag + b"\0" + fan.ref(target)

    deep = typedef(b"deep", DEPTH + 1)
    fn_off = fan.CU_HEADER_SIZE + len(body)
    body += fan.function_pointer(fn_off, [first + DEPTH * PTR_SIZE, int_off])
    fn = bytes([fan.TYPEDEF]) + b"deep_fn_" + tag + b"\0" + fan.ref(fn_off)
    rest = typedef(b"leaf", 0) + typedef(b"mid", MID) + typedef(b"edge", DEPTH)
    return body + (deep + fn + rest if deep_first else fn + rest + deep)


def wide(body):
    first = fan.CU_HEADER_SIZE + len(body)
    size = len(fan.function_pointer(0, [0, 0]))
    for i in range(WIDE):
        at = first + i * size
        nxt = at + size if i + 1 < WIDE else at
        body += fan.function_pointer(at, [nxt, nxt] if i + 1 < WIDE else [])
    return body + bytes([fan.TYPEDEF]) + b"deep_wide\0" + fan.ref(first)


def loop(body):
    fn_off = fan.CU_HEADER_SIZE + len(body)
    body += fan.function_pointer(fn_off, [fn_off])
    first = fan.CU_HEADER_SIZE + len(body)
    for i in range(DEPTH):
        inner = first + (i - 1) * PTR_SIZE if i else fn_off
        body += bytes([fan.PTR, 8]) + fan.ref(inner)
    body += bytes([fan.TYPEDEF]) + b"deep_loop\0" + fan.ref(first + (DEPTH - 1) * PTR_SIZE)
    return body + bytes([fan.TYPEDEF]) + b"loop\0" + fan.ref(fn_off)


def debug_info():
    body = bytes([fan.CU]) + b"depth.c\0" + bytes([fan.DW_LANG_C99])
    body = chain(body, b"a", True)
    body = chain(body, b"b", False)
    body = wide(body)
    body = loop(body)
    body += b"\0"
    header = fan.struct.pack("<HIB", 4, 0, 8)
    return fan.struct.pack("<I", len(header) + len(body)) + header + body


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else "dwarf_type_depth_shared"
    data = fan.elf([(".debug_abbrev", fan.debug_abbrev()), (".debug_info", debug_info())])
    with open(out, "wb") as f:
        f.write(data)


if __name__ == "__main__":
    main()
