#!/usr/bin/env python3
"""
Cerberus device-activated launcher.

Watches the PipeWire audio graph and, the moment a NEW audio INPUT device shows
up (Bluetooth headset, USB mic, wired/USB earphones-with-mic), launches Genesis
in GUI + continuous-voice mode — no terminal, no typing. Genesis boots, greets,
and starts listening on its own, so plugging in your headset is the only thing
you have to do.

Runs as a `systemd --user` service (see install_listener.sh). Diagnostics:
    venv/bin/python system/device_watch.py --once    # print detected input devices
"""
import os
import sys
import json
import time
import shutil
import subprocess
import logging

PROJECT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # .../cerberus
VENV_PY = os.path.join(PROJECT_DIR, "venv", "bin", "python")
MAIN = os.path.join(PROJECT_DIR, "main.py")
LOG_PATH = os.path.join(PROJECT_DIR, "cerberus_listener.log")
GENESIS_OUT = os.path.join(PROJECT_DIR, "cerberus_genesis_gui.out")

POLL_SECONDS = 6.0         # was 2.0 — pw-dump is expensive; polling it every 2s
                           # (and hanging to its timeout) kept a CPU core busy.
RELAUNCH_DEBOUNCE = 15.0   # never try to launch more than once per N seconds

logging.basicConfig(
    filename=LOG_PATH, level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
log = logging.getLogger("cerberus.listener")


def _run(cmd):
    # Short timeout: a wedged pw-dump used to block for 10s every poll. Fail fast
    # instead so the watcher loop stays cheap and responsive.
    return subprocess.run(cmd, capture_output=True, text=True, timeout=3)


def list_input_sources() -> dict:
    """Return {node_id: description} for every audio INPUT (source) node, i.e.
    anything you could speak into — built-in mic, BT headset, USB mic, etc."""
    try:
        res = _run(["pw-dump"])
        data = json.loads(res.stdout or "[]")
    except Exception as e:
        log.warning("pw-dump failed: %s", e)
        return {}
    sources = {}
    for obj in data:
        props = ((obj.get("info") or {}).get("props")) or {}
        media_class = props.get("media.class", "") or ""
        if media_class.startswith("Audio/Source"):
            sources[obj.get("id")] = (
                props.get("node.description")
                or props.get("node.nick")
                or props.get("node.name")
                or str(obj.get("id"))
            )
    return sources


def genesis_running() -> bool:
    try:
        return _run(["pgrep", "-f", "main.py --gui"]).returncode == 0
    except Exception:
        return False


def launch_genesis(trigger: str = ""):
    if genesis_running():
        log.info("input device connected (%s) — Genesis already running, skip", trigger)
        return
    env = os.environ.copy()
    # The GUI needs a display; fall back to :0 if the service didn't inherit one.
    env.setdefault("DISPLAY", ":0")
    xauth = os.path.join(os.path.expanduser("~"), ".Xauthority")
    if os.path.exists(xauth):
        env.setdefault("XAUTHORITY", xauth)
    log.info("ACTIVATING GENESIS — trigger: %s", trigger)
    try:
        with open(GENESIS_OUT, "ab") as out:
            subprocess.Popen(
                [VENV_PY, MAIN, "--gui"],
                cwd=PROJECT_DIR, env=env,
                stdout=out, stderr=subprocess.STDOUT,
                start_new_session=True,   # fully detach from the watcher
            )
    except Exception as e:
        log.error("failed to launch Genesis: %s", e)


def main():
    if not shutil.which("pw-dump"):
        log.error("pw-dump not found — cannot watch audio devices.")
        return
    if not os.path.exists(VENV_PY) or not os.path.exists(MAIN):
        log.error("Genesis not found at %s / %s", VENV_PY, MAIN)
        return

    if "--once" in sys.argv:   # diagnostic snapshot
        print(json.dumps(list_input_sources(), indent=2))
        return

    known = list_input_sources()
    log.info("listener online. baseline input devices: %s", list(known.values()))
    last_launch = 0.0

    while True:
        time.sleep(POLL_SECONDS)
        current = list_input_sources()
        if not current and not known:
            continue
        new_ids = set(current) - set(known)
        known = current   # reset baseline so a later reconnect re-triggers
        if new_ids and (time.time() - last_launch) > RELAUNCH_DEBOUNCE:
            names = ", ".join(current[i] for i in new_ids)
            last_launch = time.time()
            launch_genesis(trigger=names)


if __name__ == "__main__":
    main()
