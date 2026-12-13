"""Fail closed until the source digest has been independently reviewed."""

import argparse
import json
from pathlib import Path
from urllib.request import urlopen
from zipfile import ZipFile

from src.common.files import digest, parameters, save_json


def download(accept_first_download: bool = False) -> dict[str, object]:
    config = parameters()["data"]
    manifest_path = Path(config["manifest"])
    manifest = json.loads(manifest_path.read_text())
    output = Path("data/raw")
    output.mkdir(parents=True, exist_ok=True)
    archive = output / "ai4i.zip"
    staged = Path(".runtime/input/ai4i.zip")
    if manifest["archive_sha256"] and staged.is_file():
        archive.write_bytes(staged.read_bytes())
    else:
        with urlopen(config["url"], timeout=60) as response:
            archive.write_bytes(response.read(5_000_000))
    actual = digest(archive)
    if manifest["archive_sha256"] is None and not accept_first_download:
        raise ValueError(
            "Нет доверенной контрольной суммы: сначала review-download, затем review manifest"
        )
    if manifest["archive_sha256"] is not None and actual != manifest["archive_sha256"]:
        raise ValueError("Контрольная сумма архива не совпадает")
    with ZipFile(archive) as source:
        name = next(n for n in source.namelist() if Path(n).name == "ai4i2020.csv")
        (output / "ai4i2020.csv").write_bytes(source.read(name))
    csv_hash = digest(output / "ai4i2020.csv")
    if manifest["csv_sha256"] is not None and csv_hash != manifest["csv_sha256"]:
        raise ValueError("Контрольная сумма CSV не совпадает")
    if accept_first_download:
        manifest.update(
            archive_sha256=actual,
            csv_sha256=csv_hash,
            verification_status="first_download_pinned_review_source_before_commit",
        )
        save_json(manifest_path, manifest)
    save_json(output / "provenance.json", manifest)
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--accept-first-download", action="store_true")
    download(parser.parse_args().accept_first_download)
