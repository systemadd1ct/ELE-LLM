/* Copyright (c) 2026 Michael Trejo | SPDX-License-Identifier: MIT */
// Socket.IO event handlers

console.log('Socket handlers loaded');

// Remove this line - socket is already declared in app.js
// let socket = null;

function connectToServer() {
    console.log('Connecting to server...');
    if (typeof io !== 'function') { updateConnectionStatus(false); loadDashboardStats(); return; }
    socket = io(); // Now using the socket from app.js
    
    socket.on('connect', function() {
        console.log('Connected to server');
        updateConnectionStatus(true);
        if (typeof loadDashboardStats === 'function') {
            loadDashboardStats();
        }
    });
    
    socket.on('disconnect', function() {
        console.log('Disconnected from server');
        updateConnectionStatus(false);
        if (typeof handleCollaborationDisconnect === 'function') handleCollaborationDisconnect();
    });
    
    socket.on('turn_change', function(data) {
        console.log('Turn change:', data);
        if (typeof handleTurnChange === 'function') {
            handleTurnChange(data);
        }
    });
    
    socket.on('thought_chunk', function(data) {
        if (typeof handleThoughtChunk === 'function') {
            handleThoughtChunk(data);
        }
    });
    
    socket.on('collaboration_update', function(data) {
        console.log('Collaboration update:', data);
        if (typeof handleCollaborationUpdate === 'function') {
            handleCollaborationUpdate(data);
        }
    });
    
    socket.on('human_turn', function(data) {
        console.log('Human turn:', data);
        if (typeof handleHumanTurn === 'function') {
            handleHumanTurn(data);
        }
    });
    
    socket.on('resource_update', function(data) {
        // Resource telemetry is collected by the independent metrics poller.
    });
    
    socket.on('connection_established', function(data) {
        console.log('Connection established:', data);
    });
    
    socket.on('collaboration_error', function(data) {
        console.error('Collaboration error:', data);
        addErrorMessage(escapeHtml(data.error || 'Collaboration error'));
        if(typeof handleCollaborationStartError==='function')handleCollaborationStartError();
    });
}