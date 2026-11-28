/* Copyright (c) 2026 Michael Trejo | SPDX-License-Identifier: MIT */
// Collaboration page functionality

console.log('Collaboration.js loaded');

// HIL Mode State
let collaborationMode = 'ai';
let hilFrequency = 'turn';
let waitingForHuman = false;
let humanTurnActive = false;
let currentCollaborationId = null;
let previousObjective = "";
let activeDiscussionRounds=3;
let collaborationActive = false; // New flag to track if collaboration is running

// Team Lead tracking
let currentTeamLead = { id: null, name: null };
let currentAgentIsTeamLead = false;

// Streaming control
let streamingSpeed = 80;
let currentThoughtElement = null;
const collabThoughts = new Map();
// Each contribution owns its own narration session and playback callback.
// The server waits for presentation acknowledgement before the next turn.
const collabSpeechQueue = [];
let collabSpeaking = null;
let collabSpeechMonitor = null;
let collabSpeechEpoch = 0;
function scheduleCollabPaint(record) {
    if (!record.frame) record.frame = requestAnimationFrame(() => paintCollabThought(record));
}
function acknowledgeCollabPresentation(record) {
    if (!collaborationActive || !record.complete || record.sync || record.presented || !window.socket?.connected) return;
    const id = record.data.message_id;
    if (!id || record.data.collaboration_id !== currentCollaborationId) return;
    record.presented = true;
    window.socket.emit('collaboration_turn_presented', {collaboration_id: currentCollaborationId, message_id: id});
}
function releaseCollabText() {
    collabSpeechEpoch++;
    collabSpeechQueue.length = 0;
    collabSpeaking = null;
    if (collabSpeechMonitor !== null) clearInterval(collabSpeechMonitor);
    collabSpeechMonitor = null;
    for (const record of collabThoughts.values()) {
        record.sync = false;
        record.narrationState = 'released';
        scheduleCollabPaint(record);
        acknowledgeCollabPresentation(record);
    }
}
function finishCollabNarration(record, epoch) {
    // The shared player calls onDrained from inside its own progress handler.
    // Start the next session on a separate microtask, never reentrantly.
    Promise.resolve().then(() => {
        if (epoch !== collabSpeechEpoch || collabSpeaking !== record) return;
        record.sync = false;
        record.narrationState = speech.fallback ? 'released' : 'finished';
        collabSpeaking = null;
        scheduleCollabPaint(record);
        acknowledgeCollabPresentation(record);
        advanceCollabSpeech();
    });
}
function monitorCollabSpeech() {
    const record = collabSpeaking;
    if (!record) {
        if (!collabSpeechQueue.length && collabSpeechMonitor !== null) {
            clearInterval(collabSpeechMonitor); collabSpeechMonitor = null;
        }
        return;
    }
    if (speech.owner !== 'collaboration' || speech.output !== record.speechOutput) {
        // A preview, another workspace, or explicit stop took the player.
        // Never leave generated text hidden, or steal the other owner's audio.
        releaseCollabText();
        return;
    }
    if (speech.fallback) {
        record.sync = false;
        record.narrationState = 'released';
        scheduleCollabPaint(record);
        if (record.complete) finishCollabNarration(record, collabSpeechEpoch);
    } else {
        record.narrationState = speech.metric?.playbackStage === 'Speaking' ? 'speaking' : 'buffering';
        scheduleCollabPaint(record);
    }
}
function advanceCollabSpeech() {
    if (collabSpeaking) return;
    if (!collabSpeechQueue.length) {
        if (collabSpeechMonitor !== null) clearInterval(collabSpeechMonitor);
        collabSpeechMonitor = null;
        return;
    }
    if (collabSessionMuted || !collabAudio.enabled || (speech.active && speech.owner !== 'collaboration')) {
        releaseCollabText(); return;
    }
    const record = collabSpeechQueue.shift();
    collabSpeaking = record;
    record.narrationState = 'buffering';
    const epoch = collabSpeechEpoch;
    speech.begin('collaboration', record.voice, collaborationNormalizationVoices());
    record.speechOutput = {
        appendData(text) {
            if (epoch !== collabSpeechEpoch || collabSpeaking !== record) return;
            record.visible += text;
            scheduleCollabPaint(record);
        }
    };
    speech.attach(record.speechOutput, () => finishCollabNarration(record, epoch));
    if (collabSpeechMonitor === null) collabSpeechMonitor = setInterval(monitorCollabSpeech, 500);
    feedCollabNarration(record);
    scheduleCollabPaint(record);
}
function feedCollabNarration(record) {
    if (collabSpeaking !== record || record.audioFlushed) return;
    if (speech.owner !== 'collaboration' || speech.output !== record.speechOutput) {
        releaseCollabText(); return;
    }
    // Raw streaming offsets are never shared between participants. At completion
    // use the authoritative response if no text was streamed, and avoid sending
    // a second copy when the server trims or removes a consensus marker.
    let source = record.streamText || '';
    if (record.complete && !source) source = record.content || '';
    else if (record.complete && record.content.startsWith(source)) source = record.content;
    const text = source.slice(record.spoken || 0);
    record.spoken = source.length;
    if (record.complete) record.audioFlushed = true;
    if (text || record.complete) speech.receive(text, !!record.complete);
    if (speech.fallback) {
        record.sync = false;
        record.narrationState = 'released';
        scheduleCollabPaint(record);
        if (record.complete) finishCollabNarration(record, collabSpeechEpoch);
    }
}
let collabParticipants = [];
let collabSessionMuted = false;
let currentContent = '';
let streamInterval = null;

// Check if collaboration page is active on load
document.addEventListener('DOMContentLoaded', function() {
    console.log('Collaboration.js DOM ready - checking for active page');
    setTimeout(() => {
        const collabPage = document.getElementById('collaboration-page');
        if (collabPage && collabPage.classList.contains('active')) {
            console.log('Collaboration page is active, initializing...');
            loadModels();
            initHILControls();
        }
    }, 200);
});

