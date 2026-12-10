"""Read a remote ZIP through HTTP ranges and extract selected BIRD SQLite files."""
from __future__ import annotations

import argparse
import io
import shutil
import zipfile
from pathlib import Path

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from .download_databases import ARCHIVE_URL


class RangeReader(io.RawIOBase):
    def __init__(self, url: str, block_size: int = 1024 * 1024):
        self.session = requests.Session()
        self.session.mount("https://", HTTPAdapter(max_retries=Retry(total=5, backoff_factor=1)))
        self.url = url
        head = self.session.head(url, timeout=40)
        head.raise_for_status()
        self.size = int(head.headers["Content-Length"])
        self.position = 0
        self.block_size = block_size
        self.cache: dict[int, bytes] = {}

    def readable(self):
        return True

    def seekable(self):
        return True

    def tell(self):
        return self.position

    def seek(self, offset, whence=io.SEEK_SET):
        self.position = [offset, self.position + offset, self.size + offset][whence]
        return self.position

    def read(self, size=-1):
        if size < 0:
            size = self.size - self.position
        end = min(self.position + size, self.size)
        chunks = []
        while self.position < end:
            index = self.position // self.block_size
            if index not in self.cache:
                start = index * self.block_size
                stop = min(start + self.block_size, self.size) - 1
                response = self.session.get(self.url, headers={"Range": f"bytes={start}-{stop}"}, timeout=120)
                response.raise_for_status()
                if response.status_code != 206:
                    raise IOError("Server did not honor HTTP Range")
                self.cache[index] = response.content
                if len(self.cache) > 6:
                    self.cache.pop(next(iter(self.cache)))
            block = self.cache[index]
            within = self.position % self.block_size
            take = min(end - self.position, len(block) - within)
            chunks.append(block[within:within + take])
            self.position += take
        return b"".join(chunks)

    def close(self):
        self.session.close()
        super().close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--db-ids", nargs="+", default=["thrombosis_prediction", "toxicology"])
    parser.add_argument("--db-root", type=Path, default=Path("data/bird/dev_databases"))
    args = parser.parse_args()
    with RangeReader(ARCHIVE_URL) as reader, zipfile.ZipFile(reader) as archive:
        for db_id in args.db_ids:
            matches = [name for name in archive.namelist() if name.replace("\\", "/").endswith(f"/{db_id}/{db_id}.sqlite")]
            if len(matches) != 1:
                raise ValueError(f"Expected one SQLite for {db_id}, got {matches}")
            destination = args.db_root / db_id / f"{db_id}.sqlite"
            destination.parent.mkdir(parents=True, exist_ok=True)
            if not destination.is_file():
                with archive.open(matches[0]) as source, destination.open("wb") as target:
                    shutil.copyfileobj(source, target)
                print(f"Extracted {destination}: {destination.stat().st_size:,} bytes")
            descriptions = [name for name in archive.namelist()
                            if f"/{db_id}/database_description/" in name.replace("\\", "/") and name.lower().endswith(".csv")]
            extracted = 0
            for name in descriptions:
                description_path = destination.parent / "database_description" / Path(name).name
                description_path.parent.mkdir(parents=True, exist_ok=True)
                if not description_path.is_file():
                    with archive.open(name) as source, description_path.open("wb") as target:
                        shutil.copyfileobj(source, target)
                    extracted += 1
            print(f"Found {len(descriptions)} column-description CSVs for {db_id}; extracted {extracted} new files")


if __name__ == "__main__":
    main()
