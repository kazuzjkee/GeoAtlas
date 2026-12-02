(function () {
    'use strict';

    const HEIGHT_BASE = 52000;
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

    const state = {
        region: 'rostov',
        indicator: 'population_avg',
        year: null,
        palette: 'geo',
        verticalScale: 1,
        pitch: 48,
        bearing: 0,
        mode: '3d',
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
                        'fill-opacity': 0.86,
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
                        'fill-extrusion-opacity': 0.9,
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
            });
        } catch (error) {
            showFallback('Не удалось создать WebGL-контекст.');
            return false;
        }

        state.map.addControl(new maplibregl.AttributionControl({
            compact: false,
            customAttribution: 'Данные: Росстат / «Если быть точным», CC BY 4.0 · Границы: OpenStreetMap, ODbL 1.0',
        }), 'bottom-right');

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

        state.map.on('rotate', syncCameraInputs);
        state.map.on('pitch', syncCameraInputs);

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
        if (window.matchMedia && window.matchMedia('(max-width: 900px)').matches) {
            setPanelOpen(true);
        }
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
        updateLegend();
        updateToolbar();
        updateUrl();

        if (state.selected) {
            const selected = fc.features.find((item) => item.properties.oktmo === state.selected.oktmo);
            if (selected) renderCard(selected.properties);
            else clearSelection();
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
        setText(el.toolbarIndicator, meta.name || state.indicator);
        setText(el.toolbarYear, state.year || '—');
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
                    : { top: 110, bottom: 100, left: 70, right: 390 },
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
        state.region = rk;
        state.ready = false;
        window._maps3dReady = false;
        if (el.region) el.region.value = rk;
        if (el.fallbackLink) el.fallbackLink.href = `/analytics?region=${encodeURIComponent(rk)}`;
        clearSelection();
        setPanelOpen(false);
        hideError();
        showLoading();

        const cached = state.cache.get(rk);
        if (cached) {
            state.bundle = cached;
            populateIndicatorSelect();
            applySelection();
            fitRegion();
            return;
        }

        if (state.request) state.request.abort();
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
            populateIndicatorSelect();
            applySelection();
            fitRegion();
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
                        state.map.setPaintProperty('m3d-extrusion', 'fill-extrusion-height', heightExpression());
                    } catch (error) {}
                }
                updateLegend();
            });
        }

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
        on('m3d-fullscreen', toggleFullscreen);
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

    function toggleMode() {
        state.mode = state.mode === '3d' ? '2d' : '3d';
        const is3d = state.mode === '3d';
        if (el.mode) {
            el.mode.setAttribute('aria-pressed', is3d ? 'false' : 'true');
            el.mode.textContent = is3d ? '2D / 3D' : 'Вернуть 3D';
        }
        if (state.map) {
            state.map.setLayoutProperty('m3d-extrusion', 'visibility', is3d ? 'visible' : 'none');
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
        } catch (error) {}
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
            'cardValue', 'cardUnit', 'cardDetail', 'cardOpen', 'cardAnalytics',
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
        const requestedRegion = (params.get('region') || '').trim().toLowerCase();
        if (REGION_TITLES[requestedRegion]) state.region = requestedRegion;
        const requestedIndicator = (params.get('indicator') || '').trim();
        if (requestedIndicator) state.indicator = requestedIndicator;
        const requestedYear = Number(params.get('year'));
        if (Number.isFinite(requestedYear) && requestedYear > 1900) state.year = requestedYear;
        if (el.region) el.region.value = state.region;

        exposeDebug();
        bindControls();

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
