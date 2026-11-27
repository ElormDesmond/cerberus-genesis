import psutil
import platform
import subprocess
import os
import socket
import getpass
import json
from typing import Dict, Any
from langchain.tools import tool

SOCKET_PATH = "/tmp/cerberus.sock"


def _read_go_sensor():
    """Low-latency read from the Go nervous system. Returns dict or None."""
    try:
        if os.path.exists(SOCKET_PATH):
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
                s.settimeout(0.1)
                s.connect(SOCKET_PATH)
                data = s.recv(1024)
                if data:
                    return json.loads(data.decode())
    except Exception:
        pass
    return None


def get_active_window() -> str:
    """Gets the name of the currently active window on X11."""
    try:
        env = os.environ.copy()
        if "DISPLAY" not in env:
            env["DISPLAY"] = ":0"
        res = subprocess.run(
            ["xdotool", "getactivewindow", "getwindowname"],
            capture_output=True,
            text=True,
            timeout=0.5,
            env=env
        )
        if res.returncode == 0:
            return res.stdout.strip()
    except Exception:
        pass
    return "unknown"


def get_ambient_state() -> str:
    """A compact, always-on snapshot of the environment for prompt injection.
    This is what gives Genesis situational awareness without polling tools."""
    stats = _read_go_sensor()
    if stats:
        cpu = f"{float(stats.get('cpu_usage', 0)):.0f}"
        mem = f"{float(stats.get('mem_usage', 0)):.0f}"
        source = "go-sensor"
    else:
        cpu = f"{psutil.cpu_percent():.0f}"
        mem = f"{psutil.virtual_memory().percent:.0f}"
        source = "psutil"
    try:
        user = getpass.getuser()
    except Exception:
        user = "admin"
    host = platform.node()
    import datetime
    now = datetime.datetime.now().strftime("%a %H:%M")
    active_win = get_active_window()
    if len(active_win) > 80:
        active_win = active_win[:77] + "..."
    return (f"[ENV] time={now} host={host} user={user} os={platform.system()} "
            f"cpu={cpu}% ram={mem}% active_window=\"{active_win}\" sensor={source}")


# 1. System Monitoring Tool
@tool
def get_system_stats() -> str:
    """Gathers real-time CPU, RAM, and Disk metrics of the host Linux machine. Prefers low-latency Go sensor if available."""
    os_info = platform.platform()

    # Attempt Go Socket
    stats = _read_go_sensor()
    if stats:
        return (f"System Stats (Go): CPU {stats['cpu_usage']}%, "
                f"RAM {stats['mem_usage']}%, "
                f"Disk {stats.get('disk_usage', 'N/A')}%. OS: {os_info}")

    # Python Fallback
    stats = {
        "cpu": f"{psutil.cpu_percent()}%",
        "memory": f"{psutil.virtual_memory().percent}%",
        "disk": f"{psutil.disk_usage('/').percent}%"
    }
    return f"System Stats (Python): CPU {stats['cpu']}, RAM {stats['memory']}, Disk {stats['disk']}. OS: {os_info}"

# 2. Shell Execution Tool
@tool
def execute_bash_command(command: str) -> str:
    """Executes a bash command on the host Linux machine and returns the output. Use this for file management, system audits, or security scans."""
    try:
        result = subprocess.run(
            command, 
            shell=True, 
            capture_output=True, 
            text=True, 
            timeout=30
        )
        if result.returncode == 0:
            return result.stdout if result.stdout else "Command executed successfully."
        else:
            return f"Error: {result.stderr}"
    except Exception as e:
        return f"Error: {str(e)}"
