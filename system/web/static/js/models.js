/* Copyright (c) 2026 Michael Trejo | SPDX-License-Identifier: MIT */
// Models page functionality

let managementModels = [];
let runningModels = [];

function loadModelsList() {
    fetch('/api/models/local')
        .then(response => response.json())
        .then(data => {
            if (data.status === 'success') {
                managementModels = data.models || [];

                document.getElementById('mgmt-local-count').textContent = managementModels.length;

                populateFamilyFilter(managementModels);

                loadRunningModels(() => {
                    renderLocalModelsTable(managementModels);
                });
            } else {
                console.error('Error loading models:', data.error);
                showModelsError(data.error || 'Failed to load models');
            }
        })
        .catch(error => {
            console.error('Error loading models:', error);
            showModelsError('Failed to connect to server');
        });
}

function loadRunningModels(callback) {
    fetch('/api/models/running')
        .then(response => response.json())
        .then(data => {
            if (data.status === 'success') {
                runningModels = data.running || [];

                const statusEl = document.getElementById('models-page-running-status');
                if (statusEl) {
                    if (runningModels.length > 0) {
                        statusEl.innerHTML = `<i class="fas fa-circle text-success"></i> <span>${runningModels.length} running</span>`;
                        statusEl.classList.add('connected');
                    } else {
                        statusEl.innerHTML = `<i class="fas fa-circle"></i> <span>0 running</span>`;
                        statusEl.classList.remove('connected');
                    }
                }
            }
            if (callback) callback();
        })
        .catch(error => {
            console.error('Error loading running models:', error);
            if (callback) callback();
        });
}

function populateFamilyFilter(models) {
    const familySelect = document.getElementById('filter-family');
    if (!familySelect) return;

    const families = [...new Set(models.map(m => m.family).filter(f => f && f !== 'Unknown'))];
    families.sort();

    familySelect.innerHTML = '<option value="all">All Families</option>';
    families.forEach(family => {
        const option = document.createElement('option');
        option.value = family.toLowerCase();
        option.textContent = family;
        familySelect.appendChild(option);
    });
}

function renderLocalModelsTable(models) {
    const tbody = document.getElementById('local-models-tbody');
    const emptyMsg = document.getElementById('local-models-empty');
    const tableContainer = document.getElementById('local-models-table-container');

    if (!tbody || !emptyMsg || !tableContainer) return;

    if (!models || models.length === 0) {
        tbody.innerHTML = '';
        tableContainer.style.display = 'none';
        emptyMsg.style.display = 'block';
        return;
    }

    tableContainer.style.display = 'block';
    emptyMsg.style.display = 'none';

    const runningLookup = new Set(runningModels.map(r => r.name));

    tbody.innerHTML = models.map(model => {
        const isRunning = runningLookup.has(model.name);
        const statusBadge = isRunning
            ? '<span class="model-status-badge running"><i class="fas fa-play-circle"></i> Running</span>'
            : '<span class="model-status-badge idle"><i class="fas fa-pause-circle"></i> Idle</span>';

        return `
            <tr data-model-name="${model.name}" data-size="${model.size_gb}" data-quant="${model.quantization.toLowerCase()}" data-family="${model.family.toLowerCase()}">
                <td class="model-name-cell">
                    <div>${model.name}</div>
                    <div class="model-family">${model.family} • ${model.parameter_size}</div>
                </td>
                <td>${model.size_gb} GB</td>
                <td><code style="background: var(--bg-input); padding: 2px 6px; border-radius: 4px; font-size: 0.85rem;">${model.quantization}</code></td>
                <td>${(model.context_window || 0).toLocaleString()}</td>
                <td style="text-align: center;">${statusBadge}</td>
                <td style="text-align: center;">
                    <button class="model-action-btn delete" onclick="confirmDeleteModel('${model.name}')" ${isRunning ? 'disabled title="Cannot delete running model"' : ''}>
                        <i class="fas fa-trash"></i> Delete
                    </button>
                </td>
            </tr>
        `;
    }).join('');
}

