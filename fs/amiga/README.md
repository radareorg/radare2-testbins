# Amiga filesystem fixtures

These are original, non-bootable 880 KiB disk images. The images, contents
and generator are dedicated to the public domain under CC0-1.0.
No ROM, Workbench files or third-party boot code are included.

Run `python3 generate.py` with `amitools==0.10.2` installed to reproduce
the four images. The tests use the images directly.

- `ofs.adf` uses DOS0 with checksummed 488-byte payloads.
- `ffs.adf` uses DOS1 with 512-byte payloads, a hard link named Alias and
  a soft link named Shortcut. Both links point to Docs/ReadMe.
- `cache.adf` uses DOS4 with international names and directory caches.
- `long.adf` uses DOS7 with international names and long filenames.

Each volume has a 40004-byte file spanning a list block, an empty file,
a deleted Docs/Lost, a deleted Gone/Child and an earlier deleted Note.
Block 100 contains FREE-R2. The tail of Docs/ReadMe contains SLACK-R2.
The filesystem block number is the entry ID.

Use `xdftool ofs.adf list` to see the live tree. The 0.10.2 fsck command
only accepts regular file and directory headers in directory chains, so
it reports the two link headers on ffs.adf. Use `xdftool ffs.adf type Alias`
and `xdftool ffs.adf readlink Shortcut` to check the links.