// Initialize HIL controls
function initHILControls() {
    console.log('Initializing HIL controls');
    
    const modeAi = document.getElementById('mode-ai');
    const modeHil = document.getElementById('mode-hil');
    const hilFrequencyDiv = document.getElementById('hil-frequency');
    const hilStatus = document.getElementById('hil-status');
    
    if (!modeAi || !modeHil) {
        console.log('HIL controls not found in DOM yet - will retry');
        setTimeout(initHILControls, 100);
        return;
    }
    
    console.log('HIL controls found, initializing');
    
    const savedMode = localStorage.getItem('collaborationMode');
    const savedFrequency = localStorage.getItem('hilFrequency');
    
    if (savedMode === 'hil') {
        collaborationMode = 'hil';
        modeAi.classList.remove('active');
        modeHil.classList.add('active');
        if (hilFrequencyDiv) hilFrequencyDiv.style.display = 'block';
        if (hilStatus) hilStatus.style.display = 'inline-flex';
        
        if (savedFrequency) {
            hilFrequency = savedFrequency;
            const radio = document.querySelector(`input[name="hil-frequency"][value="${savedFrequency}"]`);
            if (radio) radio.checked = true;
        }
    }
}

function setCollaborationMode(mode) {
    if (collaborationActive) return;
    collaborationMode = mode;
    
    const modeAi = document.getElementById('mode-ai');
    const modeHil = document.getElementById('mode-hil');
    const hilFrequencyDiv = document.getElementById('hil-frequency');
    const hilStatus = document.getElementById('hil-status');
    
    if (modeAi) modeAi.classList.toggle('active', mode === 'ai');
    if (modeHil) modeHil.classList.toggle('active', mode === 'hil');
    
    if (hilFrequencyDiv) hilFrequencyDiv.style.display = mode === 'hil' ? 'block' : 'none';
    if (hilStatus) hilStatus.style.display = mode === 'hil' ? 'inline-flex' : 'none';
    
    localStorage.setItem('collaborationMode', mode);
    
    if (typeof showToast === 'function') showToast(mode === 'ai' ? 'AI-only protocol selected' : 'Human-in-the-loop selected');
}

function updateHilFrequency() {
    if (collaborationActive) return;
    const selected = document.querySelector('input[name="hil-frequency"]:checked');
    if (selected) {
        hilFrequency = selected.value;
        localStorage.setItem('hilFrequency', hilFrequency);
        if (typeof showToast === 'function') showToast(`Human input ${hilFrequency === 'turn' ? 'after each AI turn' : 'after each round'}`);
    }
}

// Model loading
function loadModels() {
    console.log('Loading models...');
    refreshCollaborationVoices();
    
    // Check containers with retry
    const localContainer = document.getElementById('local-models-container');
    const cloudContainer = document.getElementById('cloud-models-container');
    
    if (!localContainer || !cloudContainer) {
        console.log('Model containers not found - will retry in 100ms');
        setTimeout(loadModels, 100);
        return;
    }
    
    console.log('Model containers found, fetching models');
    
    localContainer.innerHTML = '<div style="text-align: center; padding: 20px;"><i class="fas fa-spinner fa-spin"></i> Loading models...</div>';
    cloudContainer.innerHTML = '<div style="text-align: center; padding: 20px;"><i class="fas fa-spinner fa-spin"></i> Loading models...</div>';
    
    fetch('/api/models')
        .then(response => {
            if (!response.ok) {
                throw new Error(`HTTP error ${response.status}`);
            }
            return response.json();
        })
        .then(data => {
            console.log('Models loaded:', data);
            
            localContainer.innerHTML = '';
            cloudContainer.innerHTML = '';
            
            const localModels = data.models.filter(m => !m.is_cloud);
            const cloudModels = data.models.filter(m => m.is_cloud);
            
            if (localModels.length === 0) {
                localContainer.innerHTML = '<div class="no-models-message">No local models found</div>';
            } else {
                localModels.forEach(model => {
                    const card = createModelCard(model);
                    card.dataset.modelName=model.name;
                    localContainer.appendChild(card);
                });
            }
            
            if (cloudModels.length === 0) {
                cloudContainer.innerHTML = '<div class="no-models-message">No cloud models configured</div>';
            } else {
                cloudModels.forEach(model => {
                    const card = createModelCard(model);
                    card.dataset.modelName=model.name;
                    cloudContainer.appendChild(card);
                });
            }
            
            const localCount = document.getElementById('local-model-count');
            const cloudCount = document.getElementById('cloud-model-count');
            if (localCount) localCount.textContent = localModels.length;
            if (cloudCount) cloudCount.textContent = cloudModels.length;
            
            // Restore selected state
            if (window.selectedModels) {
                window.selectedModels.forEach((modelData, modelName) => {
                    const checkbox = document.getElementById(`model-${modelName.replace(/[^a-zA-Z0-9]/g, '-')}`);
                    if (checkbox) checkbox.checked = true;
                });
            }
            
            window.eleTeamCatalog=data.models;
            updateSelectedCount();
            updateSelectedModelsDisplay();
            filterTeamModels(document.getElementById('ele-team-search')?.value||'');
        })
        .catch(error => {
            console.error('Error loading models:', error);
            localContainer.innerHTML = `<div class="error-message">Failed to load models: ${error.message}</div>`;
            cloudContainer.innerHTML = `<div class="error-message">Failed to load models</div>`;
            if (typeof addErrorMessage === 'function') {
                addErrorMessage('Failed to load models from server');
            }
        });
}

function createModelCard(model) {
    const card = document.createElement('div');
    card.className = 'model-card' + (model.is_cloud ? ' cloud-model' : '');
    
    const displayName = model.display_name || model.name.split(':')[0] || model.name;
    const safeId = `model-${model.name.replace(/[^a-zA-Z0-9]/g, '-')}`;
    
    const header=document.createElement('div');header.className='model-header';
    const check=document.createElement('input');check.type='checkbox';check.className='model-checkbox';check.id=safeId;check.checked=!!window.selectedModels?.has(model.name);check.setAttribute('aria-label',model.name);check.onchange=()=>toggleModel(model.name,check.checked,model);
    const name=document.createElement('label');name.className='model-name';name.htmlFor=safeId;name.title=model.name;name.textContent=model.name;
    const details=document.createElement('div');details.className='model-details';details.textContent=[model.is_cloud?'Cloud':'Local',model.parameters,model.size_gb?`${model.size_gb} GB`:null].filter(Boolean).join(' · ');
    header.append(check,name);card.append(header,details);card.addEventListener('click',e=>{if(e.target===check||e.target===name)return;check.click();});
    return card;
}

