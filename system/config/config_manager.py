# Copyright (c) 2026 Michael Trejo
# SPDX-License-Identifier: MIT
"""
Configuration Manager for ELE Multi-LLM Platform.
Handles loading/saving of system prompts, settings, and API keys.
"""
import os
import secrets
import shutil
import json
import logging
import time
from typing import Dict, Any, Optional, List
from dataclasses import dataclass, asdict
import threading

logger = logging.getLogger(__name__)


@dataclass
class SystemConfig:
    """System-wide configuration"""
    max_agents: int = 10
    default_temperature: float = 0.3
    similarity_threshold: float = 0.7
    auto_advance: bool = True
    auto_advance_delay: float = 1.5


class ConfigManager:
    """Manages configuration files with hot-reloading support"""
    
    # Supported cloud providers
    CLOUD_PROVIDERS = ['openai', 'anthropic', 'google', 'mistral', 'groq', 'openrouter']
    
    def __init__(self, config_dir: str = "system/config"):
        self.config_dir = config_dir
        self._cache: Dict[str, Any] = {}
        self._cache_timestamps: Dict[str, float] = {}
        self._listeners: List = []
        self._lock = threading.RLock()
        
        # Ensure directories exist
        os.makedirs(self.config_dir, exist_ok=True)
        
        # Initialize default configs if they don't exist
        self._init_default_configs()
        
        # Start watch thread for hot-reload
        self._start_watch_thread()
        
        logger.info(f"ConfigManager initialized")
    
    def _init_default_configs(self):
        """Initialize default configuration files if they don't exist"""
        
        # ELE config
        ele_config_path = os.path.join(self.config_dir, 'ele_config.json')
        if not os.path.exists(ele_config_path):
            example = os.path.join(self.config_dir, "ele_config.example.json")
            if os.path.isfile(example):
                shutil.copyfile(example, ele_config_path)
                os.chmod(ele_config_path, 0o600)
                return
            default_config = {
                "max_agents": 10,
                "debug_mode": False,
                "default_temperature": 0.3,
                "similarity_threshold": 0.7,
                "auto_advance": True,
                "auto_advance_delay": 0.5,
                "advanced_settings": {
                    "max_rounds": 100,
                    "completion_detection_enabled": True,
                    "completion_markers": ["[DONE]", "[TASK_COMPLETE]", "[FINAL_ANSWER]"]
                },
                "api_keys": {
                    "openai": "",
                    "anthropic": "",
                    "google": "",
                    "mistral": "",
                    "groq": ""
                },
                "cloud_models_enabled": True,
                "embedding_model": "sentence-transformers/all-MiniLM-L6-v2"
            }
            
            with open(ele_config_path, 'w') as f:
                json.dump(default_config, f, indent=2)
            logger.info(f"Created default ELE config")
    
    def _start_watch_thread(self):
        """Start background thread to watch for config changes"""
        def watch_configs():
            while True:
                try:
                    self._check_config_updates()
                    time.sleep(2)
                except Exception as e:
                    logger.error(f"Error in config watch thread: {e}")
                    time.sleep(5)
        
        thread = threading.Thread(target=watch_configs, daemon=True)
        thread.start()
        logger.debug("Config hot-reload watcher started")
    
    def _check_config_updates(self):
        """Check if any config files have been modified"""
        with self._lock:
            files_to_check = [
                ('ele_config', os.path.join(self.config_dir, 'ele_config.json')),
                ('system_prompt', os.path.join(self.config_dir, 'system_prompt.json'))
            ]
            
            for key, filepath in files_to_check:
                if not os.path.exists(filepath):
                    continue
                
                mtime = os.path.getmtime(filepath)
                cached_time = self._cache_timestamps.get(key, 0)
                
                if mtime > cached_time:
                    logger.info(f"Config file changed: {filepath}")
                    self._cache.pop(key, None)
                    self._cache_timestamps[key] = mtime
                    
            for callback in self._listeners:
                try:
                    callback()
                except Exception as e:
                    logger.error(f"Error in config change callback: {e}")
    
    def add_change_listener(self, callback):
        """Add a callback function to be called when configs change"""
        with self._lock:
            self._listeners.append(callback)
    
    # ====
    # API KEY MANAGEMENT METHODS
    # ====
    
    def get_api_keys(self) -> Dict[str, str]:
        """Get all configured API keys."""
        config = self.get_full_config()
        api_keys = config.get('api_keys', {})
        
        for provider in self.CLOUD_PROVIDERS:
            if provider not in api_keys:
                api_keys[provider] = ''
        
        return api_keys
    
    def get_api_key(self, provider: str) -> Optional[str]:
        """Get API key for a specific provider."""
        api_keys = self.get_api_keys()
        key = api_keys.get(provider, '')
        return key if key else None
    
    def set_api_key(self, provider: str, api_key: str) -> bool:
        """Set API key for a specific provider."""
        if provider not in self.CLOUD_PROVIDERS:
            logger.warning(f"Unknown provider: {provider}")
            return False
        
        config_path = os.path.join(self.config_dir, 'ele_config.json')
        try:
            with self._lock:
                if os.path.exists(config_path):
                    with open(config_path, 'r') as f:
                        config = json.load(f)
                else:
                    config = {}
                
                if 'api_keys' not in config:
                    config['api_keys'] = {}
                
                config['api_keys'][provider] = api_key
                
                with open(config_path, 'w') as f:
                    json.dump(config, f, indent=2)
                
                self._cache.pop('ele_config', None)
                logger.info(f"API key updated for provider: {provider}")
                return True
                
        except Exception as e:
            logger.error(f"Error setting API key for {provider}: {e}")
            return False
    
    def get_configured_providers(self) -> List[str]:
        """Get list of providers that have API keys configured."""
        api_keys = self.get_api_keys()
        return [provider for provider, key in api_keys.items() if key and key.strip()]
    
    def is_cloud_enabled(self) -> bool:
        """Check if cloud models are enabled and any API keys are configured."""
        config = self.get_full_config()
        cloud_enabled = config.get('cloud_models_enabled', True)
        has_keys = len(self.get_configured_providers()) > 0
        return cloud_enabled and has_keys
    
    # === ELE Config Methods ===
    
    def get_full_config(self) -> Dict[str, Any]:
        """Get full configuration as dict."""
        key = 'ele_config'
        with self._lock:
            if key in self._cache:
                return self._cache[key]
            
            config_path = os.path.join(self.config_dir, 'ele_config.json')
            if not os.path.exists(config_path):
                raise FileNotFoundError(f"ELE config not found: {config_path}")
            
            try:
                with open(config_path, 'r') as f:
                    config = json.load(f)
                self._cache[key] = config
                self._cache_timestamps[key] = os.path.getmtime(config_path)
                return config
            except Exception as e:
                logger.error(f"Error loading full config: {e}")
                raise
    
    def get_max_agents(self) -> int:
        """Get maximum number of agents allowed"""
        config = self.get_full_config()
        return config.get('max_agents', 10)
    
    def get_ollama_host(self) -> str:
        """Get Ollama host from environment variables"""
        return os.getenv('OLLAMA_HOST', 'http://localhost:11434')
    
    def get_flask_secret(self) -> str:
        """Get Flask secret key from environment variables"""
        return os.getenv('FLASK_SECRET_KEY') or secrets.token_hex(32)
    
    def get_flask_port(self) -> int:
        """Get Flask port from environment variables"""
        return int(os.getenv('FLASK_PORT', 5007))
    
    # === Debug Mode Methods ===
    
    def get_debug_mode(self) -> bool:
        """Get current debug mode status"""
        config = self.get_full_config()
        return config.get('debug_mode', False)
    
    def set_debug_mode(self, enabled: bool) -> bool:
        """Set debug mode on/off."""
        config_path = os.path.join(self.config_dir, 'ele_config.json')
        try:
            with self._lock:
                if os.path.exists(config_path):
                    with open(config_path, 'r') as f:
                        config = json.load(f)
                else:
                    config = {}
                
                config['debug_mode'] = enabled
                
                with open(config_path, 'w') as f:
                    json.dump(config, f, indent=2)
                
                self._cache.pop('ele_config', None)
                logger.info(f"Debug mode set to: {enabled}")
                return True
                
        except Exception as e:
            logger.error(f"Error setting debug mode: {e}")
            return False
    
    # === System Prompt Methods ===
    
    def load_system_prompt_config(self) -> Dict[str, Any]:
        """Load system prompt configuration"""
        key = 'system_prompt'
        with self._lock:
            if key in self._cache:
                return self._cache[key]
            
            config_path = os.path.join(self.config_dir, 'system_prompt.json')
            if not os.path.exists(config_path):
                raise FileNotFoundError(f"System prompt config not found: {config_path}")
            
            try:
                with open(config_path, 'r') as f:
                    config = json.load(f)
                
                self._cache[key] = config
                self._cache_timestamps[key] = os.path.getmtime(config_path)
                return config
            except Exception as e:
                logger.error(f"Error loading system prompt config: {e}")
                raise
    
    def get_collaborative_team_prompt(self) -> str:
        """Get the collaborative team prompt template."""
        config = self.load_system_prompt_config()
        return config.get('system_prompt', '')
    
    def save_system_prompt_config(self, config: Dict[str, Any]) -> bool:
        """Save system prompt configuration."""
        config_path = os.path.join(self.config_dir, 'system_prompt.json')
        try:
            with self._lock:
                with open(config_path, 'w') as f:
                    json.dump(config, f, indent=2)
                
                self._cache.pop('system_prompt', None)
                logger.info("System prompt config saved")
                return True
                
        except Exception as e:
            logger.error(f"Error saving system prompt config: {e}")
            return False

    # === Embedding Model ===
    def get_embedding_model(self) -> Optional[str]:
        """Get the configured embedding model name."""
        config = self.get_full_config()
        return config.get('embedding_model')