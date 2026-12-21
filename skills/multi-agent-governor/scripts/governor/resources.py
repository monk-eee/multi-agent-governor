"""Read-only Gate 1 host snapshot and incremental heavy-work admission."""

from __future__ import annotations

import ctypes
import math
import os
from pathlib import Path
import re
from subprocess import SubprocessError, run
import sys
import time

from .models import DiskHealthReport, ResourceBudget

GIB = 1024**3
PROBE_ERRORS = (OSError, ValueError, SubprocessError)


def _windows_times() -> tuple[int, int]:
    idle, kernel, user = (ctypes.c_ulonglong() for _ in range(3))
    if not ctypes.windll.kernel32.GetSystemTimes(
        ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)
    ):
        raise ctypes.WinError()
    return idle.value, kernel.value + user.value


def _busy_cpus(cpus: int) -> float:
    if sys.platform != "win32":
        # One-minute runnable/blocked demand, not an instantaneous CPU percentage.
        return os.getloadavg()[0]
    idle, total = _windows_times()
    time.sleep(0.2)
    next_idle, next_total = _windows_times()
    if next_total <= total or not 0 <= next_idle - idle <= next_total - total:
        raise ValueError("invalid CPU sample")
    return cpus * (1 - (next_idle - idle) / (next_total - total))


def _available_memory() -> tuple[int, str]:
    if sys.platform == "win32":
        class MemoryStatus(ctypes.Structure):
            _fields_ = [("length", ctypes.c_uint32), ("load", ctypes.c_uint32),
                        ("total", ctypes.c_uint64), ("available", ctypes.c_uint64),
                        ("remaining", ctypes.c_uint64 * 5)]

        status = MemoryStatus()
        status.length = ctypes.sizeof(status)
        if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            raise ctypes.WinError()
        return status.available, "estimated"
    if sys.platform == "darwin":
        stats = run(["/usr/bin/vm_stat"], check=True, capture_output=True, text=True, timeout=2).stdout
        size = re.search(r"page size of (\d+) bytes", stats)
        pages = re.findall(r"^Pages (?:free|inactive):\s+(\d+)", stats, re.MULTILINE)
        if not size or len(pages) != 2:
            raise ValueError("unrecognized vm_stat output")
        level = run(
            ["/usr/sbin/sysctl", "-n", "kern.memorystatus_vm_pressure_level"],
            check=True, capture_output=True, text=True, timeout=2,
        ).stdout.strip()
        pressure = {"1": "normal", "2": "warning", "4": "critical"}.get(level)
        if not pressure:
            raise ValueError("unknown macOS memory pressure level")
        return int(size[1]) * sum(map(int, pages)), pressure
    if sys.platform.startswith("linux"):
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemAvailable:"):
                return int(line.split()[1]) * 1024, "estimated"
    raise ValueError("host memory unavailable")


def _docker_stats(report: ResourceBudget) -> None:
    endpoint = "unix:///var/run/docker.sock"
    if sys.platform == "win32":
        endpoint = "npipe:////./pipe/docker_engine"
    elif sys.platform == "darwin" and (Path.home() / ".docker/run/docker.sock").is_socket():
        endpoint = f"unix://{Path.home()}/.docker/run/docker.sock"
    env = {key: value for key, value in os.environ.items() if not key.startswith("DOCKER_")}
    rows = run(
        ["docker", "--host", endpoint, "stats", "--no-stream", "--format", "{{.CPUPerc}} {{.MemUsage}}"],
        env=env, check=True, capture_output=True, text=True, timeout=5,
    ).stdout.splitlines()
    cpu = memory = 0.0
    for row in rows:
        match = re.fullmatch(r"([\d.]+)%\s+([\d.]+)([KMGT]?i?B)\s*/.*", row)
        if not match:
            raise ValueError("unrecognized Docker stats")
        percent, amount, unit = match.groups()
        cpu += float(percent)
        memory += float(amount) * (1024 if "i" in unit else 1000) ** "BKMGT".index(unit[0])
    report.containers = len(rows)
    report.docker_cpu_percent = round(cpu, 2)
    report.docker_memory_gib = round(memory / GIB, 2)


