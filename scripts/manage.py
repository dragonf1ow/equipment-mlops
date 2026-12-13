"""One entry point for deployment and acceptance; subprocesses fail visibly."""

import argparse
import hashlib
import json
import os
import secrets
import shutil
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]


def command(*args: str, capture: bool = False) -> subprocess.CompletedProcess[str]:
    return subprocess.run(args, cwd=ROOT, check=True, text=True, capture_output=capture)


def compose(*args: str) -> subprocess.CompletedProcess[str]:
    return command("docker", "compose", *args)


def job(*args: str) -> None:
    compose("run", "--rm", "--no-deps", "trainer", *args)


def preflight() -> bool:
    checks = {}
    for name, args in {
        "docker_engine": ["docker", "info", "--format", "{{.ServerVersion}}"],
        "compose": ["docker", "compose", "version", "--short"],
        "network": ["curl", "-I", "--max-time", "10", "https://pypi.org/simple/"],
    }.items():
        try:
            result = subprocess.run(args, capture_output=True, text=True, timeout=15)
            checks[name] = {
                "ok": result.returncode == 0,
                "exit_code": result.returncode,
                "output": (result.stdout + result.stderr)[-3000:],
            }
        except (OSError, subprocess.TimeoutExpired) as error:
            checks[name] = {"ok": False, "error": str(error)}
    checks["python"] = {"version": sys.version, "planned": "3.12.10 in container"}
    checks["disk"] = {"free_gib": round(shutil.disk_usage(ROOT).free / 2**30, 1)}
    folder = ROOT / "artifacts"
    folder.mkdir(exist_ok=True)
    report = {"checked_at": datetime.now(UTC).isoformat(), "checks": checks}
    (folder / "environment.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    )
    for key, value in checks.items():
        print(key, "OK" if value.get("ok") else "BLOCKED" if "ok" in value else value)
    return all(v["ok"] for v in checks.values() if "ok" in v)


def stage_archive(manifest: dict[str, str]) -> None:
    """Download on the host when the verified archive is not already available."""
    target = ROOT / ".runtime/input/ai4i.zip"
    expected = manifest["archive_sha256"]
    if target.is_file() and hashlib.sha256(target.read_bytes()).hexdigest() == expected:
        return
    with urlopen(manifest["archive_url"], timeout=60) as response:
        payload = response.read(5_000_000)
    if hashlib.sha256(payload).hexdigest() != expected:
        raise ValueError("Контрольная сумма загруженного архива UCI не совпадает")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(payload)


def configure_n8n_owner() -> None:
    script = """
        const fs = require("node:fs");
        const base = "http://127.0.0.1:5678/rest";
        (async () => {
            const response = await fetch(base + "/settings");
            if (!response.ok) throw new Error("n8n settings HTTP " + response.status);
            const state = await response.json();
            if (!state.data.userManagement.showSetupOnFirstLoad) return;
            const data = fs.readFileSync(0, "utf8");
            const setup = await fetch(base + "/owner/setup", {
                method: "POST", headers: {"Content-Type": "application/json"}, body: data,
            });
            if (!setup.ok) throw new Error("n8n owner setup HTTP " + setup.status);
            process.stdout.write("created");
        })().catch(error => { console.error(error.message); process.exitCode = 1; });
    """
    folder = ROOT / ".secrets"
    folder.mkdir(mode=0o700, exist_ok=True)
    file = folder / "local-owner.json"
    if file.exists():
        payload = file.read_text()
    else:
        payload = json.dumps(
            {
                "email": "owner@equipment.local",
                "firstName": "Equipment",
                "lastName": "Owner",
                "password": "A9" + secrets.token_urlsafe(27),
            }
        )
    result = subprocess.run(
        ["docker", "compose", "exec", "-T", "n8n", "node", "-e", script],
        cwd=ROOT,
        input=payload,
        text=True,
        capture_output=True,
        check=True,
    )
    if result.stdout.strip() == "created" and not file.exists():
        with os.fdopen(os.open(file, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w") as stream:
            stream.write(payload)


def bootstrap() -> None:
    if not preflight():
        raise RuntimeError("Среда не готова: см. artifacts/environment.json")
    if not (ROOT / ".env").exists():
        command(sys.executable, "scripts/configure.py")
    compose("config", "--quiet")
    if os.environ.get("EQUIPMENT_REUSE_IMAGE") == "1":
        command("docker", "image", "inspect", "equipment-mlops:1.0.0", capture=True)
    else:
        compose("build", "mlflow")
    compose("up", "-d", "--wait", "postgres", "kafka", "mlflow")
    compose("run", "--rm", "--no-deps", "kafka-init")
    # First download pins bytes from the official HTTPS source; no fabricated checksum.
    manifest = json.loads((ROOT / "configs/dataset.json").read_text())
    if manifest["archive_sha256"] is None:
        job("python", "-m", "src.data.download", "--accept-first-download")
    else:
        raw_archive = ROOT / "data/raw/ai4i.zip"
        if not raw_archive.is_file() or (
            hashlib.sha256(raw_archive.read_bytes()).hexdigest() != manifest["archive_sha256"]
        ):
            stage_archive(manifest)
    job("dvc", "repro")
    job("dvc", "push")
    job("python", "-m", "src.training.registry")
    compose("up", "-d", "--wait", "api", "n8n", "monitoring", "prometheus", "grafana")
    configure_n8n_owner()
    compose("run", "--rm", "--no-deps", "n8n-init")
    compose("restart", "n8n")
    compose("up", "-d", "--wait", "n8n")
    print("Инфраструктура запущена. Проверка обработки телеметрии: make demo")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "action",
        choices=[
            "preflight",
            "bootstrap",
            "up",
            "down",
            "prepare",
            "train",
            "register",
            "producer",
            "demo",
            "logs",
            "restore",
            "switch",
        ],
    )
    parser.add_argument("--version")
    args, remaining = parser.parse_known_args()
    if args.action == "preflight":
        sys.exit(0 if preflight() else 2)
    elif args.action == "bootstrap":
        bootstrap()
    elif args.action == "up":
        compose("up", "-d", "--wait", "api", "n8n", "monitoring", "prometheus", "grafana")
    elif args.action == "down":
        compose("down")
    elif args.action == "prepare":
        job("dvc", "repro", "prepare")
    elif args.action == "train":
        job("dvc", "repro", "train")
    elif args.action == "register":
        job("python", "-m", "src.training.registry")
    elif args.action == "producer":
        compose(
            "run",
            "--rm",
            "--name",
            "equipment-demo-producer",
            "producer",
            "python",
            "-m",
            "src.producer.main",
            *remaining,
        )
    elif args.action == "demo":
        job("python", "scripts/demo.py")
    elif args.action == "logs":
        compose("logs", "--tail", "100", "-f", *remaining)
    elif args.action == "restore":
        job("python", "scripts/verify_dvc.py")
    elif args.action == "switch":
        if not args.version:
            parser.error("--version обязателен")
        job("python", "-m", "src.training.registry", "--switch", args.version)
        compose("restart", "api")


if __name__ == "__main__":
    main()
