#!/usr/bin/env python3
"""
scheduler.py - Twice-Daily Automatic Pipeline Scheduler (Windows Task Scheduler).
Schedules the Hunter Master Pipeline to run automatically twice a day at peak
recruiter visibility windows (09:30 AM and 05:30 PM local time) whenever the PC is on,
with battery-safe execution and StartWhenAvailable catch-up.
"""

import argparse
import csv
from datetime import datetime
import io
import json
from pathlib import Path
import subprocess
import sys

BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from config_loader import APPLICATIONS_DIR

LOGS_DIR = APPLICATIONS_DIR / "logs"
TASK_PREFIX = "HunterMasterPipeline"
DEFAULT_SCHEDULE_TIMES = ("09:30", "17:30")


def _python_exe(silent: bool = True) -> Path:
    venv_dir = BASE_DIR / "venv" / "Scripts"
    if silent and (venv_dir / "pythonw.exe").exists():
        return venv_dir / "pythonw.exe"
    if (venv_dir / "python.exe").exists():
        return venv_dir / "python.exe"
    return Path(sys.executable)


def build_task_definitions(times: tuple[str, ...] = DEFAULT_SCHEDULE_TIMES) -> list[dict]:
    """Build deterministic task definitions for the requested HH:MM daily times."""
    py_exe = _python_exe(silent=True)
    script_path = Path(__file__).resolve()
    defs = []
    for t in times:
        hhmm = t.strip()
        suffix = hhmm.replace(":", "")
        defs.append({
            "name": f"{TASK_PREFIX}_{suffix}",
            "time": hhmm,
            "executable": str(py_exe),
            "arguments": f'"{script_path}" --run-now',
            "working_dir": str(BASE_DIR),
        })
    return defs


def run_scheduled_cycle() -> int:
    """Execute one full automated pipeline cycle and write a timestamped log file."""
    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    log_file = LOGS_DIR / f"scheduled_{stamp}.log"
    py_cli = _python_exe(silent=False)
    cmd = [
        str(py_cli),
        str(BASE_DIR / "pipeline.py"),
        "--track", "all",
        "--mode", "auto",
        "--outreach-mode", "auto",
        "--email-outreach",
        "--linkedin-outreach",
    ]
    with open(log_file, "w", encoding="utf-8") as lf:
        lf.write(f"[*] Scheduled run started at {datetime.now().isoformat()}\n")
        lf.flush()
        proc = subprocess.run(cmd, cwd=str(BASE_DIR), stdout=lf, stderr=subprocess.STDOUT, text=True)
        lf.write(f"\n[*] Finished with exit code {proc.returncode} at {datetime.now().isoformat()}\n")
    return proc.returncode


def install_daily_tasks(times: tuple[str, ...] = DEFAULT_SCHEDULE_TIMES) -> list[dict]:
    """Register daily Windows Scheduled Tasks that run automatically when the PC is on."""
    results = []
    if not sys.platform.startswith("win"):
        return [{"name": d["name"], "installed": False, "error": "Windows Task Scheduler only"} for d in build_task_definitions(times)]

    for td in build_task_definitions(times):
        ps_cmd = (
            f"$action = New-ScheduledTaskAction -Execute '{td['executable']}' "
            f"-Argument '{td['arguments']}' -WorkingDirectory '{td['working_dir']}'; "
            f"$trigger = New-ScheduledTaskTrigger -Daily -At '{td['time']}'; "
            "$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries "
            "-StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Hours 1); "
            f"Register-ScheduledTask -TaskName '{td['name']}' -Action $action -Trigger $trigger "
            "-Settings $settings -Description 'Hunter Master Automated Job Pipeline (2x Daily)' -Force | Out-Null"
        )
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps_cmd],
            capture_output=True, text=True, timeout=20,
        )
        results.append({
            "name": td["name"],
            "time": td["time"],
            "installed": proc.returncode == 0,
            "error": (proc.stderr or "").strip(),
        })
    return results


def get_schedule_status() -> list[dict]:
    """Query Windows Task Scheduler for active HunterMasterPipeline tasks."""
    if not sys.platform.startswith("win"):
        return []
    ps_cmd = (
        f"Get-ScheduledTask -TaskName '{TASK_PREFIX}*' -ErrorAction SilentlyContinue | "
        "ForEach-Object { "
        "$info = $_ | Get-ScheduledTaskInfo; "
        "$trig = ($_.Triggers | Select-Object -First 1); "
        "[PSCustomObject]@{ "
        "name = $_.TaskName; "
        "state = $_.State.ToString(); "
        "start_boundary = if($trig){$trig.StartBoundary}else{''}; "
        "next_run = if($info.NextRunTime){$info.NextRunTime.ToString('yyyy-MM-dd HH:mm:ss')}else{''}; "
        "last_run = if($info.LastRunTime -and $info.LastRunTime.Year -gt 2000){$info.LastRunTime.ToString('yyyy-MM-dd HH:mm:ss')}else{'Never'}; "
        "last_result = $info.LastTaskResult "
        "} } | ConvertTo-Json -Compress"
    )
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps_cmd],
        capture_output=True, text=True, timeout=15,
    )
    raw = (proc.stdout or "").strip()
    if not raw:
        return []
    parsed = json.loads(raw)
    return parsed if isinstance(parsed, list) else [parsed]


def remove_daily_tasks() -> int:
    """Remove all HunterMasterPipeline tasks from Windows Task Scheduler."""
    if not sys.platform.startswith("win"):
        return 0
    existing = get_schedule_status()
    removed = 0
    for item in existing:
        name = item.get("name")
        if not name:
            continue
        proc = subprocess.run(
            ["schtasks", "/Delete", "/TN", name, "/F"],
            capture_output=True, text=True, timeout=15,
        )
        if proc.returncode == 0:
            removed += 1
    return removed


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Hunter Twice-Daily Auto-Scheduler")
    parser.add_argument("--install", action="store_true", help="Install twice-daily Windows Task Scheduler jobs (09:30 & 17:30)")
    parser.add_argument("--times", default="09:30,17:30", help="Comma-separated HH:MM times")
    parser.add_argument("--status", action="store_true", help="Show scheduled task status")
    parser.add_argument("--remove", action="store_true", help="Remove scheduled tasks")
    parser.add_argument("--run-now", action="store_true", help="Execute one scheduled pipeline cycle and log to applications/logs/")
    args = parser.parse_args()

    times_tuple = tuple(t.strip() for t in args.times.split(",") if t.strip()) or DEFAULT_SCHEDULE_TIMES
    if args.run_now:
        raise SystemExit(run_scheduled_cycle())
    if args.install:
        print(json.dumps(install_daily_tasks(times_tuple), indent=2))
    if args.remove:
        print(f"Removed {remove_daily_tasks()} scheduled task(s)")
    if args.status or not (args.install or args.remove or args.run_now):
        print(json.dumps(get_schedule_status(), indent=2))
