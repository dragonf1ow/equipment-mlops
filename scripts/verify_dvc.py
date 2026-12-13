"""Verify cache-independent recovery; preserve originals if remote access fails."""

import hashlib
import shutil
import subprocess
import tempfile
from pathlib import Path

from src.common.files import save_json


def hashes(root: Path) -> dict[str, str]:
    return {
        str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in root.rglob("*")
        if p.is_file()
    }


def main() -> None:
    subprocess.run(["dvc", "push"], check=True)
    targets = [Path("data/raw"), Path("data/processed"), Path("models/champion")]
    before = {str(p): hashes(p) for p in targets}
    if any(not v for v in before.values()):
        raise RuntimeError("Нет обученной модели или данных")
    cache = Path(".dvc/cache")
    with tempfile.TemporaryDirectory(prefix="dvc-recovery-", dir=".") as temporary:
        backup = Path(temporary)
        moved = []
        succeeded = False
        try:
            for i, target in enumerate([*targets, cache]):
                if target.exists():
                    shutil.move(str(target), str(backup / str(i)))
                    moved.append((target, backup / str(i)))
            subprocess.run(["dvc", "pull"], check=True)
            after = {str(p): hashes(p) for p in targets}
            if before != after:
                raise AssertionError("Хеши восстановленных артефактов отличаются")
            prepared = hashes(Path("data/processed"))
            subprocess.run(["dvc", "repro", "--force", "prepare"], check=True)
            if hashes(Path("data/processed")) != prepared:
                raise AssertionError("Подготовка не воспроизводится")
            save_json(
                "artifacts/runtime/dvc-recovery.json",
                {
                    "status": "passed",
                    "cache_was_removed": True,
                    "hashes": after,
                    "prepare_reproducible": True,
                },
            )
            succeeded = True
        finally:
            for index, (target, saved) in enumerate(moved):
                if not succeeded:
                    if target.exists():
                        shutil.move(str(target), str(backup / f"failed-{index}"))
                    shutil.move(str(saved), str(target))
                elif not target.exists():
                    shutil.move(str(saved), str(target))


if __name__ == "__main__":
    main()