function showModelsError(message) {
    const tbody = document.getElementById('local-models-tbody');
    const emptyMsg = document.getElementById('local-models-empty');
    const tableContainer = document.getElementById('local-models-table-container');

    if (!tbody || !emptyMsg || !tableContainer) return;

    tableContainer.style.display = 'none';
    emptyMsg.style.display = 'block';
    emptyMsg.innerHTML = `
        <i class="fas fa-exclamation-triangle text-danger" style="font-size: 3rem; margin-bottom: 16px;"></i>
        <h4>Error Loading Models</h4>
        <p>${message}</p>
        <button class="btn btn-primary" onclick="loadModelsList()" style="margin-top: 16px;">
            <i class="fas fa-redo"></i> Retry
        </button>
    `;
}

function applyModelFilters() {
    const sizeFilter = document.getElementById('filter-size').value;
    const quantFilter = document.getElementById('filter-quantization').value;
    const familyFilter = document.getElementById('filter-family').value;

    const filtered = managementModels.filter(model => {
        if (sizeFilter !== 'all') {
            const sizeGb = model.size_gb;
            if (sizeFilter === 'small' && sizeGb >= 5) return false;
            if (sizeFilter === 'medium' && (sizeGb < 5 || sizeGb > 15)) return false;
            if (sizeFilter === 'large' && sizeGb <= 15) return false;
        }

        if (quantFilter !== 'all') {
            const quant = model.quantization.toLowerCase();
            if (!quant.includes(quantFilter)) return false;
        }

        if (familyFilter !== 'all') {
            if (model.family.toLowerCase() !== familyFilter) return false;
        }

        return true;
    });

    renderLocalModelsTable(filtered);
}

function clearModelFilters() {
    document.getElementById('filter-size').value = 'all';
    document.getElementById('filter-quantization').value = 'all';
    document.getElementById('filter-family').value = 'all';
    renderLocalModelsTable(managementModels);
}

function switchModelMgmtTab(tabType) {
    document.querySelectorAll('.model-mgmt-tab-btn').forEach(btn => {
        btn.classList.remove('active');
    });

    const tabBtn = document.querySelector(`[data-mgmt-tab="${tabType}"]`);
    if (tabBtn) tabBtn.classList.add('active');

    const localTab = document.getElementById('mgmt-local-tab');
    const pullTab = document.getElementById('mgmt-pull-tab');

    if (localTab) localTab.style.display = tabType === 'local' ? 'block' : 'none';
    if (pullTab) pullTab.style.display = tabType === 'pull' ? 'block' : 'none';
}

function setModelToPull(modelName) {
    document.getElementById('pull-model-name').value = modelName;
}

let pullEventSource = null;

function pullModel() {
    const modelName = document.getElementById('pull-model-name').value.trim();

    if (!modelName) {
        alert('Please enter a model name');
        return;
    }

    const pullBtn = document.getElementById('pull-model-btn');
    const progressContainer = document.getElementById('pull-progress-container');
    const progressBar = document.getElementById('pull-progress-bar');
    const statusText = document.getElementById('pull-status-text');
    const percentText = document.getElementById('pull-percent-text');
    const detailsText = document.getElementById('pull-details');

    if (!pullBtn || !progressContainer || !progressBar || !statusText || !percentText || !detailsText) return;

    pullBtn.disabled = true;
    pullBtn.innerHTML = '<i class="fas fa-spinner fa-spin"></i> Pulling...';
    progressContainer.style.display = 'block';
    progressBar.style.width = '0%';
    statusText.textContent = 'Starting pull...';
    percentText.textContent = '0%';
    detailsText.textContent = '';

    if (pullEventSource) {
        pullEventSource.close();
    }

    fetch('/api/models/pull', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name: modelName })
    }).then(response => {
        const reader = response.body.getReader();
        const decoder = new TextDecoder();

        function read() {
            reader.read().then(({ done, value }) => {
                if (done) {
                    finishPull(true);
                    return;
                }

                const text = decoder.decode(value);
                const lines = text.split('\n').filter(l => l.startsWith('data: '));

                lines.forEach(line => {
                    try {
                        const data = JSON.parse(line.substring(6));

                        if (data.status === 'success') {
                            statusText.textContent = 'Complete!';
                            percentText.textContent = '100%';
                            progressBar.style.width = '100%';
                            progressBar.style.background = 'var(--success-color)';
                            detailsText.textContent = data.message || 'Model pulled successfully';
                            finishPull(true);
                            return;
                        }

                        if (data.status === 'error') {
                            statusText.textContent = 'Error';
                            detailsText.textContent = data.error || 'Unknown error';
                            progressBar.style.background = 'var(--danger-color)';
                            finishPull(false);
                            return;
                        }

                        statusText.textContent = data.status || 'Downloading...';
                        if (data.percent !== undefined) {
                            percentText.textContent = `${data.percent}%`;
                            progressBar.style.width = `${data.percent}%`;
                        }

                        // FIXED: Handle case where total is None/null
                        if (data.completed !== undefined && data.total !== undefined && data.total > 0) {
                            const completedMB = (data.completed / (1024 * 1024)).toFixed(1);
                            const totalMB = (data.total / (1024 * 1024)).toFixed(1);
                            detailsText.textContent = `${completedMB} MB / ${totalMB} MB`;
                        } else if (data.completed !== undefined) {
                            // Show only completed bytes if total is None
                            const completedMB = (data.completed / (1024 * 1024)).toFixed(1);
                            detailsText.textContent = `${completedMB} MB downloaded`;
                        }
                    } catch (e) {
                        // Ignore parse errors
                    }
                });

                read();
            }).catch(error => {
                console.error('Stream error:', error);
                finishPull(false);
            });
        }

        read();
    }).catch(error => {
        console.error('Pull error:', error);
        statusText.textContent = 'Error';
        detailsText.textContent = error.message || 'Failed to pull model';
        progressBar.style.background = 'var(--danger-color)';
        finishPull(false);
    });
}

