"""Run the existing NORTHSTAR bot and its authenticated dashboard API together."""
from __future__ import annotations

import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
STOP = False


def _stop_signal(_signum, _frame):
    global STOP
    STOP = True


def _prepare_data_dir():
    # Preserve an explicitly configured DATA_DIR. Otherwise move the app's
    # existing runtime JSON files into FadeHost's persistent /data volume
    # once, without overwriting anything already there.
    configured = os.getenv("DATA_DIR", "").strip()
    if configured:
        data_dir = Path(configured).expanduser()
    elif Path("/data").is_dir():
        data_dir = Path("/data")
        for name in ("paper_portfolio.json", "live_trading_state.json", "market_history.json"):
            source = BASE_DIR / name
            destination = data_dir / name
            if source.is_file() and not destination.exists():
                shutil.copy2(source, destination)
        os.environ["DATA_DIR"] = str(data_dir)
    else:
        data_dir = BASE_DIR
        os.environ["DATA_DIR"] = str(data_dir)

    data_dir.mkdir(parents=True, exist_ok=True)
    print(f"NORTHSTAR shared DATA_DIR: {data_dir}", flush=True)


def _stop_processes(processes):
    for process in processes:
        if process.poll() is None:
            process.terminate()
    deadline = time.time() + 20
    for process in processes:
        if process.poll() is None:
            remaining = max(0.1, deadline - time.time())
            try:
                process.wait(timeout=remaining)
            except subprocess.TimeoutExpired:
                process.kill()
    for process in processes:
        try:
            process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            pass


def main():
    if not os.getenv("DASHBOARD_API_TOKEN", "").strip():
        raise SystemExit("DASHBOARD_API_TOKEN is required; refusing to start an unauthenticated dashboard API.")
    _prepare_data_dir()
    port = os.getenv("PORT", "8080").strip()
    if not port.isdigit():
        raise SystemExit("PORT must be a numeric TCP port.")

    signal.signal(signal.SIGTERM, _stop_signal)
    signal.signal(signal.SIGINT, _stop_signal)

    bot = subprocess.Popen([sys.executable, str(BASE_DIR / "bot.py")], cwd=BASE_DIR)
    api = subprocess.Popen([
        sys.executable, "-m", "gunicorn",
        "--bind", f"0.0.0.0:{port}",
        "--workers", "1",
        "--threads", "4",
        "--timeout", "30",
        "--access-logfile", "-",
        "--error-logfile", "-",
        "dashboard:app",
    ], cwd=BASE_DIR)

    processes = [bot, api]
    print(f"NORTHSTAR bot PID={bot.pid}; dashboard API PID={api.pid}; port={port}", flush=True)
    try:
        while not STOP:
            for process in processes:
                code = process.poll()
                if code is not None:
                    print(f"Child process {process.pid} exited with code {code}; stopping the other service.", flush=True)
                    return code or 1
            time.sleep(1)
        return 0
    finally:
        _stop_processes(processes)


if __name__ == "__main__":
    raise SystemExit(main())
