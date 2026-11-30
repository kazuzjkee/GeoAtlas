(function () {
    'use strict';

    const PALETTE = ['#dbeafe', '#93c5fd', '#3b82f6', '#1d4ed8', '#1e3a8a'];
    const DIFF_POS = ['#d1fae5', '#6ee7b7', '#10b981', '#047857'];
    const DIFF_NEG = ['#fee2e2', '#fca5a5', '#ef4444', '#b91c1c'];
    const CARTO_ATTR = '&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener noreferrer">OpenStreetMap</a> contributors &copy; <a href="https://carto.com/attributions" target="_blank" rel="noopener noreferrer">CARTO</a>';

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
    let lcPointSeq = 0;

    let cmpBarChart = null;
    let cmpLineChart = null;
    let compareLoaded = false;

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

    function updateMapTileThemes(theme) {
        const style = theme === 'dark' ? 'dark_all' : 'light_all';
        [histTileLayer, lcTileLayer].forEach(layer => {
            if (layer && typeof layer.setUrl === 'function') {
                layer.setUrl(`/tiles/carto/${style}/{z}/{x}/{y}.png`);
            }
        });
    }

    window.addEventListener('geoatlas:theme-change', (e) => {
        updateMapTileThemes((e.detail && e.detail.theme) || 'light');
    });

    window.toggleMobileParams = function (panelId) {
        const el = document.getElementById(panelId);
        if (el) el.classList.toggle('collapsed-mobile');
    };

    const _trackedModes = new Set();
    window.switchAnalyticsTab = function (tabId) {
        document.querySelectorAll('[data-an-tab]').forEach(b => b.classList.toggle('active', b.dataset.anTab === tabId));
        ['tab-historical', 'tab-land-cover', 'tab-compare'].forEach(id => {
            const el = document.getElementById(id);
            if (el) el.style.display = id === tabId ? 'block' : 'none';
        });
        const modeKey = tabId.replace('tab-', '');
        if (!_trackedModes.has(modeKey)) {
            _trackedModes.add(modeKey);
            fetch('/api/telemetry/event', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ event_type: 'analytics_mode', target: modeKey }),
            }).catch(() => {});
        }
        if (tabId === 'tab-historical' && histMap) setTimeout(() => histMap.invalidateSize(), 60);
        if (tabId === 'tab-land-cover') {
            if (!lcData) loadLandCoverRegion();
            else if (lcMap) setTimeout(() => lcMap.invalidateSize(), 60);
        }
        if (tabId === 'tab-compare' && !compareLoaded) initCompareTab();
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
        return `${Number(v).toLocaleString('ru-RU', { maximumFractionDigits: 2 })}${unit ? ' ' + unit : ''}`;
    }

    // ==================== 1. HISTORICAL MAPS ====================
    async function loadHistoricalRegion() {
        const seq = ++histFetchSeq;
        const rk = document.getElementById('hist-region')?.value || 'rostov';
        const res = await fetch(`/api/analytics/historical?region=${encodeURIComponent(rk)}`);
        if (!res.ok || seq !== histFetchSeq) return;
        histData = await res.json();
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

    function renderHistoricalMap() {
        if (!histData || !histYears.length) return;
        const { indKey, mode, yrA, yrB } = getCurrentHistState();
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

        const vals = {};
        let missingCount = 0;
        for (const [ok, t] of Object.entries(histData.territories || {})) {
            const s = ((t.indicators || {})[indKey] || {}).series || {};
            const vA = s[String(yrA)];
            if (mode === 'diff') {
                const vB = s[String(yrB)];
                vals[ok] = (vA !== null && vA !== undefined && vB !== null && vB !== undefined) ? (vA - vB) : null;
            } else {
                vals[ok] = (vA !== null && vA !== undefined) ? vA : null;
            }
            if (vals[ok] === null) missingCount++;
        }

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

        const numList = Object.values(vals).filter(v => v !== null);
        const breaks = mode === 'diff'
            ? [Math.min(0, ...(numList.length ? numList : [0])) / 2, Math.max(0, ...(numList.length ? numList : [0])) / 2]
            : quantileBreaks(numList, 5);

        if (!histMap) {
            histMap = L.map('hist-map', { attributionControl: true });
            histTileLayer = L.tileLayer(`/tiles/carto/${currentTileStyle()}/{z}/{x}/{y}.png`, {
                maxZoom: 14,
                attribution: CARTO_ATTR,
            }).addTo(histMap);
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
                    selectHistoricalTerritory(ok, feat.properties.name, indKey, yrA, yrB, mode, unit, indName);
                });
            },
        }).addTo(histMap);

        if (histData.bounds) histMap.fitBounds(histData.bounds);

        if (histSelectedOktmo && (histData.territories || {})[histSelectedOktmo]) {
            selectHistoricalTerritory(histSelectedOktmo, '', indKey, yrA, yrB, mode, unit, indName);
        }

        const leg = document.getElementById('hist-legend');
        if (leg) {
            if (mode === 'diff') {
                leg.innerHTML = `
                    <span class="legend-item"><span class="legend-swatch" style="background:${DIFF_NEG[3]}"></span>Снижение</span>
                    <span class="legend-item"><span class="legend-swatch" style="background:#e2e8f0"></span>Без изменений</span>
                    <span class="legend-item"><span class="legend-swatch" style="background:${DIFF_POS[3]}"></span>Рост</span>
                    <span class="legend-item"><span class="legend-swatch" style="background:#94a3b8"></span>Нет данных (null)</span>
                `;
            } else {
                const labels = breaks.length ? [
                    `≤ ${fmtNum(breaks[0])}`,
                    `≤ ${fmtNum(breaks[1])}`,
                    `≤ ${fmtNum(breaks[2])}`,
                    `≤ ${fmtNum(breaks[3])}`,
                    `> ${fmtNum(breaks[3])}`,
                ] : [];
                leg.innerHTML = labels.map((l, i) =>
                    `<span class="legend-item"><span class="legend-swatch" style="background:${PALETTE[i]}"></span>${escapeHtml(l)}</span>`
                ).join('') + `<span class="legend-item"><span class="legend-swatch" style="background:#94a3b8"></span>Нет данных (null)</span>`;
            }
        }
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

        const yrs = histYears.map(String);
        const ctx = document.getElementById('hist-chart');
        if (ctx && typeof Chart !== 'undefined') {
            if (histChart) histChart.destroy();
            histChart = new Chart(ctx.getContext('2d'), {
                type: 'line',
                data: {
                    labels: yrs,
                    datasets: [{
                        label: `${t.name} — ${indName}${unit ? ` (${unit})` : ''}`,
                        data: yrs.map(y => series[y] ?? null),
                        borderColor: '#2563EB',
                        backgroundColor: 'rgba(37,99,235,0.12)',
                        fill: true,
                        spanGaps: false,
                        tension: 0.25,
                    }],
                },
                options: { responsive: true, maintainAspectRatio: false },
            });
        }
    }

    // ==================== 2. LAND COVER (MUNICIPAL + SATELLITE RASTER) ====================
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
        if (!isSat && lcSelectedOktmo && lcData && (lcData.territories || {})[lcSelectedOktmo]) {
            const yr = document.getElementById('lc-year')?.value || '2021';
            const cid = document.getElementById('lc-class')?.value || '40';
            selectLandCoverTerritory(lcSelectedOktmo, yr, cid === 'all' ? '40' : cid);
        }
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

        if (!lcRegionCache[rk]) {
            const res = await fetch(`/api/analytics/land-cover?region=${encodeURIComponent(rk)}`);
            if (!res.ok) {
                if (warnEl) warnEl.textContent = 'Набор данных ESA WorldCover 10m пока недоступен на сервере.';
                return;
            }
            lcRegionCache[rk] = await res.json();
        }
        if (seq !== lcFetchSeq) return;
        lcData = lcRegionCache[rk];
        lcSelectedOktmo = null;

        const meta = lcData.metadata || {};
        if (warnEl) warnEl.textContent = meta.methodology_warning || '';
        const srcEl = document.getElementById('lc-source-box');
        if (srcEl) {
            srcEl.innerHTML = [
                `<div><strong>Источник:</strong> ${escapeHtml(meta.attribution || 'ESA WorldCover 10m')}</div>`,
                `<div><strong>Лицензия:</strong> ${escapeHtml(meta.license || 'CC BY 4.0')} · <strong>Разрешение:</strong> 10 м</div>`,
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
        renderLandCoverView();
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
            lcTileLayer = L.tileLayer(`/tiles/carto/${currentTileStyle()}/{z}/{x}/{y}.png`, {
                maxZoom: 15,
                attribution: CARTO_ATTR,
            }).addTo(lcMap);
            lcMap.on('click', (e) => {
                if (lcMode === 'satellite') inspectRasterPoint(e.latlng.lat, e.latlng.lng);
            });
        }
    }

    function renderLandCoverView() {
        if (!lcData) return;
        ensureLcMap();
        if (lcGeoLayer) { lcMap.removeLayer(lcGeoLayer); lcGeoLayer = null; }
        if (lcRasterLayer) { lcMap.removeLayer(lcRasterLayer); lcRasterLayer = null; }

        const yr = document.getElementById('lc-year')?.value || '2021';
        const cid = document.getElementById('lc-class')?.value || (lcMode === 'satellite' ? 'all' : '40');
        const verTag = yr === '2020' ? 'ESA WorldCover 2020 v100' : 'ESA WorldCover 2021 v200';
        const badgesEl = document.getElementById('lc-status-badges');

        if (lcMode === 'satellite') {
            const clsQuery = cid && cid !== 'all' ? `?class_id=${encodeURIComponent(cid)}` : '';
            const opacityPct = Number(document.getElementById('lc-opacity')?.value || 80);
            lcRasterLayer = L.tileLayer(`/api/analytics/land-cover/tiles/${encodeURIComponent(yr)}/{z}/{x}/{y}.png${clsQuery}`, {
                minZoom: 6,
                maxNativeZoom: 11,
                maxZoom: 15,
                opacity: opacityPct / 100,
                attribution: '© ESA WorldCover (CC BY 4.0)',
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
                        color: isSel ? '#2563EB' : '#1E293B',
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
                badgesEl.innerHTML = `
                    <span class="badge-chip primary">${verTag}</span>
                    <span class="badge-chip">${clsInfo ? `${clsInfo.code} — ${escapeHtml(clsInfo.name)}` : 'Все 11 классов WorldCover'}</span>
                    <span class="badge-chip">Разрешение: 10 м · CC BY 4.0</span>
                `;
            }
            const leg = document.getElementById('lc-legend');
            if (leg) {
                const items = clsInfo ? [clsInfo] : ESA_OFFICIAL_CLASSES;
                leg.innerHTML = items.map(c =>
                    `<span class="legend-item"><span class="legend-swatch" style="background:${c.color}"></span>${c.code} — ${escapeHtml(c.name)}</span>`
                ).join('');
            }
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
                    layer.bindTooltip(`<strong>${escapeHtml(feat.properties.name)}</strong><br>${escapeHtml(clsInfo.name)}: ${fmtNum(vals[ok], '%')}${areaTxt}`, { sticky: true });
                    layer.on('click', () => {
                        lcSelectedOktmo = ok;
                        selectLandCoverTerritory(ok, yr, effCid);
                    });
                },
            }).addTo(lcMap);

            if (badgesEl) {
                badgesEl.innerHTML = `
                    <span class="badge-chip primary">${verTag}</span>
                    <span class="badge-chip">${escapeHtml(clsInfo.name)} (доля в площади МО)</span>
                    <span class="badge-chip">Albers Equal-Area · NoData учтён отдельно</span>
                `;
            }
            const leg = document.getElementById('lc-legend');
            if (leg && breaks.length) {
                const labels = [`≤ ${fmtNum(breaks[0])}%`, `≤ ${fmtNum(breaks[1])}%`, `≤ ${fmtNum(breaks[2])}%`, `≤ ${fmtNum(breaks[3])}%`, `> ${fmtNum(breaks[3])}%`];
                leg.innerHTML = labels.map((l, i) => `<span class="legend-item"><span class="legend-swatch" style="background:${PALETTE[i]}"></span>${l}</span>`).join('')
                    + `<span class="legend-item"><span class="legend-swatch" style="background:#94a3b8"></span>Нет данных</span>`;
            }
        }

        if (lcData.bounds) lcMap.fitBounds(lcData.bounds);
    }

    async function inspectRasterPoint(lat, lon, oktmo = '', munName = '') {
        const seq = ++lcPointSeq;
        const yr = document.getElementById('lc-year')?.value || '2021';
        const titleEl = document.getElementById('lc-pt-title');
        const metaEl = document.getElementById('lc-pt-meta');
        const actEl = document.getElementById('lc-pt-actions');
        if (titleEl) titleEl.textContent = 'Чтение значения растра...';

        try {
            const res = await fetch(`/api/analytics/land-cover/point?year=${encodeURIComponent(yr)}&lat=${encodeURIComponent(lat)}&lon=${encodeURIComponent(lon)}`);
            if (!res.ok || seq !== lcPointSeq) return;
            const pt = await res.json();
            if (titleEl) {
                titleEl.innerHTML = `<span class="legend-swatch" style="background:${escapeHtml(pt.color)};margin-right:8px;"></span>${escapeHtml(pt.class_name)}${pt.class_id ? ` (код ${pt.class_id})` : ''}`;
            }
            if (metaEl) {
                metaEl.innerHTML = [
                    munName ? `<div><strong>Муниципалитет:</strong> ${escapeHtml(munName)}</div>` : '',
                    `<div><strong>Координаты:</strong> ${pt.lat}°, ${pt.lon}°</div>`,
                    `<div><strong>Продукт:</strong> ${escapeHtml(pt.product)} · <strong>Версия:</strong> ${escapeHtml(pt.version)}</div>`,
                    `<div><strong>Разрешение:</strong> ${escapeHtml(pt.resolution)} · <strong>Источник:</strong> ${escapeHtml(pt.source)}</div>`,
                ].join('');
            }
            if (actEl) {
                actEl.innerHTML = oktmo
                    ? `<button type="button" class="btn btn-sm btn-primary" onclick="openMunStatsFromRaster('${escapeHtml(oktmo)}')">📊 Показать статистику муниципалитета</button>`
                    : '';
            }
        } catch (err) {
            if (titleEl) titleEl.textContent = 'Ошибка чтения растрового пикселя';
            if (metaEl) metaEl.textContent = err.message;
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
            metaEl.innerHTML = `Выбранный класс (<strong>${escapeHtml(selName)}</strong>): <strong>${fmtNum(selCls.share_pct, '%')}</strong> (${fmtNum(selCls.area_km2, 'км²')})<br>`
                + `Общая площадь: ${fmtNum(t.area_km2, 'км²')} · Валидное покрытие: ${fmtNum(yObj.valid_coverage_pct, '%')} · NoData: ${fmtNum(yObj.nodata_km2 ?? 0, 'км²')}`;
        }

        const rows = Object.entries(yObj.classes || {})
            .map(([cid, d]) => {
                const ci = ESA_OFFICIAL_CLASSES.find(c => c.code === cid);
                return { name: ci ? ci.name : cid, color: ci ? ci.color : '#64748b', share: d.share_pct, area: d.area_km2 };
            })
            .filter(x => x.share > 0.1)
            .sort((a, b) => b.share - a.share);

        if (listEl) {
            listEl.innerHTML = rows.slice(0, 6).map(r =>
                `<div style="display:flex;justify-content:space-between;gap:8px;padding:2px 0;"><span><span class="legend-swatch" style="background:${escapeHtml(r.color)};margin-right:6px;"></span>${escapeHtml(r.name)}</span><strong>${fmtNum(r.share, '%')} (${fmtNum(r.area, 'км²')})</strong></div>`
            ).join('');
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
        }
    }

    // ==================== 3. TERRITORY COMPARISON ====================
    async function initCompareTab() {
        compareLoaded = true;
        const errEl = document.getElementById('cmp-error');
        try {
            const [rRes, kRes] = await Promise.all([
                fetch('/api/analytics/historical?region=rostov').then(r => { if (!r.ok) throw new Error(`HTTP ${r.status}`); return r.json(); }),
                fetch('/api/analytics/historical?region=krasnodar').then(r => { if (!r.ok) throw new Error(`HTTP ${r.status}`); return r.json(); }),
            ]);
            const options = [];
            for (const [ok, t] of Object.entries(rRes.territories || {})) options.push({ val: `rostov:${ok}`, label: `Ростовская обл. — ${t.name}` });
            for (const [ok, t] of Object.entries(kRes.territories || {})) options.push({ val: `krasnodar:${ok}`, label: `Краснодарский край — ${t.name}` });
            options.sort((a, b) => a.label.localeCompare(b.label, 'ru'));

            ['cmp-t1', 'cmp-t2', 'cmp-t3'].forEach((id, idx) => {
                const sel = document.getElementById(id);
                if (!sel) return;
                const prefix = idx === 2 ? '<option value="">— Не выбрана —</option>' : '';
                sel.innerHTML = prefix + options.map(o => `<option value="${escapeHtml(o.val)}">${escapeHtml(o.label)}</option>`).join('');
                if (idx === 0 && options.length > 0) sel.value = 'rostov:60601000';
                if (idx === 1 && options.length > 1) sel.value = 'rostov:60701000';
            });

            const inds = (rRes.metadata && rRes.metadata.indicators) || {};
            const indSel = document.getElementById('cmp-indicator');
            if (indSel) {
                indSel.innerHTML = Object.entries(inds).map(([k, m]) => {
                    const label = formatIndicatorName(k, m);
                    const unitStr = m && m.unit ? ` (${m.unit})` : '';
                    return `<option value="${escapeHtml(k)}">${escapeHtml(label)}${escapeHtml(unitStr)}</option>`;
                }).join('');
            }
            await runComparison({ syncYears: true });
        } catch (err) {
            if (errEl) {
                errEl.style.display = 'block';
                errEl.textContent = `Не удалось загрузить справочник территорий для сравнения: ${err.message}`;
            }
        }
    }

    async function runComparison(opts = { syncYears: false }) {
        const errEl = document.getElementById('cmp-error');
        const t1 = document.getElementById('cmp-t1')?.value;
        const t2 = document.getElementById('cmp-t2')?.value;
        const t3 = document.getElementById('cmp-t3')?.value;
        const ind = document.getElementById('cmp-indicator')?.value || 'population_avg';
        const yrSel = document.getElementById('cmp-year');
        const items = [t1, t2, t3].filter(Boolean).join(',');

        const yrParam = (!opts.syncYears && yrSel && yrSel.value) ? `&year=${encodeURIComponent(yrSel.value)}` : '';
        try {
            const res = await fetch(`/api/analytics/compare?items=${encodeURIComponent(items)}&indicator=${encodeURIComponent(ind)}${yrParam}`);
            if (!res.ok) {
                const body = await res.json().catch(() => ({}));
                throw new Error(body.detail || `Ошибка сервера (HTTP ${res.status})`);
            }
            const data = await res.json();
            if (errEl) errEl.style.display = 'none';

            if (yrSel) {
                const commonYrs = (data.common_years || []).slice().reverse();
                if (commonYrs.length) {
                    const prev = yrSel.value;
                    yrSel.innerHTML = commonYrs.map(y => `<option value="${y}">${y}</option>`).join('');
                    yrSel.value = (!opts.syncYears && commonYrs.map(String).includes(prev)) ? prev : String(data.selected_year || commonYrs[0]);
                    yrSel.disabled = false;
                } else {
                    yrSel.innerHTML = '<option value="">Нет общих лет</option>';
                    yrSel.disabled = true;
                }
            }

            const wEl = document.getElementById('cmp-warnings');
            const warnings = [...(data.warnings || [])];
            if (!data.common_years || !data.common_years.length) {
                warnings.unshift('У выбранных территорий отсутствуют общие годы с непустыми данными по данному показателю.');
            }
            if (wEl) {
                wEl.innerHTML = warnings.map(w => `<div class="warn-banner">⚠️ ${escapeHtml(w)}</div>`).join('');
            }

            const indLabel = formatIndicatorName(data.indicator || ind, { label: data.indicator_label });
            const tbody = document.getElementById('cmp-table-body');
            if (tbody) {
                tbody.innerHTML = (data.territories || []).map((t, idx) => `
                    <tr>
                        <td><strong>${escapeHtml(t.name)}</strong>${(t.is_base || idx === 0) ? ' <span class="badge-chip primary">База</span>' : ''}</td>
                        <td>${escapeHtml(t.region_title)}</td>
                        <td>${fmtNum(t.selected_year_value, data.unit)}</td>
                        <td>${t.abs_diff_vs_first !== null ? fmtNum(t.abs_diff_vs_first, data.unit) : '—'}</td>
                        <td>${t.pct_diff_vs_first !== null ? `${Number(t.pct_diff_vs_first).toLocaleString('ru-RU')}%` : '—'}</td>
                        <td><a href="/${escapeHtml(t.region)}_quiz_map.html" target="_blank">Открыть карту →</a></td>
                    </tr>
                `).join('');
            }

            if (typeof Chart !== 'undefined') {
                const barCtx = document.getElementById('cmp-bar-chart');
                if (barCtx) {
                    if (cmpBarChart) cmpBarChart.destroy();
                    cmpBarChart = new Chart(barCtx.getContext('2d'), {
                        type: 'bar',
                        data: {
                            labels: data.territories.map(t => t.name),
                            datasets: [{ label: `${indLabel} (${data.selected_year || '—'}, ${data.unit || ''})`, data: data.territories.map(t => t.selected_year_value), backgroundColor: ['#2563EB', '#059669', '#D97706'] }],
                        },
                        options: { responsive: true, maintainAspectRatio: false },
                    });
                }
                const lineCtx = document.getElementById('cmp-line-chart');
                const yrs = (data.available_years || []).map(String);
                const colors = ['#2563EB', '#059669', '#D97706'];
                if (lineCtx) {
                    if (cmpLineChart) cmpLineChart.destroy();
                    cmpLineChart = new Chart(lineCtx.getContext('2d'), {
                        type: 'line',
                        data: {
                            labels: yrs,
                            datasets: data.territories.map((t, i) => ({
                                label: t.name,
                                data: yrs.map(y => t.series[y] ?? null),
                                borderColor: colors[i % colors.length],
                                spanGaps: false,
                                tension: 0.25,
                            })),
                        },
                        options: { responsive: true, maintainAspectRatio: false },
                    });
                }
            }
        } catch (err) {
            if (errEl) {
                errEl.style.display = 'block';
                errEl.textContent = `Ошибка сравнения территорий: ${err.message}`;
            }
        }
    }
    window.runComparison = runComparison;

    // ==================== 4. CSV & PNG EXPORTS ====================
    window.exportAnalyticsCsv = function (mode) {
        let url = `/api/analytics/export/csv?mode=${encodeURIComponent(mode)}`;
        if (mode === 'historical') {
            const rk = document.getElementById('hist-region')?.value || 'rostov';
            const { indKey, yrA } = getCurrentHistState();
            url += `&region=${encodeURIComponent(rk)}&indicator=${encodeURIComponent(indKey)}&year=${encodeURIComponent(yrA)}`;
        } else if (mode === 'land_cover') {
            const rk = document.getElementById('lc-region')?.value || 'rostov';
            const yr = document.getElementById('lc-year')?.value || '2021';
            const cidRaw = document.getElementById('lc-class')?.value || '40';
            const cid = cidRaw === 'all' ? '40' : cidRaw;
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
        const minLon = bounds[0][1], minLat = bounds[0][0], maxLon = bounds[1][1], maxLat = bounds[1][0];
        const lonSpan = Math.max(1e-6, maxLon - minLon);
        const latSpan = Math.max(1e-6, maxLat - minLat);
        return ring.map(([lon, lat]) => [
            padX + ((lon - minLon) / lonSpan) * boxW,
            padY + ((maxLat - lat) / latSpan) * boxH,
        ]);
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

    window.exportAnalyticsMapPng = async function (tabKey) {
        const isHist = tabKey === 'historical';
        const dataObj = isHist ? histData : lcData;
        if (!dataObj || !dataObj.features) return;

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
            const { indKey, mode, yrA, yrB } = getCurrentHistState();
            const indMeta = ((histData.metadata && histData.metadata.indicators) || {})[indKey] || {};
            const indName = formatIndicatorName(indKey, indMeta);
            title = `GeoAtlas — ${histData.region_title}: ${indName}`;
            subtitle = mode === 'diff' ? `Сравнение ${yrA} и ${yrB} гг. · Версия: ${histData.metadata?.dataset_version || 'v20260928'}` : `Срез за ${yrA} г. · Версия: ${histData.metadata?.dataset_version || 'v20260928'}`;
            attrText = `${histData.metadata?.attribution || 'Росстат / БД ПМО (CC BY 4.0)'} · © OpenStreetMap contributors`;

            const vals = {};
            for (const [ok, t] of Object.entries(histData.territories || {})) {
                const s = ((t.indicators || {})[indKey] || {}).series || {};
                const vA = s[String(yrA)];
                vals[ok] = mode === 'diff' ? ((vA != null && s[String(yrB)] != null) ? vA - s[String(yrB)] : null) : (vA ?? null);
            }
            const breaks = mode === 'diff' ? [-1, 1] : quantileBreaks(Object.values(vals).filter(v => v !== null), 5);
            for (const [ok, v] of Object.entries(vals)) fillLookup[ok] = pickColor(v, breaks, mode === 'diff');
            legendItems = mode === 'diff'
                ? [{ c: DIFF_NEG[3], l: 'Снижение' }, { c: '#e2e8f0', l: 'Без изм.' }, { c: DIFF_POS[3], l: 'Рост' }, { c: '#94a3b8', l: 'Нет данных' }]
                : (breaks.length ? [
                    { c: PALETTE[0], l: `≤ ${fmtNum(breaks[0])}` },
                    { c: PALETTE[1], l: `≤ ${fmtNum(breaks[1])}` },
                    { c: PALETTE[2], l: `≤ ${fmtNum(breaks[2])}` },
                    { c: PALETTE[3], l: `≤ ${fmtNum(breaks[3])}` },
                    { c: PALETTE[4], l: `> ${fmtNum(breaks[3])}` },
                    { c: '#94a3b8', l: 'Нет данных' },
                ] : []);
        } else {
            const yr = document.getElementById('lc-year')?.value || '2021';
            const cidRaw = document.getElementById('lc-class')?.value || '40';
            const ver = yr === '2020' ? '2020 v100' : '2021 v200';
            const clsInfo = ESA_OFFICIAL_CLASSES.find(c => c.code === cidRaw);
            title = `GeoAtlas — ${lcData.region_title}: Земной покров (${lcMode === 'satellite' ? 'Растр 10 м' : 'Доля в МО'})`;
            subtitle = `${clsInfo ? `${clsInfo.code} — ${clsInfo.name}` : 'Все 11 классов WorldCover'} · ESA WorldCover ${ver}`;
            attrText = `© ESA WorldCover project 2020 / 2021 (CC BY 4.0) · © OpenStreetMap contributors`;

            if (lcMode === 'satellite') {
                legendItems = (clsInfo ? [clsInfo] : ESA_OFFICIAL_CLASSES).slice(0, 8).map(c => ({ c: c.color, l: `${c.code} ${c.name}` }));
            } else {
                const effCid = cidRaw === 'all' ? '40' : cidRaw;
                const vals = {};
                for (const [ok, t] of Object.entries(lcData.territories || {})) {
                    vals[ok] = ((((t.years || {})[yr] || {}).classes || {})[effCid] || {}).share_pct ?? null;
                }
                const breaks = quantileBreaks(Object.values(vals).filter(v => v !== null), 5);
                for (const [ok, v] of Object.entries(vals)) fillLookup[ok] = pickColor(v, breaks, false);
                legendItems = breaks.length ? [
                    { c: PALETTE[0], l: `≤ ${fmtNum(breaks[0])}%` },
                    { c: PALETTE[1], l: `≤ ${fmtNum(breaks[1])}%` },
                    { c: PALETTE[2], l: `≤ ${fmtNum(breaks[2])}%` },
                    { c: PALETTE[3], l: `≤ ${fmtNum(breaks[3])}%` },
                    { c: PALETTE[4], l: `> ${fmtNum(breaks[3])}%` },
                ] : [];
            }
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

        // Render municipal thematic layer (or boundary overlay in satellite mode)
        for (const f of dataObj.features) {
            drawPolygonGeo(ctx, f.geojson, bounds, boxW, boxH, padX, padY);
            if (!isHist && lcMode === 'satellite') {
                ctx.fillStyle = 'rgba(226, 232, 240, 0.35)';
            } else {
                ctx.fillStyle = fillLookup[f.oktmo] || '#94a3b8';
            }
            ctx.fill('evenodd');
            ctx.strokeStyle = '#334155';
            ctx.lineWidth = 1;
            ctx.stroke();
        }

        // Scale bar (~100 km at region mid-latitude)
        ctx.fillStyle = '#0F172A';
        ctx.fillRect(padX + 18, padY + boxH - 28, 110, 4);
        ctx.font = 'bold 12px Inter, Arial, sans-serif';
        ctx.fillText('~ 100 км', padX + 18, padY + boxH - 34);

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

        canvas.toBlob((blob) => {
            if (!blob) return;
            const a = document.createElement('a');
            a.href = URL.createObjectURL(blob);
            a.download = `geoatlas_${tabKey}_${dataObj.region}.png`;
            a.click();
            setTimeout(() => URL.revokeObjectURL(a.href), 2000);
        }, 'image/png');
    };

    document.addEventListener('DOMContentLoaded', () => {
        const params = new URLSearchParams(window.location.search);
        const qRegion = (params.get('region') || '').trim().toLowerCase();
        const qOktmo = (params.get('oktmo') || '').trim();
        const qTab = (params.get('tab') || '').trim().toLowerCase();
        const qInd = (params.get('indicator') || '').trim();
        const qClass = (params.get('class_id') || '').trim();

        const regSel = document.getElementById('hist-region');
        const lcRegSel = document.getElementById('lc-region');
        if (qRegion === 'rostov' || qRegion === 'krasnodar') {
            if (regSel) regSel.value = qRegion;
            if (lcRegSel) lcRegSel.value = qRegion;
        }
        if (/^\d{8}$/.test(qOktmo)) {
            pendingInitialOktmo = qOktmo;
        }
        loadHistoricalRegion().then(() => {
            if (qInd) {
                const indSel = document.getElementById('hist-indicator');
                if (indSel && Array.from(indSel.options).some(o => o.value === qInd)) {
                    indSel.value = qInd;
                    onHistoricalIndicatorChange();
                }
            }
        });
        if (qTab === 'land-cover') {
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
        } else if (qTab === 'compare') {
            window.switchAnalyticsTab('tab-compare');
        }
    });
})();
