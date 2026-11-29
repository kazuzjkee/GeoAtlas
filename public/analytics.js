(function () {
    'use strict';

    const THEME_KEY = 'geoatlas_theme';
    const PALETTE = ['#dbeafe', '#93c5fd', '#3b82f6', '#1d4ed8', '#1e3a8a'];
    const DIFF_POS = ['#d1fae5', '#6ee7b7', '#10b981', '#047857'];
    const DIFF_NEG = ['#fee2e2', '#fca5a5', '#ef4444', '#b91c1c'];

    let histData = null;
    let histMap = null;
    let histGeoLayer = null;
    let histChart = null;

    let lcData = null;
    let lcMap = null;
    let lcGeoLayer = null;
    let lcChart = null;

    let cmpBarChart = null;
    let cmpLineChart = null;
    let compareLoaded = false;
    let catalogLoaded = false;

    function escapeHtml(s) {
        return String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
    }

    function applyTheme(t) {
        const dark = t === 'dark';
        document.documentElement.setAttribute('data-theme', dark ? 'dark' : 'light');
        const btn = document.getElementById('an-theme-btn');
        if (btn) btn.textContent = dark ? '☀️' : '🌙';
        try { localStorage.setItem(THEME_KEY, dark ? 'dark' : 'light'); } catch (e) {}
    }

    window.toggleAnalyticsTheme = function () {
        const cur = document.documentElement.getAttribute('data-theme') === 'dark' ? 'dark' : 'light';
        applyTheme(cur === 'dark' ? 'light' : 'dark');
    };

    window.switchAnalyticsTab = function (tabId) {
        document.querySelectorAll('[data-an-tab]').forEach(b => b.classList.toggle('active', b.dataset.anTab === tabId));
        ['tab-historical', 'tab-land-cover', 'tab-compare', 'tab-catalog'].forEach(id => {
            const el = document.getElementById(id);
            if (el) el.style.display = id === tabId ? 'block' : 'none';
        });
        if (tabId === 'tab-historical' && histMap) setTimeout(() => histMap.invalidateSize(), 60);
        if (tabId === 'tab-land-cover') {
            if (!lcData) loadLandCoverRegion();
            else if (lcMap) setTimeout(() => lcMap.invalidateSize(), 60);
        }
        if (tabId === 'tab-compare' && !compareLoaded) initCompareTab();
        if (tabId === 'tab-catalog' && !catalogLoaded) loadCatalog();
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

        const noteEl = document.getElementById('hist-method-note');
        if (noteEl) noteEl.textContent = histData.methodology_note || '';
        const srcEl = document.getElementById('hist-source-box');
        if (srcEl) {
            const meta = histData.metadata || {};
            srcEl.textContent = `Источник: ${meta.attribution || 'Росстат'} · Версия: ${meta.dataset_version || '—'}`;
        }

        const indSel = document.getElementById('hist-indicator');
        const inds = (histData.metadata && histData.metadata.indicators) || {};
        if (indSel) {
            const prev = indSel.value;
            indSel.innerHTML = Object.entries(inds).map(([k, m]) =>
                `<option value="${escapeHtml(k)}">${escapeHtml(m.label || k)} (${escapeHtml(m.unit || '')})</option>`
            ).join('');
            if (prev && inds[prev]) indSel.value = prev;
        }
        onHistoricalIndicatorChange();
    }
    window.loadHistoricalRegion = loadHistoricalRegion;

    function onHistoricalIndicatorChange() {
        if (!histData) return;
        const indKey = document.getElementById('hist-indicator')?.value || 'population_avg';
        const years = (histData.years_by_indicator && histData.years_by_indicator[indKey]) || [];
        const slider = document.getElementById('hist-year-slider');
        const yearBSel = document.getElementById('hist-year-b');
        if (slider && years.length) {
            slider.min = years[0];
            slider.max = years[years.length - 1];
            slider.value = years[years.length - 1];
        }
        if (yearBSel) {
            yearBSel.innerHTML = years.map(y => `<option value="${y}">${y}</option>`).join('');
            if (years.length > 1) yearBSel.value = String(years[0]);
        }
        renderHistoricalMap();
    }
    window.onHistoricalIndicatorChange = onHistoricalIndicatorChange;

    function renderHistoricalMap() {
        if (!histData) return;
        const indKey = document.getElementById('hist-indicator')?.value || 'population_avg';
        const mode = document.getElementById('hist-mode')?.value || 'single';
        const slider = document.getElementById('hist-year-slider');
        const yearBWrap = document.getElementById('hist-year-b-wrap');
        const yearBSel = document.getElementById('hist-year-b');
        const validYears = new Set((histData.years_by_indicator && histData.years_by_indicator[indKey]) || []);

        let yrA = Number(slider ? slider.value : 2024);
        // Snap to nearest available confirmed year if an intermediate year has no data
        if (!validYears.has(yrA) && validYears.size > 0) {
            const arr = Array.from(validYears);
            yrA = arr.reduce((a, b) => Math.abs(b - yrA) < Math.abs(a - yrA) ? b : a, arr[0]);
            if (slider) slider.value = String(yrA);
        }
        const yrB = Number(yearBSel ? yearBSel.value : yrA);
        if (yearBWrap) yearBWrap.style.display = mode === 'diff' ? 'flex' : 'none';
        const yLbl = document.getElementById('hist-year-label');
        if (yLbl) yLbl.textContent = mode === 'diff' ? `${yrA} vs ${yrB}` : String(yrA);

        const indMeta = ((histData.metadata && histData.metadata.indicators) || {})[indKey] || {};
        const unit = indMeta.unit || '';

        const vals = {};
        for (const [ok, t] of Object.entries(histData.territories || {})) {
            const s = ((t.indicators || {})[indKey] || {}).series || {};
            const vA = s[String(yrA)];
            if (mode === 'diff') {
                const vB = s[String(yrB)];
                vals[ok] = (vA !== null && vA !== undefined && vB !== null && vB !== undefined) ? (vA - vB) : null;
            } else {
                vals[ok] = (vA !== null && vA !== undefined) ? vA : null;
            }
        }

        const numList = Object.values(vals).filter(v => v !== null);
        const breaks = mode === 'diff'
            ? [Math.min(0, ...(numList.length ? numList : [0])) / 2, Math.max(0, ...(numList.length ? numList : [0])) / 2]
            : quantileBreaks(numList, 5);

        if (!histMap) {
            histMap = L.map('hist-map', { attributionControl: false });
            L.tileLayer('https://{s}.basemaps.cartocdn.com/light_all/{z}/{x}/{y}{r}.png', { maxZoom: 14 }).addTo(histMap);
        }
        if (histGeoLayer) histMap.removeLayer(histGeoLayer);

        const gjFeatures = (histData.features || []).map(f => ({
            type: 'Feature',
            properties: { oktmo: f.oktmo, name: f.name },
            geometry: f.geojson,
        }));

        histGeoLayer = L.geoJSON({ type: 'FeatureCollection', features: gjFeatures }, {
            style: (feat) => {
                const v = vals[feat.properties.oktmo];
                return {
                    fillColor: pickColor(v, breaks, mode === 'diff'),
                    weight: 1.2,
                    color: '#475569',
                    fillOpacity: 0.78,
                };
            },
            onEachFeature: (feat, layer) => {
                const ok = feat.properties.oktmo;
                const v = vals[ok];
                layer.bindTooltip(`<strong>${escapeHtml(feat.properties.name)}</strong><br>${fmtNum(v, unit)}`, { sticky: true });
                layer.on('click', () => selectHistoricalTerritory(ok, feat.properties.name, indKey, yrA, yrB, mode, unit));
            },
        }).addTo(histMap);

        if (histData.bounds) histMap.fitBounds(histData.bounds);

        const leg = document.getElementById('hist-legend');
        if (leg) {
            if (mode === 'diff') {
                leg.innerHTML = `
                    <span class="legend-item"><span class="legend-swatch" style="background:${DIFF_NEG[3]}"></span>Снижение</span>
                    <span class="legend-item"><span class="legend-swatch" style="background:#e2e8f0"></span>Без изменений</span>
                    <span class="legend-item"><span class="legend-swatch" style="background:${DIFF_POS[3]}"></span>Рост</span>
                    <span class="legend-item"><span class="legend-swatch" style="background:#94a3b8"></span>Нет данных</span>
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
                ).join('') + `<span class="legend-item"><span class="legend-swatch" style="background:#94a3b8"></span>Нет данных</span>`;
            }
        }
    }
    window.renderHistoricalMap = renderHistoricalMap;

    function selectHistoricalTerritory(oktmo, fallbackName, indKey, yrA, yrB, mode, unit) {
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
            if (metaEl) metaEl.textContent = `${yrB} г.: ${fmtNum(vB, unit)} → ${yrA} г.: ${fmtNum(vA, unit)}`;
        } else {
            if (valEl) valEl.textContent = fmtNum(vA, unit);
            if (metaEl) metaEl.textContent = `Год: ${yrA} · Площадь: ${fmtNum(t.area_km2, 'км²')}`;
        }

        const yrs = Object.keys(series).sort();
        const ctx = document.getElementById('hist-chart');
        if (ctx && typeof Chart !== 'undefined') {
            if (histChart) histChart.destroy();
            histChart = new Chart(ctx.getContext('2d'), {
                type: 'line',
                data: {
                    labels: yrs,
                    datasets: [{
                        label: t.name,
                        data: yrs.map(y => series[y]),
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
        if (warnEl) warnEl.textContent = meta.methodology_warning || '';
        const srcEl = document.getElementById('lc-source-box');
        if (srcEl) srcEl.textContent = `${meta.attribution || ''} · Проекция расчёта площадей: ${meta.crs_area || ''}`;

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
        const isDiff = yr === 'diff';

        const vals = {};
        for (const [ok, t] of Object.entries(lcData.territories || {})) {
            if (isDiff) {
                const ch = ((t.changes_2020_2021 || {})[cid] || {}).share_diff_pp;
                vals[ok] = ch !== undefined ? ch : null;
            } else {
                const sh = ((((t.years || {})[yr] || {}).classes || {})[cid] || {}).share_pct;
                vals[ok] = sh !== undefined ? sh : null;
            }
        }
        const numList = Object.values(vals).filter(v => v !== null);
        const breaks = isDiff ? [-0.5, 0.5] : quantileBreaks(numList, 5);

        if (!lcMap) {
            lcMap = L.map('lc-map', { attributionControl: false });
            L.tileLayer('https://{s}.basemaps.cartocdn.com/light_all/{z}/{x}/{y}{r}.png', { maxZoom: 14 }).addTo(lcMap);
        }
        if (lcGeoLayer) lcMap.removeLayer(lcGeoLayer);

        const gjFeatures = (lcData.features || []).map(f => ({
            type: 'Feature',
            properties: { oktmo: f.oktmo, name: f.name },
            geometry: f.geojson,
        }));

        lcGeoLayer = L.geoJSON({ type: 'FeatureCollection', features: gjFeatures }, {
            style: (feat) => ({
                fillColor: pickColor(vals[feat.properties.oktmo], breaks, isDiff),
                weight: 1.2,
                color: '#475569',
                fillOpacity: 0.78,
            }),
            onEachFeature: (feat, layer) => {
                const ok = feat.properties.oktmo;
                const v = vals[ok];
                const unit = isDiff ? 'п.п.' : '%';
                layer.bindTooltip(`<strong>${escapeHtml(feat.properties.name)}</strong><br>${fmtNum(v, unit)}`, { sticky: true });
                layer.on('click', () => selectLandCoverTerritory(ok, yr));
            },
        }).addTo(lcMap);

        if (lcData.bounds) lcMap.fitBounds(lcData.bounds);
        const leg = document.getElementById('lc-legend');
        if (leg && !isDiff && breaks.length) {
            const labels = [`≤ ${breaks[0]}%`, `≤ ${breaks[1]}%`, `≤ ${breaks[2]}%`, `≤ ${breaks[3]}%`, `> ${breaks[3]}%`];
            leg.innerHTML = labels.map((l, i) => `<span class="legend-item"><span class="legend-swatch" style="background:${PALETTE[i]}"></span>${l}</span>`).join('');
        } else if (leg && isDiff) {
            leg.innerHTML = `<span class="legend-item"><span class="legend-swatch" style="background:${DIFF_NEG[3]}"></span>Снижение доли</span><span class="legend-item"><span class="legend-swatch" style="background:${DIFF_POS[3]}"></span>Рост доли</span>`;
        }
    }
    window.renderLandCoverMap = renderLandCoverMap;

    function selectLandCoverTerritory(oktmo, yr) {
        const t = (lcData.territories || {})[oktmo];
        if (!t) return;
        const activeYr = yr === 'diff' ? '2021' : yr;
        const yObj = (t.years || {})[activeYr] || {};
        const titleEl = document.getElementById('lc-sel-title');
        const metaEl = document.getElementById('lc-sel-meta');
        if (titleEl) titleEl.textContent = `${t.name} (${activeYr} г.)`;
        if (metaEl) metaEl.textContent = `Площадь: ${t.area_km2} км² · Валидное покрытие: ${yObj.valid_coverage_pct ?? '—'}% · NoData: ${yObj.nodata_km2 ?? 0} км²`;

        const clsMeta = (lcData.metadata && lcData.metadata.classes) || {};
        const rows = Object.entries(yObj.classes || {})
            .map(([cid, d]) => ({ name: (clsMeta[cid] || {}).name || cid, color: (clsMeta[cid] || {}).color || '#64748b', share: d.share_pct, area: d.area_km2 }))
            .filter(x => x.share > 0.1)
            .sort((a, b) => b.share - a.share);

        const ctx = document.getElementById('lc-chart');
        if (ctx && typeof Chart !== 'undefined') {
            if (lcChart) lcChart.destroy();
            lcChart = new Chart(ctx.getContext('2d'), {
                type: 'doughnut',
                data: {
                    labels: rows.map(r => `${r.name} (${r.share}%)`),
                    datasets: [{ data: rows.map(r => r.area), backgroundColor: rows.map(r => r.color) }],
                },
                options: { responsive: true, maintainAspectRatio: false },
            });
        }
    }

    // ==================== 3. TERRITORY COMPARISON ====================
    async function initCompareTab() {
        compareLoaded = true;
        const [rRes, kRes] = await Promise.all([
            fetch('/api/analytics/historical?region=rostov').then(r => r.json()),
            fetch('/api/analytics/historical?region=krasnodar').then(r => r.json()),
        ]);
        const options = [];
        for (const [ok, t] of Object.entries(rRes.territories || {})) {
            options.push({ val: `rostov:${ok}`, label: `Ростовская обл. — ${t.name}` });
        }
        for (const [ok, t] of Object.entries(kRes.territories || {})) {
            options.push({ val: `krasnodar:${ok}`, label: `Краснодарский край — ${t.name}` });
        }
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
            indSel.innerHTML = Object.entries(inds).map(([k, m]) =>
                `<option value="${escapeHtml(k)}">${escapeHtml(m.label || k)} (${escapeHtml(m.unit || '')})</option>`
            ).join('');
        }
        const yrSel = document.getElementById('cmp-year');
        if (yrSel) {
            const yrs = [];
            for (let y = 2025; y >= 2006; y--) yrs.push(`<option value="${y}" ${y === 2024 ? 'selected' : ''}>${y}</option>`);
            yrSel.innerHTML = yrs.join('');
        }
        runComparison();
    }

    async function runComparison() {
        const t1 = document.getElementById('cmp-t1')?.value;
        const t2 = document.getElementById('cmp-t2')?.value;
        const t3 = document.getElementById('cmp-t3')?.value;
        const ind = document.getElementById('cmp-indicator')?.value || 'population_avg';
        const yr = document.getElementById('cmp-year')?.value || '2024';
        const items = [t1, t2, t3].filter(Boolean).join(',');
        const res = await fetch(`/api/analytics/compare?items=${encodeURIComponent(items)}&indicator=${encodeURIComponent(ind)}&year=${encodeURIComponent(yr)}`);
        if (!res.ok) return;
        const data = await res.json();

        const wEl = document.getElementById('cmp-warnings');
        if (wEl) {
            wEl.innerHTML = (data.warnings || []).map(w => `<div class="warn-banner">⚠️ ${escapeHtml(w)}</div>`).join('');
        }

        const tbody = document.getElementById('cmp-table-body');
        if (tbody) {
            tbody.innerHTML = (data.territories || []).map(t => `
                <tr>
                    <td><strong>${escapeHtml(t.name)}</strong></td>
                    <td>${escapeHtml(t.region_title)}</td>
                    <td>${fmtNum(t.selected_year_value, data.unit)}</td>
                    <td>${t.abs_diff_vs_first !== null ? fmtNum(t.abs_diff_vs_first, data.unit) : '—'}</td>
                    <td>${t.pct_diff_vs_first !== null ? `${t.pct_diff_vs_first}%` : '—'}</td>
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
                        datasets: [{ label: `${data.indicator_label} (${data.selected_year || ''})`, data: data.territories.map(t => t.selected_year_value), backgroundColor: ['#2563EB', '#059669', '#D97706'] }],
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
    }
    window.runComparison = runComparison;

    // ==================== 4. CATALOG ====================
    async function loadCatalog() {
        catalogLoaded = true;
        const res = await fetch('/api/analytics/catalog');
        if (!res.ok) return;
        const data = await res.json();
        const tbody = document.getElementById('cat-table-body');
        if (!tbody) return;
        tbody.innerHTML = (data.datasets || []).map(d => `
            <tr>
                <td><strong>${escapeHtml(d.title)}</strong><div style="font-size:11.5px;color:var(--text-light);">${escapeHtml(d.product)}</div></td>
                <td><a href="${escapeHtml(d.source_url)}" target="_blank" rel="noopener noreferrer">${escapeHtml(d.organization)}</a></td>
                <td>${escapeHtml(d.temporal_range)}</td>
                <td>${escapeHtml(d.coverage)}<div style="font-size:11.5px;color:var(--text-light);">${escapeHtml(d.spatial_resolution)}</div></td>
                <td>${escapeHtml(d.license)}<div style="font-size:11.5px;color:var(--text-light);">Версия: ${escapeHtml(d.version)} · ${escapeHtml(d.status)}</div></td>
                <td style="font-size:12px;">${escapeHtml(d.methodology)}<div style="color:#D97706;margin-top:4px;">${escapeHtml(d.limitations)}</div></td>
            </tr>
        `).join('');
    }

    document.addEventListener('DOMContentLoaded', () => {
        try {
            const saved = localStorage.getItem(THEME_KEY);
            if (saved === 'dark' || saved === 'light') applyTheme(saved);
        } catch (e) {}
        loadHistoricalRegion();
    });
})();
