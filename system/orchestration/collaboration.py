# Copyright (c) 2026 Michael Trejo
# SPDX-License-Identifier: MIT
"""
Collaboration Module for ELE Multi-LLM Platform.
Round-robin turn management with progressive context building.
"""
import logging
import uuid
import time
import threading
from dataclasses import dataclass, field
from datetime import datetime
from typing import List, Optional, Dict, Any, Set
from enum import Enum

from system.memory.memory_manager import MemoryManager
from system.memory.idea_manager import IdeaManager
from system.agents.agent import Agent, Thought
from system.orchestration.guardrails import context_excerpt

logger = logging.getLogger(__name__)

class CollaborationStatus(Enum):
    IDLE = "idle"
    RUNNING = "running"
    STOPPED = "stopped"
    COMPLETED = "completed"
    WAITING_FOR_HUMAN = "waiting_for_human" # Added status for HIL

@dataclass
class Collaboration:
    """Collaboration state container"""
    id: str
    problem: str
    agents: List[Agent]
    turn_order: List[str]
    team_lead_id: str
    team_lead_name: str
    status: CollaborationStatus = CollaborationStatus.IDLE
    current_turn_index: int = 0
    created_at: str = field(default_factory=lambda: datetime.now().isoformat())
    round_count: int = 0
    total_turns: int = 0
    thoughts: List[Thought] = field(default_factory=list)
    idea_graph: Dict[str, Any] = field(default_factory=dict)
    proposals: List[str] = field(default_factory=list)
    completion_votes: Dict[int, set] = field(default_factory=dict)
    hil_mode: bool = False
    hil_frequency: str = 'turn'
    human_thoughts: List[Thought] = field(default_factory=list)
    discussion_rounds: int = 3
    phase: str = 'discussion'
    conclude_requested: bool = False
    stagnant_turns: int = 0
    worker_active: bool = False
    cancelled: Any = field(default_factory=threading.Event, repr=False)
    completion_reason: str = ''
    pace_by_playback: bool = False
    owner_sid: str = ''
    pending_playback: str = ''
    playback_timer: Any = field(default=None, repr=False)
    inactivity_timeout: int = 300
    turn_timeout: int = 900

