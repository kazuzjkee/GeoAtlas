(function () {
    'use strict';

    function closeMoreMenu(restoreFocus) {
        const btn = document.getElementById('ga-more-btn');
        const menu = document.getElementById('ga-more-menu');
        if (!menu || !menu.classList.contains('open')) return;
        menu.classList.remove('open');
        if (btn) {
            btn.setAttribute('aria-expanded', 'false');
            if (restoreFocus) btn.focus();
        }
    }

    function closeMobileDrawer(restoreFocus) {
        const toggle = document.getElementById('ga-mobile-toggle');
        const drawer = document.getElementById('ga-mobile-drawer');
        if (!drawer || !drawer.classList.contains('open')) return;
        drawer.classList.remove('open');
        if (toggle) {
            toggle.setAttribute('aria-expanded', 'false');
            toggle.textContent = '☰';
            if (restoreFocus) toggle.focus();
        }
    }

    window.toggleNavMore = function (event) {
        if (event) event.stopPropagation();
        const btn = document.getElementById('ga-more-btn');
        const menu = document.getElementById('ga-more-menu');
        if (!btn || !menu) return;
        const willOpen = !menu.classList.contains('open');
        closeMobileDrawer(false);
        menu.classList.toggle('open', willOpen);
        btn.setAttribute('aria-expanded', willOpen ? 'true' : 'false');
    };

    window.toggleMobileNav = function (event) {
        if (event) event.stopPropagation();
        const toggle = document.getElementById('ga-mobile-toggle');
        const drawer = document.getElementById('ga-mobile-drawer');
        if (!toggle || !drawer) return;
        const willOpen = !drawer.classList.contains('open');
        closeMoreMenu(false);
        drawer.classList.toggle('open', willOpen);
        toggle.setAttribute('aria-expanded', willOpen ? 'true' : 'false');
        toggle.textContent = willOpen ? '✕' : '☰';
    };

    window.closeGeoAtlasNavMenus = function () {
        closeMoreMenu(false);
        closeMobileDrawer(false);
    };

    document.addEventListener('click', (e) => {
        if (!e.target.closest('.nav-more-wrap')) {
            closeMoreMenu(false);
        }
        const drawer = document.getElementById('ga-mobile-drawer');
        if (drawer && drawer.classList.contains('open')) {
            if (!e.target.closest('.top-navbar')) {
                closeMobileDrawer(false);
            } else if (e.target.closest('.nav-drawer-link')) {
                closeMobileDrawer(false);
            }
        }
        if (e.target.closest('.nav-more-item')) {
            closeMoreMenu(false);
        }
    });

    document.addEventListener('keydown', (e) => {
        if (e.key === 'Escape') {
            closeMoreMenu(true);
            closeMobileDrawer(true);
        }
    });

    window.addEventListener('resize', () => {
        if (window.innerWidth > 1024) {
            closeMobileDrawer(false);
        }
    });
})();
