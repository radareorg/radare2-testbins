#!/usr/bin/env python3
"""Build compact ext3/ext4 images containing retained committed journal records."""
from pathlib import Path
import gzip
import json
import re
import struct
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
MAGIC = 0xc03b3998
BLOCK = 1024
MANIFEST = {}

def crc32c(data):
    crc = 0xffffffff
    for value in data:
        crc ^= value
        for _ in range(8):
            crc = (crc >> 1) ^ (0x82f63b78 if crc & 1 else 0)
    return crc

def crc32be(data, crc=0xffffffff):
    for value in data:
        crc ^= value << 24
        for _ in range(8):
            crc = ((crc << 1) ^ (0x04c11db7 if crc & 0x80000000 else 0)) & 0xffffffff
    return crc

def run(*args):
    return subprocess.run(args, check=True, capture_output=True, text=True).stdout

def make(format_name, ext4=False, checksum=0, names=False, versions=False):
    with tempfile.TemporaryDirectory() as directory:
        temp = Path(directory)
        path = temp / 'image'
        path.write_bytes(bytes(4 * 1024 * 1024))
        features = 'has_journal,filetype,extent,64bit,flex_bg,metadata_csum' if ext4 else 'has_journal,filetype'
        run('mke2fs', '-q', '-F', '-t', 'ext4' if ext4 else 'ext3', '-b', str(BLOCK),
            '-I', '256' if ext4 else '128', '-N', '64', '-O', 'none,' + features,
            '-J', 'size=1', '-m', '0', '-U', '12345678-1234-5678-1234-567812345678', str(path))
        live = temp / 'live'
        live.write_bytes(b'version3\n' if versions else b'Live journal file\n')
        victim = temp / 'victim'
        victim.write_bytes(b'Deleted through the journal\n')
        commands = temp / 'commands'
        commands.write_text(f'write {live} /live\n' + (
            'sif /live generation 1\n' if versions else f'write {victim} /victim\n') + (
            f'mkdir /archive\nmkdir /archive/nested\nlink /victim /archive/nested/report.txt\nunlink /victim\n'
            f'link /archive/nested/report.txt /archive/second.txt\nsif <13> links_count 2\n'
            f'symlink /archive/symlink nested/report.txt\nwrite {live} /archive/gone\nrm /archive/gone\n' if names else ''))
        run('debugfs', '-w', '-f', str(commands), str(path))
        old = bytearray(path.read_bytes())
        victim_block = None if versions else int(run('debugfs', '-R', 'bmap <13> 0', str(path)).strip())
        inode_size = struct.unpack_from('<H', old, 1024 + 88)[0]
        inode_table = struct.unpack_from('<I', old, 2048 + 8)[0]
        inode_offset = inode_table * BLOCK + 12 * inode_size
        inode_block = inode_offset // BLOCK
        directories = {}
        renamed = None
        if versions:
            run('debugfs', '-w', '-R', 'sif /live generation 2', str(path))
        elif names:
            directories = {str(number): int(run('debugfs', '-R', f'bmap <{number}> 0', str(path)).strip()) for number in (2, 14, 15)}
            commands.write_text('link /archive/nested/report.txt /archive/nested/renamed.txt\nunlink /archive/nested/report.txt\n')
            run('debugfs', '-w', '-f', str(commands), str(path))
            renamed = bytearray(path.read_bytes())
            commands.write_text('rm /archive/nested/renamed.txt\nrm /archive/second.txt\nlink /archive /current\nunlink /archive\n')
            run('debugfs', '-w', '-f', str(commands), str(path))
            run('debugfs', '-w', '-R', f'zap_block -p 0 {directories["15"]}', str(path))
        else:
            run('debugfs', '-w', '-R', 'rm /victim', str(path))
        if not versions:
            run('debugfs', '-w', '-R', 'sif <13> size 0', str(path))
        image = bytearray(path.read_bytes())
        commands.write_text(''.join(f'bmap <8> {i}\n' for i in range(32)))
        mapping = [int(line) for line in run('debugfs', '-f', str(commands), str(path)).splitlines() if re.fullmatch(r'\d+', line)]
        assert len(mapping) == 32
        mapping = dict(enumerate(mapping))
        super_offset = mapping[0] * BLOCK
        journal_super = bytearray(image[super_offset:super_offset + BLOCK])
        uuid = bytes(journal_super[48:64])
        length = struct.unpack_from('>I', journal_super, 16)[0]
        for number in (length - 2, length - 1):
            mapping[number] = int(run('debugfs', '-R', f'bmap <8> {number}', str(path)).strip())
        incompat = 1 | (2 if ext4 else 0) | ({0: 0, 1: 0, 2: 8, 3: 16}[checksum])
        struct.pack_into('>III', journal_super, 36, int(checksum == 1), incompat, 0)
        struct.pack_into('>II', journal_super, 24, 200, 0)
        journal_super[80] = 4 if checksum >= 2 else 0
        struct.pack_into('>I', journal_super, 252, 0)
        if checksum >= 2:
            struct.pack_into('>I', journal_super, 252, crc32c(journal_super))
        image[super_offset:super_offset + BLOCK] = journal_super

        base_image = bytearray(image)

        def step(number):
            return number + 1 if number + 1 < length else 1

        def store(number, data):
            image[mapping[number] * BLOCK:(mapping[number] + 1) * BLOCK] = data

        def metadata(block_type, sequence):
            data = bytearray(BLOCK)
            struct.pack_into('>III', data, 0, MAGIC, block_type, sequence)
            return data

        def tail(data, commit=False):
            if checksum >= 2:
                offset = 16 if commit else BLOCK - 4
                struct.pack_into('>I', data, offset, 0)
                struct.pack_into('>I', data, offset, crc32c(uuid + data))
            return data

        def transaction(number, sequence, target, payload, escape=False, revoke=False, commit=True):
            data = bytearray(payload)
            flags = 8 | int(escape)
            if escape:
                struct.pack_into('>I', data, 0, 0)
            csum = crc32c(uuid + struct.pack('>I', sequence) + data)
            descriptor = metadata(1, sequence)
            if checksum == 3:
                tag = struct.pack('>IIII', target & 0xffffffff, flags, target >> 32, csum)
            else:
                tag = struct.pack('>IHH', target & 0xffffffff, csum & 0xffff if checksum == 2 else 0, flags)
                if ext4:
                    tag += struct.pack('>I', target >> 32)
                if checksum == 2:
                    tag += bytes(2)
            descriptor[12:12 + len(tag) + 16] = tag + uuid
            tail(descriptor)
            store(number, descriptor)
            store(step(number), data)
            cursor = step(step(number))
            if revoke:
                rev = metadata(5, sequence)
                width = 8 if ext4 else 4
                struct.pack_into('>I', rev, 12, 16 + width)
                struct.pack_into('>Q' if ext4 else '>I', rev, 16, target)
                store(cursor, tail(rev))
                cursor = step(cursor)
            if commit:
                end = metadata(2, sequence)
                if checksum == 1:
                    end[12:14] = bytes((1, 4))
                    struct.pack_into('>I', end, 16, crc32be(data, crc32be(descriptor)))
                store(cursor, tail(end, commit=True))
            return step(cursor)

        def snapshot(number, sequence, records):
            descriptor = metadata(1, sequence)
            offset = 12
            cursor = step(number)
            payloads = {}
            items = list(records.items())
            for index, (target, data) in enumerate(items):
                flags = (2 if index else 0) | (8 if index + 1 == len(items) else 0)
                csum = crc32c(uuid + struct.pack('>I', sequence) + data)
                tag = struct.pack('>IIII', target, flags, 0, csum) if ext4 else struct.pack('>IHH', target, 0, flags)
                if not index:
                    tag += uuid
                descriptor[offset:offset + len(tag)] = tag
                offset += len(tag)
                payloads[str(target)] = cursor
                store(cursor, data)
                cursor = step(cursor)
            assert offset <= BLOCK - 4
            store(number, tail(descriptor))
            store(cursor, tail(metadata(2, sequence), commit=True))
            return step(cursor), {'descriptor': number, 'payloads': payloads, 'commit': cursor}

        if versions:
            live_inode_block = (inode_table * BLOCK + 11 * inode_size) // BLOCK
            live_data_block = int(run('debugfs', '-R', 'bmap <12> 0', str(path)).strip())
            inode_start = live_inode_block * BLOCK
            cursor = 1
            for sequence, content in enumerate((b'old file\n', b'version1\n', b'version2\n', b'version3\n'), 200):
                inode_image = old if sequence == 200 else base_image
                records = {live_inode_block: inode_image[inode_start:inode_start + BLOCK],
                           live_data_block: content.ljust(BLOCK, b'\0')}
                cursor, _ = snapshot(cursor, sequence, records)
            destination = HERE / (format_name + '.img.gz')
            destination.write_bytes(gzip.compress(image, mtime=0))
            print(destination.name, destination.stat().st_size, 'bytes')
            return

        if names:
            records = {}
            for number in (2, 12, 13, 14, 15, 16, 17):
                block = (inode_table * BLOCK + (number - 1) * inode_size) // BLOCK
                records[block] = old[block * BLOCK:(block + 1) * BLOCK]
            for block in (*directories.values(), victim_block):
                records[block] = old[block * BLOCK:(block + 1) * BLOCK]
            cursor, first_snapshot = snapshot(1, 200, records)
            block = directories['15']
            cursor, second_snapshot = snapshot(cursor, 201, {block: renamed[block * BLOCK:(block + 1) * BLOCK]})
            MANIFEST[format_name] = {'journal': mapping, 'inode_offset': inode_offset, 'inode_block': inode_block,
                                     'victim_block': victim_block, 'inode_size': inode_size, 'checksum': checksum,
                                     'ext4': ext4, 'directories': directories,
                                     'snapshots': {'200': first_snapshot, '201': second_snapshot}}
            destination = HERE / (format_name + '.img.gz')
            destination.write_bytes(gzip.compress(image, mtime=0))
            print(destination.name, destination.stat().st_size, 'bytes')
            return

        cursor = transaction(1, 99, victim_block, old[victim_block * BLOCK:(victim_block + 1) * BLOCK])
        cursor = transaction(cursor, 100, inode_block, old[inode_block * BLOCK:(inode_block + 1) * BLOCK])
        payload = bytearray(BLOCK)
        payload[:12] = struct.pack('>I', MAGIC) + b'ESCAPED\n'
        cursor = transaction(cursor, 101, 3500, payload, escape=True)
        payload = bytearray(BLOCK)
        payload[:8] = b'REVOKED\n'
        cursor = transaction(cursor, 102, 3501, payload, revoke=True)
        transaction(cursor, 103, 3502, bytearray(BLOCK), commit=False)
        MANIFEST[format_name] = {'journal': mapping, 'inode_offset': inode_offset, 'inode_block': inode_block,
                                 'victim_block': victim_block, 'inode_size': inode_size, 'checksum': checksum,
                                 'ext4': ext4}
        destination = HERE / (format_name + '.img.gz')
        destination.write_bytes(gzip.compress(image, mtime=0))
        print(destination.name, destination.stat().st_size, 'bytes; inode 13 in block', inode_block)
        if format_name in ('ext3', 'ext4-v3'):
            metadata_only = bytearray(image)
            for number in (1, 2, 3):
                metadata_only[mapping[number] * BLOCK:(mapping[number] + 1) * BLOCK] = bytes(BLOCK)
            name = 'ext4-metadata' if ext4 else 'ext3-metadata'
            (HERE / (name + '.img.gz')).write_bytes(gzip.compress(metadata_only, mtime=0))
        if format_name == 'ext4-v3':
            image = base_image
            payload = bytearray(BLOCK)
            payload[:12] = struct.pack('>I', MAGIC) + b'WRAPPED\n'
            transaction(length - 2, 0xffffffff, 3500, payload, escape=True)
            (HERE / 'ext4-wrap.img.gz').write_bytes(gzip.compress(image, mtime=0))
            MANIFEST['ext4-wrap'] = dict(MANIFEST[format_name])
            image = bytearray(base_image)
            transaction(1, 0xffffffff, 3500, payload, escape=True)
            rev = metadata(5, 0xffffffff)
            struct.pack_into('>IQ', rev, 12, 24, 3500)
            store(length - 1, tail(rev))
            (HERE / 'ext4-wrap-revoke.img.gz').write_bytes(gzip.compress(image, mtime=0))
            MANIFEST['ext4-wrap-revoke'] = dict(MANIFEST[format_name])

if __name__ == '__main__':
    if sys.argv[1:] == ['--versions']:
        make('ext4-versions', ext4=True, checksum=3, versions=True)
        sys.exit(0)
    if sys.argv[1:] == ['--names']:
        make('ext3-names', names=True)
        make('ext4-names', ext4=True, checksum=3, names=True)
        filename = 'names-manifest.json'
    else:
        make('ext3')
        make('ext3-crc', checksum=1)
        make('ext4-v2', ext4=True, checksum=2)
        make('ext4-v3', ext4=True, checksum=3)
        filename = 'manifest.json'
    (HERE / filename).write_text(json.dumps(MANIFEST, indent=2) + '\n')
