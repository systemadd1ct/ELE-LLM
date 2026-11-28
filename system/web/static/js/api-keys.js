/* Copyright (c) 2026 Michael Trejo | SPDX-License-Identifier: MIT */
// API Keys page functionality

function loadApiKeysStatus() {
    fetch('/api/config/api-keys')
        .then(response => response.json())
        .then(data => {
            const cloudStatus = document.getElementById('cloud-status');
            if (cloudStatus) {
                if (data.cloud_enabled) {
                    cloudStatus.innerHTML = `<i class="fas fa-cloud text-success"></i> <span>${data.configured_providers.length} Providers Active</span>`;
                    cloudStatus.classList.add('connected');
                } else {
                    cloudStatus.innerHTML = `<i class="fas fa-cloud-slash"></i> <span>No Providers</span>`;
                    cloudStatus.classList.remove('connected');
                }
            }
            
            const providers = ['openai', 'anthropic', 'google', 'mistral', 'groq'];
            providers.forEach(provider => {
                const statusEl = document.getElementById(`${provider}-status`);
                if (statusEl) {
                    const statusDot = statusEl.querySelector('.status-dot');
                    const keyInfo = data.api_keys[provider];
                    
                    if (keyInfo && keyInfo.configured) {
                        statusDot.style.background = 'var(--success-color)';
                        statusDot.title = 'Configured: ' + keyInfo.masked_key;
                    } else {
                        statusDot.style.background = 'var(--text-muted)';
                        statusDot.title = 'Not configured';
                    }
                }
            });
        })
        .catch(error => {
            console.error('Error loading API keys status:', error);
        });
}

function saveApiKey(provider) {
    const keyInput = document.getElementById(`${provider}-key`);
    const apiKey = keyInput.value.trim();
    
    if (!apiKey) {
        alert('Please enter an API key');
        return;
    }
    
    fetch(`/api/config/api-keys/${provider}`, {
        method: 'PUT',
        headers: {
            'Content-Type': 'application/json',
        },
        body: JSON.stringify({ api_key: apiKey })
    })
    .then(response => response.json())
    .then(data => {
        if (data.status === 'success') {
            addSystemMessage(`API key saved for ${provider}`);
            keyInput.value = '';
            loadApiKeysStatus();
            
            fetch('/api/cloud/refresh', { method: 'POST' });
        } else {
            addErrorMessage(`Failed to save API key: ${data.error || 'Unknown error'}`);
        }
    })
    .catch(error => {
        console.error('Error saving API key:', error);
        addErrorMessage('Failed to save API key');
    });
}

function testApiKey(provider) {
    const statusEl = document.getElementById(`${provider}-status`);
    if (statusEl) {
        const statusDot = statusEl.querySelector('.status-dot');
        statusDot.style.background = 'var(--warning-color)';
    }
    
    addSystemMessage(`Testing ${provider} connection...`);
    
    fetch(`/api/config/api-keys/${provider}/test`, {
        method: 'POST'
    })
    .then(response => response.json())
    .then(data => {
        if (data.success) {
            addSystemMessage(`✅ ${provider} connection successful!`);
            if (statusEl) {
                const statusDot = statusEl.querySelector('.status-dot');
                statusDot.style.background = 'var(--success-color)';
            }
        } else {
            addErrorMessage(`❌ ${provider} test failed: ${data.message}`);
            if (statusEl) {
                const statusDot = statusEl.querySelector('.status-dot');
                statusDot.style.background = 'var(--danger-color)';
            }
        }
    })
    .catch(error => {
        console.error('Error testing API key:', error);
        addErrorMessage(`Failed to test ${provider} connection`);
    });
}

function clearApiKey(provider) {
    if (!confirm(`Remove API key for ${provider}? Cloud models from this provider will no longer be available.`)) {
        return;
    }
    
    fetch(`/api/config/api-keys/${provider}`, {
        method: 'DELETE'
    })
    .then(response => response.json())
    .then(data => {
        if (data.status === 'success') {
            addSystemMessage(`API key removed for ${provider}`);
            loadApiKeysStatus();
            
            fetch('/api/cloud/refresh', { method: 'POST' });
        } else {
            addErrorMessage(`Failed to remove API key: ${data.error || 'Unknown error'}`);
        }
    })
    .catch(error => {
        console.error('Error clearing API key:', error);
        addErrorMessage('Failed to remove API key');
    });
}