"""Start a local PostgreSQL for development and tests, with no system install.

Uses the PostgreSQL binaries bundled with the ``pgserver`` package (installed by ``requirements-dev.txt``).
The data directory is created on first use and kept between runs.

    python scripts/dev_db.py            # create if needed, start on 127.0.0.1:50001, create both databases
    python scripts/dev_db.py status
    python scripts/dev_db.py stop

Databases ``medflux`` (the app) and ``medflux_test`` (the integration tests) match the defaults in
``app/core/config.py`` and ``tests/conftest.py``. Trust authentication on the loopback interface only:
this is a throwaway development database, not a deployment recipe.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

import pgserver

BIN = Path(pgserver.__file__).parent / "pginstall" / "bin"
REPO = Path(__file__).resolve().parents[2]
DATABASES = ("medflux", "medflux_test")
IS_WINDOWS = sys.platform == "win32"


def tool(name: str) -> str:
    return str(BIN / (f"{name}.exe" if IS_WINDOWS else name))


def run(args: list[str], *, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(args, capture_output=True, text=True, stdin=subprocess.DEVNULL, check=check)


def is_running(data: Path) -> bool:
    return run([tool("pg_ctl"), "-D", str(data), "status"], check=False).returncode == 0


def start(data: Path, port: int) -> None:
    if not (data / "PG_VERSION").exists():
        data.parent.mkdir(parents=True, exist_ok=True)
        run([tool("initdb"), "-D", str(data), "-U", "postgres", "--auth=trust", "-E", "UTF8", "--locale=C"])
        print(f"initialised a new cluster in {data}")
    if is_running(data):
        print("PostgreSQL is already running")
    else:
        log = data.parent / "postgres.log"
        # Detach fully: a server that inherits this process's pipes would keep a calling terminal or CI step waiting.
        flags = (subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP) if IS_WINDOWS else 0
        subprocess.run(
            [tool("pg_ctl"), "-D", str(data), "-o", f"-p {port} -h 127.0.0.1", "-l", str(log), "-w", "start"],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=flags, check=True,
        )
        print(f"PostgreSQL started on 127.0.0.1:{port} (log: {log})")
    for name in DATABASES:
        created = run([tool("createdb"), "-h", "127.0.0.1", "-p", str(port), "-U", "postgres", name], check=False)
        if created.returncode == 0:
            print(f"created database {name}")
        elif "already exists" not in created.stderr:
            raise SystemExit(f"could not create database {name}: {created.stderr.strip()}")
    print(f"ready: postgresql+psycopg://postgres:@127.0.0.1:{port}/medflux")


def stop(data: Path) -> None:
    if not is_running(data):
        print("PostgreSQL is not running")
        return
    run([tool("pg_ctl"), "-D", str(data), "-m", "fast", "-w", "stop"])
    print("PostgreSQL stopped")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", nargs="?", choices=["start", "stop", "status"], default="start")
    parser.add_argument("--port", type=int, default=50001)
    parser.add_argument("--data", type=Path, default=REPO / "database" / ".pgdata")
    args = parser.parse_args()
    if args.command == "start":
        start(args.data, args.port)
    elif args.command == "stop":
        stop(args.data)
    else:
        print("running" if is_running(args.data) else "stopped")


if __name__ == "__main__":
    main()
