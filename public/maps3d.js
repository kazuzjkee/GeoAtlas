(function () {
    'use strict';

    // Условная статистическая высота: максимум серии при масштабе 1× равен 7 км.
    const HEIGHT_BASE = 7000;
    const MISSING_COLOR = '#9CA3AF';
    const SIGNED_INDICATORS = new Set(['natural_growth', 'migration_growth']);
    const INDICATOR_ORDER = [
        'population_avg',
        'population_density',
        'average_wage',
        'investments_per_capita',
        'agriculture_output',
        'housing_commissioned',
        'births',
        'deaths',
        'natural_growth',
        'migration_growth',
        'preschool_places',
        'preschool_pupils',
    ];
    const PALETTES = {
        geo: ['#1E3A8A', '#1D4ED8', '#0EA5E9', '#FDE047', '#F59E0B'],
        teal: ['#134E4A', '#0F766E', '#14B8A6', '#A3E635', '#FACC15'],
        sunset: ['#4C1D95', '#7C3AED', '#DB2777', '#FB923C', '#F59E0B'],
    };
    const EMPTY_FC = { type: 'FeatureCollection', features: [] };
    const REGION_TITLES = {
        rostov: 'Ростовская область',
        krasnodar: 'Краснодарский край',
    };
    const BASEMAP_LIGHT = 'https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Light_Gray_Base/MapServer/tile/{z}/{y}/{x}';
    const BASEMAP_DARK = 'https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Dark_Gray_Base/MapServer/tile/{z}/{y}/{x}';
    const BASEMAP_ATTRIBUTION = 'Tiles &copy; <a href="https://www.esri.com/" target="_blank" rel="noopener">Esri</a> &mdash; Esri, DeLorme, NAVTEQ';
    const DERIVED_TERRAIN_LAYERS = ['slope', 'aspect', 'tri', 'relief'];
    const WORLDCOVER_CLASSES = [
        ['#006400', 'Деревья'],
        ['#ffbb22', 'Кустарники'],
        ['#ffff4c', 'Травы'],
        ['#f096ff', 'Пашня'],
        ['#fa0000', 'Застройка'],
        ['#b4b4b4', 'Голые пов.'],
        ['#0064c8', 'Водоёмы'],
        ['#0096a0', 'Болота'],
    ];
    const SLOPE_CLASSES = [
        ['#d1fae5', '0–5°'],
        ['#fde047', '5–15°'],
        ['#fb923c', '15–25°'],
        ['#ef4444', '25–35°'],
        ['#7f1d1d', '≥35°'],
    ];
    const ASPECT_CLASSES = [
        ['#ef4444', 'С'],
        ['#f97316', 'СВ'],
        ['#eab308', 'В'],
        ['#22c55e', 'ЮВ'],
        ['#06b6d4', 'Ю'],
        ['#3b82f6', 'ЮЗ'],
        ['#8b5cf6', 'З'],
        ['#ec4899', 'СЗ'],
        ['#94a3b8', 'Плоские (<1°)'],
    ];

    const state = {
        region: 'rostov',
        indicator: 'population_avg',
        year: null,
        palette: 'geo',
        verticalScale: 1,
        pitch: 48,
        bearing: 0,
        mode: '3d',
        view: 'statistics',
        terrainMeta: null,
        terrainStyle: 'map',
        sentinelCatalog: null,
        terrainOpacity: 0.75,
        worldcoverYear: '2021',
        contourInterval: 'auto',
        contourLabels: true,
        spotHeights: true,
        topoHypso: false,
        contourMarkers: [],
        spotMarkers: [],
        spotData: null,
        measureMode: 'none',
        measurePoints: [],
        measureFinished: false,
        measureMarkers: [],
        pendingOktmo: null,
        terrainToken: 0,
        profilePicking: false,
        profilePoints: [],
        profileData: null,
        profileChart: null,
        centerMarkers: [],
        bundle: null,
        featureCollection: EMPTY_FC,
        cache: new Map(),
        request: null,
        selected: null,
        hoveredId: null,
        popup: null,
        map: null,
        summary: null,
        ready: false,
        basemapUrl: '',
    };

    const el = {};
    let resizeObserver = null;

    function $(id) { return document.getElementById(id); }

    function currentTheme() {
        return document.documentElement.getAttribute('data-theme') === 'dark' ? 'dark' : 'light';
    }

    function basemapUrlForTheme(theme) {
        return theme === 'dark' ? BASEMAP_DARK : BASEMAP_LIGHT;
    }

    function formatNumber(value, digits) {
        if (value === null || value === undefined || !Number.isFinite(Number(value))) return '—';
        const abs = Math.abs(Number(value));
        const fraction = digits !== undefined ? digits : (abs >= 100 ? 0 : 2);
        return new Intl.NumberFormat('ru-RU', {
            maximumFractionDigits: fraction,
            minimumFractionDigits: 0,
        }).format(Number(value));
    }

    function formatSigned(value) {
        const text = formatNumber(value);
        return Number(value) > 0 ? '+' + text : text;
    }

    function pluralTerritories(count) {
        const mod10 = count % 10;
        const mod100 = count % 100;
        if (mod10 === 1 && mod100 !== 11) return 'муниципалитет';
        if (mod10 >= 2 && mod10 <= 4 && (mod100 < 12 || mod100 > 14)) return 'муниципалитета';
        return 'муниципалитетов';
    }

    function setText(node, text) {
        if (node) node.textContent = text;
    }

    function getIndicatorMeta(key) {
        return (state.bundle && state.bundle.metadata && state.bundle.metadata.indicators
            && state.bundle.metadata.indicators[key]) || {};
    }

    function populateIndicatorSelect() {
        if (!el.indicator) return;
        const meta = (state.bundle && state.bundle.metadata && state.bundle.metadata.indicators) || {};
        const keys = INDICATOR_ORDER.filter((key) => meta[key] || (state.bundle.years_by_indicator || {})[key]);
        Object.keys(meta).forEach((key) => {
            if (!keys.includes(key)) keys.push(key);
        });
        el.indicator.innerHTML = keys.map((key) => {
            const info = meta[key] || {};
            const name = info.name || key;
            return `<option value="${key}">${name}</option>`;
        }).join('');
        if (!keys.includes(state.indicator)) state.indicator = keys[0] || '';
        el.indicator.value = state.indicator;
    }

    function populateYearSelect(years) {
        if (!el.year) return;
        const ordered = years.slice().sort((a, b) => b - a);
        el.year.innerHTML = ordered.map((year) => `<option value="${year}">${year}</option>`).join('');
        el.year.value = String(state.year);
    }

    function yearsForIndicator(key) {
        if (!state.bundle) return [];
        const years = (state.bundle.years_by_indicator || {})[key];
        if (Array.isArray(years) && years.length) return years.map(Number);
        const info = getIndicatorMeta(key);
        return Array.isArray(info.years) ? info.years.map(Number) : [];
    }

    function valueForFeature(feature, key, year) {
        const territory = state.bundle.territories[feature.oktmo];
        if (!territory) return null;
        const entry = (territory.indicators || {})[key];
        if (!entry || !entry.series) return null;
        const raw = entry.series[String(year)];
        if (raw === null || raw === undefined || raw === '') return null;
        const value = Number(raw);
        return Number.isFinite(value) ? value : null;
    }

    function buildFeatureCollection() {
        const key = state.indicator;
        const year = state.year;
        const signed = SIGNED_INDICATORS.has(key);
        const rows = [];

        (state.bundle.features || []).forEach((feature, index) => {
            const oktmo = feature.oktmo || '';
            const territory = oktmo ? state.bundle.territories[oktmo] : null;
            const value = oktmo ? valueForFeature(feature, key, year) : null;
            rows.push({
                feature,
                index,
                oktmo,
                name: (territory && territory.name) || feature.name || 'Без названия',
                type: (territory && territory.type) || '',
                value,
                signed,
            });
        });

        const values = rows.filter((row) => row.value !== null).map((row) => row.value);
        const min = values.length ? Math.min(...values) : 0;
        const max = values.length ? Math.max(...values) : 0;
        const maxAbs = values.length ? Math.max(Math.abs(min), Math.abs(max)) : 0;
        const missing = rows.filter((row) => row.value === null).length;

        const fc = {
            type: 'FeatureCollection',
            features: rows.map((row) => {
                let rawHeight = 0;
                let colorValue = 0;
                if (row.value !== null) {
                    if (signed) {
                        rawHeight = maxAbs > 0 ? (Math.abs(row.value) / maxAbs) * HEIGHT_BASE : 0;
                        colorValue = row.value;
                    } else {
                        rawHeight = max > 0 ? (row.value / max) * HEIGHT_BASE : 0;
                        colorValue = row.value;
                    }
                }
                return {
                    type: 'Feature',
                    id: row.index + 1,
                    properties: {
                        oktmo: row.oktmo,
                        name: row.name,
                        type: row.type,
                        value: row.value,
                        colorValue,
                        rawHeight,
                        hasData: row.value !== null,
                        year,
                        indicator: key,
                    },
                    geometry: row.feature.geojson,
                };
            }),
        };

        state.summary = {
            indicator: key,
            year,
            signed,
            min,
            max,
            maxAbs,
            missing,
            total: rows.length,
            withData: values.length,
            heightMax: maxAbs > 0 ? HEIGHT_BASE * state.verticalScale : 0,
        };
        return fc;
    }

    function colorExpression() {
        const summary = state.summary;
        const missingCase = ['==', ['get', 'hasData'], false];
        if (!summary) return MISSING_COLOR;

        if (summary.signed) {
            const neutral = '#CBD5E1';
            const negative = '#B91C1C';
            const positive = '#1D4ED8';
            if (summary.min < 0 && summary.max > 0) {
                return [
                    'case', missingCase, MISSING_COLOR,
                    ['interpolate', ['linear'], ['get', 'colorValue'],
                        summary.min, negative, 0, neutral, summary.max, positive],
                ];
            }
            if (summary.max > 0) {
                return [
                    'case', missingCase, MISSING_COLOR,
                    ['interpolate', ['linear'], ['get', 'colorValue'], 0, neutral, summary.max, positive],
                ];
            }
            return ['case', missingCase, MISSING_COLOR, negative];
        }

        const palette = PALETTES[state.palette] || PALETTES.geo;
        if (summary.max > summary.min) {
            return [
                'case', missingCase, MISSING_COLOR,
                ['interpolate', ['linear'], ['get', 'colorValue'],
                    summary.min, palette[0], summary.max, palette[4]],
            ];
        }
        return ['case', missingCase, MISSING_COLOR, palette[2]];
    }

    function heightExpression() {
        if (state.mode !== '3d') return 0;
        return ['*', ['get', 'rawHeight'], state.verticalScale];
    }

    function buildMapStyle() {
        return {
            version: 8,
            sources: {
                basemap: {
                    type: 'raster',
                    tiles: [basemapUrlForTheme(currentTheme())],
                    tileSize: 256,
                    maxzoom: 19,
                    attribution: BASEMAP_ATTRIBUTION,
                },
                municipalities: {
                    type: 'geojson',
                    data: EMPTY_FC,
                },
                selected: {
                    type: 'geojson',
                    data: EMPTY_FC,
                },
            },
            layers: [
                {
                    id: 'basemap',
                    type: 'raster',
                    source: 'basemap',
                    paint: { 'raster-opacity': 0.94, 'raster-saturation': currentTheme() === 'dark' ? -0.35 : -0.18 },
                },
                {
                    id: 'm3d-flat',
                    type: 'fill',
                    source: 'municipalities',
                    paint: {
                        'fill-color': MISSING_COLOR,
                        'fill-opacity': 0.76,
                    },
                },
                {
                    id: 'm3d-extrusion',
                    type: 'fill-extrusion',
                    source: 'municipalities',
                    paint: {
                        'fill-extrusion-color': MISSING_COLOR,
                        'fill-extrusion-height': heightExpression(),
                        'fill-extrusion-base': 0,
                        'fill-extrusion-opacity': 0.78,
                        'fill-extrusion-vertical-gradient': true,
                    },
                },
                {
                    id: 'm3d-outline',
                    type: 'line',
                    source: 'municipalities',
                    paint: {
                        'line-color': currentTheme() === 'dark' ? 'rgba(226,232,240,0.55)' : 'rgba(255,255,255,0.78)',
                        'line-width': 1,
                    },
                },
                {
                    id: 'm3d-selected',
                    type: 'line',
                    source: 'selected',
                    paint: {
                        'line-color': '#F59E0B',
                        'line-width': 3,
                    },
                },
            ],
        };
    }

    function initMap() {
        if (typeof maplibregl === 'undefined') {
            showFallback('Библиотека трёхмерной картографии не загрузилась.');
            return false;
        }
        let supported = true;
        try {
            supported = maplibregl.supported ? maplibregl.supported() : true;
        } catch (error) {
            supported = false;
        }
        if (!supported) {
            showFallback();
            return false;
        }

        state.basemapUrl = basemapUrlForTheme(currentTheme());
        try {
            state.map = new maplibregl.Map({
                container: 'm3d-map',
                style: buildMapStyle(),
                center: [41.0, 47.2],
                zoom: 6.6,
                pitch: state.pitch,
                bearing: state.bearing,
                maxPitch: 75,
                minZoom: 4,
                maxZoom: 13,
                dragRotate: true,
                attributionControl: false,
                antialias: true,
                preserveDrawingBuffer: true,
            });
        } catch (error) {
            showFallback('Не удалось создать WebGL-контекст.');
            return false;
        }

        state.map.addControl(new maplibregl.AttributionControl({
            compact: false,
            customAttribution: 'Данные: Росстат / «Если быть точным», CC BY 4.0 · Границы: OpenStreetMap, ODbL 1.0 · Copernicus Sentinel data 2025 / Element 84',
        }), 'bottom-right');
        state.map.addControl(new maplibregl.ScaleControl({ maxWidth: 110, unit: 'metric' }), 'bottom-right');

        state.popup = new maplibregl.Popup({
            closeButton: false,
            closeOnClick: false,
            offset: 12,
            className: 'm3d-popup',
        });

        state.map.on('load', () => {
            bindMapInteractions();
            state.map.resize();
            loadRegion(state.region);
        });

        state.map.on('error', (event) => {
            const message = event && event.error && event.error.message ? event.error.message : '';
            if (message && /webgl|context/i.test(message)) {
                showError('Потерян WebGL-контекст. Перезагрузите страницу или откройте аналитическую 2D-карту.');
            }
        });

        state.map.on('webglcontextlost', (event) => {
            if (event && event.preventDefault) event.preventDefault();
            showError('WebGL-контекст потерян. Перезагрузите страницу или откройте аналитическую 2D-карту.');
        });

        state.map.on('rotate', () => { syncCameraInputs(); syncCompass(); });
        state.map.on('pitch', syncCameraInputs);
        state.map.on('zoom', () => { syncCenterLabels(); applyContourFilter(); });
        state.map.on('moveend', syncContourLabels);

        return true;
    }

    function bindMapInteractions() {
        const map = state.map;
        if (!map) return;

        map.on('mousemove', (event) => {
            const layers = state.mode === '3d' ? ['m3d-extrusion', 'm3d-flat'] : ['m3d-flat'];
            const features = map.queryRenderedFeatures(event.point, { layers });
            if (!features.length) {
                setHovered(null);
                return;
            }
            setHovered(features[0], event.lngLat);
        });

        map.on('mouseout', () => setHovered(null, null));

        map.on('click', (event) => {
            if (state.measureMode !== 'none') {
                addMeasurePoint(event.lngLat);
                return;
            }
            if (state.view === 'terrain') {
                if (state.profilePicking) chooseProfilePoint(event.lngLat);
                else inspectTerrainPoint(event.lngLat);
                return;
            }
            const layers = state.mode === '3d' ? ['m3d-extrusion', 'm3d-flat'] : ['m3d-flat'];
            const features = map.queryRenderedFeatures(event.point, { layers });
            if (!features.length) return;
            selectFeature(features[0].properties || {});
        });
    }

    function setHovered(feature, lngLat) {
        const map = state.map;
        if (!map) return;
        const props = feature && feature.properties ? feature.properties : null;
        const id = props ? `${props.oktmo}:${props.indicator}:${props.year}` : null;
        if (id === state.hoveredId) {
            if (props && lngLat) state.popup.setLngLat(lngLat);
            return;
        }
        state.hoveredId = id;
        map.getCanvas().style.cursor = props ? 'pointer' : '';
        if (!props || !lngLat) {
            state.popup.remove();
            return;
        }
        state.popup
            .setLngLat(lngLat)
            .setHTML(tooltipHtml(props))
            .addTo(map);
    }

    function tooltipHtml(props) {
        const hasData = props.hasData === true || props.hasData === 'true';
        const value = hasData
            ? `${state.summary && state.summary.signed ? formatSigned(props.value) : formatNumber(props.value)} ${getIndicatorMeta(props.indicator).unit || ''}`
            : 'Нет данных';
        const year = props.year ? ` · ${props.year}` : '';
        return `<div class="m3d-tooltip"><strong>${escapeHtml(props.name || 'Территория')}</strong>`
            + `<span>${escapeHtml(value)}${year}</span></div>`;
    }

    function escapeHtml(value) {
        return String(value === null || value === undefined ? '' : value)
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;')
            .replace(/'/g, '&#39;');
    }

    function selectFeature(props) {
        if (!props || !props.oktmo) return;
        const feature = state.featureCollection.features.find((item) => item.properties.oktmo === props.oktmo);
        if (!feature) return;
        state.selected = { oktmo: props.oktmo, name: props.name, value: props.value, hasData: props.hasData };

        const selectedSource = state.map && state.map.getSource('selected');
        if (selectedSource) {
            selectedSource.setData({
                type: 'FeatureCollection',
                features: [{ type: 'Feature', properties: { oktmo: props.oktmo }, geometry: feature.geometry }],
            });
        }

        renderCard(feature.properties);
        setPanelOpen(true);
    }

    function renderCard(props) {
        if (!el.card) return;
        const meta = getIndicatorMeta(state.indicator);
        const unit = meta.unit || '';
        const hasData = props.hasData === true || props.hasData === 'true';
        const values = state.featureCollection.features
            .map((item) => item.properties.value)
            .filter((value) => value !== null && value !== undefined && Number.isFinite(Number(value)))
            .map(Number)
            .sort((a, b) => a - b);

        el.card.hidden = false;
        setText(el.cardName, props.name || 'Территория');
        setText(el.cardType, props.type || 'Муниципальное образование');
        setText(el.cardValue, hasData ? (state.summary.signed ? formatSigned(props.value) : formatNumber(props.value)) : 'Нет данных');
        setText(el.cardUnit, hasData ? unit : '');

        let detail = '';
        if (hasData) {
            const numeric = Number(props.value);
            const rank = values.filter((value) => value > numeric).length + 1;
            const median = values.length
                ? (values.length % 2
                    ? values[(values.length - 1) / 2]
                    : (values[values.length / 2 - 1] + values[values.length / 2]) / 2)
                : null;
            const relation = median === null
                ? ''
                : (numeric === median ? 'на уровне медианы'
                    : (numeric > median ? `выше медианы на ${formatNumber(Math.abs(numeric - median))}` : `ниже медианы на ${formatNumber(Math.abs(numeric - median))}`));
            detail = `Год: <strong>${props.year}</strong> · Место: <strong>${rank} из ${values.length}</strong> по показателю`
                + (relation ? ` · ${relation} ${unit ? '· ' + escapeHtml(unit) : ''}` : '');
        } else {
            detail = `<span class="m3d-missing">Значение за ${props.year} год отсутствует в источнике; ноль не подставляется.</span>`;
        }
        if (el.cardDetail) el.cardDetail.innerHTML = detail;

        if (el.cardOpen) {
            el.cardOpen.href = `/map/${state.region}?passport=${encodeURIComponent(props.oktmo)}&center=${encodeURIComponent(props.name || '')}`;
        }
        if (el.cardAnalytics) {
            el.cardAnalytics.href = `/analytics?region=${encodeURIComponent(state.region)}&oktmo=${encodeURIComponent(props.oktmo)}`;
        }
        if ($('m3d-card-lab')) {
            const labLayer = state.view === 'terrain' ? (state.terrainStyle === 'map' || state.terrainStyle === 'topo' ? 'hypsometric' : state.terrainStyle) : 'stats';
            $('m3d-card-lab').href = window.GeoAtlasWorkspace?.context
                ? window.GeoAtlasWorkspace.context.buildUrl('/laboratory', { region: state.region, oktmo: props.oktmo, layer: labLayer, indicator: state.indicator, year: props.year })
                : `/laboratory?region=${encodeURIComponent(state.region)}&oktmo=${encodeURIComponent(props.oktmo)}&layer=${encodeURIComponent(labLayer)}`;
        }
        persistM3dState();
    }

    function clearSelection() {
        state.selected = null;
        if (el.card) el.card.hidden = true;
        const source = state.map && state.map.getSource('selected');
        if (source) source.setData(EMPTY_FC);
    }

    function applySelection(options) {
        if (!state.bundle) return;
        const opts = options || {};
        const years = yearsForIndicator(state.indicator);
        if (!years.length) {
            showError('Для выбранного показателя нет опубликованных лет.');
            return;
        }
        if (opts.resetYear || !years.includes(Number(state.year))) {
            state.year = years[years.length - 1];
        }
        populateYearSelect(years);

        const fc = buildFeatureCollection();
        state.featureCollection = fc;
        const source = state.map && state.map.getSource('municipalities');
        if (source) source.setData(fc);

        updatePaint();
        if (state.view === 'terrain') applyViewVisibility();
        updateLegend();
        if (state.pendingOktmo) {
            const targetOktmo = state.pendingOktmo;
            state.pendingOktmo = null;
            focusTerritoryByOktmo(targetOktmo);
        }
        updateToolbar();
        updateUrl();

        if (state.selected) {
            const selected = fc.features.find((item) => item.properties.oktmo === state.selected.oktmo);
            if (selected) {
                if (state.view === 'terrain') renderTerrainCard(selected.properties.oktmo, selected.properties.name);
                else renderCard(selected.properties);
            } else {
                clearSelection();
            }
        }

        if (!state.ready) {
            state.map.once('idle', () => {
                state.ready = true;
                window._maps3dReady = true;
                hideLoading();
            });
            window.setTimeout(() => {
                if (!state.ready) {
                    state.ready = true;
                    window._maps3dReady = true;
                    hideLoading();
                }
            }, 6000);
        } else {
            hideLoading();
        }
    }

    function updatePaint() {
        if (!state.map) return;
        const color = colorExpression();
        try {
            state.map.setPaintProperty('m3d-flat', 'fill-color', color);
            state.map.setPaintProperty('m3d-extrusion', 'fill-extrusion-color', color);
            state.map.setPaintProperty('m3d-extrusion', 'fill-extrusion-height', heightExpression());
        } catch (error) {
            // Style may still be loading; the next selection will retry.
        }
    }

    function updateToolbar() {
        const meta = getIndicatorMeta(state.indicator);
        setText(el.toolbarRegion, REGION_TITLES[state.region] || state.region);
        setText(el.toolbarIndicator, state.view === 'terrain' ? 'Copernicus DEM GLO-30' : (meta.name || state.indicator));
        setText(el.toolbarYear, state.view === 'terrain' ? 'DSM · EGM2008' : (state.year || '—'));
    }

    function updateLegend() {
        const summary = state.summary;
        if (!summary) return;
        const meta = getIndicatorMeta(summary.indicator);
        const palette = PALETTES[state.palette] || PALETTES.geo;
        setText(el.legendTitle, meta.name || summary.indicator);
        setText(el.legendYear, summary.year);
        setText(el.legendUnit, meta.unit || '');

        if (summary.signed) {
            if (el.legendBar) {
                el.legendBar.style.background = 'linear-gradient(90deg, #B91C1C 0%, #CBD5E1 50%, #1D4ED8 100%)';
            }
            setText(el.legendMin, `${formatSigned(summary.min)}`);
            setText(el.legendMax, `${formatSigned(summary.max)}`);
            setText(el.legendNote, `Расходящаяся шкала: отрицательные значения — красным, положительные — синим. Высота ∝ |значение|: 0 → 0 м, ${formatNumber(summary.maxAbs)} → ${formatNumber(HEIGHT_BASE * state.verticalScale)} м. Это статистика, не рельеф.`);
        } else {
            if (el.legendBar) {
                el.legendBar.style.background = `linear-gradient(90deg, ${palette.join(', ')})`;
            }
            setText(el.legendMin, formatNumber(summary.min));
            setText(el.legendMax, formatNumber(summary.max));
            setText(el.legendNote, `Линейная шкала высоты: 0 → 0 м, ${formatNumber(summary.max)} → ${formatNumber(HEIGHT_BASE * state.verticalScale)} м. Цвет — от минимума к максимуму. Высота столбца — статистика, не рельеф.`);
        }

        setText(el.legendMissing, summary.missing
            ? `Нет данных за ${summary.year} год: ${summary.missing} из ${summary.total} ${pluralTerritories(summary.total)} (не заменены нулями).`
            : `Данные за ${summary.year} год: ${summary.withData} из ${summary.total} ${pluralTerritories(summary.total)}.`);

        if (el.palette) {
            el.palette.disabled = summary.signed;
            el.palette.title = summary.signed ? 'Для знаковых показателей используется расходящаяся шкала' : '';
        }
        updateSource();
    }

    function updateSource() {
        const metadata = (state.bundle && state.bundle.metadata) || {};
        const parts = [];
        if (metadata.attribution) parts.push(metadata.attribution);
        if (metadata.license) parts.push(`Лицензия: ${metadata.license}`);
        if (metadata.geometry_source) parts.push(`Границы: ${metadata.geometry_source}`);
        if (metadata.missing_value_policy) parts.push(metadata.missing_value_policy);
        setText(el.source, parts.length ? parts.join(' · ') : 'Источник: Росстат / «Если быть точным», CC BY 4.0.');
    }

    function updateUrl() {
        try {
            const params = new URLSearchParams(window.location.search);
            params.set('region', state.region);
            params.set('view', state.view);
            if (state.view === 'terrain') params.set('layer', state.terrainStyle);
            else params.delete('layer');
            params.set('indicator', state.indicator);
            if (state.year) params.set('year', String(state.year));
            window.history.replaceState(null, '', `${window.location.pathname}?${params.toString()}`);
        } catch (error) {
            // URL syncing is best-effort and must never break the map.
        }
    }

    function syncCameraInputs() {
        if (!state.map) return;
        const pitch = Math.round(state.map.getPitch());
        const bearing = Math.round(state.map.getBearing());
        if (el.pitch && document.activeElement !== el.pitch) el.pitch.value = String(pitch);
        if (el.bearing && document.activeElement !== el.bearing) el.bearing.value = String(bearing);
        setText(el.pitchValue, `${pitch}°`);
        setText(el.bearingValue, `${bearing}°`);
        if (state.mode === '3d' && !state.map.isEasing()) state.pitch = pitch;
        state.bearing = bearing >= 0 ? bearing : bearing + 360;
    }

    function fitRegion(target) {
        if (!state.map || !state.bundle) return;
        const bounds = state.bundle.bounds;
        const mobile = window.matchMedia && window.matchMedia('(max-width: 900px)').matches;
        const pitch = target && Number.isFinite(target.pitch) ? target.pitch : state.pitch;
        const bearing = target && Number.isFinite(target.bearing) ? target.bearing : state.bearing;
        state.pitch = pitch;
        state.bearing = bearing;
        if (Array.isArray(bounds) && bounds.length === 2) {
            // REGION_BOUNDS is published as [[min_lat, min_lon], [max_lat, max_lon]].
            const mapBounds = [
                [bounds[0][1], bounds[0][0]],
                [bounds[1][1], bounds[1][0]],
            ];
            state.map.fitBounds(mapBounds, {
                padding: mobile
                    ? { top: 120, bottom: 80, left: 24, right: 24 }
                    : { top: 90, bottom: 85, left: 55, right: state.view === 'terrain' ? 65 : 100 },
                duration: 0,
            });
            state.map.jumpTo({ pitch, bearing });
        } else {
            state.map.jumpTo({ center: [41.0, 47.2], zoom: 6.5, pitch, bearing });
        }
        syncCameraInputs();
    }

    async function loadRegion(region) {
        const rk = REGION_TITLES[region] ? region : 'rostov';
        if (state.view === 'terrain') {
            ++state.terrainToken;
            removeTerrain();
            clearProfile();
            state.terrainMeta = null;
            if (el.point) el.point.hidden = true;
        }
        state.region = rk;
        refreshHydroBasinsAvailability(rk);
        persistM3dState();
        state.ready = false;
        window._maps3dReady = false;
        if (el.region) el.region.value = rk;
        if (el.fallbackLink) el.fallbackLink.href = `/analytics?region=${encodeURIComponent(rk)}`;
        clearSelection();
        setPanelOpen(false);
        hideError();
        showLoading();

        if (state.request) {
            state.request.abort();
            state.request = null;
        }

        const cached = state.cache.get(rk);
        if (cached) {
            state.bundle = cached;
            window.GeoAtlasTelemetry?.open(`maps3d:${rk}`);
            populateIndicatorSelect();
            const hadPending = !!state.pendingOktmo;
            applySelection();
            if (!hadPending && !state.selected) fitRegion();
            if (state.view === 'terrain') enableTerrain();
            return;
        }

        const controller = new AbortController();
        state.request = controller;
        try {
            const response = await fetch(`/api/analytics/historical?region=${encodeURIComponent(rk)}`, {
                credentials: 'same-origin',
                signal: controller.signal,
                headers: { Accept: 'application/json' },
            });
            if (!response.ok) throw new Error(`HTTP ${response.status}`);
            const data = await response.json();
            if (controller.signal.aborted) return;
            if (!data || !data.territories || !Array.isArray(data.features)) {
                throw new Error('Некорректный ответ с данными муниципалитетов');
            }
            state.cache.set(rk, data);
            state.bundle = data;
            window.GeoAtlasTelemetry?.open(`maps3d:${rk}`);
            populateIndicatorSelect();
            const hadPending = !!state.pendingOktmo;
            applySelection();
            if (!hadPending && !state.selected) fitRegion();
            if (state.view === 'terrain') enableTerrain();
        } catch (error) {
            if (error && error.name === 'AbortError') return;
            showError(`Не удалось загрузить статистику: ${error && error.message ? error.message : 'неизвестная ошибка'}`);
        } finally {
            if (state.request === controller) state.request = null;
        }
    }

    function bindControls() {
        if (el.region) {
            el.region.addEventListener('change', () => {
                state.indicator = 'population_avg';
                state.year = null;
                loadRegion(el.region.value);
            });
        }

        if (el.indicator) {
            el.indicator.addEventListener('change', () => {
                state.indicator = el.indicator.value;
                state.year = null;
                persistM3dState();
                applySelection({ resetYear: true });
            });
        }

        if (el.year) {
            el.year.addEventListener('change', () => {
                state.year = Number(el.year.value);
                applySelection();
            });
        }

        if (el.palette) {
            el.palette.addEventListener('change', () => {
                state.palette = el.palette.value;
                if (state.summary && state.summary.signed) return;
                updatePaint();
                updateLegend();
            });
        }

        if (el.scale) {
            el.scale.addEventListener('input', () => {
                state.verticalScale = Number(el.scale.value) || 1;
                setText(el.scaleValue, `${state.verticalScale.toFixed(1)}×`);
                if (state.summary) state.summary.heightMax = HEIGHT_BASE * state.verticalScale;
                if (state.map) {
                    try {
                        if (state.view === 'terrain' && state.mode === '3d') state.map.setTerrain({ source: 'm3d-dem', exaggeration: state.verticalScale });
                        else state.map.setPaintProperty('m3d-extrusion', 'fill-extrusion-height', heightExpression());
                    } catch (error) {}
                }
                if (state.view === 'statistics') updateLegend();
            });
        }

        on('m3d-view-stat', () => switchView('statistics'));
        on('m3d-view-terrain', () => {
            if (state.terrainStyle === 'topo') {
                state.terrainStyle = 'map';
                if ($('m3d-terrain-style')) $('m3d-terrain-style').value = 'map';
            }
            switchView('terrain');
        });
        on('m3d-view-topo', () => {
            state.terrainStyle = 'topo';
            if ($('m3d-terrain-style')) $('m3d-terrain-style').value = 'topo';
            switchView('terrain', true);
        });
        const terrainStyleSelect = $('m3d-terrain-style');
        if (terrainStyleSelect) terrainStyleSelect.addEventListener('change', () => {
            state.terrainStyle = terrainStyleSelect.value;
            updateUrl();
            if (state.terrainStyle === 'sentinel') updateSentinelLayer();
            applyViewVisibility();
            updateViewUI();
            syncContourLabels();
            syncSpotMarkers();
        });
        for (const id of ['m3d-sentinel-period', 'm3d-sentinel-mode']) {
            $(id)?.addEventListener('change', () => { updateSentinelLayer(); updateViewUI(); });
        }
        const contourIntervalSelect = $('m3d-contour-interval');
        if (contourIntervalSelect) contourIntervalSelect.addEventListener('change', () => {
            state.contourInterval = contourIntervalSelect.value || 'auto';
            applyContourFilter();
            updateViewUI();
            syncContourLabels();
        });
        const contourLabelsCb = $('m3d-contour-labels');
        if (contourLabelsCb) contourLabelsCb.addEventListener('change', () => {
            state.contourLabels = !!contourLabelsCb.checked;
            syncContourLabels();
        });
        const spotHeightsCb = $('m3d-spot-heights');
        if (spotHeightsCb) spotHeightsCb.addEventListener('change', () => {
            state.spotHeights = !!spotHeightsCb.checked;
            syncSpotMarkers();
        });
        const topoHypsoCb = $('m3d-topo-hypso');
        if (topoHypsoCb) topoHypsoCb.addEventListener('change', () => {
            state.topoHypso = !!topoHypsoCb.checked;
            applyViewVisibility();
        });
        on('m3d-compass', () => {
            if (state.map) state.map.easeTo({ bearing: 0, duration: 220 });
        });
        document.querySelectorAll('.m3d-measure-btn').forEach((btn) => {
            btn.addEventListener('click', () => setMeasureMode(btn.getAttribute('data-measure') || 'none'));
        });
        on('m3d-measure-undo', undoMeasurePoint);
        on('m3d-measure-finish', finishMeasure);
        on('m3d-measure-clear', () => setMeasureMode('none', true));
        on('m3d-measure-geojson', () => exportMeasurements('geojson'));
        on('m3d-measure-csv', () => exportMeasurements('csv'));
        on('m3d-export-png', () => exportMap('png'));
        on('m3d-export-pdf', () => exportMap('pdf'));
        const wcYearSelect = $('m3d-wc-year');
        if (wcYearSelect) wcYearSelect.addEventListener('change', () => {
            state.worldcoverYear = wcYearSelect.value === '2020' ? '2020' : '2021';
            if (state.map && state.map.getSource('m3d-worldcover-data')) {
                const src = state.map.getSource('m3d-worldcover-data');
                if (src && src.setTiles) src.setTiles([`/api/analytics/land-cover/tiles/${state.region}/${state.worldcoverYear}/{z}/{x}/{y}.png`]);
            }
            updateViewUI();
        });
        const opacityInput = $('m3d-terrain-opacity');
        if (opacityInput) opacityInput.addEventListener('input', () => {
            state.terrainOpacity = Math.max(0.15, Math.min(1, Number(opacityInput.value) / 100));
            setText($('m3d-terrain-opacity-value'), `${Math.round(state.terrainOpacity * 100)}%`);
            applyViewVisibility();
        });
        for (const id of ['m3d-layer-rivers', 'm3d-layer-water', 'm3d-layer-centers', 'm3d-layer-boundaries']) {
            const checkbox = $(id);
            if (checkbox) checkbox.addEventListener('change', applyViewVisibility);
        }
        const hydroBasinsCb = $('m3d-layer-hydro-basins');
        if (hydroBasinsCb) hydroBasinsCb.addEventListener('change', toggleHydroBasinsLayer);
        on('m3d-profile-toggle', () => {
            if (state.view !== 'terrain') return;
            clearProfile();
            state.profilePicking = true;
            $('m3d-profile-toggle').textContent = 'Выберите первую точку на карте';
            if (el.point) {
                el.point.hidden = false;
                el.point.style.pointerEvents = 'none';
                el.point.textContent = 'Выберите первую точку профиля на карте.';
            }
            setPanelOpen(false);
        });
        on('m3d-profile-clear', clearProfile);
        on('m3d-profile-export', exportProfile);

        if (el.pitch) {
            el.pitch.addEventListener('input', () => {
                const pitch = Number(el.pitch.value);
                setText(el.pitchValue, `${Math.round(pitch)}°`);
                if (state.map) state.map.easeTo({ pitch, duration: 80 });
            });
        }

        if (el.bearing) {
            el.bearing.addEventListener('input', () => {
                const bearing = Number(el.bearing.value);
                setText(el.bearingValue, `${Math.round(bearing)}°`);
                if (state.map) state.map.easeTo({ bearing, duration: 80 });
            });
        }

        on('m3d-zoom-in', () => state.map && state.map.zoomIn({ duration: 180 }));
        on('m3d-zoom-out', () => state.map && state.map.zoomOut({ duration: 180 }));
        on('m3d-rotate-left', () => state.map && state.map.easeTo({ bearing: state.map.getBearing() - 15, duration: 160 }));
        on('m3d-rotate-right', () => state.map && state.map.easeTo({ bearing: state.map.getBearing() + 15, duration: 160 }));
        on('m3d-tilt-up', () => state.map && state.map.easeTo({ pitch: Math.min(75, state.map.getPitch() + 6), duration: 160 }));
        on('m3d-tilt-down', () => state.map && state.map.easeTo({ pitch: Math.max(0, state.map.getPitch() - 6), duration: 160 }));
        on('m3d-reset', () => {
            if (el.pitch) el.pitch.value = '48';
            if (el.bearing) el.bearing.value = '0';
            setText(el.pitchValue, '48°');
            setText(el.bearingValue, '0°');
            fitRegion({ pitch: 48, bearing: 0 });
        });
        if (window.GeoAtlasWorkspace) {
            window.GeoAtlasWorkspace.bindFullscreen(el.fullscreen, el.shell, {
                getMap: () => state.map,
                labelIdle: 'Полный экран',
                labelActive: 'Выйти из полного экрана',
            });
        } else {
            on('m3d-fullscreen', toggleFullscreen);
        }
        on('m3d-mode', toggleMode);
        on('m3d-retry', () => loadRegion(state.region));
        on('m3d-card-close', clearSelection);
        on('m3d-panel-close', () => setPanelOpen(false));
        on('m3d-panel-toggle', () => setPanelOpen(!el.panel.classList.contains('open')));

        document.addEventListener('fullscreenchange', () => {
            window.setTimeout(() => state.map && state.map.resize(), 120);
            setText(el.fullscreen, document.fullscreenElement ? 'Выйти из полного экрана' : 'Полный экран');
        });

        window.addEventListener('geoatlas:theme-change', (event) => {
            const theme = event && event.detail && event.detail.theme ? event.detail.theme : currentTheme();
            applyThemeToMap(theme);
        });

        window.addEventListener('resize', () => state.map && state.map.resize());
        setupM3dWorkspace();
    }

    let _hydroCatalogCache = null;
    async function refreshHydroBasinsAvailability(region) {
        const cb = $('m3d-layer-hydro-basins');
        const label = cb ? cb.closest('label') : null;
        if (!cb || !label) return;
        try {
            if (!_hydroCatalogCache) {
                const res = await fetch('/api/hydrology/catalog', { credentials: 'same-origin' });
                if (res.ok) _hydroCatalogCache = await res.json();
            }
            const info = _hydroCatalogCache && _hydroCatalogCache.regions ? _hydroCatalogCache.regions[region] : null;
            const available = !!(info && info.layers && info.layers.basins && info.layers.basins.available);
            label.hidden = !available;
            label.style.display = available ? '' : 'none';
            if (!available && cb.checked) {
                cb.checked = false;
                toggleHydroBasinsLayer();
            }
        } catch (err) {
            label.hidden = true;
            label.style.display = 'none';
        }
    }

    let _m3dInitialized = false;
    function persistM3dState() {
        if (!_m3dInitialized || !window.GeoAtlasWorkspace) return;
        window.GeoAtlasWorkspace.state.save('maps3d', {
            region: state.region,
            view: state.view,
            terrainStyle: state.terrainStyle,
            mode: state.mode,
            indicator: state.indicator,
        });
        if (window.GeoAtlasWorkspace.context) {
            const ok = state.selected?.oktmo || state.selected?.properties?.oktmo || '';
            const label = state.selected?.name || state.selected?.properties?.name || '';
            const layer = state.view === 'terrain' ? state.terrainStyle : '';
            window.GeoAtlasWorkspace.context.save({
                region: state.region,
                oktmo: ok,
                view: state.view,
                layer,
                indicator: state.indicator,
                year: state.year || undefined,
                module: 'maps3d',
                label,
                path: window.GeoAtlasWorkspace.context.buildUrl('/maps3d', {
                    region: state.region,
                    view: state.view,
                    layer,
                    oktmo: ok,
                    indicator: state.view === 'statistics' ? state.indicator : '',
                    year: state.view === 'statistics' ? state.year : '',
                }),
            });
        }
    }

    function setupM3dWorkspace() {
        const ws = window.GeoAtlasWorkspace;
        if (!ws) return;
        ws.mountSearch($('m3d-ws-search'), {
            getRegion: () => state.region || 'rostov',
            placeholder: 'Поиск муниципалитета / центра…',
            onSelect: async (item) => {
                if (item.region && item.region !== state.region && REGION_TITLES[item.region]) {
                    state.pendingOktmo = item.oktmo || null;
                    await loadRegion(item.region);
                }
                if (item.oktmo && state.featureCollection && state.featureCollection.features.some(f => String(f.properties.oktmo) === String(item.oktmo))) {
                    focusTerritoryByOktmo(item.oktmo);
                } else if (state.map) {
                    ws.adaptMap(state.map).focus(item);
                }
            },
        });
        ws.mountExportMenu($('m3d-ws-export'), [
            { id: 'png', label: 'PNG-экспорт (3D)', onClick: () => exportMap('png') },
            { id: 'pdf', label: 'PDF (A4)', onClick: () => exportMap('pdf') },
        ], { label: 'Экспорт' });
        on('m3d-ws-reset-state', () => {
            ws.state.reset('maps3d');
            clearSelection();
            state.indicator = 'population_avg';
            state.year = null;
            state.terrainStyle = 'map';
            if (state.mode === '2d') toggleMode();
            if ($('m3d-terrain-style')) $('m3d-terrain-style').value = 'map';
            switchView('statistics');
            loadRegion('rostov');
            if (el.pitch) el.pitch.value = '48';
            if (el.bearing) el.bearing.value = '0';
            setText(el.pitchValue, '48°');
            setText(el.bearingValue, '0°');
        });
    }

    function on(id, handler) {
        const node = $(id);
        if (node) node.addEventListener('click', handler);
    }

    function setPanelOpen(open) {
        if (!el.panel) return;
        el.panel.classList.toggle('open', !!open);
        if (el.panelToggle) el.panelToggle.setAttribute('aria-expanded', open ? 'true' : 'false');
    }

    function focusTerritoryByOktmo(oktmo) {
        if (!state.map || !state.featureCollection) return;
        const feat = state.featureCollection.features.find((f) => String(f.properties.oktmo) === String(oktmo));
        if (!feat) return;
        state.selected = { oktmo: feat.properties.oktmo, name: feat.properties.name };
        const selSrc = state.map.getSource('selected');
        if (selSrc) selSrc.setData({ type: 'FeatureCollection', features: [feat] });

        const ring = feat.geometry && feat.geometry.type === 'Polygon'
            ? feat.geometry.coordinates[0]
            : (feat.geometry && feat.geometry.type === 'MultiPolygon' ? feat.geometry.coordinates[0][0] : null);
        if (Array.isArray(ring) && ring.length) {
            let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
            for (const pt of ring) {
                if (pt[0] < minX) minX = pt[0];
                if (pt[1] < minY) minY = pt[1];
                if (pt[0] > maxX) maxX = pt[0];
                if (pt[1] > maxY) maxY = pt[1];
            }
            if (Number.isFinite(minX)) {
                state.map.fitBounds([[minX, minY], [maxX, maxY]], {
                    padding: 60, maxZoom: 10.5, pitch: state.mode === '3d' ? Math.max(40, state.pitch) : 0, duration: 550,
                });
            }
        }
        if (state.view === 'terrain') {
            renderTerrainCard(feat.properties.oktmo, feat.properties.name);
        } else {
            renderCard(feat.properties);
        }
        setPanelOpen(true);
    }

    function removeTerrain() {
        if (!state.map) return;
        state.centerMarkers.forEach((marker) => marker.remove());
        state.centerMarkers = [];
        state.contourMarkers.forEach((marker) => marker.remove());
        state.contourMarkers = [];
        state.spotMarkers.forEach((marker) => marker.remove());
        state.spotMarkers = [];
        state.spotData = null;
        state.map.setTerrain(null);
        const layerIds = ['m3d-profile-line', 'm3d-hillshade', 'm3d-hypsometric', 'm3d-contours-minor', 'm3d-contours-major', 'm3d-worldcover', 'm3d-sentinel', 'm3d-water', 'm3d-hydro-basins-fill', 'm3d-hydro-basins-line', 'm3d-rivers', 'm3d-centers'];
        const sourceIds = ['m3d-profile-data', 'm3d-dem', 'm3d-hypsometric-data', 'm3d-contours-data', 'm3d-worldcover-data', 'm3d-sentinel-data', 'm3d-water-data', 'm3d-hydro-basins-data', 'm3d-rivers-data', 'm3d-centers-data'];
        if ($('m3d-layer-hydro-basins')) $('m3d-layer-hydro-basins').checked = false;
        for (const lyr of DERIVED_TERRAIN_LAYERS) {
            layerIds.push(`m3d-${lyr}`);
            sourceIds.push(`m3d-${lyr}-data`);
        }
        for (const id of layerIds) {
            if (state.map.getLayer(id)) state.map.removeLayer(id);
        }
        for (const id of sourceIds) {
            if (state.map.getSource(id)) state.map.removeSource(id);
        }
    }

    async function toggleHydroBasinsLayer() {
        const cb = $('m3d-layer-hydro-basins');
        if (!state.map || !cb) return;
        const visible = state.view === 'terrain' && cb.checked;
        if (!cb.checked) {
            for (const lid of ['m3d-hydro-basins-fill', 'm3d-hydro-basins-line']) {
                if (state.map.getLayer(lid)) state.map.setLayoutProperty(lid, 'visibility', 'none');
            }
            return;
        }
        const region = state.region, token = state.terrainToken;
        if (!state.map.getSource('m3d-hydro-basins-data')) {
            try {
                const res = await fetch(`/api/hydrology/${encodeURIComponent(region)}/layers/basins`, { credentials: 'same-origin' });
                if (!res.ok) throw new Error(`HTTP ${res.status}`);
                const geojson = await res.json();
                if (token !== state.terrainToken || region !== state.region || !cb.checked) return;
                const beforeId = state.map.getLayer('m3d-outline') ? 'm3d-outline' : 'm3d-flat';
                state.map.addSource('m3d-hydro-basins-data', { type: 'geojson', data: geojson, attribution: 'HydroSHEDS v1 © WWF' });
                state.map.addLayer({ id: 'm3d-hydro-basins-fill', type: 'fill', source: 'm3d-hydro-basins-data',
                    paint: { 'fill-color': '#0d9488', 'fill-opacity': 0.18 } }, beforeId);
                state.map.addLayer({ id: 'm3d-hydro-basins-line', type: 'line', source: 'm3d-hydro-basins-data',
                    paint: { 'line-color': '#0f766e', 'line-width': 1.5 } }, beforeId);
            } catch (_) {
                cb.checked = false;
                setText($('m3d-terrain-resolution'), 'Гидрологические водосборы не установлены; 3D-рельеф работает без изменений.');
                return;
            }
        }
        for (const lid of ['m3d-hydro-basins-fill', 'm3d-hydro-basins-line']) {
            if (state.map.getLayer(lid)) state.map.setLayoutProperty(lid, 'visibility', visible ? 'visible' : 'none');
        }
    }

    async function updateSentinelLayer() {
        if (!state.map || state.view !== 'terrain' || state.terrainStyle !== 'sentinel' || !state.map.getSource('m3d-dem')) return;
        const region = state.region, token = state.terrainToken;
        try {
            if (!state.sentinelCatalog) {
                const response = await fetch('/api/remote-sensing/catalog', { cache: 'no-store' });
                if (!response.ok) throw new Error('Каталог Sentinel-2 недоступен.');
                state.sentinelCatalog = await response.json();
            }
            if (token !== state.terrainToken || region !== state.region || state.terrainStyle !== 'sentinel') return;
            const period = $('m3d-sentinel-period').value, mode = $('m3d-sentinel-mode').value;
            const info = state.sentinelCatalog.regions?.[region]?.[period];
            if (!info?.available) {
                setText($('m3d-terrain-resolution'), 'Пилот Sentinel-2 не установлен; рельеф DEM остаётся доступным.');
                if (state.map.getLayer('m3d-sentinel')) state.map.setLayoutProperty('m3d-sentinel', 'visibility', 'none');
                return;
            }
            const url = `/api/remote-sensing/image?${new URLSearchParams({ region, period, mode, v: state.sentinelCatalog.version })}`;
            if (state.map.getSource('m3d-sentinel-data')) {
                state.map.getSource('m3d-sentinel-data').updateImage({ url, coordinates: info.grid.corners_lonlat });
            } else {
                state.map.addSource('m3d-sentinel-data', { type: 'image', url, coordinates: info.grid.corners_lonlat });
                state.map.addLayer({ id: 'm3d-sentinel', type: 'raster', source: 'm3d-sentinel-data',
                    paint: { 'raster-opacity': state.terrainOpacity } }, 'm3d-flat');
                const bounds = info.grid.corners_lonlat.reduce((box, point) => box.extend(point),
                    new maplibregl.LngLatBounds(info.grid.corners_lonlat[0], info.grid.corners_lonlat[0]));
                state.map.fitBounds(bounds, { padding: 80, duration: 0 });
            }
            setText($('m3d-terrain-resolution'), `Sentinel-2 L2A · ${info.date.slice(0, 10)} · сетка ${info.grid.pixel_size_m} м; валидно ${formatNumber(info.local_valid_pct, 2)} % внутри пилота. DEM — отдельная геометрия.`);
            applyViewVisibility();
        } catch (error) {
            setText($('m3d-terrain-resolution'), `Слой Sentinel-2 недоступен: ${error.message}`);
        }
    }

    function applyViewVisibility() {
        if (!state.map) return;
        const terrainView = state.view === 'terrain';
        state.map.setLayoutProperty('m3d-flat', 'visibility', terrainView ? 'none' : 'visible');
        state.map.setLayoutProperty('m3d-extrusion', 'visibility', terrainView || state.mode === '2d' ? 'none' : 'visible');
        const rasterStyles = ['hypsometric', 'worldcover', 'sentinel', ...DERIVED_TERRAIN_LAYERS];
        for (const st of rasterStyles) {
            const lid = `m3d-${st}`;
            if (state.map.getLayer(lid)) {
                const showHypsoInTopo = st === 'hypsometric' && state.terrainStyle === 'topo' && state.topoHypso;
                const vis = terrainView && (state.terrainStyle === st || showHypsoInTopo);
                state.map.setLayoutProperty(lid, 'visibility', vis ? 'visible' : 'none');
                state.map.setPaintProperty(lid, 'raster-opacity', showHypsoInTopo ? Math.min(0.6, state.terrainOpacity) : state.terrainOpacity);
            }
        }
        const isTopo = terrainView && state.terrainStyle === 'topo';
        for (const cid of ['m3d-contours-minor', 'm3d-contours-major']) {
            if (state.map.getLayer(cid)) {
                state.map.setLayoutProperty(cid, 'visibility', isTopo ? 'visible' : 'none');
                state.map.setPaintProperty(cid, 'line-opacity', cid === 'm3d-contours-major'
                    ? Math.min(1, state.terrainOpacity + 0.15)
                    : Math.max(0.25, state.terrainOpacity * 0.8));
            }
        }
        applyContourFilter();
        const dimBasemap = terrainView && state.terrainStyle !== 'map' && !(isTopo && !state.topoHypso);
        state.map.setPaintProperty('basemap', 'raster-opacity', dimBasemap ? 0.16 : 0.94);
        for (const [layer, checkbox] of [['m3d-rivers', 'm3d-layer-rivers'], ['m3d-water', 'm3d-layer-water'],
                                        ['m3d-centers', 'm3d-layer-centers'], ['m3d-outline', 'm3d-layer-boundaries']]) {
            if (state.map.getLayer(layer)) state.map.setLayoutProperty(layer, 'visibility',
                terrainView && $(checkbox) && !$(checkbox).checked ? 'none' : 'visible');
        }
        syncCenterLabels();
        syncContourLabels();
        syncSpotMarkers();
    }

    function syncCenterLabels() {
        const visible = state.view === 'terrain' && state.map && state.map.getZoom() >= 9
            && $('m3d-layer-centers') && $('m3d-layer-centers').checked;
        state.centerMarkers.forEach((marker) => { marker.getElement().style.display = visible ? '' : 'none'; });
    }

    async function addTerrainLayers(region, token) {
        const urls = state.bundle && state.bundle.hydro_urls || {};
        for (const [kind, sourceId, layerId, type, paint] of [
            ['water_bodies', 'm3d-water-data', 'm3d-water', 'fill', { 'fill-color': '#3B82B6', 'fill-opacity': 0.62 }],
            ['rivers', 'm3d-rivers-data', 'm3d-rivers', 'line', { 'line-color': '#1673A6', 'line-width': 1.6 }],
        ]) {
            if (urls[kind]) {
                state.map.addSource(sourceId, { type: 'geojson', data: urls[kind] });
                state.map.addLayer({ id: layerId, type, source: sourceId, paint }, 'm3d-outline');
            }
        }
        try {
            const response = await fetch(`/public/maps/${region}_meta.json`, { cache: 'force-cache' });
            if (!response.ok) return;
            const data = await response.json();
            if (token !== state.terrainToken || state.view !== 'terrain') return;
            const features = (data.EMBEDDED_CENTERS || []).filter((item) => Number.isFinite(item.lon) && Number.isFinite(item.lat))
                .map((item) => ({ type: 'Feature', properties: { name: item.name, status: item.status },
                                  geometry: { type: 'Point', coordinates: [item.lon, item.lat] } }));
            state.map.addSource('m3d-centers-data', { type: 'geojson', data: { type: 'FeatureCollection', features } });
            state.map.addLayer({ id: 'm3d-centers', type: 'circle', source: 'm3d-centers-data',
                paint: { 'circle-radius': 3.5, 'circle-color': '#fff', 'circle-stroke-color': '#184867', 'circle-stroke-width': 1.6 } });
            features.forEach((feature) => {
                const label = document.createElement('span');
                label.className = 'm3d-center-label';
                label.textContent = feature.properties.name;
                state.centerMarkers.push(new maplibregl.Marker({ element: label, anchor: 'bottom', offset: [0, -6] })
                    .setLngLat(feature.geometry.coordinates).addTo(state.map));
            });
            applyViewVisibility();
        } catch (error) { /* Administrative centers remain optional if the resource is unavailable. */ }
    }

    async function enableTerrain() {
        if (!state.map || !state.bundle) return;
        const region = state.region;
        const token = ++state.terrainToken;
        try {
            const response = await fetch(`/api/terrain/${region}/metadata`, { cache: 'no-store' });
            if (!response.ok) throw new Error(response.status === 503 ? 'Высотные тайлы ещё не установлены.' : `HTTP ${response.status}`);
            const metadata = await response.json();
            if (token !== state.terrainToken || state.view !== 'terrain') return;
            removeTerrain();
            state.terrainMeta = metadata;
            state.map.addSource('m3d-dem', { type: 'raster-dem', encoding: 'terrarium', tileSize: 256,
                minzoom: metadata.minzoom, maxzoom: metadata.maxzoom,
                tiles: [`/api/terrain/${region}/tiles/{z}/{x}/{y}.png?v=${encodeURIComponent(metadata.version)}`], attribution: metadata.notice });
            state.map.addSource('m3d-hypsometric-data', { type: 'raster', tileSize: 256,
                minzoom: metadata.minzoom, maxzoom: metadata.maxzoom,
                tiles: [`/api/terrain/${region}/hypsometric/{z}/{x}/{y}.png?v=${encodeURIComponent(metadata.version)}`], attribution: metadata.notice });
            state.map.addLayer({ id: 'm3d-hillshade', type: 'hillshade', source: 'm3d-dem',
                paint: { 'hillshade-exaggeration': 0.45 } }, 'm3d-flat');
            state.map.addLayer({ id: 'm3d-hypsometric', type: 'raster', source: 'm3d-hypsometric-data',
                layout: { visibility: 'none' }, paint: { 'raster-opacity': state.terrainOpacity } }, 'm3d-flat');

            const derived = metadata.derived_layers || {};
            for (const lyr of DERIVED_TERRAIN_LAYERS) {
                const lmeta = derived[lyr];
                if (!lmeta) continue;
                state.map.addSource(`m3d-${lyr}-data`, {
                    type: 'raster', tileSize: 256, minzoom: lmeta.minzoom, maxzoom: lmeta.maxzoom,
                    tiles: [`/api/terrain/${region}/layers/${lyr}/{z}/{x}/{y}.png?v=${encodeURIComponent(lmeta.version)}`],
                    attribution: metadata.notice,
                });
                state.map.addLayer({
                    id: `m3d-${lyr}`, type: 'raster', source: `m3d-${lyr}-data`,
                    layout: { visibility: 'none' }, paint: { 'raster-opacity': state.terrainOpacity },
                }, 'm3d-flat');
            }
            state.map.addSource('m3d-worldcover-data', {
                type: 'raster', tileSize: 256, minzoom: 6, maxzoom: 11,
                tiles: [`/api/analytics/land-cover/tiles/${region}/${state.worldcoverYear}/{z}/{x}/{y}.png`],
                attribution: '© ESA WorldCover project 2020/2021 / Contains modified Copernicus Sentinel data (2020/2021) processed by ESA WorldCover consortium',
            });
            state.map.addLayer({
                id: 'm3d-worldcover', type: 'raster', source: 'm3d-worldcover-data',
                layout: { visibility: 'none' }, paint: { 'raster-opacity': state.terrainOpacity },
            }, 'm3d-flat');
            if (state.terrainStyle === 'sentinel') updateSentinelLayer();
            if (derived.contours) {
                const cmeta = derived.contours;
                const dark = currentTheme() === 'dark';
                state.map.addSource('m3d-contours-data', {
                    type: 'vector',
                    minzoom: cmeta.minzoom,
                    maxzoom: cmeta.maxzoom,
                    tiles: [`${window.location.origin}/api/terrain/${region}/contours/{z}/{x}/{y}.pbf?v=${encodeURIComponent(cmeta.version)}`],
                    attribution: metadata.notice,
                });
                state.map.addLayer({
                    id: 'm3d-contours-minor',
                    type: 'line',
                    source: 'm3d-contours-data',
                    'source-layer': 'contours',
                    layout: { visibility: 'none', 'line-cap': 'round', 'line-join': 'round' },
                    paint: {
                        'line-color': dark ? '#D99B66' : '#7C4A2D',
                        'line-width': ['interpolate', ['linear'], ['zoom'], 8, 0.65, 12, 1.15],
                        'line-opacity': 0.65,
                    },
                }, 'm3d-flat');
                state.map.addLayer({
                    id: 'm3d-contours-major',
                    type: 'line',
                    source: 'm3d-contours-data',
                    'source-layer': 'contours',
                    layout: { visibility: 'none', 'line-cap': 'round', 'line-join': 'round' },
                    paint: {
                        'line-color': dark ? '#FDE68A' : '#4A2511',
                        'line-width': ['interpolate', ['linear'], ['zoom'], 8, 1.35, 12, 2.25],
                        'line-opacity': 0.9,
                    },
                }, 'm3d-flat');
            }
            if (state.mode === '3d') state.map.setTerrain({ source: 'm3d-dem', exaggeration: state.verticalScale });
            addTerrainLayers(region, token);
            loadSpotHeights(region, token);
            applyViewVisibility();
            setText($('m3d-terrain-resolution'), `Источник: ${metadata.source_resolution}; веб-тайл z${metadata.maxzoom} ≈ ${formatNumber(terrainPixelSize(metadata.maxzoom), 0)} м/пиксель в центре региона. Высоты EGM2008.`);
            updateViewUI();
        } catch (error) {
            if (token !== state.terrainToken) return;
            try { removeTerrain(); } catch (_) {}
            state.terrainMeta = null;
            state.view = 'statistics';
            updateViewUI();
            updateUrl();
            if (el.point) { el.point.hidden = true; el.point.textContent = ''; }
            console.warn('Terrain unavailable:', error && error.message ? error.message : error);
        }
    }

    function terrainPixelSize(zoom) {
        const bounds = state.bundle && state.bundle.bounds;
        const lat = bounds ? (bounds[0][0] + bounds[1][0]) / 2 : 47;
        return 2 * 20037508.342789244 * Math.cos(lat * Math.PI / 180) / (256 * (2 ** zoom));
    }

    function updateViewUI() {
        const terrainView = state.view === 'terrain';
        const isTopo = terrainView && state.terrainStyle === 'topo';
        if ($('m3d-view-stat')) {
            $('m3d-view-stat').classList.toggle('active', !terrainView);
            $('m3d-view-stat').setAttribute('aria-pressed', terrainView ? 'false' : 'true');
        }
        if ($('m3d-view-terrain')) {
            $('m3d-view-terrain').classList.toggle('active', terrainView && !isTopo);
            $('m3d-view-terrain').setAttribute('aria-pressed', terrainView && !isTopo ? 'true' : 'false');
        }
        if ($('m3d-view-topo')) {
            $('m3d-view-topo').classList.toggle('active', isTopo);
            $('m3d-view-topo').setAttribute('aria-pressed', isTopo ? 'true' : 'false');
        }
        document.querySelectorAll('.m3d-stat-only').forEach((item) => { item.hidden = terrainView; });
        $('m3d-terrain-options').hidden = !terrainView;
        if (!terrainView && el.point) {
            el.point.hidden = true;
            el.point.textContent = '';
        }
        $('m3d-scale-label').textContent = terrainView ? 'Преувеличение рельефа' : 'Вертикальный масштаб';
        const disclaimer = document.querySelector('.m3d-disclaimer');
        if (disclaimer) disclaimer.textContent = isTopo
            ? 'Топографическая основа на базе Copernicus GLO-30 (DSM, EGM2008). Не является официальной гос. картой.'
            : (terrainView
                ? 'Реальная цифровая модель поверхности: включает здания и растительность.'
                : 'Высота столбцов — выбранный статистический показатель, а не высота рельефа.');
        if (el.scale) el.scale.min = terrainView ? '1' : '0.2';
        const topoControls = $('m3d-topo-controls');
        if (topoControls) topoControls.hidden = !isTopo;
        const sentinelControls = $('m3d-sentinel-options');
        if (sentinelControls) sentinelControls.hidden = !(terrainView && state.terrainStyle === 'sentinel');
        const wcWrap = $('m3d-wc-year-wrap');
        if (wcWrap) wcWrap.hidden = !(terrainView && state.terrainStyle === 'worldcover');
        const opWrap = $('m3d-terrain-opacity-wrap');
        if (opWrap) opWrap.hidden = !(terrainView && state.terrainStyle !== 'map');
        const classesBox = $('m3d-legend-classes');

        function renderClasses(items) {
            if (!classesBox) return;
            classesBox.hidden = false;
            classesBox.innerHTML = items.map(([col, lbl]) =>
                `<span class="m3d-legend-chip"><span class="m3d-legend-swatch" style="background:${col}"></span>${escapeHtml(lbl)}</span>`
            ).join('');
        }

        if (terrainView) {
            if (el.card && !state.selected) el.card.hidden = true;
            if (classesBox) classesBox.hidden = true;
            const st = state.terrainStyle;
            const derived = (state.terrainMeta && state.terrainMeta.derived_layers) || {};
            const missingDerived = DERIVED_TERRAIN_LAYERS.includes(st) && !derived[st];

            if (st === 'topo') {
                const eff = effectiveContourInterval();
                const maj = majorStepFor(eff);
                setText(el.legendTitle, 'Топографическая основа');
                setText(el.legendYear, `Сечение ${eff} м`);
                if (el.legendBar) el.legendBar.hidden = true;
                if (el.legendMin) el.legendMin.hidden = true;
                if (el.legendMax) el.legendMax.hidden = true;
                renderClasses([
                    [currentTheme() === 'dark' ? '#FDE68A' : '#4A2511', `Основные (${maj} м)`],
                    [currentTheme() === 'dark' ? '#D99B66' : '#7C4A2D', `Промежуточные (${eff} м)`],
                    ['#B45309', 'Отметки высот (DSM)'],
                ]);
                setText(el.legendUnit, 'Горизонтали EGM2008 · векторные тайлы z8–z12');
                setText(el.legendNote, 'Изолинии из исходного DEM GLO-30 (без сглаживания NoData). В 2D работает масштабная линейка; в 3D — перспективный вид.');
                setText(el.legendMissing, 'Отметки DSM не являются официальными геодезическими пунктами.');
                setText(el.source, state.terrainMeta ? state.terrainMeta.notice : 'Copernicus DEM GLO-30 Public.');
            } else if (st === 'slope') {
                setText(el.legendTitle, 'Крутизна склонов');
                setText(el.legendYear, 'Horn 1981');
                if (el.legendBar) el.legendBar.hidden = true;
                if (el.legendMin) el.legendMin.hidden = true;
                if (el.legendMax) el.legendMax.hidden = true;
                renderClasses(SLOPE_CLASSES);
                setText(el.legendUnit, 'Уклон поверхности, градусы (°)');
                setText(el.legendNote, missingDerived
                    ? 'Слой крутизны склонов ещё не установлен на сервере.'
                    : 'Метрическая сетка 30 м (Albers), веб-тайлы z6–z10. Водные поверхности исключены из зональной статистики.');
                setText(el.legendMissing, 'NoData не заменяется нулём.');
                setText(el.source, state.terrainMeta ? state.terrainMeta.notice : 'Copernicus DEM GLO-30 Public.');
            } else if (st === 'aspect') {
                setText(el.legendTitle, 'Экспозиция склонов');
                setText(el.legendYear, '8 румбов');
                if (el.legendBar) el.legendBar.hidden = true;
                if (el.legendMin) el.legendMin.hidden = true;
                if (el.legendMax) el.legendMax.hidden = true;
                renderClasses(ASPECT_CLASSES);
                setText(el.legendUnit, 'Азимут склона (циклическая шкала)');
                setText(el.legendNote, missingDerived
                    ? 'Слой экспозиции ещё не установлен на сервере.'
                    : 'Порог плоских участков < 1,0°. Сетка 30 м (Albers), веб-тайлы z6–z10.');
                setText(el.legendMissing, 'NoData не заменяется нулём.');
                setText(el.source, state.terrainMeta ? state.terrainMeta.notice : 'Copernicus DEM GLO-30 Public.');
            } else if (st === 'tri') {
                setText(el.legendTitle, 'Неоднородность рельефа (TRI)');
                setText(el.legendYear, 'Riley 1999');
                if (el.legendBar) {
                    el.legendBar.hidden = false;
                    el.legendBar.style.background = 'linear-gradient(90deg, #f8fafc, #fed7aa, #f97316, #be123c, #581c87)';
                }
                if (el.legendMin) { el.legendMin.hidden = false; setText(el.legendMin, '0 м'); }
                if (el.legendMax) { el.legendMax.hidden = false; setText(el.legendMax, '≥150 м'); }
                setText(el.legendUnit, 'TRI = √Σ(zᵢ − z₀)² в окне 3×3 (м)');
                setText(el.legendNote, missingDerived
                    ? 'Слой TRI ещё не установлен на сервере.'
                    : 'Индекс пересечённости рельефа в метрах по 30-м сетке (веб-тайлы z6–z10).');
                setText(el.legendMissing, 'Не смешивается с перепадом высот и TPI.');
                setText(el.source, state.terrainMeta ? state.terrainMeta.notice : 'Copernicus DEM GLO-30 Public.');
            } else if (st === 'relief') {
                setText(el.legendTitle, 'Локальный перепад высот');
                setText(el.legendYear, '5×5 (150 м)');
                if (el.legendBar) {
                    el.legendBar.hidden = false;
                    el.legendBar.style.background = 'linear-gradient(90deg, #ecfdf5, #6ee7b7, #facc15, #ea580c, #7f1d1d)';
                }
                if (el.legendMin) { el.legendMin.hidden = false; setText(el.legendMin, '0 м'); }
                if (el.legendMax) { el.legendMax.hidden = false; setText(el.legendMax, '≥400 м'); }
                setText(el.legendUnit, 'max − min в окне 5×5 пикселей (м)');
                setText(el.legendNote, missingDerived
                    ? 'Слой локального перепада ещё не установлен на сервере.'
                    : 'Размах высот в скользящем окне 150×150 м (веб-тайлы z6–z10).');
                setText(el.legendMissing, 'NoData не заменяется нулём.');
                setText(el.source, state.terrainMeta ? state.terrainMeta.notice : 'Copernicus DEM GLO-30 Public.');
            } else if (st === 'sentinel') {
                const period = $('m3d-sentinel-period').value, mode = $('m3d-sentinel-mode').value;
                const info = state.sentinelCatalog?.regions?.[state.region]?.[period];
                setText(el.legendTitle, `Sentinel-2 L2A · ${mode.toUpperCase()}`);
                setText(el.legendYear, info?.date?.slice(0, 10) || 'Пилот 2025');
                if (el.legendBar) el.legendBar.hidden = true;
                if (el.legendMin) el.legendMin.hidden = true;
                if (el.legendMax) el.legendMax.hidden = true;
                if (['ndvi', 'ndwi', 'ndbi', 'mndwi', 'ndmi'].includes(mode)) renderClasses([['#313695', '−1'], ['#f7f7f7', '0'], ['#006837', '+1']]);
                setText(el.legendUnit, 'Численная и экранная сетка 20 м · только пилотный участок');
                setText(el.legendNote, 'Спутниковая композиция наложена на отдельную реальную поверхность DEM. Вне пилота, облака и NoData прозрачны.');
                setText(el.legendMissing, 'Не характеризует регион целиком.');
                setText(el.source, 'Copernicus Sentinel data 2025 / Element 84; рельеф: Copernicus DEM GLO-30; подложка © Esri; границы © OpenStreetMap (ODbL 1.0).');
            } else if (st === 'worldcover') {
                setText(el.legendTitle, 'Земной покров · ESA WorldCover');
                setText(el.legendYear, state.worldcoverYear);
                if (el.legendBar) el.legendBar.hidden = true;
                if (el.legendMin) el.legendMin.hidden = true;
                if (el.legendMax) el.legendMax.hidden = true;
                renderClasses(WORLDCOVER_CLASSES);
                setText(el.legendUnit, 'Исходное разрешение 10 м · Nearest-neighbor (z6–z11)');
                setText(el.legendNote, 'Наложение классов земного покрова на поверхность DEM. Различия версий 2020 (v100) и 2021 (v200) не трактуются как прямые изменения.');
                setText(el.legendMissing, 'Категориальные коды сохраняются без сглаживания.');
                setText(el.source, '© ESA WorldCover project 2020/2021 / Copernicus Sentinel data; рельеф: Copernicus DEM GLO-30.');
            } else {
                setText(el.legendTitle, 'Рельеф · Copernicus GLO-30');
                setText(el.legendYear, 'DSM');
                const hypso = st === 'hypsometric';
                if (el.legendBar) {
                    el.legendBar.hidden = !hypso;
                    el.legendBar.style.background = 'linear-gradient(90deg, #1a528f, #468dae, #71a873, #cabe7a, #b47d56, #7b5649, #eeefeb)';
                }
                if (el.legendMin) { el.legendMin.hidden = !hypso; setText(el.legendMin, '−500 м'); }
                if (el.legendMax) { el.legendMax.hidden = !hypso; setText(el.legendMax, '4 000 м'); }
                setText(el.legendUnit, 'Абсолютные высоты, м · EGM2008');
                setText(el.legendNote, `${hypso ? 'Высотная окраска и отмывка.' : 'Аналитическая отмывка.'} Нажмите на карту для высоты точки. Веб-тайлы передискретизированы.`);
                setText(el.legendMissing, 'NoData не заменяется нулём.');
                setText(el.source, state.terrainMeta ? state.terrainMeta.notice : 'Copernicus DEM GLO-30 Public.');
            }
        } else {
            if (classesBox) classesBox.hidden = true;
            if (state.selected) {
                const selected = state.featureCollection.features.find((item) => item.properties.oktmo === state.selected.oktmo);
                if (selected) renderCard(selected.properties);
            }
            if (el.legendBar) el.legendBar.hidden = false;
            if (el.legendMin) el.legendMin.hidden = false;
            if (el.legendMax) el.legendMax.hidden = false;
            updateLegend();
            setText(el.source, 'Источник: Росстат / «Если быть точным», CC BY 4.0.');
        }
        updateToolbar();
        applyViewVisibility();
    }

    async function switchView(view, forceUpdate) {
        if (view === state.view) {
            if (forceUpdate) {
                applyViewVisibility();
                updateViewUI();
                updateUrl();
            }
            return;
        }
        state.view = view;
        if (view === 'terrain') {
            state.verticalScale = Math.max(1, state.verticalScale);
            if (el.scale) el.scale.value = String(state.verticalScale);
            setText(el.scaleValue, `${state.verticalScale.toFixed(1)}×`);
            await enableTerrain();
        } else {
            ++state.terrainToken;
            clearProfile();
            removeTerrain();
            state.terrainMeta = null;
            if (el.point) el.point.hidden = true;
            updateViewUI();
        }
        updateUrl();
        persistM3dState();
    }

    async function renderTerrainCard(oktmo, fallbackName) {
        if (!el.card || !oktmo) return;
        try {
            const res = await fetch(`/api/terrain/${state.region}/municipalities/${encodeURIComponent(oktmo)}`);
            if (!res.ok) return;
            const payload = await res.json();
            const m = payload.municipality || {};
            el.card.hidden = false;
            setText(el.cardName, m.name || fallbackName || 'Территория');
            setText(el.cardType, 'Морфометрия рельефа (Copernicus GLO-30)');
            setText(el.cardValue, m.elev_mean_m !== undefined ? formatNumber(m.elev_mean_m, 1) : '—');
            setText(el.cardUnit, 'м (ср. высота)');
            const parts = [
                `Диапазон: <strong>${formatNumber(m.elev_min_m, 1)}…${formatNumber(m.elev_max_m, 1)} м</strong> (перепад ${formatNumber(m.elev_range_m, 1)} м)`,
                m.slope_mean_deg !== null && m.slope_mean_deg !== undefined ? `Ср. уклон: <strong>${formatNumber(m.slope_mean_deg, 1)}°</strong>` : null,
                m.tri_mean_m !== null && m.tri_mean_m !== undefined ? `Ср. TRI: <strong>${formatNumber(m.tri_mean_m, 1)} м</strong>` : null,
                `Покрытие DEM: ${formatNumber(m.dem_coverage_pct, 1)}%`,
            ].filter(Boolean);
            if (el.cardDetail) el.cardDetail.innerHTML = parts.join(' · ');
            if (el.cardOpen) {
                el.cardOpen.href = `/map/${state.region}?passport=${encodeURIComponent(oktmo)}&center=${encodeURIComponent(m.name || fallbackName || '')}`;
            }
            if (el.cardAnalytics) {
                el.cardAnalytics.href = `/analytics?region=${encodeURIComponent(state.region)}&oktmo=${encodeURIComponent(oktmo)}`;
            }
            if ($('m3d-card-lab')) {
                const labLayer = state.terrainStyle === 'map' || state.terrainStyle === 'topo' ? 'hypsometric' : state.terrainStyle;
                $('m3d-card-lab').href = window.GeoAtlasWorkspace?.context
                    ? window.GeoAtlasWorkspace.context.buildUrl('/laboratory', { region: state.region, oktmo, layer: labLayer })
                    : `/laboratory?region=${encodeURIComponent(state.region)}&oktmo=${encodeURIComponent(oktmo)}&layer=${encodeURIComponent(labLayer)}`;
            }
        } catch (err) { /* ignore optional card error */ }
    }

    async function inspectTerrainPoint(lngLat) {
        if (!el.point || !state.terrainMeta) return;
        el.point.hidden = false;
        el.point.textContent = 'Определяем высоту…';
        try {
            const response = await fetch(`/api/terrain/${state.region}/point?lat=${lngLat.lat}&lon=${lngLat.lng}`);
            if (!response.ok) throw new Error(`HTTP ${response.status}`);
            const point = await response.json();
            if (state.view !== 'terrain' || point.region !== state.region) return;
            const morphoParts = [];
            if (point.slope_deg !== null && point.slope_deg !== undefined) morphoParts.push(`уклон ${formatNumber(point.slope_deg, 1)}°`);
            if (point.aspect_label) morphoParts.push(`экспозиция: ${point.aspect_label}`);
            if (point.tri_m !== null && point.tri_m !== undefined) morphoParts.push(`TRI ${formatNumber(point.tri_m, 1)} м`);
            if (point.relief_m !== null && point.relief_m !== undefined) morphoParts.push(`перепад 5×5: ${formatNumber(point.relief_m, 1)} м`);
            const morphoText = morphoParts.length ? ` · ${morphoParts.join(' · ')}` : '';
            el.point.textContent = `${point.lat.toFixed(5)}° с. ш., ${point.lon.toFixed(5)}° в. д. · ${point.nodata ? 'NoData' : formatNumber(point.elevation_m, 1) + ' м'}${morphoText} · ${point.municipality || 'Вне муниципальных границ'} · ${point.source} · веб-пиксель ≈ ${point.sample_resolution_m} м.`;
            if (point.municipality_oktmo) {
                const passport = document.createElement('a');
                passport.href = `/map/${state.region}?passport=${encodeURIComponent(point.municipality_oktmo)}&center=${encodeURIComponent(point.municipality)}`;
                passport.textContent = ' Открыть географический паспорт';
                el.point.appendChild(passport);
                state.selected = { oktmo: point.municipality_oktmo, name: point.municipality };
                if (!window.matchMedia || !window.matchMedia('(max-width: 900px)').matches) {
                    renderTerrainCard(point.municipality_oktmo, point.municipality);
                }
            }
        } catch (error) { el.point.textContent = `Высота недоступна: ${error.message}`; }
    }

    function clearProfile() {
        state.profilePicking = false;
        state.profilePoints = [];
        state.profileData = null;
        if (el.point) el.point.style.pointerEvents = '';
        const button = $('m3d-profile-toggle');
        if (button) button.textContent = 'Построить профиль по двум точкам';
        const panel = $('m3d-profile');
        if (panel) panel.hidden = true;
        if (state.profileChart) { state.profileChart.destroy(); state.profileChart = null; }
        if (state.map && state.map.getSource('m3d-profile-data')) {
            state.map.getSource('m3d-profile-data').setData(EMPTY_FC);
        }
    }

    async function chooseProfilePoint(lngLat) {
        state.profilePoints.push([lngLat.lng, lngLat.lat]);
        if (state.profilePoints.length === 1) {
            $('m3d-profile-toggle').textContent = 'Выберите вторую точку на карте';
            if (el.point) { el.point.hidden = false; el.point.textContent = 'Начало профиля выбрано. Нажмите на конечную точку.'; }
            return;
        }
        state.profilePicking = false;
        if (el.point) el.point.style.pointerEvents = '';
        $('m3d-profile-toggle').textContent = 'Построить новый профиль';
        const [[startLon, startLat], [endLon, endLat]] = state.profilePoints;
        if (!state.map.getSource('m3d-profile-data')) {
            state.map.addSource('m3d-profile-data', { type: 'geojson', data: EMPTY_FC });
            state.map.addLayer({ id: 'm3d-profile-line', type: 'line', source: 'm3d-profile-data',
                paint: { 'line-color': '#F59E0B', 'line-width': 3 } });
        }
        state.map.getSource('m3d-profile-data').setData({ type: 'Feature', properties: {},
            geometry: { type: 'LineString', coordinates: state.profilePoints } });
        const params = new URLSearchParams({ start_lat: startLat, start_lon: startLon, end_lat: endLat, end_lon: endLon });
        const region = state.region;
        try {
            const response = await fetch(`/api/terrain/${region}/profile?${params}`);
            if (!response.ok) throw new Error(`HTTP ${response.status}`);
            const data = await response.json();
            if (state.view !== 'terrain' || region !== state.region) return;
            state.profileData = data;
            await renderProfile(data);
        } catch (error) {
            if (el.point) { el.point.hidden = false; el.point.textContent = `Профиль недоступен: ${error.message}`; }
        }
    }

    function loadChartJs() {
        if (window.Chart) return Promise.resolve();
        return new Promise((resolve, reject) => {
            const script = document.createElement('script');
            script.src = 'https://cdn.jsdelivr.net/npm/chart.js@4.4.3/dist/chart.umd.min.js';
            script.onload = resolve;
            script.onerror = () => reject(new Error('Chart.js не загрузился'));
            document.head.appendChild(script);
        });
    }

    async function renderProfile(data) {
        await loadChartJs();
        const panel = $('m3d-profile');
        panel.hidden = false;
        let surfaceLen = 0;
        let prev = null;
        for (const s of data.samples || []) {
            if (prev && s.elevation_m !== null && s.elevation_m !== undefined && prev.elevation_m !== null && prev.elevation_m !== undefined) {
                const dx = s.distance_m - prev.distance_m;
                const dz = s.elevation_m - prev.elevation_m;
                surfaceLen += Math.hypot(dx, dz);
            } else if (prev) {
                surfaceLen += (s.distance_m - prev.distance_m);
            }
            prev = s;
        }
        setText($('m3d-profile-summary'), `Горизонт.: ${formatNumber(data.length_m / 1000, 2)} км · По поверхности: ${formatNumber(surfaceLen / 1000, 2)} км · мин ${formatNumber(data.min_m, 1)} м · макс ${formatNumber(data.max_m, 1)} м · перепад ${formatNumber(data.range_m, 1)} м · NoData: ${data.nodata_count}`);
        if (state.profileChart) state.profileChart.destroy();
        state.profileChart = new window.Chart($('m3d-profile-chart'), {
            type: 'line', data: { datasets: [{ label: 'Высота поверхности, м',
                data: data.samples.map((item) => ({ x: item.distance_m / 1000, y: item.elevation_m })),
                borderColor: '#2563EB', backgroundColor: 'rgba(37,99,235,0.12)', fill: true,
                pointRadius: 0, spanGaps: false, tension: 0 }] },
            options: { maintainAspectRatio: false, animation: false, parsing: false,
                plugins: { legend: { display: false } },
                scales: { x: { type: 'linear', title: { display: true, text: 'Расстояние, км' } },
                          y: { title: { display: true, text: 'Высота, м' } } } },
        });
    }

    function exportProfile() {
        const data = state.profileData;
        if (!data) return;
        const rows = ['distance_m,lat,lon,elevation_m', ...data.samples.map((item) =>
            [item.distance_m, item.lat, item.lon, item.elevation_m ?? ''].join(','))];
        const blob = new Blob(['\ufeff', rows.join('\r\n')], { type: 'text/csv;charset=utf-8' });
        const url = URL.createObjectURL(blob);
        const anchor = document.createElement('a');
        anchor.href = url;
        anchor.download = `geoatlas-terrain-profile-${state.region}.csv`;
        anchor.click();
        window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    }

    function toggleMode() {
        state.mode = state.mode === '3d' ? '2d' : '3d';
        const is3d = state.mode === '3d';
        if (el.mode) {
            el.mode.setAttribute('aria-pressed', is3d ? 'false' : 'true');
            el.mode.textContent = is3d ? '2D / 3D' : 'Вернуть 3D';
        }
        if (state.map) {
            if (state.view === 'terrain' && state.map.getSource('m3d-dem')) {
                state.map.setTerrain(is3d ? { source: 'm3d-dem', exaggeration: state.verticalScale } : null);
            }
            applyViewVisibility();
            if (!is3d) {
                state.map.easeTo({ pitch: 0, bearing: 0, duration: 320 });
                if (el.pitch) el.pitch.value = '0';
                if (el.bearing) el.bearing.value = '0';
                setText(el.pitchValue, '0°');
                setText(el.bearingValue, '0°');
            } else {
                state.map.easeTo({ pitch: state.pitch || 48, duration: 320 });
                if (el.pitch) el.pitch.value = String(state.pitch || 48);
            }
            try {
                state.map.setPaintProperty('m3d-flat', 'fill-color', colorExpression());
            } catch (error) {}
        }
    }

    async function toggleFullscreen() {
        try {
            if (document.fullscreenElement) {
                await document.exitFullscreen();
            } else {
                await el.shell.requestFullscreen();
            }
        } catch (error) {
            showError('Полноэкранный режим недоступен в этом браузере.');
        }
    }

    function applyThemeToMap(theme) {
        if (!state.map) return;
        const url = basemapUrlForTheme(theme);
        state.basemapUrl = url;
        try {
            const source = state.map.getSource('basemap');
            if (source && source.setTiles) source.setTiles([url]);
            state.map.setPaintProperty('m3d-outline', 'line-color', theme === 'dark' ? 'rgba(226,232,240,0.55)' : 'rgba(255,255,255,0.78)');
            state.map.setPaintProperty('basemap', 'raster-saturation', theme === 'dark' ? -0.35 : -0.18);
            if (state.map.getLayer('m3d-contours-minor')) {
                state.map.setPaintProperty('m3d-contours-minor', 'line-color', theme === 'dark' ? '#D99B66' : '#7C4A2D');
            }
            if (state.map.getLayer('m3d-contours-major')) {
                state.map.setPaintProperty('m3d-contours-major', 'line-color', theme === 'dark' ? '#FDE68A' : '#4A2511');
            }
            if (state.view === 'terrain' && state.terrainStyle === 'topo') updateViewUI();
        } catch (error) {}
    }

    function syncCompass() {
        const btn = $('m3d-compass');
        if (!btn || !state.map) return;
        const svg = btn.querySelector('svg');
        if (svg) svg.style.transform = `rotate(${-state.map.getBearing()}deg)`;
    }

    function effectiveContourInterval() {
        if (state.contourInterval !== 'auto') return Number(state.contourInterval) || 20;
        const z = state.map ? state.map.getZoom() : 8;
        if (z < 9) return 100;
        if (z < 10) return 50;
        if (z < 11) return state.region === 'krasnodar' ? 20 : 10;
        return 10;
    }

    function majorStepFor(interval) {
        if (interval === 10) return 50;
        if (interval === 20) return 100;
        if (interval === 50) return 250;
        if (interval === 100) return 500;
        return 1000;
    }

    function applyContourFilter() {
        if (!state.map || !state.map.getLayer('m3d-contours-minor')) return;
        const step = effectiveContourInterval();
        const maj = majorStepFor(step);
        const shiftElev = ['+', ['get', 'elev_m'], 10000];
        state.map.setFilter('m3d-contours-minor', ['all',
            ['==', ['%', shiftElev, step], 0],
            ['!=', ['%', shiftElev, maj], 0],
        ]);
        state.map.setFilter('m3d-contours-major', ['==', ['%', shiftElev, maj], 0]);
    }

    function syncContourLabels() {
        state.contourMarkers.forEach((m) => m.remove());
        state.contourMarkers = [];
        if (!state.map || state.view !== 'terrain' || state.terrainStyle !== 'topo' || !state.contourLabels) return;
        if (!state.map.getSource('m3d-contours-data') || state.map.getZoom() < 8.5) return;
        try {
            const step = effectiveContourInterval();
            const maj = majorStepFor(step);
            const feats = state.map.queryRenderedFeatures({ layers: ['m3d-contours-major'] });
            const placed = [];
            for (const f of feats) {
                const elev = f.properties && f.properties.elev_m;
                if (elev === undefined || (elev + 10000) % maj !== 0) continue;
                const coords = f.geometry && f.geometry.type === 'LineString'
                    ? f.geometry.coordinates
                    : (f.geometry && f.geometry.type === 'MultiLineString' ? f.geometry.coordinates[0] : null);
                if (!coords || coords.length < 2) continue;
                const mid = coords[Math.floor(coords.length / 2)];
                const px = state.map.project(mid);
                if (placed.some((p) => Math.hypot(p.x - px.x, p.y - px.y) < 120)) continue;
                placed.push(px);
                const elLbl = document.createElement('span');
                elLbl.className = 'm3d-contour-label';
                elLbl.textContent = `${elev} м`;
                state.contourMarkers.push(new maplibregl.Marker({ element: elLbl, anchor: 'center' }).setLngLat(mid).addTo(state.map));
                if (placed.length >= 16) break;
            }
        } catch (_) {}
    }

    async function loadSpotHeights(region, token) {
        try {
            const res = await fetch(`/api/terrain/${region}/spot-heights`);
            if (!res.ok) return;
            const data = await res.json();
            if (token !== state.terrainToken || state.region !== region) return;
            state.spotData = data;
            syncSpotMarkers();
        } catch (_) {}
    }

    function syncSpotMarkers() {
        state.spotMarkers.forEach((m) => m.remove());
        state.spotMarkers = [];
        if (!state.map || state.view !== 'terrain' || state.terrainStyle !== 'topo' || !state.spotHeights || !state.spotData) return;
        const points = [];
        for (const lm of (state.spotData.local_maxima || []).slice(0, 28)) {
            points.push({ lat: lm.lat, lon: lm.lon, text: `▲ ${Math.round(lm.elev_m)} м`, title: `Локальный максимум DSM: ${lm.elev_m} м (Copernicus GLO-30, не официальная отметка)` });
        }
        const placed = [];
        for (const pt of points) {
            const px = state.map.project([pt.lon, pt.lat]);
            if (placed.some((p) => Math.hypot(p.x - px.x, p.y - px.y) < 70)) continue;
            placed.push(px);
            const node = document.createElement('span');
            node.className = 'm3d-spot-marker';
            node.textContent = pt.text;
            node.title = pt.title;
            state.spotMarkers.push(new maplibregl.Marker({ element: node, anchor: 'bottom', offset: [0, -2] })
                .setLngLat([pt.lon, pt.lat]).addTo(state.map));
        }
    }

    // --- Geodesic WGS84 math (Vincenty + authalic sphere) ---
    function geodesicDistAz(lat1, lon1, lat2, lon2) {
        const a = 6378137.0, f = 1 / 298.257223563, b = a * (1 - f);
        if (Math.abs(lat1 - lat2) < 1e-12 && Math.abs(lon1 - lon2) < 1e-12) return { dist: 0, az1: 0, az2: 180 };
        const toRad = (d) => d * Math.PI / 180;
        const U1 = Math.atan((1 - f) * Math.tan(toRad(lat1)));
        const U2 = Math.atan((1 - f) * Math.tan(toRad(lat2)));
        const L = toRad(lon2 - lon1);
        const sinU1 = Math.sin(U1), cosU1 = Math.cos(U1), sinU2 = Math.sin(U2), cosU2 = Math.cos(U2);
        let lam = L, sinSig = 0, cosSig = 0, sig = 0, cos2Alpha = 0, cos2SigM = 0;
        for (let i = 0; i < 80; i++) {
            const sinLam = Math.sin(lam), cosLam = Math.cos(lam);
            sinSig = Math.hypot(cosU2 * sinLam, cosU1 * sinU2 - sinU1 * cosU2 * cosLam);
            if (sinSig === 0) return { dist: 0, az1: 0, az2: 180 };
            cosSig = sinU1 * sinU2 + cosU1 * cosU2 * cosLam;
            sig = Math.atan2(sinSig, cosSig);
            const sinAlpha = cosU1 * cosU2 * sinLam / sinSig;
            cos2Alpha = 1 - sinAlpha * sinAlpha;
            cos2SigM = cos2Alpha !== 0 ? cosSig - 2 * sinU1 * sinU2 / cos2Alpha : 0;
            const C = (f / 16) * cos2Alpha * (4 + f * (4 - 3 * cos2Alpha));
            const prev = lam;
            lam = L + (1 - C) * f * sinAlpha * (sig + C * sinSig * (cos2SigM + C * cosSig * (-1 + 2 * cos2SigM * cos2SigM)));
            if (Math.abs(lam - prev) < 1e-12) break;
        }
        const u2 = cos2Alpha * (a * a - b * b) / (b * b);
        const A = 1 + (u2 / 16384) * (4096 + u2 * (-768 + u2 * (320 - 175 * u2)));
        const B = (u2 / 1024) * (256 + u2 * (-128 + u2 * (74 - 47 * u2)));
        const dSig = B * sinSig * (cos2SigM + (B / 4) * (cosSig * (-1 + 2 * cos2SigM * cos2SigM) - (B / 6) * cos2SigM * (-3 + 4 * sinSig * sinSig) * (-3 + 4 * cos2SigM * cos2SigM)));
        const dist = b * A * (sig - dSig);
        const az1 = ((Math.atan2(cosU2 * Math.sin(lam), cosU1 * sinU2 - sinU1 * cosU2 * Math.cos(lam)) * 180 / Math.PI) + 360) % 360;
        const az2 = ((Math.atan2(cosU1 * Math.sin(lam), -sinU1 * cosU2 + cosU1 * sinU2 * Math.cos(lam)) * 180 / Math.PI) + 540) % 360;
        return { dist, az1, az2 };
    }

    function geodesicPolygonAreaPerimeter(pts) {
        if (pts.length < 3) return { areaM2: 0, perimM: 0 };
        const ring = [...pts, pts[0]];
        let perimM = 0;
        for (let i = 0; i < ring.length - 1; i++) {
            perimM += geodesicDistAz(ring[i][1], ring[i][0], ring[i + 1][1], ring[i + 1][0]).dist;
        }
        const f = 1 / 298.257223563, e2 = f * (2 - f), Rq = 6371007.1809;
        const authLat = (deg) => {
            const p = deg * Math.PI / 180;
            return p - (e2 / 3 + 31 * e2 * e2 / 180) * Math.sin(2 * p);
        };
        let sum = 0;
        for (let i = 0; i < ring.length - 1; i++) {
            const lat1 = authLat(ring[i][1]), lon1 = ring[i][0] * Math.PI / 180;
            const lat2 = authLat(ring[i + 1][1]), lon2 = ring[i + 1][0] * Math.PI / 180;
            sum += (lon2 - lon1) * (2 + Math.sin(lat1) + Math.sin(lat2));
        }
        return { areaM2: Math.abs(sum * Rq * Rq / 2), perimM };
    }

    function formatDist(m) {
        return m >= 1000 ? `${formatNumber(m / 1000, 2)} км` : `${formatNumber(m, 1)} м`;
    }

    function setMeasureMode(mode, clearOnly) {
        state.measureMode = clearOnly || state.measureMode === mode ? 'none' : mode;
        state.measurePoints = [];
        state.measureFinished = false;
        document.querySelectorAll('.m3d-measure-btn').forEach((b) => {
            b.classList.toggle('active', b.getAttribute('data-measure') === state.measureMode);
        });
        if ($('m3d-measure-actions')) $('m3d-measure-actions').hidden = state.measureMode === 'none';
        if ($('m3d-measure-result')) {
            $('m3d-measure-result').hidden = state.measureMode === 'none';
            if (state.measureMode !== 'none') $('m3d-measure-result').textContent = 'Нажмите на карту для постановки точек.';
        }
        if ($('m3d-measure-export-row')) $('m3d-measure-export-row').hidden = true;
        if (state.map) state.map.getCanvas().style.cursor = state.measureMode !== 'none' ? 'crosshair' : '';
        renderMeasurements();
    }

    function addMeasurePoint(lngLat) {
        if (state.measureFinished) {
            state.measurePoints = [];
            state.measureFinished = false;
        }
        state.measurePoints.push([lngLat.lng, lngLat.lat]);
        if ((state.measureMode === 'distance' || state.measureMode === 'azimuth') && state.measurePoints.length >= 2) {
            state.measurePoints = state.measurePoints.slice(0, 2);
            state.measureFinished = true;
        }
        if (state.measureMode === 'coords') {
            state.measurePoints = [[lngLat.lng, lngLat.lat]];
        }
        renderMeasurements();
    }

    function undoMeasurePoint() {
        if (!state.measurePoints.length) return;
        state.measurePoints.pop();
        state.measureFinished = false;
        renderMeasurements();
    }

    function finishMeasure() {
        if (state.measurePoints.length >= 2) {
            state.measureFinished = true;
            renderMeasurements();
        }
    }

    async function renderMeasurements() {
        if (!state.map) return;
        state.measureMarkers.forEach((m) => m.remove());
        state.measureMarkers = [];
        const pts = state.measurePoints;
        const features = [];
        if (pts.length >= 2) {
            if (state.measureMode === 'polygon' && pts.length >= 3) {
                features.push({ type: 'Feature', properties: {}, geometry: { type: 'Polygon', coordinates: [[...pts, pts[0]]] } });
            } else {
                features.push({ type: 'Feature', properties: {}, geometry: { type: 'LineString', coordinates: pts } });
            }
        }
        for (const p of pts) {
            features.push({ type: 'Feature', properties: {}, geometry: { type: 'Point', coordinates: p } });
        }
        if (!state.map.getSource('m3d-measure-data')) {
            state.map.addSource('m3d-measure-data', { type: 'geojson', data: EMPTY_FC });
            state.map.addLayer({ id: 'm3d-measure-fill', type: 'fill', source: 'm3d-measure-data', filter: ['==', '$type', 'Polygon'], paint: { 'fill-color': '#2563EB', 'fill-opacity': 0.18 } });
            state.map.addLayer({ id: 'm3d-measure-line', type: 'line', source: 'm3d-measure-data', paint: { 'line-color': '#2563EB', 'line-width': 2.8 } });
            state.map.addLayer({ id: 'm3d-measure-pts', type: 'circle', source: 'm3d-measure-data', filter: ['==', '$type', 'Point'], paint: { 'circle-radius': 5, 'circle-color': '#FFFFFF', 'circle-stroke-color': '#2563EB', 'circle-stroke-width': 2 } });
        }
        state.map.getSource('m3d-measure-data').setData({ type: 'FeatureCollection', features });

        const box = $('m3d-measure-result');
        const expRow = $('m3d-measure-export-row');
        if (!box || state.measureMode === 'none') return;
        if (!pts.length) {
            box.textContent = 'Нажмите на карту для постановки точек.';
            if (expRow) expRow.hidden = true;
            return;
        }
        if (expRow) expRow.hidden = false;

        if (state.measureMode === 'coords') {
            const [lon, lat] = pts[0];
            box.textContent = `Координаты: ${lat.toFixed(5)}° с. ш., ${lon.toFixed(5)}° в. д.`;
            if (state.terrainMeta) {
                try {
                    const r = await fetch(`/api/terrain/${state.region}/point?lat=${lat}&lon=${lon}`);
                    if (r.ok) {
                        const d = await r.json();
                        box.textContent += d.nodata ? ' · Высота: NoData' : ` · Высота DSM: ${formatNumber(d.elevation_m, 1)} м`;
                    }
                } catch (_) {}
            }
            return;
        }
        if ((state.measureMode === 'distance' || state.measureMode === 'azimuth') && pts.length === 2) {
            const { dist, az1, az2 } = geodesicDistAz(pts[0][1], pts[0][0], pts[1][1], pts[1][0]);
            box.textContent = state.measureMode === 'azimuth'
                ? `Прямой азимут: ${formatNumber(az1, 1)}° · Обратный: ${formatNumber(az2, 1)}° · Расстояние: ${formatDist(dist)}`
                : `Геодезическое расстояние (WGS84): ${formatDist(dist)}`;
            return;
        }
        if (state.measureMode === 'polyline' && pts.length >= 2) {
            let total = 0;
            for (let i = 0; i < pts.length - 1; i++) {
                total += geodesicDistAz(pts[i][1], pts[i][0], pts[i + 1][1], pts[i + 1][0]).dist;
            }
            box.textContent = `Длина ломаной (${pts.length} т.): ${formatDist(total)}`;
            return;
        }
        if (state.measureMode === 'polygon' && pts.length >= 3) {
            const { areaM2, perimM } = geodesicPolygonAreaPerimeter(pts);
            const areaText = areaM2 >= 1e6 ? `${formatNumber(areaM2 / 1e6, 2)} км²` : `${formatNumber(areaM2 / 1e4, 2)} га`;
            box.textContent = `Площадь (WGS84): ${areaText} · Периметр: ${formatDist(perimM)}`;
            return;
        }
        box.textContent = `Точек выбрано: ${pts.length}. Добавьте ещё точку.`;
    }

    function exportMeasurements(fmt) {
        const pts = state.measurePoints;
        if (!pts.length) return;
        let blob, filename;
        if (fmt === 'geojson') {
            const geom = state.measureMode === 'polygon' && pts.length >= 3
                ? { type: 'Polygon', coordinates: [[...pts, pts[0]]] }
                : (pts.length >= 2 ? { type: 'LineString', coordinates: pts } : { type: 'Point', coordinates: pts[0] });
            const fc = {
                type: 'FeatureCollection',
                features: [{ type: 'Feature', properties: { mode: state.measureMode, region: state.region, crs: 'EPSG:4326 (WGS84)' }, geometry: geom }],
            };
            blob = new Blob([JSON.stringify(fc, null, 2)], { type: 'application/geo+json;charset=utf-8' });
            filename = `geoatlas-measure-${state.region}.geojson`;
        } else {
            const rows = ['index,lat,lon', ...pts.map((p, idx) => `${idx + 1},${p[1].toFixed(6)},${p[0].toFixed(6)}`)];
            blob = new Blob(['\ufeff', rows.join('\r\n')], { type: 'text/csv;charset=utf-8' });
            filename = `geoatlas-measure-${state.region}.csv`;
        }
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = filename;
        a.click();
        window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    }

    function buildPdfFromJpeg(jpegBytes, widthPx, heightPx) {
        // Minimal valid PDF 1.4 A4 landscape (842 x 595 pt) embedding a single DCTDecode JPEG XObject
        const enc = new TextEncoder();
        const chunks = [];
        const offsets = [];
        let pos = 0;
        const push = (val) => {
            const bytes = typeof val === 'string' ? enc.encode(val) : val;
            chunks.push(bytes);
            pos += bytes.length;
        };
        const obj = (id, body) => {
            offsets[id] = pos;
            push(`${id} 0 obj\n`);
            push(body);
            push('\nendobj\n');
        };
        push('%PDF-1.4\n%\xFF\xFF\xFF\xFF\n');
        obj(1, '<< /Type /Catalog /Pages 2 0 R >>');
        obj(2, '<< /Type /Pages /Kids [3 0 R] /Count 1 >>');
        obj(3, '<< /Type /Page /Parent 2 0 R /MediaBox [0 0 842 595] /Resources << /XObject << /Im0 4 0 R >> >> /Contents 5 0 R >>');
        offsets[4] = pos;
        push(`4 0 obj\n<< /Type /XObject /Subtype /Image /Width ${widthPx} /Height ${heightPx} /ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /DCTDecode /Length ${jpegBytes.length} >>\nstream\n`);
        push(jpegBytes);
        push('\nendstream\nendobj\n');
        const stream = 'q 842 0 0 595 0 0 cm /Im0 Do Q';
        obj(5, `<< /Length ${stream.length} >>\nstream\n${stream}\nendstream`);
        const xrefPos = pos;
        push(`xref\n0 6\n0000000000 65535 f \n`);
        for (let i = 1; i <= 5; i++) push(`${String(offsets[i]).padStart(10, '0')} 00000 n \n`);
        push(`trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n${xrefPos}\n%%EOF`);
        return new Blob(chunks, { type: 'application/pdf' });
    }

    function exportMap(fmt) {
        if (!state.map) return;
        const glCanvas = state.map.getCanvas();
        if (!glCanvas || !glCanvas.width || !glCanvas.height) {
            showError('Карта ещё не готова для экспорта.');
            return;
        }
        try {
            // Probe CORS/taint before composing
            glCanvas.toDataURL('image/png');
        } catch (err) {
            showError('Экспорт невозможен из-за ограничений CORS внешней подложки.');
            return;
        }
        const outW = 1684, outH = 1190; // A4 landscape @ ~144 dpi
        const out = document.createElement('canvas');
        out.width = outW;
        out.height = outH;
        const ctx = out.getContext('2d');
        ctx.fillStyle = currentTheme() === 'dark' ? '#0F172A' : '#FFFFFF';
        ctx.fillRect(0, 0, outW, outH);

        // Header bar
        ctx.fillStyle = currentTheme() === 'dark' ? '#1E293B' : '#F8FAFC';
        ctx.fillRect(0, 0, outW, 92);
        ctx.fillStyle = currentTheme() === 'dark' ? '#F8FAFC' : '#0F172A';
        ctx.font = 'bold 28px Inter, Arial, sans-serif';
        const titleText = `GeoAtlas · ${REGION_TITLES[state.region] || state.region} · ${el.legendTitle ? el.legendTitle.textContent : ''}`;
        ctx.fillText(titleText, 36, 44);
        ctx.font = '18px Inter, Arial, sans-serif';
        ctx.fillStyle = currentTheme() === 'dark' ? '#CBD5E1' : '#475569';
        const pitch = state.map.getPitch();
        const bearing = state.map.getBearing();
        const viewNote = pitch > 10
            ? `Перспективная 3D-визуализация (наклон ${Math.round(pitch)}°, азимут ${Math.round(bearing)}°, единый масштаб отсутствует)`
            : `Ортографический вид (2D, зум ${state.map.getZoom().toFixed(1)})`;
        ctx.fillText(`${viewNote} · Сформировано: ${new Date().toLocaleDateString('ru-RU')}`, 36, 74);

        // Map viewport image
        const mapY = 104, mapH = outH - 210, mapW = outW - 72;
        ctx.drawImage(glCanvas, 36, mapY, mapW, mapH);
        ctx.strokeStyle = '#94A3B8';
        ctx.lineWidth = 2;
        ctx.strokeRect(36, mapY, mapW, mapH);

        // North arrow (for 2D / low-pitch or rotated view)
        ctx.save();
        ctx.translate(outW - 86, mapY + 52);
        ctx.rotate(-bearing * Math.PI / 180);
        ctx.fillStyle = 'rgba(255,255,255,0.9)';
        ctx.beginPath();
        ctx.arc(0, 0, 28, 0, Math.PI * 2);
        ctx.fill();
        ctx.fillStyle = '#EF4444';
        ctx.beginPath();
        ctx.moveTo(0, -20); ctx.lineTo(10, 12); ctx.lineTo(0, 4); ctx.lineTo(-10, 12); ctx.closePath(); ctx.fill();
        ctx.fillStyle = '#0F172A';
        ctx.font = 'bold 12px Arial, sans-serif';
        ctx.textAlign = 'center';
        ctx.fillText('С', 0, -22);
        ctx.restore();

        // Metric scale bar ONLY when orthographic (pitch <= 10)
        if (pitch <= 10) {
            const centerLat = state.map.getCenter().lat;
            const mPerPx = (2 * 20037508.34 * Math.cos(centerLat * Math.PI / 180)) / (512 * Math.pow(2, state.map.getZoom()));
            const canvasScale = mapW / glCanvas.width;
            const targetM = 160 * (mPerPx / canvasScale);
            const pow10 = Math.pow(10, Math.floor(Math.log10(Math.max(1, targetM))));
            const niceM = [1, 2, 5, 10].find((f) => f * pow10 >= targetM * 0.6) * pow10;
            const barPx = Math.max(40, Math.min(280, (niceM / mPerPx) * canvasScale));
            const bx = 56, by = mapY + mapH - 28;
            ctx.fillStyle = 'rgba(255,255,255,0.92)';
            ctx.fillRect(bx - 8, by - 26, barPx + 16, 36);
            ctx.fillStyle = '#0F172A';
            ctx.fillRect(bx, by - 6, barPx, 6);
            ctx.font = 'bold 14px Arial, sans-serif';
            ctx.fillText(niceM >= 1000 ? `${niceM / 1000} км` : `${niceM} м`, bx, by - 11);
        }

        // Footer with legend & attribution
        ctx.fillStyle = currentTheme() === 'dark' ? '#CBD5E1' : '#334155';
        ctx.font = '15px Inter, Arial, sans-serif';
        const attrText = el.source ? el.source.textContent : 'Copernicus DEM GLO-30 · OpenStreetMap · Росстат';
        ctx.fillText(`Легенда: ${el.legendTitle ? el.legendTitle.textContent : ''} (${el.legendUnit ? el.legendUnit.textContent : ''})`, 36, outH - 64);
        ctx.fillText(`Источники и атрибуция: ${attrText.slice(0, 145)}`, 36, outH - 36);

        if (fmt === 'pdf') {
            const dataUrl = out.toDataURL('image/jpeg', 0.92);
            const b64 = dataUrl.split(',')[1];
            const bin = atob(b64);
            const bytes = new Uint8Array(bin.length);
            for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
            const blob = buildPdfFromJpeg(bytes, outW, outH);
            const url = URL.createObjectURL(blob);
            const a = document.createElement('a');
            a.href = url;
            a.download = `geoatlas-map-${state.region}-${state.terrainStyle}.pdf`;
            a.click();
            window.setTimeout(() => URL.revokeObjectURL(url), 1000);
        } else {
            out.toBlob((blob) => {
                if (!blob) return;
                const url = URL.createObjectURL(blob);
                const a = document.createElement('a');
                a.href = url;
                a.download = `geoatlas-map-${state.region}-${state.terrainStyle}.png`;
                a.click();
                window.setTimeout(() => URL.revokeObjectURL(url), 1000);
            }, 'image/png');
        }
    }

    function showLoading() {
        if (el.loading) el.loading.hidden = false;
    }

    function hideLoading() {
        if (el.loading) el.loading.hidden = true;
    }

    function showError(message) {
        hideLoading();
        if (el.errorText) el.errorText.textContent = message || 'Проверьте подключение и попробуйте ещё раз.';
        if (el.error) el.error.hidden = false;
        window._maps3dReady = false;
    }

    function hideError() {
        if (el.error) el.error.hidden = true;
    }

    function showFallback(message) {
        hideLoading();
        if (el.fallback) el.fallback.hidden = false;
        if (message && el.fallbackText) el.fallbackText.textContent = message;
        window._maps3dReady = false;
    }

    function destroy() {
        if (state.request) {
            state.request.abort();
            state.request = null;
        }
        if (resizeObserver) {
            resizeObserver.disconnect();
            resizeObserver = null;
        }
        if (state.popup) {
            state.popup.remove();
            state.popup = null;
        }
        clearProfile();
        if (state.map) {
            state.map.remove();
            state.map = null;
        }
        window._maps3dMap = null;
        window._maps3dReady = false;
    }

    function exposeDebug() {
        window._maps3dDebug = {
            getState() {
                return {
                    ready: state.ready,
                    region: state.region,
                    view: state.view,
                    terrainReady: !!state.terrainMeta,
                    indicator: state.indicator,
                    year: state.year,
                    mode: state.mode,
                    pitch: state.map ? state.map.getPitch() : null,
                    bearing: state.map ? state.map.getBearing() : null,
                    verticalScale: state.verticalScale,
                    palette: state.palette,
                    basemapUrl: state.basemapUrl,
                    summary: state.summary,
                    selected: state.selected,
                    layers: state.map ? {
                        extrusion: !!state.map.getLayer('m3d-extrusion'),
                        flat: !!state.map.getLayer('m3d-flat'),
                    } : {},
                };
            },
            feature(oktmo) {
                const item = state.featureCollection.features.find((feature) => feature.properties.oktmo === oktmo);
                return item ? { ...item.properties } : null;
            },
            features() {
                return state.featureCollection.features.map((feature) => ({ ...feature.properties }));
            },
        };
    }

    function init() {
        [
            'shell', 'map', 'panel', 'panelToggle', 'region', 'indicator', 'year', 'palette',
            'scale', 'scaleValue', 'pitch', 'pitchValue', 'bearing', 'bearingValue', 'mode',
            'fullscreen', 'retry', 'loading', 'error', 'errorText', 'fallback', 'fallbackText',
            'fallbackLink', 'legend', 'legendTitle', 'legendYear', 'legendBar', 'legendMin',
            'legendMax', 'legendUnit', 'legendNote', 'legendMissing', 'toolbarRegion',
            'toolbarIndicator', 'toolbarYear', 'source', 'card', 'cardName', 'cardType',
            'cardValue', 'cardUnit', 'cardDetail', 'cardOpen', 'cardAnalytics', 'point',
        ].forEach((key) => {
            const id = 'm3d-' + key.replace(/[A-Z]/g, (letter) => '-' + letter.toLowerCase());
            el[key] = $(id);
        });
        // IDs whose camelCase mapping differs from the DOM contract.
        el.legendTitle = $('m3d-legend-title');
        el.legendYear = $('m3d-legend-year');
        el.legendBar = $('m3d-legend-bar');
        el.legendMin = $('m3d-legend-min');
        el.legendMax = $('m3d-legend-max');
        el.legendUnit = $('m3d-legend-unit');
        el.legendNote = $('m3d-legend-note');
        el.legendMissing = $('m3d-legend-missing');
        el.toolbarRegion = $('m3d-toolbar-region');
        el.toolbarIndicator = $('m3d-toolbar-indicator');
        el.toolbarYear = $('m3d-toolbar-year');

        const params = new URLSearchParams(window.location.search);
        const ws = window.GeoAtlasWorkspace;
        const ctxRes = ws?.context
            ? ws.context.resolve('maps3d', { defaults: { region: 'rostov', view: window.location.pathname === '/topo' ? 'terrain' : 'statistics', indicator: 'population_avg' } })
            : { context: { region: (params.get('region') || 'rostov').trim().toLowerCase(), oktmo: (params.get('oktmo') || '').trim(), view: params.get('view') || '', layer: params.get('layer') || '', indicator: params.get('indicator') || '', year: params.get('year') || '' }, notice: null };
        if (ws && ctxRes.notice) {
            ws.showContextBanner(el.shell || document.querySelector('main'), ctxRes.notice);
        }
        const requestedRegion = (ctxRes.context.region || '').trim().toLowerCase();
        const urlOverrides = {};
        if (REGION_TITLES[requestedRegion]) urlOverrides.region = requestedRegion;
        const requestedView = params.get('view') || (window.location.pathname === '/topo' ? 'topo' : '');
        if (requestedView === 'topo') {
            urlOverrides.view = 'terrain';
            urlOverrides.terrainStyle = 'topo';
        } else if (requestedView === 'terrain') {
            urlOverrides.view = 'terrain';
            urlOverrides.terrainStyle = 'map';
        } else if (requestedView === 'statistics') {
            urlOverrides.view = 'statistics';
        } else if (ctxRes.context.view === 'terrain') {
            urlOverrides.view = 'terrain';
        }
        // A saved layer belongs to the previous view, not an explicit guide URL.
        const requestedLayer = (params.get('layer') || urlOverrides.terrainStyle || ctxRes.context.layer || '').trim();
        if (['map', 'topo', 'hypsometric', 'worldcover', 'sentinel', ...DERIVED_TERRAIN_LAYERS].includes(requestedLayer)) {
            urlOverrides.terrainStyle = requestedLayer;
        }
        const requestedIndicator = (params.get('indicator') || ctxRes.context.indicator || '').trim();
        if (requestedIndicator) urlOverrides.indicator = requestedIndicator;

        const restored = ws ? ws.state.load('maps3d', {
            region: 'rostov',
            view: 'statistics',
            terrainStyle: 'map',
            indicator: 'population_avg',
        }, urlOverrides) : { region: 'rostov', view: 'statistics', terrainStyle: 'map', indicator: 'population_avg', ...urlOverrides };

        if (REGION_TITLES[restored.region]) state.region = restored.region;
        if (restored.view === 'terrain') state.view = 'terrain';
        if (restored.terrainStyle) {
            state.terrainStyle = restored.terrainStyle;
            if ($('m3d-terrain-style')) $('m3d-terrain-style').value = restored.terrainStyle;
        }
        const requestedOktmo = String(params.get('oktmo') || ctxRes.context.oktmo || '').replace(/\D/g, '').slice(0, 8);
        if (requestedOktmo.length === 8) state.pendingOktmo = requestedOktmo;
        if (restored.indicator) state.indicator = restored.indicator;
        const requestedYear = Number(params.get('year') || ctxRes.context.year);
        if (Number.isFinite(requestedYear) && requestedYear > 1900) state.year = requestedYear;
        if (el.region) el.region.value = state.region;
        _m3dInitialized = true;

        exposeDebug();
        bindControls();
        updateViewUI();

        if (!initMap()) {
            return;
        }

        window._maps3dMap = state.map;
        if (window.ResizeObserver && el.shell) {
            resizeObserver = new ResizeObserver(() => state.map && state.map.resize());
            resizeObserver.observe(el.shell);
        }
        window.addEventListener('pagehide', destroy, { once: true });
        window.destroyMaps3D = destroy;
    }

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', init, { once: true });
    } else {
        init();
    }
})();
