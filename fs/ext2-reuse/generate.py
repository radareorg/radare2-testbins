#!/usr/bin/env python3
"""Build a compact ext2 fixture where a live file reuses a deleted file's first block."""
import gzip
import os
from pathlib import Path
import subprocess
import tempfile

here = Path(__file__).resolve().parent
env = dict(os.environ, E2FSPROGS_FAKE_TIME='1700000000')
with tempfile.TemporaryDirectory() as directory:
    temporary = Path(directory)
    image = temporary / 'reuse.img'
    image.write_bytes(bytes(512 * 1024))
    subprocess.run(['mke2fs', '-q', '-F', '-t', 'ext2', '-b', '1024',
                    '-I', '128', '-N', '64', '-O', 'none', '-m', '0',
                    '-E', 'hash_seed=12345678-1234-5678-1234-567812345678',
                    '-U', '12345678-1234-5678-1234-567812345678', str(image)], check=True, env=env)
    old = temporary / 'old'
    old.write_bytes(b''.join(f'Old block {i}\n'.encode().ljust(1024, b'.') for i in range(4)))
    new = temporary / 'new'
    new.write_bytes(b'New live data\n')
    commands = temporary / 'commands'
    commands.write_text(f'mkdir /live\nwrite {old} /old\nrm /old\nseti <13>\n'
                        f'write {new} /live/new\nfreei <13>\n')
    subprocess.run(['debugfs', '-w', '-f', str(commands), str(image)], check=True, env=env)
    (here / 'reuse.img.gz').write_bytes(gzip.compress(image.read_bytes(), mtime=0))
