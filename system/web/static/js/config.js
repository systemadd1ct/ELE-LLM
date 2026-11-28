/* Copyright (c) 2026 Michael Trejo | SPDX-License-Identifier: MIT */
// Configuration page functionality

function loadAllConfig() {
    console.log("Loading configuration data...");

    loadSystemPrompt();
    loadAdvancedSettings();
}

function loadSystemPrompt() {
    fetch('/api/config/system-prompt')
        .then(response => response.json())
        .then(systemPrompt => {
            console.log("System prompt loaded");
            updateSystemPromptUI(systemPrompt);
        })
        .catch(error => {
            console.error("Error loading system prompt:", error);
            const textarea = document.getElementById('system-prompt');
            if (textarea) {
                textarea.value = 'Error loading prompt. Please refresh and try again.';
            }
        });
}

function updateSystemConfigUI(config) {
    const maxModelsSlider = document.getElementById('max-models');
    const maxModelsValue = document.getElementById('max-models-value');

    if (maxModelsSlider && maxModelsValue) {
        maxModelsSlider.value = config.max_agents || 10;
        maxModelsValue.textContent = config.max_agents || 10;

        maxModelsSlider.oninput = function () {
            maxModelsValue.textContent = this.value;
        };

        maxModelsSlider.onchange = function () {
            saveSystemConfig({ max_agents: parseInt(this.value) });
        };
    }
}

function updateSystemPromptUI(config) {
    const systemPromptTextarea = document.getElementById('system-prompt');
    if (systemPromptTextarea && config.system_prompt) {
        systemPromptTextarea.value = config.system_prompt;
        systemPromptTextarea.dataset.loaded = "true";
    }
}

function saveSystemConfig(updates) {
    console.log("Saving system config updates:", updates);

    fetch('/api/config/system', {
        method: 'POST',
        headers: {
            'Content-Type': 'application/json',
        },
        body: JSON.stringify(updates)
    })
        .then(response => response.json())
        .then(data => {
            if (data.status === 'success') {
                if (typeof addSystemMessage === 'function') {
                    addSystemMessage('System configuration updated');
                } else if (typeof showNotification === 'function') {
                    showNotification('System configuration updated', 'success');
                }
            } else {
                const errorMsg = `Failed to save config: ${data.error || 'Unknown error'}`;
                if (typeof addErrorMessage === 'function') {
                    addErrorMessage(errorMsg);
                } else if (typeof showNotification === 'function') {
                    showNotification(errorMsg, 'error');
                }
            }
        })
        .catch(error => {
            console.error("Error saving system config:", error);
            if (typeof addErrorMessage === 'function') {
                addErrorMessage('Failed to save system configuration');
            } else if (typeof showNotification === 'function') {
                showNotification('Failed to save system configuration', 'error');
            }
        });
}

function saveSystemPrompt() {
    const systemPrompt = document.getElementById('system-prompt').value.trim();

    if (!systemPrompt) {
        alert('Please enter a system prompt');
        return;
    }

    const promptData = {
        system_prompt: systemPrompt,
        temperature: 0.3,
        top_p: 0.9,
        max_tokens: 1024
    };

    fetch('/api/config/system-prompt', {
        method: 'POST',
        headers: {
            'Content-Type': 'application/json',
        },
        body: JSON.stringify(promptData)
    })
        .then(response => response.json())
        .then(data => {
            if (data.status === 'success') {
                if (typeof addSystemMessage === 'function') {
                    addSystemMessage('System prompt saved successfully');
                } else if (typeof showNotification === 'function') {
                    showNotification('System prompt saved successfully', 'success');
                }
            } else {
                const errorMsg = `Failed to save: ${data.error || 'Unknown error'}`;
                if (typeof addErrorMessage === 'function') {
                    addErrorMessage(errorMsg);
                } else if (typeof showNotification === 'function') {
                    showNotification(errorMsg, 'error');
                }
            }
        })
        .catch(error => {
            console.error('Error saving system prompt:', error);
            if (typeof addErrorMessage === 'function') {
                addErrorMessage('Failed to save system prompt');
            } else if (typeof showNotification === 'function') {
                showNotification('Failed to save system prompt', 'error');
            }
        });
}

function resetToDefault() {
    if (!confirm('Reset to default system prompt? This will discard all changes.')) return;

    fetch('/api/config/system-prompt/reset', {
        method: 'POST'
    })
        .then(response => response.json())
        .then(data => {
            if (data.status === 'success') {
                document.getElementById('system-prompt').value = data.system_prompt || '';
                if (typeof addSystemMessage === 'function') {
                    addSystemMessage('System prompt reset to default');
                } else if (typeof showNotification === 'function') {
                    showNotification('System prompt reset to default', 'success');
                }
            } else {
                const errorMsg = 'Failed to reset system prompt';
                if (typeof addErrorMessage === 'function') {
                    addErrorMessage(errorMsg);
                } else if (typeof showNotification === 'function') {
                    showNotification(errorMsg, 'error');
                }
            }
        })
        .catch(error => {
            console.error('Error resetting system prompt:', error);
            if (typeof addErrorMessage === 'function') {
                addErrorMessage('Failed to reset system prompt');
            } else if (typeof showNotification === 'function') {
                showNotification('Failed to reset system prompt', 'error');
            }
        });
}

