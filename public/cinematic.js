/* GeoAtlas 3.3: one optional WebGL scene, backed by the existing terrain API. */
(() => {
    'use strict';
    const section = document.getElementById('hero-section');
    const host = document.getElementById('hero-terrain-map');
    if (!section || !host) return;
    const region = 'krasnodar';
    const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)');
    const coarse = window.matchMedia('(max-width: 1023.98px)');
    let map = null;
    let pending = false;
    let visible = true;
    let disposeTimer = null;
    let libraryPromise = null;

    function eligible() {
        return !coarse.matches && !reduceMotion.matches && !document.hidden &&
            !navigator.connection?.saveData && visible;
    }
    function loadLibrary() {
        if (window.maplibregl) return Promise.resolve(window.maplibregl);
        if (libraryPromise) return libraryPromise;
        libraryPromise = new Promise((resolve, reject) => {
            const script = document.createElement('script');
            script.src = 'https://cdn.jsdelivr.net/npm/maplibre-gl@4.7.1/dist/maplibre-gl.js';
            script.async = true;
            script.onload = () => window.maplibregl ? resolve(window.maplibregl) : reject(new Error('MapLibre missing'));
            script.onerror = () => reject(new Error('MapLibre unavailable'));
            document.head.appendChild(script);
        });
        return libraryPromise;
    }
    function dispose() {
        clearTimeout(disposeTimer);
        if (map) { map.remove(); map = null; }
        section.classList.remove('terrain-ready');
        host.replaceChildren();
    }
    async function start() {
        if (map || pending || !eligible()) return;
        pending = true;
        try {
            const response = await fetch(`/api/terrain/${region}/metadata`, { cache: 'force-cache' });
            if (!response.ok) return;
            const meta = await response.json();
            if (!eligible()) return;
            const lib = await loadLibrary();
            if (!eligible() || (lib.supported && !lib.supported())) return;
            const version = encodeURIComponent(meta.version);
            const source = `/api/terrain/${region}`;
            map = new lib.Map({
                container: host,
                center: [40.55, 43.82],
                zoom: 8.15,
                pitch: 57,
                bearing: -18,
                maxPitch: 65,
                interactive: false,
                attributionControl: false,
                antialias: false,
                fadeDuration: 0,
                pixelRatio: Math.min(devicePixelRatio || 1, 1.5),
                style: {
                    version: 8,
                    sources: {
                        dem: { type: 'raster-dem', encoding: 'terrarium', tileSize: 256,
                            minzoom: Number(meta.minzoom), maxzoom: Number(meta.maxzoom),
                            tiles: [`${source}/tiles/{z}/{x}/{y}.png?v=${version}`] },
                        color: { type: 'raster', tileSize: 256,
                            minzoom: Number(meta.minzoom), maxzoom: Number(meta.maxzoom),
                            tiles: [`${source}/hypsometric/{z}/{x}/{y}.png?v=${version}`] },
                    },
                    layers: [
                        { id: 'water-background', type: 'background', paint: { 'background-color': '#438ca9' } },
                        { id: 'height-color', type: 'raster', source: 'color' },
                        { id: 'terrain-light', type: 'hillshade', source: 'dem', paint: { 'hillshade-exaggeration': .45, 'hillshade-shadow-color': '#23374a' } },
                    ],
                    terrain: { source: 'dem', exaggeration: 1.4 },
                },
            });
            map.once('idle', () => {
                if (!map || !eligible()) return;
                section.classList.add('terrain-ready');
                map.easeTo({ center: [40.69, 43.89], bearing: -13, duration: 6000, essential: false });
            });
            map.on('error', () => { if (!section.classList.contains('terrain-ready')) dispose(); });
        } catch (_error) {
            dispose(); // Local DEM image and explicit source credit remain visible.
        } finally {
            pending = false;
        }
    }
    function update() {
        clearTimeout(disposeTimer);
        if (eligible()) start();
        else if (map) {
            map.stop();
            disposeTimer = setTimeout(dispose, 3500);
        }
    }
    const observer = new IntersectionObserver(entries => {
        // The sticky header can leave a thin hidden strip of the hero in the
        // viewport at the next slide; that must not keep WebGL alive.
        visible = (entries[0]?.intersectionRatio || 0) > .15;
        update();
    }, { threshold: [0, .15] });
    observer.observe(section);
    document.addEventListener('visibilitychange', update);
    reduceMotion.addEventListener('change', update);
    coarse.addEventListener('change', update);
    const layerCard = document.querySelector('.cinematic-layer-card');
    const layerToggle = layerCard?.querySelector('.cinematic-layer-toggle');
    layerToggle?.addEventListener('click', () => {
        const hidden = layerCard.classList.toggle('rivers-off');
        layerToggle.setAttribute('aria-pressed', String(!hidden));
        layerToggle.textContent = hidden ? 'Реки: скрыты' : 'Реки: показаны';
    });
    const sentinelCard = document.getElementById('sentinel-landing-demo');
    if (sentinelCard) {
        const image = document.getElementById('sentinel-landing-image');
        const fallback = document.getElementById('sentinel-landing-fallback');
        const metadata = document.getElementById('sentinel-landing-meta');
        const buttons = [...sentinelCard.querySelectorAll('[data-mode]')];
        let info = null;
        let catalogVersion = '';
        let requested = false;
        const render = mode => {
            if (!info?.available) return;
            buttons.forEach(button => button.setAttribute('aria-pressed', String(button.dataset.mode === mode)));
            image.hidden = true;
            fallback.hidden = false;
            fallback.textContent = 'Загрузка наблюдения Sentinel-2…';
            image.onload = () => { image.hidden = false; fallback.hidden = true; };
            image.onerror = () => { image.hidden = true; fallback.textContent = 'Не удалось загрузить спутниковое изображение.'; };
            image.alt = mode === 'ndvi' ? 'Индекс NDVI пилотного участка Краснодарского края' : 'Естественные цвета пилотного участка Краснодарского края';
            image.src = `/api/remote-sensing/image?region=krasnodar&period=summer&mode=${mode}&v=${encodeURIComponent(catalogVersion)}`;
        };
        buttons.forEach(button => button.addEventListener('click', () => render(button.dataset.mode)));
        const loadSentinel = async () => {
            if (requested) return;
            requested = true;
            try {
                const response = await fetch('/api/remote-sensing/catalog', { cache: 'force-cache' });
                if (!response.ok) throw new Error('catalog unavailable');
                const catalog = await response.json();
                info = catalog.regions?.krasnodar?.summer;
                if (!info) throw new Error('pilot unavailable');
                catalogVersion = catalog.version || '';
                const resolution = info.grid?.pixel_size_m;
                metadata.textContent = `Краснодарский край · ${info.date?.slice(0, 10) || 'дата не указана'} · ${resolution || '—'} м/пиксель пилотной сетки · ${info.local_valid_pct ?? '—'}% валидного покрытия участка · Copernicus Sentinel data 2025.`;
                if (info.available) render('natural');
                else {
                    buttons.forEach(button => { button.disabled = true; });
                    fallback.textContent = 'Пилотные растры не установлены на этом сервере. Остальные разделы GeoAtlas доступны.';
                }
            } catch (_error) {
                buttons.forEach(button => { button.disabled = true; });
                metadata.textContent = 'Метаданные пилотного спутникового набора временно недоступны.';
                fallback.textContent = 'Спутниковое изображение недоступно.';
            }
        };
        const sentinelObserver = new IntersectionObserver(entries => {
            if (entries[0]?.isIntersecting) { sentinelObserver.disconnect(); loadSentinel(); }
        }, { rootMargin: '250px' });
        sentinelObserver.observe(sentinelCard);
    }
    window.GeoAtlasCinematic = { init: () => {
        if ('requestIdleCallback' in window) requestIdleCallback(start, { timeout: 1800 });
        else setTimeout(start, 900);
    }, dispose };
})();
