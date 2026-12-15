/* GeoAtlas 3.9.0 — Adaptive Full-Viewport Landing Controller & Live Data Loader */
(function () {
    'use strict';

    window.currentSlideIndex = 0;
    window.isSlideAnimating = false;
    window.slideElementsList = [];

    let lastSlideSwitchTime = 0;
    let wheelBurstLockUntil = 0;
    let lastWheelEventTime = 0;
    let lastWheelDirection = 0;
    let scrollSettleTimer = null;
    let passportChart = null;
    let heroMapInstance = null;
    let heroTileLayer = null;

    function isReducedMotion() {
        return window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    }

    function isDesktopDeckMode() {
        return window.innerWidth >= 1024 && window.innerHeight >= 560 && parseFloat(getComputedStyle(document.documentElement).fontSize) <= 19 && !isReducedMotion();
    }

    function getHeaderHeight() {
        const nav = document.querySelector('header.top-navbar');
        return nav ? Math.round(nav.getBoundingClientRect().height) : 65;
    }

    function syncViewportMetrics() {
        const navH = getHeaderHeight();
        document.documentElement.style.setProperty('--ga-header-h', `${navH}px`);
        document.documentElement.classList.toggle('ga-deck-active', isDesktopDeckMode());
    }

    function isModalOpen() {
        if (document.body.classList.contains('modal-open')) return true;
        if (document.querySelector('dialog[open]')) return true;
        const overlays = document.querySelectorAll('.app-modal-overlay, [role="dialog"][aria-modal="true"]');
        for (const el of overlays) {
            if (!el.hidden && getComputedStyle(el).display !== 'none') return true;
        }
        return false;
    }

    function updateHudActiveState(index) {
        document.querySelectorAll('.hud-dot').forEach((dot, i) => {
            const active = i === index;
            dot.classList.toggle('active', active);
            dot.setAttribute('aria-current', active ? 'true' : 'false');
        });
        document.querySelectorAll('.mobile-slide-pill').forEach((pill, i) => {
            pill.classList.toggle('active', i === index);
        });
    }

    function getSlideTargetY(targetIndex) {
        const slides = window.slideElementsList;
        if (!slides || !slides.length) return 0;
        if (targetIndex <= 0) return 0;
        const maxScroll = Math.max(0, document.documentElement.scrollHeight - window.innerHeight);
        if (targetIndex >= slides.length - 1) return maxScroll;
        const navH = getHeaderHeight();
        const rect = slides[targetIndex].getBoundingClientRect();
        return Math.max(0, Math.min(maxScroll, Math.round(rect.top + window.scrollY - navH)));
    }

    function easeInOutCubic(t) {
        return t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2;
    }

    function goToSlide(targetIndex, opts) {
        const options = opts || {};
        const slides = window.slideElementsList;
        if (!slides || targetIndex < 0 || targetIndex >= slides.length) return;
        if (!isDesktopDeckMode()) {
            const elem = slides[targetIndex];
            if (elem) elem.scrollIntoView({ behavior: isReducedMotion() ? 'auto' : 'smooth', block: 'start' });
            window.currentSlideIndex = targetIndex;
            updateHudActiveState(targetIndex);
            return;
        }
        if (window.isSlideAnimating && !options.instant) return;

        const targetY = getSlideTargetY(targetIndex);
        const startY = window.scrollY;
        const distance = targetY - startY;

        if (options.instant || Math.abs(distance) < 2 || isReducedMotion()) {
            window.scrollTo(0, targetY);
            window.isSlideAnimating = false;
            window.currentSlideIndex = targetIndex;
            updateHudActiveState(targetIndex);
            return;
        }

        window.isSlideAnimating = true;
        lastSlideSwitchTime = performance.now();
        wheelBurstLockUntil = lastSlideSwitchTime + 900;
        const duration = 560;
        const startTime = lastSlideSwitchTime;

        function step(now) {
            const progress = Math.min((now - startTime) / duration, 1);
            window.scrollTo(0, Math.round(startY + distance * easeInOutCubic(progress)));
            if (progress < 1) {
                requestAnimationFrame(step);
            } else {
                window.scrollTo(0, targetY);
                window.isSlideAnimating = false;
                window.currentSlideIndex = targetIndex;
                updateHudActiveState(targetIndex);
            }
        }
        requestAnimationFrame(step);
    }

    function syncSlideIndexToScroll() {
        const slides = window.slideElementsList;
        if (!slides || !slides.length) return;
        const navH = getHeaderHeight();
        const probeY = window.scrollY + navH + Math.min(140, window.innerHeight * 0.25);
        let bestIdx = 0;
        for (let i = 0; i < slides.length; i++) {
            const top = slides[i].getBoundingClientRect().top + window.scrollY;
            if (top <= probeY) bestIdx = i;
        }
        window.currentSlideIndex = bestIdx;
    }

    function hasInnerScrollRoom(target, deltaY) {
        for (let node = target; node && node !== document.body && node !== document.documentElement; node = node.parentElement) {
            const style = getComputedStyle(node);
            if (!/(auto|scroll)/.test(style.overflowY)) continue;
            if (node.scrollHeight <= node.clientHeight + 2) continue;
            if (deltaY > 0 && node.scrollTop + node.clientHeight < node.scrollHeight - 2) return true;
            if (deltaY < 0 && node.scrollTop > 2) return true;
        }
        return false;
    }

    function handleSlideWheel(e) {
        if (!isDesktopDeckMode()) return;
        if (e.ctrlKey || e.metaKey) return;
        if (isModalOpen()) {
            if (!e.target.closest('dialog[open], .app-modal-overlay, [role="dialog"], [aria-modal="true"]')) {
                e.preventDefault();
            }
            return;
        }
        if (e.target.closest('dialog[open], [role="dialog"], [aria-modal="true"], [role="menu"], [role="listbox"], select, textarea')) {
            return;
        }
        if (hasInnerScrollRoom(e.target, e.deltaY)) return;

        // Always prevent continuous free-scroll drift in desktop deck mode
        e.preventDefault();

        const now = performance.now();
        const dir = e.deltaY > 0 ? 1 : (e.deltaY < 0 ? -1 : 0);
        if (!dir || Math.abs(e.deltaY) < 12) return;

        // Touchpad inertia guard: if a burst continues in the same direction within lock window, extend lock slightly
        const sincePrevWheel = now - lastWheelEventTime;
        lastWheelEventTime = now;
        if (window.isSlideAnimating || now < wheelBurstLockUntil) {
            if (dir === lastWheelDirection && sincePrevWheel < 140) {
                wheelBurstLockUntil = Math.max(wheelBurstLockUntil, now + 220);
            }
            return;
        }

        lastWheelDirection = dir;
        const slides = window.slideElementsList;
        if (!slides || !slides.length) return;
        syncSlideIndexToScroll();

        const nextIdx = window.currentSlideIndex + dir;
        if (nextIdx >= 0 && nextIdx < slides.length) {
            goToSlide(nextIdx);
        }
    }

    function handleSlideKeydown(e) {
        if (!isDesktopDeckMode()) return;
        if (isModalOpen() || e.altKey || e.ctrlKey || e.metaKey) return;
        if (e.target.closest('input, textarea, select, button, summary, [contenteditable], [role="dialog"], [aria-modal="true"], [role="menu"], .leaflet-container')) {
            return;
        }
        const dirMap = { ArrowDown: 1, PageDown: 1, ArrowUp: -1, PageUp: -1 };
        if (Object.prototype.hasOwnProperty.call(dirMap, e.key)) {
            e.preventDefault();
            if (window.isSlideAnimating) return;
            syncSlideIndexToScroll();
            const next = window.currentSlideIndex + dirMap[e.key];
            if (next >= 0 && next < window.slideElementsList.length) {
                goToSlide(next);
            }
        } else if (e.key === 'Home' || e.key === 'End') {
            e.preventDefault();
            goToSlide(e.key === 'Home' ? 0 : window.slideElementsList.length - 1);
        }
    }

    function setupSlidePresentationController() {
        window.slideElementsList = Array.from(document.querySelectorAll('.snap-slide, footer.footer'))
            .filter((el, idx, arr) => arr.indexOf(el) === idx);

        syncViewportMetrics();

        const nav = document.querySelector('header.top-navbar');
        if (nav && typeof ResizeObserver === 'function') {
            new ResizeObserver(() => {
                syncViewportMetrics();
                if (isDesktopDeckMode() && !window.isSlideAnimating) {
                    goToSlide(window.currentSlideIndex, { instant: true });
                }
            }).observe(nav);
        }

        window.addEventListener('resize', () => {
            syncViewportMetrics();
            if (isDesktopDeckMode()) {
                goToSlide(window.currentSlideIndex, { instant: true });
            }
        }, { passive: true });

        window.addEventListener('wheel', handleSlideWheel, { passive: false });
        window.addEventListener('keydown', handleSlideKeydown);

        window.addEventListener('scroll', () => {
            if (window.isSlideAnimating) return;
            syncSlideIndexToScroll();
            updateHudActiveState(window.currentSlideIndex);
            if (isDesktopDeckMode()) {
                clearTimeout(scrollSettleTimer);
                scrollSettleTimer = setTimeout(() => {
                    if (!window.isSlideAnimating && isDesktopDeckMode() && !isModalOpen()) {
                        const expected = getSlideTargetY(window.currentSlideIndex);
                        if (Math.abs(window.scrollY - expected) > 4) {
                            window.scrollTo(0, expected);
                        }
                    }
                }, 120);
            }
        }, { passive: true });

        document.querySelectorAll('.hud-dot, .mobile-slide-pill').forEach((btn) => {
            btn.addEventListener('click', (e) => {
                e.preventDefault();
                const idx = parseInt(btn.getAttribute('data-slide'), 10);
                if (!Number.isNaN(idx)) goToSlide(idx);
            });
        });

        document.querySelectorAll('a[href^="#"]').forEach((link) => {
            link.addEventListener('click', (e) => {
                const hash = link.getAttribute('href');
                if (!hash || hash === '#') return;
                const target = document.querySelector(hash);
                if (!target) return;
                const idx = window.slideElementsList.findIndex((s) => s === target || s.contains(target));
                if (idx !== -1) {
                    e.preventDefault();
                    goToSlide(idx);
                }
            });
        });

        // Honor initial hash (e.g. /#regions-section or /#architecture-section)
        if (location.hash && location.hash.length > 1) {
            const hashTarget = document.querySelector(location.hash);
            if (hashTarget) {
                const idx = window.slideElementsList.findIndex((s) => s === hashTarget || s.contains(hashTarget));
                if (idx !== -1) {
                    window.currentSlideIndex = idx;
                    goToSlide(idx, { instant: true });
                }
            }
        }
        updateHudActiveState(window.currentSlideIndex);
    }

    const overviewCache = new Map();
    function overviewData(region, geometry = false) {
        const path = geometry ? 'geometry' : 'historical';
        const url = '/api/analytics/' + path + '?region=' + region + (geometry ? '' : '&include_geometry=false');
        if (!overviewCache.has(url)) {
            overviewCache.set(url, fetch(url).then(response => {
                if (!response.ok) throw new Error(path);
                return response.json();
            }).catch(error => {
                overviewCache.delete(url);
                throw error;
            }));
        }
        return overviewCache.get(url);
    }

    function mountOverview(map) {
        const tabs = document.querySelectorAll('.hero-tabs button');
        const select = document.getElementById('hero-territory');
        const summary = document.getElementById('hero-summary');
        const passport = document.getElementById('hero-passport');
        const analysis = document.getElementById('hero-analysis');
        const palette = ['#e8efea', '#b8d4ce', '#71aea8', '#2c7f84', '#155e75'];
        const key = L.control({position: 'bottomleft'});
        key.onAdd = () => {
            const node = L.DomUtil.create('div', 'hero-key');
            node.append('Меньше ');
            for (const color of palette) {
                const stop = document.createElement('i');
                stop.style.background = color;
                node.append(stop);
            }
            node.append(' Больше');
            node.title = 'Среднегодовая численность населения, чел. Квинтили по региону, Росстат · БД ПМО';
            return node;
        };
        let request = 0, group, selected;
        const fit = () => {
            map.invalidateSize({pan: false});
            if (group) map.fitBounds(group.getBounds(), {padding: [16, 20], animate: false});
        };
        new ResizeObserver(fit).observe(map.getContainer());
        async function render(region) {
            const ticket = ++request;
            if (group) group.remove();
            group = selected = null;
            key.remove();
            for (const button of tabs) button.setAttribute('aria-pressed', String(button.dataset.region === region));
            document.getElementById('hero-region-link').href = '/map/' + region;
            const base = '/analytics?tab=overview&region=' + region + '&indicator=population_avg&year=2024';
            analysis.href = base;
            passport.hidden = select.disabled = true;
            select.replaceChildren(new Option('Загрузка…'));
            summary.textContent = '';
            try {
                const [data, geometry] = await Promise.all([overviewData(region), overviewData(region, true)]);
                if (ticket !== request) return;
                const places = geometry.features.filter(f => f.geojson && !f.geometry_error && f.oktmo)
                    .sort((a, b) => a.name.localeCompare(b.name, 'ru'));
                const value = (code, id = 'population_avg') => data.territories[code]?.indicators?.[id]?.series?.['2024'];
                const values = places.map(f => value(f.oktmo)).filter(Number.isFinite).sort((a,b) => a-b);
                const cuts = palette.slice(1).map((_, i) => values[Math.ceil((i+1)*values.length/5)-1]);
                const fmt = (v, unit) => Number.isFinite(v) ? v.toLocaleString('ru-RU') + ' ' + unit : 'Нет данных';
                const layers = new Map();
                function choose(code) {
                    if (selected) selected.resetStyle();
                    selected = layers.get(code);
                    selected.setStyle({color: '#102d40', weight: 3, fillOpacity: .98}).bringToFront();
                    select.value = code;
                    summary.textContent = fmt(value(code), 'чел.') + ' · ' + fmt(value(code, 'population_density'), 'чел/км²');
                    passport.href = '/map/' + region + '?passport=' + code;
                    analysis.href = base + '&oktmo=' + code;
                    passport.hidden = false;
                }
                select.replaceChildren();
                for (const {geojson, name, oktmo} of places) {
                    const v = value(oktmo);
                    const fillColor = Number.isFinite(v) ? palette[cuts.filter(c => v > c).length] : '#a9b1b8';
                    const label = document.createElement('span');
                    label.textContent = name + ' · ' + fmt(v, 'чел.');
                    layers.set(oktmo, L.geoJSON(geojson, {style: {color: '#466571', weight: 1, fillColor, fillOpacity: .87}})
                        .bindTooltip(label, {sticky: true}).on('click', () => choose(oktmo)));
                    select.add(new Option(name, oktmo));
                }
                if (!places.length) throw new Error('geometry');
                select.disabled = false;
                select.onchange = () => choose(select.value);
                group = L.featureGroup([...layers.values()]).addTo(map);
                key.addTo(map);
                fit();
                choose((places.find(f => value(f.oktmo) === values.at(-1)) || places[0]).oktmo);
            } catch (_) {
                if (ticket !== request) return;
                select.disabled = true;
                select.replaceChildren(new Option('Карта недоступна'));
                summary.textContent = 'Для повторной загрузки выберите регион ещё раз.';
            }
        }
        for (const button of tabs) button.addEventListener('click', () => render(button.dataset.region));
        render('rostov');
    }

    function initHeroBackgroundMap() {
        const container = document.getElementById('hero-map');
        if (!container || typeof window.L === 'undefined') return;
        try {
            heroMapInstance = window.L.map(container, {
                center: [46.5, 40.2],
                zoom: 6,
                zoomSnap: 0.1,
                zoomControl: true,
                attributionControl: true,
                scrollWheelZoom: false,
                dragging: true,
                touchZoom: true,
                doubleClickZoom: false,
                boxZoom: false,
                keyboard: true,
            });
            const setTiles = () => {
                const isDark = document.documentElement.getAttribute('data-theme') === 'dark';
                const cartoUrl = `/tiles/carto/${isDark ? 'dark_all' : 'light_all'}/{z}/{x}/{y}.png`;
                const esriUrl = isDark
                    ? 'https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Dark_Gray_Base/MapServer/tile/{z}/{y}/{x}'
                    : 'https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Light_Gray_Base/MapServer/tile/{z}/{y}/{x}';
                if (heroTileLayer) {
                    heroMapInstance.removeLayer(heroTileLayer);
                    heroTileLayer = null;
                }
                let switched = false;
                const cartoLayer = window.L.tileLayer(cartoUrl, {
                    maxZoom: 12,
                    attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors &copy; <a href="https://carto.com/attributions">CARTO</a>',
                });
                cartoLayer.on('tileerror', () => {
                    if (switched || heroTileLayer !== cartoLayer || !heroMapInstance) return;
                    switched = true;
                    if (heroMapInstance.hasLayer(cartoLayer)) {
                        heroMapInstance.removeLayer(cartoLayer);
                    }
                    heroTileLayer = window.L.tileLayer(esriUrl, {
                        maxZoom: 12,
                        attribution: 'Tiles &copy; Esri &mdash; Esri, DeLorme, NAVTEQ',
                    }).addTo(heroMapInstance);
                });
                heroTileLayer = cartoLayer.addTo(heroMapInstance);
            };
            setTiles();
            mountOverview(heroMapInstance);
            new MutationObserver(setTiles).observe(document.documentElement, {
                attributes: true,
                attributeFilter: ['data-theme'],
            });
        } catch (_) {}
    }

    function initRegionSearch() {
        const input = document.getElementById('searchInput');
        const grid = document.getElementById('regionsGrid');
        const empty = document.getElementById('emptyState');
        if (!input || !grid) return;
        input.addEventListener('input', () => {
            const q = input.value.trim().toLowerCase().replace(/ё/g, 'е');
            const cards = grid.querySelectorAll('.region-card');
            let visible = 0;
            cards.forEach((card) => {
                const hay = (
                    (card.getAttribute('data-name') || '') + ' ' +
                    (card.getAttribute('data-tags') || '') + ' ' +
                    card.textContent
                ).toLowerCase().replace(/ё/g, 'е');
                const match = !q || hay.includes(q);
                card.style.display = match ? '' : 'none';
                if (match) visible += 1;
            });
            if (empty) empty.style.display = visible === 0 ? 'block' : 'none';
        });
    }

    async function loadHomeSummary() {
        const set = (id, val) => {
            const el = document.getElementById(id);
            if (el && val !== undefined && val !== null) el.textContent = String(val);
        };
        try {
            const res = await fetch('/api/stats/overview', { credentials: 'same-origin' });
            if (res.ok) {
                const d = await res.json();
                set('home-maps-count', d.available_maps ?? 2);
                set('home-passports-count', d.municipal_passports ?? 99);
                set('home-terms-count', d.dictionary_terms ?? '—');
                if (d.dictionary_terms) {
                    const dt = document.getElementById('home-dict-total');
                    if (dt) dt.textContent = `${d.dictionary_terms} терминов`;
                }
            }
        } catch (_) {}
        try {
            const vRes = await fetch('/api/stats/visits', { credentials: 'same-origin' });
            if (vRes.ok) {
                const v = await vRes.json();
                if (typeof v.visits === 'number' && v.visits >= 0) {
                    const badge = document.getElementById('site-visits-badge');
                    const val = document.getElementById('site-visits-value');
                    if (badge && val) {
                        val.textContent = v.visits.toLocaleString('ru-RU');
                        badge.style.display = '';
                    }
                }
            }
        } catch (_) {}
    }

    async function loadTermOfTheDay() {
        try {
            const res = await fetch('/api/dictionary/term-of-the-day', { credentials: 'same-origin' });
            if (!res.ok) return;
            const data = await res.json();
            if (typeof data.total_terms === 'number' && data.total_terms > 0) {
                const tc = document.getElementById('home-terms-count');
                if (tc && (!tc.textContent || tc.textContent.trim() === '—')) {
                    tc.textContent = String(data.total_terms);
                }
                const dt = document.getElementById('home-dict-total');
                if (dt) dt.textContent = `${data.total_terms} терминов`;
            }
            const t = data.term || data;
            const termTitle = t && (t.title || t.term);
            if (!termTitle) return;
            const titleEl = document.getElementById('home-totd-title');
            const defEl = document.getElementById('home-totd-def');
            const catEl = document.getElementById('home-totd-cat');
            const linkEl = document.getElementById('home-totd-link');
            if (titleEl) titleEl.textContent = termTitle;
            if (defEl) defEl.textContent = t.short_def || t.short_definition || t.definition || '';
            if (catEl) catEl.textContent = t.category_name || t.category_label || t.category || '';
            if (linkEl && t.slug) linkEl.href = `/dictionary?term=${encodeURIComponent(t.slug)}`;
        } catch (_) {}
    }

    // Use the same boundaries as the interactive map, without another tile layer.
    async function drawRegionPreview(container) {
        const region = container.dataset.preview;
        try {
            const {features} = await overviewData(region, true);
            const ns = 'http://www.w3.org/2000/svg';
            const svg = document.createElementNS(ns, 'svg');
            const bounds = L.bounds([]);
            for (const {geojson, oktmo, geometry_error} of features) {
                if (!geojson || geometry_error) continue;
                const shape = geojson.geometry || geojson;
                const polygons = shape.type === 'Polygon' ? [shape.coordinates] : shape.coordinates;
                const path = document.createElementNS(ns, 'path');
                const rings = polygons.flatMap(polygon => polygon.map(ring => {
                    const points = ring.map(([x, y]) => {
                        const point = L.CRS.EPSG3857.latLngToPoint(L.latLng(y, x), 6);
                        bounds.extend(point);
                        return point.x.toFixed(1) + ',' + point.y.toFixed(1);
                    });
                    return 'M' + points.join('L') + 'Z';
                }));
                path.setAttribute('d', rings.join(''));
                path.setAttribute('fill-rule','evenodd');
                if (['60701000','03701000'].includes(oktmo)) path.classList.add('capital');
                svg.append(path);
            }
            if (!bounds.isValid()) throw new Error('Empty region');
            svg.setAttribute('viewBox', [bounds.min.x-3,bounds.min.y-3,bounds.getSize().x+6,bounds.getSize().y+6].join(' '));
            container.replaceChildren(svg);
        } catch (_) {
            container.hidden = true;
        }
    }

    let sampleRequest = 0;
    async function loadPassportShowcase() {
        const choice = document.getElementById('ps-choice');
        const [region, code] = choice.value.split(':');
        const request = ++sampleRequest;
        choice.parentElement.querySelector('[role=status]')?.remove();
        document.getElementById('passport-showcase-card').hidden = false;
        try {
            const data = await overviewData(region);
            if (request !== sampleRequest) return;
            const sample = data.territories[code];
            if (!sample) throw new Error('Missing passport');
            document.getElementById('ps-map').href = '/map/' + region + '?passport=' + code;
            const titleEl = document.getElementById('ps-title');
            const subEl = document.getElementById('ps-subtitle');
            const srcEl = document.getElementById('ps-source');
            const kpisEl = document.getElementById('ps-kpis');
            if (titleEl) titleEl.textContent = sample.name || 'Муниципальное образование';
            if (subEl) subEl.textContent = `ОКТМО: ${sample.oktmo || '—'} · ${region === 'rostov' ? 'Ростовская область' : 'Краснодарский край'}`;
            if (srcEl) srcEl.textContent = 'Источник: БД ПМО Росстата (официальные муниципальные ряды)';

            const popEntry = (sample.indicators && sample.indicators.population_avg) || {};
            const series = popEntry.series || popEntry;
            const years = Object.keys(series).filter((y) => Number(y) >= 2010 && series[y] !== null).sort();
            const vals = years.map((y) => Number(series[y]));
            if (/^\d{8}$/.test(sample.oktmo)) {
                for (const tab of ['compare','timeline']) {
                    const params = new URLSearchParams({tab, region, oktmo:sample.oktmo, indicator:'population_avg'});
                    if (years.length) params.set('year', years.at(-1));
                    document.getElementById('ps-' + tab).href = '/analytics?' + params;
                }
            }
            const latestVal = vals.length ? vals[vals.length - 1] : null;
            const area = sample.area_km2 ? Number(sample.area_km2) : null;
            const density = sample.indicators.population_density?.series?.[years.at(-1)] ?? null;

            if (kpisEl) {
                const fmt = (v, unit) => v != null && Number.isFinite(v) ? `${Math.round(v).toLocaleString('ru-RU')} ${unit}` : 'Нет данных';
                kpisEl.innerHTML = `
                    <div class="passport-demo-kpi"><div class="passport-demo-kpi-lbl">Площадь</div><div class="passport-demo-kpi-val">${area ? `${area.toLocaleString('ru-RU', { maximumFractionDigits: 1 })} км²` : 'Нет данных'}</div></div>
                    <div class="passport-demo-kpi"><div class="passport-demo-kpi-lbl">Население (${years[years.length - 1] || '—'})</div><div class="passport-demo-kpi-val">${fmt(latestVal, 'чел.')}</div></div>
                    <div class="passport-demo-kpi"><div class="passport-demo-kpi-lbl">Плотность</div><div class="passport-demo-kpi-val">${Number.isFinite(density) ? `${density.toLocaleString('ru-RU', { maximumFractionDigits: 1 })} чел/км²` : 'Нет данных'}</div></div>
                    <div class="passport-demo-kpi"><div class="passport-demo-kpi-lbl">Ряд наблюдений</div><div class="passport-demo-kpi-val">${years.length ? `${years[0]}–${years[years.length - 1]}` : '—'}</div></div>
                `;
            }

            const canvas = document.getElementById('ps-demo-chart');
            if (canvas && typeof window.Chart !== 'undefined' && years.length) {
                if (passportChart) {
                    passportChart.destroy();
                    passportChart = null;
                }
                const axisLabels = {
                    color: () => getComputedStyle(document.documentElement).getPropertyValue('--ga-text-muted').trim(),
                    font: { size: window.innerWidth >= 1800 ? 15 : 12 },
                };
                passportChart = new window.Chart(canvas.getContext('2d'), {
                    type: 'line',
                    data: {
                        labels: years,
                        datasets: [{
                            label: 'Население, чел.',
                            data: vals,
                            borderColor: () => getComputedStyle(document.documentElement).getPropertyValue('--ga-primary').trim(),
                            backgroundColor: 'rgba(44, 127, 132, 0.15)',
                            borderWidth: 2.5,
                            fill: true,
                            tension: 0.25,
                            pointRadius: 2.5,
                        }],
                    },
                    options: {
                        responsive: true,
                        maintainAspectRatio: false,
                        plugins: { legend: { display: false } },
                        scales: {
                            x: { ticks: { ...axisLabels, maxTicksLimit: 6 } },
                            y: { ticks: { ...axisLabels, maxTicksLimit: 5 } },
                        },
                    },
                });
            }
        } catch (_) {
            if (request !== sampleRequest) return;
            const card = document.getElementById('passport-showcase-card');
            card.hidden = true;
            choice.parentElement.querySelector('[role=status]')?.remove();
            const status = document.createElement('span');
            status.setAttribute('role','status');
            status.textContent = 'Пример недоступен. Выберите другую территорию.';
            choice.after(status);
        }
    }

    const ROLE_LABELS = {
        student: 'Студент',
        teacher: 'Преподаватель',
        dean: 'Деканат',
        admin: 'Администратор',
    };

    async function openStudentProfileModal() {
        const modal = document.getElementById('student-dashboard-modal');
        if (!modal) return;
        let user = null;
        try {
            const res = await fetch('/api/auth/me', { credentials: 'same-origin', cache: 'no-store' });
            if (res.ok) {
                const data = await res.json();
                user = data && data.user;
            }
        } catch (_) {}
        if (!user) {
            location.href = '/login';
            return;
        }
        const nameEl = document.getElementById('sdm-user-name');
        const roleEl = document.getElementById('sdm-role-pill');
        const metaEl = document.getElementById('sdm-user-meta');
        const adminLink = document.getElementById('sdm-admin-link');
        if (nameEl) nameEl.textContent = user.full_name || user.name || 'Пользователь';
        if (roleEl) roleEl.textContent = ROLE_LABELS[user.role] || 'Пользователь';
        if (metaEl) metaEl.textContent = [user.group, user.email].filter(Boolean).join(' · ');
        if (adminLink) adminLink.hidden = user.role !== 'admin';
        modal.querySelectorAll('[data-sdm-student]').forEach(link => { link.hidden = user.role !== 'student'; });
        modal.hidden = false;
        modal.style.display = 'flex';
        document.body.classList.add('modal-open');
        document.getElementById('sdm-close-btn')?.focus();
    }

    function closeStudentProfileModal() {
        const modal = document.getElementById('student-dashboard-modal');
        if (!modal) return;
        modal.style.display = 'none';
        document.body.classList.remove('modal-open');
        const badge = document.getElementById('student-profile-badge');
        if (badge && !badge.hidden) badge.focus();
    }

    async function logoutStudent() {
        try {
            await fetch('/api/auth/logout', { method: 'POST', credentials: 'same-origin' });
        } catch (_) {}
        try {
            localStorage.removeItem('sfeduStudent');
        } catch (_) {}
        closeStudentProfileModal();
        if (typeof window.syncGeoAtlasHeaderAuth === 'function') {
            window.syncGeoAtlasHeaderAuth(null);
        }
        const authBtn = document.getElementById('auth-top-btn');
        const profileBadge = document.getElementById('student-profile-badge');
        const notifLink = document.getElementById('ga-notification-link');
        const notifCount = document.getElementById('ga-notification-count');
        if (authBtn) { authBtn.hidden = false; authBtn.style.removeProperty('display'); }
        if (profileBadge) profileBadge.hidden = true;
        if (notifLink) notifLink.hidden = true;
        if (notifCount) notifCount.hidden = true;
    }

    function initProfileModalEvents() {
        const modal = document.getElementById('student-dashboard-modal');
        if (!modal) return;
        document.getElementById('sdm-close-btn')?.addEventListener('click', closeStudentProfileModal);
        document.getElementById('sdm-dismiss-btn')?.addEventListener('click', closeStudentProfileModal);
        document.getElementById('sdm-logout-btn')?.addEventListener('click', logoutStudent);
        modal.addEventListener('click', (e) => {
            if (e.target === modal) closeStudentProfileModal();
        });
        document.addEventListener('keydown', (e) => {
            if (e.key === 'Escape' && modal.style.display !== 'none') {
                e.preventDefault();
                closeStudentProfileModal();
            }
        });
    }

    window.openStudentProfileModal = openStudentProfileModal;
    window.openStudentDashboardModal = openStudentProfileModal;
    window.closeStudentProfileModal = closeStudentProfileModal;
    window.closeStudentDashboardModal = closeStudentProfileModal;
    window.logoutStudent = logoutStudent;
    window.goToSlide = goToSlide;
    window.setupSlidePresentationController = setupSlidePresentationController;

    document.addEventListener('DOMContentLoaded', () => {
        setupSlidePresentationController();
        initProfileModalEvents();
        initHeroBackgroundMap();
        initRegionSearch();
        loadHomeSummary();
        loadTermOfTheDay();
        const previews = new IntersectionObserver(entries => {
            for (const entry of entries) {
                if (!entry.isIntersecting) continue;
                previews.unobserve(entry.target);
                drawRegionPreview(entry.target);
            }
        }, {rootMargin:'180px'});
        document.querySelectorAll('.regional-preview').forEach(node => previews.observe(node));
        document.getElementById('ps-choice').addEventListener('change', loadPassportShowcase);
        loadPassportShowcase();
    });
})();