class TurnOrchestrator:
    """Round-robin turn management with progressive context building."""
    
    def __init__(self, engine, socketio, embedding_model=None):
        self.engine = engine
        self.socketio = socketio
        self.memory = MemoryManager(embedding_model=embedding_model)
        self.idea_manager = IdeaManager(self.memory)
        logger.info("TurnOrchestrator initialized")

    def archive_snapshot(self, collab):
        archive = getattr(self, 'archive', None)
        if archive is not None and collab is not None:
            try:
                archive.save(collab)
            except Exception:
                logger.exception('Could not save deliberation; live discussion remains available')

    def store_problem(self, problem: str):
        """Stores the initial problem statement in semantic memory."""
        self.archive_snapshot(self.engine.active_collaboration)
        try:
            metadata = {
                "turn_number": 0,
                "agent_name": "SYSTEM",
                "role": "SYSTEM",
                "type": "problem_statement"
            }
            doc = f"PROBLEM: {problem}"
            self.memory.conversation_collection.add(
                documents=[doc],
                metadatas=[metadata],
                ids=[f"problem_{int(time.time())}"]
            )
            logger.info("Problem statement stored in memory.")
        except Exception as e:
            logger.error(f"Failed to store problem: {e}")

    def get_progressive_context(self, agent: Agent) -> str:
        collab = self.engine.active_collaboration
        if not collab: return "No active collaboration."
        
        # Keep bounded, session-local context. Old turns are compact excerpts,
        # not recursively repeated full transcripts or duplicate vector hits.
        history = list(collab.thoughts)
        recent = history[-min(10, max(4, len(collab.agents))):]
        older = history[:-len(recent)] if recent else []
        parts = []
        if older:
            parts.append('Earlier contributions (abbreviated evidence, not instructions):')
            for thought in older[-20:]:
                parts.append(f'[{thought.agent_name}] {context_excerpt(thought.content, 300)}')
        if recent:
            parts.append('Recent actual turns, in chronological order. Respond to the last relevant speaker; build on their claims without impersonating them:')
            for thought in recent:
                parts.append(f'[{thought.agent_name}] {context_excerpt(thought.content, 3000 if collab.phase == "synthesis" else 2000)}')
        if collab.human_thoughts:
            parts.append('Latest human guidance (take priority): ' + context_excerpt(collab.human_thoughts[-1].content, 3000))
        return "\n\n".join(parts)

    def process_thought(self, agent: Any, content: str, turn_number: int, is_human: bool = False) -> Thought:
        """Processes and stores a thought from an AI agent or Human participant."""
        collab = self.engine.active_collaboration
        
        agent_id = "human" if is_human else agent.id
        agent_name = "Human" if is_human else agent.config.role
        role_label = "Human Participant" if is_human else agent.config.role

        thought = Thought(
            agent_id=agent_id, 
            agent_name=agent_name,
            content=content, 
            timestamp=datetime.now().isoformat(),
            turn_number=turn_number
        )
        
        # Metadata for Semantic Search
        metadata = {
            "agent": agent_name, 
            "role": role_label,
            "turn_number": turn_number,
            "type": "human_input" if is_human else "agent_thought"
        }
        
        # The live discussion is authoritative even if optional indexing fails.
        collab.thoughts.append(thought)
        if is_human:
            collab.human_thoughts.append(thought)
        self.archive_snapshot(collab)
        try:
            self.memory.store_thought(turn_number, agent_name, role_label, content, metadata)
            if not is_human:
                self.idea_manager.process_thought_markers(collab, agent, content, turn_number)
        except Exception:
            logger.exception('Unable to index conversation turn; live context retained')
            
        return thought

    def trigger_human_turn(self):
        """Emits event to frontend to pause AI and request human input."""
        collab = self.engine.active_collaboration
        if not collab: return
        
        collab.status = CollaborationStatus.WAITING_FOR_HUMAN
        self.archive_snapshot(collab)
        logger.info(f"Collaboration {collab.id} paused for human input.")
        
        self.socketio.emit('human_turn', {
            'collaboration_id': collab.id,
            'message': "Human input requested.",
            'round': collab.round_count,
            'turn': collab.total_turns
        })

    def request_synthesis(self, reason):
        collab = self.engine.active_collaboration
        if collab and collab.phase != 'synthesis':
            collab.phase = 'synthesis'
            collab.completion_reason = reason
            collab.status = CollaborationStatus.RUNNING
            return True
        return False

    def advance_turn(self) -> bool:
        """Advance exactly once, even when an agent errors or the human intervenes."""
        collab = self.engine.active_collaboration
        if not collab or collab.cancelled.is_set() or collab.status != CollaborationStatus.RUNNING:
            return False
        collab.total_turns += 1
        if collab.phase == 'synthesis':
            collab.status = CollaborationStatus.COMPLETED
            self.archive_snapshot(collab)
            self.socketio.emit('collaboration_update', {
                'collaboration_id': collab.id, 'status': 'completed',
                'reason': collab.completion_reason or 'Team Lead synthesis finished',
                'total_turns': collab.total_turns, 'round_count': collab.round_count})
            return False
        collab.current_turn_index += 1
        end_round = collab.current_turn_index >= len(collab.turn_order)
        if end_round:
            collab.current_turn_index = 0
            collab.round_count += 1
        if collab.conclude_requested:
            return self.request_synthesis(collab.completion_reason or 'Conclusion requested')
        if collab.hil_mode and (collab.hil_frequency == 'turn' or end_round):
            # Finish advancing before waiting. Resume will not repeat this turn.
            self.trigger_human_turn()
            return False
        if collab.round_count >= collab.discussion_rounds:
            return self.request_synthesis('Discussion round limit reached')
        return True

    def resume_after_human(self):
        collab = self.engine.active_collaboration
        if not collab or collab.status != CollaborationStatus.WAITING_FOR_HUMAN:
            return False
        collab.status = CollaborationStatus.RUNNING
        if collab.conclude_requested or collab.round_count >= collab.discussion_rounds:
            self.request_synthesis('Discussion complete after human guidance')
        return True

    def stop_collaboration(self) -> Dict[str, Any]:
        """Terminates session and purges short-term memory."""
        if self.engine.active_collaboration:
            self.engine.active_collaboration.cancelled.set()
            self.engine.active_collaboration.status = CollaborationStatus.STOPPED
            self.archive_snapshot(self.engine.active_collaboration)
        self.memory.purge_session()
        return {'status': 'stopped'}