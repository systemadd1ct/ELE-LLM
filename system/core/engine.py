# Copyright (c) 2026 Michael Trejo
# SPDX-License-Identifier: MIT
"""
Event Logic Engine for ELE Multi-LLM Platform.
Manages collaboration state and provides shared memory via ChromaDB.
"""
import logging
import uuid
import gc
import random
import threading
from typing import List, Dict, Any, Optional
import ollama

from system.agents.agent import Agent, AgentConfig
from system.orchestration.collaboration import Collaboration, CollaborationStatus
from system.core.cloud_providers import get_cloud_client, initialize_cloud_client

logger = logging.getLogger(__name__)


class EventLogicEngine:
    """
    Core engine that manages collaboration state.
    Provides shared memory via ChromaDB - agents receive progressive summaries.
    """
    
    def __init__(self, config_manager):
        self.config_manager = config_manager
        self.max_agents = config_manager.get_max_agents()
        self.active_collaboration: Optional[Collaboration] = None
        
        # Generation control flags
        self.is_generating = False
        self.generation_stop_flag = False
        self.collaboration_lock = threading.RLock()
        
        # Track loaded models
        self._loaded_models: set = set()
        
        # HIL Mode state
        self.hil_mode = False
        self.hil_frequency = 'turn'
        
        # Load settings
        self._load_settings()
        
        # Initialize cloud API client
        self._init_cloud_client()
        
        # Get embedding model from config
        self.embedding_model = config_manager.get_embedding_model()
        
        # Initialize Orchestrator (pass embedding_model)
        self.orchestrator = None
        
        logger.info(f"EventLogicEngine initialized")
        logger.info(f"  Max rounds: {self.max_rounds}")
        logger.info(f"  Completion detection: {self.completion_detection_enabled}")
        logger.info(f"  Completion markers: {self.completion_markers}")
        logger.info(f"  Embedding model: {self.embedding_model}")
    
    def _load_settings(self):
        """Load settings from config."""
        try:
            config = self.config_manager.get_full_config()
            advanced = config.get('advanced_settings', {})
            
            self.max_rounds = advanced.get('max_rounds', 100)
            self.completion_detection_enabled = advanced.get('completion_detection_enabled', True)
            self.completion_markers = advanced.get('completion_markers', ['[CONSENSUS_REACHED]'])
        except Exception as e:
            logger.error(f"Error loading settings, using defaults: {e}")
            self.max_rounds = 100
            self.completion_detection_enabled = True
            self.completion_markers = ['[CONSENSUS_REACHED]']
    
    def reload_settings(self):
        """Reload settings (call after config changes)."""
        self._load_settings()
        logger.info(f"Settings reloaded: max_rounds={self.max_rounds}")
    
    def _init_cloud_client(self):
        """Initialize the cloud API client with configured API keys."""
        try:
            api_keys = self.config_manager.get_api_keys()
            self.cloud_client = initialize_cloud_client(api_keys)
            logger.info("Cloud API client initialized")
        except Exception as e:
            logger.warning(f"Failed to initialize cloud client: {e}")
            self.cloud_client = None
    
    def refresh_cloud_client(self):
        """Refresh cloud client with latest API keys."""
        self._init_cloud_client()
    
    # ====
    # MODEL MANAGEMENT
    # ====
    
    def get_local_models(self) -> List[Dict[str, Any]]:
        """Get list of locally available Ollama models - Fixed for new ListResponse types"""
        try:
            import ollama
            response = ollama.list()
            models = []
            
            # 1. UNIVERSAL RESPONSE HANDLING
            # v0.4+ uses a ListResponse object with a .models attribute
            if hasattr(response, 'models'):
                model_list = response.models
            # Older versions return a dictionary
            elif isinstance(response, dict):
                model_list = response.get('models', [])
            # Fallback for direct list responses
            else:
                model_list = response

            for m in model_list:
                # 2. UNIVERSAL NAME HANDLING
                # New objects use m.model, dictionaries use m.get('model') or m.get('name')
                if hasattr(m, 'model'):
                    model_name = m.model
                elif isinstance(m, dict):
                    model_name = m.get('model', m.get('name', 'unknown'))
                else:
                    model_name = str(m)

                if not model_name:
                    continue

                # 3. FIX JSON 500 ERROR (SERIALIZATION)
                # Convert the 'details' object into a plain dictionary
                serializable_details = {}
                raw_details = getattr(m, 'details', {}) if hasattr(m, 'details') else m.get('details', {}) if isinstance(m, dict) else {}
                
                if hasattr(raw_details, 'model_dump'): # Pydantic v2
                    serializable_details = raw_details.model_dump()
                elif hasattr(raw_details, '__dict__'): # Standard Objects
                    serializable_details = dict(raw_details)
                elif isinstance(raw_details, dict):
                    serializable_details = raw_details

                # 4. BUILD THE NORMALIZED MODEL DICT
                models.append({
                    'name': model_name,
                    'display_name': model_name,
                    'provider': 'ollama',
                    'model_id': model_name,
                    'size': getattr(m, 'size', 0) if hasattr(m, 'size') else m.get('size', 0) if isinstance(m, dict) else 0,
                    'context_window': self._estimate_context_window(model_name),
                    'is_cloud': False,
                    'details': serializable_details
                })
            
            # Sort models alphabetically by name
            models.sort(key=lambda x: x['name'])
            return models

        except Exception as e:
            logger.error(f"Failed to list Ollama models: {e}")
            # Fallback so the UI doesn't break if Ollama is just temporarily unreachable
            return []
    
    def get_cloud_models(self) -> List[Dict[str, Any]]:
        """Get list of available cloud models based on configured API keys."""
        if not self.cloud_client:
            return []
        
        try:
            return self.cloud_client.get_available_models()
        except Exception as e:
            logger.error(f"Failed to list cloud models: {e}")
            return []
    
    def get_all_models(self) -> List[Dict[str, Any]]:
        """Get combined list of all available models (local + cloud)."""
        all_models = []
        all_models.extend(self.get_local_models())
        
        if self.config_manager.is_cloud_enabled():
            all_models.extend(self.get_cloud_models())
        
        return all_models
    
    def is_cloud_model(self, model_name: str) -> bool:
        """Check if a model name refers to a cloud model."""
        if self.cloud_client:
            return self.cloud_client.is_cloud_model(model_name)
        return False
    
    def _estimate_context_window(self, model_name: str) -> int:
        """Estimate context window for a local model based on name."""
        model_name_lower = model_name.lower()
        context_map = {
            'llama3.1': 128000, 'llama3.2': 128000, 'llama3': 8192,
            'mistral': 32768, 'mixtral': 32768, 'qwen2': 128000,
            'deepseek': 32768, 'gemma2': 8192,
        }
        for key, window in context_map.items():
            if key in model_name_lower:
                return window
        return 4096
    
    # ====
    # COMPLETION DETECTION - TEAM LEAD ONLY
    # ====
    
    def check_completion_markers(self, content: str, agent_id: str) -> bool:
        """
        Check if response contains completion markers.
        Only the Team Lead's [CONSENSUS_REACHED] marker ends the collaboration.
        """
        if not self.completion_detection_enabled:
            return False
        
        if not self.active_collaboration:
            return False
        
        collab = self.active_collaboration
        
        # Only the Team Lead can end the collaboration
        if agent_id != collab.team_lead_id:
            return False
        
        content_upper = content.upper()
        
        # Check for [CONSENSUS_REACHED] marker
        if '[CONSENSUS_REACHED]' in content_upper:
            logger.info(f"Team Lead ({collab.team_lead_name}) declared consensus reached - ending collaboration")
            return True
        
        return False
    
    # ====
    # CLEANUP OPERATIONS
    # ====
    
    def stop_and_cleanup(self) -> Dict[str, Any]:
        """Cleanup when stopping collaboration."""
        logger.info("Engine cleanup starting...")
        
        self.generation_stop_flag = True
        if self.active_collaboration:
            self.active_collaboration.cancelled.set()
        self.is_generating = False
        self.hil_mode = False
        
        # Purge memory
        if self.orchestrator and hasattr(self.orchestrator, 'memory'):
            try:
                self.orchestrator.memory.purge_session()
            except Exception as e:
                logger.error(f"Error purging memory: {e}")
        
        gc.collect()
        
        if self.active_collaboration:
            self.active_collaboration.status = CollaborationStatus.STOPPED
            self.active_collaboration = None
        
        logger.info("Engine cleanup complete")
        return {'status': 'cleaned'}
    
    def get_system_resources(self) -> Dict[str, Any]:
        """Get current system resource status"""
        try:
            import psutil
            return {
                "status": "online",
                "memory_percent": psutil.virtual_memory().percent,
                "cpu_percent": psutil.cpu_percent(interval=0.1),
                "active_collaboration": bool(self.active_collaboration),
                "max_rounds": self.max_rounds,
                "completion_detection": self.completion_detection_enabled,
                "hil_mode": self.hil_mode
            }
        except:
            return {"status": "online", "active_collaboration": bool(self.active_collaboration)}
    
    # ====
    # COLLABORATION MANAGEMENT
    # ====
    
    def create_collaboration_from_checkboxes(
        self, 
        problem: str, 
        selected_models: List[str],
        hil_mode: bool = False,
        hil_frequency: str = 'turn',
        discussion_rounds: int = 3,
        team_lead_model: Optional[str] = None,
        system_prompt: str = '',
        generation_budget: int = 16384,
        inactivity_timeout: int = 300,
        turn_timeout: int = 900
    ) -> Collaboration:
        """
        Creates a collaboration with selected models.
        Agents receive system prompt with position information and HIL awareness.
        Randomly selects a Team Lead from the agents.
        """
        if self.active_collaboration:
            self.stop_and_cleanup()
        
        self.generation_stop_flag = False
        self.hil_mode = hil_mode
        self.hil_frequency = hil_frequency
        
        logger.info(f"Creating collaboration for: {problem[:100]}...")
        logger.info(f"HIL Mode: {hil_mode}, Frequency: {hil_frequency}")
        
        # Get system prompt template from config
        prompt_template = self.config_manager.get_collaborative_team_prompt()
        
        # Create agents
        agents = []
        selected_models = list(dict.fromkeys(selected_models))[:self.max_agents]
        if not selected_models:
            raise ValueError("Select at least one model")
        total_agents = len(selected_models)
        
        # Create agent list string once (same for all agents)
        agent_list = ', '.join([f'Agent {i+1}' for i in range(total_agents)])
        
        # HIL instruction if enabled
        hil_instruction = ""
        if hil_mode:
            if hil_frequency == 'turn':
                hil_instruction = "\n\nIMPORTANT: A HUMAN USER is participating in this collaboration. They will speak AFTER EVERY TURN. Their input takes priority - address their questions and incorporate their feedback directly. When the human speaks, it will be clearly marked in the conversation history."
            else:  # 'round'
                hil_instruction = "\n\nIMPORTANT: A HUMAN USER is participating in this collaboration. They will speak AT THE END OF EACH ROUND (after all agents have spoken). Their input takes priority - address their questions and incorporate their feedback directly. When the human speaks, it will be clearly marked in the conversation history."
        
        for idx, model_name in enumerate(selected_models):
            agent_position = idx + 1
            
            # Create position text
            if agent_position == total_agents:
                position_text = f"last of {total_agents}"
            else:
                position_text = f"{agent_position} of {total_agents}"
            
            # Format the prompt with actual values
            # Keep user-provided domain guidance separate from workflow control.
            # The generator supplies a phase-specific turn contract instead of
            # the legacy prompt's indefinite unanimous-consensus mandate.
            guidance = system_prompt.strip()
            agent_prompt = ("You are a participant in an ELE live conversation. "
                            "Exchange concrete ideas with your colleagues to answer the human. "
                            "Be concise, responsive and candid about uncertainty.")
            # Preserve custom configured prompts as additional guidance; the
            # built-in legacy prompt explicitly requires endless unanimity and
            # is superseded by the bounded turn contract.
            if prompt_template and not ('IF NOT ALL TEAM MEMBERS AGREE' in prompt_template and 'NEVER EVER ROLEPLAY' in prompt_template):
                try:
                    configured = prompt_template.format(position=agent_position, total_agents=total_agents,
                        agent_list=agent_list, position_text=position_text)
                except (KeyError, ValueError, IndexError):
                    configured = prompt_template
                agent_prompt += "\nConfigured domain guidance: " + configured
            if guidance:
                agent_prompt += "\nAdditional user guidance: " + guidance
            
            # Add HIL instruction if enabled
            if hil_instruction:
                agent_prompt += hil_instruction
            
            # --- NEW: Self-identification ---
            agent_display_name = self._get_model_display_name(model_name)
            agent_prompt += f"\nYour assigned identity is {model_name}."
            # --------------------------------
            
            config = AgentConfig(
                system_prompt=agent_prompt,
                temperature=0.3,
                role=agent_display_name,  # use display name as role
                max_tokens=1200 if self.is_cloud_model(model_name) else generation_budget
            )
            
            agent = Agent(
                id=str(uuid.uuid4()),
                name=model_name,
                config=config,
                position=agent_position,
                total_agents=total_agents
            )
            agents.append(agent)
            self._loaded_models.add(model_name)
            logger.info(f"Added agent: {model_name} (Agent {agent_position}/{total_agents})")
        
        # Randomly select Team Lead
        team_lead = next((a for a in agents if a.name == team_lead_model), agents[-1])
        team_lead_id = team_lead.id
        team_lead_name = team_lead.config.role
        
        logger.info(f"Team Lead selected: {team_lead_name} (Agent {team_lead.position})")
        
        collab = Collaboration(
            id=str(uuid.uuid4()),
            problem=problem,
            agents=agents,
            turn_order=[a.id for a in agents if a.id != team_lead_id] + [team_lead_id],
            status=CollaborationStatus.IDLE,
            team_lead_id=team_lead_id,
            team_lead_name=team_lead_name,
            hil_mode=hil_mode,
            hil_frequency=hil_frequency,
            discussion_rounds=max(1, min(int(discussion_rounds), max(1, int(self.max_rounds)), 20)),
            inactivity_timeout=inactivity_timeout,
            turn_timeout=turn_timeout
        )
        
        self.active_collaboration = collab
        logger.info(f"Collaboration created with {len(agents)} agents, Team Lead: {team_lead_name}")
        
        return collab
    
    def _get_model_display_name(self, model_name: str) -> str:
        """Get a display-friendly name for a model."""
        if self.is_cloud_model(model_name):
            parts = model_name.split('/')
            if len(parts) == 2:
                return parts[1].replace('-', ' ').title().replace(' ', '-')
        return model_name
    
    def get_current_agent(self) -> Optional[Agent]:
        """Get the agent whose turn it currently is"""
        if not self.active_collaboration:
            return None
        
        collab = self.active_collaboration
        if collab.phase == "synthesis":
            return next((a for a in collab.agents if a.id == collab.team_lead_id), None)
        if collab.current_turn_index >= len(collab.turn_order):
            return None
        
        agent_id = collab.turn_order[collab.current_turn_index]
        for agent in collab.agents:
            if agent.id == agent_id:
                return agent
        return None
    
    def get_collaboration_summary(self) -> Dict[str, Any]:
        """Get summary of current collaboration state"""
        if not self.active_collaboration:
            return {'status': 'no_active_collaboration'}
        
        collab = self.active_collaboration
        
        return {
            'id': collab.id,
            'status': collab.status.value,
            'total_turns': collab.total_turns,
            'round_count': collab.round_count,
            'max_rounds': self.max_rounds,
            'agents': [a.name for a in collab.agents],
            'team_lead': collab.team_lead_name,
            'team_lead_id': collab.team_lead_id,
            'completion_detection_enabled': self.completion_detection_enabled,
            'active_ideas': 0,
            'hil_mode': self.hil_mode,
            'hil_frequency': self.hil_frequency
        }