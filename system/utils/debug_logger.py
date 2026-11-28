# Copyright (c) 2026 Michael Trejo
# SPDX-License-Identifier: MIT
"""
Debug Logger Utility for ELE Multi-LLM Platform.
Provides comprehensive debug logging when debug mode is enabled.
Logs are structured JSON for easy analysis.
"""
import os
import json
import logging
import time
import uuid
import threading
from datetime import datetime
from typing import Any, Dict, Optional, List
from dataclasses import dataclass, asdict
from pathlib import Path

logger = logging.getLogger(__name__)


@dataclass
class DebugEntry:
    """Represents a single debug log entry"""
    timestamp: str
    session_id: str
    component: str
    action: str
    data: Dict[str, Any]
    duration_ms: Optional[float] = None
    
    def to_dict(self) -> Dict[str, Any]:
        return {k: v for k, v in asdict(self).items() if v is not None}


class DebugLogger:
    """
    Centralized debug logger for ELE.
    Only logs when debug mode is enabled.
    Writes to structured JSON log files.
    """
    
    _instance = None
    _lock = threading.Lock()
    
    def __new__(cls, *args, **kwargs):
        """Singleton pattern - one debug logger instance"""
        if not cls._instance:
            with cls._lock:
                if not cls._instance:
                    cls._instance = super().__new__(cls)
                    cls._instance._initialized = False
        return cls._instance
    
    def __init__(
        self, 
        config_manager=None,
        log_dir: str = "logs/debug"
    ):
        if self._initialized:
            return
            
        self._initialized = True
        self.config_manager = config_manager
        self.log_dir = Path(log_dir)
        self.log_dir.mkdir(parents=True, exist_ok=True)
        
        # Current session tracking
        self._current_session_id: Optional[str] = None
        self._current_log_file: Optional[Path] = None
        self._entries_buffer: List[DebugEntry] = []
        self._buffer_lock = threading.Lock()
        
        # Performance tracking
        self._timers: Dict[str, float] = {}
        
        logger.info(f"DebugLogger initialized. Log dir: {self.log_dir}")
    
    @property
    def is_enabled(self) -> bool:
        """Check if debug mode is enabled"""
        if self.config_manager:
            return self.config_manager.get_debug_mode()
        return False
    
    def set_config_manager(self, config_manager):
        """Set the config manager reference"""
        self.config_manager = config_manager
    
    # ====
    # SESSION MANAGEMENT
    # ====
    
    def start_session(self, collaboration_id: str = None) -> str:
        """Start a new debug logging session"""
        self._current_session_id = collaboration_id or str(uuid.uuid4())[:8]
        
        # Create session log file
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = f"debug_{timestamp}_{self._current_session_id}.json"
        self._current_log_file = self.log_dir / filename
        
        # Initialize the log file with session header
        session_header = {
            "session_id": self._current_session_id,
            "started_at": datetime.now().isoformat(),
            "debug_version": "1.0",
            "entries": []
        }
        
        with open(self._current_log_file, 'w') as f:
            json.dump(session_header, f, indent=2)
        
        if self.is_enabled:
            logger.info(f"Debug session started: {self._current_session_id}")
        
        return self._current_session_id
    
    def end_session(self) -> Dict[str, Any]:
        """End current debug session and flush all entries"""
        if not self._current_session_id:
            return {"status": "no_session"}
        
        # Flush buffer
        self._flush_buffer()
        
        # Update session end time
        if self._current_log_file and self._current_log_file.exists():
            try:
                with open(self._current_log_file, 'r') as f:
                    data = json.load(f)
                
                data['ended_at'] = datetime.now().isoformat()
                data['total_entries'] = len(data.get('entries', []))
                
                with open(self._current_log_file, 'w') as f:
                    json.dump(data, f, indent=2)
                    
                result = {
                    "status": "ended",
                    "session_id": self._current_session_id,
                    "log_file": str(self._current_log_file),
                    "total_entries": data['total_entries']
                }
            except Exception as e:
                logger.error(f"Error ending debug session: {e}")
                result = {"status": "error", "error": str(e)}
        else:
            result = {"status": "no_log_file"}
        
        self._current_session_id = None
        self._current_log_file = None
        
        return result
    
    # ====
    # CORE LOGGING METHODS
    # ====
    
    def log(
        self, 
        component: str, 
        action: str, 
        data: Dict[str, Any] = None,
        duration_ms: float = None
    ):
        """
        Core logging method.
        Only logs if debug mode is enabled.
        """
        if not self.is_enabled:
            return
        
        entry = DebugEntry(
            timestamp=datetime.now().isoformat(),
            session_id=self._current_session_id or "no_session",
            component=component,
            action=action,
            data=data or {},
            duration_ms=duration_ms
        )
        
        with self._buffer_lock:
            self._entries_buffer.append(entry)
            
            # Auto-flush every 10 entries
            if len(self._entries_buffer) >= 10:
                self._flush_buffer()
    
    def _flush_buffer(self):
        """Flush buffered entries to log file"""
        if not self._entries_buffer or not self._current_log_file:
            return
        
        try:
            with self._buffer_lock:
                entries_to_write = list(self._entries_buffer)
                self._entries_buffer.clear()
            
            if not self._current_log_file.exists():
                return
            
            with open(self._current_log_file, 'r') as f:
                data = json.load(f)
            
            data['entries'].extend([e.to_dict() for e in entries_to_write])
            
            with open(self._current_log_file, 'w') as f:
                json.dump(data, f, indent=2)
                
        except Exception as e:
            logger.error(f"Error flushing debug buffer: {e}")
    
    # ====
    # TIMING UTILITIES
    # ====
    
    def start_timer(self, timer_id: str):
        """Start a timer for performance measurement"""
        self._timers[timer_id] = time.time()
    
    def stop_timer(self, timer_id: str) -> float:
        """Stop timer and return elapsed milliseconds"""
        if timer_id not in self._timers:
            return 0.0
        
        elapsed_ms = (time.time() - self._timers[timer_id]) * 1000
        del self._timers[timer_id]
        return elapsed_ms
    
    # ====
    # SPECIALIZED LOGGING METHODS
    # ====
    
    def log_protocol_selection(
        self,
        task: str,
        selected_protocol: str,
        confidence: float,
        matched_keywords: List[str],
        all_scores: Dict[str, float] = None
    ):
        """Log protocol classification details"""
        self.log(
            component="protocol_classifier",
            action="classify",
            data={
                "task_preview": task[:200] if task else "",
                "selected_protocol": selected_protocol,
                "confidence": confidence,
                "matched_keywords": matched_keywords,
                "all_scores": all_scores or {}
            }
        )
    
    def log_agent_response(
        self,
        agent_name: str,
        model: str,
        prompt_length: int,
        response_length: int,
        markers_found: Dict[str, int],
        duration_ms: float = None
    ):
        """Log agent response generation"""
        self.log(
            component="generator",
            action="generate_response",
            data={
                "agent_name": agent_name,
                "model": model,
                "prompt_length": prompt_length,
                "response_length": response_length,
                "markers_found": markers_found
            },
            duration_ms=duration_ms
        )
    
    def log_prompt_injection(
        self,
        agent_name: str,
        layers_included: List[str],
        memory_context_count: int,
        active_constraints: List[str],
        protocol: str,
        total_prompt_length: int
    ):
        """Log prompt construction details"""
        self.log(
            component="generator",
            action="build_prompt",
            data={
                "agent_name": agent_name,
                "layers_included": layers_included,
                "memory_context_count": memory_context_count,
                "active_constraints": active_constraints,
                "protocol": protocol,
                "total_prompt_length": total_prompt_length
            }
        )
    
    def log_marker_validation(
        self,
        agent_name: str,
        content_preview: str,
        markers_detected: Dict[str, Any],
        state_changes: List[str],
        actions_triggered: List[str]
    ):
        """Log marker validation details"""
        self.log(
            component="collaboration",
            action="validate_markers",
            data={
                "agent_name": agent_name,
                "content_preview": content_preview[:200] if content_preview else "",
                "markers_detected": markers_detected,
                "state_changes": state_changes,
                "actions_triggered": actions_triggered
            }
        )
    
    def log_turn(
        self,
        turn_number: int,
        round_number: int,
        agent_name: str,
        phase: str,
        total_thoughts: int
    ):
        """Log turn orchestration"""
        self.log(
            component="collaboration",
            action="turn_advance",
            data={
                "turn_number": turn_number,
                "round_number": round_number,
                "agent_name": agent_name,
                "phase": phase,
                "total_thoughts": total_thoughts
            }
        )
    
    def log_vote(
        self,
        voter: str,
        vote_type: str,
        target_proposal: str,
        current_tally: Dict[str, int]
    ):
        """Log voting activity"""
        self.log(
            component="collaboration",
            action="vote_recorded",
            data={
                "voter": voter,
                "vote_type": vote_type,
                "target_proposal": target_proposal,
                "current_tally": current_tally
            }
        )
    
    def log_collaboration_event(
        self,
        event_type: str,
        collaboration_id: str,
        agents: List[str] = None,
        protocols: List[str] = None,
        problem_preview: str = None,
        details: Dict[str, Any] = None
    ):
        """Log collaboration lifecycle events"""
        self.log(
            component="engine",
            action=event_type,
            data={
                "collaboration_id": collaboration_id,
                "agents": agents or [],
                "protocols": protocols or [],
                "problem_preview": problem_preview[:100] if problem_preview else "",
                **(details or {})
            }
        )
    
    def log_state_change(
        self,
        old_state: str,
        new_state: str,
        trigger: str,
        details: Dict[str, Any] = None
    ):
        """Log state transitions"""
        self.log(
            component="engine",
            action="state_change",
            data={
                "old_state": old_state,
                "new_state": new_state,
                "trigger": trigger,
                **(details or {})
            }
        )
    
    def log_memory_operation(
        self,
        operation: str,
        query: str = None,
        results_count: int = None,
        details: Dict[str, Any] = None
    ):
        """Log memory manager operations"""
        self.log(
            component="memory_manager",
            action=operation,
            data={
                "query_preview": query[:100] if query else None,
                "results_count": results_count,
                **(details or {})
            }
        )
    
    def log_error(
        self,
        component: str,
        error_type: str,
        error_message: str,
        context: Dict[str, Any] = None
    ):
        """Log errors with context"""
        self.log(
            component=component,
            action="error",
            data={
                "error_type": error_type,
                "error_message": error_message,
                "context": context or {}
            }
        )
    
    def log_deadlock(
        self,
        reason: str,
        total_turns: int,
        phase: str,
        proposals_count: int,
        resolution: str = None
    ):
        """Log deadlock detection and resolution"""
        self.log(
            component="collaboration",
            action="deadlock_detected",
            data={
                "reason": reason,
                "total_turns": total_turns,
                "phase": phase,
                "proposals_count": proposals_count,
                "resolution": resolution
            }
        )
    
    # ====
    # LOG RETRIEVAL
    # ====
    
    def get_current_session_logs(self) -> Dict[str, Any]:
        """Get logs from current session"""
        self._flush_buffer()
        
        if not self._current_log_file or not self._current_log_file.exists():
            return {"error": "No active session log"}
        
        try:
            with open(self._current_log_file, 'r') as f:
                return json.load(f)
        except Exception as e:
            return {"error": str(e)}
    
    def get_recent_logs(self, limit: int = 5) -> List[Dict[str, Any]]:
        """Get recent debug log files"""
        try:
            log_files = sorted(
                self.log_dir.glob("debug_*.json"),
                key=lambda x: x.stat().st_mtime,
                reverse=True
            )[:limit]
            
            logs = []
            for lf in log_files:
                try:
                    with open(lf, 'r') as f:
                        data = json.load(f)
                        logs.append({
                            "filename": lf.name,
                            "session_id": data.get("session_id"),
                            "started_at": data.get("started_at"),
                            "ended_at": data.get("ended_at"),
                            "total_entries": len(data.get("entries", []))
                        })
                except:
                    continue
            
            return logs
        except Exception as e:
            return [{"error": str(e)}]
    
    def get_log_file(self, filename: str) -> Dict[str, Any]:
        """Get contents of a specific log file"""
        filepath = self.log_dir / filename
        
        if not filepath.exists():
            return {"error": f"Log file not found: {filename}"}
        
        try:
            with open(filepath, 'r') as f:
                return json.load(f)
        except Exception as e:
            return {"error": str(e)}


# Singleton instance getter
def get_debug_logger() -> DebugLogger:
    """Get the singleton DebugLogger instance"""
    return DebugLogger()
