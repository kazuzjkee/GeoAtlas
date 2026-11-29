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

    let histData = null;
    let histYears = [];
    let histMap = null;
    let histTileLayer = null;
    let histGeoLayer = null;
    let histChart = null;
    let histSelectedOktmo = null;
    let pendingInitialOktmo = null;

    let lcData = null;
    let lcMap = null;
    let lcTileLayer = null;
    let lcGeoLayer = null;
    let lcChart = null;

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

    window.switchAnalyticsTab = function (tabId) {
        document.querySelectorAll('[data-an-tab]').forEach(b => b.classList.toggle('active', b.dataset.anTab === tabId));
        ['tab-historical', 'tab-land-cover', 'tab-compare'].forEach(id => {
            const el = document.getElementById(id);
            if (el) el.style.display = id === tabId ? 'block' : 'none';
        });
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
        const rk = document.getElementById('hist-region')?.value || 'rostov';
        const res = await fetch(`/api/analytics/historical?region=${encodeURIComponent(rk)}`);
        if (!res.ok) return;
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

    function renderHistoricalMap() {
        if (!histData || !histYears.length) return;
        const indKey = document.getElementById('hist-indicator')?.value || 'population_avg';
        const mode = document.getElementById('hist-mode')?.value || 'single';
        const slider = document.getElementById('hist-year-idx');
        const yearBWrap = document.getElementById('hist-year-b-wrap');
        const yearBSel = document.getElementById('hist-year-b');

        const idxA = Math.min(Math.max(0, Number(slider ? slider.value : histYears.length - 1)), histYears.length - 1);
        const yrA = histYears[idxA];
        const yrB = Number(yearBSel && histYears.includes(Number(yearBSel.value)) ? yearBSel.value : histYears[0]);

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

    // ==================== 2. LAND COVER ====================
    async function loadLandCoverRegion() {
        const rk = document.getElementById('lc-region')?.value || 'rostov';
        const warnEl = document.getElementById('lc-warning');
        const res = await fetch(`/api/analytics/land-cover?region=${encodeURIComponent(rk)}`);
        if (!res.ok) {
            if (warnEl) warnEl.textContent = 'Набор данных ESA WorldCover 10m пока недоступен на сервере.';
            return;
        }
        lcData = await res.json();
        const meta = lcData.metadata || {};
        if (warnEl) {
            warnEl.textContent = meta.methodology_warning || '';
        }
        const srcEl = document.getElementById('lc-source-box');
        if (srcEl) {
            srcEl.innerHTML = [
                `<div><strong>Источник:</strong> ${escapeHtml(meta.attribution || 'ESA WorldCover 10m')}</div>`,
                `<div><strong>Лицензия:</strong> ${escapeHtml(meta.license || 'CC BY 4.0')} · <strong>Продукты:</strong> 2020 (v100), 2021 (v200)</div>`,
                `<div><strong>Проекция площадей:</strong> ${escapeHtml(meta.crs_area || 'Albers Equal-Area')}</div>`,
                `<div><strong>Важно:</strong> карта отражает долю выбранного класса в площади муниципалитета, а не исходные спутниковые пиксели 10 м.</div>`,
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

        const clsSel = document.getElementById('lc-class');
        const classes = meta.classes || {};
        if (clsSel && !clsSel.options.length) {
            clsSel.innerHTML = Object.entries(classes).map(([cid, info]) =>
                `<option value="${escapeHtml(cid)}" ${cid === '40' ? 'selected' : ''}>${escapeHtml(info.name)}</option>`
            ).join('');
        }
        renderLandCoverMap();
    }
    window.loadLandCoverRegion = loadLandCoverRegion;

    function renderLandCoverMap() {
        if (!lcData) return;
        const cid = document.getElementById('lc-class')?.value || '40';
        const yr = document.getElementById('lc-year')?.value || '2021';
        const clsName = ((lcData.metadata && lcData.metadata.classes && lcData.metadata.classes[cid]) || {}).name || cid;

        const vals = {};
        for (const [ok, t] of Object.entries(lcData.territories || {})) {
            const sh = ((((t.years || {})[yr] || {}).classes || {})[cid] || {}).share_pct;
            vals[ok] = sh !== undefined ? sh : null;
        }
        const numList = Object.values(vals).filter(v => v !== null);
        const breaks = quantileBreaks(numList, 5);

        if (!lcMap) {
            lcMap = L.map('lc-map', { attributionControl: true });
            lcTileLayer = L.tileLayer(`/tiles/carto/${currentTileStyle()}/{z}/{x}/{y}.png`, {
                maxZoom: 14,
                attribution: CARTO_ATTR,
            }).addTo(lcMap);
        }
        if (lcGeoLayer) lcMap.removeLayer(lcGeoLayer);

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
                return {
                    fillColor: pickColor(vals[feat.properties.oktmo], breaks, false),
                    weight: 1.2,
                    color: '#475569',
                    fillOpacity: 0.78,
                };
            },
            onEachFeature: (feat, layer) => {
                const ok = feat.properties.oktmo;
                if (feat.properties.geometryError || !ok) {
                    layer.bindTooltip(`<strong>${escapeHtml(feat.properties.name)}</strong><br>Ошибка сопоставления геометрии`, { sticky: true });
                    return;
                }
                const clsObj = ((((lcData.territories || {})[ok] || {}).years || {})[yr] || {}).classes?.[cid];
                const areaTxt = clsObj ? ` · ${fmtNum(clsObj.area_km2, 'км²')}` : '';
                layer.bindTooltip(`<strong>${escapeHtml(feat.properties.name)}</strong><br>${escapeHtml(clsName)}: ${fmtNum(vals[ok], '%')}${areaTxt}`, { sticky: true });
                layer.on('click', () => selectLandCoverTerritory(ok, yr, cid));
            },
        }).addTo(lcMap);

        if (lcData.bounds) lcMap.fitBounds(lcData.bounds);
        const leg = document.getElementById('lc-legend');
        if (leg && breaks.length) {
            const labels = [`≤ ${fmtNum(breaks[0])}%`, `≤ ${fmtNum(breaks[1])}%`, `≤ ${fmtNum(breaks[2])}%`, `≤ ${fmtNum(breaks[3])}%`, `> ${fmtNum(breaks[3])}%`];
            leg.innerHTML = labels.map((l, i) => `<span class="legend-item"><span class="legend-swatch" style="background:${PALETTE[i]}"></span>${l}</span>`).join('')
                + `<span class="legend-item"><span class="legend-swatch" style="background:#94a3b8"></span>Нет данных</span>`;
        }
    }
    window.renderLandCoverMap = renderLandCoverMap;

    function selectLandCoverTerritory(oktmo, yr, selectedCid) {
        const t = (lcData.territories || {})[oktmo];
        if (!t) return;
        const yObj = (t.years || {})[yr] || {};
        const clsMeta = (lcData.metadata && lcData.metadata.classes) || {};
        const selCls = (yObj.classes || {})[selectedCid] || {};
        const selName = (clsMeta[selectedCid] || {}).name || selectedCid;

        const titleEl = document.getElementById('lc-sel-title');
        const metaEl = document.getElementById('lc-sel-meta');
        const listEl = document.getElementById('lc-sel-classes');
        if (titleEl) titleEl.textContent = `${t.name} (${yr} г.)`;
        if (metaEl) {
            metaEl.innerHTML = `Выбранный класс (<strong>${escapeHtml(selName)}</strong>): <strong>${fmtNum(selCls.share_pct, '%')}</strong> (${fmtNum(selCls.area_km2, 'км²')})<br>`
                + `Общая площадь: ${fmtNum(t.area_km2, 'км²')} · Валидное покрытие: ${fmtNum(yObj.valid_coverage_pct, '%')} · NoData: ${fmtNum(yObj.nodata_km2 ?? 0, 'км²')}`;
        }

        const rows = Object.entries(yObj.classes || {})
            .map(([cid, d]) => ({ name: (clsMeta[cid] || {}).name || cid, color: (clsMeta[cid] || {}).color || '#64748b', share: d.share_pct, area: d.area_km2 }))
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

    document.addEventListener('DOMContentLoaded', () => {
        const params = new URLSearchParams(window.location.search);
        const qRegion = (params.get('region') || '').trim().toLowerCase();
        const qOktmo = (params.get('oktmo') || '').trim();
        const regSel = document.getElementById('hist-region');
        if (regSel && (qRegion === 'rostov' || qRegion === 'krasnodar')) {
            regSel.value = qRegion;
        }
        if (/^\d{8}$/.test(qOktmo)) {
            pendingInitialOktmo = qOktmo;
        }
        loadHistoricalRegion();
    });
})();
