(function () {
    'use strict';

    const REGION_TITLES = { rostov: 'Ростовская область', krasnodar: 'Краснодарский край' };
    const REGION_CENTERS = { rostov: [41.0, 47.4], krasnodar: [39.1, 45.2] };
    const BASEMAP_LIGHT = 'https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Light_Gray_Base/MapServer/tile/{z}/{y}/{x}';
    const BASEMAP_DARK = 'https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Dark_Gray_Base/MapServer/tile/{z}/{y}/{x}';
    const EMPTY_FC = { type: 'FeatureCollection', features: [] };

    const ws = window.GeoAtlasWorkspace;
    const LAYER_DEFS = [
        { id: 'boundaries', group: 'admin', title: 'Муниципальные границы', kind: 'vector', defaultOn: true, opacity: 0.85, legend: [['#1D4ED8', 'Границы МО (OSM ODbL 1.0)']] },
        { id: 'centers', group: 'admin', title: 'Административные центры', kind: 'vector', defaultOn: true, opacity: 1.0, legend: [['#FFFFFF', 'Административные центры']] },
        { id: 'settlements', group: 'settlements', title: 'Населённые пункты', kind: 'lazy-geo', defaultOn: false, opacity: 0.9, legend: [['#0F766E', 'Населённые пункты (OSM)']] },
        { id: 'rivers', group: 'hydro_osm', title: 'Реки', kind: 'lazy-hydro', defaultOn: true, opacity: 0.85, legend: [['#0284C7', 'Речная сеть']] },
        { id: 'water', group: 'hydro_osm', title: 'Водоёмы', kind: 'lazy-hydro', defaultOn: true, opacity: 0.65, legend: [['#3B82F6', 'Водоёмы']] },
        { id: 'basins', group: 'hydrology', title: 'Водосборы HydroBASINS · локальный ресурс', kind: 'hydro-basins', defaultOn: false, opacity: 0.3, legend: [['#0D9488', 'Бассейны уровня 6 (HydroSHEDS v1)']] },
        { id: 'stats', group: 'statistics', title: 'Муниципальная статистика (население)', kind: 'stat', defaultOn: false, opacity: 0.65, legend: [['#1E3A8A', 'Меньше'], ['#0EA5E9', 'Средне'], ['#F59E0B', 'Больше']] },
        { id: 'hypsometric', group: 'terrain', title: 'Абсолютные высоты (гипсометрия)', kind: 'terrain-raster', defaultOn: false, opacity: 0.75, legend: [['#1a528f', '<0 м'], ['#71a873', '100–300 м'], ['#b47d56', '1000+ м'], ['#eeefeb', '3000+ м']] },
        { id: 'slope', group: 'terrain', title: 'Крутизна склонов (°)', kind: 'terrain-derived', defaultOn: false, opacity: 0.75, legend: [['#d1fae5', '0–5°'], ['#fde047', '5–15°'], ['#fb923c', '15–25°'], ['#ef4444', '≥25°']] },
        { id: 'aspect', group: 'terrain', title: 'Экспозиция склонов', kind: 'terrain-derived', defaultOn: false, opacity: 0.75, legend: [['#ef4444', 'С'], ['#eab308', 'В'], ['#06b6d4', 'Ю'], ['#8b5cf6', 'З'], ['#94a3b8', 'Плоские']] },
        { id: 'tri', group: 'terrain', title: 'Неоднородность рельефа (TRI)', kind: 'terrain-derived', defaultOn: false, opacity: 0.75, legend: [['#f8fafc', '0 м'], ['#f97316', '50 м'], ['#581c87', '≥150 м']] },
        { id: 'relief', group: 'terrain', title: 'Локальный перепад высот (5×5)', kind: 'terrain-derived', defaultOn: false, opacity: 0.75, legend: [['#ecfdf5', '0 м'], ['#facc15', '150 м'], ['#7f1d1d', '≥400 м']] },
        { id: 'contours', group: 'terrain', title: 'Горизонтали (MVT z8–z12)', kind: 'contours', defaultOn: false, opacity: 0.85, legend: [['#4A2511', 'Основные горизонтали'], ['#7C4A2D', 'Промежуточные']] },
        { id: 'spotHeights', group: 'terrain', title: 'Высотные отметки (DSM)', kind: 'spots', defaultOn: false, opacity: 1.0, legend: [['#B45309', 'Отметки высот DSM (м)']] },
        { id: 'worldcover', group: 'landcover', title: 'Земной покров ESA WorldCover 2021', kind: 'wc', defaultOn: false, opacity: 0.75, legend: [['#006400', 'Деревья'], ['#ffff4c', 'Травы'], ['#f096ff', 'Пашня'], ['#fa0000', 'Застройка'], ['#0064c8', 'Водоёмы']] },
        { id: 'sentinel', group: 'satellite', title: 'Sentinel-2 NDVI · пилот, весна 2025', kind: 'sentinel', defaultOn: false, opacity: 0.75, legend: [['#313695', 'NDVI −1'], ['#f7f7f7', '0'], ['#006837', '+1; вне участка / облака — NoData']] },
    ];

    const SCENARIOS = [
        {
            id: 'compare_plain_mountain',
            title: '1. Равнинный и горный муниципалитеты',
            goal: 'Сравнить природные условия, земной покров и социально-экономические показатели Азовского района (Ростовская обл.) и г.-к. Сочи (Краснодарский край).',
            steps: ['Нажмите «Запустить сценарий» — оба МО добавятся в панель сравнения.', 'Изучите разницу средней высоты, уклонов и структуры WorldCover 2021.', 'Откройте полные паспорта МО для проверки демографии и экономики.'],
            explain: 'Равнинный Азовский район характеризуется преобладанием пашни (~69%) и пологих склонов (<1°), тогда как горный Сочи — высокой лесистостью, крутыми склонами (>15°) и значительным перепадом высот.',
            action: 'compare',
        },
        {
            id: 'territory_dem_wc',
            title: '2. Земной покров и рельеф участка',
            goal: 'Выполнить зональный анализ произвольного полигона на стыке предгорий Краснодарского края по численным DEM-тайлам и ESA WorldCover 2021.',
            steps: ['Сценарий включит слои «Абсолютные высоты» и «Земной покров», переключится на Краснодарский край.', 'Добавится учебный полигон и запустится его зональный анализ.', 'Проверьте распределение высот, крутизны склонов и долю классов покрова.'],
            explain: 'Все высотные показатели декодируются напрямую из численных Terrarium PNG, а уклоны вычисляются по формуле Хорна (1981), без оценки по цветам иллюстративных карт.',
            action: 'analyze',
        },
        {
            id: 'settlements_buffer',
            title: '3. Населённые пункты и буферная зона',
            goal: 'Оценить размещение населённых пунктов и расстояние до административных центров вокруг выбранного объекта в пределах буфера 10 км.',
            steps: ['Включаются слои «Населённые пункты» и «Реки» в Ростовской области.', 'Создаётся точка и метрический буфер радиусом 10 000 м в проекции Альберса.', 'Выполняется пространственный анализ охвата населённых пунктов.'],
            explain: 'Буфер строится в равновеликой проекции Альберса без искажений Web Mercator, а расстояния до ближайших центров считаются по эллипсоиду WGS84 (Винсенти).',
            action: 'buffer',
        },
    ];

    const _urlParams = new URLSearchParams(location.search);
    const _isPinned = Boolean(_urlParams.has('assignment') || _urlParams.has('project'));
    const _ctxRes = ws?.context
        ? ws.context.resolve('laboratory', { defaults: { region: 'rostov' }, pinned: _isPinned })
        : { context: { region: ['rostov', 'krasnodar'].includes(_urlParams.get('region')) ? _urlParams.get('region') : 'rostov', oktmo: _urlParams.get('oktmo') || '', layer: _urlParams.get('layer') || '' }, notice: null };
    const _urlRegion = ['rostov', 'krasnodar'].includes(_ctxRes.context.region) ? _ctxRes.context.region : undefined;
    const _savedWs = (ws && !_isPinned) ? ws.state.load('laboratory', { region: 'rostov' }, _urlRegion ? { region: _urlRegion } : {}) : { region: _urlRegion || 'rostov' };
    const _requestedLayer = !_isPinned ? (_ctxRes.context.layer || '') : '';
    const _requestedOktmo = !_isPinned && /^\d{8}$/.test(_ctxRes.context.oktmo || '') ? _ctxRes.context.oktmo : '';

    const state = {
        region: ['rostov', 'krasnodar'].includes(_savedWs.region) ? _savedWs.region : 'rostov',
        mode: _savedWs.mode === '3d' ? '3d' : '2d',
        selectedOktmo: _requestedOktmo,
        map: null,
        adapter: null,
        ready: false,
        layers: LAYER_DEFS.map((d) => ({
            ...d,
            visible: _requestedLayer && d.id === _requestedLayer
                ? true
                : (_savedWs.layers && _savedWs.layers[d.id] !== undefined ? !!_savedWs.layers[d.id] : d.defaultOn),
        })),
        availability: { hydro: false, sentinel: false, terrain: {} },
        bundles: {},
        bundlePending: {},
        terrainMeta: {},
        terrainMetaPending: {},
        spotMarkers: [],
        drawTool: null,
        drawCoords: [],
        vertexEdit: false,
        vertexMarkers: [],
        objects: [],
        history: [],
        selectedObjId: null,
        hydroBasinId: null,
        lastAnalysis: null,
        compareItems: [],
        lastCompare: null,
        charts: [],
        user: null,
        activeProjectId: null,
        assignmentContext: null,
        assignmentApplied: false,
        requestedProjectId: null,
        abortCtrl: null,
        regionSeq: 0,
        regionAbort: null,
        cmpAbort: null,
        cmpSeq: 0,
        bufferBusy: false,
        saving: false,
        dirty: false,
    };
    const pageAbort = new AbortController();

    const $ = (id) => document.getElementById(id);

    function setTabNotice(id, msg) {
        const box = $(id);
        if (!box) return;
        box.textContent = msg || '';
        box.hidden = !msg;
    }

    function clampNumericInput(el, min, max, fallback) {
        if (!el) return fallback;
        const raw = Number(el.value);
        const clamped = Number.isFinite(raw) ? Math.max(min, Math.min(max, raw)) : fallback;
        el.value = String(clamped);
        return clamped;
    }

    function escapeHtml(v) {
        return String(v == null ? '' : v).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
    }

    function currentTheme() {
        return document.documentElement.getAttribute('data-theme') === 'dark' ? 'dark' : 'light';
    }

    function fmtNum(v, d = 2) {
        if (v === null || v === undefined || !Number.isFinite(Number(v))) return 'Нет данных';
        return new Intl.NumberFormat('ru-RU', { maximumFractionDigits: d }).format(Number(v));
    }

    function geodesicDest(latDeg, lonDeg, bearingDeg, distM) {
        const R = 6371007.18;
        const dr = distM / R;
        const br = bearingDeg * Math.PI / 180;
        const lat1 = latDeg * Math.PI / 180;
        const lon1 = lonDeg * Math.PI / 180;
        const lat2 = Math.asin(Math.sin(lat1) * Math.cos(dr) + Math.cos(lat1) * Math.sin(dr) * Math.cos(br));
        const lon2 = lon1 + Math.atan2(Math.sin(br) * Math.sin(dr) * Math.cos(lat1), Math.cos(dr) - Math.sin(lat1) * Math.sin(lat2));
        return [lon2 * 180 / Math.PI, lat2 * 180 / Math.PI];
    }

    function makeCirclePolygon(lon, lat, radiusM, steps = 48) {
        const ring = [];
        for (let i = 0; i <= steps; i++) {
            ring.push(geodesicDest(lat, lon, (i * 360) / steps, radiusM));
        }
        return { type: 'Polygon', coordinates: [ring] };
    }

    function loadChartJs() {
        if (window.Chart) return Promise.resolve();
        return new Promise((resolve, reject) => {
            const s = document.createElement('script');
            s.src = 'https://cdn.jsdelivr.net/npm/chart.js@4.4.3/dist/chart.umd.min.js';
            s.onload = resolve;
            s.onerror = () => reject(new Error('Chart.js не загрузился'));
            document.head.appendChild(s);
        });
    }

    function destroyCharts() {
        state.charts.forEach((c) => { try { c.destroy(); } catch (_) {} });
        state.charts = [];
        if (ws) {
            ['lab-chart-elev', 'lab-chart-slope', 'lab-chart-wc', 'lab-chart-cmp'].forEach((id) => ws.detachChartDataTable(id));
        }
    }

    function setNotice(msg) {
        const box = $('lab-layers-notice');
        if (!box) return;
        box.textContent = msg || '';
        box.hidden = !msg;
    }

    function selectHydroBasin(event) {
        const id = Number(event.features?.[0]?.properties?.id);
        if (Number.isSafeInteger(id)) { state.hydroBasinId = id; setNotice(`Выбран водосбор HYBAS ${id}. Нарисуйте полигон и запустите анализ пересечения.`); }
    }

    function initMap() {
        const theme = currentTheme();
        state.map = new maplibregl.Map({
            container: 'lab-map',
            style: {
                version: 8,
                sources: {
                    basemap: {
                        type: 'raster',
                        tiles: [theme === 'dark' ? BASEMAP_DARK : BASEMAP_LIGHT],
                        tileSize: 256,
                        attribution: 'Tiles © Esri',
                    },
                    'lab-muni-data': { type: 'geojson', data: EMPTY_FC },
                    'lab-centers-data': { type: 'geojson', data: EMPTY_FC },
                    'lab-user-data': { type: 'geojson', data: EMPTY_FC },
                    'lab-draw-preview': { type: 'geojson', data: EMPTY_FC },
                },
                layers: [
                    { id: 'basemap', type: 'raster', source: 'basemap' },
                    { id: 'lab-stats', type: 'fill', source: 'lab-muni-data', layout: { visibility: 'none' }, paint: { 'fill-color': '#3B82F6', 'fill-opacity': 0.55 } },
                    { id: 'lab-boundaries', type: 'line', source: 'lab-muni-data', paint: { 'line-color': '#1D4ED8', 'line-width': 1.3, 'line-opacity': 0.85 } },
                    { id: 'lab-centers', type: 'circle', source: 'lab-centers-data', paint: { 'circle-radius': 4, 'circle-color': '#FFFFFF', 'circle-stroke-color': '#1D4ED8', 'circle-stroke-width': 1.6 } },
                    { id: 'lab-user-fill', type: 'fill', source: 'lab-user-data', filter: ['==', '$type', 'Polygon'], paint: { 'fill-color': ['coalesce', ['get', 'color'], '#2563EB'], 'fill-opacity': 0.25 } },
                    { id: 'lab-user-line', type: 'line', source: 'lab-user-data', filter: ['!=', '$type', 'Point'], paint: { 'line-color': ['coalesce', ['get', 'color'], '#2563EB'], 'line-width': 2.6 } },
                    { id: 'lab-user-pts', type: 'circle', source: 'lab-user-data', filter: ['==', '$type', 'Point'], paint: { 'circle-radius': 6, 'circle-color': ['coalesce', ['get', 'color'], '#2563EB'], 'circle-stroke-color': '#FFFFFF', 'circle-stroke-width': 2 } },
                    { id: 'lab-draw-line', type: 'line', source: 'lab-draw-preview', paint: { 'line-color': '#F59E0B', 'line-width': 2, 'line-dasharray': [2, 2] } },
                ],
            },
            center: REGION_CENTERS[state.region],
            zoom: 6.7,
            pitch: 0,
            minZoom: 4,
            maxZoom: 13,
            preserveDrawingBuffer: true,
            attributionControl: false,
        });
        state.map.addControl(new maplibregl.AttributionControl({
            compact: false,
            customAttribution: 'OpenStreetMap, ODbL 1.0 · Copernicus DEM GLO-30 · ESA WorldCover · Росстат',
        }), 'bottom-right');
        state.map.addControl(new maplibregl.ScaleControl({ maxWidth: 110, unit: 'metric' }), 'bottom-right');

        state.map.on('load', async () => {
            state.adapter = ws ? ws.adaptMap(state.map) : null;
            await loadRegion(state.region);
            window.GeoAtlasTelemetry?.open(`laboratory:${state.region}`);
            if (_savedWs.center && Array.isArray(_savedWs.center) && _savedWs.center.length === 2 && !_urlParams.get('oktmo') && !_urlRegion) {
                state.map.jumpTo({ center: _savedWs.center, zoom: Number(_savedWs.zoom || 6.7), pitch: state.mode === '3d' ? 45 : 0 });
            }
            if (!_isPinned && _requestedOktmo) {
                await focusOktmo(_requestedOktmo);
            }
            state.ready = true;
            window._labReady = true;
            updateStatusBar();
            if (state.assignmentContext) await applyAssignmentContext();
            if (state.requestedProjectId) await openProject(state.requestedProjectId);
        });
        state.map.on('moveend', saveWsState);
        state.map.on('mousemove', (e) => {
            const c = $('lab-status-coords');
            if (c) c.textContent = `Курсор: ${e.lngLat.lat.toFixed(5)}° с. ш., ${e.lngLat.lng.toFixed(5)}° в. д.`;
        });
        state.map.on('zoom', updateStatusBar);
        state.map.on('click', onMapClick);
    }

    function updateStatusBar() {
        const zEl = $('lab-status-zoom');
        if (zEl && state.map) zEl.textContent = `Масштаб: z${state.map.getZoom().toFixed(1)} · Наклон: ${Math.round(state.map.getPitch())}°`;
    }

    async function ensureBundle(region) {
        if (state.bundles[region]) return state.bundles[region];
        if (!state.bundlePending[region]) {
            state.bundlePending[region] = fetch(`/api/analytics/historical?region=${encodeURIComponent(region)}`)
                .then((res) => {
                    if (!res.ok) throw new Error(`HTTP ${res.status}`);
                    return res.json();
                })
                .then((data) => {
                    state.bundles[region] = data;
                    return data;
                })
                .finally(() => { delete state.bundlePending[region]; });
        }
        return state.bundlePending[region];
    }

    async function loadRegion(region) {
        const seq = ++state.regionSeq;
        state.regionAbort?.abort();
        const controller = state.regionAbort = new AbortController();
        state.region = region;
        state.hydroBasinId = null;
        if ($('lab-region')) $('lab-region').value = region;
        const query = 'region=' + encodeURIComponent(region);
        $('lab-terrain').href = '/maps3d?view=terrain&' + query;
        $('lab-cover').href = '/analytics?tab=land-cover&' + query;
        $('lab-satellite').href = '/remote-sensing?' + query;
        $('lab-hydrology').hidden = true;
        $('lab-hydrology').removeAttribute('href');
        setNotice('');
        clearTerrainSources();
        const bundle = await ensureBundle(region);
        if (seq !== state.regionSeq) return;
        if (state.selectedOktmo && !bundle.features.some(f => f.oktmo === state.selectedOktmo))
            state.selectedOktmo = '';
        const fc = {
            type: 'FeatureCollection',
            features: (bundle.features || []).map((f) => {
                const popSeries = (((bundle.territories || {})[f.oktmo] || {}).indicators || {}).population_avg?.series || {};
                const yrs = Object.keys(popSeries).filter((y) => popSeries[y] != null).sort();
                const pop = yrs.length ? Number(popSeries[yrs[yrs.length - 1]]) : null;
                return { type: 'Feature', properties: { oktmo: f.oktmo, name: f.name, pop }, geometry: f.geojson };
            }),
        };
        state.map.getSource('lab-muni-data')?.setData(fc);
        const centersFc = {
            type: 'FeatureCollection',
            features: (bundle.centers || []).filter((c) => c.lat != null && c.lon != null).map((c) => ({
                type: 'Feature',
                properties: { name: c.name },
                geometry: { type: 'Point', coordinates: [c.lon, c.lat] },
            })),
        };
        state.map.getSource('lab-centers-data')?.setData(centersFc);
        state.map.setPaintProperty('lab-stats', 'fill-color', [
            'case',
            ['==', ['get', 'pop'], null], '#9CA3AF',
            ['interpolate', ['linear'], ['get', 'pop'], 10000, '#1E3A8A', 60000, '#0EA5E9', 250000, '#F59E0B'],
        ]);
        if (bundle.bounds) {
            state.map.fitBounds([[bundle.bounds[0][1], bundle.bounds[0][0]], [bundle.bounds[1][1], bundle.bounds[1][0]]], { padding: 40, duration: 400 });
        }
        await syncActiveLayers(seq, controller.signal);
        if (seq !== state.regionSeq) return;
        await refreshLayerAvailability(region, seq);
        if (seq !== state.regionSeq) return;
        populateCompareSelect();
        saveWsState();
    }

    function saveWsState() {
        if (!ws || !state.map) return;
        const c = state.map.getCenter();
        const lyrFlags = {};
        state.layers.forEach((l) => { lyrFlags[l.id] = !!l.visible; });
        ws.state.save('laboratory', {
            region: state.region,
            center: [Number(c.lng.toFixed(5)), Number(c.lat.toFixed(5))],
            zoom: Number(state.map.getZoom().toFixed(2)),
            mode: state.mode,
            layers: lyrFlags,
        });
        syncLabCrossLinks();
        if (ws.context && !state.assignmentContext && !state.activeProjectId) {
            const activeSpecial = state.layers.find((l) => l.visible && ['sentinel', 'hypsometric', 'slope', 'aspect', 'tri', 'relief', 'worldcover', 'stats'].includes(l.id));
            ws.context.save({
                region: state.region,
                oktmo: state.selectedOktmo || '',
                layer: activeSpecial ? activeSpecial.id : '',
                mode: state.mode,
                center: [Number(c.lng.toFixed(5)), Number(c.lat.toFixed(5))],
                zoom: Number(state.map.getZoom().toFixed(2)),
                module: 'laboratory',
                path: ws.context.buildUrl('/laboratory', { region: state.region, oktmo: state.selectedOktmo || '', layer: activeSpecial ? activeSpecial.id : '' }),
            });
        }
    }

    function syncLabCrossLinks() {
        if (!ws?.context) return;
        const activeTerrain = state.layers.find((l) => l.visible && ['hypsometric', 'slope', 'aspect', 'tri', 'relief', 'worldcover'].includes(l.id));
        const link3d = $('lab-link-3d');
        const linkRs = $('lab-link-rs');
        if (link3d) {
            link3d.href = ws.context.buildUrl('/maps3d', {
                region: state.region,
                oktmo: state.selectedOktmo || '',
                view: 'terrain',
                layer: activeTerrain ? activeTerrain.id : 'hypsometric',
            });
        }
        if (linkRs) {
            linkRs.href = ws.context.buildUrl('/remote-sensing', {
                region: state.region,
                oktmo: state.selectedOktmo || '',
            });
        }
    }

    async function refreshLayerAvailability(region, seq = state.regionSeq) {
        try {
            const [hydroRes, sentRes, tMeta] = await Promise.all([
                fetch('/api/hydrology/catalog').then((r) => r.ok ? r.json() : null).catch(() => null),
                fetch('/api/remote-sensing/catalog').then((r) => r.ok ? r.json() : null).catch(() => null),
                ensureTerrainMeta(region),
            ]);
            if (seq !== state.regionSeq) return;
            state.availability.hydro = !!(hydroRes?.regions?.[region]?.available);
            if (state.availability.hydro) {
                $('lab-hydrology').href = '/hydrology?region=' + encodeURIComponent(region);
                $('lab-hydrology').hidden = false;
            }
            state.availability.sentinel = !!(sentRes?.regions?.[region]?.spring?.available);
            state.availability.terrain = tMeta || null;
        } catch (_) {}
        if (seq === state.regionSeq) renderLayerManager();
    }

    async function focusOktmo(oktmo) {
        const bundle = await ensureBundle(state.region);
        const feat = (bundle.features || []).find((f) => String(f.oktmo) === String(oktmo));
        if (!feat || !ws || !state.adapter) return;
        const t = (bundle.territories || {})[oktmo] || {};
        const res = await fetch(`/api/map-workspace/search?region=${encodeURIComponent(state.region)}&q=${encodeURIComponent(oktmo)}&limit=1`)
            .then((r) => r.ok ? r.json() : null).catch(() => null);
        const item = res?.results?.[0] || {
            oktmo, name: t.name || feat.name, region: state.region,
            region_title: REGION_TITLES[state.region], type_label: 'Муниципальное образование',
            metrics: { area_km2: t.area_km2 },
            capabilities: { passport: true, analytics: true, laboratory: false, terrain3d: true, studio: true, timeline: true },
        };
        state.selectedOktmo = oktmo;
        state.adapter.focus(item);
        ws.showObjectCard($('lab-object-card'), item, { capabilities: { ...item.capabilities, laboratory: false, studio: true, timeline: true, remoteSensing: true } });
        syncLabCrossLinks();
    }

    function clearTerrainSources() {
        if (!state.map) return;
        state.map.off('click', 'lab-basins-fill', selectHydroBasin);
        state.spotMarkers.forEach((m) => m.remove());
        state.spotMarkers = [];
        try { state.map.setTerrain(null); } catch (_) {}
        for (const id of ['lab-basins-fill', 'lab-basins-line', 'lab-rivers', 'lab-water', 'lab-settlements', 'lab-hypsometric', 'lab-slope', 'lab-aspect', 'lab-tri', 'lab-relief', 'lab-worldcover', 'lab-sentinel', 'lab-contours-minor', 'lab-contours-major']) {
            if (state.map.getLayer(id)) state.map.removeLayer(id);
        }
        for (const id of ['lab-basins-data', 'lab-rivers-data', 'lab-water-data', 'lab-settlements-data', 'lab-dem', 'lab-hypsometric-data', 'lab-slope-data', 'lab-aspect-data', 'lab-tri-data', 'lab-relief-data', 'lab-worldcover-data', 'lab-sentinel-data', 'lab-contours-data']) {
            if (state.map.getSource(id)) state.map.removeSource(id);
        }
    }

    async function ensureTerrainMeta(region) {
        if (state.terrainMeta[region] !== undefined) return state.terrainMeta[region];
        if (!state.terrainMetaPending[region]) {
            state.terrainMetaPending[region] = fetch(`/api/terrain/${region}/metadata`, { cache: 'no-store' })
                .then((r) => (r.ok ? r.json() : null))
                .catch(() => null)
                .then((meta) => {
                    state.terrainMeta[region] = meta;
                    return meta;
                })
                .finally(() => { delete state.terrainMetaPending[region]; });
        }
        return state.terrainMetaPending[region];
    }

    async function syncActiveLayers(seq = state.regionSeq, signal = state.regionAbort?.signal) {
        if (!state.map) return;
        const reg = state.region;
        const bundle = state.bundles[reg];
        setNotice('');

        for (const lyr of state.layers) {
            if (seq !== state.regionSeq) return;
            if (lyr.id === 'boundaries' && state.map.getLayer('lab-boundaries')) {
                state.map.setLayoutProperty('lab-boundaries', 'visibility', lyr.visible ? 'visible' : 'none');
                state.map.setPaintProperty('lab-boundaries', 'line-opacity', lyr.opacity);
            } else if (lyr.id === 'centers' && state.map.getLayer('lab-centers')) {
                state.map.setLayoutProperty('lab-centers', 'visibility', lyr.visible ? 'visible' : 'none');
                state.map.setPaintProperty('lab-centers', 'circle-opacity', lyr.opacity);
            } else if (lyr.id === 'stats' && state.map.getLayer('lab-stats')) {
                state.map.setLayoutProperty('lab-stats', 'visibility', lyr.visible ? 'visible' : 'none');
                state.map.setPaintProperty('lab-stats', 'fill-opacity', lyr.opacity);
            } else if (lyr.id === 'basins') {
                if (lyr.visible && !state.map.getSource('lab-basins-data')) {
                    const response = await fetch(`/api/hydrology/${reg}/layers/basins`, { signal }).catch(() => null);
                    if (seq !== state.regionSeq) return;
                    if (!response || !response.ok) { setNotice('Слой водосборов не установлен или ожидает проверки лицензии.'); continue; }
                    const basinsGj = await response.json();
                    if (seq !== state.regionSeq) return;
                    state.map.addSource('lab-basins-data', { type: 'geojson', data: basinsGj, attribution: 'HydroSHEDS v1 © WWF' });
                    state.map.addLayer({ id: 'lab-basins-fill', type: 'fill', source: 'lab-basins-data',
                        paint: { 'fill-color': '#0D9488', 'fill-opacity': lyr.opacity } }, 'lab-boundaries');
                    state.map.addLayer({ id: 'lab-basins-line', type: 'line', source: 'lab-basins-data',
                        paint: { 'line-color': '#0F766E', 'line-width': 1.1 } }, 'lab-boundaries');
                    state.map.on('click', 'lab-basins-fill', selectHydroBasin);
                } else if (state.map.getLayer('lab-basins-fill')) {
                    for (const id of ['lab-basins-fill', 'lab-basins-line']) state.map.setLayoutProperty(id, 'visibility', lyr.visible ? 'visible' : 'none');
                    state.map.setPaintProperty('lab-basins-fill', 'fill-opacity', lyr.opacity);
                }
            } else if ((lyr.id === 'rivers' || lyr.id === 'water') && lyr.visible) {
                const srcId = `lab-${lyr.id}-data`;
                const lid = `lab-${lyr.id}`;
                if (!state.map.getSource(srcId) && bundle?.hydro_urls) {
                    const url = lyr.id === 'rivers' ? bundle.hydro_urls.rivers : bundle.hydro_urls.water_bodies;
                    if (url) {
                        const res = await fetch(url, { signal }).catch(() => null);
                        if (seq !== state.regionSeq || !res || !res.ok) continue;
                        const gj = await res.json();
                        if (seq !== state.regionSeq) return;
                        state.map.addSource(srcId, { type: 'geojson', data: gj });
                        if (lyr.id === 'water') {
                            state.map.addLayer({ id: lid, type: 'fill', source: srcId, paint: { 'fill-color': '#3B82F6', 'fill-opacity': lyr.opacity } }, 'lab-boundaries');
                        } else {
                            state.map.addLayer({ id: lid, type: 'line', source: srcId, paint: { 'line-color': '#0284C7', 'line-width': 1.2, 'line-opacity': lyr.opacity } }, 'lab-boundaries');
                        }
                    }
                } else if (state.map.getLayer(lid)) {
                    state.map.setLayoutProperty(lid, 'visibility', 'visible');
                    state.map.setPaintProperty(lid, lyr.id === 'water' ? 'fill-opacity' : 'line-opacity', lyr.opacity);
                }
            } else if ((lyr.id === 'rivers' || lyr.id === 'water') && !lyr.visible && state.map.getLayer(`lab-${lyr.id}`)) {
                state.map.setLayoutProperty(`lab-${lyr.id}`, 'visibility', 'none');
            } else if (lyr.id === 'settlements') {
                if (lyr.visible && !state.map.getSource('lab-settlements-data')) {
                    const res = await fetch(`/api/laboratory/settlements?region=${reg}`, { signal }).catch(() => null);
                    if (seq !== state.regionSeq || !res || !res.ok) continue;
                    const d = await res.json();
                    if (seq !== state.regionSeq) return;
                    const sfc = {
                        type: 'FeatureCollection',
                        features: (d.settlements || []).map((s) => ({
                            type: 'Feature', properties: { name: s.name, place: s.place }, geometry: { type: 'Point', coordinates: [s.lon, s.lat] },
                        })),
                    };
                    state.map.addSource('lab-settlements-data', { type: 'geojson', data: sfc });
                    state.map.addLayer({ id: 'lab-settlements', type: 'circle', source: 'lab-settlements-data', paint: { 'circle-radius': 2.5, 'circle-color': '#0F766E', 'circle-opacity': lyr.opacity } }, 'lab-centers');
                } else if (state.map.getLayer('lab-settlements')) {
                    state.map.setLayoutProperty('lab-settlements', 'visibility', lyr.visible ? 'visible' : 'none');
                    state.map.setPaintProperty('lab-settlements', 'circle-opacity', lyr.opacity);
                }
            } else if (lyr.id === 'worldcover') {
                if (lyr.visible && !state.map.getSource('lab-worldcover-data')) {
                    state.map.addSource('lab-worldcover-data', {
                        type: 'raster', tileSize: 256, minzoom: 6, maxzoom: 11,
                        tiles: [`/api/analytics/land-cover/tiles/${reg}/2021/{z}/{x}/{y}.png`],
                    });
                    state.map.addLayer({ id: 'lab-worldcover', type: 'raster', source: 'lab-worldcover-data', paint: { 'raster-opacity': lyr.opacity } }, 'lab-boundaries');
                } else if (state.map.getLayer('lab-worldcover')) {
                    state.map.setLayoutProperty('lab-worldcover', 'visibility', lyr.visible ? 'visible' : 'none');
                    state.map.setPaintProperty('lab-worldcover', 'raster-opacity', lyr.opacity);
                }
            } else if (lyr.id === 'sentinel') {
                if (lyr.visible && !state.map.getSource('lab-sentinel-data')) {
                    const response = await fetch('/api/remote-sensing/catalog', { signal }).catch(() => null);
                    if (seq !== state.regionSeq) return;
                    const catalog = response && response.ok ? await response.json() : null;
                    if (seq !== state.regionSeq) return;
                    const info = catalog?.regions?.[reg]?.spring;
                    if (!info?.available) { setNotice('Пилотный ресурс Sentinel-2 не установлен на сервере.'); continue; }
                    state.map.addSource('lab-sentinel-data', { type: 'image',
                        url: `/api/remote-sensing/image?region=${reg}&period=spring&mode=ndvi&v=${catalog.version}`,
                        coordinates: info.grid.corners_lonlat });
                    state.map.addLayer({ id: 'lab-sentinel', type: 'raster', source: 'lab-sentinel-data',
                        paint: { 'raster-opacity': lyr.opacity } }, 'lab-boundaries');
                    const bounds = info.grid.corners_lonlat.reduce((box, point) => box.extend(point),
                        new maplibregl.LngLatBounds(info.grid.corners_lonlat[0], info.grid.corners_lonlat[0]));
                    state.map.fitBounds(bounds, { padding: 55, duration: 0 });
                } else if (state.map.getLayer('lab-sentinel')) {
                    state.map.setLayoutProperty('lab-sentinel', 'visibility', lyr.visible ? 'visible' : 'none');
                    state.map.setPaintProperty('lab-sentinel', 'raster-opacity', lyr.opacity);
                }
            } else if (['hypsometric', 'slope', 'aspect', 'tri', 'relief'].includes(lyr.id)) {
                if (lyr.visible) {
                    const meta = await ensureTerrainMeta(reg);
                    if (seq !== state.regionSeq) return;
                    const okDerived = lyr.id === 'hypsometric' ? !!meta : !!(meta && meta.derived_layers && meta.derived_layers[lyr.id]);
                    if (!okDerived) {
                        setNotice(`Слой «${lyr.title}» недоступен на сервере (отсутствуют тайлы).`);
                        continue;
                    }
                    const srcId = `lab-${lyr.id}-data`;
                    const lid = `lab-${lyr.id}`;
                    if (!state.map.getSource(srcId)) {
                        const url = lyr.id === 'hypsometric'
                            ? `/api/terrain/${reg}/hypsometric/{z}/{x}/{y}.png?v=${encodeURIComponent(meta.version)}`
                            : `/api/terrain/${reg}/layers/${lyr.id}/{z}/{x}/{y}.png?v=${encodeURIComponent(meta.derived_layers[lyr.id].version)}`;
                        const zm = lyr.id === 'hypsometric' ? meta : meta.derived_layers[lyr.id];
                        state.map.addSource(srcId, { type: 'raster', tileSize: 256, minzoom: zm.minzoom, maxzoom: zm.maxzoom, tiles: [url] });
                        state.map.addLayer({ id: lid, type: 'raster', source: srcId, paint: { 'raster-opacity': lyr.opacity } }, 'lab-boundaries');
                    } else {
                        state.map.setLayoutProperty(lid, 'visibility', 'visible');
                        state.map.setPaintProperty(lid, 'raster-opacity', lyr.opacity);
                    }
                } else if (state.map.getLayer(`lab-${lyr.id}`)) {
                    state.map.setLayoutProperty(`lab-${lyr.id}`, 'visibility', 'none');
                }
            } else if (lyr.id === 'contours') {
                if (lyr.visible) {
                    const meta = await ensureTerrainMeta(reg);
                    if (seq !== state.regionSeq) return;
                    const cmeta = meta && meta.derived_layers && meta.derived_layers.contours;
                    if (!cmeta) {
                        setNotice('Векторные горизонтали не установлены на сервере.');
                        continue;
                    }
                    if (!state.map.getSource('lab-contours-data')) {
                        state.map.addSource('lab-contours-data', {
                            type: 'vector', minzoom: cmeta.minzoom, maxzoom: cmeta.maxzoom,
                            tiles: [`${window.location.origin}/api/terrain/${reg}/contours/{z}/{x}/{y}.pbf?v=${encodeURIComponent(cmeta.version)}`],
                        });
                        state.map.addLayer({ id: 'lab-contours-minor', type: 'line', source: 'lab-contours-data', 'source-layer': 'contours',
                            filter: ['!=', ['%', ['+', ['get', 'elev_m'], 10000], 50], 0],
                            paint: { 'line-color': '#7C4A2D', 'line-width': 0.8, 'line-opacity': lyr.opacity * 0.7 } }, 'lab-boundaries');
                        state.map.addLayer({ id: 'lab-contours-major', type: 'line', source: 'lab-contours-data', 'source-layer': 'contours',
                            filter: ['==', ['%', ['+', ['get', 'elev_m'], 10000], 50], 0],
                            paint: { 'line-color': '#4A2511', 'line-width': 1.7, 'line-opacity': lyr.opacity } }, 'lab-boundaries');
                    } else {
                        state.map.setLayoutProperty('lab-contours-minor', 'visibility', 'visible');
                        state.map.setLayoutProperty('lab-contours-major', 'visibility', 'visible');
                    }
                } else if (state.map.getLayer('lab-contours-minor')) {
                    state.map.setLayoutProperty('lab-contours-minor', 'visibility', 'none');
                    state.map.setLayoutProperty('lab-contours-major', 'visibility', 'none');
                }
            } else if (lyr.id === 'spotHeights') {
                state.spotMarkers.forEach((m) => m.remove());
                state.spotMarkers = [];
                if (lyr.visible) {
                    const res = await fetch(`/api/terrain/${reg}/spot-heights`, { signal }).catch(() => null);
                    if (seq !== state.regionSeq) return;
                    if (res && res.ok) {
                        const sd = await res.json();
                        if (seq !== state.regionSeq) return;
                        (sd.local_maxima || []).slice(0, 20).forEach((pt) => {
                            const node = document.createElement('span');
                            node.style.cssText = 'font-size:10px;font-weight:700;background:rgba(255,255,255,0.9);color:#0F172A;border:1px solid #B45309;border-radius:4px;padding:1px 4px;';
                            node.textContent = `▲ ${Math.round(pt.elev_m)} м`;
                            state.spotMarkers.push(new maplibregl.Marker({ element: node }).setLngLat([pt.lon, pt.lat]).addTo(state.map));
                        });
                    }
                }
            }
        }
        renderLegend();
    }

    function isLayerAvailable(lyr) {
        if (lyr.id === 'basins') return !!state.availability.hydro;
        if (lyr.id === 'sentinel') return !!state.availability.sentinel;
        if (['hypsometric', 'slope', 'aspect', 'tri', 'relief', 'contours', 'spotHeights'].includes(lyr.id)) {
            const meta = state.availability.terrain;
            if (!meta) return true; // Keep selectable before metadata resolves unless missing
            if (lyr.id === 'hypsometric' || lyr.id === 'spotHeights') return !!meta.version;
            return !!(meta.derived_layers && meta.derived_layers[lyr.id]);
        }
        return true;
    }

    function renderLayerManager() {
        const list = $('lab-layers-list');
        if (!list) return;
        list.innerHTML = '';
        const order = ws ? ws.LAYER_GROUP_ORDER : [['admin', 'Слои карты']];
        const grouped = new Map(order.map(([k, title]) => [k, { title, items: [] }]));
        state.layers.forEach((lyr, idx) => {
            if (!isLayerAvailable(lyr)) return;
            const gKey = grouped.has(lyr.group) ? lyr.group : 'admin';
            grouped.get(gKey).items.push({ lyr, idx });
        });
        grouped.forEach((grp, key) => {
            if (!grp.items.length) return;
            const details = document.createElement('details');
            details.className = 'ga-ws-layer-group';
            details.open = ['admin', 'hydro_osm', 'terrain', 'landcover'].includes(key);
            const sum = document.createElement('summary');
            sum.textContent = `${grp.title} (${grp.items.length})`;
            const body = document.createElement('div');
            body.className = 'ga-ws-layer-group-body';
            grp.items.forEach(({ lyr, idx }) => {
                const row = document.createElement('div');
                row.className = 'lab-layer-row';
                row.innerHTML = `
                    <div class="lab-layer-top">
                        <label><input type="checkbox" ${lyr.visible ? 'checked' : ''} data-lid="${lyr.id}"> ${escapeHtml(lyr.title)}</label>
                        <div>
                            <button type="button" class="lab-icon-btn" data-up="${idx}" title="Выше">↑</button>
                            <button type="button" class="lab-icon-btn" data-dn="${idx}" title="Ниже">↓</button>
                        </div>
                    </div>
                    <div class="lab-layer-controls">
                        <span class="lab-muted">Прозрачн.</span>
                        <input type="range" min="15" max="100" step="5" value="${Math.round(lyr.opacity * 100)}" data-op="${lyr.id}">
                    </div>
                `;
                row.querySelector(`input[data-lid="${lyr.id}"]`).addEventListener('change', (e) => {
                    lyr.visible = !!e.target.checked;
                    state.dirty = true;
                    syncActiveLayers();
                    saveWsState();
                });
                row.querySelector(`input[data-op="${lyr.id}"]`).addEventListener('input', (e) => {
                    lyr.opacity = Number(e.target.value) / 100;
                    state.dirty = true;
                    syncActiveLayers();
                });
                row.querySelector(`button[data-up="${idx}"]`).addEventListener('click', () => moveLayerOrder(idx, -1));
                row.querySelector(`button[data-dn="${idx}"]`).addEventListener('click', () => moveLayerOrder(idx, 1));
                body.appendChild(row);
            });
            details.append(sum, body);
            list.appendChild(details);
        });
    }

    function moveLayerOrder(idx, delta) {
        const target = idx + delta;
        if (target < 0 || target >= state.layers.length) return;
        const [item] = state.layers.splice(idx, 1);
        state.layers.splice(target, 0, item);
        renderLayerManager();
        // Sync compatible MapLibre raster/vector layer z-order above basemap
        if (state.map) {
            const orderIds = ['lab-worldcover', 'lab-hypsometric', 'lab-slope', 'lab-aspect', 'lab-tri', 'lab-relief', 'lab-stats', 'lab-water', 'lab-basins-fill', 'lab-basins-line', 'lab-rivers', 'lab-contours-minor', 'lab-contours-major', 'lab-boundaries', 'lab-settlements', 'lab-centers'];
            for (const lid of orderIds) {
                if (state.map.getLayer(lid)) {
                    try { state.map.moveLayer(lid, 'lab-user-fill'); } catch (_) {}
                }
            }
        }
    }

    function renderLegend() {
        const box = $('lab-legend-items');
        if (!box) return;
        const chips = [];
        state.layers.filter((l) => l.visible && l.legend).forEach((l) => {
            l.legend.forEach(([col, lbl]) => {
                chips.push(`<span class="lab-legend-chip"><span class="lab-legend-swatch" style="background:${col}"></span>${escapeHtml(lbl)}</span>`);
            });
        });
        box.innerHTML = chips.join('') || '<span class="lab-muted">Включите слой для отображения легенды.</span>';
    }

    // --- Drawing, Vertex Editing & User Objects ---
    function setDrawTool(tool) {
        state.drawTool = state.drawTool === tool ? null : tool;
        state.drawCoords = [];
        document.querySelectorAll('.lab-tool-btn').forEach((b) => b.classList.toggle('active', b.getAttribute('data-tool') === state.drawTool));
        $('lab-circle-radius-box').hidden = state.drawTool !== 'circle';
        $('lab-draw-finish').hidden = !(state.drawTool === 'line' || state.drawTool === 'polygon');
        const hint = $('lab-draw-hint');
        if (hint) {
            hint.hidden = !state.drawTool;
            if (state.drawTool) {
                hint.textContent = state.drawTool === 'point' || state.drawTool === 'circle'
                    ? 'Нажмите на карту для создания объекта.'
                    : 'Ставьте вершины кликом; нажмите «✓ Завершить» для сохранения.';
            }
        }
        if (state.map) state.map.getCanvas().style.cursor = state.drawTool ? 'crosshair' : '';
        updateDrawPreview();
    }

    function pushHistory() {
        state.history.push(JSON.stringify(state.objects));
        if (state.history.length > 20) state.history.shift();
    }

    function addObject(geometry, name, color = '#2563EB', desc = '') {
        pushHistory();
        const id = 'obj_' + Date.now() + '_' + Math.floor(Math.random() * 1000);
        state.objects.push({
            type: 'Feature',
            id,
            properties: { id, name: name || `Объект ${state.objects.length + 1}`, description: desc, color },
            geometry,
        });
        state.selectedObjId = id;
        state.dirty = true;
        renderUserObjects();
        switchTab('objects');
    }

    function onMapClick(e) {
        if (!state.drawTool) {
            const feats = state.map.queryRenderedFeatures(e.point, { layers: ['lab-user-fill', 'lab-user-line', 'lab-user-pts'] });
            if (feats.length && feats[0].properties && feats[0].properties.id) {
                state.selectedObjId = feats[0].properties.id;
                renderUserObjects();
            }
            return;
        }
        const pt = [Number(e.lngLat.lng.toFixed(6)), Number(e.lngLat.lat.toFixed(6))];
        if (state.drawTool === 'point') {
            addObject({ type: 'Point', coordinates: pt }, `Точка ${state.objects.length + 1}`);
            setDrawTool(null);
            return;
        }
        if (state.drawTool === 'circle') {
            const rad = clampNumericInput($('lab-circle-radius'), 100, 50000, 5000);
            addObject(makeCirclePolygon(pt[0], pt[1], rad), `Окружность (${(rad / 1000).toFixed(1)} км)`);
            setDrawTool(null);
            return;
        }
        state.drawCoords.push(pt);
        if (state.drawTool === 'rect' && state.drawCoords.length === 2) {
            const [[x1, y1], [x2, y2]] = state.drawCoords;
            const ring = [[x1, y1], [x2, y1], [x2, y2], [x1, y2], [x1, y1]];
            addObject({ type: 'Polygon', coordinates: [ring] }, `Прямоугольник ${state.objects.length + 1}`);
            setDrawTool(null);
            return;
        }
        updateDrawPreview();
    }

    function finishDraw() {
        if (state.drawTool === 'line' && state.drawCoords.length >= 2) {
            addObject({ type: 'LineString', coordinates: [...state.drawCoords] }, `Линия ${state.objects.length + 1}`);
            setDrawTool(null);
        } else if (state.drawTool === 'polygon' && state.drawCoords.length >= 3) {
            addObject({ type: 'Polygon', coordinates: [[...state.drawCoords, state.drawCoords[0]]] }, `Полигон ${state.objects.length + 1}`);
            setDrawTool(null);
        }
    }

    function updateDrawPreview() {
        const src = state.map && state.map.getSource('lab-draw-preview');
        if (!src) return;
        if (state.drawCoords.length < 2) { src.setData(EMPTY_FC); return; }
        src.setData({ type: 'FeatureCollection', features: [{ type: 'Feature', geometry: { type: 'LineString', coordinates: state.drawCoords } }] });
    }

    function renderUserObjects() {
        state.map?.getSource('lab-user-data')?.setData({ type: 'FeatureCollection', features: state.objects });
        const list = $('lab-objects-list');
        const editor = $('lab-object-editor');
        if (!list) return;
        list.innerHTML = state.objects.length ? '' : '<p class="lab-muted">Нет пользовательских объектов. Используйте панель рисования или импорт GeoJSON.</p>';
        state.objects.forEach((obj) => {
            const row = document.createElement('div');
            row.className = 'lab-obj-item' + (obj.id === state.selectedObjId ? ' selected' : '');
            row.innerHTML = `<span><span style="display:inline-block;width:10px;height:10px;border-radius:3px;background:${escapeHtml(obj.properties.color)};margin-right:6px;"></span><strong>${escapeHtml(obj.properties.name)}</strong> (${escapeHtml(obj.geometry.type)})</span>`;
            row.addEventListener('click', () => {
                state.selectedObjId = obj.id;
                renderUserObjects();
            });
            list.appendChild(row);
        });
        const sel = state.objects.find((o) => o.id === state.selectedObjId);
        if (editor) {
            editor.hidden = !sel;
            if (sel) {
                $('lab-obj-name').value = sel.properties.name || '';
                $('lab-obj-desc').value = sel.properties.description || '';
                $('lab-obj-color').value = sel.properties.color || '#2563EB';
                $('lab-obj-geom-info').textContent = `Тип: ${sel.geometry.type}`;
            }
        }
        renderVertexHandles();
    }

    function renderVertexHandles() {
        state.vertexMarkers.forEach((m) => m.remove());
        state.vertexMarkers = [];
        if (!state.vertexEdit || !state.map) return;
        const sel = state.objects.find((o) => o.id === state.selectedObjId);
        if (!sel) return;
        let pts = [];
        if (sel.geometry.type === 'Point') pts = [sel.geometry.coordinates];
        else if (sel.geometry.type === 'LineString') pts = sel.geometry.coordinates;
        else if (sel.geometry.type === 'Polygon') pts = sel.geometry.coordinates[0].slice(0, -1);
        pts.forEach((coord, idx) => {
            const el = document.createElement('div');
            el.style.cssText = 'width:11px;height:11px;border-radius:50%;background:#FFFFFF;border:2px solid #F59E0B;cursor:grab;';
            const marker = new maplibregl.Marker({ element: el, draggable: true }).setLngLat(coord).addTo(state.map);
            marker.on('dragend', () => {
                const ll = marker.getLngLat();
                const np = [Number(ll.lng.toFixed(6)), Number(ll.lat.toFixed(6))];
                if (sel.geometry.type === 'Point') sel.geometry.coordinates = np;
                else if (sel.geometry.type === 'LineString') sel.geometry.coordinates[idx] = np;
                else if (sel.geometry.type === 'Polygon') {
                    sel.geometry.coordinates[0][idx] = np;
                    if (idx === 0) sel.geometry.coordinates[0][sel.geometry.coordinates[0].length - 1] = np;
                }
                state.map.getSource('lab-user-data')?.setData({ type: 'FeatureCollection', features: state.objects });
                state.dirty = true;
            });
            state.vertexMarkers.push(marker);
        });
    }

    // --- Spatial Operations & Analysis ---
    async function runBuffer() {
        if (state.bufferBusy) return;
        const sel = state.objects.find((o) => o.id === state.selectedObjId);
        if (!sel) {
            setTabNotice('lab-objects-notice', 'Сначала выберите или нарисуйте объект для построения буфера.');
            switchTab('objects');
            return;
        }
        const radius = clampNumericInput($('lab-buffer-radius'), 10, 50000, 3000);
        state.bufferBusy = true;
        try {
            const res = await fetch('/api/laboratory/spatial/buffer', {
                method: 'POST', headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ geometry: sel.geometry, radius_m: radius }),
            });
            const data = await res.json();
            if (!res.ok) {
                setTabNotice('lab-objects-notice', data.detail || 'Ошибка построения буфера.');
                return;
            }
            setTabNotice('lab-objects-notice', '');
            addObject(data.geometry, `Буфер ${Math.round(radius)} м (${sel.properties.name})`, '#0EA5E9', data.crs_note);
        } finally {
            state.bufferBusy = false;
        }
    }

    async function runTerritoryAnalysis() {
        const sel = state.objects.find((o) => o.id === state.selectedObjId);
        if (!sel) {
            switchTab('analysis');
            $('lab-analysis-output').innerHTML = '<p class="lab-notice">Сначала выберите или нарисуйте объект на карте для анализа.</p>';
            return;
        }
        if (state.abortCtrl) state.abortCtrl.abort();
        const controller = state.abortCtrl = new AbortController();
        switchTab('analysis');
        $('lab-analysis-output').innerHTML = '<p class="lab-muted">Выполняется пространственный и зональный анализ…</p>';
        try {
            const res = await fetch('/api/laboratory/spatial/analyze', {
                method: 'POST', headers: { 'Content-Type': 'application/json' }, signal: controller.signal,
                body: JSON.stringify({ region: state.region, geometry: sel.geometry }),
            });
            const data = await res.json();
            if (controller.signal.aborted) return;
            if (!res.ok) { $('lab-analysis-output').innerHTML = `<p class="lab-notice">${escapeHtml(data.detail || 'Ошибка анализа')}</p>`; return; }
            state.lastAnalysis = data;
            if (state.hydroBasinId && ['Polygon', 'MultiPolygon'].includes(sel.geometry.type)) {
                try {
                    const hydro = await fetch(`/api/hydrology/${state.region}/basins/${state.hydroBasinId}/intersection`, {
                        method: 'POST', headers: { 'Content-Type': 'application/json' }, signal: controller.signal,
                        body: JSON.stringify({ geometry: sel.geometry }),
                    });
                    if (hydro.ok) state.lastAnalysis.hydrology = await hydro.json();
                } catch (_) { /* Existing laboratory analysis remains available. */ }
            }
            if (['Polygon', 'MultiPolygon'].includes(sel.geometry.type) && data.area_km2 <= 25) {
                try {
                    const satellite = await fetch('/api/remote-sensing/polygon', { method: 'POST',
                        headers: { 'Content-Type': 'application/json' }, signal: controller.signal,
                        body: JSON.stringify({ region: state.region, period: 'spring', index: 'ndvi', geometry: sel.geometry }) });
                    if (satellite.ok) state.lastAnalysis.sentinel = await satellite.json();
                } catch (_) { /* The other laboratory results remain available. */ }
            }
            if (controller.signal.aborted) return;
            await renderAnalysisOutput(data);
        } catch (err) {
            if (err && err.name === 'AbortError') return;
            $('lab-analysis-output').innerHTML = `<p class="lab-notice">${escapeHtml(err?.message || 'Ошибка анализа')}</p>`;
        }
    }

    async function renderAnalysisOutput(d) {
        destroyCharts();
        const out = $('lab-analysis-output');
        const muniRows = (d.intersected_municipalities || []).slice(0, 8).map((m) =>
            `<tr><td>${escapeHtml(m.name)}</td><td>${fmtNum(m.intersection_area_km2, 2)} км²</td><td>${fmtNum(m.share_of_polygon_pct, 1)}%</td></tr>`).join('');
        const nearSt = (d.nearest_settlements || []).map((s) => `${escapeHtml(s.name)} (${fmtNum(s.distance_km, 1)} км)`).join(', ');
        const nearC = (d.nearest_centers || []).slice(0, 3).map((c) => `${escapeHtml(c.name)} (${fmtNum(c.distance_km, 1)} км, ${fmtNum(c.azimuth_deg, 0)}°)`).join(', ');
        const t = d.terrain;
        const wc = d.worldcover;
        const satellite = d.sentinel;
        const hydrology = d.hydrology;

        out.innerHTML = `
            <div class="lab-kpi-grid">
                <div class="lab-kpi"><span>Площадь (Albers)</span><strong>${fmtNum(d.area_km2, 2)} км²</strong></div>
                <div class="lab-kpi"><span>Периметр / длина (WGS84)</span><strong>${fmtNum(d.perimeter_or_length_km, 2)} км</strong></div>
                <div class="lab-kpi"><span>Населённых пунктов внутри</span><strong>${d.settlements_inside_count}</strong></div>
                <div class="lab-kpi"><span>Высоты DSM (мин/ср/макс)</span><strong>${t && t.elev_mean_m != null ? `${fmtNum(t.elev_min_m, 0)} / ${fmtNum(t.elev_mean_m, 0)} / ${fmtNum(t.elev_max_m, 0)} м` : 'Нет данных'}</strong></div>
            </div>
            ${muniRows ? `<strong>Пересекаемые МО:</strong><table class="lab-table"><thead><tr><th>МО</th><th>Площадь</th><th>Доля</th></tr></thead><tbody>${muniRows}</tbody></table>` : ''}
            <p class="lab-muted"><strong>Ближайшие НП:</strong> ${nearSt || '—'}</p>
            <p class="lab-muted"><strong>Ближайшие центры:</strong> ${nearC || '—'}</p>
            ${t && t.elev_mean_m != null ? `<p class="lab-muted">Рельеф: перепад ${fmtNum(t.elev_range_m, 1)} м · ср. уклон ${fmtNum(t.slope_mean_deg, 1)}° · покрытие ${fmtNum(t.coverage_pct, 1)}% (z${t.sample_zoom}, ~${t.pixel_resolution_m} м/пкс)</p>
            <div class="lab-chart-wrap"><canvas id="lab-chart-elev"></canvas></div>
            <div class="lab-chart-wrap"><canvas id="lab-chart-slope"></canvas></div>` : ''}
            ${wc && wc.classes && wc.classes.length ? `<p class="lab-muted">ESA WorldCover 2021: покрытие ${fmtNum(wc.coverage_pct, 1)}% (${escapeHtml(wc.source_resolution)})</p><div class="lab-chart-wrap"><canvas id="lab-chart-wc"></canvas></div>` : ''}
            ${satellite ? `<p class="lab-muted">Sentinel-2 L2A · NDVI · ${escapeHtml(satellite.date.slice(0, 10))}: среднее ${satellite.mean == null ? 'NoData' : fmtNum(satellite.mean, 3)}, медиана ${satellite.median == null ? 'NoData' : fmtNum(satellite.median, 3)}, P10/P90 ${satellite.p10 == null ? 'NoData' : fmtNum(satellite.p10, 3)} / ${satellite.p90 == null ? 'NoData' : fmtNum(satellite.p90, 3)}. Валидная площадь ${fmtNum(satellite.valid_area_m2 / 1e6, 2)} км² из ${fmtNum(satellite.total_area_m2 / 1e6, 2)} км² внутри пилота; сетка 20 м. Вне участка результат не экстраполируется.</p>` : ''}
            ${hydrology ? `<p class="lab-muted">HYBAS ${hydrology.basin_id}: пересечение с вашим полигоном ${fmtNum(hydrology.intersection_area_km2, 3)} км² (${fmtNum(hydrology.share_of_user_polygon_pct, 1)} %). ${escapeHtml(hydrology.method)}.</p>` : ''}
            <p class="lab-muted" style="margin-top:6px;">${escapeHtml(d.limitations)}</p>
        `;

        if (typeof window.Chart === 'undefined') await loadChartJs();
        if (t && t.elevation_bins_pct && $('lab-chart-elev')) {
            const eb = t.elevation_bins_pct;
            const keys = [['below_0', '<0'], ['0_100', '0–100'], ['100_200', '100–200'], ['200_500', '200–500'], ['500_1000', '500–1k'], ['1000_2000', '1k–2k'], ['2000_plus', '≥2k']];
            const labels = keys.map((k) => k[1]);
            const vals = keys.map((k) => eb[k[0]] || 0);
            state.charts.push(new window.Chart($('lab-chart-elev'), {
                type: 'bar', data: { labels, datasets: [{ label: 'Высоты, %', data: vals, backgroundColor: '#2563EB' }] },
                options: { responsive: true, maintainAspectRatio: false, plugins: { legend: { display: false } } },
            }));
            ws?.attachChartDataTable($('lab-chart-elev'), 'Распределение высот DSM', labels, [{ label: 'Доля, %', data: vals }], { labelHeader: 'Диапазон высот, м' });
        }
        if (t && t.slope_bins_pct && $('lab-chart-slope')) {
            const sb = t.slope_bins_pct;
            const keys = [['0_5', '0–5°'], ['5_15', '5–15°'], ['15_25', '15–25°'], ['25_35', '25–35°'], ['35_plus', '≥35°']];
            const labels = keys.map((k) => k[1]);
            const vals = keys.map((k) => sb[k[0]] || 0);
            state.charts.push(new window.Chart($('lab-chart-slope'), {
                type: 'bar', data: { labels, datasets: [{ label: 'Уклоны, %', data: vals, backgroundColor: ['#10B981', '#FACC15', '#FB923C', '#EF4444', '#7F1D1D'] }] },
                options: { responsive: true, maintainAspectRatio: false, plugins: { legend: { display: false } } },
            }));
            ws?.attachChartDataTable($('lab-chart-slope'), 'Крутизна склонов', labels, [{ label: 'Доля, %', data: vals }], { labelHeader: 'Диапазон уклона' });
        }
        if (wc && wc.classes && wc.classes.length && $('lab-chart-wc')) {
            const labels = wc.classes.map((c) => c.name);
            const vals = wc.classes.map((c) => c.share_pct);
            state.charts.push(new window.Chart($('lab-chart-wc'), {
                type: 'doughnut', data: { labels, datasets: [{ data: vals, backgroundColor: ['#006400', '#f096ff', '#ffff4c', '#fa0000', '#0064c8', '#b4b4b4', '#ffbb22', '#0096a0'] }] },
                options: { responsive: true, maintainAspectRatio: false },
            }));
            ws?.attachChartDataTable($('lab-chart-wc'), 'Земной покров ESA WorldCover 2021', labels, [{ label: 'Доля, %', data: vals }], { labelHeader: 'Класс покрова' });
        }
    }

    // --- Municipality Comparison (2-5) ---
    async function populateCompareSelect() {
        const sel = $('lab-cmp-select');
        if (!sel) return;
        await Promise.all([ensureBundle('rostov'), ensureBundle('krasnodar')]);
        const opts = [];
        for (const reg of ['rostov', 'krasnodar']) {
            const b = state.bundles[reg];
            if (!b) continue;
            Object.entries(b.territories || {}).forEach(([oktmo, t]) => {
                opts.push({ val: `${reg}:${oktmo}`, label: `${t.name} (${reg === 'rostov' ? 'РО' : 'КК'})` });
            });
        }
        opts.sort((a, b) => a.label.localeCompare(b.label, 'ru'));
        sel.innerHTML = opts.map((o) => `<option value="${o.val}">${escapeHtml(o.label)}</option>`).join('');
    }

    function renderCompareChips() {
        const box = $('lab-cmp-chips');
        if (!box) return;
        box.innerHTML = '';
        state.compareItems.forEach((item, i) => {
            const chip = document.createElement('span');
            chip.className = 'lab-chip';
            chip.innerHTML = `${escapeHtml(item.label)} <button type="button" aria-label="Удалить">×</button>`;
            chip.querySelector('button').addEventListener('click', () => { state.compareItems.splice(i, 1); renderCompareChips(); });
            box.appendChild(chip);
        });
    }

    async function runCompare() {
        if (state.compareItems.length < 2) { $('lab-cmp-output').innerHTML = '<p class="lab-notice">Выберите от 2 до 5 муниципальных образований.</p>'; return; }
        state.cmpAbort?.abort();
        const controller = state.cmpAbort = new AbortController();
        const seq = ++state.cmpSeq;
        const q = state.compareItems.map((x) => x.val).join(',');
        let res, data;
        try {
            res = await fetch(`/api/laboratory/compare?items=${encodeURIComponent(q)}`, { signal: controller.signal });
            data = await res.json();
        } catch (err) {
            if (err && err.name === 'AbortError') return;
            $('lab-cmp-output').innerHTML = `<p class="lab-notice">${escapeHtml(err?.message || 'Ошибка сравнения')}</p>`;
            return;
        }
        if (seq !== state.cmpSeq) return;
        if (!res.ok) { $('lab-cmp-output').innerHTML = `<p class="lab-notice">${escapeHtml(data.detail || 'Ошибка сравнения')}</p>`; return; }
        state.lastCompare = data;
        destroyCharts();
        const ms = data.municipalities || [];
        const extra = Object.keys(ms[0]?.indicators || {}).filter(k => k.startsWith('stat_') &&
            ms.every(m => m.indicators[k]?.year && m.indicators[k].year === ms[0].indicators[k].year));
        const rows = ms.map((m) => {
            const pop = m.indicators?.population_avg?.value;
            const dens = m.indicators?.population_density?.value;
            const wage = m.indicators?.average_wage?.value;
            const tm = m.terrain_morphometry || {};
            return `<tr>
                <td><a href="/map/${m.region}?passport=${encodeURIComponent(m.oktmo)}" target="_blank">${escapeHtml(m.name)}</a></td>
                <td>${fmtNum(m.area_km2, 1)}</td>
                ${extra.map(k => '<td>'+fmtNum(m.indicators[k].value, 2)+'</td>').join('')}
                <td>${fmtNum(pop, 0)}</td>
                <td>${fmtNum(dens, 1)}</td>
                <td>${fmtNum(wage, 0)}</td>
                <td>${tm.elev_mean_m != null ? fmtNum(tm.elev_mean_m, 1) : '—'}</td>
                <td>${tm.slope_mean_deg != null ? fmtNum(tm.slope_mean_deg, 1) + '°' : '—'}</td>
            </tr>`;
        }).join('');
        $('lab-cmp-output').innerHTML = `
            <div style="overflow-x:auto;"><table class="lab-table">
                <thead><tr><th>МО (паспорт)</th><th>S, км²</th>${extra.map(k => {
                    const i = ms[0].indicators[k];
                    return '<th>'+escapeHtml(i.name+' · '+i.unit+' · '+i.year)+'</th>';
                }).join('')}<th>Насел.</th><th>Плотн.</th><th>Зарпл.</th><th>Ср. H, м</th><th>Уклон</th></tr></thead>
                <tbody>${rows}</tbody>
            </table></div>
            <div class="lab-chart-wrap"><canvas id="lab-chart-cmp"></canvas></div>
        `;
        await loadChartJs();
        if (seq !== state.cmpSeq) return;
        if ($('lab-chart-cmp')) {
            const labels = ms.map((m) => m.name);
            const elevVals = ms.map((m) => m.terrain_morphometry?.elev_mean_m || 0);
            const slopeVals = ms.map((m) => (m.terrain_morphometry?.slope_mean_deg || 0) * 10);
            state.charts.push(new window.Chart($('lab-chart-cmp'), {
                type: 'bar',
                data: {
                    labels,
                    datasets: [
                        { label: 'Средняя высота, м', data: elevVals, backgroundColor: '#2563EB' },
                        { label: 'Средний уклон × 10°', data: slopeVals, backgroundColor: '#F59E0B' },
                    ],
                },
                options: { responsive: true, maintainAspectRatio: false },
            }));
            ws?.attachChartDataTable(
                $('lab-chart-cmp'),
                'Сравнение морфометрии МО',
                labels,
                [
                    { label: 'Средняя высота, м', data: elevVals },
                    { label: 'Средний уклон × 10°', data: slopeVals },
                ],
                { labelHeader: 'Муниципалитет' }
            );
        }
    }

    // --- Saved Projects ("Мои исследования") ---
    async function initProjects() {
        try {
            const r = await fetch('/api/auth/me', { credentials: 'same-origin', cache: 'no-store' });
            if (r.ok) {
                const d = await r.json();
                state.user = d.user || null;
            }
        } catch (_) {}
        $('lab-projects-auth-note').hidden = !!state.user;
        $('lab-projects-controls').hidden = !state.user;
        if (state.user) await refreshProjectsList();
        const params = new URLSearchParams(location.search);
        if (state.user && params.has('assignment')) {
            try {
                const response = await fetch(`/api/education/assignments/${encodeURIComponent(params.get('assignment'))}`, { credentials: 'same-origin' });
                if (!response.ok) throw new Error('Задание недоступно');
                state.assignmentContext = (await response.json()).assignment;
                const spec = state.assignmentContext.specification;
                $('lab-assignment-title').textContent = spec.title;
                $('lab-assignment-instruction').textContent = spec.instruction;
                if (state.ready) await applyAssignmentContext();
            } catch (error) { setNotice(error.message); }
        }
        const projectId = Number(params.get('project'));
        if (state.user && Number.isSafeInteger(projectId) && projectId > 0) {
            state.requestedProjectId = projectId;
            if (state.ready) await openProject(projectId);
        }
    }

    async function applyAssignmentContext() {
        if (!state.assignmentContext || state.assignmentApplied || !state.ready) return;
        state.assignmentApplied = true;
        const spec = state.assignmentContext.specification;
        try {
            if (spec.region !== state.region) await loadRegion(spec.region);
            (spec.layers || []).forEach((id) => { const layer = state.layers.find((item) => item.id === id); if (layer) layer.visible = true; });
            renderLayerManager();
            await syncActiveLayers();
            const settings = spec.initial_settings || {};
            if (Array.isArray(settings.objects)) {
                settings.objects.forEach((feature) => {
                    if (feature?.type === 'Feature' && feature.geometry) {
                        addObject(feature.geometry, String(feature.properties?.name || 'Исходный объект').slice(0, 120));
                    }
                });
            }
            if (Array.isArray(settings.center) && settings.center.length === 2 &&
                settings.center.every((value) => Number.isFinite(value)) &&
                Number.isFinite(settings.zoom) && settings.zoom >= 4 && settings.zoom <= 13) {
                state.map.jumpTo({ center: settings.center, zoom: settings.zoom });
            }
        } catch (error) {
            setNotice(`Часть слоёв задания недоступна: ${error.message}`);
        } finally {
            $('lab-assignment-banner').hidden = false;
            ws?.mountAssignmentBackLink($('lab-assignment-submit'), { id: 'lab-assignment-back', className: 'lab-btn ga-assignment-back', position: 'before' });
            switchTab('projects');
        }
    }

    function serializeWorkspaceState() {
        return {
            region: state.region,
            center: state.map ? [state.map.getCenter().lng, state.map.getCenter().lat] : REGION_CENTERS[state.region],
            zoom: state.map ? state.map.getZoom() : 6.7,
            layers: state.layers.map((l) => ({ id: l.id, visible: l.visible, opacity: l.opacity })),
            objects: state.objects,
            compareItems: state.compareItems,
            analysisResults: state.lastAnalysis,
            comparisonResults: state.lastCompare,
        };
    }

    async function refreshProjectsList() {
        if (!state.user) return;
        const r = await fetch('/api/laboratory/projects', { credentials: 'same-origin' });
        if (!r.ok) return;
        const d = await r.json();
        const box = $('lab-projects-list');
        box.innerHTML = (d.projects || []).length ? '' : '<p class="lab-muted">Сохранённых исследований пока нет. Выберите участок на карте, выполните анализ и нажмите «Сохранить».</p>';
        (d.projects || []).forEach((p) => {
            const row = document.createElement('div');
            row.className = 'lab-obj-item' + (state.activeProjectId === p.id ? ' selected' : '');
            row.innerHTML = `<div><strong>${escapeHtml(p.title)}</strong><div class="lab-muted">${escapeHtml(REGION_TITLES[p.region] || p.region)}</div></div>
                <div class="lab-row-actions">
                    <button type="button" class="lab-btn" data-open="${p.id}">Открыть</button>
                    <button type="button" class="lab-btn" data-del="${p.id}">✕</button>
                </div>`;
            row.querySelector(`button[data-open="${p.id}"]`).addEventListener('click', () => openProject(p.id));
            row.querySelector(`button[data-del="${p.id}"]`).addEventListener('click', () => deleteProject(p.id));
            box.appendChild(row);
        });
    }

    async function saveProject(isUpdate) {
        if (state.saving) return;
        const titleInput = $('lab-proj-title');
        const title = (titleInput?.value || '').trim();
        if (!title) {
            setTabNotice('lab-proj-notice', 'Введите название исследования.');
            titleInput?.focus();
            return;
        }
        setTabNotice('lab-proj-notice', '');
        state.saving = true;
        const saveBtn = $('lab-proj-save');
        const updateBtn = $('lab-proj-update');
        if (saveBtn) saveBtn.disabled = true;
        if (updateBtn) updateBtn.disabled = true;
        try {
            const body = {
                title,
                description: ($('lab-proj-desc')?.value || '').trim(),
                region: state.region,
                state: serializeWorkspaceState(),
            };
            const url = isUpdate && state.activeProjectId ? `/api/laboratory/projects/${state.activeProjectId}` : '/api/laboratory/projects';
            const method = isUpdate && state.activeProjectId ? 'PUT' : 'POST';
            const res = await fetch(url, { method, credentials: 'same-origin', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
            const d = await res.json().catch(() => ({}));
            if (!res.ok) {
                setTabNotice('lab-proj-notice', d.detail || 'Ошибка сохранения исследования.');
                return;
            }
            state.activeProjectId = d.project.id;
            state.dirty = false;
            if (updateBtn) updateBtn.hidden = false;
            if (state.assignmentContext) {
                const linked = await fetch(`/api/education/assignments/${encodeURIComponent(state.assignmentContext.id)}/work`, {
                    method: 'PUT', credentials: 'same-origin', headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ project_id: state.activeProjectId }),
                });
                if (!linked.ok) {
                    setNotice('Исследование сохранено, но задание больше не принимает работу.');
                    setTabNotice('lab-proj-notice', 'Исследование сохранено, но задание больше не принимает работу.');
                } else {
                    setTabNotice('lab-proj-notice', 'Исследование сохранено и привязано к заданию.');
                }
            } else {
                setTabNotice('lab-proj-notice', 'Исследование сохранено.');
            }
            await refreshProjectsList();
        } finally {
            state.saving = false;
            if (saveBtn) saveBtn.disabled = false;
            if (updateBtn) updateBtn.disabled = false;
        }
    }

    async function openProject(id) {
        const res = await fetch(`/api/laboratory/projects/${id}`, { credentials: 'same-origin' });
        if (!res.ok) {
            const errData = await res.json().catch(() => ({}));
            const msg = errData.detail || `Исследование недоступно (HTTP ${res.status})`;
            setNotice(msg);
            ws?.showContextBanner($('lab-shell') || document.querySelector('.lab-shell'), {
                code: res.status === 404 ? 'not_found' : 'project_unavailable',
                severity: 'error',
                title: 'Исследование не найдено или недоступно',
                message: msg,
                actions: [{ label: '← Вернуться в кабинет', href: '/education' }],
            });
            return;
        }
        const { project } = await res.json();
        const st = project.state || {};
        if (st.studio) { location.href = `/studio?project=${project.id}`; return; }
        if (st.hydrology) { location.href = `/hydrology?project=${project.id}`; return; }
        state.activeProjectId = project.id;
        $('lab-proj-title').value = project.title || '';
        $('lab-proj-desc').value = project.description || '';
        $('lab-proj-update').hidden = false;
        if (st.region && REGION_TITLES[st.region] && st.region !== state.region) await loadRegion(st.region);
        if (Array.isArray(st.layers)) {
            st.layers.forEach((sl) => {
                const target = state.layers.find((l) => l.id === sl.id);
                if (target) { target.visible = !!sl.visible; target.opacity = Number(sl.opacity || 0.75); }
            });
            renderLayerManager();
            await syncActiveLayers();
        }
        if (Array.isArray(st.objects)) { state.objects = st.objects; renderUserObjects(); }
        if (Array.isArray(st.compareItems)) { state.compareItems = st.compareItems; renderCompareChips(); }
        state.lastAnalysis = st.analysisResults || null;
        state.lastCompare = st.comparisonResults || null;
        const timelineLink = $('lab-timeline-link');
        timelineLink.hidden = !st.timelineAnalysis;
        if (st.timelineAnalysis) {
            const analysis = st.timelineAnalysis;
            timelineLink.href = `/timeline?${new URLSearchParams({ region: project.region,
                ...(Number.isInteger(analysis.datasetVersion) ? {version:analysis.datasetVersion} : {}),
                indicator: analysis.indicator || 'population_avg', year: String(analysis.year || ''),
                oktmo: analysis.selected?.[0] || '' })}`;
        }
        if (st.center && st.zoom) state.map.jumpTo({ center: st.center, zoom: st.zoom });
        state.dirty = false;
        setTabNotice('lab-proj-notice', '');
        await refreshProjectsList();
    }

    async function deleteProject(id) {
        await fetch(`/api/laboratory/projects/${id}`, { method: 'DELETE', credentials: 'same-origin' });
        if (state.activeProjectId === id) { state.activeProjectId = null; $('lab-proj-update').hidden = true; }
        await refreshProjectsList();
    }

    // --- Educational Scenarios ---
    function renderScenarios() {
        const box = $('lab-scenarios-list');
        if (!box) return;
        box.innerHTML = '';
        SCENARIOS.forEach((sc) => {
            const card = document.createElement('div');
            card.className = 'lab-card-sub';
            card.innerHTML = `
                <h3>${escapeHtml(sc.title)}</h3>
                <p><strong>Цель:</strong> ${escapeHtml(sc.goal)}</p>
                <ol style="margin:4px 0;padding-left:18px;">${sc.steps.map((s) => `<li>${escapeHtml(s)}</li>`).join('')}</ol>
                <p class="lab-muted"><strong>Пояснение:</strong> ${escapeHtml(sc.explain)}</p>
                <button type="button" class="lab-btn lab-btn-primary">▶ Запустить сценарий</button>
            `;
            card.querySelector('button').addEventListener('click', () => runScenario(sc.action));
            box.appendChild(card);
        });
    }

    async function runScenario(action) {
        if (action === 'compare') {
            state.compareItems = [
                { val: 'rostov:60601000', label: 'Азовский район (РО)' },
                { val: 'krasnodar:03726000', label: 'Сочи (КК)' },
            ];
            renderCompareChips();
            switchTab('compare');
            await runCompare();
        } else if (action === 'analyze') {
            if (state.region !== 'krasnodar') await loadRegion('krasnodar');
            state.layers.forEach((l) => { if (l.id === 'hypsometric' || l.id === 'worldcover') l.visible = true; });
            renderLayerManager();
            await syncActiveLayers();
            addObject({ type: 'Polygon', coordinates: [[[39.8, 44.1], [40.1, 44.1], [40.1, 44.3], [39.8, 44.3], [39.8, 44.1]]] }, 'Учебный участок (предгорья КК)');
            state.map.jumpTo({ center: [39.95, 44.2], zoom: 10 });
            await runTerritoryAnalysis();
        } else if (action === 'buffer') {
            if (state.region !== 'rostov') await loadRegion('rostov');
            state.layers.forEach((l) => { if (l.id === 'settlements' || l.id === 'rivers') l.visible = true; });
            renderLayerManager();
            await syncActiveLayers();
            addObject({ type: 'Point', coordinates: [39.7187, 47.2225] }, 'Опорная точка (Ростов-на-Дону)');
            $('lab-buffer-radius').value = '10000';
            await runBuffer();
            await runTerritoryAnalysis();
        }
    }

    // --- Export (PNG, PDF, CSV, GeoJSON) ---
    function exportReport(fmt) {
        if (fmt === 'csv') {
            const rows = [];
            if (state.lastAnalysis) {
                rows.push('metric,value');
                rows.push(`area_km2,${state.lastAnalysis.area_km2}`);
                rows.push(`perimeter_km,${state.lastAnalysis.perimeter_or_length_km}`);
                rows.push(`settlements_inside,${state.lastAnalysis.settlements_inside_count}`);
                if (state.lastAnalysis.terrain) {
                    rows.push(`elev_min_m,${state.lastAnalysis.terrain.elev_min_m ?? ''}`);
                    rows.push(`elev_mean_m,${state.lastAnalysis.terrain.elev_mean_m ?? ''}`);
                    rows.push(`elev_max_m,${state.lastAnalysis.terrain.elev_max_m ?? ''}`);
                }
            } else if (state.lastCompare) {
                rows.push('name,region,oktmo,area_km2,elev_mean_m,slope_mean_deg');
                state.lastCompare.municipalities.forEach((m) => {
                    rows.push(`"${m.name}",${m.region},${m.oktmo},${m.area_km2 ?? ''},${m.terrain_morphometry?.elev_mean_m ?? ''},${m.terrain_morphometry?.slope_mean_deg ?? ''}`);
                });
            }
            if (!rows.length) { alert('Сначала выполните анализ или сравнение.'); return; }
            const blob = new Blob(['\ufeff', rows.join('\r\n')], { type: 'text/csv;charset=utf-8' });
            const url = URL.createObjectURL(blob);
            const a = document.createElement('a'); a.href = url; a.download = `geoatlas-lab-${state.region}.csv`; a.click();
            setTimeout(() => URL.revokeObjectURL(url), 2000);
            return;
        }
        const gl = state.map && state.map.getCanvas();
        if (!gl) return;
        try { gl.toDataURL('image/png'); } catch (_) { alert('Экспорт недоступен из-за ограничений CORS.'); return; }

        const out = document.createElement('canvas');
        out.width = 1684; out.height = 1190;
        const ctx = out.getContext('2d');
        ctx.fillStyle = '#FFFFFF'; ctx.fillRect(0, 0, out.width, out.height);
        ctx.fillStyle = '#0F172A'; ctx.font = 'bold 28px Inter, Arial, sans-serif';
        ctx.fillText(`GeoAtlas Лаборатория · ${REGION_TITLES[state.region]}`, 36, 44);
        ctx.font = '18px Inter, Arial, sans-serif'; ctx.fillStyle = '#475569';
        const pitch = state.map.getPitch();
        const note = pitch > 10 ? `Перспективная 3D-визуализация (наклон ${Math.round(pitch)}°, без единого масштаба)` : `Ортографический вид (2D, зум ${state.map.getZoom().toFixed(1)})`;
        ctx.fillText(`${note} · ${new Date().toLocaleDateString('ru-RU')}`, 36, 74);
        ctx.drawImage(gl, 36, 98, 1612, 960);
        ctx.strokeStyle = '#94A3B8'; ctx.strokeRect(36, 98, 1612, 960);
        ctx.fillStyle = '#334155'; ctx.font = '15px Inter, Arial, sans-serif';
        ctx.fillText('Источники: OpenStreetMap (ODbL 1.0) · Copernicus DEM GLO-30 · ESA WorldCover 2021 · Росстат', 36, 1105);
        if (state.lastAnalysis) {
            ctx.fillText(`Анализ: площадь ${state.lastAnalysis.area_km2} км², периметр ${state.lastAnalysis.perimeter_or_length_km} км, НП внутри: ${state.lastAnalysis.settlements_inside_count}`, 36, 1135);
        }

        if (fmt === 'png') {
            out.toBlob((blob) => {
                if (!blob) return;
                const url = URL.createObjectURL(blob);
                const a = document.createElement('a'); a.href = url; a.download = `geoatlas-lab-${state.region}.png`; a.click();
                setTimeout(() => URL.revokeObjectURL(url), 2000);
            }, 'image/png');
        } else {
            const b64 = out.toDataURL('image/jpeg', 0.92).split(',')[1];
            const bin = atob(b64);
            const bytes = new Uint8Array(bin.length);
            for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
            const enc = new TextEncoder(), chunks = [], offs = [];
            let pos = 0;
            const push = (v) => { const b = typeof v === 'string' ? enc.encode(v) : v; chunks.push(b); pos += b.length; };
            const obj = (id, b) => { offs[id] = pos; push(`${id} 0 obj\n`); push(b); push('\nendobj\n'); };
            push('%PDF-1.4\n%\xFF\xFF\xFF\xFF\n');
            obj(1, '<< /Type /Catalog /Pages 2 0 R >>');
            obj(2, '<< /Type /Pages /Kids [3 0 R] /Count 1 >>');
            obj(3, '<< /Type /Page /Parent 2 0 R /MediaBox [0 0 842 595] /Resources << /XObject << /Im0 4 0 R >> >> /Contents 5 0 R >>');
            offs[4] = pos;
            push(`4 0 obj\n<< /Type /XObject /Subtype /Image /Width ${out.width} /Height ${out.height} /ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /DCTDecode /Length ${bytes.length} >>\nstream\n`);
            push(bytes); push('\nendstream\nendobj\n');
            const st = 'q 842 0 0 595 0 0 cm /Im0 Do Q';
            obj(5, `<< /Length ${st.length} >>\nstream\n${st}\nendstream`);
            const xp = pos;
            push('xref\n0 6\n0000000000 65535 f \n');
            for (let i = 1; i <= 5; i++) push(`${String(offs[i]).padStart(10, '0')} 00000 n \n`);
            push(`trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n${xp}\n%%EOF`);
            const blob = new Blob(chunks, { type: 'application/pdf' });
            const url = URL.createObjectURL(blob);
            const a = document.createElement('a'); a.href = url; a.download = `geoatlas-lab-report-${state.region}.pdf`; a.click();
            setTimeout(() => URL.revokeObjectURL(url), 2000);
        }
    }

    function switchTab(name) {
        document.querySelectorAll('.lab-tab').forEach((t) => {
            const on = t.getAttribute('data-tab') === name;
            t.classList.toggle('active', on);
            t.setAttribute('aria-selected', on ? 'true' : 'false');
        });
        document.querySelectorAll('.lab-tab-pane').forEach((p) => { p.hidden = p.id !== `lab-tab-${name}`; });
    }

    function bindEvents() {
        $('lab-toggle-layers')?.addEventListener('click', () => {
            const collapsed = $('lab-layers-panel').classList.toggle('collapsed');
            $('lab-toggle-layers').setAttribute('aria-expanded', String(!collapsed));
            if (!collapsed && window.innerWidth <= 960) {
                $('lab-results-panel')?.classList.add('collapsed');
                $('lab-toggle-results')?.setAttribute('aria-expanded', 'false');
            }
            window.setTimeout(() => state.map && state.map.resize(), 120);
        });
        $('lab-layers-close')?.addEventListener('click', () => {
            $('lab-layers-panel').classList.add('collapsed');
            $('lab-toggle-layers')?.setAttribute('aria-expanded', 'false');
            $('lab-toggle-layers')?.focus();
        });
        $('lab-toggle-results')?.addEventListener('click', () => {
            const collapsed = $('lab-results-panel').classList.toggle('collapsed');
            $('lab-toggle-results').setAttribute('aria-expanded', String(!collapsed));
            if (!collapsed && window.innerWidth <= 960) {
                $('lab-layers-panel')?.classList.add('collapsed');
                $('lab-toggle-layers')?.setAttribute('aria-expanded', 'false');
            }
            window.setTimeout(() => state.map && state.map.resize(), 120);
        });
        $('lab-results-close')?.addEventListener('click', () => {
            $('lab-results-panel')?.classList.add('collapsed');
            $('lab-toggle-results')?.setAttribute('aria-expanded', 'false');
            $('lab-toggle-results')?.focus();
            window.setTimeout(() => state.map && state.map.resize(), 120);
        });
        ['change', 'blur'].forEach((ev) => {
            $('lab-circle-radius')?.addEventListener(ev, (e) => clampNumericInput(e.target, 100, 50000, 5000));
            $('lab-buffer-radius')?.addEventListener(ev, (e) => clampNumericInput(e.target, 10, 50000, 3000));
        });
        $('lab-proj-title')?.addEventListener('input', () => { state.dirty = true; });
        $('lab-proj-desc')?.addEventListener('input', () => { state.dirty = true; });
        $('lab-region')?.addEventListener('change', (e) => loadRegion(e.target.value));
        document.querySelectorAll('.lab-tool-btn').forEach((b) => b.addEventListener('click', () => setDrawTool(b.getAttribute('data-tool'))));
        $('lab-draw-finish')?.addEventListener('click', finishDraw);
        $('lab-draw-undo')?.addEventListener('click', () => {
            if (state.drawTool && state.drawCoords.length) { state.drawCoords.pop(); updateDrawPreview(); }
            else if (state.history.length) { state.objects = JSON.parse(state.history.pop()); renderUserObjects(); }
        });
        $('lab-edit-vertices')?.addEventListener('click', (e) => {
            state.vertexEdit = !state.vertexEdit;
            e.currentTarget.classList.toggle('active', state.vertexEdit);
            renderVertexHandles();
        });
        $('lab-obj-save')?.addEventListener('click', () => {
            const sel = state.objects.find((o) => o.id === state.selectedObjId);
            if (!sel) return;
            sel.properties.name = ($('lab-obj-name').value || '').trim() || sel.properties.name;
            sel.properties.description = ($('lab-obj-desc').value || '').trim();
            sel.properties.color = $('lab-obj-color').value || '#2563EB';
            state.dirty = true;
            renderUserObjects();
        });
        $('lab-obj-delete')?.addEventListener('click', () => {
            pushHistory();
            state.objects = state.objects.filter((o) => o.id !== state.selectedObjId);
            state.selectedObjId = null;
            state.dirty = true;
            renderUserObjects();
        });
        $('lab-clear-objects')?.addEventListener('click', () => { pushHistory(); state.objects = []; state.selectedObjId = null; state.dirty = true; renderUserObjects(); });
        $('lab-export-geojson')?.addEventListener('click', () => {
            const blob = new Blob([JSON.stringify({ type: 'FeatureCollection', features: state.objects }, null, 2)], { type: 'application/geo+json;charset=utf-8' });
            const url = URL.createObjectURL(blob);
            const a = document.createElement('a'); a.href = url; a.download = `geoatlas-objects-${state.region}.geojson`; a.click();
            setTimeout(() => URL.revokeObjectURL(url), 2000);
        });
        $('lab-import-geojson')?.addEventListener('change', async (e) => {
            const file = e.target.files && e.target.files[0];
            if (!file) return;
            if (file.size > 512 * 1024) {
                setTabNotice('lab-objects-notice', 'Файл GeoJSON превышает 512 КБ.');
                e.target.value = '';
                return;
            }
            try {
                const parsed = JSON.parse(await file.text());
                const feats = parsed.type === 'FeatureCollection' ? parsed.features : (parsed.type === 'Feature' ? [parsed] : []);
                if (!Array.isArray(feats) || feats.length > 200) {
                    setTabNotice('lab-objects-notice', 'Некорректный GeoJSON или более 200 объектов.');
                    e.target.value = '';
                    return;
                }
                pushHistory();
                let added = 0;
                feats.forEach((f) => {
                    if (!f || !f.geometry || !['Point', 'LineString', 'Polygon', 'MultiPolygon'].includes(f.geometry.type)) return;
                    const name = String(f.properties?.name || 'Импортированный объект').replace(/<[^>]+>/g, '').slice(0, 120);
                    const desc = String(f.properties?.description || '').replace(/<[^>]+>/g, '').slice(0, 400);
                    addObject(f.geometry, name, '#10B981', desc);
                    added += 1;
                });
                setTabNotice('lab-objects-notice', added ? `Импортировано объектов: ${added}.` : 'Подходящих объектов в GeoJSON не найдено.');
            } catch (_) {
                setTabNotice('lab-objects-notice', 'Ошибка чтения JSON. Проверьте формат файла.');
            }
            e.target.value = '';
        });

        $('lab-btn-buffer')?.addEventListener('click', runBuffer);
        $('lab-run-buffer')?.addEventListener('click', runBuffer);
        $('lab-btn-analyze')?.addEventListener('click', runTerritoryAnalysis);
        $('lab-run-analyze')?.addEventListener('click', runTerritoryAnalysis);
        $('lab-btn-2d3d')?.addEventListener('click', () => {
            state.mode = state.mode === '3d' ? '2d' : '3d';
            state.map?.easeTo({ pitch: state.mode === '3d' ? 45 : 0, duration: 300 });
            saveWsState();
        });
        $('lab-btn-reset-extent')?.addEventListener('click', () => {
            const b = state.bundles[state.region]?.bounds;
            if (b && state.adapter) state.adapter.resetExtent([[b[0][1], b[0][0]], [b[1][1], b[1][0]]]);
        });
        $('lab-btn-reset-state')?.addEventListener('click', () => {
            ws?.state.reset('laboratory');
            state.layers = LAYER_DEFS.map((d) => ({ ...d, visible: d.defaultOn }));
            renderLayerManager();
            syncActiveLayers();
            ws?.showObjectCard($('lab-object-card'), null);
            const b = state.bundles[state.region]?.bounds;
            if (b && state.adapter) state.adapter.resetExtent([[b[0][1], b[0][0]], [b[1][1], b[1][0]]]);
        });
        if (ws) {
            ws.bindFullscreen($('lab-btn-fullscreen'), $('lab-shell'), {
                getMap: () => state.map,
                labelIdle: '⛶',
                labelActive: '✕',
            });
            ws.mountSearch($('lab-ws-search'), {
                getRegion: () => state.region,
                placeholder: 'Поиск МО или НП…',
                onSelect: (it) => {
                    if (it.oktmo) state.selectedOktmo = it.oktmo;
                    state.adapter?.focus(it);
                    ws.showObjectCard($('lab-object-card'), it, {
                        capabilities: { ...(it.capabilities || {}), laboratory: false, studio: true, timeline: true, remoteSensing: true },
                    });
                    syncLabCrossLinks();
                },
            });
            ws.mountExportMenu($('lab-ws-export'), [
                { id: 'png', label: '🖼️ Карта PNG', onClick: () => exportReport('png') },
                { id: 'pdf', label: '📄 Отчёт PDF', onClick: () => exportReport('pdf') },
                { id: 'csv', label: '📊 Таблица CSV', onClick: () => exportReport('csv') },
                { id: 'geojson', label: '🧭 Объекты GeoJSON', onClick: () => $('lab-export-geojson')?.click() },
            ]);
        }
        $('lab-cmp-add')?.addEventListener('click', () => {
            const sel = $('lab-cmp-select');
            if (!sel || !sel.value || state.compareItems.length >= 5) return;
            if (state.compareItems.some((x) => x.val === sel.value)) return;
            state.compareItems.push({ val: sel.value, label: sel.options[sel.selectedIndex].textContent });
            renderCompareChips();
        });
        $('lab-cmp-run')?.addEventListener('click', runCompare);
        $('lab-proj-save')?.addEventListener('click', () => saveProject(false));
        $('lab-proj-update')?.addEventListener('click', () => saveProject(true));
        $('lab-assignment-submit')?.addEventListener('click', async () => {
            if (!state.assignmentContext) return;
            if (!state.activeProjectId) {
                $('lab-results-panel')?.classList.remove('collapsed');
                $('lab-toggle-results')?.setAttribute('aria-expanded', 'true');
                switchTab('projects');
                setTabNotice('lab-proj-notice', 'Сначала сохраните исследование перед отправкой преподавателю.');
                $('lab-proj-title')?.focus();
                return;
            }
            if (!window.confirm('Отправить сохранённое исследование на проверку преподавателю?')) return;
            const btn = $('lab-assignment-submit');
            if (btn) btn.disabled = true;
            try {
                const response = await fetch(`/api/education/assignments/${encodeURIComponent(state.assignmentContext.id)}/submissions`, {
                    method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ project_id: state.activeProjectId, description: $('lab-proj-desc').value.trim() }),
                });
                if (!response.ok) {
                    const data = await response.json().catch(() => ({}));
                    setNotice(data.detail || 'Не удалось отправить работу');
                    return;
                }
                state.dirty = false;
                location.href = '/education';
            } finally {
                if (btn) btn.disabled = false;
            }
        });
        window.addEventListener('beforeunload', (e) => {
            if (state.dirty && (state.objects.length > 0 || state.activeProjectId !== null)) {
                e.preventDefault();
                e.returnValue = '';
            }
        }, { signal: pageAbort.signal });
        $('lab-report-png')?.addEventListener('click', () => exportReport('png'));
        $('lab-report-pdf')?.addEventListener('click', () => exportReport('pdf'));
        $('lab-report-csv')?.addEventListener('click', () => exportReport('csv'));
        document.querySelectorAll('.lab-tab').forEach((t) => t.addEventListener('click', () => switchTab(t.getAttribute('data-tab'))));
        window.addEventListener('geoatlas:theme-change', (e) => {
            const theme = e?.detail?.theme || currentTheme();
            state.map?.getSource('basemap')?.setTiles?.([theme === 'dark' ? BASEMAP_DARK : BASEMAP_LIGHT]);
        }, { signal: pageAbort.signal });
        window.addEventListener('pagehide', () => {
            pageAbort.abort();
            state.abortCtrl?.abort();
            state.regionAbort?.abort();
            state.cmpAbort?.abort();
            state.spotMarkers.forEach((m) => m.remove());
            state.vertexMarkers.forEach((m) => m.remove());
            state.spotMarkers = [];
            state.vertexMarkers = [];
            destroyCharts();
            try { state.map?.remove(); } catch (_) {}
            state.map = null;
        }, { once: true });
    }

    function init() {
        if (window.innerWidth <= 960) {
            $('lab-layers-panel')?.classList.add('collapsed');
            $('lab-results-panel')?.classList.add('collapsed');
            $('lab-toggle-layers')?.setAttribute('aria-expanded', 'false');
            $('lab-toggle-results')?.setAttribute('aria-expanded', 'false');
        }
        ws?.mountAssignmentBackLink(document.querySelector('.lab-toolbar .lab-tb-group'), { id: 'lab-assignment-back', className: 'lab-btn ga-assignment-back', position: 'prepend' });
        const layersPanel = $('lab-layers-panel');
        const layersList = $('lab-layers-list');
        if (layersPanel && layersList && !$('lab-link-3d')) {
            const wrap = document.createElement('div');
            wrap.id = 'lab-cross-links';
            wrap.style.cssText = 'display:flex;gap:6px;padding:0 12px 8px;flex-wrap:wrap;';
            const a3d = document.createElement('a');
            a3d.id = 'lab-link-3d';
            a3d.className = 'lab-btn';
            a3d.style.textDecoration = 'none';
            a3d.title = '3D-карта и рельеф';
            a3d.textContent = '🏔️ 3D / Топо';
            const aRs = document.createElement('a');
            aRs.id = 'lab-link-rs';
            aRs.className = 'lab-btn';
            aRs.style.textDecoration = 'none';
            aRs.title = 'Спутниковые наблюдения (ДЗЗ)';
            aRs.textContent = '🛰️ Спутник';
            wrap.append(a3d, aRs);
            layersPanel.insertBefore(wrap, layersList);
            syncLabCrossLinks();
        }
        if (ws && _ctxRes.notice && !_isPinned) {
            ws.showContextBanner($('lab-shell') || document.querySelector('.lab-shell'), _ctxRes.notice);
        }
        renderLayerManager();
        renderUserObjects();
        renderScenarios();
        bindEvents();
        initMap();
        initProjects();
    }

    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init, { once: true });
    else init();
})();