function finishPull(success) {
    const pullBtn = document.getElementById('pull-model-btn');
    if (!pullBtn) return;

    pullBtn.disabled = false;
    pullBtn.innerHTML = '<i class="fas fa-cloud-download-alt"></i> Pull';

    if (success) {
        setTimeout(() => {
            loadModelsList();
            document.getElementById('pull-model-name').value = '';
        }, 1000);
    }
}

function confirmDeleteModel(modelName) {
    const overlay = document.createElement('div');
    overlay.className = 'delete-confirm-overlay';
    overlay.style.cssText = `
        position: fixed;
        top: 0;
        left: 0;
        right: 0;
        bottom: 0;
        background: rgba(0, 0, 0, 0.6);
        display: flex;
        align-items: center;
        justify-content: center;
        z-index: 2000;
    `;

    overlay.innerHTML = `
        <div style="background: var(--bg-card); border-radius: var(--radius); padding: 24px; max-width: 400px; border: 1px solid var(--border-color); box-shadow: 0 20px 60px var(--shadow-color);">
            <h3 style="margin-bottom: 16px; color: var(--text-primary);">
                <i class="fas fa-exclamation-triangle text-danger"></i> Delete Model
            </h3>
            <p style="color: var(--text-secondary); margin-bottom: 20px;">
                Are you sure you want to delete <strong>${modelName}</strong>? This action cannot be undone.
            </p>
            <div style="display: flex; gap: 12px; justify-content: flex-end;">
                <button class="btn btn-secondary" onclick="this.closest('.delete-confirm-overlay').remove()">
                    Cancel
                </button>
                <button class="btn btn-danger" onclick="deleteModel('${modelName}'); this.closest('.delete-confirm-overlay').remove();">
                    <i class="fas fa-trash"></i> Delete
                </button>
            </div>
        </div>
    `;
    document.body.appendChild(overlay);
}

function deleteModel(modelName) {
    addSystemMessage(`Deleting model: ${modelName}...`);

    fetch(`/api/models/delete/${encodeURIComponent(modelName)}`, {
        method: 'DELETE'
    })
        .then(response => response.json())
        .then(data => {
            if (data.status === 'success') {
                addSystemMessage(`Model ${modelName} deleted successfully`);
                loadModelsList();
            } else {
                addErrorMessage(`Failed to delete model: ${data.error || 'Unknown error'}`);
            }
        })
        .catch(error => {
            console.error('Error deleting model:', error);
            addErrorMessage('Failed to delete model');
        });
}

function refreshModelManagement() {
    loadModelsList();
    addSystemMessage('Models refreshed');
}