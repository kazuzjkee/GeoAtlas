/* GeoAtlas 3.3.1: decorative scene motion; geographic demos remain data-backed. */
(() => {
    'use strict';
    const section = document.getElementById('hero-section');
    if (!section) return;
    const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)');
    const coarse = window.matchMedia('(max-width: 1023.98px)');
    let visible = true;
    let frame = 0;
    let pointerX = 0;
    let pointerY = 0;
    function eligible() {
        return visible && !document.hidden && !coarse.matches &&
            !reduceMotion.matches && !navigator.connection?.saveData;
    }
    function update() {
        section.classList.toggle('scene-active', eligible());
        if (!eligible()) {
            cancelAnimationFrame(frame);
            frame = 0;
            section.style.setProperty('--scene-x', '0px');
            section.style.setProperty('--scene-y', '0px');
        }
    }
    section.addEventListener('pointermove', event => {
        if (!eligible() || frame) return;
        pointerX = (event.clientX / window.innerWidth - .5) * -12;
        pointerY = (event.clientY / window.innerHeight - .5) * -8;
        frame = requestAnimationFrame(() => {
            section.style.setProperty('--scene-x', `${pointerX.toFixed(1)}px`);
            section.style.setProperty('--scene-y', `${pointerY.toFixed(1)}px`);
            frame = 0;
        });
    }, { passive: true });
    section.addEventListener('pointerleave', () => {
        section.style.setProperty('--scene-x', '0px');
        section.style.setProperty('--scene-y', '0px');
    });
    const observer = new IntersectionObserver(entries => {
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
    window.GeoAtlasCinematic = { init: update, dispose: () => {
        visible = false;
        update();
    } };
    update();
})();
