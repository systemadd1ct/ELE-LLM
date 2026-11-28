/* Copyright (c) 2026 Michael Trejo | SPDX-License-Identifier: MIT */
// Core application initialization and navigation

// Global state - make these globally available
window.currentPage = 'collaboration';
window.socket = null;
window.selectedModels = new Map();
window.thoughtCount = 0;
window.isCollaborationActive = false;

// Initialize the application
document.addEventListener('DOMContentLoaded', function () {
    console.log('App.js loaded - DOM ready');
    initTheme();
    initNavigation();
    initMobileMenu();
    initConfigSliders();

    // Set initial active page based on URL or default to dashboard
    const activePage = document.querySelector('.page-content.active');
    if (activePage) {
        window.currentPage = activePage.id.replace('-page', '');
    } else {
        // Activate dashboard by default
        const dashboardPage = document.getElementById('collaboration-page');
        if (dashboardPage) {
            dashboardPage.classList.add('active');
            dashboardPage.style.display = 'block';
            window.currentPage = 'collaboration';
        }
    }

    document.body.dataset.page = window.currentPage;
    const initialLink = document.querySelector(`[data-page="${window.currentPage}"]`);
    if(initialLink && !initialLink.hidden){initialLink.classList.add('active');initialLink.setAttribute('aria-current','page');}
    updatePageTitle(window.currentPage);
    // Connect to server after everything is set up
    setTimeout(() => {
        if (typeof connectToServer === 'function') {
            connectToServer();
        }
    }, 100);
});

