"""Prepare attributed upstream science datasets, without inventing gold labels."""

from __future__ import annotations

import hashlib
import io
import json
import re
import urllib.request
import zipfile
from pathlib import Path

PUBLIC_SOURCES = {
    "OpenBookQA": {
        "url": "https://ai2-public-datasets.s3.amazonaws.com/open-book-qa/OpenBookQA-V1-Sep2018.zip",
        "license": "Apache-2.0 (upstream repository; retain dataset attribution)",
        "attribution": "Mihaylov, Clark, Khot and Sabharwal (2018), OpenBookQA",
        "documentation": "https://github.com/allenai/OpenBookQA",
    },
    "SciQ": {
        "url": "https://ai2-public-datasets.s3.amazonaws.com/sciq/SciQ.zip",
        "license": "CC-BY-NC-3.0",
        "attribution": "Welbl, Liu and Gardner (2017), SciQ",
        "documentation": "https://huggingface.co/datasets/allenai/sciq",
    },
    "TQA": {
        "url": "https://ai2-public-datasets.s3.amazonaws.com/tqa/tqa_train_val_test.zip",
        "license": "CC-BY-SA-4.0",
        "attribution": "Kembhavi et al. (2017), Textbook Question Answering",
        "documentation": "https://registry.opendata.aws/allenai-tqa/",
    },
}


def _request(url, *, method="GET", headers=None):
    return urllib.request.urlopen(
        urllib.request.Request(
            url, method=method, headers={"User-Agent": "EduTriage-research-assets/1", **(headers or {})}
        ),
        timeout=90,
    )


class RemoteZipReader(io.RawIOBase):
    """Seekable HTTP range reader: fetch TQA text, not its 1.7 GB of images.

    If-Match binds every range to the same upstream ETag. Unexpected full-body
    responses are rejected rather than silently downloading the entire archive.
    """

    def __init__(self, url):
        self.url, self.position, self.bytes_fetched = url, 0, 0
        with _request(url, method="HEAD") as response:
            self.length = int(response.headers["Content-Length"])
            self.etag = response.headers.get("ETag", "")
        if not self.etag:
            raise ValueError("The upstream archive needs an ETag for consistent partial reads")

    def seekable(self):
        return True

    def readable(self):
        return True

    def tell(self):
        return self.position

    def seek(self, offset, whence=0):
        target = offset if whence == 0 else self.position + offset if whence == 1 else self.length + offset
        if not 0 <= target <= self.length:
            raise ValueError("ZIP seek is outside the remote archive")
        self.position = target
        return target

    def read(self, size=-1):
        remaining = self.length - self.position
        size = min(remaining, remaining if size is None or size < 0 else size)
        if not size:
            return b""
        if size > 128 * 1024 * 1024:
            raise ValueError("Refusing a single remote ZIP range larger than 128 MiB")
        start, stop = self.position, self.position + size - 1
        with _request(
            self.url, headers={"Range": f"bytes={start}-{stop}", "If-Match": self.etag}
        ) as response:
            if response.status != 206 or response.headers.get("ETag") != self.etag:
                raise ValueError("The upstream archive changed or does not support safe range reads")
            raw = response.read(size + 1)
        if len(raw) != size:
            raise ValueError("Remote archive range length mismatch")
        self.position += size
        self.bytes_fetched += size
        return raw


def prepare_public_source(name: str, directory: Path) -> dict:
    """Write a new source directory with upstream byte identities and licenses."""
    if name not in PUBLIC_SOURCES:
        raise ValueError("Unknown public source")
    directory = Path(directory)
    if directory.exists():
        manifest = directory / "source-manifest.json"
        if not manifest.is_file():
            raise ValueError(
                f"Partial source directory exists: {directory}; retain it and choose a new output"
            )
        recorded = json.loads(manifest.read_text(encoding="utf-8"))
        for member in recorded["members"]:
            if hashlib.sha256((directory / member["file"]).read_bytes()).hexdigest() != member["sha256"]:
                raise ValueError("A previously downloaded source file changed")
        return recorded
    source = PUBLIC_SOURCES[name]
    directory.mkdir(parents=True, exist_ok=False)
    if name == "TQA":
        remote = RemoteZipReader(source["url"])
        archive = zipfile.ZipFile(remote)
        identity = {
            "archive_etag": remote.etag,
            "archive_size_bytes": remote.length,
            "selection": "text_json_members_only",
            "archive_sha256": None,
        }
    else:
        with _request(source["url"]) as response:
            raw, etag = response.read(32 * 1024 * 1024), response.headers.get("ETag")
            if response.read(1):
                raise ValueError("Unexpectedly large public archive")
        archive = zipfile.ZipFile(io.BytesIO(raw))
        with (directory / "original.zip").open("xb") as handle:
            handle.write(raw)
        identity = {
            "archive_sha256": hashlib.sha256(raw).hexdigest(),
            "archive_etag": etag,
            "archive_size_bytes": len(raw),
            "selection": "all_text_data_members",
        }
    members = []
    try:
        for info in archive.infolist():
            base = Path(info.filename).name
            if name == "TQA":
                selected = bool(re.fullmatch(r"tqa_v\d+_(?:train|val|test)\.json", base))
            else:
                selected = not info.is_dir() and info.filename.lower().endswith(
                    (".json", ".jsonl", ".txt", "license", "readme")
                )
            if not selected:
                continue
            # Never extract paths supplied by a remote ZIP archive.
            filename = str(len(members)).zfill(3) + "-" + re.sub(r"[^A-Za-z0-9_.-]", "_", base)
            digest, count = hashlib.sha256(), 0
            with archive.open(info) as stream, (directory / filename).open("xb") as handle:
                while chunk := stream.read(1024 * 1024):
                    count += len(chunk)
                    if count > 128 * 1024 * 1024:
                        raise ValueError("A public text member exceeds the 128 MiB safety limit")
                    digest.update(chunk)
                    handle.write(chunk)
            members.append(
                {
                    "file": filename,
                    "upstream_member": info.filename,
                    "sha256": digest.hexdigest(),
                    "bytes": count,
                    "zip_crc32": f"{info.CRC:08x}",
                }
            )
    finally:
        archive.close()
    if not members:
        raise ValueError("The upstream source had no expected text data members")
    manifest = {
        "schema_version": 1,
        "source": name,
        **source,
        **identity,
        "members": members,
        "gold_label_status": "upstream_only_not_human_validated_for_EduRel_slices",
    }
    if name == "TQA":
        manifest["network_bytes_fetched"] = remote.bytes_fetched
    with (directory / "source-manifest.json").open("x", encoding="utf-8") as handle:
        json.dump(manifest, handle, indent=2, sort_keys=True)
    return manifest
