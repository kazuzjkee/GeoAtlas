(function() {
    const STORAGE_KEY = 'geoatlas_theme';
    const html = document.documentElement;

    function getSystemTheme() {
        return window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
    }

    function getSavedTheme() {
        try {
            return localStorage.getItem(STORAGE_KEY);
        } catch(e) {
            return null;
        }
    }

    function applyTheme(theme) {
        html.setAttribute('data-theme', theme);
        const icon = document.getElementById('theme-toggle-icon');
        if (icon) {
            icon.textContent = theme === 'dark' ? '☀️' : '🌙';
        }
        const meta = document.querySelector('meta[name="theme-color"]');
        if (meta) {
            meta.setAttribute('content', theme === 'dark' ? '#0D141A' : '#135D78');
        }
        // Уведомляем карту (Leaflet) о смене темы
        window.dispatchEvent(new CustomEvent('geoatlas:theme-change', { detail: { theme } }));
    }

    function syncCharts() {
        const Chart = window.Chart;
        if (!Chart?.defaults?.font) return;
        const tokens = getComputedStyle(html);
        Chart.defaults.font.family = tokens.getPropertyValue('--ga-font-sans').trim() || 'system-ui';
        Chart.defaults.color = tokens.getPropertyValue('--ga-text-muted').trim();
        Chart.defaults.borderColor = tokens.getPropertyValue('--ga-border-soft').trim();
        for (const chart of Object.values(Chart.instances || {})) {
            if (chart.canvas?.isConnected) chart.update('none');
        }
    }
    document.addEventListener('DOMContentLoaded', syncCharts);
    window.addEventListener('geoatlas:theme-change', syncCharts);

    function toggleTheme() {
        const current = html.getAttribute('data-theme') || 'light';
        const next = current === 'dark' ? 'light' : 'dark';
        try {
            localStorage.setItem(STORAGE_KEY, next);
        } catch(e) {}
        applyTheme(next);
    }

    // Инициализация: сохранённая тема > системная
    const saved = getSavedTheme();
    applyTheme(saved || getSystemTheme());

    // Следим за системной темой, если пользователь не переопределял
    window.matchMedia('(prefers-color-scheme: dark)').addEventListener('change', (e) => {
        if (!getSavedTheme()) {
            applyTheme(e.matches ? 'dark' : 'light');
        }
    });

    window.toggleTheme = toggleTheme;
    window.applyGeoAtlasTheme = applyTheme;
    window.getGeoAtlasTheme = () => html.getAttribute('data-theme') || 'light';
})();
