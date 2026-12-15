(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const params = new URLSearchParams(location.search);
  const regions = new Set(['rostov', 'krasnodar']);
  const finite = value => typeof value === 'number' && Number.isFinite(value) ? value : null;
  const format = value => finite(value) === null ? 'Нет данных' : new Intl.NumberFormat('ru-RU', { maximumFractionDigits: 2 }).format(value);
  const palettes = {
    blue: ['#eff6ff', '#bfdbfe', '#60a5fa', '#2563eb', '#1e3a8a'],
    green: ['#f0fdf4', '#bbf7d0', '#4ade80', '#16a34a', '#14532d'],
    orange: ['#fff7ed', '#fed7aa', '#fb923c', '#ea580c', '#9a3412'],
    diverging: ['#b2182b', '#ef8a62', '#f7f7f7', '#67a9cf', '#2166ac']
  };
  const terrainFields = {
    elev_mean_m: ['Средняя высота', 'м'], elev_median_m: ['Медианная высота', 'м'],
    elev_range_m: ['Размах высот', 'м'], slope_mean_deg: ['Средний уклон', '°'],
    dem_coverage_pct: ['Покрытие DEM', '%']
  };
  const extensive = new Set(['population_avg', 'births', 'deaths', 'natural_growth', 'migration_growth',
    'agriculture_output', 'housing_commissioned', 'preschool_places', 'preschool_pupils']);
  const cache = { geometry: new Map(), catalog: new Map(), series: new Map(), landcover: new Map(),
    terrain: new Map(), overlays: new Map(), anchors: new Map() };
  const state = { region: regions.has(params.get('region')) ? params.get('region') : 'rostov',
    source: 'history', indicator: params.get('indicator') || 'population_density', year: params.get('year'), geometry: null, anchors: null, data: null,
    values: {}, secondaryValues: {}, landcover: null, map: null, mapReady: false, points: null,
    limits: [], colors: [], chart: null, markers: [], labelMarkers: [], selected: params.get('oktmo'), projectId: null,
    assignment: null, returnUrl: params.get('return') || null, custom: null, customMeta: null, abort: null,
    classifyAbort: null, secondaryAbort: null, secondarySequence: 0, sequence: 0, classSequence: 0,
    pendingSnapshot: null, pendingCamera: null, overlays: null, overlayRegion: null, historyCatalog: null,
    saving: false, dirty: false };
  const pageAbort = new AbortController();
  const request = async (url, options = {}) => {
    const response = await fetch(url, { credentials: 'same-origin', ...options });
    if (!response.ok) {
      const error = await response.json().catch(() => ({}));
      if (response.status === 401) window.syncGeoAtlasHeaderAuth?.(null);
      const msg = response.status === 401 ? 'Сессия истекла или требуется вход.' : (error.detail || `HTTP ${response.status}`);
      const err = new Error(msg);
      err.status = response.status;
      throw err;
    }
    return response;
  };
  const json = async (url, options) => (await request(url, options)).json();
  const api = (path, query) => `${path}?${new URLSearchParams(query)}`;
  const status = (message, error = false, withLoginLink = false) => {
    const box = $('st-status');
    if (!box) return;
    box.classList.toggle('error', error);
    if (withLoginLink) {
      box.textContent = message ? `${message} ` : '';
      const link = document.createElement('a');
      link.href = `/login?next=${encodeURIComponent(location.pathname + location.search)}`;
      link.textContent = 'Войти →';
      link.style.fontWeight = '700';
      box.appendChild(link);
    } else {
      box.textContent = message;
    }
  };
  const option = (select, value, text) => select.add(new Option(text, value));
  const setOptions = (select, entries, chosen) => { select.replaceChildren(); entries.forEach(([value, label]) => option(select, String(value), label));
    if (chosen != null && entries.some(([value]) => String(value) === String(chosen))) select.value = String(chosen); };
  const memo = async (map, key, loader) => {
    if (!map.has(key)) map.set(key, loader().catch(error => { map.delete(key); throw error; }));
    try { return await map.get(key); }
    catch (error) {
      if (error?.name === 'AbortError' && !state.abort?.signal?.aborted) {
        map.delete(key);
        const retry = loader().catch(err => { map.delete(key); throw err; });
        map.set(key, retry);
        return await retry;
      }
      throw error;
    }
  };
  const anySignal = () => state.abort?.signal;
  const style = () => ({ version: 8, sources: {
    light: { type: 'raster', tiles: ['https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Light_Gray_Base/MapServer/tile/{z}/{y}/{x}'], tileSize: 256, attribution: '© Esri' },
    dark: { type: 'raster', tiles: ['https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Dark_Gray_Base/MapServer/tile/{z}/{y}/{x}'], tileSize: 256, attribution: '© Esri' }
  }, layers: [{ id: 'base-light', type: 'raster', source: 'light' }, { id: 'base-dark', type: 'raster', source: 'dark', layout: { visibility: 'none' } }] });
  function initMap() {
    const map = new maplibregl.Map({ container: 'st-map', style: style(), center: [40, 47], zoom: 6,
      pitch: 0, preserveDrawingBuffer: true, attributionControl: true });
    state.map = map;
    map.addControl(new maplibregl.NavigationControl(), 'top-right');
    map.addControl(new maplibregl.ScaleControl({ maxWidth: 110, unit: 'metric' }), 'bottom-right');
    map.on('load', () => {
      map.addSource('municipal', { type: 'geojson', data: { type: 'FeatureCollection', features: [] }, promoteId: 'oktmo' });
      map.addSource('studio-points', { type: 'geojson', data: { type: 'FeatureCollection', features: [] }, promoteId: 'oktmo' });
      map.addLayer({ id: 'st-fill', type: 'fill', source: 'municipal', paint: { 'fill-color': '#9ca3af', 'fill-opacity': .8 } });
      map.addLayer({ id: 'st-line', type: 'line', source: 'municipal', paint: { 'line-color': '#334155', 'line-width': .8 } });
      map.addLayer({ id: 'st-symbols', type: 'circle', source: 'studio-points', layout: { visibility: 'none' },
        paint: { 'circle-color': '#2563eb', 'circle-opacity': .85, 'circle-radius': ['coalesce', ['feature-state', 'radius'], 0],
          'circle-stroke-color': '#ffffff', 'circle-stroke-width': 1 } });
      map.on('click', 'st-fill', event => { const code = event.features?.[0]?.properties?.oktmo;
        if (code) selectTerritory(code); });
      map.on('mouseenter', 'st-fill', () => { map.getCanvas().style.cursor = 'pointer'; });
      map.on('mouseleave', 'st-fill', () => { map.getCanvas().style.cursor = ''; });
      state.mapReady = true; applyGeometry(); paint();
      if (state.data && state.limits.length) status('Карта готова.');
      if (state.pendingCamera) { map.jumpTo({ ...state.pendingCamera, pitch: 0 }); state.pendingCamera = null; }
    });
    map.on('moveend', () => { if (['pie', 'bars', 'stacked'].includes($('st-method').value) && state.mapReady && state.data) {
      clearMarkers(); renderDiagrams($('st-method').value); } });
  }
  function validFeatures() { return (state.geometry?.features || []).filter(item => !item.geometry_error && item.oktmo && item.geojson); }
  function applyGeometry() {
    if (!state.mapReady || !state.geometry || !state.anchors) return;
    const features = validFeatures();
    state.map.getSource('municipal').setData({ type: 'FeatureCollection', features: features.map(item => ({
      type: 'Feature', id: item.oktmo, properties: { oktmo: item.oktmo, name: item.name }, geometry: item.geojson })) });
    const points = features.map(item => { const anchor = state.anchors[item.oktmo]; return anchor && { type: 'Feature', id: item.oktmo,
      properties: { oktmo: item.oktmo, name: item.name, label: item.name, clearance_deg: anchor.clearance_deg },
      geometry: { type: 'Point', coordinates: anchor.coordinates } }; }).filter(Boolean);
    state.points = { type: 'FeatureCollection', features: points };
    state.map.getSource('studio-points').setData(state.points);
    const bounds = state.geometry.bounds;
    if (bounds?.length === 2) state.map.fitBounds([[bounds[0][1], bounds[0][0]], [bounds[1][1], bounds[1][0]]], { padding: 28, duration: 0 });
  }
  function chooseColor(hexA, hexB, fraction) { const rgb = [1, 3, 5].map(offset => Math.round(parseInt(hexA.slice(offset, offset + 2), 16) * (1 - fraction) + parseInt(hexB.slice(offset, offset + 2), 16) * fraction));
    return `#${rgb.map(v => v.toString(16).padStart(2, '0')).join('')}`; }
  function colors() {
    const key = $('st-palette').value, bins = Math.max(2, Math.min(9, Number($('st-bins').value) || 5));
    if (key === 'custom') { const selected = $('st-colors').value.split(',').map(v => v.trim());
      if (selected.length !== bins || !selected.every(v => /^#[0-9a-fA-F]{6}$/.test(v))) throw new Error(`Укажите ${bins} цветов в формате #RRGGBB`);
      return selected; }
    const base = palettes[key]; return Array.from({ length: bins }, (_, i) => { const position = i * (base.length - 1) / (bins - 1);
      return chooseColor(base[Math.floor(position)], base[Math.min(base.length - 1, Math.ceil(position))], position % 1); });
  }
  function bucket(value) { if (finite(value) === null || state.limits.length < 2) return -1;
    if (state.limits[0] === state.limits.at(-1)) return 0;
    for (let i = 0; i < state.limits.length - 1; i++) if (value <= state.limits[i + 1]) return i;
    return state.limits.length - 2; }
  function noData() { return '#94a3b8'; }
  function fillExpression() { const expression = ['match', ['feature-state', 'bucket'], -1, noData()];
    state.colors.forEach((color, i) => expression.push(i, color)); expression.push(noData()); return expression; }
  function clearMarkers() { state.markers.forEach(item => item.marker.remove()); state.markers = []; }
  function clearLabelMarkers() { state.labelMarkers.forEach(marker => marker.remove()); state.labelMarkers = []; }
  function renderLabelMarkers() {
    clearLabelMarkers();
    const showNames = $('st-names')?.checked;
    const showValues = $('st-values')?.checked;
    if (!state.mapReady || !state.points || (!showNames && !showValues)) return;
    const values = state.values || {};
    const isDark = document.documentElement.dataset.theme === 'dark';
    for (const point of state.points.features || []) {
      const text = [
        showNames ? point.properties?.name : '',
        showValues ? format(values[point.properties?.oktmo]) : ''
      ].filter(Boolean).join(' · ');
      if (!text) continue;
      const node = document.createElement('span');
      node.className = `st-map-label${isDark ? ' is-dark' : ''}`;
      node.textContent = text;
      state.labelMarkers.push(
        new maplibregl.Marker({ element: node, anchor: 'center' })
          .setLngLat(point.geometry.coordinates)
          .addTo(state.map)
      );
    }
  }
  function paint() {
    if (!state.mapReady || !state.geometry || !state.data) return;
    const map = state.map, method = $('st-method').value, symbolMode = method === 'symbols';
    try { state.colors = colors(); } catch (error) { status(error.message, true); return; }
    map.setLayoutProperty('base-light', 'visibility', $('st-basemap').value === 'light' ? 'visible' : 'none');
    map.setLayoutProperty('base-dark', 'visibility', $('st-basemap').value === 'dark' ? 'visible' : 'none');
    map.setPaintProperty('st-line', 'line-color', $('st-border').value);
    map.setPaintProperty('st-line', 'line-width', Number($('st-width').value));
    map.setPaintProperty('st-fill', 'fill-opacity', Number($('st-opacity').value));
    map.setPaintProperty('st-fill', 'fill-color', method === 'choropleth' ? fillExpression() : 'rgba(255,255,255,0.06)');
    map.setLayoutProperty('st-symbols', 'visibility', symbolMode ? 'visible' : 'none');
    map.setPaintProperty('st-symbols', 'circle-color', state.colors.at(-2) || state.colors.at(-1));
    const values = state.values, maximum = Math.max(0, ...Object.values(values).filter(v => finite(v) !== null && v > 0));
    for (const feature of validFeatures()) {
      const code = feature.oktmo, value = values[code];
      map.setFeatureState({ source: 'municipal', id: code }, { bucket: bucket(value) });
      const radius = finite(value) !== null && value > 0 && maximum > 0 ? Number($('st-radius').value) * Math.sqrt(value / maximum) : 0;
      map.setFeatureState({ source: 'studio-points', id: code }, { radius: radius >= 3 ? radius : 0 });
    }
    if (state.points) {
      map.getSource('studio-points').setData(state.points);
    }
    renderLabelMarkers();
    legend(); clearMarkers(); if (['pie', 'bars', 'stacked'].includes(method)) renderDiagrams(method);
    updateSelection();
    const isExtensive = state.source === 'history' && (extensive.has(state.indicator) || state.data?.kind === 'absolute') || state.source === 'landcover' && state.indicator.endsWith(':area');
    const warning = method === 'choropleth' && (isExtensive || state.source === 'custom') ?
      'Абсолютные величины на картограмме зависят от размера муниципалитета. Рассмотрите пропорциональные круги или нормирование.' :
      symbolMode && Object.values(values).some(v => finite(v) !== null && v < 0) ? 'Отрицательные значения не изображаются площадью круга.' : '';
    $('st-warning').textContent = warning; $('st-warning').hidden = !warning;
  }
  function renderDiagrams(method) {
    if (!state.points) return;
    const year = $('st-year').value, classes = state.landcover?.metadata?.classes || {};
    for (const point of state.points.features) {
      const code = point.properties.oktmo, value = state.values[code];
      if (finite(value) === null || value < 0) continue;
      const coordinates = point.geometry.coordinates, clearance = Number(point.properties.clearance_deg) || 0;
      const projected = state.map.project(coordinates);
      const clearancePx = Math.min(
        Math.hypot(state.map.project([coordinates[0] + clearance, coordinates[1]]).x - projected.x,
          state.map.project([coordinates[0] + clearance, coordinates[1]]).y - projected.y),
        Math.hypot(state.map.project([coordinates[0], coordinates[1] + clearance]).x - projected.x,
          state.map.project([coordinates[0], coordinates[1] + clearance]).y - projected.y));
      const baseWidth = method === 'pie' ? 25 : method === 'stacked' ? 42 : 24;
      const baseHeight = method === 'pie' ? 25 : method === 'stacked' ? 25 : 30;
      const scale = Math.min(1, 1.7 * clearancePx / Math.hypot(baseWidth, baseHeight));
      if (Math.max(baseWidth, baseHeight) * scale < 8) continue;
      const node = document.createElement('div'); node.className = 'st-diagram';
      node.style.width = `${baseWidth * scale}px`; node.style.height = `${baseHeight * scale}px`;
      if (method === 'pie' || method === 'stacked') {
        if (state.source !== 'landcover') continue;
        const rows = Object.entries(classes).map(([id, meta]) => ({ id, name: meta.name, color: meta.color,
          share: finite(state.landcover.territories?.[code]?.years?.[year]?.classes?.[id]?.share_pct) ?? 0 })).filter(row => row.share > 0);
        if (!rows.length) continue;
        if (method === 'pie') { let position = 0; const stops = rows.map(row => { const before = position; position += row.share;
          return `${row.color} ${before}% ${position}%`; }); node.classList.add('st-diagram-pie'); node.style.background = `conic-gradient(${stops.join(',')})`; }
        else { node.classList.add('st-diagram-stack'); rows.forEach(row => { const segment = document.createElement('span');
          segment.style.width = `${row.share}%`; segment.style.background = row.color; node.append(segment); }); }
      } else { const second = state.secondaryValues[code]; if (finite(second) === null || second < 0) continue;
        const max = Math.max(1, value, second); node.classList.add('st-diagram-bars');
        [value, second].forEach((amount, index) => { const bar = document.createElement('span'); bar.style.height = `${Math.max(2, 28 * amount / max) * scale}px`;
          bar.style.width = `${9 * scale}px`;
          bar.style.background = index ? '#ea580c' : '#2563eb'; node.append(bar); }); }
      node.title = `${point.properties.name}: ${format(value)} ${state.data.unit || ''}`;
      const marker = new maplibregl.Marker({ element: node, anchor: 'center' }).setLngLat(coordinates).addTo(state.map);
      state.markers.push({ marker, node, coordinates, width: baseWidth * scale, height: baseHeight * scale,
        priority: value });
    }
    suppressOverlaps();
  }
  function suppressOverlaps() {
    const mapRect = state.map.getContainer().getBoundingClientRect(), occupied = [];
    for (const selector of ['#st-legend', '.maplibregl-ctrl-top-right', '.maplibregl-ctrl-bottom-right']) {
      const element = $(selector.slice(1)) || document.querySelector(selector);
      if (!element) continue;
      const box = element.getBoundingClientRect();
      occupied.push({ left: box.left - mapRect.left, right: box.right - mapRect.left,
        top: box.top - mapRect.top, bottom: box.bottom - mapRect.top });
    }
    const overlaps = (a, b) => a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom;
    state.markers.sort((a, b) => b.priority - a.priority);
    for (const item of state.markers) {
      const center = state.map.project(item.coordinates), box = { left: center.x - item.width / 2 - 2,
        right: center.x + item.width / 2 + 2, top: center.y - item.height / 2 - 2,
        bottom: center.y + item.height / 2 + 2 };
      const visible = box.right > 0 && box.bottom > 0 && box.left < mapRect.width && box.top < mapRect.height &&
        !occupied.some(other => overlaps(box, other));
      item.node.style.display = visible ? '' : 'none';
      if (visible) occupied.push(box);
    }
  }
  function legend() { const box = $('st-legend'); box.replaceChildren(); if (!state.data) return;
    const title = document.createElement('strong'); title.textContent = $('st-legend-title').value || state.data.name; box.append(title);
    const method = $('st-method').value;
    if (method === 'choropleth') state.colors.forEach((color, index) => {
      if (index >= state.limits.length - 1) return;
      const row = document.createElement('div'), swatch = document.createElement('span'); swatch.className = 'st-swatch'; swatch.style.background = color;
      row.append(swatch, document.createTextNode(`${format(state.limits[index])} – ${format(state.limits[index + 1])}`)); box.append(row);
    });
    else if (['pie', 'stacked'].includes(method) && state.source === 'landcover') {
      Object.values(state.landcover.metadata.classes).forEach(item => { const row = document.createElement('div'), swatch = document.createElement('span');
        swatch.className = 'st-swatch'; swatch.style.background = item.color;
        row.append(swatch, document.createTextNode(item.name)); box.append(row); });
    } else { const p = document.createElement('p'); p.textContent = method === 'symbols' ?
      'Площадь видимого круга пропорциональна положительному значению; круги менее 3 px скрыты, максимум ' + $('st-radius').value + ' px.' :
      method === 'pie' ? 'Секторы: доли классов ESA WorldCover.' : method === 'stacked' ? 'Составные столбцы: доли классов ESA WorldCover.' :
      'Столбцы: два сопоставимых показателя.'; box.append(p); }
    const missing = document.createElement('div'), swatch = document.createElement('span'); swatch.className = 'st-swatch'; swatch.style.background = noData();
    missing.append(swatch, document.createTextNode('Нет данных')); box.append(missing);
    const note = document.createElement('p'); note.textContent = `${state.data.unit || 'Единица не указана'} · ${$('st-class-method').selectedOptions[0]?.textContent || ''}`; box.append(note);
  }
  function histogram() {
    if (state.chart) state.chart.destroy(); state.chart = null;
    if (!state.limits.length || !window.Chart) {
      window.GeoAtlasWorkspace?.detachChartDataTable('st-histogram');
      return;
    }
    const counts = Array.from({ length: Math.max(1, state.limits.length - 1) }, () => 0);
    Object.values(state.values).forEach(value => { const index = bucket(value); if (index >= 0 && index < counts.length) counts[index]++; });
    const labels = counts.map((_, i) => `${format(state.limits[i])}–${format(state.limits[i + 1])}`);
    const canvas = $('st-histogram');
    state.chart = new Chart(canvas, { type: 'bar', data: { labels,
      datasets: [{ label: 'Муниципалитетов', data: counts, backgroundColor: state.colors }] },
    options: { responsive: true, maintainAspectRatio: false, animation: false, plugins: { legend: { display: false } },
      scales: { x: { ticks: { maxRotation: 45, minRotation: 0, font: { size: 9 } } }, y: { beginAtZero: true, ticks: { precision: 0 } } } } });
    window.GeoAtlasWorkspace?.attachChartDataTable(
      canvas,
      `Распределение значений: ${state.data?.name || 'Показатель'}`,
      labels,
      [{ label: 'Муниципалитетов', data: counts }],
      { labelHeader: 'Интервал' }
    );
  }
  function updateSelection() { const box = $('st-selection');
    if (state.selectionChart) { state.selectionChart.destroy(); state.selectionChart = null; }
    window.GeoAtlasWorkspace?.detachChartDataTable('st-pie-canvas');
    if (!state.selected || !state.geometry) { box.textContent = 'Выберите территорию на карте.'; $('st-pie').replaceChildren(); return; }
    const feature = validFeatures().find(item => item.oktmo === state.selected), value = state.values[state.selected];
    box.textContent = `${feature?.name || state.selected} · ОКТМО ${state.selected}: ${format(value)} ${state.data?.unit || ''}`;
    $('st-pie').replaceChildren(); if (state.source !== 'landcover' || !window.Chart) return;
    const classes = state.landcover?.metadata?.classes || {}, year = $('st-year').value;
    const rows = Object.entries(classes).map(([id, meta]) => ({ name: meta.name, color: meta.color,
      share: state.landcover?.territories?.[state.selected]?.years?.[year]?.classes?.[id]?.share_pct })).filter(row => row.share > 0);
    if (!rows.length) return;
    const canvas = document.createElement('canvas'); canvas.id = 'st-pie-canvas'; $('st-pie').append(canvas);
    state.selectionChart = new Chart(canvas, { type: 'doughnut', data: { labels: rows.map(r => r.name),
      datasets: [{ data: rows.map(r => r.share), backgroundColor: rows.map(r => r.color) }] },
    options: { animation: false, plugins: { legend: { display: false } } } });
    window.GeoAtlasWorkspace?.attachChartDataTable(
      canvas,
      `Земной покров: ${feature?.name || state.selected}`,
      rows.map(r => r.name),
      [{ label: 'Доля, %', data: rows.map(r => r.share) }],
      { labelHeader: 'Класс покрова', anchorEl: $('st-pie') }
    );
  }
  function selectTerritory(code) { state.selected = code; updateSelection(); }
  async function classify() { if (!state.data) return;
    state.classifyAbort?.abort(); const controller = state.classifyAbort = new AbortController();
    const sequence = ++state.classSequence;
    const values = Object.values(state.values), bins = Math.max(2, Math.min(9, Number($('st-bins').value) || 5));
    if ($('st-bins')) $('st-bins').value = String(bins);
    const method = $('st-class-method').value;
    const manual = method === 'manual' ? $('st-manual').value.split(',').map(item => Number(item.trim())) : null;
    const valid = values.filter(v => finite(v) !== null), centered = valid.some(v => v < 0) && valid.some(v => v > 0) && $('st-palette').value === 'diverging';
    try { const result = await json('/api/studio/classify', { method: 'POST', signal: controller.signal, headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ values, method, bins, manual, center: centered && method !== 'manual' ? 0 : null }) });
      if (sequence !== state.classSequence) return; state.limits = result.limits;
      $('st-breaks').textContent = result.limits.length ? `Границы: ${result.limits.map(format).join(' · ')}; наблюдений: ${result.observations}` : 'Нет числовых наблюдений.';
      paint(); histogram(); status(state.mapReady ? 'Карта готова.' : 'Подготовка карты…');
    } catch (error) { if (error.name !== 'AbortError' && sequence === state.classSequence) status(error.message, true); }
  }
  function updateDataMeta() { if (!state.data) return;
    const count = Object.values(state.values).filter(v => finite(v) !== null).length;
    $('st-data-meta').textContent = `${state.data.name} · ${state.data.unit || 'Единица не указана'} · ${state.data.source || 'Источник не указан'}.`;
    $('st-coverage').textContent = `${count} из ${validFeatures().length} муниципалитетов с данными. ${state.data.note || ''}`;
    $('st-map-title').textContent = $('st-title').value || state.data.name;
    $('st-map-subtitle').textContent = `${$('st-year').selectedOptions[0]?.textContent || ''} · ${state.data.unit || ''}`;
  }
  function historyIndicators(catalog) { return catalog.indicators.map(item => [item.id, item.name]); }
  function landIndicators(land) { return Object.entries(land.metadata.classes).flatMap(([id, value]) => [
    [`${id}:share`, `${value.name} · доля, %`], [`${id}:area`, `${value.name} · площадь, км²`] ]); }
  function terrainIndicators() { return Object.entries(terrainFields).map(([id, values]) => [id, values[0]]); }
  async function regionResources(signal) { const region = state.region;
    const [geometry, anchors] = await Promise.all([
      memo(cache.geometry, region, () => json(api('/api/analytics/geometry', { region }), { signal })),
      memo(cache.anchors, region, () => json(api('/api/studio/anchors', { region }), { signal }))]);
    state.geometry = geometry; state.anchors = anchors.points;
    if (state.mapReady) applyGeometry();
  }
  function revision() {
    const linked = !state.assignment && !state.projectId && params.get('indicator') === state.indicator
      && params.get('region') === state.region && /^\d+$/.test(params.get('version') || '');
    const version = state.pendingSnapshot?.version || state.assignment?.datasetVersion ||
      (linked ? Number(params.get('version')) : undefined);
    return Number.isInteger(version) && state.indicator.startsWith('stat_') ? {version} : {};
  }
  async function sourceCatalog(signal) { const region = state.region, source = state.source;
    if (source === 'history') { const catalog = await memo(cache.catalog, region + ':' + (revision().version || ''), () => json(api('/api/timeline/catalog', { region, studio: true, ...revision() }), { signal }));
      state.historyCatalog = catalog;
      if (revision().version && !catalog.indicators.some(i => i.id === state.indicator))
        throw Error('Сохранённая версия недоступна на текущих границах');
      setOptions($('st-indicator'), historyIndicators(catalog), state.indicator); }
    else if (source === 'landcover') { const land = await memo(cache.landcover, region, () => json(api('/api/analytics/land-cover', { region, include_geometry: 'false' }), { signal }));
      state.landcover = land; setOptions($('st-indicator'), landIndicators(land), state.indicator); }
    else if (source === 'terrain') { setOptions($('st-indicator'), terrainIndicators(), state.indicator); }
    else setOptions($('st-indicator'), [['custom', state.customMeta?.name || 'Импорт CSV']], 'custom');
    state.indicator = $('st-indicator').value;
    $('st-import-panel').hidden = source !== 'custom';
    for (const item of $('st-method').options) if (['pie', 'stacked'].includes(item.value)) item.disabled = source !== 'landcover';
    if (source !== 'landcover' && ['pie', 'stacked'].includes($('st-method').value)) $('st-method').value = 'choropleth';
  }
  async function dataset(signal) { const region = state.region, source = state.source, indicator = state.indicator;
    if (source === 'history') {
      const data = await memo(cache.series, `${region}:${indicator}:${revision().version || ''}`, () => json(api('/api/timeline/series', { region, indicator, ...revision() }), { signal }));
      setOptions($('st-year'), data.years.map(year => [year, year]), state.year || data.years.at(-1));
      state.year = $('st-year').value;
      return { name: data.metadata.name, unit: data.metadata.unit, kind: data.metadata.kind, version: data.metadata.dataset_version,
        source: data.metadata.imported ? data.metadata.attribution + ' · № ' + data.metadata.dataset_version + ' · ' + data.metadata.source_url : data.metadata.source_url || data.dataset.catalog_url || 'БДМО Росстата',
        note: data.quality_note || data.methodology_note,
        values: Object.fromEntries(data.territories.map(t => [t.oktmo, t.series[state.year] ?? null])) };
    }
    if (source === 'terrain') {
      const data = await memo(cache.terrain, region, () => json(api('/api/studio/terrain', { region }), { signal }));
      setOptions($('st-year'), [['dem', 'Набор Copernicus DEM GLO-30']], 'dem'); state.year = 'dem';
      return { name: terrainFields[indicator]?.[0] || indicator, unit: terrainFields[indicator]?.[1] || '',
        source: 'Copernicus DEM GLO-30 (DSM)', note: 'Муниципальный агрегат, не измерение каждой точки.',
        values: Object.fromEntries(Object.entries(data.municipalities).map(([code, row]) => [code, finite(row[indicator])])) };
    }
    if (source === 'landcover') {
      const land = state.landcover || await memo(cache.landcover, region, () => json(api('/api/analytics/land-cover', { region, include_geometry: 'false' }), { signal }));
      const [classId, metric] = indicator.split(':');
      setOptions($('st-year'), land.metadata.years.map(year => [year, land.metadata.products?.[year] || year]), state.year || land.metadata.years.at(-1));
      state.year = $('st-year').value;
      return { name: `${land.metadata.classes[classId]?.name || classId} · ${metric === 'share' ? 'доля' : 'площадь'}`,
        unit: metric === 'share' ? '%' : 'км²',
        source: `${land.metadata.attribution} · ${land.metadata.source_url}`,
        note: land.metadata.methodology_warning,
        values: Object.fromEntries(Object.entries(land.territories).map(([code, row]) => [code,
          finite(row.years?.[state.year]?.classes?.[classId]?.[metric === 'share' ? 'share_pct' : 'area_km2'])])) };
    }
    setOptions($('st-year'), [[state.customMeta?.year || '', state.customMeta?.year || 'Год не указан']], state.customMeta?.year || '');
    state.year = $('st-year').value;
    return { name: state.customMeta?.name || 'Пользовательский показатель', unit: state.customMeta?.unit || '',
      source: state.customMeta?.source || 'Источник не указан', note: 'Пользовательский набор не добавлен в общую базу.', values: state.custom || {} };
  }
  async function secondaryDataset(signal) {
    const method = $('st-method').value, source = state.source, selected = $('st-secondary').value;
    const seq = ++state.secondarySequence;
    if (method !== 'bars' || !selected || selected === state.indicator) { state.secondaryValues = {}; return; }
    if (source === 'history') { const second = await memo(cache.series, `${state.region}:${selected}:${revision().version || ''}`,
      () => json(api('/api/timeline/series', { region: state.region, indicator: selected, ...revision() }), { signal }));
      if (seq !== state.secondarySequence) return;
      state.secondaryValues = Object.fromEntries(second.territories.map(t => [t.oktmo, t.series[state.year] ?? null])); }
    else if (source === 'landcover') { const [id, metric] = selected.split(':');
      state.secondaryValues = Object.fromEntries(Object.entries(state.landcover.territories).map(([code, row]) => [code,
        finite(row.years?.[state.year]?.classes?.[id]?.[metric === 'share' ? 'share_pct' : 'area_km2'])])); }
    else state.secondaryValues = {};
  }
  function secondaryOptions() { const selection = $('st-secondary'), source = state.source, unit = state.data?.unit;
    const primary = state.historyCatalog?.indicators.find(i => i.id === state.indicator);
    const noSymbols = source === 'history' && primary?.signed;
    $('st-method').querySelector('option[value="symbols"]').disabled = !!noSymbols;
    if (noSymbols && $('st-method').value === 'symbols') $('st-method').value = 'choropleth';
    const choices = [...$('st-indicator').options].filter(item => item.value !== state.indicator && (
      source === 'landcover' ? item.value.endsWith(state.indicator.split(':')[1]) :
      source === 'history' ? state.historyCatalog?.indicators.find(ind => ind.id === item.value && ind.unit === unit && ind.kind === state.data?.kind &&
        (!primary?.kind || (!primary.signed && !ind.signed && primary.version === ind.version)) &&
        ind.years.includes(Number(state.year))) : false));
    setOptions(selection, choices.map(item => [item.value, item.textContent]), state.pendingSnapshot?.secondary || selection.value);
    $('st-method').querySelector('option[value="bars"]').disabled = !choices.length;
    if (!choices.length && $('st-method').value === 'bars') $('st-method').value = 'choropleth';
    $('st-secondary-wrap').hidden = $('st-method').value !== 'bars';
  }
  async function load(all = false) { const sequence = ++state.sequence; state.abort?.abort(); state.abort = new AbortController();
    const signal = anySignal(); status('Загрузка данных…');
    try { if (all || !state.geometry) await regionResources(signal);
      await sourceCatalog(signal); if (sequence !== state.sequence) return;
      state.data = await dataset(signal); if (sequence !== state.sequence) return;
      state.values = { ...state.data.values };
      if (state.pendingSnapshot && state.pendingSnapshot.source === state.source && state.pendingSnapshot.indicator === state.indicator &&
        String(state.pendingSnapshot.year) === String(state.year)) {
        const saved = state.pendingSnapshot;
        state.values = { ...saved.values };
        if (saved.version) Object.assign(state.data, { source: saved.attribution, name: saved.name, unit: saved.unit,
          kind: saved.kind, version: saved.version, note: saved.note });
      }
      secondaryOptions(); await secondaryDataset(signal); if (sequence !== state.sequence) return;
      updateDataMeta(); await classify(); await updateOverlays();
      syncStudioContext();
      window.GeoAtlasTelemetry?.open(`studio:${state.region}`);
    } catch (error) { if (error.name !== 'AbortError' && sequence === state.sequence) status(error.message, true); }
  }
  function showSource() { $('st-source').value = state.source; $('st-region').value = state.region; }
  async function updateOverlays() { if (!state.mapReady) return;
    if (!$('st-hydro').checked && !$('st-centers').checked) { for (const id of ['st-rivers', 'st-water', 'st-centers-layer'])
      if (state.map.getLayer(id)) state.map.setLayoutProperty(id, 'visibility', 'none'); return; }
    const region = state.region;
    const data = await memo(cache.overlays, region, () => json(api('/api/studio/overlays', { region })));
    if (region !== state.region) return;
    state.overlays = data;
    if ($('st-centers').checked) { const features = data.centers.map((item, index) => ({ type: 'Feature', id: index,
      properties: { name: item.name }, geometry: { type: 'Point', coordinates: [item.lon, item.lat] } }));
      if (!state.map.getSource('st-centers-data')) state.map.addSource('st-centers-data', { type: 'geojson', data: { type: 'FeatureCollection', features } });
      else state.map.getSource('st-centers-data').setData({ type: 'FeatureCollection', features });
      if (!state.map.getLayer('st-centers-layer')) state.map.addLayer({ id: 'st-centers-layer', type: 'circle', source: 'st-centers-data',
        paint: { 'circle-radius': 3.5, 'circle-color': '#ffffff', 'circle-stroke-color': '#1d4ed8', 'circle-stroke-width': 1.3 } });
      state.map.setLayoutProperty('st-centers-layer', 'visibility', 'visible');
    } else if (state.map.getLayer('st-centers-layer')) state.map.setLayoutProperty('st-centers-layer', 'visibility', 'none');
    for (const [kind, id, type, color] of [['rivers', 'st-rivers', 'line', '#2563eb'], ['water_bodies', 'st-water', 'fill', '#60a5fa']]) {
      if (!$('st-hydro').checked || !data.hydro_urls[kind]) { if (state.map.getLayer(id)) state.map.setLayoutProperty(id, 'visibility', 'none'); continue; }
      const sourceId = `${id}-source`;
      if (!state.map.getSource(sourceId)) state.map.addSource(sourceId, { type: 'geojson', data: data.hydro_urls[kind] });
      else if (state.overlayRegion !== region) state.map.getSource(sourceId).setData(data.hydro_urls[kind]);
      if (!state.map.getLayer(id)) state.map.addLayer({ id, type, source: sourceId, paint: type === 'line' ?
        { 'line-color': color, 'line-width': 1.2 } : { 'fill-color': color, 'fill-opacity': .65 } });
      state.map.setLayoutProperty(id, 'visibility', 'visible');
    }
    state.overlayRegion = region;
  }
  function headerColumns(text) { const first = text.replace(/^\ufeff/, '').split(/\r?\n/)[0] || '';
    const delim = first.split(';').length > first.split(',').length ? ';' : ',';
    return first.split(delim).map(value => value.replace(/^"|"$/g, '').trim()); }
  async function previewFile() { const file = $('st-file').files[0]; $('st-import-preview').replaceChildren();
    if (!file) return; if (file.size > 256 * 1024) { status('CSV превышает 256 КБ.', true); return; }
    const text = await file.text(), fields = headerColumns(text);
    setOptions($('st-column'), fields.filter(name => name && name !== 'ОКТМО').map(name => [name, name]));
    const lines = text.split(/\r?\n/).slice(1, 7), delimiter = fields.length > 1 && text.split(/\r?\n/)[0].includes(';') ? ';' : ',';
    lines.forEach((line, index) => { const cells = line.split(delimiter), row = document.createElement('tr');
      [index + 2, cells[fields.indexOf('ОКТМО')] || '', cells[fields.indexOf($('st-column').value)] || '', 'Предпросмотр'].forEach(value => {
        const cell = document.createElement('td'); cell.textContent = value; row.append(cell); }); $('st-import-preview').append(row); });
    status('Проверьте столбец, год, единицу и источник перед импортом.');
  }
  async function importCsv() { const file = $('st-file').files[0]; if (!file || !$('st-column').value) return status('Выберите CSV и столбец значения.', true);
    const form = new FormData(); form.set('region', state.region); form.set('column', $('st-column').value); form.set('file', file);
    try { const result = await json('/api/studio/import', { method: 'POST', body: form });
      $('st-import-preview').replaceChildren(); result.preview.forEach(item => { const row = document.createElement('tr');
        [item.row, item.oktmo, item.raw, item.status].forEach(value => { const cell = document.createElement('td'); cell.textContent = value; row.append(cell); });
        $('st-import-preview').append(row); });
      $('st-import-issues').textContent = `${result.matched} сопоставлено, ${result.with_data} с числом; ошибок: ${result.issues.length}. ` +
        result.issues.slice(0, 8).map(item => `Строка ${item.row}: ${item.reason}`).join(' · ');
      if (result.issues.length) return status('Исправьте ошибки CSV перед применением.', true);
      state.custom = result.values;
      state.customMeta = { name: $('st-custom-name').value.trim() || $('st-column').value,
        unit: $('st-custom-unit').value.trim(), year: String($('st-custom-year').value), source: $('st-custom-source').value.trim() };
      if (!state.customMeta.unit || !/^\d{4}$/.test(state.customMeta.year) || !state.customMeta.source)
        return status('Укажите единицу, год и источник.', true);
      state.source = 'custom'; state.indicator = 'custom'; await load(); status(`${result.with_data} значений нанесено на карту.`);
    } catch (error) { status(error.message, true); }
  }
  function projectState() { const map = state.map; return { version: 1, region: state.region, source: state.source,
    indicator: state.indicator, year: state.year, custom: state.custom || {}, customMeta: state.customMeta || {},
    colors: state.colors, settings: Object.fromEntries(['method','secondary','class-method','bins','manual','palette','colors',
      'border','width','opacity','radius','basemap','names','values','hydro','centers','legend-title','title','subtitle',
      'author','paper','orientation','legend-place'].map(key => { const element = $(`st-${key}`);
        return [key, element.type === 'checkbox' ? element.checked : element.value]; })),
    camera: map ? { center: [map.getCenter().lng, map.getCenter().lat], zoom: map.getZoom(), bearing: map.getBearing() } : null,
    snapshot: { source: state.source, indicator: state.indicator, year: state.year, values: { ...state.values },
      limits: [...state.limits], secondary: $('st-secondary').value, version: state.data?.version, name: state.data?.name, kind: state.data?.kind, unit: state.data?.unit, attribution: state.data?.source,
      note: state.data?.note, coverage: Object.values(state.values).filter(v => finite(v) !== null).length } };
  }
  async function saveProject(duplicate = false) { if (!state.data || state.saving) return;
    state.saving = true;
    if ($('st-save')) $('st-save').disabled = true;
    if ($('st-duplicate')) $('st-duplicate').disabled = true;
    const title = $('st-title').value.trim() || 'Тематическая карта';
    const payload = { title: `Map Studio · ${title}`, description: $('st-subtitle').value.trim(), region: state.region,
      state: { studio: projectState(), layers: [], objects: [] } };
    try { const update = state.projectId && !duplicate; const response = await json(update ? `/api/laboratory/projects/${state.projectId}` : '/api/laboratory/projects',
      { method: update ? 'PUT' : 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) });
      state.projectId = response.project.id;
      state.dirty = false;
      if (state.assignment) { await json(`/api/education/assignments/${state.assignment.id}/work`, { method: 'PUT',
        headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ project_id: state.projectId }) });
        status(`Карта сохранена. Задание «${state.assignment.title}» готово к отправке.`);
      } else status(`Карта сохранена в проектах лаборатории (№${state.projectId}).`);
      const nextParams = new URLSearchParams({ project: state.projectId });
      if (state.assignment) nextParams.set('assignment', state.assignment.id);
      if (state.returnUrl) nextParams.set('return', state.returnUrl);
      history.replaceState(null, '', `/studio?${nextParams}`);
    } catch (error) { status(error.message, true, error.status === 401); }
    finally {
      state.saving = false;
      if ($('st-save')) $('st-save').disabled = false;
      if ($('st-duplicate')) $('st-duplicate').disabled = false;
    }
  }
  async function restore(saved, projectId = null) {
    if (!saved || saved.version !== 1 || !regions.has(saved.region) || !['history','terrain','landcover','custom'].includes(saved.source) ||
      typeof saved.indicator !== 'string' || saved.indicator.length > 100 || !saved.settings || typeof saved.settings !== 'object')
      throw new Error('Некорректный JSON проекта Map Studio');
    const custom = saved.custom || {}, snapshot = saved.snapshot || {};
    if (Object.keys(custom).length > 100 || Object.entries(custom).some(([code, value]) => !/^\d{8}$/.test(code) ||
      value !== null && finite(value) === null) || Object.keys(snapshot.values || {}).length > 100 ||
      Object.entries(snapshot.values || {}).some(([code, value]) => !/^\d{8}$/.test(code) || value !== null && finite(value) === null))
      throw new Error('Некорректные ОКТМО или числа в JSON проекта');
    state.projectId = projectId; state.region = saved.region; state.source = saved.source; state.indicator = saved.indicator;
    state.year = saved.year; state.custom = custom; state.customMeta = saved.customMeta || {};
    state.pendingSnapshot = snapshot; showSource();
    Object.entries(saved.settings).forEach(([key, value]) => { const element = $(`st-${key}`);
      if (element && (typeof value === 'string' || typeof value === 'boolean' || typeof value === 'number')) {
        if (element.type === 'checkbox') element.checked = !!value; else element.value = String(value); } });
    await load(true);
    const camera = saved.camera;
    if (camera && Array.isArray(camera.center) && camera.center.length === 2 &&
      camera.center.every(v => finite(v) !== null) && Math.abs(camera.center[0]) <= 180 && Math.abs(camera.center[1]) <= 85 &&
      finite(camera.zoom) !== null && camera.zoom >= 0 && camera.zoom <= 20 && finite(camera.bearing) !== null) {
      if (state.mapReady) state.map.jumpTo({ center: camera.center, zoom: camera.zoom, bearing: camera.bearing, pitch: 0 });
      else state.pendingCamera = camera;
    }
  }
  async function openProject(id) { try { const project = (await json(`/api/laboratory/projects/${encodeURIComponent(id)}`)).project;
    const saved = project.state?.studio; if (!saved || saved.version !== 1) return status('Это проект лаборатории, а не Map Studio.', true);
    await restore(saved, project.id);
    state.dirty = false;
    $('st-project-dialog').close(); status(`Открыта карта «${project.title}».`);
  } catch (error) { status(error.message, true, error.status === 401); } }
  async function importProjectJson() { const file = $('st-json-file').files[0]; if (!file) return;
    if (file.size > 512 * 1024) { $('st-json-file').value = ''; status('JSON проекта превышает 512 КБ.', true); $('st-status')?.scrollIntoView({ behavior: 'smooth', block: 'nearest' }); return; }
    try {
      let document;
      try { document = JSON.parse(await file.text()); } catch (_) { throw new Error('Некорректный JSON-файл проекта Map Studio.'); }
      if (document.type !== 'GeoAtlasMapStudio' || document.version !== 1) throw new Error('Неизвестный формат JSON проекта Map Studio');
      await restore(document.project);
      state.dirty = true;
      history.replaceState(null, '', '/studio'); status('JSON проекта открыт. Сохраните его в личных картах при необходимости.');
    } catch (error) {
      status(error.message || 'Ошибка чтения файла JSON.', true);
      $('st-status')?.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    } finally {
      $('st-json-file').value = '';
    } }
  async function listProjects() { try { const projects = (await json('/api/laboratory/projects')).projects.filter(item => item.title.startsWith('Map Studio · '));
    const box = $('st-project-list'); box.replaceChildren(); if (!projects.length) box.textContent = 'Сохранённых карт пока нет. Выберите показатель, настройте легенду и нажмите «Сохранить».';
    projects.forEach(project => {
      const row = document.createElement('div'), title = document.createElement('span'), button = document.createElement('button');
      const regionLabel = project.region === 'krasnodar' ? 'Краснодарский край' : project.region === 'rostov' ? 'Ростовская обл.' : (project.region || '');
      const rawDate = project.updated_at || project.created_at;
      const dateLabel = rawDate ? new Date(rawDate).toLocaleDateString('ru-RU') : '';
      title.textContent = [project.title, regionLabel, dateLabel].filter(Boolean).join(' · ');
      button.textContent = 'Открыть'; button.onclick = () => openProject(project.id); row.append(title, button); box.append(row);
    });
    const dlg = $('st-project-dialog'); dlg.showModal(); window.GeoAtlasA11y?.trapFocus(dlg, $('st-projects')); } catch (error) { status(error.message, true, error.status === 401); } }
  async function removeProject() { if (!state.projectId) return status('Сначала откройте сохранённую карту.', true);
    if (!confirm('Удалить эту карту? Отправленные работы Education останутся в журнале.')) return;
    try { await request(`/api/laboratory/projects/${state.projectId}`, { method: 'DELETE' }); state.projectId = null; state.dirty = false;
      history.replaceState(null, '', '/studio'); status('Карта удалена.'); } catch (error) { status(error.message, true, error.status === 401); } }
  function exportPayload() { return { region: state.region, title: state.data.name, indicator: state.indicator,
    unit: state.data.unit || '', year: String(state.year), source: state.data.source || '', values: state.values }; }
  function download(blob, name) { const link = document.createElement('a'), url = URL.createObjectURL(blob);
    link.href = url; link.download = name; link.click(); setTimeout(() => URL.revokeObjectURL(url), 2000); }
  async function dataExport(kind) { try { const response = await request(`/api/studio/export.${kind}`, { method: 'POST',
    headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(exportPayload()) });
    download(await response.blob(), `geoatlas-studio-${state.region}-${state.year}.${kind}`);
  } catch (error) { status(error.message, true); } }
  function mapSnapshot() { const canvas = state.map?.getCanvas(); if (!canvas) throw new Error('Карта ещё не загружена');
    const out = document.createElement('canvas'); out.width = canvas.width; out.height = canvas.height;
    const context = out.getContext('2d'); context.fillStyle = '#ffffff'; context.fillRect(0, 0, out.width, out.height);
    context.drawImage(canvas, 0, 0);
    const dpr = window.devicePixelRatio || 1, bearing = state.map.getBearing() * Math.PI / 180;
    context.fillStyle = 'rgba(255,255,255,.9)'; context.fillRect(12 * dpr, (out.height / dpr - 70) * dpr, 120 * dpr, 55 * dpr);
    context.fillStyle = '#111827'; context.font = `${12 * dpr}px sans-serif`;
    context.fillText('N', 24 * dpr, (out.height / dpr - 48) * dpr);
    context.beginPath(); context.moveTo(24 * dpr, (out.height / dpr - 44) * dpr);
    context.lineTo((24 + 9 * Math.sin(bearing)) * dpr, (out.height / dpr - 30 - 9 * Math.cos(bearing)) * dpr);
    context.strokeStyle = '#111827'; context.lineWidth = 2 * dpr; context.stroke();
    const center = state.map.getCenter(), metresPerPx = 156543.03392 * Math.cos(center.lat * Math.PI / 180) / 2 ** state.map.getZoom();
    const km = Math.max(1, Math.pow(10, Math.floor(Math.log10(100 * metresPerPx / 1000))));
    const bar = Math.min(100, km * 1000 / metresPerPx);
    context.fillRect(45 * dpr, (out.height / dpr - 27) * dpr, bar * dpr, 2 * dpr);
    context.fillText(`${km} км`, 45 * dpr, (out.height / dpr - 34) * dpr);
    return out;
  }
  function layout() { const sheet = $('st-print-sheet'), content = $('st-print-content');
    sheet.classList.toggle('st-a3', $('st-paper').value === 'A3');
    content.classList.toggle('bottom', $('st-legend-place').value === 'bottom');
    $('st-print-title').textContent = $('st-title').value || state.data.name;
    $('st-print-subtitle').textContent = $('st-subtitle').value;
    $('st-print-map').src = mapSnapshot().toDataURL('image/png');
    const copiedLegend = $('st-legend').cloneNode(true);
    $('st-print-legend').replaceChildren(...Array.from(copiedLegend.childNodes));
    $('st-print-meta').textContent = `${state.data.name} · ${state.data.unit || 'Единица не указана'} · ${state.year}. ` +
      `Источник: ${state.data.source || 'не указан'}. Классификация: ${$('st-class-method').selectedOptions[0]?.textContent || '—'}. ` +
      `Автор: ${$('st-author').value || 'не указан'}. Дата: ${new Date().toLocaleDateString('ru-RU')}. ` +
      `${state.data.note || ''}`;
    return sheet;
  }
  function paperStyle() { let styleElement = $('st-page-style'); if (!styleElement) { styleElement = document.createElement('style');
    styleElement.id = 'st-page-style'; document.head.append(styleElement); }
    styleElement.textContent = `@media print{@page{size:${$('st-paper').value} ${$('st-orientation').value};margin:10mm}}`; }
  async function printPreview(print = false) { try { layout(); paperStyle(); const dlg = $('st-print-dialog'); dlg.showModal();
    window.GeoAtlasA11y?.trapFocus(dlg, print ? $('st-pdf') : $('st-preview'));
    if (print) { await $('st-print-map').decode(); window.print(); }
  } catch (error) { status(`Экспорт карты не удался: ${error.message}`, true); } }
  function pngExport() { try { const map = mapSnapshot(), out = document.createElement('canvas');
    const side = $('st-legend-place').value === 'right', legendWidth = side ? 340 : 0, footer = side ? 140 : 280;
    out.width = Math.max(900, map.width + legendWidth); out.height = map.height + 100 + footer;
    const c = out.getContext('2d'); c.fillStyle = '#ffffff'; c.fillRect(0, 0, out.width, out.height);
    c.fillStyle = '#111827'; c.font = 'bold 26px sans-serif'; c.fillText($('st-title').value || state.data.name, 25, 40);
    c.font = '16px sans-serif'; c.fillText($('st-subtitle').value || `${state.data.name} · ${state.year}`, 25, 69);
    c.drawImage(map, 0, 95, map.width, map.height);
    const left = side ? map.width + 20 : 25, top = side ? 115 : map.height + 115;
    c.font = 'bold 16px sans-serif'; c.fillText($('st-legend-title').value || state.data.name, left, top);
    c.font = '14px sans-serif'; state.colors.forEach((color, index) => { if (index >= state.limits.length - 1 || $('st-method').value !== 'choropleth') return;
      c.fillStyle = color; c.fillRect(left, top + 16 + index * 25, 18, 14); c.fillStyle = '#111827';
      c.fillText(`${format(state.limits[index])} – ${format(state.limits[index + 1])}`, left + 28, top + 29 + index * 25); });
    c.fillStyle = noData(); c.fillRect(left, top + 20 + state.colors.length * 25, 18, 14); c.fillStyle = '#111827';
    c.fillText('Нет данных', left + 28, top + 33 + state.colors.length * 25);
    c.font = '12px sans-serif'; const notes = [`${state.data.unit || 'Единица не указана'} · ${state.year} · ${$('st-class-method').selectedOptions[0]?.textContent || ''}`,
      `Источник: ${state.data.source || 'не указан'}`, 'Современные границы МО · геометрия © OpenStreetMap (ODbL 1.0) · подложка © Esri'];
    notes.forEach((line, index) => c.fillText(line.slice(0, 125), 25, out.height - 55 + index * 16));
    out.toBlob(blob => { if (blob) download(blob, `geoatlas-studio-${state.region}-${state.year}.png`); }, 'image/png');
  } catch (error) { status(`PNG не создан: ${error.message}`, true); } }
  async function educationContext() { const id = params.get('assignment'); if (!id) return;
    try { const assignment = (await json(`/api/education/assignments/${encodeURIComponent(id)}`)).assignment;
      const spec = assignment.specification, initial = spec.initial_settings?.studio; if (!initial) return;
      state.assignment = { id, title: spec.title, datasetVersion: initial.datasetVersion }; state.region = spec.region;
      state.source = initial.source || 'history'; state.indicator = initial.indicator || 'population_density';
      state.year = initial.year || null; $('st-method').value = initial.method || 'choropleth';
      showSource(); const send = document.createElement('button'); send.id = 'st-submit'; send.textContent = 'Отправить преподавателю';
      $('st-save').after(send); send.onclick = async () => { if (!state.projectId) return status('Сначала сохраните карту.', true);
        try { await json(`/api/education/assignments/${id}/submissions`, { method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ project_id: state.projectId, description: $('st-subtitle').value.trim() || 'Тематическая карта Map Studio' }) });
          status('Неизменяемый снимок карты отправлен преподавателю.'); } catch (error) { status(error.message, true); } };
      status(`Задание: ${spec.title}. Сохраните карту перед отправкой.`);
    } catch (error) { status(error.message, true); }
  }
  function controls() {
    document.querySelectorAll('.st-panel-toggle').forEach((button) => button.addEventListener('click', () => {
      const panel = button.closest('.st-panel');
      const expanded = panel.classList.toggle('expanded');
      button.setAttribute('aria-expanded', String(expanded));
      button.textContent = button.textContent.replace(/[▾▴]$/, expanded ? '▴' : '▾');
      setTimeout(() => state.map?.resize(), 0);
    }));
    $('st-region').value = state.region; $('st-basemap').value = document.documentElement.dataset.theme === 'dark' ? 'dark' : 'light';
    $('st-region').onchange = async () => { state.region = $('st-region').value; state.custom = null; state.customMeta = null;
      state.geometry = null; state.year = null; state.selected = null; state.pendingSnapshot = null; await load(true); };
    $('st-source').onchange = async () => { state.source = $('st-source').value; state.indicator = state.source === 'history' ? 'population_density' :
      state.source === 'terrain' ? 'elev_mean_m' : state.source === 'landcover' ? '10:share' : 'custom';
      state.year = null; state.pendingSnapshot = null; await load(); };
    $('st-indicator').onchange = async () => { state.indicator = $('st-indicator').value; state.year = null; state.pendingSnapshot = null; await load(); };
    $('st-year').onchange = async () => { state.year = $('st-year').value; state.pendingSnapshot = null; await load(); };
    $('st-secondary').onchange = async () => {
      state.secondaryAbort?.abort(); state.secondaryAbort = new AbortController();
      try { await secondaryDataset(state.secondaryAbort.signal); paint(); }
      catch (err) { if (err.name !== 'AbortError') status(err.message, true); }
    };
    $('st-method').onchange = async () => {
      secondaryOptions();
      state.secondaryAbort?.abort(); state.secondaryAbort = new AbortController();
      try { await secondaryDataset(state.secondaryAbort.signal); paint(); }
      catch (err) { if (err.name !== 'AbortError') status(err.message, true); }
    };
    ['bins','manual'].forEach(key => $(`st-${key}`).onchange = () => { state.dirty = true; classify(); });
    $('st-palette').onchange = async () => { state.dirty = true; $('st-colors-wrap').hidden = $('st-palette').value !== 'custom'; await classify(); };
    $('st-colors').onchange = () => { state.dirty = true; paint(); }; $('st-class-method').onchange = () => { state.dirty = true; $('st-manual-wrap').hidden = $('st-class-method').value !== 'manual'; classify(); };
    ['border','width','opacity','radius','basemap','names','values','legend-title'].forEach(key => $(`st-${key}`).oninput = () => { state.dirty = true; paint(); });
    ['hydro','centers'].forEach(key => $(`st-${key}`).onchange = () => { state.dirty = true; updateOverlays().catch(error => status(error.message, true)); });
    ['title','subtitle'].forEach(key => $(`st-${key}`).oninput = () => { state.dirty = true; updateDataMeta(); });
    $('st-file').onchange = () => previewFile().catch(error => status(error.message, true));
    $('st-import').onclick = importCsv;
    $('st-save').onclick = () => saveProject(); $('st-duplicate').onclick = () => saveProject(true);
    $('st-projects').onclick = listProjects; $('st-project-close').onclick = () => $('st-project-dialog').close();
    $('st-delete').onclick = removeProject;
    $('st-preview').onclick = () => printPreview(false); $('st-pdf').onclick = () => printPreview(true);
    $('st-print-close').onclick = () => $('st-print-dialog').close(); $('st-print-button').onclick = () => { paperStyle(); window.print(); };
    $('st-png').onclick = pngExport; $('st-csv').onclick = () => dataExport('csv');
    $('st-geojson').onclick = () => dataExport('geojson');
    const stJsonExport = () => download(new Blob([JSON.stringify({ type: 'GeoAtlasMapStudio', version: 1,
      project: projectState() }, null, 2)], { type: 'application/json' }), `geoatlas-studio-${state.region}.json`);
    $('st-json').onclick = stJsonExport;
    const ws = window.GeoAtlasWorkspace;
    if (ws) {
      ws.mountAssignmentBackLink(document.querySelector('.st-actions'), { id: 'st-assignment-back', className: 'ga-ws-btn ga-assignment-back', position: 'append' });
      ws.bindFullscreen($('st-fullscreen'), $('st-map-frame'), {
        getMap: () => state.map,
        labelIdle: 'Полный экран',
        labelActive: 'Выйти из полного экрана',
      });
      ws.mountSearch($('st-ws-search'), {
        getRegion: () => state.region || 'rostov',
        placeholder: 'Поиск муниципалитета / центра…',
        onSelect: async (item) => {
          if (item.region && regions.has(item.region) && item.region !== state.region) {
            $('st-region').value = item.region;
            state.region = item.region;
            await load(true);
          }
          if (state.map) ws.adaptMap(state.map).focus(item);
          ws.showObjectCard($('st-object-card'), item, {
            capabilities: { passport: Boolean(item.oktmo), laboratory: true, analytics: Boolean(item.oktmo), terrain3d: Boolean(item.oktmo), timeline: true },
            indicator: state.source === 'history' ? state.indicator : '',
            year: state.year,
            onClose: () => ws.showObjectCard($('st-object-card'), null),
          });
        },
      });
      ws.mountExportMenu($('st-ws-export'), [
        { id: 'png', label: 'PNG', onClick: pngExport },
        { id: 'pdf', label: 'PDF через печать', onClick: () => printPreview(true) },
        { id: 'csv', label: 'CSV', onClick: () => dataExport('csv') },
        { id: 'geojson', label: 'GeoJSON', onClick: () => dataExport('geojson') },
        { id: 'json', label: 'JSON проекта', onClick: stJsonExport },
      ], { label: 'Экспорт' });
      if ($('st-ws-reset-extent')) $('st-ws-reset-extent').onclick = () => {
        const b = state.geometry?.bounds;
        if (b?.length === 2 && state.map) state.map.fitBounds([[b[0][1], b[0][0]], [b[1][1], b[1][0]]], { padding: 28, duration: 300 });
      };
      if ($('st-ws-reset-state')) $('st-ws-reset-state').onclick = () => {
        ws.state.reset('studio');
        ws.showObjectCard($('st-object-card'), null);
        state.region = 'rostov';
        state.source = 'history';
        state.indicator = 'population_avg';
        $('st-region').value = 'rostov';
        $('st-source').value = 'history';
        load(true);
      };
    } else {
      $('st-fullscreen').onclick = async () => { if (document.fullscreenElement) await document.exitFullscreen();
        else await $('st-map-frame').requestFullscreen(); state.map?.resize(); };
      document.addEventListener('fullscreenchange', () => setTimeout(() => state.map?.resize(), 120), { signal: pageAbort.signal });
    }
    $('st-json-file').onchange = importProjectJson;
    const observer = new MutationObserver(() => { if (!state.mapReady) return; $('st-basemap').value = document.documentElement.dataset.theme === 'dark' ? 'dark' : 'light'; paint(); });
    observer.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });
    window.addEventListener('beforeunload', (e) => {
      if (state.dirty) {
        e.preventDefault();
        e.returnValue = '';
      }
    }, { signal: pageAbort.signal });
    window.addEventListener('pagehide', () => {
      pageAbort.abort();
      state.abort?.abort();
      state.classifyAbort?.abort();
      state.secondaryAbort?.abort();
      clearMarkers();
      clearLabelMarkers();
      state.chart?.destroy();
      state.selectionChart?.destroy();
      ws?.detachChartDataTable('st-histogram');
      ws?.detachChartDataTable('st-pie-canvas');
      state.map?.remove();
      observer.disconnect();
    }, { once: true });
  }
  function syncStudioContext() {
    const ws = window.GeoAtlasWorkspace;
    if (!ws?.context) return;
    const ctx = {
      region: state.region,
      oktmo: state.selected || '',
      source: state.source,
      indicator: state.source === 'custom' ? '' : (state.indicator || ''),
      year: state.year || '',
    };
    const tlLink = $('st-open-timeline');
    const labLink = $('st-open-lab');
    if (tlLink) tlLink.href = ws.context.buildUrl('/timeline', { region: ctx.region, oktmo: ctx.oktmo, indicator: state.source === 'history' ? ctx.indicator : '', year: state.source === 'history' ? ctx.year : '' });
    if (labLink) labLink.href = ws.context.buildUrl('/laboratory', { region: ctx.region, oktmo: ctx.oktmo, layer: state.source === 'landcover' ? 'worldcover' : (state.source === 'terrain' ? 'hypsometric' : 'stats') });
    if (!state.assignment && !state.projectId && !state.pendingSnapshot) {
      ws.context.save({
        ...ctx,
        module: 'studio',
        label: state.data?.name || '',
        path: ws.context.buildUrl('/studio', ctx),
      });
    }
  }
  async function start() {
    const ws = window.GeoAtlasWorkspace;
    const projectId = params.get('project');
    const isPinned = Boolean((projectId && /^\d+$/.test(projectId)) || params.get('assignment'));
    const ctxRes = ws?.context
      ? ws.context.resolve('studio', { defaults: { region: 'rostov', source: 'history', indicator: 'population_density' }, pinned: isPinned })
      : { context: { region: regions.has(params.get('region')) ? params.get('region') : 'rostov', source: params.get('source') || 'history', indicator: params.get('indicator') || 'population_density', year: params.get('year') || '', oktmo: params.get('oktmo') || '' }, notice: null };
    if (ws && ctxRes.notice && !isPinned) {
      ws.showContextBanner($('st-ctx-banner'), ctxRes.notice);
    }
    const overrides = {};
    if (regions.has(ctxRes.context.region)) overrides.region = ctxRes.context.region;
    if (ctxRes.context.indicator) overrides.indicator = ctxRes.context.indicator;
    if (ws && !isPinned) {
      const domRegion = $('st-region')?.value;
      const restored = ws.state.load('studio', { region: 'rostov' }, overrides);
      if (domRegion && domRegion !== 'rostov' && regions.has(domRegion) && !params.get('region')) {
        state.region = domRegion;
      } else if (regions.has(restored.region)) {
        state.region = restored.region;
        $('st-region').value = restored.region;
      }
      if (restored.indicator) state.indicator = restored.indicator;
      if (ctxRes.context.source && ['history', 'terrain', 'landcover'].includes(ctxRes.context.source)) {
        state.source = ctxRes.context.source;
        $('st-source').value = state.source;
      }
      if (ctxRes.context.year) state.year = String(ctxRes.context.year);
      if (ctxRes.context.oktmo) state.selected = ctxRes.context.oktmo;
    }
    controls(); initMap(); await educationContext();
    ws?.watchStatistics?.(() => {
      cache.catalog.clear();
      cache.series.clear();
      if (state.source === 'history' && !revision().version) return load();
    });
    if (projectId && /^\d+$/.test(projectId)) {
      try { await openProject(projectId); }
      catch (err) {
        status(err.message, true);
        ws?.showContextBanner($('st-ctx-banner'), {
          code: err.status === 404 ? 'not_found' : 'project_unavailable',
          severity: 'error',
          title: 'Сохранённая карта недоступна',
          message: err.message,
          actions: [{ label: '← Вернуться в кабинет', href: '/education' }],
        });
      }
    }
    else { showSource(); await load(true); }
    $('st-region')?.addEventListener('change', () => { ws && ws.state.save('studio', { region: state.region }); syncStudioContext(); });
    $('st-indicator')?.addEventListener('change', () => { ws && ws.state.save('studio', { indicator: state.indicator }); syncStudioContext(); });
    $('st-year')?.addEventListener('change', syncStudioContext);
    window._studioReady = true;
  }
  start().catch(error => status(error.message, true));
})();
