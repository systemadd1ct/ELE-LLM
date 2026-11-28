# Copyright (c) 2026 Michael Trejo
# SPDX-License-Identifier: MIT
"""Agent Module for ELE Multi-LLM Platform."""
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import List, Optional, Dict, Any, Set
from enum import Enum


class AgentStatus(Enum):
    WAITING = "waiting"
    THINKING = "thinking"
    SKIPPED = "skipped"
    COMPLETED = "completed"
    ERROR = "error"


class IdeaStatus(Enum):
    PROPOSED = "proposed"
    ACTIVE = "active"
    DISCARDED = "discarded"
    AGREED = "agreed"
    PRUNED = "pruned"  # ADDED


class Position(Enum):
    SUPPORT = "support"
    OPPOSE = "oppose"
    NEUTRAL = "neutral"


@dataclass
class AgentConfig:
    system_prompt: str = ""
    temperature: float = 0.2
    top_p: float = 0.9
    max_tokens: int = 128000
    role: str = ""


@dataclass
class Agent:
    id: str
    name: str
    config: AgentConfig
    status: AgentStatus = AgentStatus.WAITING
    current_thought: str = ""
    thought_history: List[str] = field(default_factory=list)
    turns_taken: int = 0
    position: int = 1
    total_agents: int = 1
    last_turn_seen: int = 0


@dataclass
class Idea:
    id: str
    proposer_id: str
    proposer_name: str
    content: str
    timestamp: str
    status: IdeaStatus = IdeaStatus.PROPOSED
    positions: Dict[str, Position] = field(default_factory=dict)
    reasoning: Dict[str, str] = field(default_factory=dict)
    turn_proposed: int = 0
    turn_resolved: Optional[int] = None
    version: int = 1
    objections: List = field(default_factory=list)


@dataclass
class Objection:
    objection_id: str
    agent_id: str
    agent_name: str
    content: str
    target_idea_id: str
    status: str = "active"


@dataclass
class Thought:
    agent_id: str
    agent_name: str
    content: str
    timestamp: str
    turn_number: int
    ideas_proposed: List[str] = field(default_factory=list)
    positions_taken: Dict[str, Position] = field(default_factory=dict)
    reasoning: str = ""
    contains_done: bool = False
    is_human: bool = False