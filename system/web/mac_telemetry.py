# Copyright (c) 2026 Michael Trejo
# SPDX-License-Identifier: MIT
"""Read-only, best-effort macOS telemetry. No privileges or extra dependencies."""
import math
import plistlib
import platform
import subprocess
import threading
import time
import psutil

_lock = threading.Lock()
_snapshot = {}
_started = False


def command(*args):
    try:
        return subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              timeout=2, check=True).stdout
    except (OSError, subprocess.SubprocessError):
        return b''


def gpu_utilization(raw):
    """Only use explicit device utilization; never infer it from memory or clocks."""
    try:
        tree = plistlib.loads(raw)
    except (ValueError, TypeError, OverflowError, plistlib.InvalidFileException):
        return None
    values = []
    def visit(node):
        if isinstance(node, dict):
            stats = node.get('PerformanceStatistics')
            if isinstance(stats, dict):
                value = stats.get('Device Utilization %')
                if type(value) in (int, float) and math.isfinite(value) and 0 <= value <= 100:
                    values.append(value)
            for child in node.values():
                if isinstance(child, (dict, list)):
                    visit(child)
        elif isinstance(node, list):
            for child in node:
                visit(child)
    visit(tree)
    # Multiple devices: report the busiest device, not an invented aggregate.
    return max(values) if values else None


def memory_pressure(raw):
    # kern.memorystatus_vm_pressure_level uses these pressure notification levels.
    return {b'1': 'Normal', b'2': 'Warning', b'4': 'Critical'}.get(raw.strip())


def collect():
    mac = platform.system() == 'Darwin'
    result = dict(gpu=None, gpu_source=None, memory_pressure=None,
                  unified_memory=mac and platform.machine() == 'arm64')
    if mac:
        for cls in ('IOAccelerator', 'AGXAccelerator'):
            value = gpu_utilization(command('/usr/sbin/ioreg', '-a', '-r', '-c', cls, '-d', '1'))
            if value is not None:
                result.update(gpu=value, gpu_source='IORegistry (busiest device)')
                break
        result['memory_pressure'] = memory_pressure(command('/usr/sbin/sysctl', '-n', 'kern.memorystatus_vm_pressure_level'))
    return result


def _loop():
    global _snapshot
    while True:
        try:
            result = collect()
        except Exception:
            result = {}
        with _lock:
            _snapshot = result
        time.sleep(3)


def start():
    global _started
    with _lock:
        if not _started:
            _started = True
            threading.Thread(target=_loop, daemon=True, name='ele-mac-telemetry').start()


def snapshot():
    with _lock:
        result = dict(_snapshot)
    result.setdefault('gpu', None)
    result.setdefault('memory_pressure', None)
    result.setdefault('unified_memory', platform.system() == 'Darwin' and platform.machine() == 'arm64')
    try:
        swap = psutil.swap_memory()
        result.update(swap_used_bytes=swap.used, swap_total_bytes=swap.total)
    except (OSError, RuntimeError):
        result.update(swap_used_bytes=None, swap_total_bytes=None)
    return result
