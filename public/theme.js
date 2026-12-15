(function() {
    const STORAGE_KEY = 'geoatlas_theme';
    const html = document.documentElement;

    // The ICO in <head> also covers browsers without scripting and nested routes.
    for (const [rel, size, file] of [
        ['icon', 16, 'favicon-16.png'], ['icon', 32, 'favicon-32.png'],
        ['apple-touch-icon', 180, 'apple-touch-icon.png'],
    ]) {
        const link = document.createElement('link');
        link.rel = rel;
        link.type = 'image/png';
        link.setAttribute('sizes', size + 'x' + size);
        link.href = '/public/images/' + file;
        document.head.append(link);
    }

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
