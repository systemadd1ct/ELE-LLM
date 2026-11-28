# Copyright (c) 2026 Michael Trejo
# SPDX-License-Identifier: MIT
"""Local, explicitly approved resource management; never execute shell commands."""
import os
import sys
import time
import secrets
import threading
from pathlib import Path
from urllib.parse import urlsplit
import psutil
from .mac_telemetry import start as start_telemetry, snapshot as telemetry_snapshot
from flask import request, jsonify

# Narrow allowlist of optional third-party desktop applications. Everything else is read-only.
OPTIONAL = {'spotify', 'discord', 'slack', 'steam', 'zoom.us', 'microsoft teams', 'notion', 'dropbox', 'figma', 'vlc', 'obs', 'obs studio', 'telegram', 'whatsapp'}
PROTECTED = ('ele-llm', 'ele-voice', 'ollama', 'pocket', 'searx', 'python', 'terminal', 'iterm', 'docker')

def eligible(p):
    if sys.platform != 'darwin' or not hasattr(os, 'getuid') or os.getuid() == 0:
        return False
    if p.pid <= 1 or p.pid == os.getpid() or p.uids().real != os.getuid() or p.uids().effective != os.getuid():
        return False
    own = psutil.Process()
    if p.pid in {x.pid for x in own.parents() + own.children(recursive=True)}:
        return False
    exe = Path(p.exe()).resolve()
    roots = (Path('/Applications'), Path.home() / 'Applications')
    for root in roots:
        try: rel = exe.relative_to(root.resolve())
        except ValueError: continue
        parts = rel.parts
        if len(parts) != 4 or parts[1:3] != ('Contents', 'MacOS') or not parts[0].endswith('.app'):
            continue
        name = parts[0][:-4].lower()
        if name in OPTIONAL and not any(s in str(exe).lower() for s in PROTECTED):
            return True
    return False


def register_resource_routes(app):
    start_telemetry()
    lock = threading.Lock()
    tickets = {}
    latest_cpu = [None]
    def sample_cpu():
        while True:
            latest_cpu[0] = psutil.cpu_percent(interval=1)
    threading.Thread(target=sample_cpu, daemon=True).start()
    def local():
        try:
            host = urlsplit(request.host_url).hostname
            origin = request.headers.get('Origin')
            return request.remote_addr in ('127.0.0.1', '::1') and host in ('localhost', '127.0.0.1', '::1') and (not origin or origin == request.host_url.rstrip('/'))
        except ValueError: return False
    @app.get('/api/resources/metrics')
    def metrics():
        m = psutil.virtual_memory()
        return jsonify(cpu=latest_cpu[0], memory=m.percent, uptime=int(time.time()-psutil.Process().create_time()), available_bytes=m.available, total_bytes=m.total, **telemetry_snapshot())
    @app.get('/api/resources/processes')
    def processes():
        if not local(): return jsonify(error='Local access only'), 403
        rows = []
        with lock:
            now = time.monotonic()
            for key in list(tickets):
                if tickets[key][0] < now: del tickets[key]
            candidates = list(psutil.process_iter())
            for p in candidates:
                try: p.cpu_percent(None)
                except (psutil.Error, OSError): pass
            time.sleep(0.25)
            for p in candidates:
                try:
                    with p.oneshot():
                        name, rss, cpu = p.name(), p.memory_info().rss, p.cpu_percent(None)
                    try: allowed = eligible(p)
                    except (psutil.Error, OSError, ValueError): allowed = False
                    row = dict(pid=p.pid, name=name or 'Unknown', rss=rss, cpu=cpu, eligible=allowed)
                    if allowed:
                        token = secrets.token_urlsafe(24)
                        tickets[token] = (now+120, p.pid, p.create_time(), p.exe())
                        row['ticket'] = token
                    rows.append(row)
                except (psutil.Error, OSError, ValueError): continue
            if len(tickets)>2048: tickets.clear()
        rows.sort(key=lambda r:(r['eligible'],r['rss']), reverse=True)
        return jsonify(processes=rows[:100], mac=sys.platform=='darwin')
    @app.post('/api/resources/terminate')
    def terminate():
        if not local() or request.headers.get('Origin') != request.host_url.rstrip('/') or request.headers.get('X-ELE-Resource-Action') != 'approved' or not request.is_json:
            return jsonify(error='Local explicit approval required'), 403
        data=request.get_json(silent=True) or {}
        if not isinstance(data,dict) or data.get('confirmed') is not True or not isinstance(data.get('ticket'),str): return jsonify(error='Confirmation required'),400
        with lock: ticket=tickets.pop(data['ticket'],None)
        if not ticket or ticket[0]<time.monotonic(): return jsonify(error='Approval expired. Refresh and review again.'),409
        _,pid,created,exe=ticket
        try:
            p=psutil.Process(pid)
            if p.create_time()!=created or p.exe()!=exe or not eligible(p): return jsonify(error='Process changed or is protected'),409
            p.terminate()  # SIGTERM only; no escalation or process-tree termination.
            return jsonify(message='Termination requested. Refresh to verify whether the app exited.')
        except (psutil.Error,OSError,ValueError): return jsonify(error='Process exited or permission denied'),409
