"""One-command setup for a fresh WikiTime clone (Python 3.12/3.13 + Docker Compose)."""

import argparse
import os
import secrets
import subprocess
import sys
import venv
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def run(*command):
    """Fail immediately if any setup or verification command fails."""
    subprocess.run(command, cwd=ROOT, check=True)


def ensure_private_env():
    """Create new local credentials once; never replace an existing .env."""
    path = ROOT / ".env"
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        print("Keeping existing .env (credentials unchanged).", flush=True)
        return
    with os.fdopen(fd, "w", encoding="utf-8") as file:
        file.write(f"MARIADB_ROOT_PASSWORD={secrets.token_hex(24)}\n")
        file.write(f"WIKITIME_DB_PASSWORD={secrets.token_hex(24)}\n")
        file.write("WIKITIME_DB_PORT=3307\n")
    print("Created private local .env; no passwords printed.", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true",
                        help="Bootstrap twice, run tests, and exit without launching the UI.")
    parser.add_argument("--app-port", type=int, default=8501,
                        help="Local Streamlit port (default 8501).")
    args = parser.parse_args()
    if not 1 <= args.app_port <= 65535:
        parser.error("--app-port must be between 1 and 65535")
    if sys.version_info[:2] not in ((3, 12), (3, 13)):
        parser.error("Use Python 3.12 or 3.13.")

    run("docker", "compose", "version")
    run("docker", "info", "--format", "{{.ServerVersion}}")
    ensure_private_env()
    env_dir = ROOT / ".venv"
    python = env_dir / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if not python.is_file():
        venv.EnvBuilder(with_pip=True).create(env_dir)
    expected = sys.version_info[:2]
    run(str(python), "-c",
        f"import sys; assert sys.version_info[:2] == {expected!r}, "
        "'Existing .venv must match the Python version used for quickstart'")
    run(str(python), "-m", "pip", "install", "-r", "requirements.txt")
    run("docker", "compose", "config", "--quiet")
    run("docker", "compose", "up", "-d", "--wait")
    run(str(python), "scripts/bootstrap_wikitime.py")
    if args.check:
        # Repeat on the same volume; integration checks verify no duplicate
        # revisions or extra correction versions were created.
        run(str(python), "scripts/bootstrap_wikitime.py")
    run(str(python), "-m", "unittest", "discover", "-s", "tests", "-v")
    print("WikiTime setup and verification passed.", flush=True)
    if not args.check:
        print(f"Open http://127.0.0.1:{args.app_port}", flush=True)
        run(str(python), "-m", "streamlit", "run", "app.py",
            "--server.address", "127.0.0.1", "--server.port", str(args.app_port))


if __name__ == "__main__":
    try:
        main()
    except (OSError, subprocess.CalledProcessError) as error:
        print(f"Setup stopped: {error}", file=sys.stderr)
        sys.exit(1)
    except KeyboardInterrupt:
        print("\nStopped. Database volume preserved.", file=sys.stderr)
        sys.exit(130)
