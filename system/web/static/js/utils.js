/* Copyright (c) 2026 Michael Trejo | SPDX-License-Identifier: MIT */
// Utility functions

function eleFollowChat(container, update, force = false) {
    const follow = container && (force || container.scrollHeight - container.clientHeight - container.scrollTop <= 24);
    update();
    if (follow) container.scrollTop = container.scrollHeight;
}


function escapeHtml(text) {
    const div = document.createElement('div');
    div.textContent = text;
    return div.innerHTML;
}

function formatModelName(name) {
    return name
        .replace(/:/g, ' ')
        .replace(/\./g, '. ')
        .replace(/(\d+)([a-zA-Z])/g, '$1 $2')
        .replace(/\b\w/g, l => l.toUpperCase())
        .replace(/\s+/g, ' ');
}

function addSystemMessage(message) {
    const output = document.getElementById('output');
    if (!output) return;
    
    const messageDiv = document.createElement('div');
    messageDiv.className = 'thought ele-discussion-notice';
    messageDiv.innerHTML = `
        <div class="text-accent" style="font-style: italic;">
            <i class="fas fa-info-circle"></i> ${message}
        </div>
    `;
    eleFollowChat(output, () => output.appendChild(messageDiv));
}

function addErrorMessage(message) {
    const output = document.getElementById('output');
    if (!output) return;
    
    const messageDiv = document.createElement('div');
    messageDiv.className = 'thought';
    messageDiv.innerHTML = `
        <div class="text-danger">
            <i class="fas fa-exclamation-triangle"></i> ${message}
        </div>
    `;
    eleFollowChat(output, () => output.appendChild(messageDiv));
}

function showNotification(message, type = 'info') {
    // Could be expanded to show toast notifications
    console.log(`[${type}] ${message}`);
}
function showToast(message,type="info"){if(typeof showNotification==="function")showNotification(message,type);}
