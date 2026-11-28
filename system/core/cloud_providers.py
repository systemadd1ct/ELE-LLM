# Copyright (c) 2026 Michael Trejo
# SPDX-License-Identifier: MIT
"""
Cloud API Providers Module for ELE Multi-LLM Platform.
Supports OpenAI, Anthropic, Google (Gemini), Mistral, Groq, and OpenRouter APIs.

This module provides a unified interface for calling cloud LLM APIs,
allowing ELE to seamlessly mix local (Ollama) and cloud-based models.

Features dynamic model discovery from provider APIs with caching.
NO HARDCODED MODELS - All models must be discovered via API.
"""
import os
import logging
import time
import threading
from typing import Dict, Any, Optional, List, Generator
from dataclasses import dataclass, field
from enum import Enum

import httpx

logger = logging.getLogger(__name__)


class CloudProvider(Enum):
    """Supported cloud API providers."""
    OPENAI = "openai"
    ANTHROPIC = "anthropic"
    GOOGLE = "google"
    MISTRAL = "mistral"
    GROQ = "groq"
    OPENROUTER = "openrouter"


@dataclass
class CloudModel:
    """Represents a cloud-based model."""
    provider: CloudProvider
    model_id: str           # e.g., "gpt-4-turbo"
    display_name: str       # e.g., "GPT-4 Turbo"
    context_window: int
    max_output_tokens: int
    supports_vision: bool = False
    supports_tools: bool = False
    
    @property
    def full_name(self) -> str:
        """Full name used for selection: provider/model_id"""
        return f"{self.provider.value}/{self.model_id}"