// Theme Management
function initTheme() {
    const themeToggle = document.getElementById('theme-toggle');
    if (!themeToggle) return;

    const savedTheme = localStorage.getItem('theme') || 'system';

    document.documentElement.setAttribute('data-theme', savedTheme === 'system' ? (matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light') : savedTheme);
    matchMedia('(prefers-color-scheme: dark)').addEventListener('change', e => {if ((localStorage.getItem('theme') || 'system') === 'system') document.documentElement.dataset.theme = e.matches ? 'dark' : 'light';});
    updateThemeIcon(savedTheme);

    themeToggle.addEventListener('click', () => {
        const currentTheme = localStorage.getItem('theme') || 'system';
        const newTheme = ({system:'light',light:'dark',dark:'system'})[currentTheme] || 'system';

        document.documentElement.setAttribute('data-theme', newTheme === 'system' ? (matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light') : newTheme);
        themeToggle.title = 'Appearance: ' + newTheme;
        localStorage.setItem('theme', newTheme);
        updateThemeIcon(newTheme);
    });
}

function updateThemeIcon(theme) {
    const icon = document.querySelector('#theme-toggle i');
    if (icon) {
        icon.className = theme === 'dark' ? 'fas fa-moon' : 'fas fa-sun';
    }
}

// Navigation
function initNavigation() {
    // Left sidebar navigation
    document.querySelectorAll('.nav-link').forEach(link => {
        link.addEventListener('click', (e) => {
            e.preventDefault();
            const page = link.getAttribute('data-page');
            navigateToPage(page, link);
        });
    });

    // Primary top navigation buttons
    document.querySelectorAll('.primary-nav-btn').forEach(btn => {
        btn.addEventListener('click', (e) => {
            e.preventDefault();
            // Buttons already have onclick handlers, but we can add additional behavior if needed
        });
    });

    // Tab navigation for config page
    document.querySelectorAll('.tab-btn').forEach(btn => {
        btn.addEventListener('click', () => {
            const tab = btn.getAttribute('data-tab');

            document.querySelectorAll('.tab-btn').forEach(b => b.classList.remove('active'));
            btn.classList.add('active');

            document.querySelectorAll('.tab-content').forEach(c => c.classList.remove('active'));

            const tabElement = document.getElementById(`${tab}-tab`);
            if (tabElement) tabElement.classList.add('active');
        });
    });
}

let deliberationScroll = null;
function navigateToPage(page, linkElement = null) {
    console.log(`Navigating to page: ${page}`);

    const returning = page === 'collaboration' && window.currentPage !== 'collaboration';
    const output = document.getElementById('output');
    if (window.currentPage === 'collaboration' && page !== 'collaboration' && output) {
        deliberationScroll = { top: output.scrollTop, follow: output.scrollHeight - output.clientHeight - output.scrollTop <= 24 };
    }
    // Update active link in sidebar
    document.querySelectorAll('.nav-link').forEach(l => {l.classList.remove('active');l.removeAttribute('aria-current');});
    if (linkElement) {
        if (!linkElement.hidden) {linkElement.classList.add('active');linkElement.setAttribute('aria-current','page');}
    } else {
        const targetLink = document.querySelector(`[data-page="${page}"]`);
        if (targetLink && !targetLink.hidden) {targetLink.classList.add('active');targetLink.setAttribute('aria-current','page');}
    }

    // Helper function to actually show the page
    function showPage() {
        const pageElement = document.getElementById(`${page}-page`);
        if (pageElement) {
            // Hide all pages first
            document.querySelectorAll('.page-content').forEach(p => {
                p.classList.remove('active');
                p.style.display = 'none';
            });

            pageElement.classList.add('active');
            pageElement.style.display = 'block';
            pageElement.style.visibility = 'visible';
            pageElement.style.opacity = '1';
            console.log(`✅ Page element ${page}-page activated`);

            // Update current page
            window.currentPage = page;
            document.body.dataset.page = page;

            // Update page title
            updatePageTitle(page);
            if (returning && output && deliberationScroll) {
                output.scrollTop = deliberationScroll.follow ? output.scrollHeight : deliberationScroll.top;
                deliberationScroll = null;
            }

            // Load page-specific content after a short delay
            setTimeout(() => {
                if (window.currentPage === page && typeof loadPageContent === 'function') {
                    console.log(`Loading content for page: ${page}`);
                    loadPageContent(page);
                }
            }, 100);

            return true;
        }
        return false;
    }

    // Try to show the page immediately
    if (!showPage()) {
        console.log(`⏳ Page element ${page}-page not found immediately, will retry...`);

        // Retry with exponential backoff (up to 5 times)
        let attempts = 0;
        const maxAttempts = 5;
        const retryInterval = 100; // ms

        function attemptShow() {
            attempts++;
            if (showPage()) {
                console.log(`✅ Page found on attempt ${attempts}`);
                return;
            }
            if (attempts < maxAttempts) {
                console.log(`⏳ Retry ${attempts}/${maxAttempts} for page ${page}...`);
                setTimeout(attemptShow, retryInterval * attempts);
            } else {
                console.error(`❌ Failed to find page element ${page}-page after ${maxAttempts} attempts`);
            }
        }

        setTimeout(attemptShow, retryInterval);
    }

    // Close mobile sidebar if open
    document.querySelector('.sidebar')?.classList.remove('active');
}

function updatePageTitle(page) {
    const titles = {
        'dashboard': 'System resources',
        'collaboration': 'Collaboration',
        'models': 'Model library',
        'config': 'Configuration',
        'api-keys': 'Providers',
        'settings': 'Voices & diagnostics',
        'logs': 'System Logs',
        'analytics': 'Analytics',
        'health': 'Health Check'
    };

    const icons = {
        'dashboard': 'fa-home',
        'collaboration': 'fa-robot',
        'models': 'fa-microchip',
        'config': 'fa-cog',
        'api-keys': 'fa-key',
        'settings': 'fa-sliders-h',
        'logs': 'fa-scroll',
        'analytics': 'fa-chart-line',
        'health': 'fa-heartbeat'
    };

    const titleElement = document.querySelector('.page-title h1');
    const subtitleElement = document.querySelector('.page-title p');

    if (titleElement && titles[page]) {
        titleElement.textContent = titles[page];
    }

}

function navigateTo(page) {
    navigateToPage(page);
}

function navigateToConfigPrompts() {
    navigateTo('config');

    setTimeout(() => {
        const promptsTab = document.querySelector('[data-tab="prompts"]');
        if (promptsTab) {
            promptsTab.click();
        }
        if (typeof loadAllConfig === 'function') {
            loadAllConfig();
        }
    }, 200);
}

// Mobile Menu
function initMobileMenu() {
    const toggleBtn = document.getElementById('mobile-menu-toggle');
    const sidebar = document.querySelector('.sidebar');

    if (!toggleBtn || !sidebar) return;

    toggleBtn.addEventListener('click', () => {
        if (window.innerWidth > 1024) document.body.classList.toggle('nav-collapsed'); else sidebar.classList.toggle('active');
    });

    document.addEventListener('click', (e) => {
        if (window.innerWidth <= 1024) {
            if (!sidebar.contains(e.target) && !toggleBtn.contains(e.target)) {
                sidebar.classList.remove('active');
            }
        }
    });
}

// Configuration Sliders
function initConfigSliders() {
    const slider = document.getElementById('max-models');
    const valueDisplay = document.getElementById('max-models-value');

    if (slider && valueDisplay) {
        slider.addEventListener('input', function () {
            valueDisplay.textContent = this.value;
        });
    }
}

// Page content loading
function loadPageContent(page) {
    console.log(`Executing loadPageContent for: ${page}`);

    switch (page) {
        case 'collaboration':
            // Returning to an active discussion must not reinitialize team controls.
            if (typeof collaborationActive !== 'undefined' && collaborationActive) break;
            if (typeof loadModels === 'function') {
                console.log('Calling loadModels()');
                setTimeout(() => {
                    if (window.currentPage === 'collaboration' && !collaborationActive) loadModels();
                }, 50);
            } else {
                console.error('loadModels function not found');
            }
            if (typeof initHILControls === 'function') {
                console.log('Calling initHILControls()');
                setTimeout(() => {
                    if (window.currentPage === 'collaboration' && !collaborationActive) initHILControls();
                }, 50);
            }
            break;
        case 'models':
            if (typeof loadModelsList === 'function') {
                setTimeout(() => loadModelsList(), 50);
            }
            break;
        case 'config':
            if (typeof loadAllConfig === 'function') {
                setTimeout(() => loadAllConfig(), 50);
            }
            break;
        case 'dashboard':
            if (typeof loadDashboardStats === 'function') {
                setTimeout(() => loadDashboardStats(), 50);
            }
            break;
        case 'settings':
            if (typeof loadVoiceLibrary === 'function') loadVoiceLibrary();
            if (typeof loadDebugStatus === 'function') {
                setTimeout(() => loadDebugStatus(), 50);
            }
            break;
        case 'api-keys':
            if (typeof loadApiKeysStatus === 'function') {
                setTimeout(() => loadApiKeysStatus(), 50);
            }
            break;
    }
}

// Connection status
function updateConnectionStatus(connected) {
    const statusElement = document.getElementById('connection-status');
    if (statusElement) {
        if (connected) {
            statusElement.innerHTML = '<i class="fas fa-circle text-success"></i> <span>Connected</span>';
            statusElement.classList.add('connected');
        } else {
            statusElement.innerHTML = '<i class="fas fa-circle text-danger"></i> <span>Disconnected</span>';
            statusElement.classList.remove('connected');
        }
    }
}

// Clear output
function clearOutput() {
    if(typeof collaborationActive!=='undefined'&&collaborationActive){addSystemMessage('Stop the collaboration before clearing its output.');return;}
    const outputDiv = document.getElementById('output');
    if (outputDiv) {
        outputDiv.innerHTML = window.eleWelcomeMarkup || `<div id="output-placeholder" class="ele-team-welcome"><span class="ele-team-welcome-icon"><i class="fas fa-comments"></i></span><h2>Bring your team together</h2><p>Choose your models, then give them a question or an objective.</p><button type="button" class="btn btn-secondary" onclick="openTeamDialog()">Configure your team</button></div>`;
    }
    window.thoughtCount = 0;
    if (typeof updateThoughtCount === 'function') {
        updateThoughtCount();
    }

    if (typeof resetCollectiveWorkspace === "function") resetCollectiveWorkspace();
    // Reset collaboration state if needed
    if (typeof resetCollaborationState === 'function') {
        resetCollaborationState();
    }
}

// Persona modal functions
function showAddPersonaModal() {
    const modal = document.getElementById('add-persona-modal');
    if (modal) {
        modal.classList.add('active');
        const nameInput = document.getElementById('new-persona-name');
        const promptInput = document.getElementById('new-persona-prompt');
        if (nameInput) nameInput.value = '';
        if (promptInput) promptInput.value = '';
    }
}

function closeAddPersonaModal() {
    const modal = document.getElementById('add-persona-modal');
    if (modal) {
        modal.classList.remove('active');
    }
}

// Toast notification system
function showNotification(message, type = 'info') {
    // Create toast container if it doesn't exist
    let container = document.getElementById('toast-container');
    if (!container) {
        container = document.createElement('div');
        container.id = 'toast-container';
        container.style.cssText = `
            position: fixed;
            bottom: 20px;
            right: 20px;
            z-index: 10000;
            display: flex;
            flex-direction: column;
            gap: 10px;
        `;
        document.body.appendChild(container);
    }

    // Create toast element
    const toast = document.createElement('div');
    toast.className = `toast toast-${type}`;

    const colors = {
        success: '#28a745',
        error: '#dc3545',
        warning: '#ffc107',
        info: '#17a2b8'
    };

    const icons = {
        success: 'fa-check-circle',
        error: 'fa-times-circle',
        warning: 'fa-exclamation-triangle',
        info: 'fa-info-circle'
    };

    toast.style.cssText = `
        background: ${colors[type] || colors.info};
        color: white;
        padding: 12px 20px;
        border-radius: 8px;
        box-shadow: 0 4px 12px rgba(0,0,0,0.3);
        display: flex;
        align-items: center;
        gap: 10px;
        animation: slideIn 0.3s ease;
        max-width: 350px;
    `;

    toast.innerHTML = `
        <i class="fas ${icons[type] || icons.info}"></i>
        <span>${message}</span>
    `;

    container.appendChild(toast);

    // Auto-remove after 4 seconds
    setTimeout(() => {
        toast.style.animation = 'slideOut 0.3s ease';
        setTimeout(() => toast.remove(), 300);
    }, 4000);
}

// Add animation styles
const toastStyles = document.createElement('style');
toastStyles.textContent = `
    @keyframes slideIn {
        from { transform: translateX(100%); opacity: 0; }
        to { transform: translateX(0); opacity: 1; }
    }
    @keyframes slideOut {
        from { transform: translateX(0); opacity: 1; }
        to { transform: translateX(100%); opacity: 0; }
    }
`;
document.head.appendChild(toastStyles);

// Make showNotification available globally
window.showNotification = showNotification;