def resource_limits(config: dict[str, object]) -> dict[str, int]:
    settings = config.get("resource_budget", {})
    defaults = {"max_heavy": 2, "jobs_per_build": 4, "reserve_gib": 4, "heavy_gib": 4}
    if not isinstance(settings, dict) or settings.keys() - defaults.keys():
        raise ValueError(f"resource_budget must be an object with keys from {list(defaults)}")
    limits = defaults | settings
    for name, value in limits.items():
        if type(value) is not int or value < 1:
            raise ValueError(f"resource_budget.{name} must be a positive integer")
    return limits


def audit_resources(
    disk: DiskHealthReport, config: dict[str, object],
    active_heavy: int, docker_stats: bool,
) -> ResourceBudget:
    limits = resource_limits(config)
    if type(active_heavy) is not int or active_heavy < 0:
        raise ValueError("active_heavy must be a non-negative integer")
    if not math.isfinite(disk.min_free_gb) or disk.min_free_gb < 0:
        raise ValueError("min_free_gb must be finite and non-negative")

    report = ResourceBudget(active_heavy=active_heavy, max_heavy=limits["max_heavy"])
    if docker_stats:
        try:
            _docker_stats(report)
        except PROBE_ERRORS as exc:
            report.reasons.append(f"Local Docker stats unavailable: {exc}")

    slots = max(0, report.max_heavy - active_heavy)
    if not slots:
        report.reasons.append("Heavy work already reserved up to the concurrency limit")
    if disk.cache_pool:
        free_slots = sum(slot.state == "available" for slot in disk.cache_slots)
        if free_slots < slots:
            report.reasons.append(f"Only {free_slots} external build cache slots available")
            slots = free_slots
    if disk.errors or disk.low_space:
        report.reasons.extend(disk.errors)
        if disk.low_space:
            report.reasons.append(f"Workspace, worktree or cache below {disk.min_free_gb:g} GiB free")
        slots = 0

    try:
        available, pressure = _available_memory()
        report.available_gib = round(available / GIB, 2)
        # A queued reservation may still consume its full working set after this sample.
        memory_slots = max(0, (available // GIB - limits["reserve_gib"]) // limits["heavy_gib"] - active_heavy)
        if pressure == "estimated":
            pressure = "low headroom" if not memory_slots else "adequate headroom"
        report.memory_pressure = pressure
        if pressure in ("warning", "critical"):
            memory_slots = 0
        if not memory_slots or memory_slots < slots:
            report.reasons.append(
                f"Memory allows {memory_slots} new starts: {limits['reserve_gib']} GiB reserve, "
                f"{limits['heavy_gib']} GiB per heavy reservation"
            )
        slots = min(slots, memory_slots)
    except PROBE_ERRORS as exc:
        report.reasons.append(f"Memory probe unavailable: {exc}")
        slots = 0

    cpus = os.cpu_count()
    report.logical_cpus = cpus
    if not cpus:
        report.reasons.append("CPU count unknown")
        return report
    try:
        busy = _busy_cpus(cpus)
        report.busy_cpus = round(busy, 2)
    except PROBE_ERRORS as exc:
        report.reasons.append(f"CPU probe unavailable: {exc}")
        return report

    # Reservations may not yet show in the sample. Do not charge running jobs twice.
    usable = max(1, cpus - 1)
    remaining = max(0, usable - max(math.floor(busy), active_heavy * limits["jobs_per_build"]))
    report.new_heavy = min(slots, remaining)
    if report.new_heavy:
        report.jobs_per_build = min(limits["jobs_per_build"], remaining // report.new_heavy)
    if not remaining or remaining < slots * limits["jobs_per_build"]:
        report.reasons.append(f"CPU headroom limits new work to {remaining} jobs total")
    return report