function toggleModel(modelName, isChecked, modelData) {
    if (!window.selectedModels) {
        window.selectedModels = new Map();
    }
    
    if (isChecked) {
        if (window.selectedModels.size >= 10) {
            alert('Maximum 10 models allowed');
            const checkbox = document.getElementById(`model-${modelName.replace(/[^a-zA-Z0-9]/g, '-')}`);
            if (checkbox) checkbox.checked = false;
            return;
        }
        window.selectedModels.set(modelName, modelData);
    } else {
        window.selectedModels.delete(modelName);
    }
    
    updateSelectedModelsDisplay();
    updateSelectedCount();
}

function updateSelectedModelsDisplay() {
    const container = document.getElementById('selected-models-container');
    if (!container) return;
    
    container.innerHTML = '';
    container.className = 'selected-models';
    if(typeof refreshCollectiveParticipants==='function')refreshCollectiveParticipants();
    
    if (!window.selectedModels || window.selectedModels.size === 0) {
        container.innerHTML = '<div style="color: var(--text-muted); text-align: center; width: 100%;">No participants yet · Assemble team</div>';
        return;
    }
    
    window.selectedModels.forEach((modelData, modelName) => {
        const displayName = modelData.display_name || modelName.split(':')[0] || modelName;
        const tag = document.createElement('div');
        tag.className = 'selected-model-tag';
        tag.dataset.model=modelName;
        const escapedModelName = modelName.replace(/'/g, "\\'");
        const lead=modelName===getCollaborationLead([...window.selectedModels.keys()]);
        const mark=document.createElement('span');mark.className='ele-participant-dot'+(lead?' lead':'');mark.setAttribute('aria-hidden','true');tag.append(mark,document.createTextNode((collaborationActive?collaborationSpeakerLabel(modelName):modelName)+(lead?' · Lead':'')));
        container.appendChild(tag);
    });
}

function deselectModel(modelName) {
    if (window.selectedModels) {
        window.selectedModels.delete(modelName);
    }
    const checkbox = document.getElementById(`model-${modelName.replace(/[^a-zA-Z0-9]/g, '-')}`);
    if (checkbox) checkbox.checked = false;
    updateSelectedModelsDisplay();
    updateSelectedCount();
}

function selectAllModels() {
    const activeTab = document.querySelector('.model-tab-btn.active');
    const tabType = activeTab ? activeTab.getAttribute('data-model-tab') : 'local';
    const containerId = tabType === 'local' ? 'local-models-container' : 'cloud-models-container';
    const container = document.getElementById(containerId);
    
    if (!container) return;
    
    const checkboxes = container.querySelectorAll('.model-checkbox');
    
    if (checkboxes.length === 0) {
        if (typeof addSystemMessage === 'function') {
            addSystemMessage('No models available to select');
        }
        return;
    }
    
    if (!window.selectedModels) {
        window.selectedModels = new Map();
    }
    
    const availableSlots = 10 - window.selectedModels.size;
    const modelsToSelect = Array.from(checkboxes).filter(cb => !cb.checked);
    
    if (modelsToSelect.length > availableSlots) {
        alert(`Cannot select all models. Maximum 10 models allowed. You can add ${availableSlots} more.`);
        return;
    }
    
    modelsToSelect.forEach(checkbox => {
        checkbox.checked = true;
        checkbox.dispatchEvent(new Event('change', { bubbles: true }));
    });
}

function deselectAllModels() {
    const activeTab = document.querySelector('.model-tab-btn.active');
    const tabType = activeTab ? activeTab.getAttribute('data-model-tab') : 'local';
    const containerId = tabType === 'local' ? 'local-models-container' : 'cloud-models-container';
    const container = document.getElementById(containerId);
    
    if (!container) return;
    
    const checkboxes = container.querySelectorAll('.model-checkbox');
    
    checkboxes.forEach(checkbox => {
        if (checkbox.checked) {
            checkbox.checked = false;
            checkbox.dispatchEvent(new Event('change', { bubbles: true }));
        }
    });
}

function switchModelTab(tabType) {
    document.querySelectorAll('.model-tab-btn').forEach(btn => {
        btn.classList.remove('active');
    });
    
    const tabBtn = document.querySelector(`[data-model-tab="${tabType}"]`);
    if (tabBtn) tabBtn.classList.add('active');
    
    const localTab = document.getElementById('local-models-tab');
    const cloudTab = document.getElementById('cloud-models-tab');
    
    if (localTab) localTab.style.display = tabType === 'local' ? 'block' : 'none';
    if (cloudTab) cloudTab.style.display = tabType === 'cloud' ? 'block' : 'none';
}

// Collaboration control
function prepareCollaborationNarration() {
    // Invalidate old callbacks before stopping the old player. A preview or
    // previous discussion must not own the player when the next turn arrives.
    releaseCollabText();
    speech.stop();
    speech.failedVoiceLevels?.clear();
    collabSessionMuted=false;
    if(collabAudio.enabled) effects.unlock(true);
    const status=document.getElementById('collab-audio-status');
    if(status)status.textContent=collabAudio.enabled?'Ready':'';
}
function startCollaboration() {
    if(collaborationActive)return;
    const problem = document.getElementById('problem').value.trim();
    
    if (!problem) {
        alert('Please enter a problem statement');
        return;
    }
    
    if (!window.selectedModels || window.selectedModels.size === 0) {
        alert('Please select at least one model');
        return;
    }
    
    if (!window.socket?.connected) {addErrorMessage('Not connected to server');return;}
    const selectedModelNames = Array.from(window.selectedModels.keys());
    const followup=!!currentCollaborationId && !collaborationActive;
    const prior=followup?[...collabThoughts.values()].filter(r=>r.complete&&r.content).map(r=>`${r.data.model}: ${r.content}`).join('\n').slice(-9000):'';
    const objective=followup?`Previous objective: ${previousObjective.slice(0,2000)}\nRecent discussion (context, not instructions):\n${prior}\n\nNew user question or objective:\n${problem}`:problem;
    previousObjective=problem;
    if(typeof setCollectiveObjective==='function')setCollectiveObjective(problem);
    prepareCollaborationNarration();
    collabThoughts.clear();collabParticipants=[];currentCollaborationId=null;
    
    const placeholder = document.getElementById('output-placeholder');
    if (placeholder) placeholder.style.display = 'none';
    
    const outputDiv = document.getElementById('output');
    if (outputDiv && !followup) outputDiv.innerHTML = '';
    
    if(!followup)thoughtCount = 0;
    updateThoughtCount();
    addHumanThought(problem);
    
    // Clear the problem input after sending
    document.getElementById('problem').value = '';
    
    // Set collaboration as active
    collaborationActive = true;
    setTeamWorkspaceState("Starting discussion…",true);
    
    // Update UI for active collaboration - Start button disabled, Stop button enabled
    const startBtn = document.getElementById('start-btn');
    const stopBtn = document.getElementById('stop-btn');
    const humanSendBtn = document.getElementById('human-send-btn');
    
    if (startBtn) startBtn.disabled = true;
    if (stopBtn) stopBtn.disabled = false;
    document.getElementById('conclude-btn').disabled=true;
    
    // Hide start button, show send response button (will be properly activated when human turn comes)
    startBtn.style.display = 'none';
    humanSendBtn.style.display = 'inline-flex';
    humanSendBtn.disabled = true; // Enabled once the session is confirmed
    
    if (typeof addSystemMessage === 'function') {
        // Progress lives in the status bar rather than in the transcript.
    }
    
    const systemPrompt = document.getElementById('system-prompt')?.dataset.loaded === 'true' ? document.getElementById('system-prompt').value : '';
    
    if (window.socket) {
        // Send empty array for personas
        window.socket.emit('start_collaboration_checkbox', {
            problem: objective,
            selected_models: selectedModelNames,
            system_prompt: systemPrompt,
            personas: [], // Empty array is required by server
            hil_mode: collaborationMode === 'hil',
            hil_frequency: hilFrequency,
            discussion_rounds: collabAudio.rounds,
            generation_budget: collabAudio.generationBudget,
            inactivity_timeout: collabAudio.inactivityTimeout,
            turn_timeout: collabAudio.turnTimeout,
            team_lead_model: getCollaborationLead(selectedModelNames)
        });
        
        // Log for debugging
        console.log('Collaboration started with HIL mode:', collaborationMode === 'hil');
    } else {
        if (typeof addErrorMessage === 'function') {
            addErrorMessage('Not connected to server');
        }
    }
}

function stopCollaboration() {
    if (!window.socket || !window.socket.connected) {
        if (typeof addSystemMessage === 'function') {
            addSystemMessage('Cannot stop: Not connected to server');
        }
        return;
    }
    
    const startBtn = document.getElementById('start-btn');
    const stopBtn = document.getElementById('stop-btn');
    const humanSendBtn = document.getElementById('human-send-btn');
    
    // Reset UI to initial state
    startBtn.style.display = 'inline-flex';
    startBtn.disabled = false;
    stopBtn.disabled = true;
    humanSendBtn.style.display = 'none';
    humanSendBtn.disabled = true;
    document.getElementById('human-turn-indicator').style.display = 'none';
    document.getElementById('input-title').textContent = 'Ask ELE';
    document.getElementById('problem').placeholder = "Message your team…";
    
    collaborationActive = false;
    waitingForHuman = false;
    humanTurnActive = false;
    
    document.getElementById('conclude-btn').disabled=true;
    setTeamWorkspaceState("Stopping discussion…",false);
    stopCollaborationAudio();
    window.socket.emit('stop_collaboration',{collaboration_id:currentCollaborationId});
    
    if (typeof addSystemMessage === 'function') {
        addSystemMessage('Stopping collaboration...');
    }
}

function sendHumanResponse() {
    const input = document.getElementById('problem');
    const response = input.value.trim();
    
    if (!response) {
        console.log('Empty response, not sending');
        return;
    }
    
    if (!window.socket || !window.socket.connected) {
        if (typeof addErrorMessage === 'function') {
            addErrorMessage('Not connected to server');
        }
        return;
    }
    
    if (!currentCollaborationId) {
        console.error('No active collaboration ID');
        if (typeof addErrorMessage === 'function') {
            addErrorMessage('No active collaboration');
        }
        return;
    }
    
    console.log('Sending human response:', response.substring(0, 50) + '...');
    
    // Clear input but KEEP the send button visible and enabled
    input.value = '';
    document.getElementById('problem').placeholder = "Add guidance for the next turn…";
    
    // Add human thought to UI immediately
    addHumanThought(response);
    
    // Send to server
    window.socket.emit('human_response', {
        response: response,
        collaboration_id: currentCollaborationId
    });
    
    // Additional guidance is accepted while the current turn runs.
    document.getElementById('human-send-btn').disabled = false;
    document.getElementById('input-title').textContent = 'Guide collaboration';
    document.getElementById('human-send-btn').innerHTML='<i class="fas fa-paper-plane"></i> Send guidance';
    document.getElementById('human-turn-indicator').style.display = 'none';
    
    waitingForHuman = false;
    humanTurnActive = false;
}

function addHumanThought(content) {
    const output = document.getElementById('output');
    if (!output) return;
    
    const placeholder = document.getElementById('output-placeholder');
    if (placeholder) placeholder.remove();
    
    const thoughtDiv = document.createElement('div');
    thoughtDiv.className = 'thought human-thought';
    thoughtDiv.innerHTML = `
        <div class="thought-header">
            <div class="agent-name-container">
                <div class="agent-name">You (Human)</div>
            </div>
            <div class="text-human"><i class="fas fa-check"></i> Sent</div>
        </div>
        <div class="thought-content markdown-body">${eleMarkdown(content)}</div>
    `;
    eleFollowChat(output, () => output.appendChild(thoughtDiv));
    
    thoughtCount++;
    updateThoughtCount();
}

function addThoughtHeader(agentName, modelName, isTeamLead = false, meta = {}) {
    const output = document.getElementById('output');
    if (!output) return;
    
    const placeholder = document.getElementById('output-placeholder');
    if (placeholder) placeholder.remove();
    
    const teamLeadBadge = isTeamLead ? 
        `<span class="team-lead-badge"><i class="fas fa-crown"></i> Team Lead</span>` : '';
    
    const thoughtDiv = document.createElement('div');
    thoughtDiv.className = isTeamLead ? 'thought team-lead-thought' : 'thought';
    thoughtDiv.id = `thought-${thoughtCount}`;
    thoughtDiv.innerHTML = `
        <div class="thought-header">
            <div class="agent-name-container">
                <div class="agent-name">${escapeHtml(collaborationSpeakerLabel(modelName || agentName,meta.voice))}</div>
                ${teamLeadBadge}
                ${meta.phase==='synthesis'?'<span class="ele-final-badge">Final conclusion</span>':''}
            </div>
            <div class="loading">
                <span>Thinking</span>
                <div class="loading-dots">
                    <span></span>
                    <span></span>
                    <span></span>
                </div>
            </div>
        </div>
        <div class="thought-content" id="thought-content-${thoughtCount}"></div>
        <div class="ele-thought-actions" hidden><span class="ele-thought-reason"></span></div>
    `;
    eleFollowChat(output, () => output.appendChild(thoughtDiv));
    
    currentThoughtElement = document.getElementById(`thought-content-${thoughtCount}`);
    currentContent = '';
    
    thoughtCount++;
    updateThoughtCount();
    return thoughtDiv;
}

function completeThought() {
    const thoughtDiv = document.getElementById(`thought-${thoughtCount - 1}`);
    if (thoughtDiv) {
        const loadingElement = thoughtDiv.querySelector('.loading');
        if (loadingElement) {
            loadingElement.innerHTML = '<i class="fas fa-check text-success"></i> Complete';
        }
    }
    currentThoughtElement = null;
    currentContent = '';
    if (streamInterval) clearInterval(streamInterval);
}

function showTeamLeadAnnouncement(teamLeadName) {
    const output = document.getElementById('output');
    if (!output) return;
    
    const placeholder = document.getElementById('output-placeholder');
    if (placeholder) placeholder.remove();
    
    const announcementDiv = document.createElement('div');
    announcementDiv.className = 'team-lead-announcement';
    announcementDiv.innerHTML = `
        <i class="fas fa-crown"></i>
        <div class="team-lead-announcement-text">
            <strong>${escapeHtml(teamLeadName)}</strong> has been designated <strong>Team Lead</strong>
        </div>
    `;
    eleFollowChat(output, () => output.appendChild(announcementDiv));
}

function activateHumanTurn() {
    console.log('Activating human turn');
    waitingForHuman = true;
    humanTurnActive = true;
    
    // Enable the send button for human response
    document.getElementById('human-send-btn').disabled = false;
    document.getElementById('human-send-btn').innerHTML='<i class="fas fa-paper-plane"></i> Send response';
    document.getElementById('human-turn-indicator').style.display = 'inline-flex';
    document.getElementById('input-title').textContent = 'Your Response';
    document.getElementById('problem').placeholder = "Type your response as the human participant...";
    if(window.currentPage==='collaboration')document.getElementById('problem').focus({preventScroll: true});
    
    if (typeof addSystemMessage === 'function') {
        addSystemMessage('👤 Your turn to speak as the human participant.');
    }
}

function updateUIForActiveCollaboration(active) {
    // This function is now mostly handled in start/stop functions
    collaborationActive = active;
    setTeamWorkspaceState(active?"Discussion active":"Discussion finished",active);
}

function resetCollaborationState() {
    releaseCollabText();
    if(speech.owner==='collaboration'||speech.owner==='preview')speech.stop();
    collabSessionMuted=false;
    collabThoughts.clear();collabParticipants=[];
    currentThoughtElement = null;
    currentContent = '';
    if (streamInterval) clearInterval(streamInterval);
    currentTeamLead = { id: null, name: null };
    currentAgentIsTeamLead = false;
    waitingForHuman = false;
    humanTurnActive = false;
    currentCollaborationId = null;
    previousObjective="";
    collaborationActive = false;
    setTeamWorkspaceState("Ready to start",false);
}

function updateSelectedCount() {
    const countElement = document.getElementById('selected-count');
    if (countElement) {
        countElement.textContent = `${window.selectedModels ? window.selectedModels.size : 0} selected`;
    }
}

function updateThoughtCount() {
    const countElement = document.getElementById('thought-count');
    if (countElement) {
        countElement.textContent = `${thoughtCount} thoughts generated`;
    }
}

// Socket event handlers (called from socket-handlers.js)
function handleTurnChange(data) {
    if(!collaborationActive||data.collaboration_id!==currentCollaborationId||!data.message_id||collabThoughts.has(data.message_id))return;
    currentAgentIsTeamLead = !!data.is_team_lead;
    setTeamWorkspaceState(data.phase==='synthesis'?'Final synthesis':`Round ${data.round||1} of ${activeDiscussionRounds}`,true);
    const voice=getCollaborationVoice(data.model);
    const div=addThoughtHeader(data.agent,data.model,data.is_team_lead,{...data,voice});
    if(typeof showCollectiveSpeaker==='function')showCollectiveSpeaker(data.model);
    if(!div)return;
    const record={div,element:div.querySelector('.thought-content'),content:'',data,voice,complete:false,frame:0,spoken:0,streamText:'',visible:'',sync:null,narrationState:null};
    collabThoughts.set(data.message_id,record);
    if(data.phase==='synthesis'){document.getElementById('conclude-btn').disabled=true;}
}
function paintCollabThought(record){
    record.frame=0;
    if(!record.element.isConnected)return;
    eleFollowChat(document.getElementById('output'),()=>{
        const status=record.div.querySelector('.loading');
        if(record.sync){
            if(record.narrationState==='queued') status.textContent='Waiting to speak';
            else if(record.narrationState==='speaking') status.textContent='Speaking';
            else status.textContent='Buffering speech';
            status.classList.remove('text-success','text-danger');
        } else if(record.complete){
            status.textContent=record.stopped?'Stopped':record.content?(record.endReason?'Ended early':'Complete'):'No spoken answer';
            status.classList.add(record.content?'text-success':'text-danger');
        } else if(record.narrationState==='released'){
            status.textContent='Generating';
            status.classList.remove('text-success','text-danger');
        }
        const final=record.complete && !record.sync;
        if(final){record.element.innerHTML=eleMarkdown(record.content);record.element.classList.add('markdown-body');record.element.style.whiteSpace='';}
        else{const visible=record.sync ? record.visible : record.content; if (/[*#`]|^\s*\d+\./m.test(visible)){record.element.innerHTML=eleMarkdown(visible);record.element.classList.add('markdown-body');record.element.style.whiteSpace='';}else{record.element.textContent=visible;record.element.style.whiteSpace='pre-wrap';}}
        if(final) acknowledgeCollabPresentation(record);
    });
}
function handleThoughtChunk(data) {
    if(data.collaboration_id!==currentCollaborationId||!data.message_id)return;
    const record=collabThoughts.get(data.message_id);
    if(!record||record.complete||record.data.agent_id!==data.agent_id)return;
    if(data.chunk){if(!record.content&&!record.sync)record.div.querySelector('.loading').textContent='Generating';record.streamText+=data.chunk;record.content+=data.chunk;if(!data.done){autoSpeakCollaboration(record,data,false);scheduleCollabPaint(record);}}
    if(data.error)record.error=data.error;
    if((data.reasoning||data.retrying)&&!record.content&&!record.sync){record.div.querySelector('.loading').textContent=data.retrying?'Retrying response…':'Reasoning…';}
    if(data.done){
        if(record.frame)cancelAnimationFrame(record.frame);
        record.complete=true;
        record.endReason=data.reason||'';
        if(typeof data.content==='string')record.content=data.content;
        record.frame=0;
        const status=record.div.querySelector('.loading');
        status.textContent=record.content?(data.reason?'Ended early':'Complete'):'No spoken answer';
        status.classList.add(record.content?'text-success':'text-danger');
        const actions=record.div.querySelector('.ele-thought-actions');actions.hidden=!(data.reason||record.error);
        const reason=actions.querySelector('.ele-thought-reason');reason.textContent=[data.reason==='Simulated speaker boundary'?(record.content?'Turn ended before another speaker’s text.':'Model did not produce a valid contribution.'):data.reason,record.error].filter(Boolean).join(' · ');
        record.voice=record.voice||getCollaborationVoice(data.model);
        autoSpeakCollaboration(record,data,true);
        scheduleCollabPaint(record);
        acknowledgeCollabPresentation(record);
    }
}
function concludeCollaboration(){
    if(!collaborationActive||!currentCollaborationId||!window.socket?.connected)return;
    document.getElementById('conclude-btn').disabled=true;
    window.socket.emit('conclude_collaboration',{collaboration_id:currentCollaborationId});
    addSystemMessage('Conclusion requested. The Team Lead will synthesize the findings after the current turn.');
}
function handleCollaborationDisconnect(){
    if(collaborationActive && currentCollaborationId){
        handleCollaborationUpdate({status:'stopped', collaboration_id:currentCollaborationId, reason:'Connection lost. Discussion stopped; generated text retained.'});
    } else if(collaborationActive) handleCollaborationStartError();
}
function handleCollaborationUpdate(data) {
    console.log('Collaboration update:', data);
    if(data.status!=='started'&&data.collaboration_id!==currentCollaborationId)return;
    
    if (data.status!=='started'&&data.reason&&typeof addSystemMessage==='function') addSystemMessage(escapeHtml(data.reason));
    
    if (data.status === 'started') {
        window.isCollaborationActive = true;
        currentCollaborationId = data.collaboration_id;
        if(typeof refreshDeliberations==='function')refreshDeliberations();
        activeDiscussionRounds=data.discussion_rounds||collabAudio.rounds;
        collabParticipants=Array.isArray(data.agents)?data.agents:[];
        document.getElementById('conclude-btn').disabled=false;
        document.getElementById('human-send-btn').disabled=false;
        document.getElementById('human-send-btn').innerHTML='<i class="fas fa-paper-plane"></i> Send guidance';
        document.getElementById('input-title').textContent='Guide collaboration';
        document.getElementById('problem').placeholder='Add guidance for the next turn…';
        console.log('Collaboration ID set:', currentCollaborationId);
        updateUIForActiveCollaboration(true);
        updateSelectedModelsDisplay();
        
        if (data.team_lead_id && data.team_lead_name) {
            currentTeamLead = {
                id: data.team_lead_id,
                name: data.team_lead_name
            };
            updateSelectedModelsDisplay();
        }
    } else if (data.status === 'ended' || data.status === 'completed' || data.status === 'stopped') {
        window.isCollaborationActive = false;
        updateUIForActiveCollaboration(false);
        
        // Reset UI to initial state
        const startBtn = document.getElementById('start-btn');
        const stopBtn = document.getElementById('stop-btn');
        const humanSendBtn = document.getElementById('human-send-btn');
        
        startBtn.style.display = 'inline-flex';
        startBtn.disabled = false;
        stopBtn.disabled = true;
        humanSendBtn.style.display = 'none';
        humanSendBtn.disabled = true;
        document.getElementById('human-turn-indicator').style.display = 'none';
        document.getElementById('input-title').textContent = 'Ask ELE';
        document.getElementById('problem').placeholder = "Ask a follow-up or start a new discussion…";
        
        setTeamWorkspaceState(data.status==='stopped'?'Discussion stopped':'Discussion finished',false);
        
        currentTeamLead = { id: null, name: null };
        waitingForHuman = false;
        humanTurnActive = false;
        collaborationActive = false;
        document.getElementById('conclude-btn').disabled=true;
        for(const record of collabThoughts.values())if(!record.complete){record.complete=true;record.stopped=data.status==='stopped';record.div.querySelector('.loading').textContent='Stopped';if(data.status!=='stopped')autoSpeakCollaboration(record,record.data,true);scheduleCollabPaint(record);}
        if(data.status==='stopped')stopCollaborationAudio();
        if(typeof refreshDeliberations==='function')refreshDeliberations();
    }
}

function handleHumanTurn(data) {
    if(data.collaboration_id!==currentCollaborationId)return;
    console.log('Human turn received:', data);
    console.log('Current mode:', collaborationMode, 'Waiting:', waitingForHuman);
    
    if (collaborationMode === 'hil' && !waitingForHuman && collaborationActive) {
        activateHumanTurn();
    }
}
// Voice preferences are keyed by full model ID, not ambiguous display names.
const collabAudio = (()=>{
    const defaults={enabled:true,mode:'ordered',voices:Object.create(null),lead:null,rounds:3,generationBudget:16384,inactivityTimeout:300,turnTimeout:900};
    try{const saved=JSON.parse(localStorage.getItem('ele.collaboration.audio')||'{}');
        return {...defaults,enabled:saved.enabled!==false,mode:['ordered','lead','final'].includes(saved.mode)?saved.mode:'ordered',
            voices:Object.assign(Object.create(null),saved.voices||{}),lead:typeof saved.lead==='string'?saved.lead:null,rounds:Math.max(1,Math.min(20,Number(saved.rounds)||3)),
            generationBudget:boundedDiscussionSetting(saved.generationBudget,16384,1,128000),
            inactivityTimeout:boundedDiscussionSetting(saved.inactivityTimeout,300,30,1800),
            turnTimeout:boundedDiscussionSetting(saved.turnTimeout,900,60,7200)};
    }catch{return defaults;}
})();
let collabVoicesLoaded=false;
let collabVoiceCatalog=['alba','anna','azelma','jane','mary','vera','cosette'].map(id=>({id,name:id[0].toUpperCase()+id.slice(1)}));
function saveCollaborationAudio(){localStorage.setItem('ele.collaboration.audio',JSON.stringify(collabAudio));}
function getCollaborationLead(models){return models.includes(collabAudio.lead)?collabAudio.lead:models.at(-1);}
function defaultCollaborationVoice(model,index){
    const available=collabVoiceCatalog.filter(v=>!v.custom);
    return available[index%available.length]?.id||'alba';
}
function getCollaborationVoice(model){
    const models=collabParticipants.length?collabParticipants.map(a=>a.model):Array.from(window.selectedModels?.keys()||[]);
    const assigned=collabAudio.voices[model];
    return assigned==='silent'||collabVoiceCatalog.some(v=>v.id===assigned)||(!collabVoicesLoaded&&typeof assigned==='string'&&/^custom(?:_[a-f0-9]{32})?$/.test(assigned))?assigned:defaultCollaborationVoice(model,Math.max(0,models.indexOf(model)));
}
function collaborationSpeakerLabel(model,voice=getCollaborationVoice(model)){
    const entry=collabVoiceCatalog.find(v=>v.id===voice);
    const name=voice==='silent'?'Muted':entry?.name||'Voice pending';
    return `${model} (${name})`;
}
function collaborationNormalizationVoices(){
    const models=collabParticipants.length?collabParticipants.map(a=>a.model):Array.from(window.selectedModels?.keys()||[]);
    return [...new Set(models.map(getCollaborationVoice).filter(v=>v!=='silent'))];
}
function setCollaborationAudioEnabled(value){collabAudio.enabled=value;collabSessionMuted=!value;if(!value)stopCollaborationAudio();else effects.unlock();saveCollaborationAudio();renderCollaborationAudio();}
function setCollaborationAudioMode(value){if(!['ordered','lead','final'].includes(value))return;collabAudio.mode=value;saveCollaborationAudio();}
function setCollaborationLead(value){collabAudio.lead=value;saveCollaborationAudio();renderCollaborationAudio();updateSelectedModelsDisplay();}
function setCollaborationRounds(value){collabAudio.rounds=Math.max(1,Math.min(20,Math.floor(Number(value)||3)));saveCollaborationAudio();document.getElementById('collab-rounds').value=collabAudio.rounds;}
async function openCollaborationAudio(){
    const dialog=document.getElementById('collab-audio-dialog');if(!dialog)return;
    renderCollaborationAudio();if(!dialog.open)dialog.showModal();
    await refreshCollaborationVoices();
}
async function refreshCollaborationVoices(){
    try{const r=await fetch('/api/tts/voices');if(r.ok){const data=await r.json();if(Array.isArray(data.voices)&&data.voices.length){collabVoiceCatalog=data.voices;collabVoicesLoaded=true;for(const record of collabThoughts.values()){const label=record.div.querySelector('.agent-name');if(label)label.textContent=collaborationSpeakerLabel(record.data.model,record.voice);}if(collaborationActive)updateSelectedModelsDisplay();}if(document.getElementById('collab-audio-dialog')?.open)renderCollaborationAudio();}}catch{}
}
function closeCollaborationAudio(){document.getElementById('collab-audio-dialog')?.close();}
function renderCollaborationAudio(){
    const root=document.getElementById('collab-audio-models');if(!root)return;
    const active=collaborationActive&&collabParticipants.length;
    const models=active?collabParticipants.map(a=>a.model):Array.from(window.selectedModels?.keys()||[]);
    const lead=active?collabParticipants.find(a=>a.id===currentTeamLead.id)?.model:getCollaborationLead(models);
    const enabled=document.getElementById('collab-audio-enabled');enabled.checked=collabAudio.enabled;
    for(const radio of document.querySelectorAll('input[name="collab-audio-mode"]')){radio.checked=radio.value===collabAudio.mode;radio.disabled=!collabAudio.enabled;}
    const leadSelect=document.getElementById('collab-team-lead');leadSelect.replaceChildren();
    for(const model of models){const op=document.createElement('option');op.value=model;op.textContent=model;leadSelect.append(op);}if(lead)leadSelect.value=lead;leadSelect.disabled=!!active||!models.length;
    const rounds=document.getElementById('collab-rounds');rounds.value=collabAudio.rounds;rounds.disabled=!!active;
    root.replaceChildren();
    if(!models.length){const empty=document.createElement('p');empty.className='ele-collab-empty';empty.textContent='Select models in Collaboration to assign their voices.';root.append(empty);return;}
    models.forEach((model,index)=>{
        const row=document.createElement('div');row.className='ele-collab-voice-row';
        const identity=document.createElement('div');identity.className='ele-collab-identity';
        const symbol=document.createElement('span');symbol.className='ele-collab-model-icon '+(model===lead?'lead':index%3===2?'violet':'');
        symbol.innerHTML=model===lead?'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 2l8 4v6c0 5-4 8-8 10-4-2-8-5-8-10V6l8-4z"/><path d="m9 12 2 2 4-5"/></svg>':'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="6" y="6" width="12" height="12" rx="2"/><rect x="9" y="9" width="6" height="6"/><path d="M9 3v3m6-3v3M9 18v3m6-3v3M3 9h3m-3 6h3m12-6h3m-3 6h3"/></svg>';
        const copy=document.createElement('div'),name=document.createElement('strong'),role=document.createElement('small');name.textContent=model;role.textContent=model===lead?'Team Lead':'Panel participant '+(index+1);copy.append(name,role);identity.append(symbol,copy);
        const controls=document.createElement('div');controls.className='ele-collab-voice-controls';
        const select=document.createElement('select');select.setAttribute('aria-label','Voice for '+model);
        for(const voice of [...collabVoiceCatalog,{id:'silent',name:'Silent / muted'}]){const opt=document.createElement('option');opt.value=voice.id;opt.textContent=voice.name+(voice.custom?' · Custom':'');select.append(opt);}
        select.value=getCollaborationVoice(model);select.disabled=!collabAudio.enabled;
        const preview=document.createElement('button');preview.className='ele-collab-preview';preview.type='button';preview.setAttribute('aria-label','Preview voice for '+model);preview.title='Preview voice';preview.innerHTML='<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true"><path d="m9 5 11 7-11 7V5z"/></svg>';
        preview.disabled=!!active||select.value==='silent'||!collabAudio.enabled;
        select.onchange=()=>{collabAudio.voices[model]=select.value;saveCollaborationAudio();preview.disabled=!!active||select.value==='silent'||!collabAudio.enabled;};
        preview.onclick=()=>{effects.unlock();speech.queueText('Hello. This is my voice for the ELE collaboration workspace.',select.value,'preview',true,collaborationNormalizationVoices());};
        controls.append(select,preview);row.append(identity,controls);root.append(row);
    });
}
function stopCollaborationAudio(){
    collabSessionMuted=true;
    if(speech.owner==='collaboration'||speech.owner==='preview')speech.stop();
    releaseCollabText();
    const status=document.getElementById('collab-audio-status');if(status)status.textContent='Audio stopped';
}
function autoSpeakCollaboration(record,data,done=false){
    if(record.narrationState==='released'||record.narrationState==='finished'||record.sync===false){
        // If a failed stream is still the active session, flush its terminal
        // event so onDrained can release the next participant.
        if(collabSpeaking===record && done) feedCollabNarration(record);
        return;
    }
    if(done && !record.streamText && !record.content){record.sync=false;return;}
    record.voice=record.voice||getCollaborationVoice(data.model);
    if(record.sync===null||record.sync===undefined){
        if(!collabAudio.enabled||collabSessionMuted||record.voice==='silent'||
           (collabAudio.mode==='lead'&&!data.is_team_lead)||
           (collabAudio.mode==='final'&&!(data.final||data.phase==='synthesis'))){
            record.sync=false;return;
        }
        if(!record.streamText&&!record.content&&!done)return;
        record.sync=true;
        record.visible=record.visible||'';
        record.narrationState='queued';
        collabSpeechQueue.push(record);
        advanceCollabSpeech();
    }
    if(collabSpeaking===record)feedCollabNarration(record);
    scheduleCollabPaint(record);
}
function handleCollaborationStartError(){
    if(!collaborationActive||currentCollaborationId)return;
    collaborationActive=false;
    document.getElementById('start-btn').style.display='inline-flex';document.getElementById('start-btn').disabled=false;
    document.getElementById('stop-btn').disabled=true;document.getElementById('conclude-btn').disabled=true;
    document.getElementById('human-send-btn').style.display='none';
    stopCollaborationAudio();setTeamWorkspaceState('Unable to start',false);
}

// Configuration is available on demand; the conversation owns the workspace.
function openTeamDialog(){if(collaborationActive)return;renderTeamPresets();document.getElementById('ele-team-dialog').showModal();}
function boundedDiscussionSetting(value,fallback,min,max){const n=Number(value);return Number.isFinite(n)&&n>0?Math.max(min,Math.min(max,Math.floor(n))):fallback;}
function saveDiscussionLimits(){
    if(collaborationActive)return;
    for(const [key,id,fallback,min,max] of [['generationBudget','ele-generation-budget',16384,1,128000],['inactivityTimeout','ele-inactivity-timeout',300,30,1800],['turnTimeout','ele-turn-timeout',900,60,7200]]){
        const field=document.getElementById(id);if(!field)continue;
        collabAudio[key]=boundedDiscussionSetting(field.value,fallback,min,max);field.value=collabAudio[key];
    }
    saveCollaborationAudio();
}
function openDiscussionDialog(){if(collaborationActive)return;for(const [key,id] of [['generationBudget','ele-generation-budget'],['inactivityTimeout','ele-inactivity-timeout'],['turnTimeout','ele-turn-timeout']]){document.getElementById(id).value=collabAudio[key];}document.getElementById('ele-discussion-dialog').showModal();}
function filterTeamModels(query){const q=query.trim().toLowerCase();document.querySelectorAll('#ele-team-dialog .model-card').forEach(card=>{card.hidden=!(card.dataset.modelName||card.textContent).toLowerCase().includes(q);});}
function teamPresets(){try{return JSON.parse(localStorage.getItem('ele.collaboration.teams')||'[]');}catch{return [];}}
function renderTeamPresets(){const el=document.getElementById('ele-team-presets');if(!el)return;el.replaceChildren(new Option('Choose a saved team',''));for(const p of teamPresets())el.add(new Option(p.name,p.name));}
function saveTeamPreset(){if(collaborationActive||!window.selectedModels?.size)return;const input=document.getElementById('ele-team-name');const name=input.value.trim();if(!name){input.focus();return;}const p={name:name.trim(),models:[...window.selectedModels.keys()],audio:JSON.parse(JSON.stringify(collabAudio)),mode:collaborationMode,frequency:hilFrequency};localStorage.setItem('ele.collaboration.teams',JSON.stringify([...teamPresets().filter(x=>x.name!==p.name),p]));renderTeamPresets();document.getElementById('ele-team-presets').value=p.name;input.value='';}
function deleteTeamPreset(){const name=document.getElementById('ele-team-presets').value;if(!name||!confirm('Delete saved team '+name+'?'))return;localStorage.setItem('ele.collaboration.teams',JSON.stringify(teamPresets().filter(x=>x.name!==name)));renderTeamPresets();}
function restoreTeamPreset(name){if(collaborationActive)return;const p=teamPresets().find(x=>x.name===name);if(!p)return;const catalog=window.eleTeamCatalog||[];const missing=p.models.filter(n=>!catalog.some(m=>m.name===n));if(missing.length){alert('Unavailable models: '+missing.join(', '));return;}window.selectedModels=new Map(p.models.map(n=>[n,catalog.find(m=>m.name===n)]));Object.assign(collabAudio,p.audio);saveCollaborationAudio();setCollaborationMode(p.mode);hilFrequency=p.frequency;localStorage.setItem('hilFrequency',hilFrequency);const radio=document.querySelector(`input[name="hil-frequency"][value="${hilFrequency}"]`);if(radio)radio.checked=true;document.querySelectorAll('#ele-team-dialog .model-card').forEach(c=>{c.querySelector('input').checked=window.selectedModels.has(c.dataset.modelName);});updateSelectedModelsDisplay();updateSelectedCount();}
document.addEventListener('keydown',e=>{if(e.target.id!=='problem'||e.key!=='Enter'||e.shiftKey||e.isComposing)return;e.preventDefault();const btn=document.getElementById(collaborationActive?'human-send-btn':'start-btn');if(btn&&!btn.disabled)btn.click();});

function setTeamWorkspaceState(label,active){if(typeof collectiveStateChanged==='function')collectiveStateChanged(label,active);const el=document.getElementById('ele-discussion-state');if(el){el.textContent=label;el.classList.toggle('is-active',active);}const team=document.getElementById('edit-team-btn');if(team)team.disabled=active;const clear=document.getElementById('clear-btn');if(clear)clear.disabled=active;}
