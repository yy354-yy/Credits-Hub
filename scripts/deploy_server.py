r"""Update the server at 62.234.154.114:8898 with the current local code.

Run from the project root:
    python scripts\deploy_server.py
or double-click update.cmd.

Steps: pack backend/app + backend/requirements.txt + frontend/dist +
deploy/server/{Dockerfile,start.sh} -> upload to /opt/ai-credits-hub ->
run bash start.sh on the server (rebuild image, restart container; data and
secrets are host mounts and stay untouched) -> wait -> print health.
"""
from __future__ import annotations

import getpass
import io
import os
import sys
import tarfile
import time
from pathlib import Path

import paramiko

HOST = os.environ.get("HUB_SSH_HOST", "62.234.154.114")
PORT = int(os.environ.get("HUB_SSH_PORT", "22"))
USER = os.environ.get("HUB_SSH_USER", "root")
REMOTE = "/opt/ai-credits-hub"
ROOT = Path(__file__).resolve().parent.parent
ARCHIVE = Path(os.environ.get("TEMP", "/tmp")) / "aicreditshub-update.tar.gz"

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass


def build_archive() -> Path:
    if ARCHIVE.exists():
        ARCHIVE.unlink()
    with tarfile.open(ARCHIVE, "w:gz") as tar:
        def add_tree(src: Path, prefix: str) -> None:
            for item in src.rglob("*"):
                if "__pycache__" in item.parts or item.suffix in {".pyc", ".map"}:
                    continue
                if item.is_file():
                    tar.add(item, arcname=prefix + item.relative_to(src).as_posix())

        add_tree(ROOT / "backend" / "app", "app/")
        tar.add(ROOT / "backend" / "requirements.txt", arcname="requirements.txt")
        add_tree(ROOT / "frontend" / "dist", "static/")
        for name in ("Dockerfile", "start.sh", "hub.service"):
            tar.add(ROOT / "deploy" / "server" / name, arcname=name)
    return ARCHIVE


def read_password() -> str:
    env = os.environ.get("HUB_SSH_PASSWORD")
    if env:
        return env
    pw_file = ROOT / "secrets" / "ssh_deploy.txt"
    if pw_file.exists():
        value = pw_file.read_text(encoding="utf-8").strip()
        if value:
            return value
    return getpass.getpass("SSH password: ")


def main() -> int:
    password = read_password()
    archive = build_archive()
    print("archive {:.2f} MB".format(archive.stat().st_size / 1024 / 1024))

    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    client.connect(HOST, port=PORT, username=USER, password=password, timeout=25)

    def run(cmd: str, timeout: int = 120) -> str:
        _, out, err = client.exec_command(cmd, timeout=timeout)
        try:
            return ((out.read() + err.read()) or b"").decode("utf-8", "replace").strip()
        except Exception:
            return "[read-timeout]"

    sftp = client.open_sftp()
    with io.open(archive, "rb") as fh:
        sftp.putfo(fh, "/root/aicreditshub-update.tar.gz")
    sftp.close()

    print(run("tar -xzf /root/aicreditshub-update.tar.gz -C " + REMOTE + " && echo extracted"))
    run("cd " + REMOTE + " && rm -f build.log && nohup bash start.sh > build.log 2>&1 & echo launched")
    print("restarting on server (image is rebuilt only when requirements change)...")

    finished = False
    for i in range(240):
        time.sleep(5)
        running = run('pgrep -f "[b]ash start.sh" >/dev/null && echo running || echo done')
        tail = run("tail -3 " + REMOTE + "/build.log 2>/dev/null")
        print("[{:>4}s] {} {}".format((i + 1) * 5, running, tail.replace("\n", " | ")[-150:]))
        if "done" in running:
            finished = True
            break
        low = tail.lower()
        if ("docker:" in low and ("error" in low or "failed" in low)) or "error:" in low:
            print("build failed, log tail:")
            print(run("tail -40 " + REMOTE + "/build.log"))
            client.close()
            return 1

    print("=== health ===")
    print(run("curl -s -m 8 http://127.0.0.1:8898/health/ready; echo; systemctl is-active hub; docker ps --format '{{.Names}} {{.Status}}' | grep ai-credits"))
    client.close()
    return 0 if finished else 1


if __name__ == "__main__":
    sys.exit(main())
