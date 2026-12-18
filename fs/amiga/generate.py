# SPDX-License-Identifier: CC0-1.0
"""Regenerate the original ADF fixtures with amitools 0.10.2."""
from pathlib import Path
from struct import pack_into, unpack_from

from amitools.fs.ADFSVolume import ADFSVolume
from amitools.fs.FSString import FSString as Name
from amitools.fs.MetaInfo import MetaInfo
from amitools.fs.RootMetaInfo import RootMetaInfo
from amitools.fs.TimeStamp import TimeStamp
from amitools.fs.blkdev.ADFBlockDevice import ADFBlockDevice

STAMP = TimeStamp(10000, 25, 150)
META = MetaInfo(protect=0, mod_ts=STAMP)


def make_image(filename, variant):
    dev = ADFBlockDevice(Path(__file__).with_name(filename))
    dev.create()
    vol = ADFSVolume(dev)
    vol.create(Name("R2Disk"), RootMetaInfo(STAMP, STAMP, STAMP), 0x444F5300 + variant)
    root = vol.root_dir

    def write(parent, name, data):
        return parent.create_file(Name(name), data, META, update_ts=False)

    docs = root.create_dir(Name("Docs"), META, update_ts=False)
    readme = write(docs, "ReadMe", b"Native AmigaDOS\n")
    write(root, "Empty", b"")
    write(root, "Large", b"0123456789abcdef" * 2500 + b"END\n")
    if variant >= 2:
        write(root, "Café", b"Latin-1\n")
    if variant >= 6:
        write(root, "A long filename beyond thirty characters", b"Long name\n")
    if variant == 1:
        root.create_soft_link(Name("Shortcut"), Name("Docs/ReadMe"), META, False)
        root.create_hard_link(Name("Alias"), readme, META, False)
    old = write(root, "Note", b"Earlier note\n")
    gone = root.create_dir(Name("Gone"), META, update_ts=False)
    write(gone, "Child", b"Deleted child\n")
    lost = write(docs, "Lost", b"X" * 480 + b"Across two blocks, a deleted file.\n")
    old.delete(update_ts=False)
    gone.delete(all=True, update_ts=False)
    lost.delete(update_ts=False)
    # Allocate the new version away from all retained headers and data.
    vol.bitmap.find_start_off = 40
    write(root, "Note", b"Current note\n")
    vol.close()

    # Seed live tail slack and keep the OFS data block checksum valid.
    start = readme.data_blk_nums[0] * 512
    data = dev.data
    offset = start + (0 if variant & 1 else 24) + len(b"Native AmigaDOS\n")
    data[offset:offset + 8] = b"SLACK-R2"
    if not variant & 1:
        total = sum(unpack_from(">128I", data, start))
        checksum = unpack_from(">I", data, start + 20)[0]
        pack_into(">I", data, start + 20, (checksum - total) & 0xFFFFFFFF)
    data[100 * 512:100 * 512 + 7] = b"FREE-R2"
    dev.close()


if __name__ == "__main__":
    make_image("ofs.adf", 0)
    make_image("ffs.adf", 1)
    make_image("cache.adf", 4)
    make_image("long.adf", 7)
