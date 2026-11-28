# Copyright (c) 2026 Michael Trejo
# SPDX-License-Identifier: MIT
"""Thread-safe, in-memory performance telemetry. No personal conversation content is logged."""
from collections import deque
from threading import Lock
from statistics import mean
from datetime import datetime, timezone
class PerformanceMonitor:
    def __init__(self):
        self.lock = Lock()
        self.samples = {key: deque(maxlen=100) for key in ('memory_retrieval_ms','time_to_first_token_ms','total_response_ms','generation_ms','model_load_ms','web_search_ms','memory_queue_ms')}
    def record(self, metric, value):
        with self.lock:
            if metric in self.samples: self.samples[metric].append(round(float(value),2))
    def snapshot(self):
        with self.lock:
            return {'updated_at':datetime.now(timezone.utc).isoformat(), 'metrics':{
                key:{'last_ms':values[-1] if values else None,'average_ms':round(mean(values),2) if values else None,
                'samples':len(values),'recent_ms':list(values)[-20:]} for key,values in self.samples.items()}}
