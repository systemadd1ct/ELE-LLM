# Copyright (c) 2026 Michael Trejo
# SPDX-License-Identifier: MIT
"""
Configuration API routes for ELE Multi-LLM Platform.
Includes Advanced Settings API and Model Management API.
"""
import json
import logging
import os
from flask import request, jsonify, Response
from dataclasses import asdict

logger = logging.getLogger(__name__)


class ConfigRoutes:
    """API routes for configuration management"""

    def __init__(self, app, config_manager, engine=None):
        self.app = app
        self.config_manager = config_manager
        self.engine = engine
        self.register_routes()

    def register_routes(self):

        # ==== ADVANCED SETTINGS ====

        @self.app.route('/api/config/advanced-settings', methods=['GET'])
        def get_advanced_settings():
            try:
                config = self.config_manager.get_full_config()
                advanced = config.get('advanced_settings', {
                    'max_rounds': 100,
                    'completion_detection_enabled': True,
                    'completion_markers': ['[DONE]', '[TASK_COMPLETE]', '[FINAL_ANSWER]']
                })
                return jsonify({'status': 'success', 'advanced_settings': advanced})
            except Exception as e:
                logger.error(f"Error getting advanced settings: {e}")
                return jsonify({"error": str(e)}), 500

        @self.app.route('/api/config/advanced-settings', methods=['POST'])
        def update_advanced_settings():
            try:
                data = request.json
                if not data:
                    return jsonify({"error": "No data provided"}), 400
                config_path = os.path.join(self.config_manager.config_dir, 'ele_config.json')
                if os.path.exists(config_path):
                    with open(config_path, 'r') as f:
                        config = json.load(f)
                else:
                    config = {}
                if 'advanced_settings' not in config:
                    config['advanced_settings'] = {}
                for field in ('max_rounds', 'completion_detection_enabled',
                              'completion_markers'):
                    if field in data:
                        config['advanced_settings'][field] = data[field]
                with open(config_path, 'w') as f:
                    json.dump(config, f, indent=2)
                self.config_manager._cache.pop('ele_config', None)
                if self.engine:
                    self.engine.reload_settings()
                return jsonify({
                    'status': 'success',
                    'message': 'Advanced settings updated',
                    'advanced_settings': config['advanced_settings']
                })
            except Exception as e:
                logger.error(f"Error updating advanced settings: {e}")
                return jsonify({"error": str(e)}), 500

        # ==== SYSTEM CONFIG (NEW — was missing, causing 404 from config.js) ====

        @self.app.route('/api/config/system', methods=['GET'])
        def get_system_config():
            try:
                return jsonify(self.config_manager.get_full_config())
            except Exception as e:
                return jsonify({"error": str(e)}), 500

        @self.app.route('/api/config/system', methods=['POST'])
        def update_system_config():
            """Accepts arbitrary top-level config keys (e.g. max_agents)."""
            try:
                data = request.json or {}
                config_path = os.path.join(self.config_manager.config_dir, 'ele_config.json')
                with open(config_path, 'r') as f:
                    config = json.load(f)

                # Whitelist of top-level keys the UI is allowed to change
                allowed = {'max_agents', 'default_temperature', 'similarity_threshold',
                           'auto_advance', 'auto_advance_delay', 'cloud_models_enabled',
                           'debug_mode', 'embedding_model', 'debug_log_path'}
                for k, v in data.items():
                    if k in allowed:
                        config[k] = v

                with open(config_path, 'w') as f:
                    json.dump(config, f, indent=2)
                self.config_manager._cache.pop('ele_config', None)

                # Sync engine live if relevant
                if self.engine:
                    if 'max_agents' in data:
                        self.engine.max_agents = int(data['max_agents'])
                    self.engine.reload_settings()

                return jsonify({
                    'status': 'success',
                    'message': 'System config updated',
                    'config': config
                })
            except Exception as e:
                logger.error(f"Error updating system config: {e}")
                return jsonify({"error": str(e)}), 500

        # ==== SYSTEM PROMPT ====

        @self.app.route('/api/config/system-prompt', methods=['GET'])
        def get_system_prompt_config():
            try:
                return jsonify(self.config_manager.load_system_prompt_config())
            except Exception as e:
                logger.error(f"Error getting system prompt config: {e}")
                return jsonify({"error": str(e)}), 500

        @self.app.route('/api/config/system-prompt', methods=['POST'])
        def update_system_prompt_config():
            try:
                data = request.json
                if not data:
                    return jsonify({"error": "No data provided"}), 400
                if 'system_prompt' not in data:
                    return jsonify({"error": "system_prompt field required"}), 400
                success = self.config_manager.save_system_prompt_config(data)
                if success:
                    return jsonify({"status": "success", "message": "System prompt updated"})
                return jsonify({"error": "Failed to save system prompt"}), 500
            except Exception as e:
                logger.error(f"Error updating system prompt config: {e}")
                return jsonify({"error": str(e)}), 500

        @self.app.route('/api/config/system-prompt/reset', methods=['POST'])
        def reset_system_prompt():
            try:
                default_prompt = """You are an AI agent collaborating with other AI agents to help the user.

Guidelines:
- Build on what others have said
- Offer your perspective, corrections, or additions
- Be direct and honest - the goal is to help the user
- When you believe the problem is fully addressed, include [DONE] in your response"""
                config = {
                    "system_prompt": default_prompt,
                    "temperature": 0.3,
                    "top_p": 0.9,
                    "max_tokens": 1024
                }
                success = self.config_manager.save_system_prompt_config(config)
                if success:
                    return jsonify({
                        "status": "success",
                        "message": "System prompt reset to default",
                        "system_prompt": default_prompt
                    })
                return jsonify({"error": "Failed to reset system prompt"}), 500
            except Exception as e:
                logger.error(f"Error resetting system prompt: {e}")
                return jsonify({"error": str(e)}), 500

        # ==== API KEYS (kept for completeness) ====

        @self.app.route('/api/config/api-keys', methods=['GET'])
        def get_api_keys():
            try:
                api_keys = self.config_manager.get_api_keys()
                configured_providers = self.config_manager.get_configured_providers()
                masked_keys = {}
                for provider, key in api_keys.items():
                    if key and key.strip():
                        masked_keys[provider] = {
                            'configured': True,
                            'masked_key': f"***...{key[-4:]}" if len(key) > 4 else "****"
                        }
                    else:
                        masked_keys[provider] = {'configured': False, 'masked_key': None}
                return jsonify({
                    "api_keys": masked_keys,
                    "configured_providers": configured_providers,
                    "cloud_enabled": self.config_manager.is_cloud_enabled(),
                    "supported_providers": self.config_manager.CLOUD_PROVIDERS
                })
            except Exception as e:
                logger.error(f"Error getting API keys: {e}")
                return jsonify({"error": str(e)}), 500

        @self.app.route('/api/config/api-keys/<provider>', methods=['PUT'])
        def update_single_api_key(provider):
            try:
                data = request.json
                if not data or 'api_key' not in data:
                    return jsonify({"error": "api_key field required"}), 400
                if provider not in self.config_manager.CLOUD_PROVIDERS:
                    return jsonify({"error": f"Invalid provider: {provider}"}), 400
                success = self.config_manager.set_api_key(provider, data['api_key'])
                if success:
                    return jsonify({"status": "success", "provider": provider,
                                    "configured": bool(data['api_key'])})
                return jsonify({"error": f"Failed to save API key for {provider}"}), 500
            except Exception as e:
                return jsonify({"error": str(e)}), 500

        @self.app.route('/api/config/api-keys/<provider>/test', methods=['POST'])
        def test_api_key(provider):
            try:
                if provider not in self.config_manager.CLOUD_PROVIDERS:
                    return jsonify({"error": f"Invalid provider: {provider}"}), 400
                from system.core.cloud_providers import get_cloud_client
                client = get_cloud_client()
                return jsonify(client.test_connection(provider))
            except Exception as e:
                return jsonify({"success": False, "message": str(e)}), 500

        @self.app.route('/api/config/api-keys/<provider>', methods=['DELETE'])
        def delete_api_key(provider):
            try:
                if provider not in self.config_manager.CLOUD_PROVIDERS:
                    return jsonify({"error": f"Invalid provider: {provider}"}), 400
                success = self.config_manager.set_api_key(provider, "")
                if success:
                    return jsonify({"status": "success", "provider": provider})
                return jsonify({"error": f"Failed to remove API key for {provider}"}), 500
            except Exception as e:
                return jsonify({"error": str(e)}), 500

        # ==== DEBUG MODE ====

        @self.app.route('/api/debug/status', methods=['GET'])
        def get_debug_status():
            try:
                return jsonify({'debug_mode': self.config_manager.get_debug_mode()})
            except Exception as e:
                return jsonify({"error": str(e)}), 500

        @self.app.route('/api/debug/toggle', methods=['POST'])
        def toggle_debug():
            try:
                current = self.config_manager.get_debug_mode()
                new_state = not current
                success = self.config_manager.set_debug_mode(new_state)
                if success:
                    return jsonify({'status': 'success', 'debug_mode': new_state,
                                    'message': f'Debug mode {"enabled" if new_state else "disabled"}'})
                return jsonify({"error": "Failed to toggle debug mode"}), 500
            except Exception as e:
                return jsonify({"error": str(e)}), 500

        # ==== MODEL MANAGEMENT ====

        @self.app.route('/api/models/local', methods=['GET'])
        def get_local_models():
            """FIXED: universal Ollama response handling (v0.4+ uses .models attr)."""
            try:
                import ollama
                response = ollama.list()

                # Handle new ListResponse objects, dicts, and raw lists
                if hasattr(response, 'models'):
                    model_list = response.models
                elif isinstance(response, dict):
                    model_list = response.get('models', [])
                else:
                    model_list = response

                detailed_models = []
                for m in model_list:
                    # Universal name extraction
                    if hasattr(m, 'model'):
                        model_name = m.model
                    elif isinstance(m, dict):
                        model_name = m.get('model', m.get('name', 'unknown'))
                    else:
                        model_name = str(m)

                    # Universal details extraction
                    raw_details = (getattr(m, 'details', None) if hasattr(m, 'details')
                                   else m.get('details', {}) if isinstance(m, dict) else {})
                    if hasattr(raw_details, 'model_dump'):
                        details = raw_details.model_dump()
                    elif hasattr(raw_details, '__dict__'):
                        details = dict(raw_details)
                    elif isinstance(raw_details, dict):
                        details = raw_details
                    else:
                        details = {}

                    model_size = (getattr(m, 'size', 0) if hasattr(m, 'size')
                                  else m.get('size', 0) if isinstance(m, dict) else 0)

                    detailed_models.append({
                        'name': model_name,
                        'display_name': model_name.split(':')[0] if ':' in model_name else model_name,
                        'size_bytes': model_size,
                        'size_gb': round(model_size / (1024**3), 2),
                        'context_window': self._estimate_context_window(model_name),
                        'quantization': self._parse_quantization(model_name, details),
                        'family': details.get('family', 'Unknown'),
                        'parameter_size': details.get('parameter_size', 'N/A'),
                        'format': details.get('format', 'N/A'),
                        'modified_at': (getattr(m, 'modified_at', '') if hasattr(m, 'modified_at')
                                        else m.get('modified_at', '') if isinstance(m, dict) else ''),
                    })

                detailed_models.sort(key=lambda x: x['name'].lower())
                return jsonify({
                    'status': 'success',
                    'models': detailed_models,
                    'count': len(detailed_models)
                })
            except ImportError:
                return jsonify({"error": "Ollama library not installed"}), 500
            except Exception as e:
                logger.error(f"Error getting local models: {e}")
                return jsonify({"error": str(e)}), 500

        @self.app.route('/api/models/running', methods=['GET'])
        def get_running_models():
            try:
                import ollama
                ps_result = ollama.ps()
                if hasattr(ps_result, 'models'):
                    running = ps_result.models
                elif isinstance(ps_result, dict):
                    running = ps_result.get('models', [])
                else:
                    running = ps_result
                running_models = []
                for m in running:
                    name = (getattr(m, 'model', None) if hasattr(m, 'model')
                            else m.get('model') if isinstance(m, dict) else str(m))
                    size = (getattr(m, 'size', 0) if hasattr(m, 'size')
                            else m.get('size', 0) if isinstance(m, dict) else 0)
                    size_vram = (getattr(m, 'size_vram', 0) if hasattr(m, 'size_vram')
                                 else m.get('size_vram', 0) if isinstance(m, dict) else 0)
                    running_models.append({'name': name, 'size': size, 'size_vram': size_vram})
                return jsonify({'status': 'success', 'running': running_models,
                                'count': len(running_models)})
            except ImportError:
                return jsonify({"error": "Ollama library not installed"}), 500
            except Exception as e:
                return jsonify({"error": str(e)}), 500

        @self.app.route('/api/models/pull', methods=['POST'])
        def pull_model():
            try:
                import ollama
                data = request.get_json()
                if not data or 'name' not in data:
                    return jsonify({"error": "Model name required"}), 400
                model_name = data['name'].strip()
                if not model_name:
                    return jsonify({"error": "Model name cannot be empty"}), 400
                insecure = data.get('insecure', False)

                def generate_progress():
                    try:
                        for progress in ollama.pull(model_name, stream=True, insecure=insecure):
                            status = progress.get('status', '')
                            completed = progress.get('completed')
                            total = progress.get('total')
                            pd = {'status': status,
                                  'completed': completed if completed is not None else 0,
                                  'total': total if total is not None else 0}
                            if (completed is not None and total is not None
                                    and isinstance(completed, (int, float))
                                    and isinstance(total, (int, float)) and total > 0):
                                pd['percent'] = round((completed / total) * 100, 1)
                            else:
                                pd['percent'] = 0
                            yield f"data: {json.dumps(pd)}\n\n"
                        yield f"data: {json.dumps({'status': 'success', 'message': f'{model_name} pulled'})}\n\n"
                    except Exception as e:
                        logger.error(f"Error during model pull: {e}")
                        yield f"data: {json.dumps({'status': 'error', 'error': str(e)})}\n\n"

                return Response(generate_progress(), mimetype='text/event-stream',
                                headers={'Cache-Control': 'no-cache', 'Connection': 'keep-alive',
                                         'X-Accel-Buffering': 'no'})
            except ImportError:
                return jsonify({"error": "Ollama library not installed"}), 500
            except Exception as e:
                return jsonify({"error": str(e)}), 500

        @self.app.route('/api/models/delete/<path:model_name>', methods=['DELETE'])
        def delete_model(model_name):
            try:
                import ollama
                if not model_name:
                    return jsonify({"error": "Model name required"}), 400
                ollama.delete(model_name)
                return jsonify({'status': 'success',
                                'message': f'Model {model_name} deleted successfully'})
            except ImportError:
                return jsonify({"error": "Ollama library not installed"}), 500
            except Exception as e:
                return jsonify({"error": str(e)}), 500

    def _estimate_context_window(self, model_name: str) -> int:
        name_lower = model_name.lower()
        if 'qwen2.5' in name_lower or 'qwen2' in name_lower:
            return 128000
        if 'llama3.2' in name_lower or 'llama-3.2' in name_lower:
            return 128000
        if 'llama3.1' in name_lower or 'llama-3.1' in name_lower:
            return 128000
        if 'llama3' in name_lower or 'llama-3' in name_lower:
            return 8192
        if 'gemma2' in name_lower:
            return 8192
        if 'gemma3' in name_lower:
            return 128000
        if 'mistral' in name_lower:
            return 32768
        if 'mixtral' in name_lower:
            return 32768
        if 'deepseek' in name_lower:
            return 128000
        if 'phi' in name_lower:
            return 16384
        if 'command-r' in name_lower:
            return 128000
        return 4096

    def _parse_quantization(self, model_name: str, details: dict) -> str:
        name_lower = model_name.lower()
        quant_patterns = [
            'q2_k', 'q3_k_s', 'q3_k_m', 'q3_k_l', 'q4_0', 'q4_1',
            'q4_k_s', 'q4_k_m', 'q5_0', 'q5_1', 'q5_k_s', 'q5_k_m',
            'q6_k', 'q8_0', 'fp16', 'fp32', 'f16', 'f32'
        ]
        for pattern in quant_patterns:
            if pattern in name_lower:
                return pattern.upper()
        if details.get('quantization_level'):
            return details['quantization_level']
        if 'gguf' in details.get('format', '').lower():
            return 'GGUF'
        return 'Default'