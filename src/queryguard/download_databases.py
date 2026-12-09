"""Download official BIRD archive and extract selected SQLite databases only."""
from __future__ import annotations

import argparse
import shutil
import zipfile
from pathlib import Path

import requests


ARCHIVE_URL = "https://bird-bench.oss-cn-beijing.aliyuncs.com/minidev.zip"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--db-ids", nargs="+", default=["thrombosis_prediction", "card_games"])
    parser.add_argument("--archive", type=Path, default=Path("data/bird/minidev.zip"))
    parser.add_argument("--db-root", type=Path, default=Path("data/bird/dev_databases"))
    args = parser.parse_args()
    args.archive.parent.mkdir(parents=True, exist_ok=True)
    if not args.archive.is_file() or not zipfile.is_zipfile(args.archive):
        with requests.get(ARCHIVE_URL, stream=True, timeout=120) as response:
            response.raise_for_status()
            with args.archive.open("wb") as target:
                for chunk in response.iter_content(chunk_size=1024 * 1024):
                    target.write(chunk)
    with zipfile.ZipFile(args.archive) as archive:
        for db_id in args.db_ids:
            matches = [name for name in archive.namelist() if name.replace("\\", "/").endswith(f"/{db_id}/{db_id}.sqlite")]
            if len(matches) != 1:
                raise ValueError(f"Expected exactly one SQLite file for {db_id}; found {matches}")
            destination = args.db_root / db_id / f"{db_id}.sqlite"
            destination.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(matches[0]) as source, destination.open("wb") as target:
                shutil.copyfileobj(source, target)
            print(f"Extracted {destination} ({destination.stat().st_size:,} bytes)")


if __name__ == "__main__":
    main()
