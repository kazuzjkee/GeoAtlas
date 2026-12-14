(function () {
    'use strict';

    const PALETTE = ['#e8efea', '#b8d4ce', '#71aea8', '#2c7f84', '#155e75'];
    const DIFF_POS = ['#d1fae5', '#6ee7b7', '#10b981', '#047857'];
    const DIFF_NEG = ['#fee2e2', '#fca5a5', '#ef4444', '#b91c1c'];
    const CARTO_ATTR = '&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener noreferrer">OpenStreetMap</a> contributors &copy; <a href="https://carto.com/attributions" target="_blank" rel="noopener noreferrer">CARTO</a>';
    const ESRI_ATTR = 'Tiles &copy; <a href="https://www.esri.com/" target="_blank" rel="noopener noreferrer">Esri</a>';

    const WORLDCOVER_ATTR = '© ESA WorldCover (CC BY 4.0)';
    const NO_DATA = { color: '#94a3b8', label: 'Нет данных' };
    const GEOMETRY_ERROR = { color: '#dc2626', label: 'Ошибка сопоставления границ' };

    const INDICATOR_FALLBACK_NAMES = {
        population_avg: 'Среднегодовая численность населения',
        births: 'Число родившихся',
        deaths: 'Число умерших',
        investments_per_capita: 'Инвестиции в основной капитал на душу населения',
        agriculture_output: 'Продукция сельского хозяйства',
        housing_commissioned: 'Ввод жилья',
        population_density: 'Плотность населения (расчётная)',
        natural_growth: 'Естественный прирост (убыль) населения (расчётный)',
    };

    const ESA_OFFICIAL_CLASSES = [
        { code: '10', name: 'Деревья', color: '#006400' },
        { code: '20', name: 'Кустарниковая растительность', color: '#ffbb22' },
        { code: '30', name: 'Травянистая растительность', color: '#ffff4c' },
        { code: '40', name: 'Сельскохозяйственные земли', color: '#f096ff' },
        { code: '50', name: 'Застроенные территории', color: '#fa0000' },
        { code: '60', name: 'Голые и малорастительные поверхности', color: '#b4b4b4' },
        { code: '70', name: 'Снег и лёд', color: '#f0f0f0' },
        { code: '80', name: 'Постоянные водоёмы', color: '#0064c8' },
        { code: '90', name: 'Травянистые заболоченные территории', color: '#0096a0' },
        { code: '95', name: 'Мангровая растительность', color: '#00cf75' },
        { code: '100', name: 'Мхи и лишайники', color: '#fae6a0' },
    ];

    let histData = null;
    let histYears = [];
    let histMap = null;
    let histTileLayer = null;
    let histGeoLayer = null;
    let histChart = null;
    let histSelectedOktmo = null;
    let pendingInitialOktmo = null;
    let histFetchSeq = 0;
    let compareRequest = null;
    let compareSequence = 0;
    const histRegionCache = {};
    const geometryCache = new Map();
    const geometryPending = new Map();

    async function loadGeometry(region) {
        if (geometryCache.has(region)) return geometryCache.get(region);
        if (!geometryPending.has(region)) {
            const pending = fetch(`/api/analytics/geometry?region=${encodeURIComponent(region)}`)
                .then(response => {
                    if (!response.ok) throw new Error(`HTTP ${response.status}`);
                    return response.json();
                })
                .then(data => {
                    geometryCache.set(region, data);
                    return data;
                })
                .finally(() => geometryPending.delete(region));
            geometryPending.set(region, pending);
        }
        return geometryPending.get(region);
    }

    let lcData = null;
    let lcRegionCache = {};
    let lcMap = null;
    let lcTileLayer = null;
    let lcGeoLayer = null;
    let lcRasterLayer = null;
    let lcChart = null;
    let lcMode = 'municipal'; // 'municipal' | 'satellite'
    let lcSelectedOktmo = null;
    let lcFetchSeq = 0;
    let lcRegionRequest = null;
    let lcPointRequest = null;
    let lcExportRequest = null;

    let cmpBarChart = null;
    let cmpLineChart = null;
    let compareLoaded = false;
    let compareInitPromise = null;
    const pageAbort = new AbortController();

    function escapeHtml(s) {
        return String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
    }

    function formatIndicatorName(key, meta) {
        if (meta && typeof meta === 'object') {
            if (meta.name && String(meta.name).trim()) return String(meta.name).trim();
            if (meta.label && String(meta.label).trim()) return String(meta.label).trim();
        }
        return INDICATOR_FALLBACK_NAMES[key] || String(key || 'Показатель');
    }

    function isNominalIndicator(key, meta) {
        if (meta && typeof meta === 'object' && typeof meta.is_nominal === 'boolean') {
            return meta.is_nominal;
        }
        return key === 'investments_per_capita' || key === 'agriculture_output';
    }

    function currentTileStyle() {
        return document.documentElement.getAttribute('data-theme') === 'dark' ? 'dark_all' : 'light_all';
    }

    function esriFallbackUrl(theme) {
        const variant = theme === 'dark' ? 'World_Dark_Gray_Base' : 'World_Light_Gray_Base';
        return `https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/${variant}/MapServer/tile/{z}/{y}/{x}`;
    }

    function attachCartoFallback(layer) {
        if (!layer || layer._cartoFallbackBound) return;
        layer._cartoFallbackBound = true;
        layer.on('tileerror', () => {
            if (layer._useEsriFallback) return;
            layer._useEsriFallback = true;
            const theme = document.documentElement.getAttribute('data-theme') === 'dark' ? 'dark' : 'light';
            const control = layer._map?.attributionControl;
            if (control) control.removeAttribution(layer.options.attribution);
            layer.options.attribution = ESRI_ATTR;
            if (control) control.addAttribution(ESRI_ATTR);
            layer.setUrl(esriFallbackUrl(theme));
        });
    }

    function updateMapTileThemes(theme) {
        const style = theme === 'dark' ? 'dark_all' : 'light_all';
        [histTileLayer, lcTileLayer].forEach(layer => {
            if (layer && typeof layer.setUrl === 'function') {
                layer.setUrl(layer._useEsriFallback ? esriFallbackUrl(theme) : `/tiles/carto/${style}/{z}/{x}/{y}.png`);
            }
        });
    }

    window.addEventListener('geoatlas:theme-change', (e) => {
        updateMapTileThemes((e.detail && e.detail.theme) || 'light');
    }, { signal: pageAbort.signal });

    window.toggleMobileParams = function (panelId) {
        const el = document.getElementById(panelId);
        if (!el) return;
        const collapsed = el.classList.toggle('collapsed-mobile');
        el.closest('section').querySelector('.mobile-filter-toggle').setAttribute('aria-expanded', String(!collapsed));
    };

    const _trackedModes = new Set();
    const field = id => document.getElementById(id);
    let activeTab = 'historical';
    let context = new URLSearchParams(location.search);
    const versionParam = () => context.has('version') ? '&version=' + encodeURIComponent(context.get('version')) : '';
    window.territoryGeometry = loadGeometry;

    function loadHistStats(region) {
        const key = region + versionParam();
        if (!histRegionCache[key]) {
            const pending = fetch('/api/analytics/historical?region=' + encodeURIComponent(region) + '&include_geometry=false' + versionParam())
                .then(response => {
                    if (!response.ok) throw new Error('HTTP ' + response.status);
                    return response.json();
                }).catch(error => {
                    if (histRegionCache[key] === pending) delete histRegionCache[key];
                    throw error;
                });
            histRegionCache[key] = pending;
        }
        return histRegionCache[key];
    }

    let mapLibreReady;
    async function openTimeline() {
        try {
            if (!window.maplibregl) {
                mapLibreReady ||= new Promise((resolve, reject) => {
                    const base = 'https://cdn.jsdelivr.net/npm/maplibre-gl@4.7.1/dist/maplibre-gl';
                    const css = document.createElement('link');
                    css.rel = 'stylesheet';
                    css.href = base + '.css';
                    const script = document.createElement('script');
                    script.src = base + '.js';
                    script.onload = resolve;
                    script.onerror = reject;
                    document.head.append(css, script);
                });
                await mapLibreReady;
            }
            if (activeTab === 'timeline') await window.timeAtlas.open(context);
        } catch {
            mapLibreReady = null;
            field('tl-status').textContent = 'Не удалось открыть динамику. Проверьте подключение и повторите выбор вкладки.';
        }
    }

    function remember(values) {
        for (const [key, val] of Object.entries(values)) {
            if (val) context.set(key, val);
            else context.delete(key);
        }
        context.set('tab', activeTab);
        if (activeTab !== 'timeline' || location.pathname !== '/timeline')
            history.replaceState(null, '', '/analytics?' + context);
    }

    let listedData;
    function renderTerritories(slice) {
        const select = field('an-territory');
        const territories = histData.territories;
        if (listedData !== histData) {
            listedData = histData;
            select.replaceChildren(new Option('Все территории', ''));
            for (const [code,t] of Object.entries(territories).sort((a,b)=>a[1].name.localeCompare(b[1].name,'ru')))
                select.add(new Option(t.name + ' · ' + code, code));
        }
        select.value = histSelectedOktmo || '';
        const t = territories[select.value];
        const link = field('an-passport');
        link.hidden = !t;
        if (t) link.href = '/map/' + field('hist-region').value + '?passport=' + select.value;
        const period = slice.mode === 'diff' ? slice.yrA + ' − ' + slice.yrB : slice.yrA;
        const caption = [slice.name, slice.unit, period, slice.source, slice.version && 'Версия ' + slice.version].filter(Boolean).join(' · ');
        if (activeTab === 'overview') {
            const summary = field('an-summary');
            summary.replaceChildren();
            const title = document.createElement('strong');
            title.textContent = t ? t.name + ' · ОКТМО ' + select.value : select.options.length - 1 + ' муниципальных образований';
            const details = document.createElement('div');
            details.textContent = caption + ' · Последний год ряда ' + histYears.at(-1);
            summary.append(title,details);
            if (t) {
                for (const key of new Set([slice.indKey,'population_avg','average_wage'])) {
                    const meta = histData.metadata.indicators[key];
                    if (!meta) continue;
                    const entry = document.createElement('span');
                    const value = t.indicators?.[key]?.series?.[slice.yrA];
                    entry.textContent = formatIndicatorName(key,meta) + ' (' + slice.yrA + ') · ' +
                        (value == null ? 'нет данных' : fmtNum(value,meta.unit));
                    summary.append(entry);
                }
            }
        }
        if (activeTab !== 'statistics') return;
        field('an-caption').textContent = caption;
        field('an-unit').textContent = slice.unit ? 'Значение, ' + slice.unit : 'Значение';
        const filter = field('an-filter').value.trim().toLowerCase();
        const body = field('an-rows');
        body.replaceChildren();
        for (const opt of select.options) {
            if (!opt.value || !opt.text.toLowerCase().includes(filter)) continue;
            const row = body.insertRow();
            const button = document.createElement('button');
            button.type = 'button';
            button.textContent = territories[opt.value].name;
            button.onclick = () => { select.value = opt.value; select.dispatchEvent(new Event('change')); };
            row.insertCell().append(button);
            row.insertCell().textContent = opt.value;
            const value = slice.values[opt.value];
            row.insertCell().textContent = value == null ? 'нет данных' : fmtNum(value);
            row.classList.toggle('is-selected',opt.selected);
        }
    }

    function pick(id, value) {
        const el = field(id);
        if (!value || !Array.from(el.options).some(o => o.value === value)) return false;
        el.value = value;
        return true;
    }

    async function restoreHistorical() {
        const region = context.get('region') || 'rostov';
        const code = context.get('oktmo');
        const indicator = context.get('indicator');
        const year = context.get('year');
        if (!histData || field('hist-region').value !== region) {
            pick('hist-region',region);
            pendingInitialOktmo = code;
            await loadHistoricalRegion();
        }
        if (!histData || !['overview','historical','statistics'].includes(activeTab)) return;
        histSelectedOktmo = histData.territories[code] ? code : null;
        if (indicator !== field('hist-indicator').value && pick('hist-indicator',indicator)) onHistoricalIndicatorChange();
        const index = histYears.findIndex(y => String(y) === year);
        if (index >= 0) field('hist-year-idx').value = index;
        renderHistoricalYearPills();
        renderHistoricalMap(true);
    }

    function compareContext() {
        const [region,oktmo] = field('cmp-t1').value.split(':');
        if (oktmo) remember({region,oktmo,indicator:field('cmp-indicator').value,year:field('cmp-year').value || context.get('year')});
    }

    function startComparison() {
        const region = context.get('region') || 'rostov';
        const code = context.get('oktmo');
        if (!pick('cmp-t1',region + ':' + code) && !field('cmp-t1').value.startsWith(region + ':'))
            field('cmp-t1').value = Array.from(field('cmp-t1').options).find(o => o.value.startsWith(region + ':'))?.value || '';
        if (field('cmp-t1').value === field('cmp-t2').value)
            field('cmp-t2').value = Array.from(field('cmp-t2').options).find(o => o.value.startsWith(region + ':') && o.value !== field('cmp-t1').value).value;
        pick('cmp-indicator',context.get('indicator'));
        return runComparison({syncYears:true,year:context.get('year')});
    }

    window.switchAnalyticsTab = function (tabId) {
        const previous = activeTab;
        if (previous === 'timeline' && window.maplibregl) context = window.timeAtlas.leave();
        if (previous === 'compare') compareContext();
        if (previous === 'land-cover') remember({region:field('lc-region').value,oktmo:lcSelectedOktmo});
        activeTab = tabId.replace('tab-','');
        const historical = ['historical','overview','statistics'].includes(activeTab);
        remember({});
        field('an-open-timeline').hidden = activeTab !== 'historical';
        field('an-summary').hidden = activeTab !== 'overview';
        field('an-statistics').hidden = activeTab !== 'statistics';
        field('hist-ws-stage').hidden = activeTab === 'statistics';
        document.querySelector('.section-header').hidden = activeTab === 'timeline';
        if (activeTab === 'timeline') openTimeline();
        if (historical && _anInitialized) restoreHistorical();
        document.querySelectorAll('[data-an-tab]').forEach(b => {
            const isActive = b.dataset.anTab === tabId;
            b.classList.toggle('active', isActive);
            b.setAttribute('aria-selected', isActive ? 'true' : 'false');
        });
        ['tab-historical', 'tab-land-cover', 'tab-compare', 'tab-timeline'].forEach(id => {
            const el = document.getElementById(id);
            if (el) el.style.display = id === (historical ? 'tab-historical' : tabId) ? 'block' : 'none';
        });
        const modeKey = tabId.replace('tab-', '');
        if (_anInitialized && ws) ws.state.save('analytics', { tab: modeKey });
        if (!_trackedModes.has(modeKey)) {
            _trackedModes.add(modeKey);
            fetch('/api/telemetry/event', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ event_type: 'analytics_mode', target: modeKey }),
            }).catch(() => {});
        }
        if (historical && histMap) {
            setTimeout(() => {
                histMap.invalidateSize();
                if (histData?.bounds && (!Number.isFinite(histMap.getZoom()) || histMap.getZoom() < 4)) {
                    histMap.fitBounds(histData.bounds);
                }
            }, 80);
        }
        if (tabId === 'tab-land-cover') {
            const changed = field('lc-region').value !== context.get('region');
            pick('lc-region',context.get('region'));
            lcSelectedOktmo = context.get('oktmo');
            if (!lcData || changed) loadLandCoverRegion();
            else if (lcMap) {
                renderLandCoverView();
                setTimeout(() => {
                    lcMap.invalidateSize();
                    if (lcData?.bounds && (!Number.isFinite(lcMap.getZoom()) || lcMap.getZoom() < 4)) {
                        lcMap.fitBounds(lcData.bounds);
                    }
                }, 80);
            }
        }
        if (tabId === 'tab-compare') {
            if (compareLoaded) startComparison();
            else initCompareTab();
        }
    };

    function quantileBreaks(values, k = 5) {
        const sorted = values.filter(v => v !== null && Number.isFinite(v)).sort((a, b) => a - b);
        if (!sorted.length) return [];
        const breaks = [];
        for (let i = 1; i < k; i++) {
            const idx = Math.floor((i / k) * sorted.length);
            breaks.push(sorted[Math.min(idx, sorted.length - 1)]);
        }
        return breaks;
    }

    function pickColor(val, breaks, isDiff = false) {
        if (val === null || val === undefined || !Number.isFinite(val)) return '#94a3b8';
        if (isDiff) {
            if (val === 0) return '#e2e8f0';
            if (val > 0) return val > (breaks[1] || 0) ? DIFF_POS[3] : DIFF_POS[1];
            return val < (breaks[0] || 0) ? DIFF_NEG[3] : DIFF_NEG[1];
        }
        for (let i = 0; i < breaks.length; i++) {
            if (val <= breaks[i]) return PALETTE[i];
        }
        return PALETTE[PALETTE.length - 1];
    }

    function fmtNum(v, unit = '') {
        if (v === null || v === undefined || !Number.isFinite(Number(v))) return 'Нет данных';
        return `${Number(v).toLocaleString('ru-RU', { maximumFractionDigits: histData?.metadata?.indicators?.[document.getElementById('hist-indicator')?.value]?.precision ?? 2 })}${unit ? ' ' + unit : ''}`;
    }

    function quantileLegend(breaks, unit) {
        const items = breaks.flatMap((value, i) => {
            if (i === 0) return [{ color: PALETTE[i], label: `≤ ${fmtNum(value, unit)}` }];
            if (value === breaks[i - 1]) return [];
            return [{
                color: PALETTE[i], label: `> ${fmtNum(breaks[i - 1], unit)} и ≤ ${fmtNum(value, unit)}`,
            }];
        });
        if (breaks.length) {
            items.push({ color: PALETTE[PALETTE.length - 1], label: `> ${fmtNum(breaks[breaks.length - 1], unit)}` });
        }
        return items;
    }

    function historicalLegend(breaks, unit, isDiff) {
        if (!isDiff) return quantileLegend(breaks, unit);
        const [negative, positive] = breaks;
        const items = [];
        if (negative < 0) {
            const label = fmtNum(negative, unit);
            items.push(
                { color: DIFF_NEG[3], label: `Убыль: < ${label}` },
                { color: DIFF_NEG[1], label: `Убыль: ≥ ${label} и < 0` },
            );
        }
        items.push({ color: '#e2e8f0', label: 'Без изменений' });
        if (positive > 0) {
            const label = fmtNum(positive, unit);
            items.push(
                { color: DIFF_POS[1], label: `Рост: > 0 и ≤ ${label}` },
                { color: DIFF_POS[3], label: `Рост: > ${label}` },
            );
        }
        return items;
    }

    // ==================== 1. HISTORICAL MAPS ====================
    async function loadHistoricalRegion() {
        const seq = ++histFetchSeq;
        const rk = document.getElementById('hist-region')?.value || 'rostov';
        let nextData;
        try {
            const [statistics, geometry] = await Promise.all([
                loadHistStats(rk),
                loadGeometry(rk),
            ]);
            nextData = { ...statistics, ...geometry };
        } catch (error) {
            if (seq === histFetchSeq && error.name !== 'AbortError') {
                const status = document.getElementById('hist-geom-warning');
                if (status) {
                    status.style.display = 'block';
                    status.textContent = `Не удалось обновить историческую карту (${error.message}). Повторите выбор региона.`;
                }
            }
            return;
        }
        if (seq !== histFetchSeq) return;
        histData = nextData;
        window.GeoAtlasTelemetry?.open(`historical:${rk}`);
        histSelectedOktmo = null;

        const geomWarn = document.getElementById('hist-geom-warning');
        const issues = histData.geometry_issues || [];
        if (geomWarn) {
            if (issues.length) {
                geomWarn.style.display = 'block';
                geomWarn.textContent = `Обнаружены расхождения геометрии и паспортов (${issues.length}): ${issues.map(i => i.name).join(', ')}.`;
            } else {
                geomWarn.style.display = 'none';
            }
        }

        const noteEl = document.getElementById('hist-method-note');
        if (noteEl) noteEl.textContent = histData.methodology_note || '';
        const srcEl = document.getElementById('hist-source-box');
        if (srcEl) {
            const meta = histData.metadata || {};
            srcEl.innerHTML = [
                `<div><strong>Источник:</strong> ${escapeHtml(meta.attribution || 'Росстат / БД ПМО')}</div>`,
                `<div><strong>Лицензия:</strong> ${escapeHtml(meta.license || 'CC BY 4.0')} · <strong>Версия:</strong> ${escapeHtml(meta.dataset_version || '—')}</div>`,
                meta.updated_at ? `<div><strong>Обновлено:</strong> ${escapeHtml(meta.updated_at)}</div>` : '',
            ].join('');
        }

        const indSel = document.getElementById('hist-indicator');
        const inds = (histData.metadata && histData.metadata.indicators) || {};
        if (indSel) {
            const prev = indSel.value;
            indSel.innerHTML = Object.entries(inds).map(([k, m]) => {
                const label = formatIndicatorName(k, m);
                const unitStr = m && m.unit ? ` (${m.unit})` : '';
                return `<option value="${escapeHtml(k)}">${escapeHtml(label)}${escapeHtml(unitStr)}</option>`;
            }).join('');
            if (prev && inds[prev]) indSel.value = prev;
        }
        onHistoricalIndicatorChange();

        const regSelEl = document.getElementById('hist-region');
        if (_anInitialized && ws && regSelEl) ws.state.save('analytics', { region: regSelEl.value || 'rostov', oktmo: histSelectedOktmo || '' });
        if (pendingInitialOktmo && (histData.territories || {})[pendingInitialOktmo]) {
            histSelectedOktmo = pendingInitialOktmo;
            pendingInitialOktmo = null;
            renderHistoricalMap();
        }
    }
    window.loadHistoricalRegion = loadHistoricalRegion;

    function onHistoricalIndicatorChange() {
        if (!histData) return;
        const indKey = document.getElementById('hist-indicator')?.value || 'population_avg';
        histYears = (histData.years_by_indicator && histData.years_by_indicator[indKey]) || [];

        const chosen = histData.metadata.indicators[indKey];
        const mode = document.getElementById('hist-mode');
        const diff = mode.querySelector('option[value="diff"]');
        diff.disabled = chosen.comparable === false || histYears.length < 2;
        if (diff.disabled) mode.value = 'single';
        const source = document.getElementById('hist-source-box');
        if (source) {
            if (!source.dataset.defaultText || !source.dataset.custom) source.dataset.defaultText = source.innerHTML;
            if (chosen.imported) {
                source.dataset.custom = '1';
                source.textContent = [chosen.attribution, chosen.source_url, chosen.source.license, '№ ' + chosen.dataset_version, chosen.methodology].join(' · ');
            } else {
                if (source.dataset.custom) source.innerHTML = source.dataset.defaultText;
                delete source.dataset.custom;
            }
        }
        const slider = document.getElementById('hist-year-idx');
        const yearBSel = document.getElementById('hist-year-b');
        if (slider) {
            slider.min = '0';
            slider.max = String(Math.max(0, histYears.length - 1));
            slider.value = String(Math.max(0, histYears.length - 1));
            slider.disabled = histYears.length <= 1;
        }
        if (yearBSel) {
            yearBSel.innerHTML = histYears.map(y => `<option value="${y}">${y}</option>`).join('');
            if (histYears.length > 1) yearBSel.value = String(histYears[0]);
        }
        renderHistoricalYearPills();
        renderHistoricalMap();
    }
    window.onHistoricalIndicatorChange = onHistoricalIndicatorChange;

    function renderHistoricalYearPills() {
        const pillsEl = document.getElementById('hist-year-pills');
        const slider = document.getElementById('hist-year-idx');
        if (!pillsEl || !histYears.length) return;
        const curIdx = Number(slider ? slider.value : histYears.length - 1);
        pillsEl.innerHTML = histYears.map((y, idx) =>
            `<button type="button" class="year-pill ${idx === curIdx ? 'active' : ''}" onclick="selectHistoricalYearIndex(${idx})">${y}</button>`
        ).join('');
    }

    window.selectHistoricalYearIndex = function (idx) {
        const slider = document.getElementById('hist-year-idx');
        if (slider) slider.value = String(idx);
        renderHistoricalYearPills();
        renderHistoricalMap();
    };

    window.onHistoricalSliderInput = function () {
        renderHistoricalYearPills();
        renderHistoricalMap();
    };

    function getCurrentHistState() {
        const indKey = document.getElementById('hist-indicator')?.value || 'population_avg';
        const mode = document.getElementById('hist-mode')?.value || 'single';
        const slider = document.getElementById('hist-year-idx');
        const yearBSel = document.getElementById('hist-year-b');
        const idxA = Math.min(Math.max(0, Number(slider ? slider.value : histYears.length - 1)), Math.max(0, histYears.length - 1));
        const yrA = histYears[idxA];
        const yrB = Number(yearBSel && histYears.includes(Number(yearBSel.value)) ? yearBSel.value : histYears[0]);
        return { indKey, mode, yrA, yrB };
    }

    function getHistoricalSlice() {
        const { indKey, mode, yrA, yrB } = getCurrentHistState();
        const meta = histData.metadata?.indicators?.[indKey] || {};
        const values = {};
        const firstValues = {};
        const secondValues = {};
        for (const [oktmo, territory] of Object.entries(histData.territories || {})) {
            const series = territory.indicators?.[indKey]?.series || {};
            const first = series[String(yrA)] ?? null;
            const second = mode === 'diff' ? (series[String(yrB)] ?? null) : null;
            firstValues[oktmo] = first;
            secondValues[oktmo] = second;
            values[oktmo] = mode === 'diff' ? (first !== null && second !== null ? first - second : null) : first;
        }
        const observed = Object.values(values).filter(value => value !== null);
        const breaks = mode === 'diff'
            ? [Math.min(0, ...(observed.length ? observed : [0])) / 2, Math.max(0, ...(observed.length ? observed : [0])) / 2]
            : quantileBreaks(observed, 5);
        return { indKey, mode, yrA, yrB, unit: meta.unit || '', name: formatIndicatorName(indKey, meta),
            version: meta.dataset_version, source: meta.attribution || histData.metadata?.attribution || 'Росстат / БД ПМО', values, firstValues, secondValues, breaks };
    }

    function renderHistoricalMap(preserveViewport = false) {
        if (!histData || !histYears.length) return;
        const { indKey, mode, yrA, yrB } = getCurrentHistState();
        if (_anInitialized && ws) {
            syncAnalyticsContextLinks(false);
            const slider = document.getElementById('hist-year-idx');
            ws.state.save('analytics', {
                region: document.getElementById('hist-region')?.value || 'rostov',
                indicator: indKey,
                mode,
                yearIdx: slider ? Number(slider.value) : null,
                oktmo: histSelectedOktmo || '',
            });
        }
        const yearBWrap = document.getElementById('hist-year-b-wrap');

        if (yearBWrap) yearBWrap.style.display = mode === 'diff' ? 'flex' : 'none';
        const yLbl = document.getElementById('hist-year-label');
        if (yLbl) yLbl.textContent = mode === 'diff' ? `${yrA} vs ${yrB}` : String(yrA);

        const indMeta = ((histData.metadata && histData.metadata.indicators) || {})[indKey] || {};
        const indName = formatIndicatorName(indKey, indMeta);
        const unit = indMeta.unit || '';
        const nominal = isNominalIndicator(indKey, indMeta);

        const nomWarn = document.getElementById('hist-nominal-warning');
        if (nomWarn) {
            if (nominal) {
                nomWarn.style.display = 'block';
                nomWarn.textContent = `«${indName}» представлен в номинальных ценах без учёта инфляции. Рост номинальных значений нельзя интерпретировать как реальный экономический рост без дефлятора.`;
            } else {
                nomWarn.style.display = 'none';
            }
        }

        const slice = getHistoricalSlice();
        renderTerritories(slice);
        const vals = slice.values;
        const missingCount = Object.values(vals).filter(value => value === null).length;

        const badgesEl = document.getElementById('hist-status-badges');
        if (badgesEl) {
            const yrRange = `${histYears[0]}–${histYears[histYears.length - 1]}`;
            badgesEl.innerHTML = `
                <span class="badge-chip primary">${escapeHtml(indName)} · ${yrA}${mode === 'diff' ? ` (база ${yrB})` : ''}</span>
                <span class="badge-chip">Период: ${yrRange}</span>
                <span class="badge-chip ${missingCount > 0 ? 'warn' : ''}">Отсутствующие данные (null): ${missingCount} МО</span>
                <span class="badge-chip">Современные границы МО</span>
            `;
        }

        const breaks = slice.breaks;

        if (!histMap) {
            histMap = L.map('hist-map', { attributionControl: true });
            histTileLayer = L.tileLayer(`/tiles/carto/${currentTileStyle()}/{z}/{x}/{y}.png`, {
                maxZoom: 14,
                attribution: CARTO_ATTR,
            }).addTo(histMap);
            attachCartoFallback(histTileLayer);
        }
        if (histGeoLayer) histMap.removeLayer(histGeoLayer);

        const gjFeatures = (histData.features || []).map(f => ({
            type: 'Feature',
            properties: { oktmo: f.oktmo, name: f.name, geometryError: Boolean(f.geometry_error) },
            geometry: f.geojson,
        }));

        histGeoLayer = L.geoJSON({ type: 'FeatureCollection', features: gjFeatures }, {
            style: (feat) => {
                if (feat.properties.geometryError || !feat.properties.oktmo) {
                    return { fillColor: '#DC2626', weight: 2, dashArray: '4 4', color: '#991B1B', fillOpacity: 0.45 };
                }
                const isSel = histSelectedOktmo && feat.properties.oktmo === histSelectedOktmo;
                const v = vals[feat.properties.oktmo];
                return {
                    fillColor: pickColor(v, breaks, mode === 'diff'),
                    weight: isSel ? 2.6 : 1.2,
                    color: isSel ? '#0F172A' : '#475569',
                    fillOpacity: isSel ? 0.90 : 0.78,
                };
            },
            onEachFeature: (feat, layer) => {
                const ok = feat.properties.oktmo;
                if (feat.properties.geometryError || !ok) {
                    layer.bindTooltip(`<strong>${escapeHtml(feat.properties.name)}</strong><br>Ошибка сопоставления геометрии и ОКТМО`, { sticky: true });
                    return;
                }
                const v = vals[ok];
                layer.bindTooltip(`<strong>${escapeHtml(feat.properties.name)}</strong><br>${escapeHtml(indName)}: ${fmtNum(v, unit)}`, { sticky: true });
                layer.on('click', () => {
                    histSelectedOktmo = ok;
                    renderTerritories(slice);
                    syncAnalyticsContextLinks(true);
                    selectHistoricalTerritory(ok, feat.properties.name, indKey, yrA, yrB, mode, unit, indName);
                });
            },
        }).addTo(histMap);

        if (histData.bounds && !preserveViewport) histMap.fitBounds(histData.bounds);

        if (histSelectedOktmo && (histData.territories || {})[histSelectedOktmo]) {
            selectHistoricalTerritory(histSelectedOktmo, '', indKey, yrA, yrB, mode, unit, indName);
        } else {
            clearHistObjectCard();
            if (histChart) {
                histChart.destroy();
                histChart = null;
            }
            if (ws) ws.detachChartDataTable('hist-chart');
        }

        const items = [...historicalLegend(breaks, '', mode === 'diff'), NO_DATA];
        if (gjFeatures.some(f => f.properties.geometryError || !f.properties.oktmo)) items.push(GEOMETRY_ERROR);
        setGeoAtlasMapLegend(histMap, items, { title: unit ? 'Легенда · ' + unit : 'Легенда карты' });
    }
    window.renderHistoricalMap = renderHistoricalMap;

    function selectHistoricalTerritory(oktmo, fallbackName, indKey, yrA, yrB, mode, unit, indName) {
        const t = (histData.territories || {})[oktmo];
        const titleEl = document.getElementById('hist-sel-title');
        const valEl = document.getElementById('hist-sel-val');
        const metaEl = document.getElementById('hist-sel-meta');
        if (!t) {
            if (titleEl) titleEl.textContent = fallbackName;
            if (valEl) valEl.textContent = 'Нет данных';
            if (histChart) {
                histChart.destroy();
                histChart = null;
            }
            if (ws) ws.detachChartDataTable('hist-chart');
            return;
        }
        const series = ((t.indicators || {})[indKey] || {}).series || {};
        const vA = series[String(yrA)];
        const vB = series[String(yrB)];
        if (titleEl) titleEl.textContent = `${t.name} (ОКТМО ${oktmo})`;
        if (mode === 'diff') {
            const diff = (vA !== null && vA !== undefined && vB !== null && vB !== undefined) ? (vA - vB) : null;
            if (valEl) valEl.textContent = diff !== null ? `${diff > 0 ? '+' : ''}${fmtNum(diff, unit)}` : 'Нет данных';
            if (metaEl) metaEl.textContent = `${indName} · ${yrB} г.: ${fmtNum(vB, unit)} → ${yrA} г.: ${fmtNum(vA, unit)}`;
        } else {
            if (valEl) valEl.textContent = fmtNum(vA, unit);
            if (metaEl) metaEl.textContent = `${indName} · Год среза: ${yrA} · Площадь: ${fmtNum(t.area_km2, 'км²')}`;
        }
        showHistObjectCard(oktmo, t, vA, mode, yrA, yrB, vB, unit, indName);

        const yrs = histYears.map(String);
        const ctx = document.getElementById('hist-chart');
        if (ctx && typeof Chart !== 'undefined') {
            if (histChart) histChart.destroy();
            const dsLabel = `${t.name} — ${indName}${unit ? ` (${unit})` : ''}`;
            const seriesValues = yrs.map(y => series[y] ?? null);
            histChart = new Chart(ctx.getContext('2d'), {
                type: 'line',
                data: {
                    labels: yrs,
                    datasets: [{
                        label: dsLabel,
                        data: seriesValues,
                        borderColor: '#20808a',
                        backgroundColor: 'rgba(44,127,132,0.12)',
                        fill: true,
                        spanGaps: false,
                        tension: 0.25,
                    }],
                },
                options: { responsive: true, maintainAspectRatio: false },
            });
            if (ws) ws.attachChartDataTable(ctx, `${t.name} — ${indName}`, yrs, [{ label: dsLabel, data: seriesValues }], { labelHeader: 'Год' });
        }
    }

    // ==================== 2. LAND COVER (MUNICIPAL + SATELLITE RASTER) ====================

    function landCoverSelection() {
        return {
            region: lcData.region,
            year: document.getElementById('lc-year').value,
            classId: document.getElementById('lc-class').value || (lcMode === 'satellite' ? 'all' : '40'),
        };
    }

    function worldCoverTiles({ region, year, classId }) {
        const query = classId === 'all' ? '' : `?class_id=${encodeURIComponent(classId)}`;
        return `/api/analytics/land-cover/tiles/${encodeURIComponent(region)}/${encodeURIComponent(year)}/{z}/{x}/{y}.png${query}`;
    }

    function worldCoverLegend(classId) {
        return ESA_OFFICIAL_CLASSES
            .filter(c => classId === 'all' || classId === c.code)
            .map(c => ({ color: c.color, label: `${c.code} — ${c.name}` }));
    }

    function clearPointInspection() {
        lcPointRequest?.abort();
        lcPointRequest = null;
        document.getElementById('lc-pt-title').textContent = 'Выберите точку на карте';
        document.getElementById('lc-pt-meta').textContent = 'Нажмите на карту, чтобы узнать класс по пикселю веб-слоя выбранного региона.';
        document.getElementById('lc-pt-actions').replaceChildren();
    }

    function clearLandCoverLayers() {
        if (lcGeoLayer) lcMap.removeLayer(lcGeoLayer);
        if (lcRasterLayer) lcMap.removeLayer(lcRasterLayer);
        lcGeoLayer = lcRasterLayer = null;
        clearPointInspection();
        lcExportRequest?.abort();
        setWorldCoverExportStatus('');
    }

    function setLandCoverExportEnabled(enabled) {
        document.querySelectorAll('#an-lc-ws-export-menu [data-export-format]').forEach(item => {
            item.disabled = !enabled;
        });
    }

    window.switchLandCoverMode = function (mode) {
        lcMode = mode === 'satellite' ? 'satellite' : 'municipal';
        const isSat = lcMode === 'satellite';
        const munBtn = document.getElementById('lc-mode-mun-btn');
        const satBtn = document.getElementById('lc-mode-sat-btn');
        if (munBtn) munBtn.classList.toggle('active', !isSat);
        if (satBtn) satBtn.classList.toggle('active', isSat);

        const opWrap = document.getElementById('lc-opacity-wrap');
        const ptBox = document.getElementById('lc-point-box');
        const munBox = document.getElementById('lc-mun-detail-box');
        if (opWrap) opWrap.style.display = isSat ? 'flex' : 'none';
        if (ptBox) ptBox.style.display = isSat ? 'grid' : 'none';
        if (munBox) munBox.style.display = isSat ? 'none' : 'grid';

        populateLandCoverClassSelect();
        renderLandCoverView();
    };

    function populateLandCoverClassSelect() {
        const clsSel = document.getElementById('lc-class');
        if (!clsSel) return;
        const prev = clsSel.value;
        const allOpt = lcMode === 'satellite' ? '<option value="all">Все 11 классов WorldCover</option>' : '';
        clsSel.innerHTML = allOpt + ESA_OFFICIAL_CLASSES.map(c =>
            `<option value="${c.code}">${escapeHtml(c.code)} — ${escapeHtml(c.name)}</option>`
        ).join('');
        if (prev && Array.from(clsSel.options).some(o => o.value === prev)) {
            clsSel.value = prev;
        } else {
            clsSel.value = lcMode === 'satellite' ? 'all' : '40';
        }
    }

    async function loadLandCoverRegion() {
        const seq = ++lcFetchSeq;
        const rk = document.getElementById('lc-region')?.value || 'rostov';
        const warnEl = document.getElementById('lc-warning');
        if (lcRegionRequest) lcRegionRequest.abort();
        const controller = lcRegionRequest = new AbortController();

        if (lcData && lcData.region !== rk) {
            // A raster from another region must never remain under the new selection.
            lcData = null;
            lcSelectedOktmo = null;
            clearLandCoverLayers();
            setLandCoverExportEnabled(false);
            if (lcMap) setGeoAtlasMapLegend(lcMap, null);
            document.getElementById('lc-status-badges').replaceChildren();
            document.getElementById('lc-source-box').replaceChildren();
            document.getElementById('lc-geom-warning').style.display = 'none';
            document.getElementById('lc-sel-title').textContent = 'Выберите муниципалитет на карте';
            document.getElementById('lc-sel-meta').replaceChildren();
            document.getElementById('lc-sel-classes').replaceChildren();
            if (lcChart) {
                lcChart.destroy();
                lcChart = null;
            }
            if (ws) ws.detachChartDataTable('lc-chart');
        }
        warnEl.textContent = lcData ? 'Обновление данных; пока показан ранее загруженный слой…' : 'Загрузка данных выбранного региона…';
        try {
            if (!lcRegionCache[rk]) {
                const res = await fetch(`/api/analytics/land-cover?region=${encodeURIComponent(rk)}&include_geometry=false`, { signal: controller.signal });
                if (!res.ok) throw new Error();
                lcRegionCache[rk] = await res.json();
            }
            const geometry = await loadGeometry(rk);
            lcRegionCache[rk] = { ...lcRegionCache[rk], ...geometry };
        } catch (error) {
            if (error && error.name === 'AbortError') return;
            if (seq === lcFetchSeq) warnEl.textContent = `Не удалось обновить ESA WorldCover (${error.message || 'ошибка сети'}). Повторите выбор региона.${lcData ? ' Показаны ранее загруженные данные.' : ''}`;
            return;
        }
        if (seq !== lcFetchSeq) return;
        lcSelectedOktmo = null;
        clearLandCoverLayers();
        setLandCoverExportEnabled(false);
        if (lcMap) setGeoAtlasMapLegend(lcMap, null);
        document.getElementById('lc-status-badges').replaceChildren();
        document.getElementById('lc-source-box').replaceChildren();
        document.getElementById('lc-geom-warning').style.display = 'none';
        document.getElementById('lc-sel-title').textContent = 'Выберите муниципалитет на карте';
        document.getElementById('lc-sel-meta').replaceChildren();
        document.getElementById('lc-sel-classes').replaceChildren();
        if (lcChart) {
            lcChart.destroy();
            lcChart = null;
        }
        if (ws) ws.detachChartDataTable('lc-chart');
        lcData = lcRegionCache[rk];
        if (context.get('region') === rk) lcSelectedOktmo = context.get('oktmo');
        window.GeoAtlasTelemetry?.open(`land-cover:${rk}`);
        setLandCoverExportEnabled(true);

        const meta = lcData.metadata || {};
        if (warnEl) warnEl.textContent = meta.methodology_warning || '';
        const srcEl = document.getElementById('lc-source-box');
        if (srcEl) {
            srcEl.innerHTML = [
                `<div><strong>Источник:</strong> ${escapeHtml(meta.attribution || 'ESA WorldCover 10m')}</div>`,
                `<div><strong>Лицензия:</strong> ${escapeHtml(meta.license || 'CC BY 4.0')} · <strong>Шаг исходного продукта:</strong> ${lcData.raster.source_resolution_m} м</div>`,
                `<div><strong>Проекция площадей:</strong> ${escapeHtml(meta.crs_area || 'Albers Equal-Area')}</div>`,
            ].join('');
        }

        const geomWarn = document.getElementById('lc-geom-warning');
        const issues = lcData.geometry_issues || [];
        if (geomWarn) {
            if (issues.length) {
                geomWarn.style.display = 'block';
                geomWarn.textContent = `Расхождения геометрии (${issues.length}): ${issues.map(i => i.name).join(', ')}.`;
            } else {
                geomWarn.style.display = 'none';
            }
        }

        populateLandCoverClassSelect();
        renderLandCoverView(true);
    }
    window.loadLandCoverRegion = loadLandCoverRegion;

    window.onLandCoverParamChange = function () {
        renderLandCoverView();
    };

    window.updateSatelliteOpacity = function () {
        const slider = document.getElementById('lc-opacity');
        const valEl = document.getElementById('lc-opacity-val');
        const pct = Number(slider ? slider.value : 80);
        if (valEl) valEl.textContent = `${pct}%`;
        if (lcRasterLayer && typeof lcRasterLayer.setOpacity === 'function') {
            lcRasterLayer.setOpacity(pct / 100);
        }
    };

    function ensureLcMap() {
        if (!lcMap) {
            lcMap = L.map('lc-map', { attributionControl: true });
            lcMap.attributionControl.addAttribution(WORLDCOVER_ATTR);
            lcTileLayer = L.tileLayer(`/tiles/carto/${currentTileStyle()}/{z}/{x}/{y}.png`, {
                maxZoom: 15,
                attribution: CARTO_ATTR,
            }).addTo(lcMap);
            attachCartoFallback(lcTileLayer);
            lcMap.on('click', (e) => {
                if (lcMode === 'satellite') inspectRasterPoint(e.latlng.lat, e.latlng.lng);
            });
        }
    }

    function renderLandCoverView(fitRegion = false) {
        if (!lcData) return;
        ensureLcMap();
        clearLandCoverLayers();

        const selection = landCoverSelection();
        const { year: yr, classId: cid } = selection;
        const verTag = yr === '2020' ? 'ESA WorldCover 2020 v100' : 'ESA WorldCover 2021 v200';
        const badgesEl = document.getElementById('lc-status-badges');

        if (lcMode === 'satellite') {
            const opacityPct = Number(document.getElementById('lc-opacity')?.value || 80);
            lcRasterLayer = L.tileLayer(worldCoverTiles(selection), {
                minNativeZoom: lcData.raster.min_native_zoom,
                maxNativeZoom: lcData.raster.max_native_zoom,
                maxZoom: 15,
                tileSize: lcData.raster.tile_size_px,
                className: 'worldcover-tile-layer',
                opacity: opacityPct / 100,
                attribution: WORLDCOVER_ATTR,
            }).addTo(lcMap);

            // Subtle municipal boundaries overlay on top of raster for clicking & region context
            const gjFeatures = (lcData.features || []).map(f => ({
                type: 'Feature',
                properties: { oktmo: f.oktmo, name: f.name, geometryError: Boolean(f.geometry_error) },
                geometry: f.geojson,
            }));
            lcGeoLayer = L.geoJSON({ type: 'FeatureCollection', features: gjFeatures }, {
                style: (feat) => {
                    const isSel = lcSelectedOktmo && feat.properties.oktmo === lcSelectedOktmo;
                    return {
                        fillOpacity: 0,
                        weight: isSel ? 2.6 : 1,
                        color: isSel ? '#20808a' : '#1E293B',
                    };
                },
                onEachFeature: (feat, layer) => {
                    const ok = feat.properties.oktmo;
                    layer.bindTooltip(`<strong>${escapeHtml(feat.properties.name)}</strong>`, { sticky: true });
                    layer.on('click', (ev) => {
                        if (window.L && L.DomEvent) L.DomEvent.stopPropagation(ev);
                        if (ok) lcSelectedOktmo = ok;
                        inspectRasterPoint(ev.latlng.lat, ev.latlng.lng, ok, feat.properties.name);
                    });
                },
            }).addTo(lcMap);

            const clsInfo = ESA_OFFICIAL_CLASSES.find(c => c.code === cid);
            if (badgesEl) {
                const raster = lcData.raster;
                const pixelSizes = raster.native_pixel_size_m.map(value => fmtNum(value)).join('–');
                badgesEl.innerHTML = `
                    <span class="badge-chip primary">${verTag}</span>
                    <span class="badge-chip">${clsInfo ? `${clsInfo.code} — ${escapeHtml(clsInfo.name)}` : 'Все 11 классов WorldCover'}</span>
                    <span class="badge-chip">Исходный продукт: ${raster.source_resolution_m} м</span>
                    <span class="badge-chip">Веб-слой: до z=${raster.max_native_zoom}, ≈ ${pixelSizes} м/пикс. при этом масштабе</span>
                    <span class="badge-chip">Точка: пиксель веб-слоя z=${raster.point_sample_zoom}</span>
                `;
            }
            setGeoAtlasMapLegend(lcMap, worldCoverLegend(cid));
        } else {
            const effCid = cid === 'all' ? '40' : cid;
            const clsInfo = ESA_OFFICIAL_CLASSES.find(c => c.code === effCid) || { code: effCid, name: effCid };
            const vals = {};
            for (const [ok, t] of Object.entries(lcData.territories || {})) {
                const sh = ((((t.years || {})[yr] || {}).classes || {})[effCid] || {}).share_pct;
                vals[ok] = sh !== undefined ? sh : null;
            }
            const numList = Object.values(vals).filter(v => v !== null);
            const breaks = quantileBreaks(numList, 5);

            const gjFeatures = (lcData.features || []).map(f => ({
                type: 'Feature',
                properties: { oktmo: f.oktmo, name: f.name, geometryError: Boolean(f.geometry_error) },
                geometry: f.geojson,
            }));

            lcGeoLayer = L.geoJSON({ type: 'FeatureCollection', features: gjFeatures }, {
                style: (feat) => {
                    if (feat.properties.geometryError || !feat.properties.oktmo) {
                        return { fillColor: '#DC2626', weight: 2, dashArray: '4 4', color: '#991B1B', fillOpacity: 0.45 };
                    }
                    const isSel = lcSelectedOktmo && feat.properties.oktmo === lcSelectedOktmo;
                    return {
                        fillColor: pickColor(vals[feat.properties.oktmo], breaks, false),
                        weight: isSel ? 2.6 : 1.2,
                        color: isSel ? '#0F172A' : '#475569',
                        fillOpacity: isSel ? 0.90 : 0.78,
                    };
                },
                onEachFeature: (feat, layer) => {
                    const ok = feat.properties.oktmo;
                    if (feat.properties.geometryError || !ok) {
                        layer.bindTooltip(`<strong>${escapeHtml(feat.properties.name)}</strong><br>Ошибка сопоставления геометрии`, { sticky: true });
                        return;
                    }
                    const clsObj = ((((lcData.territories || {})[ok] || {}).years || {})[yr] || {}).classes?.[effCid];
                    const areaTxt = clsObj ? ` · ${fmtNum(clsObj.area_km2, 'км²')}` : '';
                    layer.bindTooltip(`<strong>${escapeHtml(feat.properties.name)}</strong><br>${escapeHtml(clsInfo.name)}, доля валидного покрытия: ${fmtNum(vals[ok], '%')}${areaTxt}`, { sticky: true });
                    layer.on('click', () => {
                        lcSelectedOktmo = ok;
                        selectLandCoverTerritory(ok, yr, effCid);
                    });
                },
            }).addTo(lcMap);

            if (badgesEl) {
                badgesEl.innerHTML = `
                    <span class="badge-chip primary">${verTag}</span>
                    <span class="badge-chip">${escapeHtml(clsInfo.name)} (доля валидного покрытия)</span>
                    <span class="badge-chip">Albers Equal-Area · NoData учтён отдельно</span>
                `;
            }
            const items = [...quantileLegend(breaks, '%'), NO_DATA];
            if (gjFeatures.some(f => f.properties.geometryError || !f.properties.oktmo)) items.push(GEOMETRY_ERROR);
            setGeoAtlasMapLegend(lcMap, items);
            if (lcSelectedOktmo) selectLandCoverTerritory(lcSelectedOktmo, yr, effCid);
        }

        if (fitRegion) lcMap.fitBounds(lcData.bounds);
    }

    async function inspectRasterPoint(lat, lon, oktmo = '', munName = '') {
        if (!lcData || !lcRasterLayer) return;
        clearPointInspection();
        const { region, year, classId } = landCoverSelection();
        const controller = lcPointRequest = new AbortController();
        const query = new URLSearchParams({ region, year, lat, lon });
        if (classId !== 'all') query.set('class_id', classId);

        const titleEl = document.getElementById('lc-pt-title');
        const metaEl = document.getElementById('lc-pt-meta');
        const actEl = document.getElementById('lc-pt-actions');
        titleEl.textContent = 'Чтение значения растра…';
        metaEl.replaceChildren();
        try {
            const res = await fetch(`/api/analytics/land-cover/point?${query}`, { signal: controller.signal });
            if (!res.ok) throw new Error('Данные недоступны');
            const pt = await res.json();
            if (controller.signal.aborted) return;
            titleEl.innerHTML = `<span class="legend-swatch" style="background:${escapeHtml(pt.color)};margin-right:8px;"></span>${escapeHtml(pt.class_name)}${pt.class_id ? ` (код ${pt.class_id})` : ''}`;
            metaEl.innerHTML = [
                munName ? `<div><strong>Муниципалитет:</strong> ${escapeHtml(munName)}</div>` : '',
                `<div><strong>Координаты:</strong> ${pt.lat}°, ${pt.lon}°</div>`,
                `<div><strong>Продукт:</strong> ${escapeHtml(pt.product)} · шаг исходных данных ${fmtNum(pt.source_resolution_m, 'м')}</div>`,
                `<div><strong>Точечное значение:</strong> пиксель веб-слоя z=${pt.sample_zoom}, ≈ ${fmtNum(pt.sample_resolution_m, 'м/пикс.')} · ${escapeHtml(pt.source)}</div>`,
            ].join('');
            if (oktmo) {
                const button = document.createElement('button');
                button.className = 'btn btn-sm btn-primary';
                button.textContent = 'Показать статистику муниципалитета';
                button.onclick = () => window.openMunStatsFromRaster(oktmo);
                actEl.replaceChildren(button);
            }
        } catch (err) {
            if (controller.signal.aborted) return;
            titleEl.textContent = 'Ошибка чтения растрового пикселя';
            metaEl.textContent = err.message;
        }
    }

    window.openMunStatsFromRaster = function (oktmo) {
        lcSelectedOktmo = oktmo;
        window.switchLandCoverMode('municipal');
    };

    function selectLandCoverTerritory(oktmo, yr, selectedCid) {
        const t = (lcData.territories || {})[oktmo];
        if (!t) return;
        const yObj = (t.years || {})[yr] || {};
        const selCls = (yObj.classes || {})[selectedCid] || {};
        const clsInfo = ESA_OFFICIAL_CLASSES.find(c => c.code === selectedCid);
        const selName = clsInfo ? clsInfo.name : selectedCid;

        const titleEl = document.getElementById('lc-sel-title');
        const metaEl = document.getElementById('lc-sel-meta');
        const listEl = document.getElementById('lc-sel-classes');
        if (titleEl) titleEl.textContent = `${t.name} (${yr} г.)`;
        if (metaEl) {
            metaEl.innerHTML = `Выбранный класс (<strong>${escapeHtml(selName)}</strong>), доля валидного покрытия: <strong>${fmtNum(selCls.share_pct, '%')}</strong> (${fmtNum(selCls.area_km2, 'км²')})<br>`
                + `Площадь МО: ${fmtNum(t.area_km2, 'км²')} · Валидная площадь: ${fmtNum(yObj.valid_area_km2, 'км²')} (${fmtNum(yObj.valid_coverage_pct, '%')} наблюдаемой площади) · NoData: ${fmtNum(yObj.nodata_km2, 'км²')}`;
        }

        const rows = Object.entries(yObj.classes || {})
            .map(([cid, d]) => {
                const ci = ESA_OFFICIAL_CLASSES.find(c => c.code === cid);
                return { name: ci ? ci.name : cid, color: ci ? ci.color : '#64748b', share: d.share_pct, area: d.area_km2 };
            })
            .filter(x => x.share > 0.1)
            .sort((a, b) => b.share - a.share);

        if (listEl) {
            listEl.innerHTML = rows.length ? rows.slice(0, 6).map(r =>
                `<div style="display:flex;justify-content:space-between;gap:8px;padding:2px 0;"><span><span class="legend-swatch" style="background:${escapeHtml(r.color)};margin-right:6px;"></span>${escapeHtml(r.name)}</span><strong>${fmtNum(r.share, '%')} (${fmtNum(r.area, 'км²')})</strong></div>`
            ).join('') : (yObj.valid_area_km2 > 0 ? 'Классы с долей более 0,1% не обнаружены.' : 'Нет валидного покрытия для расчёта долей.');
        }

        const ctx = document.getElementById('lc-chart');
        if (ctx && typeof Chart !== 'undefined') {
            if (lcChart) lcChart.destroy();
            lcChart = new Chart(ctx.getContext('2d'), {
                type: 'doughnut',
                data: {
                    labels: rows.map(r => `${r.name} (${fmtNum(r.share, '%')})`),
                    datasets: [{ data: rows.map(r => r.area), backgroundColor: rows.map(r => r.color) }],
                },
                options: { responsive: true, maintainAspectRatio: false },
            });
            if (ws) {
                if (rows.length) {
                    ws.attachChartDataTable(
                        ctx,
                        `Земной покров: ${t.name} (${yr} г.)`,
                        rows.map(r => r.name),
                        [
                            { label: 'Площадь, км²', data: rows.map(r => r.area) },
                            { label: 'Доля, %', data: rows.map(r => r.share) },
                        ],
                        { labelHeader: 'Класс покрова' }
                    );
                } else {
                    ws.detachChartDataTable(ctx);
                }
            }
        }
        showLcObjectCard(oktmo, t, yr, selName, selCls);
    }

    // ==================== 3. TERRITORY COMPARISON ====================
    async function initCompareTab() {
        if (compareInitPromise) return compareInitPromise;
        compareInitPromise = (async () => {
            const errEl = document.getElementById('cmp-error');
            try {
                const [rRes, kRes] = await Promise.all([
                    loadHistStats('rostov'),
                    loadHistStats('krasnodar'),
                ]);
                window.GeoAtlasTelemetry?.open('compare');
                const options = [];
                for (const [ok, t] of Object.entries(rRes.territories || {})) options.push({ val: `rostov:${ok}`, label: `Ростовская обл. — ${t.name}` });
                for (const [ok, t] of Object.entries(kRes.territories || {})) options.push({ val: `krasnodar:${ok}`, label: `Краснодарский край — ${t.name}` });
                options.sort((a, b) => a.label.localeCompare(b.label, 'ru'));

                ['cmp-t1', 'cmp-t2', 'cmp-t3'].forEach((id, idx) => {
                    const sel = document.getElementById(id);
                    if (!sel) return;
                    const previous = sel.value;
                    const prefix = idx === 2 ? '<option value="">— Не выбрана —</option>' : '';
                    sel.innerHTML = prefix + options.map(o => `<option value="${escapeHtml(o.val)}">${escapeHtml(o.label)}</option>`).join('');
                    if (previous && options.some(o => o.val === previous)) sel.value = previous;
                    else if (idx === 0 && options.length > 0) sel.value = 'rostov:60601000';
                    else if (idx === 1 && options.length > 1) sel.value = 'rostov:60701000';
                });

                const inds = {...rRes.metadata?.indicators, ...kRes.metadata?.indicators};
                const indSel = document.getElementById('cmp-indicator');
                if (indSel) {
                    const previous = indSel.value;
                    indSel.innerHTML = Object.entries(inds).map(([k, m]) => {
                        const label = formatIndicatorName(k, m);
                        const unitStr = m && m.unit ? ` (${m.unit})` : '';
                        return `<option value="${escapeHtml(k)}">${escapeHtml(label)}${escapeHtml(unitStr)}</option>`;
                    }).join('');
                    if (previous && inds[previous]) indSel.value = previous;
                }
                compareLoaded = true;
                await startComparison();
            } catch (err) {
                compareLoaded = false;
                if (errEl) {
                    errEl.style.display = 'block';
                    errEl.textContent = `Не удалось загрузить справочник территорий для сравнения: ${err.message}`;
                }
            } finally {
                compareInitPromise = null;
            }
        })();
        return compareInitPromise;
    }

    async function runComparison(opts = { syncYears: false }) {
        const seq = ++compareSequence;
        compareRequest?.abort();
        const controller = compareRequest = new AbortController();
        const errEl = document.getElementById('cmp-error');
        const t1 = document.getElementById('cmp-t1')?.value;
        const t2 = document.getElementById('cmp-t2')?.value;
        const t3 = document.getElementById('cmp-t3')?.value;
        const ind = document.getElementById('cmp-indicator')?.value || 'population_avg';
        const yrSel = document.getElementById('cmp-year');
        const items = [t1, t2, t3].filter(Boolean).join(',');

        const requested = opts.year || (!opts.syncYears && yrSel?.value);
        const yrParam = requested ? `&year=${encodeURIComponent(requested)}` : '';
        if (errEl) {
            errEl.style.display = 'block';
            errEl.textContent = 'Обновление сравнения…';
        }
        try {
            const res = await fetch(`/api/analytics/compare?items=${encodeURIComponent(items)}&indicator=${encodeURIComponent(ind)}${yrParam}${versionParam()}`, { signal: controller.signal });
            if (!res.ok) {
                const body = await res.json().catch(() => ({}));
                throw new Error(body.detail || `Ошибка сервера (HTTP ${res.status})`);
            }
            const data = await res.json();
            if (seq !== compareSequence) return;
            if (errEl) errEl.style.display = 'none';

            if (yrSel) {
                const commonYrs = (data.common_years || []).slice().reverse();
                if (commonYrs.length) {
                    const prev = yrSel.value;
                    yrSel.innerHTML = commonYrs.map(y => `<option value="${y}">${y}</option>`).join('');
                    yrSel.value = (!opts.syncYears && commonYrs.map(String).includes(prev)) ? prev : String(data.selected_year || commonYrs[0]);
                    yrSel.disabled = false;
                    if (activeTab === 'compare') syncAnalyticsContextLinks(true);
                } else {
                    yrSel.innerHTML = '<option value="">Нет общих лет</option>';
                    yrSel.disabled = true;
                }
            }

            const wEl = document.getElementById('cmp-warnings');
            const origin = document.getElementById('cmp-origin');
            if (origin) {
                origin.dataset.builtin ||= origin.textContent;
                origin.textContent = ind.startsWith('stat_') ? data.source + ' · № ' + data.version : origin.dataset.builtin;
            }
            const warnings = [...(data.warnings || [])];
            if (!data.common_years || !data.common_years.length) {
                warnings.unshift('У выбранных территорий отсутствуют общие годы с непустыми данными по данному показателю.');
            }
            if (wEl) {
                wEl.innerHTML = warnings.map(w => `<div class="warn-banner">⚠️ ${escapeHtml(w)}</div>`).join('');
            }

            const indLabel = formatIndicatorName(data.indicator || ind, { label: data.indicator_label });
            const suffix = data.unit ? ', ' + data.unit : '';
            field('cmp-unit').textContent = 'Значение' + suffix;
            field('cmp-abs-unit').textContent = 'Разница (абс.)' + suffix;
            const tbody = document.getElementById('cmp-table-body');
            if (tbody) {
                tbody.innerHTML = (data.territories || []).map((t, idx) => `
                    <tr>
                        <td><strong>${escapeHtml(t.name)}</strong>${(t.is_base || idx === 0) ? ' <span class="badge-chip primary">База</span>' : ''}</td>
                        <td>${escapeHtml(t.region_title)}</td>
                        <td>${fmtNum(t.selected_year_value)}</td>
                        <td>${t.abs_diff_vs_first !== null ? fmtNum(t.abs_diff_vs_first) : '—'}</td>
                        <td>${t.pct_diff_vs_first !== null ? `${Number(t.pct_diff_vs_first).toLocaleString('ru-RU')}%` : '—'}</td>
                        <td><a href="/${escapeHtml(t.region)}_quiz_map.html" target="_blank">Открыть карту →</a></td>
                    </tr>
                `).join('');
            }

            if (typeof Chart !== 'undefined') {
                const cmpGrid = document.querySelector('#tab-compare .compare-chart-grid');
                let barTableEl = null;
                const barCtx = document.getElementById('cmp-bar-chart');
                if (barCtx) {
                    if (cmpBarChart) cmpBarChart.destroy();
                    const barLabel = `${indLabel} (${data.selected_year || '—'}, ${data.unit || ''})`;
                    const barLabels = data.territories.map(t => t.name);
                    const barVals = data.territories.map(t => t.selected_year_value);
                    cmpBarChart = new Chart(barCtx.getContext('2d'), {
                        type: 'bar',
                        data: {
                            labels: barLabels,
                            datasets: [{ label: barLabel, data: barVals, backgroundColor: ['#20808a', '#059669', '#D97706'] }],
                        },
                        options: { responsive: true, maintainAspectRatio: false },
                    });
                    if (ws) {
                        barTableEl = ws.attachChartDataTable(
                            barCtx,
                            `Сравнение за ${data.selected_year || '—'} г.: ${indLabel}`,
                            barLabels,
                            [{ label: barLabel, data: barVals }],
                            { labelHeader: 'Территория', anchorEl: cmpGrid }
                        );
                    }
                }
                const lineCtx = document.getElementById('cmp-line-chart');
                const yrs = (data.available_years || []).map(String);
                const colors = ['#20808a', '#059669', '#D97706'];
                if (lineCtx) {
                    if (cmpLineChart) cmpLineChart.destroy();
                    const lineDatasets = data.territories.map((t, i) => ({
                        label: t.name,
                        data: yrs.map(y => t.series[y] ?? null),
                        borderColor: colors[i % colors.length],
                        spanGaps: false,
                        tension: 0.25,
                    }));
                    cmpLineChart = new Chart(lineCtx.getContext('2d'), {
                        type: 'line',
                        data: {
                            labels: yrs,
                            datasets: lineDatasets,
                        },
                        options: { responsive: true, maintainAspectRatio: false },
                    });
                    if (ws) {
                        ws.attachChartDataTable(
                            lineCtx,
                            `Динамика сравниваемых территорий: ${indLabel}`,
                            yrs,
                            lineDatasets,
                            { labelHeader: 'Год', anchorEl: barTableEl || cmpGrid }
                        );
                    }
                }
            }
        } catch (err) {
            if (seq !== compareSequence || err.name === 'AbortError') return;
            if (errEl) {
                errEl.style.display = 'block';
                errEl.textContent = `Ошибка сравнения территорий: ${err.message}`;
            }
        }
    }
    window.runComparison = runComparison;

    // ==================== 4. CSV & PNG EXPORTS ====================
    window.exportAnalyticsCsv = function (mode) {
        let url = `/api/analytics/export/csv?mode=${encodeURIComponent(mode)}${versionParam()}`;
        if (mode === 'historical') {
            const rk = document.getElementById('hist-region')?.value || 'rostov';
            const { indKey, mode: histMode, yrA, yrB } = getHistoricalSlice();
            url += `&region=${encodeURIComponent(rk)}&indicator=${encodeURIComponent(indKey)}&year=${encodeURIComponent(yrA)}`;
            if (histMode === 'diff') url += `&year_b=${encodeURIComponent(yrB)}`;
        } else if (mode === 'land_cover') {
            const rk = document.getElementById('lc-region')?.value || 'rostov';
            const yr = document.getElementById('lc-year')?.value || '2021';
            const cid = document.getElementById('lc-class')?.value || '40';
            url += `&region=${encodeURIComponent(rk)}&year=${encodeURIComponent(yr)}&class_id=${encodeURIComponent(cid)}`;
        } else if (mode === 'compare') {
            const t1 = document.getElementById('cmp-t1')?.value;
            const t2 = document.getElementById('cmp-t2')?.value;
            const t3 = document.getElementById('cmp-t3')?.value;
            const ind = document.getElementById('cmp-indicator')?.value || 'population_avg';
            const yr = document.getElementById('cmp-year')?.value || '2024';
            const items = [t1, t2, t3].filter(Boolean).join(',');
            url += `&items=${encodeURIComponent(items)}&indicator=${encodeURIComponent(ind)}&year=${encodeURIComponent(yr)}`;
        }
        window.location.href = url;
    };

    function projectRingPoints(ring, bounds, boxW, boxH, padX, padY) {
        const southwest = L.CRS.EPSG3857.project(L.latLng(bounds[0]));
        const northeast = L.CRS.EPSG3857.project(L.latLng(bounds[1]));
        const spanX = Math.max(1, northeast.x - southwest.x);
        const spanY = Math.max(1, northeast.y - southwest.y);
        const scale = Math.min(boxW / spanX, boxH / spanY);
        const offsetX = padX + (boxW - spanX * scale) / 2;
        const offsetY = padY + (boxH - spanY * scale) / 2;
        return ring.map(([lon, lat]) => {
            const point = L.CRS.EPSG3857.project(L.latLng(lat, lon));
            return [offsetX + (point.x - southwest.x) * scale, offsetY + (northeast.y - point.y) * scale];
        });
    }

    function drawPolygonGeo(ctx, geom, bounds, boxW, boxH, padX, padY) {
        if (!geom || !geom.coordinates) return;
        const polys = geom.type === 'Polygon' ? [geom.coordinates] : (geom.type === 'MultiPolygon' ? geom.coordinates : []);
        ctx.beginPath();
        for (const poly of polys) {
            for (const ring of poly) {
                const pts = projectRingPoints(ring, bounds, boxW, boxH, padX, padY);
                pts.forEach(([x, y], idx) => (idx === 0 ? ctx.moveTo(x, y) : ctx.lineTo(x, y)));
                ctx.closePath();
            }
        }
    }


    function setWorldCoverExportStatus(message) {
        const element = document.getElementById('lc-export-status');
        element.textContent = message;
        element.hidden = !message;
    }

    async function downloadAnalyticsPng(canvas, filename, signal) {
        const blob = await new Promise(resolve => canvas.toBlob(resolve, 'image/png'));
        if (signal?.aborted) return;
        if (!blob) throw new Error('Не удалось сформировать PNG');
        const link = document.createElement('a');
        link.href = URL.createObjectURL(blob);
        link.download = filename;
        link.click();
        setTimeout(() => URL.revokeObjectURL(link.href), 2000);
    }

    function worldCoverExportView(bounds, width, height, raster) {
        const project = zoom => bounds.map(point => L.CRS.EPSG3857.latLngToPoint(L.latLng(point), zoom));
        const [sw0, ne0] = project(0);
        const fitZoom = Math.ceil(Math.log2(Math.min(width / (ne0.x - sw0.x), height / (sw0.y - ne0.y))));
        const zoom = Math.max(raster.min_native_zoom, Math.min(raster.max_native_zoom, fitZoom));
        const [sw, ne] = project(zoom);
        const size = L.point(ne.x - sw.x, sw.y - ne.y);
        const scale = Math.min(width / size.x, height / size.y);
        return { zoom, start: L.point(sw.x, ne.y), end: L.point(ne.x, sw.y), size, scale };
    }

    async function drawWorldCoverTiles(ctx, selection, view, raster, frame, signal) {
        const { zoom, start, end, size, scale } = view;
        const { x, y, width, height } = frame;
        const tileSize = raster.tile_size_px;
        const tileUrl = worldCoverTiles(selection);
        const marginX = x + (width - size.x * scale) / 2;
        const marginY = y + (height - size.y * scale) / 2;
        const tiles = [];

        // Keep tile colors discrete and clip edge tiles to the export extent.
        ctx.save();
        ctx.beginPath();
        ctx.rect(marginX, marginY, size.x * scale, size.y * scale);
        ctx.clip();
        ctx.imageSmoothingEnabled = false;
        try {
            for (let tx = Math.floor(start.x / tileSize); tx < Math.ceil(end.x / tileSize); tx++) {
                for (let ty = Math.floor(start.y / tileSize); ty < Math.ceil(end.y / tileSize); ty++) {
                    const url = L.Util.template(tileUrl, { z: zoom, x: tx, y: ty });
                    tiles.push(fetch(url, { signal }).then(async res => {
                        if (!res.ok) throw new Error('Тайлы WorldCover недоступны');
                        const image = await createImageBitmap(await res.blob());
                        try {
                            if (signal.aborted) return;
                            const left = Math.round(marginX + (tx * tileSize - start.x) * scale);
                            const top = Math.round(marginY + (ty * tileSize - start.y) * scale);
                            const right = Math.round(marginX + ((tx + 1) * tileSize - start.x) * scale);
                            const bottom = Math.round(marginY + ((ty + 1) * tileSize - start.y) * scale);
                            ctx.drawImage(image, left, top, right - left, bottom - top);
                        } finally {
                            image.close();
                        }
                    }));
                }
            }
            await Promise.all(tiles);
        } finally {
            ctx.restore();
        }
    }

    async function exportWorldCoverPng() {
        const data = lcData;
        const selection = landCoverSelection();
        const { region, year, classId } = selection;
        const raster = data.raster;
        const items = worldCoverLegend(classId);
        const version = year === '2020' ? 'v100' : 'v200';
        lcExportRequest?.abort();
        const controller = lcExportRequest = new AbortController();
        const { signal } = controller;
        setWorldCoverExportStatus('Подготовка растрового PNG…');

        try {
            const canvas = document.createElement('canvas');
            canvas.width = 1200;
            canvas.height = 842;
            const ctx = canvas.getContext('2d');
            const frame = { x: 28, y: 100, width: 1144, height: 590 };
            const view = worldCoverExportView(data.bounds, frame.width, frame.height, raster);
            const meters = raster.native_pixel_size_m
                .map(value => fmtNum(Math.round(value * 2 ** (raster.max_native_zoom - view.zoom))))
                .join('–');

            ctx.fillStyle = '#fff';
            ctx.fillRect(0, 0, canvas.width, canvas.height);
            ctx.clearRect(frame.x, frame.y, frame.width, frame.height);
            const opacity = Number(document.getElementById('lc-opacity')?.value || 80) / 100;
            ctx.globalAlpha = opacity;
            await drawWorldCoverTiles(ctx, selection, view, raster, frame, signal);
            ctx.globalAlpha = 1;
            if (signal.aborted) return;
            ctx.strokeStyle = '#334155';
            ctx.lineWidth = 1;
            for (const feature of data.features || []) {
                drawPolygonGeo(ctx, feature.geojson, data.bounds, frame.width, frame.height, frame.x, frame.y);
                ctx.stroke();
            }
            ctx.strokeStyle = '#cbd5e1';
            ctx.strokeRect(frame.x, frame.y, frame.width, frame.height);

            ctx.fillStyle = '#0f172a';
            ctx.font = 'bold 22px system-ui, sans-serif';
            ctx.fillText(`GeoAtlas — ${data.region_title} · Земной покров`, 28, 34);
            ctx.font = '15px system-ui, sans-serif';
            const classLabel = classId === 'all' ? 'Все 11 классов' : items[0].label;
            ctx.fillText(`ESA WorldCover ${year} ${version} · ${classLabel}`, 28, 58);
            ctx.fillText(`Исходный шаг ${raster.source_resolution_m} м · Тайлы для PNG z=${view.zoom}, ≈ ${meters} м/пикс. · Нативный максимум z=${raster.max_native_zoom}`, 28, 80);

            ctx.font = '14px system-ui, sans-serif';
            items.forEach((item, index) => {
                const x = 28 + (index % 3) * 381;
                const y = 718 + Math.floor(index / 3) * 24;
                ctx.fillStyle = item.color;
                ctx.fillRect(x, y - 12, 14, 14);
                ctx.strokeStyle = '#64748b';
                ctx.strokeRect(x, y - 12, 14, 14);
                ctx.fillStyle = '#0f172a';
                ctx.fillText(item.label, x + 22, y);
            });
            ctx.fillStyle = '#475569';
            ctx.fillText('Подложка CARTO не включена: экспорт содержит собственные тайлы и границы МО.', 28, 806);
            ctx.fillText(`${data.metadata?.attribution || WORLDCOVER_ATTR} · Границы: © OpenStreetMap contributors (ODbL)`, 28, 825);

            await downloadAnalyticsPng(canvas, `geoatlas_worldcover_${region}_${year}_${classId}.png`, signal);
            if (!signal.aborted) setWorldCoverExportStatus('');
        } catch (err) {
            if (signal.aborted) return;
            controller.abort();
            setWorldCoverExportStatus(`Ошибка экспорта PNG. ${err.message}`);
        } finally {
            if (lcExportRequest === controller) lcExportRequest = null;
        }
    }

    window.exportAnalyticsMapPng = async function (tabKey) {
        const isHist = tabKey === 'historical';
        const dataObj = isHist ? histData : lcData;
        if (!dataObj || !dataObj.features) return;
        if (!isHist && lcMode === 'satellite') return exportWorldCoverPng();

        const W = 1200, H = 820;
        const canvas = document.createElement('canvas');
        canvas.width = W;
        canvas.height = H;
        const ctx = canvas.getContext('2d');
        if (!ctx) return;

        // Background
        ctx.fillStyle = '#FFFFFF';
        ctx.fillRect(0, 0, W, H);

        let title = '', subtitle = '', legendItems = [], attrText = '';
        let fillLookup = {};

        if (isHist) {
            const slice = getHistoricalSlice();
            const { mode, yrA, yrB } = slice;
            title = `GeoAtlas — ${histData.region_title}: ${slice.name}`;
            subtitle = mode === 'diff' ? `Сравнение ${yrA} и ${yrB} гг. · Версия: ${slice.version || histData.metadata?.dataset_version || 'v20260928'}` : `Срез за ${yrA} г. · Версия: ${slice.version || histData.metadata?.dataset_version || 'v20260928'}`;
            attrText = `${slice.source} · © OpenStreetMap contributors`;
            for (const [ok, value] of Object.entries(slice.values)) fillLookup[ok] = pickColor(value, slice.breaks, mode === 'diff');
            legendItems = [...historicalLegend(slice.breaks, slice.unit, mode === 'diff'), NO_DATA]
                .map(item => ({ c: item.color, l: item.label }));
        } else {
            const yr = document.getElementById('lc-year')?.value || '2021';
            const cid = landCoverSelection().classId;
            const ver = yr === '2020' ? '2020 v100' : '2021 v200';
            const clsInfo = ESA_OFFICIAL_CLASSES.find(c => c.code === cid);
            title = `GeoAtlas — ${lcData.region_title}: Земной покров (доля валидного покрытия)`;
            subtitle = `${clsInfo ? `${clsInfo.code} — ${clsInfo.name}` : 'Класс 40'} · ESA WorldCover ${ver}`;
            attrText = `© ESA WorldCover project 2020 / 2021 (CC BY 4.0) · © OpenStreetMap contributors`;

            const vals = {};
            for (const [ok, t] of Object.entries(lcData.territories || {})) {
                vals[ok] = ((((t.years || {})[yr] || {}).classes || {})[cid] || {}).share_pct ?? null;
            }
            const breaks = quantileBreaks(Object.values(vals).filter(v => v !== null), 5);
            for (const [ok, v] of Object.entries(vals)) fillLookup[ok] = pickColor(v, breaks, false);
            legendItems = quantileLegend(breaks, '%').map(({ color, label }) => ({ c: color, l: label }));
        }

        // Header
        ctx.fillStyle = '#0F172A';
        ctx.font = 'bold 22px Inter, Arial, sans-serif';
        ctx.fillText(title, 28, 38);
        ctx.fillStyle = '#475569';
        ctx.font = '14px Inter, Arial, sans-serif';
        ctx.fillText(subtitle, 28, 62);

        const padX = 28, padY = 82, boxW = W - 56, boxH = 590;
        ctx.fillStyle = '#F8FAFC';
        ctx.fillRect(padX, padY, boxW, boxH);
        ctx.strokeStyle = '#CBD5E1';
        ctx.lineWidth = 1.5;
        ctx.strokeRect(padX, padY, boxW, boxH);

        const bounds = dataObj.bounds || [[43.3, 36.6], [50.3, 44.3]];

        // Render the municipal thematic layer.
        for (const f of dataObj.features) {
            drawPolygonGeo(ctx, f.geojson, bounds, boxW, boxH, padX, padY);
            ctx.fillStyle = fillLookup[f.oktmo] || '#94a3b8';
            ctx.fill('evenodd');
            ctx.strokeStyle = '#334155';
            ctx.lineWidth = 1;
            ctx.stroke();
        }

        // Legend
        let lx = 28, ly = padY + boxH + 28;
        ctx.font = '12px Inter, Arial, sans-serif';
        for (const item of legendItems) {
            ctx.fillStyle = item.c;
            ctx.fillRect(lx, ly - 11, 14, 14);
            ctx.strokeStyle = '#64748B';
            ctx.strokeRect(lx, ly - 11, 14, 14);
            ctx.fillStyle = '#0F172A';
            ctx.fillText(item.l, lx + 20, ly);
            lx += Math.min(220, ctx.measureText(item.l).width + 38);
            if (lx > W - 180) { lx = 28; ly += 22; }
        }

        // Attribution footer
        ctx.fillStyle = '#64748B';
        ctx.font = '11.5px Inter, Arial, sans-serif';
        ctx.fillText(`Источники и лицензии: ${attrText}`, 28, H - 20);

        await downloadAnalyticsPng(canvas, `geoatlas_${tabKey}_${dataObj.region}.png`);
    };

    const ws = window.GeoAtlasWorkspace || null;
    let _anInitialized = false;

    function getActiveAnalyticsTab() { return activeTab; }

    function syncAnalyticsContextLinks(saveToHistory = false) {
        const tab = getActiveAnalyticsTab();
        if (tab === 'timeline') return;
        if (tab === 'compare') compareContext();
        const isLc = tab === 'land-cover';
        const comparing = tab === 'compare';
        const region = comparing ? context.get('region') : isLc
            ? (document.getElementById('lc-region')?.value || 'rostov')
            : (document.getElementById('hist-region')?.value || 'rostov');
        const oktmo = comparing ? context.get('oktmo') : isLc ? (lcSelectedOktmo || '') : (histSelectedOktmo || '');
        const ind = comparing ? context.get('indicator') : isLc
            ? (document.getElementById('lc-class')?.value ? `${document.getElementById('lc-class').value}:share` : '')
            : (document.getElementById('hist-indicator')?.value || '');
        const year = comparing ? context.get('year') : isLc
            ? (document.getElementById('lc-year')?.value || '')
            : (getCurrentHistState().yrA || '');

        if (_anInitialized && tab !== 'compare') remember(isLc ? {region,oktmo} : {region,oktmo,indicator:ind,year});
        const version = !isLc && (context.get('version') ||
            (histData?.metadata.indicators[ind]?.imported && histData.metadata.indicators[ind].dataset_version));
        const tlLink = document.getElementById('an-open-timeline');
        const stLink = document.getElementById('an-open-studio');
        const labLink = document.getElementById('an-open-lab');
        if (ws?.context) {
            if (tlLink) tlLink.href = ws.context.buildUrl('/timeline', { version,region, oktmo, indicator: isLc ? '' : ind, year: isLc ? '' : year });
            if (stLink) stLink.href = ws.context.buildUrl('/studio', { version,region, oktmo, source: isLc ? 'landcover' : 'history', indicator: ind, year });
            if (labLink) labLink.href = ws.context.buildUrl('/laboratory', { region, oktmo, layer: isLc ? 'worldcover' : 'stats', indicator: isLc ? '' : ind, year });
            if (saveToHistory && _anInitialized && !version && !context.has('assignment')) {
                const label = (isLc ? lcData?.territories?.[oktmo]?.name : histData?.territories?.[oktmo]?.name) || '';
                ws.context.save({
                    region,
                    oktmo,
                    indicator: isLc ? '' : ind,
                    year: year || undefined,
                    tab,
                    module: 'analytics',
                    label,
                    path: ws.context.buildUrl('/analytics', { region, oktmo, tab, indicator: isLc ? '' : ind, year }),
                });
            }
        }
    }

    function clearHistObjectCard() {
        const el = document.getElementById('an-hist-object-card');
        if (ws && el) ws.showObjectCard(el, null);
    }

    function clearLcObjectCard() {
        const el = document.getElementById('an-lc-object-card');
        if (ws && el) ws.showObjectCard(el, null);
    }

    function showHistObjectCard(oktmo, t, vA, mode, yrA, yrB, vB, unit, indName) {
        const el = document.getElementById('an-hist-object-card');
        if (!ws || !el || !t || !histData) return;
        if (_anInitialized) ws.state.save('analytics', { oktmo });
        const region = histData.region || document.getElementById('hist-region')?.value || 'rostov';
        const metrics = {};
        if (mode === 'diff') {
            const diff = (vA !== null && vA !== undefined && vB !== null && vB !== undefined) ? (vA - vB) : null;
            metrics[`${indName} (${yrB}→${yrA})`] = diff !== null ? `${diff > 0 ? '+' : ''}${fmtNum(diff, unit)}` : 'Нет данных';
        } else {
            metrics[`${indName} (${yrA})`] = fmtNum(vA, unit);
        }
        metrics['Площадь МО'] = fmtNum(t.area_km2, 'км²');
        ws.showObjectCard(el, {
            id: oktmo,
            oktmo,
            name: t.name,
            region,
            type_label: t.mun_type || 'Муниципалитет',
            metrics,
        }, {
            capabilities: { passport: true, laboratory: true, analytics: false, terrain3d: true, studio: true, timeline: true },
            indicator: document.getElementById('hist-indicator')?.value || '',
            year: yrA,
            source: 'history',
            onClose: () => {
                histSelectedOktmo = null;
                if (ws) ws.state.save('analytics', { oktmo: '' });
                syncAnalyticsContextLinks(false);
                renderHistoricalMap(true);
            },
        });
        syncAnalyticsContextLinks(true);
    }

    function showLcObjectCard(oktmo, t, yr, selName, selCls) {
        const el = document.getElementById('an-lc-object-card');
        if (!ws || !el || !t || !lcData) return;
        const region = lcData.region || document.getElementById('lc-region')?.value || 'rostov';
        const lcClass = document.getElementById('lc-class')?.value || '';
        ws.showObjectCard(el, {
            id: oktmo,
            oktmo,
            name: t.name,
            region,
            type_label: `${selName} (${yr})`,
            metrics: {
                'Доля покрытия': fmtNum(selCls.share_pct, '%'),
                'Площадь класса': fmtNum(selCls.area_km2, 'км²'),
                'Площадь МО': fmtNum(t.area_km2, 'км²'),
            },
        }, {
            capabilities: { passport: true, laboratory: true, analytics: false, terrain3d: true, studio: true, timeline: true },
            source: 'landcover',
            indicator: lcClass ? `${lcClass}:share` : '',
            year: yr,
            layer: 'worldcover',
            onClose: () => {
                lcSelectedOktmo = null;
                syncAnalyticsContextLinks(false);
                renderLandCoverView(false);
            },
        });
        syncAnalyticsContextLinks(true);
    }

    function setupAnalyticsWorkspace() {
        if (!ws) return;
        document.querySelectorAll('.an-toggle').forEach(button => {
            button.onclick = () => {
                const grid = button.closest('.workspace-grid');
                const closed = grid.classList.toggle('panel-closed');
                grid.querySelectorAll('.an-toggle').forEach(toggle => {
                    toggle.textContent = closed ? 'Показать панель' : 'Скрыть панель';
                    toggle.setAttribute('aria-expanded', String(!closed));
                });
            };
        });
        const resizeMaps = new ResizeObserver(entries => {
            for (const {target} of entries) {
                if (!target.clientWidth) continue;
                const map = target.id === 'hist-map' ? histMap : lcMap;
                map?.invalidateSize({animate: false, debounceMoveend: true});
            }
        });
        for (const id of ['hist-map', 'lc-map']) resizeMaps.observe(field(id));
        for (const [id, mode] of [['stat', 'historical'], ['cmp', 'compare']]) {
            ws.mountExportMenu(field('an-' + id + '-export'), [
                {id: 'csv', label: 'CSV таблицы', onClick: () => window.exportAnalyticsCsv(mode)},
            ], {label: 'Экспорт'});
        }
        ws.mountSearch(document.getElementById('an-hist-ws-search'), {
            getRegion: () => document.getElementById('hist-region')?.value || 'rostov',
            placeholder: 'Поиск муниципалитета или центра…',
            onSelect: async (item) => {
                const regSel = document.getElementById('hist-region');
                if (item.region && regSel && regSel.value !== item.region) {
                    regSel.value = item.region;
                    await loadHistoricalRegion();
                }
                if (histMap) ws.adaptMap(histMap).focus(item);
                if (item.oktmo && (histData?.territories || {})[item.oktmo]) {
                    histSelectedOktmo = item.oktmo;
                    renderHistoricalMap(true);
                    if (histMap) ws.adaptMap(histMap).focus(item);
                } else {
                    ws.showObjectCard(document.getElementById('an-hist-object-card'), item, {
                        capabilities: { passport: Boolean(item.oktmo), laboratory: true, analytics: false, terrain3d: Boolean(item.oktmo) },
                    });
                }
            },
        });

        ws.mountExportMenu(document.getElementById('an-hist-ws-export'), [
            { id: 'csv', label: 'CSV таблицы', onClick: () => window.exportAnalyticsCsv('historical') },
            { id: 'png', label: 'PNG-экспорт карты', onClick: () => window.exportAnalyticsMapPng('historical') },
        ], { label: 'Экспорт' });

        ws.bindFullscreen(
            document.getElementById('hist-ws-fullscreen'),
            document.getElementById('hist-ws-stage'),
            { getMap: () => histMap, labelIdle: '⛶ На весь экран', labelActive: '✕ Свернуть' }
        );

        document.getElementById('hist-ws-reset-extent')?.addEventListener('click', () => {
            if (histMap && histData?.bounds) histMap.fitBounds(histData.bounds);
        });

        ws.mountSearch(document.getElementById('an-lc-ws-search'), {
            getRegion: () => document.getElementById('lc-region')?.value || 'rostov',
            placeholder: 'Поиск муниципалитета по покрову…',
            onSelect: async (item) => {
                const lcSel = document.getElementById('lc-region');
                if (item.region && lcSel && lcSel.value !== item.region) {
                    lcSel.value = item.region;
                    await loadLandCoverRegion();
                }
                if (item.oktmo) lcSelectedOktmo = item.oktmo;
                renderLandCoverView(false);
                if (lcMap) ws.adaptMap(lcMap).focus(item);
                if (!item.oktmo) {
                    ws.showObjectCard(document.getElementById('an-lc-object-card'), item, {
                        capabilities: { passport: false, laboratory: true, analytics: false, terrain3d: false },
                    });
                }
            },
        });

        ws.mountExportMenu(document.getElementById('an-lc-ws-export'), [
            { id: 'csv', label: 'CSV муниципальной статистики', onClick: () => window.exportAnalyticsCsv('land_cover') },
            { id: 'png', label: 'PNG-экспорт карты', onClick: () => window.exportAnalyticsMapPng('land_cover') },
        ], { label: 'Экспорт' });

        ws.bindFullscreen(
            document.getElementById('lc-ws-fullscreen'),
            document.getElementById('lc-ws-stage'),
            { getMap: () => lcMap, labelIdle: '⛶ На весь экран', labelActive: '✕ Свернуть' }
        );

        document.getElementById('lc-ws-reset-extent')?.addEventListener('click', () => {
            if (lcMap && lcData?.bounds) lcMap.fitBounds(lcData.bounds);
        });

        const resetHandler = async () => {
            ws.state.reset('analytics');
            histSelectedOktmo = null;
            lcSelectedOktmo = null;
            pendingInitialOktmo = null;
            clearHistObjectCard();
            clearLcObjectCard();
            const regSel = document.getElementById('hist-region');
            const lcRegSel = document.getElementById('lc-region');
            const modeSel = document.getElementById('hist-mode');
            if (regSel) regSel.value = 'rostov';
            if (lcRegSel) lcRegSel.value = 'rostov';
            if (modeSel) modeSel.value = 'single';
            await loadHistoricalRegion();
            if (lcData) await loadLandCoverRegion();
        };
        document.getElementById('hist-ws-reset-state')?.addEventListener('click', resetHandler);
        document.getElementById('lc-ws-reset-state')?.addEventListener('click', resetHandler);
    }

    document.addEventListener('DOMContentLoaded', () => {
        if (ws) {
            ws.mountAssignmentBackLink(document.querySelector('.section-header'), {
                id: 'an-assignment-back',
                className: 'btn btn-sm ga-assignment-back',
            });
        }
        const params = new URLSearchParams(window.location.search);
        const qClass = (params.get('class_id') || '').trim();
        const ctxRes = ws?.context
            ? ws.context.resolve('analytics', { defaults: { region: 'rostov', tab: 'historical' } })
            : { context: { region: (params.get('region') || 'rostov').trim().toLowerCase(), oktmo: (params.get('oktmo') || '').trim(), tab: (params.get('tab') || '').trim().toLowerCase(), indicator: (params.get('indicator') || '').trim() }, notice: null };
        if (ws && ctxRes.notice) {
            ws.showContextBanner(document.getElementById('an-ctx-banner'), ctxRes.notice);
        }
        const qRegion = ctxRes.context.region || 'rostov';
        const qOktmo = ctxRes.context.oktmo || '';
        const qTab = params.get('tab') || ctxRes.context.tab || '';
        const qInd = ctxRes.context.indicator || '';
        const qYear = ctxRes.context.year || '';

        const overrides = {};
        if (qRegion === 'rostov' || qRegion === 'krasnodar') overrides.region = qRegion;
        if (/^\d{8}$/.test(qOktmo)) overrides.oktmo = qOktmo;
        if (['overview','statistics','timeline','historical','land-cover','compare'].includes(qTab)) overrides.tab = qTab;
        else if (qOktmo || qInd) overrides.tab = 'historical';
        if (qInd) overrides.indicator = qInd;

        const restored = ws ? ws.state.load('analytics', { region: 'rostov', tab: 'historical' }, overrides) : { region: qRegion || 'rostov', ...overrides };

        const regSel = document.getElementById('hist-region');
        const lcRegSel = document.getElementById('lc-region');
        const effRegion = (restored.region === 'rostov' || restored.region === 'krasnodar') ? restored.region : 'rostov';
        if (regSel) regSel.value = effRegion;
        if (lcRegSel) lcRegSel.value = effRegion;
        if (restored.mode && document.getElementById('hist-mode')) {
            const mSel = document.getElementById('hist-mode');
            if (restored.mode === 'single' || restored.mode === 'diff') mSel.value = restored.mode;
        }
        if (/^\d{8}$/.test(restored.oktmo || '')) {
            pendingInitialOktmo = restored.oktmo;
        }
        setupAnalyticsWorkspace();
        ws?.watchStatistics?.(async () => {
            if (compareInitPromise) await compareInitPromise;
            for (const key of Object.keys(histRegionCache)) delete histRegionCache[key];
            pendingInitialOktmo = histSelectedOktmo;
            await loadHistoricalRegion();
            if (compareLoaded) await initCompareTab();
        });
        const effTab = location.pathname === '/timeline' ? 'timeline' : restored.tab || 'historical';
        field('an-filter').oninput = () => renderTerritories(getHistoricalSlice());
        field('an-territory').onchange = e => {
            histSelectedOktmo = e.target.value || null;
            renderHistoricalMap(true);
            syncAnalyticsContextLinks(true);
        };
        for (const id of ['an-open-timeline','tl-analytics','tl-top-analytics']) {
            field(id).onclick = e => {
                if (e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
                e.preventDefault();
                window.switchAnalyticsTab(id === 'an-open-timeline' ? 'tab-timeline' : 'tab-historical');
            };
        }
        if (effTab === 'timeline') {
            _anInitialized = true;
            pendingInitialOktmo = null;
            window.switchAnalyticsTab('tab-timeline');
            return;
        }
        if (!context.has('region')) context.set('region',effRegion);
        if (!context.has('indicator') && qInd) context.set('indicator',qInd);
        if (!context.has('oktmo') && qOktmo) context.set('oktmo',qOktmo);
        loadHistoricalRegion().then(() => {
            const effInd = qInd || restored.indicator || '';
            if (effInd) {
                const indSel = document.getElementById('hist-indicator');
                if (effInd.startsWith('stat_') && context.has('version') && !histData?.metadata.indicators[effInd]) {
                    ws?.showContextBanner('an-ctx-banner', {code:'invalid_version',message:'Запрошенная версия недоступна на этих границах. Проверьте выбранный показатель.'});
                }
                if (indSel && Array.from(indSel.options).some(o => o.value === effInd)) {
                    indSel.value = effInd;
                    onHistoricalIndicatorChange();
                }
            }
            if (qYear && histData) {
                const yrIdx = histYears.findIndex(y => String(y) === String(qYear));
                const slider = document.getElementById('hist-year-idx');
                if (yrIdx >= 0 && slider) {
                    slider.value = String(yrIdx);
                    renderHistoricalYearPills();
                    renderHistoricalMap();
                } else if (!ctxRes.notice) {
                    ws?.showContextBanner('an-ctx-banner', {
                        code: 'invalid_year', message: 'Для выбранного показателя нет данных за запрошенный год. Проверьте год на шкале.'
                    });
                }
            } else if (!qInd && Number.isFinite(Number(restored.yearIdx))) {
                const slider = document.getElementById('hist-year-idx');
                if (slider && Number(restored.yearIdx) >= 0 && Number(restored.yearIdx) <= Number(slider.max)) {
                    slider.value = String(restored.yearIdx);
                    renderHistoricalYearPills();
                    renderHistoricalMap();
                }
            }
            _anInitialized = true;
            syncAnalyticsContextLinks(true);
            ['hist-region', 'hist-indicator', 'hist-year-idx', 'lc-region', 'lc-class', 'lc-year'].forEach((id) => {
                document.getElementById(id)?.addEventListener('change', () => syncAnalyticsContextLinks(true));
            });
            document.querySelectorAll('.tab-btn[data-an-tab]').forEach((btn) => {
                btn.addEventListener('click', () => setTimeout(() => syncAnalyticsContextLinks(false), 0));
            });
        });
        if (effTab === 'land-cover') {
            window.switchAnalyticsTab('tab-land-cover');
            if (qClass) {
                setTimeout(() => {
                    const clsSel = document.getElementById('lc-class');
                    if (clsSel && Array.from(clsSel.options).some(o => o.value === qClass)) {
                        clsSel.value = qClass;
                        window.onLandCoverParamChange();
                    }
                }, 400);
            }
        } else if (['compare','overview','statistics'].includes(effTab)) {
            window.switchAnalyticsTab('tab-' + effTab);
        }
    });

    document.addEventListener('change', event => {
        if (!event.isTrusted || !['lc-class', 'lc-year', 'lc-opacity'].includes(event.target?.id)) return;
        window.GeoAtlasTelemetry?.toggle(`land-cover:${document.getElementById('lc-region')?.value || 'rostov'}:${event.target.id}`);
    });
    document.addEventListener('click', event => {
        if (!event.isTrusted || !['lc-mode-mun-btn', 'lc-mode-sat-btn'].includes(event.target?.id)) return;
        window.GeoAtlasTelemetry?.toggle(`land-cover:${document.getElementById('lc-region')?.value || 'rostov'}:mode`);
    });

    window.addEventListener('pagehide', () => {
        pageAbort.abort();
        histFetchSeq++;
        lcRegionRequest?.abort();
        lcPointRequest?.abort();
        lcExportRequest?.abort();
        compareRequest?.abort();
        [histChart, lcChart, cmpBarChart, cmpLineChart].forEach((c) => {
            if (c) try { c.destroy(); } catch (_) {}
        });
        histChart = lcChart = cmpBarChart = cmpLineChart = null;
        if (ws) {
            ['hist-chart', 'lc-chart', 'cmp-bar-chart', 'cmp-line-chart'].forEach((id) => ws.detachChartDataTable(id));
        }
        try { histMap?.remove(); } catch (_) {}
        try { lcMap?.remove(); } catch (_) {}
        histMap = lcMap = null;
    }, { once: true });
})();
