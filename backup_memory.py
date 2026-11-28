# Copyright (c) 2026 Michael Trejo
# SPDX-License-Identifier: MIT
"""Offline backup of ELE's ChromaDB directory. Stop ELE before running."""
import argparse
from datetime import datetime, timezone
from pathlib import Path
import shutil
import sys


def backup(source, destination):
    source = Path(source).expanduser().resolve()
    destination = Path(destination).expanduser().resolve()
    if not source.is_dir():
        raise FileNotFoundError(source)
    if destination == source or source in destination.parents:
        raise ValueError('Backup must be outside the source directory')
    destination.mkdir(parents=True, exist_ok=True)
    name = 'ele-chromadb-' + datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    archive = shutil.make_archive(str(destination / name), 'zip', root_dir=source)
    return archive

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', help='Existing ChromaDB persistence directory')
    parser.add_argument('destination', help='Backup output directory')
    args = parser.parse_args()
    print('Stop ELE before running this backup; live database copies may be inconsistent.', file=sys.stderr)
    print(backup(args.source, args.destination))
