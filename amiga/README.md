# AmigaDOS Hunk fixtures

Run `python3 generate.py` to recreate both executables. The generator contains
all the Motorola 68000 instructions and data. It requires only Python 3.

* `multihunk` calls a routine in a second code hunk, copies a longword from
  a 64 KiB data hunk to BSS and returns zero. Three HUNK_RELOC32 sites
  refer to three different hunks.
* `compact` uses HUNK_RELOC32SHORT with alignment padding and an extended
  allocation descriptor. Its data hunk has a zero-filled tail.

The generator, both original binaries and this README are dedicated to the
public domain under [CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/).
