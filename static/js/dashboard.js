/**
 * Dashboard interactions: sidebar, user dropdown, theme, submenu.
 */
(function () {
    'use strict';

    // ---------- Sidebar ----------
    const sidebar = document.getElementById('sidebar');
    const overlay = document.getElementById('sidebar-overlay');
    const openBtn = document.getElementById('sidebar-open');
    const closeBtn = document.getElementById('sidebar-close');

    function openSidebar() {
        if (!sidebar) return;
        sidebar.classList.remove('-translate-x-full');
        overlay && overlay.classList.remove('hidden');
        document.body.classList.add('overflow-hidden');
    }
    function closeSidebar() {
        if (!sidebar) return;
        sidebar.classList.add('-translate-x-full');
        overlay && overlay.classList.add('hidden');
        document.body.classList.remove('overflow-hidden');
    }

    openBtn && openBtn.addEventListener('click', openSidebar);
    closeBtn && closeBtn.addEventListener('click', closeSidebar);
    overlay && overlay.addEventListener('click', closeSidebar);

    // ---------- User dropdown ----------
    const userMenuBtn = document.getElementById('user-menu-btn');
    const userMenu = document.getElementById('user-menu');

    if (userMenuBtn && userMenu) {
        userMenuBtn.addEventListener('click', function (e) {
            e.stopPropagation();
            userMenu.classList.toggle('hidden');
        });
        document.addEventListener('click', function (e) {
            if (!userMenu.contains(e.target) && !userMenuBtn.contains(e.target)) {
                userMenu.classList.add('hidden');
            }
        });
    }

    // ---------- Submenu toggle ----------
    const submenuToggles = document.querySelectorAll('[data-submenu-toggle]');
    submenuToggles.forEach(function (btn) {
        btn.addEventListener('click', function () {
            const targetId = btn.getAttribute('data-submenu-toggle');
            const submenu = document.getElementById(targetId);
            const chevron = btn.querySelector('.submenu-chevron');
            if (!submenu) return;

            const isHidden = submenu.classList.contains('hidden');
            submenu.classList.toggle('hidden');
            if (chevron) {
                chevron.classList.toggle('rotate-180', isHidden);
            }
            localStorage.setItem('submenu-' + targetId, isHidden ? 'open' : 'closed');
        });
    });

    // Restore submenu state from localStorage on load
    submenuToggles.forEach(function (btn) {
        const targetId = btn.getAttribute('data-submenu-toggle');
        const submenu = document.getElementById(targetId);
        const chevron = btn.querySelector('.submenu-chevron');
        if (!submenu) return;

        const saved = localStorage.getItem('submenu-' + targetId);
        if (saved === 'open') {
            submenu.classList.remove('hidden');
            chevron && chevron.classList.add('rotate-180');
        } else if (saved === 'closed') {
            submenu.classList.add('hidden');
            chevron && chevron.classList.remove('rotate-180');
        }
    });

    // ---------- Theme ----------
    function applyTheme(theme) {
        const root = document.documentElement;
        const sunIcon = document.getElementById('icon-sun');
        const moonIcon = document.getElementById('icon-moon');

        if (theme === 'dark') {
            root.classList.add('dark');
            sunIcon && sunIcon.classList.add('hidden');
            moonIcon && moonIcon.classList.remove('hidden');
        } else {
            root.classList.remove('dark');
            sunIcon && sunIcon.classList.remove('hidden');
            moonIcon && moonIcon.classList.add('hidden');
        }
        localStorage.setItem('theme', theme);
    }

    function toggleTheme() {
        const current = localStorage.getItem('theme') || 'light';
        applyTheme(current === 'dark' ? 'light' : 'dark');
    }

    applyTheme(localStorage.getItem('theme') || 'light');

    const themeBtn = document.getElementById('theme-toggle-topbar');
    themeBtn && themeBtn.addEventListener('click', toggleTheme);
})();