// ============================================
// ADVANCED SETTINGS
// ============================================

function loadAdvancedSettings() {
    fetch('/api/config/advanced-settings')
        .then(response => response.json())
        .then(data => {
            if (data.status === 'success') {
                const settings = data.advanced_settings;

                const maxRoundsInput = document.getElementById('max-rounds-input');
                if (maxRoundsInput && settings.max_rounds !== undefined) {
                    maxRoundsInput.value = settings.max_rounds;
                }

                const detectionToggle = document.getElementById('completion-detection-toggle');
                const toggleLabel = document.getElementById('completion-toggle-label');
                if (detectionToggle && settings.completion_detection_enabled !== undefined) {
                    detectionToggle.checked = settings.completion_detection_enabled;
                    if (toggleLabel) {
                        toggleLabel.textContent = detectionToggle.checked ? 'Enabled' : 'Disabled';
                    }
                }

                const markersInput = document.getElementById('completion-markers-input');
                if (markersInput && settings.completion_markers) {
                    markersInput.value = settings.completion_markers.join(', ');
                }

                console.log('Advanced settings loaded:', settings);
            }
        })
        .catch(error => {
            console.error('Error loading advanced settings:', error);
        });
}

function saveAdvancedSettings() {
    const maxRounds = parseInt(document.getElementById('max-rounds-input').value) || 100;
    const completionEnabled = document.getElementById('completion-detection-toggle').checked;
    const markersValue = document.getElementById('completion-markers-input').value;
    const completionMarkers = markersValue.split(',').map(m => m.trim()).filter(m => m);

    if (maxRounds < 1 || maxRounds > 1000) {
        if (typeof addErrorMessage === 'function') {
            addErrorMessage('Max rounds must be between 1 and 1000');
        } else if (typeof showNotification === 'function') {
            showNotification('Max rounds must be between 1 and 1000', 'error');
        } else {
            alert('Max rounds must be between 1 and 1000');
        }
        return;
    }

    if (completionMarkers.length === 0) {
        if (typeof addErrorMessage === 'function') {
            addErrorMessage('Please specify at least one completion marker');
        } else if (typeof showNotification === 'function') {
            showNotification('Please specify at least one completion marker', 'error');
        } else {
            alert('Please specify at least one completion marker');
        }
        return;
    }

    const settingsData = {
        max_rounds: maxRounds,
        completion_detection_enabled: completionEnabled,
        completion_markers: completionMarkers
    };

    const saveBtn = document.querySelector('#advanced-tab .btn-primary');
    if (saveBtn) {
        saveBtn.disabled = true;
        saveBtn.innerHTML = '<i class="fas fa-spinner fa-spin"></i> Saving...';
    }

    fetch('/api/config/advanced-settings', {
        method: 'POST',
        headers: {
            'Content-Type': 'application/json',
        },
        body: JSON.stringify(settingsData)
    })
        .then(response => response.json())
        .then(data => {
            if (data.status === 'success') {
                if (typeof addSystemMessage === 'function') {
                    addSystemMessage('Advanced settings saved successfully');
                } else if (typeof showNotification === 'function') {
                    showNotification('Advanced settings saved successfully', 'success');
                }
            } else {
                throw new Error(data.error || 'Unknown error');
            }
        })
        .catch(error => {
            console.error('Error saving advanced settings:', error);
            if (typeof addErrorMessage === 'function') {
                addErrorMessage(`Failed to save: ${error.message}`);
            } else if (typeof showNotification === 'function') {
                showNotification(`Failed to save: ${error.message}`, 'error');
            }
        })
        .finally(() => {
            if (saveBtn) {
                saveBtn.disabled = false;
                saveBtn.innerHTML = '<i class="fas fa-save"></i> Save Settings';
            }
        });
}

// Initialize detection toggle listener
document.addEventListener('DOMContentLoaded', function () {
    const detectionToggle = document.getElementById('completion-detection-toggle');
    const toggleLabel = document.getElementById('completion-toggle-label');

    if (detectionToggle && toggleLabel) {
        detectionToggle.addEventListener('change', function () {
            toggleLabel.textContent = this.checked ? 'Enabled' : 'Disabled';
        });
    }

    // If we're on the config page, load all config
    const configPage = document.getElementById('config-page');
    if (configPage && configPage.classList.contains('active')) {
        loadAllConfig();
    }
});