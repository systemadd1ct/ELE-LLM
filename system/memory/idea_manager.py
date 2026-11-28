# Copyright (c) 2026 Michael Trejo
# SPDX-License-Identifier: MIT
"""
Idea Manager for ELE Multi-LLM Platform.
Manages the Idea Graph for Recursive Deliberation.
"""
import logging
import re
from datetime import datetime
from typing import List, Optional, Dict, Any, Set, Tuple

from system.agents.agent import Idea, Objection, IdeaStatus

logger = logging.getLogger(__name__)


SYNTHESIS_PATTERNS = [
    r'\bbuilding on\b', r'\bcombining\b', r'\btherefore\b',
    r'\bsynthesizing\b', r'\bintegrating\b', r'\bmerging\b',
    r'\bincorporating\b', r'\badapting\b', r'\brefining\b',
    r'\bextending\b', r'\baddressing.*concerns?\b',
    r'\bresponding to\b', r'\btaking into account\b',
    r'\bconsidering.*points?\b', r'\bwe can agree\b',
    r'\bmodified.*based on\b', r'\bupdated.*to address\b',
    r'\bthis resolves\b', r'\bthis addresses\b',
]


class IdeaManager:
    """Manages the Idea Graph for Recursive Deliberation."""

    def __init__(self, memory_manager=None):
        self.memory = memory_manager
        self._synthesis_regex = re.compile('|'.join(SYNTHESIS_PATTERNS), re.IGNORECASE)

    def handle_idea(self, collab, agent_id, agent_name, content, idea_id):
        if idea_id == 'new' or idea_id not in collab.idea_graph:
            new_id = f"IDEA-{len(collab.idea_graph) + 1}"
            idea = Idea(
                id=new_id,
                proposer_id=agent_id,
                proposer_name=agent_name,
                content=content,
                timestamp=datetime.now().isoformat(),
                status=IdeaStatus.PROPOSED  # FIXED: enum, not string
            )
            collab.idea_graph[new_id] = idea
            logger.info(f"New Idea tracked: {new_id}")
            if self.memory:
                self.memory.store_idea(new_id, content, agent_name, collab.total_turns + 1)
        else:
            idea = collab.idea_graph.get(idea_id)
            if idea:
                idea.version += 1
                idea.content = content
                logger.info(f"Idea {idea_id} refined to version {idea.version}")

    def handle_objection(self, collab, agent_id, agent_name, content, target_id):
        if not target_id or target_id not in collab.idea_graph:
            logger.warning(f"Objection target {target_id} not found.")
            return
        obj_id = f"OBJ-{datetime.now().strftime('%H%M%S%f')}"
        objection = Objection(
            objection_id=obj_id,
            agent_id=agent_id,
            agent_name=agent_name,
            content=content,
            target_idea_id=target_id,
            status="active"
        )
        target_idea = collab.idea_graph[target_id]
        if not hasattr(target_idea, 'objections'):
            target_idea.objections = []
        target_idea.objections.append(objection)
        logger.info(f"Objection {obj_id} registered against {target_id}")

    def handle_resolve(self, collab, target_id):
        for idea in collab.idea_graph.values():
            if hasattr(idea, 'objections'):
                for obj in idea.objections:
                    if obj.objection_id == target_id or obj.target_idea_id == target_id:
                        obj.status = "resolved"
                        logger.info(f"Objection {obj.objection_id} marked resolved.")

    def handle_prune(self, collab, target_id):
        if target_id in collab.idea_graph:
            collab.idea_graph[target_id].status = IdeaStatus.PRUNED  # FIXED: enum
            logger.info(f"Idea {target_id} pruned.")

    def process_thought_markers(self, collab, agent, content, turn_number):
        if '[IDEA]' in content:
            parts = content.split('[IDEA]', 1)
            if len(parts) > 1:
                self.handle_idea(collab, agent.id, agent.config.role, parts[1].strip(), 'new')
        if '[OBJECTION:' in content:
            parts = content.split('[OBJECTION:', 1)[1].split(']', 1)
            if len(parts) > 1:
                self.handle_objection(collab, agent.id, agent.config.role,
                                      parts[1].strip(), parts[0].strip())
        if '[RESOLVE:' in content:
            parts = content.split('[RESOLVE:', 1)[1].split(']', 1)
            if len(parts) > 0:
                self.handle_resolve(collab, parts[0].strip())
        if '[PRUNE:' in content:
            parts = content.split('[PRUNE:', 1)[1].split(']', 1)
            if len(parts) > 0:
                self.handle_prune(collab, parts[0].strip())

    # --- Summaries ---

    def get_progressive_summary(self, collab, thoughts, up_to_agent=None) -> str:
        if not thoughts:
            return "No previous contributions yet."
        summary_parts = ["Previous contributions in this round:"]
        for thought in thoughts:
            agent_pos = None
            for agent in collab.agents:
                if agent.id == thought.agent_id:
                    agent_pos = agent.position
                    break
            label = f"Agent {agent_pos} ({thought.agent_name})" if agent_pos else thought.agent_name
            sentences = thought.content.split('.')
            key_points = sentences[:min(2, len(sentences))]
            summary_parts.append(f"\n{label} said: " + ' '.join(key_points) + '.')
        summary_parts.append("\nCurrent state:")
        if self.memory:
            idea_summary = self.memory.get_idea_summary()
            if idea_summary and "No active ideas" not in idea_summary:
                summary_parts.append(idea_summary)
        return "\n".join(summary_parts)

    def get_delta_summary(self, collab, new_thoughts, since_turn) -> str:
        if not new_thoughts:
            return "Nothing new has happened since your last turn."
        summary_parts = ["Since your last turn:"]
        new_ideas, new_objections, resolved = [], [], []
        for thought in new_thoughts:
            agent_pos = None
            for agent in collab.agents:
                if agent.id == thought.agent_id:
                    agent_pos = agent.position
                    break
            label = f"Agent {agent_pos} ({thought.agent_name})" if agent_pos else thought.agent_name
            if '[IDEA]' in thought.content:
                new_ideas.append(label)
            if '[OBJECTION:' in thought.content:
                new_objections.append(label)
            if '[RESOLVE:' in thought.content:
                resolved.append(label)
        if new_ideas:
            summary_parts.append(f"New ideas by: {', '.join(new_ideas[:2])}")
        if new_objections:
            summary_parts.append(f"New objections by: {', '.join(new_objections[:2])}")
        if resolved:
            summary_parts.append(f"Objections resolved by: {', '.join(resolved[:2])}")
        summary_parts.append("\nCurrent state:")
        if self.memory:
            idea_summary = self.memory.get_idea_summary()
            if idea_summary and "No active ideas" not in idea_summary:
                summary_parts.append(idea_summary)
        return "\n".join(summary_parts)

    def get_idea_graph_summary_string(self, collab, brief=False) -> str:
        if not collab.idea_graph:
            return "No ideas have been proposed yet."
        parts = []
        if brief:
            parts.append("Active ideas:")
            for idea_id, idea in collab.idea_graph.items():
                if idea.status != IdeaStatus.PRUNED:
                    active_obj = sum(1 for o in idea.objections if o.status == 'active') \
                        if hasattr(idea, 'objections') else 0
                    parts.append(f"  {idea_id}: {idea.content[:100]}... "
                                 f"({idea.proposer_name}) - {active_obj} objections")
        else:
            parts.append("IDEA GRAPH STATE:")
            for idea_id, idea in collab.idea_graph.items():
                icon = ("[AGREED]" if idea.status == IdeaStatus.AGREED
                        else "[PRUNED]" if idea.status == IdeaStatus.PRUNED else "[IDEA]")
                parts.append(f"\n{icon} {idea_id} (v{idea.version}): {idea.content}")
                parts.append(f"   By: {idea.proposer_name}, Status: {idea.status.value}")
                if hasattr(idea, 'objections') and idea.objections:
                    for obj in idea.objections:
                        o_icon = "[RESOLVED]" if obj.status == 'resolved' else "[OBJECTION]"
                        parts.append(f"     {o_icon} {obj.agent_name}: {obj.content[:100]}...")
        return "\n".join(parts)

    def get_idea_graph_summary(self, collab) -> Dict[str, Any]:
        summary = {
            'total_ideas': len(collab.idea_graph),
            'ideas': [],
            'active_objections': 0,
            'resolved_objections': 0,
            'pruned_ideas': 0,
            'journey_metrics': self.get_journey_metrics(collab)
        }
        for idea_id, idea in collab.idea_graph.items():
            idea_info = {'id': idea_id, 'proposer': idea.proposer_name,
                         'status': idea.status.value, 'version': idea.version,
                         'objections': []}
            if idea.status == IdeaStatus.PRUNED:
                summary['pruned_ideas'] += 1
            if hasattr(idea, 'objections'):
                for obj in idea.objections:
                    idea_info['objections'].append({
                        'id': obj.objection_id, 'agent': obj.agent_name, 'status': obj.status
                    })
                    if obj.status == 'active':
                        summary['active_objections'] += 1
                    elif obj.status == 'resolved':
                        summary['resolved_objections'] += 1
            summary['ideas'].append(idea_info)
        return summary

    # --- Journey metrics ---

    def get_resolved_objection_count(self, collab) -> int:
        n = 0
        for idea in collab.idea_graph.values():
            if hasattr(idea, 'objections'):
                n += len([o for o in idea.objections if o.status == "resolved"])
        return n

    def get_ideas_with_resolved_objections(self, collab) -> List[str]:
        out = []
        for idea_id, idea in collab.idea_graph.items():
            if hasattr(idea, 'objections') and idea.objections:
                if any(o.status == "resolved" for o in idea.objections):
                    out.append(idea_id)
        return out

    def get_refinement_chains(self, collab) -> Dict[str, int]:
        return {i: idea.version for i, idea in collab.idea_graph.items() if idea.version > 1}

    def detect_synthesis_language(self, content: str) -> List[str]:
        return list(set(self._synthesis_regex.findall(content.lower())))

    def get_synthesis_count_in_thoughts(self, collab) -> int:
        return sum(1 for t in collab.thoughts if self.detect_synthesis_language(t.content))

    def get_participating_agents(self, collab) -> Set[str]:
        return {t.agent_id for t in collab.thoughts}

    def get_agents_who_objected(self, collab) -> Set[str]:
        out = set()
        for idea in collab.idea_graph.values():
            if hasattr(idea, 'objections'):
                for obj in idea.objections:
                    out.add(obj.agent_id)
        return out

    def get_agents_who_resolved(self, collab) -> Set[str]:
        out = set()
        for idea in collab.idea_graph.values():
            if hasattr(idea, 'objections'):
                for obj in idea.objections:
                    if obj.status == "resolved":
                        out.add(idea.proposer_id)
        return out

    def get_journey_metrics(self, collab) -> Dict[str, Any]:
        total_agents = len(collab.agents)
        participating = self.get_participating_agents(collab)
        active_obj = total_obj = resolved_obj = 0
        for idea in collab.idea_graph.values():
            if hasattr(idea, 'objections'):
                total_obj += len(idea.objections)
                for obj in idea.objections:
                    if obj.status == "active":
                        active_obj += 1
                    elif obj.status == "resolved":
                        resolved_obj += 1
        refinements = self.get_refinement_chains(collab)
        return {
            'total_agents': total_agents,
            'participating_agents': len(participating),
            'all_participated': len(participating) >= total_agents,
            'total_ideas': len(collab.idea_graph),
            'total_objections_raised': total_obj,
            'active_objections': active_obj,
            'resolved_objections': resolved_obj,
            'has_tension': total_obj > 0,
            'tension_resolved': total_obj > 0 and active_obj == 0,
            'resolution_cycles': resolved_obj,
            'battle_tested_ideas': len(self.get_ideas_with_resolved_objections(collab)),
            'battle_tested_idea_ids': self.get_ideas_with_resolved_objections(collab),
            'refined_ideas': len(refinements),
            'total_refinements': sum(v - 1 for v in refinements.values()),
            'synthesis_language_count': self.get_synthesis_count_in_thoughts(collab),
            'agents_who_objected': len(self.get_agents_who_objected(collab)),
            'agents_who_resolved': len(self.get_agents_who_resolved(collab)),
        }

    def detect_consensus(self, collab) -> bool:
        metrics = self.get_journey_metrics(collab)
        if not metrics['all_participated']:
            return False
        if metrics['total_ideas'] == 0:
            return False
        if metrics['active_objections'] > 0:
            return False
        logger.info("Natural consensus detected.")
        return True