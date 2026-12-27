#!/usr/bin/env python3
"""Add deleted directories, reused MFT slots and old record copies to recovery.img.gz."""
import gzip
import json
from pathlib import Path
import struct

HERE = Path(__file__).resolve().parent
SECTOR = CLUSTER = 512
RECORD = 1024
MFT = 16384
ROOT = (5, 5)
TIME = 134400000000000000

image = bytearray(gzip.decompress((HERE / 'recovery.img.gz').read_bytes()))


def attribute(kind, value, name='', ident=0):
    label = name.encode('utf-16le')
    start = (24 + len(label) + 7) & ~7
    length = (start + len(value) + 7) & ~7
    head = struct.pack('<IIBBHHHIHH', kind, length, 0, len(name), 24, 0, ident, len(value), start, 0)
    return (head + label).ljust(start, b'\0') + value.ljust(length - start, b'\0')


def nonresident(runs, size):
    pairs, previous = b'', 0
    for count, lcn in runs:
        pairs += bytes([0x31, count]) + (lcn - previous).to_bytes(3, 'little', signed=True)
        previous = lcn
    clusters = sum(count for count, lcn in runs)
    pairs = pairs.ljust((len(pairs) + 8) & ~7, b'\0')
    return struct.pack('<IIBBHHHQQHHIQQQ', 0x80, 64 + len(pairs), 1, 0, 64, 0, 2, 0, clusters - 1,
                       64, 0, 0, clusters * CLUSTER, size, size) + pairs


def record(number, sequence, parent, name, *data, directory=False, in_use=False, fixup=True):
    reference = parent[0] | parent[1] << 48
    label = name.encode('utf-16le')
    filename = struct.pack('<Q4Q2QII', reference, *[TIME] * 4, 0, 0, 0x10000000 if directory else 0, 0)
    filename += bytes([len(name), 1]) + label
    body = attribute(0x10, struct.pack('<4Q', *[TIME] * 4) + bytes(16)) + attribute(0x30, filename, ident=1)
    body += b''.join(data) + b'\xff\xff\xff\xff\0\0\0\0'
    flags = in_use | directory << 1
    head = struct.pack('<4sHHQHHHHIIQHHI', b'FILE', 48, 3, 0, sequence, 1, 56, flags, 56 + len(body),
                       RECORD, 0, 8, 0, number)
    result = bytearray((head + bytes(8) + body).ljust(RECORD, b'\0'))
    assert len(result) == RECORD
    if fixup:
        result[48:50] = b'\x07\0'
        for index in (1, 2):
            tail = index * SECTOR - 2
            result[48 + index * 2:50 + index * 2] = result[tail:tail + 2]
            result[tail:tail + 2] = b'\x07\0'
    else:
        # Journal copies can lose the sector tails and no longer match their fixups.
        result[48:50] = b'\x07\0'
    return bytes(result)


def runs_of(number, kind):
    base = MFT + number * RECORD
    offset = base + struct.unpack_from('<H', image, base + 20)[0]
    while struct.unpack_from('<I', image, offset)[0] != kind:
        offset += struct.unpack_from('<I', image, offset + 4)[0]
    at, lcn, result = offset + struct.unpack_from('<H', image, offset + 32)[0], 0, []
    while image[at]:
        count, delta = image[at] & 15, image[at] >> 4
        length = int.from_bytes(image[at + 1:at + 1 + count], 'little')
        lcn += int.from_bytes(image[at + 1 + count:at + 1 + count + delta], 'little', signed=True)
        result.append((lcn * CLUSTER, length * CLUSTER))
        at += 1 + count + delta
    return result


def store(number, *args, **kwargs):
    base = MFT + number * RECORD
    image[base:base + RECORD] = record(number, *args, **kwargs)
    bitmap = runs_of(0, 0xb0)[0][0] + number // 8
    image[bitmap] = image[bitmap] & ~(1 << number % 8) | kwargs.get('in_use', False) << number % 8


def text(value, name=''):
    return attribute(0x80, value, name, 3 if name else 2)


# A deleted tree. Freeing each record bumped its sequence from 1 to 2.
store(40, 2, ROOT, 'gone', directory=True)
store(41, 2, (40, 1), 'deep', directory=True)
store(42, 2, (41, 1), 'note.txt', text(b'Deleted hierarchy\n'))

# Slot 43 held /earlier, then /projects, and now holds the unrelated live /reused.
store(43, 3, ROOT, 'reused', directory=True, in_use=True)
store(44, 2, (43, 2), 'lost.txt', text(b'Lost parent\n'))
store(45, 2, (43, 2), 'attic', directory=True)
store(46, 2, (45, 1), 'old.txt', text(b'Inside a detached directory\n'))

# Slot 47 is now a file. Only a copy from another generation of its directory remains.
store(47, 3, ROOT, 'plan.txt', text(b'Live file\n'), in_use=True)
store(48, 2, (47, 1), 'orphan.txt', text(b'Unknown parent\n'))

bitmap = runs_of(6, 0x80)[0][0]
free = [c for c in range(12000, 16000) if not image[bitmap + c // 8] >> c % 8 & 1
        and not any(image[c * CLUSTER:(c + 1) * CLUSTER])]
assert free[:40] == list(range(free[0], free[0] + 40))
first = free[0]
offsets = {}


def carve(label, address, data):
    offsets[label] = address
    image[address:address + len(data)] = data


carve('earlier', first * CLUSTER, record(43, 1, ROOT, 'earlier', directory=True, in_use=True))
carve('projects', (first + 2) * CLUSTER, record(43, 2, ROOT, 'projects', directory=True, in_use=True))
carve('wrong', (first + 4) * CLUSTER, record(47, 2, ROOT, 'wrong', directory=True, in_use=True))

# Resident data over a sector trailer, followed by a named stream of another size.
report = b'Old report line\n' * 24
carve('report.txt', (first + 6) * CLUSTER, record(50, 1, ROOT, 'report.txt', text(report), text(b'side', 'ads'), in_use=True))

# Two clusters still free, then one that /unwritten.bin owns now, then another free one.
live = 0x16cc00 // CLUSTER
data = first + 10
image[data * CLUSTER:(data + 3) * CLUSTER] = b'Old moved data.\n' * 96
carve('moved.bin', (first + 8) * CLUSTER,
      record(51, 1, ROOT, 'moved.bin', nonresident([(2, data), (1, live), (1, data + 2)], 4 * CLUSTER), in_use=True))

# The journal keeps a copy at an offset that is not aligned to a cluster.
log, size = runs_of(2, 0x80)[0]
carve('journal.txt', log + size - 8 * CLUSTER + 0x30,
      record(52, 1, ROOT, 'journal.txt', text(b'Only in the journal\n'), in_use=True, fixup=False))

(HERE / 'detached.img.gz').write_bytes(gzip.compress(image, mtime=0))
print(json.dumps({name: hex(address) for name, address in offsets.items()}, indent=2))