class ModelDiscovery:
    """
    Handles dynamic model discovery from cloud provider APIs.
    Implements caching to avoid excessive API calls.
    NO FALLBACK TO HARDCODED MODELS - Returns empty list on failure.
    """
    
    # API endpoints for model listing
    ENDPOINTS = {
        CloudProvider.OPENAI: "https://api.openai.com/v1/models",
        CloudProvider.GOOGLE: "https://generativelanguage.googleapis.com/v1beta/models",
        CloudProvider.GROQ: "https://api.groq.com/openai/v1/models",
        CloudProvider.MISTRAL: "https://api.mistral.ai/v1/models",
        CloudProvider.OPENROUTER: "https://openrouter.ai/api/v1/models",
        # Anthropic has no list endpoint - returns empty list
    }
    
    # Cache duration in seconds (1 hour)
    CACHE_DURATION = 30
    
    def __init__(self):
        self._cache: Dict[CloudProvider, List[CloudModel]] = {}
        self._cache_timestamps: Dict[CloudProvider, float] = {}
        self._lock = threading.Lock()
    
    def _is_cache_valid(self, provider: CloudProvider) -> bool:
        """Check if cached data for a provider is still valid."""
        if provider not in self._cache_timestamps:
            return False
        return (time.time() - self._cache_timestamps[provider]) < self.CACHE_DURATION
    
    def get_models(self, provider: CloudProvider, api_key: str, force_refresh: bool = False) -> List[CloudModel]:
        """
        Get models for a provider, using cache when available.
        
        Args:
            provider: The cloud provider
            api_key: API key for authentication
            force_refresh: If True, bypass cache and fetch fresh data
            
        Returns:
            List of CloudModel objects (EMPTY LIST on failure - no hardcoded fallbacks)
        """
        with self._lock:
            # Return cached data if valid and not forcing refresh
            if not force_refresh and self._is_cache_valid(provider):
                return self._cache[provider]
            
            # Anthropic has no list endpoint - return empty list
            if provider == CloudProvider.ANTHROPIC:
                logger.warning(f"{provider.value} does not provide a model list API endpoint. No models available for discovery.")
                return []
            
            # Try to fetch from API
            try:
                models = self._fetch_models(provider, api_key)
                if models:
                    self._cache[provider] = models
                    self._cache_timestamps[provider] = time.time()
                    logger.info(f"Fetched {len(models)} models from {provider.value} API")
                    return models
                else:
                    logger.warning(f"No models returned from {provider.value} API")
                    return []
            except Exception as e:
                logger.error(f"Failed to fetch models from {provider.value}: {e}")
                return []
    
    def _fetch_models(self, provider: CloudProvider, api_key: str) -> List[CloudModel]:
        """Fetch models from provider API."""
        endpoint = self.ENDPOINTS.get(provider)
        if not endpoint:
            logger.error(f"No API endpoint configured for {provider.value}")
            return []
        
        if provider == CloudProvider.OPENAI:
            return self._fetch_openai_models(api_key)
        elif provider == CloudProvider.GOOGLE:
            return self._fetch_google_models(api_key)
        elif provider == CloudProvider.GROQ:
            return self._fetch_groq_models(api_key)
        elif provider == CloudProvider.MISTRAL:
            return self._fetch_mistral_models(api_key)
        elif provider == CloudProvider.OPENROUTER:
            return self._fetch_openrouter_models(api_key)
        
        return []
    
    def _fetch_openai_models(self, api_key: str) -> List[CloudModel]:
        """Fetch models from OpenAI API."""
        headers = {"Authorization": f"Bearer {api_key}"}
        
        with httpx.Client(timeout=30.0) as client:
            response = client.get(self.ENDPOINTS[CloudProvider.OPENAI], headers=headers)
            response.raise_for_status()
            data = response.json()
        
        models = []
        # Filter for chat models we care about
        chat_model_prefixes = ('gpt-4', 'gpt-3.5', 'o1', 'o3')
        
        for item in data.get('data', []):
            model_id = item.get('id', '')
            
            # Skip non-chat models
            if not any(model_id.startswith(prefix) for prefix in chat_model_prefixes):
                continue
            
            # Skip specific variants we don't want
            if any(skip in model_id for skip in ['-instruct', '-vision-preview', 'audio', 'realtime', 'search']):
                continue
            
            # Determine model characteristics
            context_window = 128000 if 'gpt-4' in model_id or 'o1' in model_id else 16384
            max_output = 32768 if model_id.startswith('o1') else 4096
            supports_vision = 'gpt-4o' in model_id or 'gpt-4-turbo' in model_id
            supports_tools = not model_id.startswith('o1')  # O1 doesn't support tools
            
            # Create display name
            display_name = model_id.replace('-', ' ').title()
            
            models.append(CloudModel(
                provider=CloudProvider.OPENAI,
                model_id=model_id,
                display_name=display_name,
                context_window=context_window,
                max_output_tokens=max_output,
                supports_vision=supports_vision,
                supports_tools=supports_tools
            ))
        
        # Sort by model name for consistent ordering
        models.sort(key=lambda m: m.model_id)
        return models
    
    def _fetch_google_models(self, api_key: str) -> List[CloudModel]:
        """Fetch models from Google Generative AI API."""
        url = f"{self.ENDPOINTS[CloudProvider.GOOGLE]}?key={api_key}"
        
        with httpx.Client(timeout=30.0) as client:
            response = client.get(url)
            response.raise_for_status()
            data = response.json()
        
        models = []
        
        for item in data.get('models', []):
            model_name = item.get('name', '')
            # Extract model ID from "models/gemini-1.5-pro" format
            model_id = model_name.replace('models/', '') if model_name.startswith('models/') else model_name
            
            # Only include Gemini models that support content generation
            supported_methods = item.get('supportedGenerationMethods', [])
            if 'generateContent' not in supported_methods:
                continue
            
            # Skip deprecated models
            if '1.0' in model_id and 'pro' in model_id:
                continue  # Skip gemini-1.0-pro (deprecated)
            
            # Skip embedding and other non-chat models
            if 'embedding' in model_id or 'aqa' in model_id:
                continue
            
            # Get model specs from API response
            input_limit = item.get('inputTokenLimit', 32000)
            output_limit = item.get('outputTokenLimit', 8192)
            display_name = item.get('displayName', model_id.replace('-', ' ').title())
            
            # Gemini 1.5+ supports vision
            supports_vision = '1.5' in model_id or '2.0' in model_id
            
            models.append(CloudModel(
                provider=CloudProvider.GOOGLE,
                model_id=model_id,
                display_name=display_name,
                context_window=input_limit,
                max_output_tokens=output_limit,
                supports_vision=supports_vision,
                supports_tools=True
            ))
        
        models.sort(key=lambda m: m.model_id, reverse=True)  # Newer versions first
        return models
    
    def _fetch_groq_models(self, api_key: str) -> List[CloudModel]:
        """Fetch models from Groq API."""
        headers = {"Authorization": f"Bearer {api_key}"}
        
        with httpx.Client(timeout=30.0) as client:
            response = client.get(self.ENDPOINTS[CloudProvider.GROQ], headers=headers)
            response.raise_for_status()
            data = response.json()
        
        models = []
        
        for item in data.get('data', []):
            model_id = item.get('id', '')
            
            # Skip whisper and other non-chat models
            if 'whisper' in model_id or 'tool-use' in model_id:
                continue
            
            # Get context window from API response if available
            context_window = item.get('context_window', 8192)
            
            # Create display name
            display_name = model_id.replace('-', ' ').title()
            
            models.append(CloudModel(
                provider=CloudProvider.GROQ,
                model_id=model_id,
                display_name=display_name,
                context_window=context_window,
                max_output_tokens=min(context_window // 4, 8192),  # Reasonable default
                supports_vision=False,
                supports_tools='llama' in model_id.lower() or 'mixtral' in model_id.lower()
            ))
        
        models.sort(key=lambda m: m.model_id)
        return models
    
    def _fetch_mistral_models(self, api_key: str) -> List[CloudModel]:
        """Fetch models from Mistral API."""
        headers = {"Authorization": f"Bearer {api_key}"}
        
        with httpx.Client(timeout=30.0) as client:
            response = client.get(self.ENDPOINTS[CloudProvider.MISTRAL], headers=headers)
            response.raise_for_status()
            data = response.json()
        
        models = []
        
        for item in data.get('data', []):
            model_id = item.get('id', '')
            
            # Skip embedding models
            if 'embed' in model_id:
                continue
            
            # Get max tokens if available
            max_tokens = item.get('max_context_length', 32000)
            
            # Create display name
            display_name = model_id.replace('-', ' ').title()
            
            models.append(CloudModel(
                provider=CloudProvider.MISTRAL,
                model_id=model_id,
                display_name=display_name,
                context_window=max_tokens,
                max_output_tokens=min(max_tokens // 4, 4096),
                supports_vision='pixtral' in model_id.lower(),
                supports_tools=True
            ))
        
        models.sort(key=lambda m: m.model_id)
        return models
    
    def _fetch_openrouter_models(self, api_key: str) -> List[CloudModel]:
        """Fetch models from OpenRouter API."""
        headers = {"Authorization": f"Bearer {api_key}"}
    
        with httpx.Client(timeout=30.0) as client:
            response = client.get(self.ENDPOINTS[CloudProvider.OPENROUTER], headers=headers)
            response.raise_for_status()
            data = response.json()
    
        models = []
    
        for item in data.get('data', []):
            model_id = item.get('id', '')
        
            # Get context window from API response
            context_window = item.get('context_length', 8192)
        
            # Create display name
            display_name = item.get('name', model_id.replace('/', ' ').title())
        
            # Get pricing info if available
            pricing = item.get('pricing', {})
            prompt_price = pricing.get('prompt', '0')
            completion_price = pricing.get('completion', '0')
        
            models.append(CloudModel(
                provider=CloudProvider.OPENROUTER,
                model_id=model_id,
                display_name=display_name,
                context_window=context_window,
                max_output_tokens=min(context_window // 4, 4096),
                supports_vision='vision' in model_id.lower() or 'vl' in model_id.lower(),
                supports_tools=True  # Most OpenRouter models support tools
            ))
    
        models.sort(key=lambda m: m.model_id)
        return models
    
    
    def refresh_all(self, api_keys: Dict[str, str]) -> Dict[str, int]:
        """
        Refresh model cache for all providers with available API keys.
        
        Args:
            api_keys: Dict mapping provider names to API keys
            
        Returns:
            Dict mapping provider names to number of models fetched
        """
        results = {}
        
        for provider in CloudProvider:
            provider_name = provider.value
            api_key = api_keys.get(provider_name)
            
            if not api_key:
                continue
            
            try:
                models = self.get_models(provider, api_key, force_refresh=True)
                results[provider_name] = len(models)
            except Exception as e:
                logger.error(f"Failed to refresh {provider_name}: {e}")
                results[provider_name] = -1  # Indicate failure
        
        return results
    
    def clear_cache(self, provider: Optional[CloudProvider] = None):
        """Clear cached models for one or all providers."""
        with self._lock:
            if provider:
                self._cache.pop(provider, None)
                self._cache_timestamps.pop(provider, None)
            else:
                self._cache.clear()
                self._cache_timestamps.clear()


# Singleton instance for model discovery
_model_discovery: Optional[ModelDiscovery] = None


def get_model_discovery() -> ModelDiscovery:
    """Get singleton ModelDiscovery instance."""
    global _model_discovery
    if _model_discovery is None:
        _model_discovery = ModelDiscovery()
    return _model_discovery


class CloudAPIClient:
    """
    Unified client for cloud LLM API calls.
    Handles authentication, request formatting, and response parsing.
    """
    
    def __init__(self, api_keys: Dict[str, str] = None):
        """
        Initialize with API keys.
        
        Args:
            api_keys: Dict mapping provider names to API keys
                    e.g., {"openai": "sk-...", "anthropic": "sk-ant-..."}
        """
        self.api_keys = api_keys or {}
        self._clients = {}  # Lazy-loaded API clients
        self._model_discovery = get_model_discovery()
        
        logger.info(f"CloudAPIClient initialized with {len(self.api_keys)} configured providers")
    
    def update_api_keys(self, api_keys: Dict[str, str]):
        """Update API keys and reset clients."""
        self.api_keys = api_keys
        self._clients = {}  # Reset cached clients
        logger.info(f"API keys updated for {len(api_keys)} providers")
    
    def get_available_providers(self) -> List[str]:
        """Get list of providers with configured API keys."""
        return [k for k, v in self.api_keys.items() if v and v.strip()]
    
    def refresh_models(self, provider: Optional[str] = None) -> Dict[str, int]:
        """
        Refresh model cache for one or all providers.
        
        Args:
            provider: Optional provider name. If None, refreshes all.
            
        Returns:
            Dict mapping provider names to number of models fetched (-1 on failure)
        """
        if provider:
            try:
                cloud_provider = CloudProvider(provider)
                api_key = self.api_keys.get(provider)
                if api_key:
                    models = self._model_discovery.get_models(cloud_provider, api_key, force_refresh=True)
                    return {provider: len(models)}
                return {provider: 0}
            except ValueError:
                return {provider: -1}
        else:
            return self._model_discovery.refresh_all(self.api_keys)
    
    def get_available_models(self) -> List[Dict[str, Any]]:
        """
        Get list of available cloud models based on configured API keys.
        Uses dynamic model discovery with caching.
        Returns models in the same format as Ollama model listing.
        NO HARDCODED MODELS - Only returns models discovered from APIs.
        """
        available_models = []
        
        for provider_name in self.get_available_providers():
            try:
                provider = CloudProvider(provider_name)
                api_key = self.api_keys.get(provider_name)
                
                # Get models via discovery (cached or fresh)
                models = self._model_discovery.get_models(provider, api_key)
                
                if not models:
                    logger.warning(f"No models discovered for {provider_name}")
                
                for model in models:
                    available_models.append({
                    'name': model.full_name,
                    'display_name': f"{model.display_name} ({provider.value.title()})",
                    'provider': provider.value,
                    'model_id': model.model_id,
                    'context_window': model.context_window,
                    'max_tokens': model.max_output_tokens,
                    'supports_vision': model.supports_vision,
                    'is_cloud': True,
                    'size': 0,  # Not applicable for cloud models
                    'parameters': 'Cloud',  # Indicator
                    })
                    
            except ValueError:
                logger.warning(f"Unknown provider: {provider_name}")
                continue
        
        return available_models
    
    def is_cloud_model(self, model_name: str) -> bool:
        """Check if a model name refers to a cloud model."""
        return '/' in model_name and model_name.split('/')[0] in [p.value for p in CloudProvider]
    
    def parse_model_name(self, model_name: str) -> tuple:
        """
        Parse a cloud model name into provider and model_id.
        
        Args:
            model_name: e.g., "openai/gpt-4-turbo"
            
        Returns:
            Tuple of (provider_name, model_id) or (None, None) if not a cloud model
        """
        if '/' not in model_name:
            return None, None
        
        parts = model_name.split('/', 1)
        if len(parts) != 2:
            return None, None
        
        provider_name, model_id = parts
        
        if provider_name not in [p.value for p in CloudProvider]:
            return None, None
        
        return provider_name, model_id
    
    def generate(
        self,
        model_name: str,
        prompt: str,
        system: str = "",
        temperature: float = 0.3,
        top_p: float = 0.9,
        max_tokens: int = 128000,
        stream: bool = False
    ) -> Dict[str, Any]:
        """
        Generate text using a cloud model.
        Unified interface matching Ollama's generate() signature.
        
        Args:
            model_name: Full model name (e.g., "openai/gpt-4-turbo")
            prompt: The user prompt
            system: System message/prompt
            temperature: Sampling temperature
            top_p: Top-p sampling
            max_tokens: Maximum tokens to generate
            stream: Whether to stream (not supported yet, returns full response)
            
        Returns:
            Dict with 'response' key containing the generated text
        """
        provider_name, model_id = self.parse_model_name(model_name)
        
        if not provider_name:
            raise ValueError(f"Invalid cloud model name: {model_name}")
        
        api_key = self.api_keys.get(provider_name)
        if not api_key:
            raise ValueError(f"No API key configured for provider: {provider_name}")
        
        # Log request details for debugging
        logger.info(f"Generating with {provider_name}/{model_id}")
        logger.info(f"  Prompt length: {len(prompt)} chars")
        logger.info(f"  System length: {len(system)} chars")
        logger.info(f"  Max tokens: {max_tokens}")
        logger.info(f"  Temperature: {temperature}")
        
        try:
            provider = CloudProvider(provider_name)
            result = None
            
            if provider == CloudProvider.OPENAI:
                result = self._generate_openai(model_id, prompt, system, temperature, top_p, max_tokens, api_key)
            elif provider == CloudProvider.ANTHROPIC:
                result = self._generate_anthropic(model_id, prompt, system, temperature, top_p, max_tokens, api_key)
            elif provider == CloudProvider.GOOGLE:
                result = self._generate_google(model_id, prompt, system, temperature, top_p, max_tokens, api_key)
            elif provider == CloudProvider.MISTRAL:
                result = self._generate_mistral(model_id, prompt, system, temperature, top_p, max_tokens, api_key)
            elif provider == CloudProvider.GROQ:
                result = self._generate_groq(model_id, prompt, system, temperature, top_p, max_tokens, api_key)
            elif provider == CloudProvider.OPENROUTER:
                result = self._generate_openrouter(model_id, prompt, system, temperature, top_p, max_tokens, api_key)    
            else:
                raise ValueError(f"Unsupported provider: {provider_name}")
            
            # Validate response
            if not result:
                logger.error(f"Empty result from {provider_name}")
                return {'response': '', 'error': 'Empty result'}
            
            if 'response' not in result:
                logger.error(f"No 'response' field in result from {provider_name}: {result.keys()}")
                return {'response': '', 'error': 'Missing response field'}
            
            response_text = result.get('response', '')
            if not response_text:
                logger.warning(f"Empty response text from {provider_name}")
                return {'response': '', 'warning': 'Empty response'}
            
            # Log response length
            logger.info(f"{provider_name} response length: {len(response_text)} chars")
            
            # Check for suspiciously short responses (potential truncation)
            if len(response_text) < 100:
                logger.warning(f"⚠️ SUSPICIOUSLY SHORT RESPONSE from {provider_name}: {len(response_text)} chars")
                logger.warning(f"Response preview: {response_text[:200]}")
            
            return result
            
        except Exception as e:
            logger.error(f"Cloud generation error ({model_name}): {e}")
            import traceback
            logger.error(traceback.format_exc())
            raise
    
    def _generate_openai(
        self, model_id: str, prompt: str, system: str,
        temperature: float, top_p: float, max_tokens: int, api_key: str
    ) -> Dict[str, Any]:
        """Generate using OpenAI API."""
        try:
            from openai import OpenAI
        except ImportError:
            raise ImportError("OpenAI package not installed. Run: pip install openai")
        
        client = OpenAI(api_key=api_key)
        
        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})
        
        # Handle O1 models which don't support temperature/system
        if model_id.startswith('o1'):
            response = client.chat.completions.create(
                model=model_id,
                messages=[{"role": "user", "content": f"{system}\n\n{prompt}" if system else prompt}],
                max_completion_tokens=max_tokens
            )
        else:
            response = client.chat.completions.create(
                model=model_id,
                messages=messages,
                temperature=temperature,
                top_p=top_p,
                max_tokens=max_tokens
            )
        
        # Extract response content
        if response.choices and len(response.choices) > 0:
            content = response.choices[0].message.content
            if content is None:
                content = ""
                logger.warning("OpenAI returned None content")
        else:
            content = ""
            logger.warning("OpenAI returned no choices")
        
        # Log response details
        logger.info(f"OpenAI raw response - choices: {len(response.choices)}")
        logger.info(f"OpenAI content length: {len(content)} chars")
        
        return {
            'response': content,
            'model': model_id,
            'provider': 'openai',
            'usage': {
                'prompt_tokens': response.usage.prompt_tokens if response.usage else 0,
                'completion_tokens': response.usage.completion_tokens if response.usage else 0,
                'total_tokens': response.usage.total_tokens if response.usage else 0
            }
        }
    
    def _generate_anthropic(
        self, model_id: str, prompt: str, system: str,
        temperature: float, top_p: float, max_tokens: int, api_key: str
    ) -> Dict[str, Any]:
        """Generate using Anthropic API."""
        try:
            import anthropic
        except ImportError:
            raise ImportError("Anthropic package not installed. Run: pip install anthropic")
        
        client = anthropic.Anthropic(api_key=api_key)
        
        message = client.messages.create(
            model=model_id,
            max_tokens=max_tokens,
            system=system if system else "",
            messages=[{"role": "user", "content": prompt}],
            temperature=temperature,
            top_p=top_p
        )
        
        # Extract response content
        if message.content and len(message.content) > 0:
            content = message.content[0].text
        else:
            content = ""
            logger.warning("Anthropic returned empty content")
        
        logger.info(f"Anthropic content length: {len(content)} chars")
        
        return {
            'response': content,
            'model': model_id,
            'provider': 'anthropic',
            'usage': {
                'input_tokens': message.usage.input_tokens if message.usage else 0,
                'output_tokens': message.usage.output_tokens if message.usage else 0
            }
        }
    
    def _generate_google(
        self, model_id: str, prompt: str, system: str,
        temperature: float, top_p: float, max_tokens: int, api_key: str
    ) -> Dict[str, Any]:
        """Generate using Google Gemini API."""
        try:
            import google.generativeai as genai
        except ImportError:
            raise ImportError("Google GenAI package not installed. Run: pip install google-generativeai")
        
        genai.configure(api_key=api_key)
        
        # Configure generation parameters
        generation_config = {
            "temperature": temperature,
            "top_p": top_p,
            "max_output_tokens": max_tokens,
        }
        
        # Create model with system instruction if provided
        if system:
            model = genai.GenerativeModel(
                model_name=model_id,
                generation_config=generation_config,
                system_instruction=system
            )
        else:
            model = genai.GenerativeModel(
                model_name=model_id,
                generation_config=generation_config
            )
        
        # Generate content
        response = model.generate_content(prompt)
        
        # Extract the full response text
        response_text = ""
        if hasattr(response, 'text') and response.text:
            response_text = response.text
        elif hasattr(response, 'parts') and response.parts:
            response_text = ''.join([part.text for part in response.parts])
        else:
            response_text = str(response)
            logger.warning(f"Google returned unexpected response format: {type(response)}")
        
        logger.info(f"Google Gemini response length: {len(response_text)} chars")
        
        # Extract usage if available
        usage = {}
        if hasattr(response, 'usage_metadata'):
            usage = {
                'prompt_tokens': getattr(response.usage_metadata, 'prompt_token_count', 0),
                'completion_tokens': getattr(response.usage_metadata, 'candidates_token_count', 0)
            }
        
        return {
            'response': response_text,
            'model': model_id,
            'provider': 'google',
            'usage': usage
        }
    
    def _generate_mistral(
        self, model_id: str, prompt: str, system: str,
        temperature: float, top_p: float, max_tokens: int, api_key: str
    ) -> Dict[str, Any]:
        """Generate using Mistral API."""
        try:
            from mistralai import Mistral
        except ImportError:
            raise ImportError("Mistral package not installed. Run: pip install mistralai")
        
        client = Mistral(api_key=api_key)
        
        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})
        
        response = client.chat.complete(
            model=model_id,
            messages=messages,
            temperature=temperature,
            top_p=top_p,
            max_tokens=max_tokens
        )
        
        # Extract response content
        if response.choices and len(response.choices) > 0:
            content = response.choices[0].message.content
        else:
            content = ""
            logger.warning("Mistral returned no choices")
        
        logger.info(f"Mistral content length: {len(content)} chars")
        
        return {
            'response': content,
            'model': model_id,
            'provider': 'mistral',
            'usage': {
                'prompt_tokens': response.usage.prompt_tokens if response.usage else 0,
                'completion_tokens': response.usage.completion_tokens if response.usage else 0
            }
        }
    
    def _generate_groq(
        self, model_id: str, prompt: str, system: str,
        temperature: float, top_p: float, max_tokens: int, api_key: str
    ) -> Dict[str, Any]:
        """Generate using Groq API."""
        try:
            from groq import Groq
        except ImportError:
            raise ImportError("Groq package not installed. Run: pip install groq")
        
        client = Groq(api_key=api_key)
        
        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})
        
        response = client.chat.completions.create(
            model=model_id,
            messages=messages,
            temperature=temperature,
            top_p=top_p,
            max_tokens=max_tokens
        )
        
        # Extract response content
        if response.choices and len(response.choices) > 0:
            content = response.choices[0].message.content
        else:
            content = ""
            logger.warning("Groq returned no choices")
        
        logger.info(f"Groq content length: {len(content)} chars")
        
        return {
            'response': content,
            'model': model_id,
            'provider': 'groq',
            'usage': {
                'prompt_tokens': response.usage.prompt_tokens if response.usage else 0,
                'completion_tokens': response.usage.completion_tokens if response.usage else 0,
                'total_tokens': response.usage.total_tokens if response.usage else 0
            }
        }
    
    def _generate_openrouter(
        self, model_id: str, prompt: str, system: str,
        temperature: float, top_p: float, max_tokens: int, api_key: str
    ) -> Dict[str, Any]:
        """Generate using OpenRouter API (OpenAI-compatible)."""
        try:
            from openai import OpenAI
        except ImportError:
            raise ImportError("OpenAI package not installed. Run: pip install openai")
        
        # OpenRouter uses OpenAI-compatible API
        client = OpenAI(
            api_key=api_key,
            base_url="https://openrouter.ai/api/v1"
        )
        
        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})
        
        # Add OpenRouter-specific headers for app ranking
        response = client.chat.completions.create(
            model=model_id,
            messages=messages,
            temperature=temperature,
            top_p=top_p,
            max_tokens=max_tokens,

        )
        
        # Extract response content
        if response.choices and len(response.choices) > 0:
            content = response.choices[0].message.content
        else:
            content = ""
        
        logger.info(f"OpenRouter response length: {len(content)} chars")
        
        return {
            'response': content,
            'model': model_id,
            'provider': 'openrouter',
            'usage': {
                'prompt_tokens': response.usage.prompt_tokens if response.usage else 0,
                'completion_tokens': response.usage.completion_tokens if response.usage else 0,
                'total_tokens': response.usage.total_tokens if response.usage else 0
            }
        }
    
    def test_connection(self, provider: str) -> Dict[str, Any]:
        """
        Test API connection for a specific provider.
        
        Returns:
            Dict with 'success' boolean and 'message' string
        """
        api_key = self.api_keys.get(provider)
        if not api_key:
            return {'success': False, 'message': f'No API key configured for {provider}'}
        
        try:
            # Try to fetch models for testing (except Anthropic which has no endpoint)
            if provider == 'anthropic':
                # For Anthropic, we need to make an actual API call since they have no list endpoint
                # Use a minimal test generation
                result = self.generate(
                    model_name=f"anthropic/claude-3-haiku-20240307",
                    prompt="Say 'OK' if you can read this.",
                    max_tokens=10,
                    temperature=0
                )
                return {
                    'success': True,
                    'message': f'Successfully connected to {provider}',
                    'test_response': result.get('response', '')[:50]
                }
            else:
                # For other providers, fetch their model list
                cloud_provider = CloudProvider(provider)
                models = self._model_discovery.get_models(cloud_provider, api_key, force_refresh=True)
                
                if models:
                    return {
                        'success': True,
                        'message': f'Successfully connected to {provider}. Found {len(models)} models.',
                        'model_count': len(models)
                    }
                else:
                    return {
                        'success': False,
                        'message': f'Connected to {provider} but no models were discovered.'
                    }
            
        except Exception as e:
            return {
                'success': False,
                'message': f'Connection failed: {str(e)}'
            }


# Singleton instance
_cloud_client_instance: Optional[CloudAPIClient] = None


def get_cloud_client() -> CloudAPIClient:
    """Get singleton CloudAPIClient instance."""
    global _cloud_client_instance
    if _cloud_client_instance is None:
        _cloud_client_instance = CloudAPIClient()
    return _cloud_client_instance


def initialize_cloud_client(api_keys: Dict[str, str]) -> CloudAPIClient:
    """Initialize or update the singleton CloudAPIClient with API keys."""
    global _cloud_client_instance
    if _cloud_client_instance is None:
        _cloud_client_instance = CloudAPIClient(api_keys)
    else:
        _cloud_client_instance.update_api_keys(api_keys)
    return _cloud_client_instance