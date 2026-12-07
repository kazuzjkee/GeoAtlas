(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const url = (path, fields = {}) => `${path}?${new URLSearchParams(fields)}`;
  const state = { map: null, catalog: null, region: 'rostov', sequence: 0, chart: null, basin: null, river: null,
    waterIndex: null, projectId: null, assignment: null, returnUrl: new URLSearchParams(location.search).get('return') || null,
    pendingBasin: null, loadedInitial: false,
    regionAbort: null, basinAbort: null, riverAbort: null, indexAbort: null, waterAbort: null,
    basinSeq: 0, riverSeq: 0, indexSeq: 0 };
  const pageAbort = new AbortController();
  let themeObserver = null;
  const empty = () => ({ type: 'FeatureCollection', features: [] });
  const number = (value, digits = 1) => value == null ? 'Нет данных' : new Intl.NumberFormat('ru-RU', { maximumFractionDigits: digits }).format(value);
  async function get(path, signal) {
    const response = await fetch(path, { credentials: 'same-origin', signal });
    if (!response.ok) { const body = await response.json().catch(() => ({})); throw new Error(body.detail || `HTTP ${response.status}`); }
    return response.json();
  }
  const status = text => { $('hy-status').textContent = text; };
  const baseStyle = () => ({ version: 8, sources: {
    light: { type: 'raster', tiles: ['https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Light_Gray_Base/MapServer/tile/{z}/{y}/{x}'], tileSize: 256, attribution: '© Esri' },
    dark: { type: 'raster', tiles: ['https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Dark_Gray_Base/MapServer/tile/{z}/{y}/{x}'], tileSize: 256, attribution: '© Esri' }
  }, layers: [{ id: 'base-light', type: 'raster', source: 'light' }, { id: 'base-dark', type: 'raster', source: 'dark', layout: { visibility: 'none' } }] });
  function addLayers(map) {
    map.addSource('dem', { type: 'raster', tiles: [`/api/terrain/${state.region}/hypsometric/{z}/{x}/{y}.png`], tileSize: 256, maxzoom: 11, attribution: 'Copernicus DEM GLO-30 DSM' });
    map.addLayer({ id: 'dem-image', type: 'raster', source: 'dem', layout: { visibility: 'none' }, paint: { 'raster-opacity': .55 } });
    map.addSource('worldcover', { type: 'raster', tiles: [`/api/analytics/land-cover/tiles/${state.region}/2021/{z}/{x}/{y}.png`], tileSize: 256, maxzoom: 11, attribution: 'ESA WorldCover 2021' });
    map.addLayer({ id: 'worldcover-image', type: 'raster', source: 'worldcover', layout: { visibility: 'none' }, paint: { 'raster-opacity': .65 } });
    for (const source of ['municipal', 'water', 'basins', 'selected', 'rivers', 'downstream-river', 'selected-river']) map.addSource(source, { type: 'geojson', data: empty(), promoteId: source === 'municipal' ? 'oktmo' : 'id' });
    map.addLayer({ id: 'water-fill', type: 'fill', source: 'water', paint: { 'fill-color': '#38bdf8', 'fill-opacity': .5 }, layout: { visibility: 'none' } });
    map.addLayer({ id: 'basin-fill', type: 'fill', source: 'basins', paint: { 'fill-color': '#2dd4bf', 'fill-opacity': .12 } });
    map.addLayer({ id: 'selected-fill', type: 'fill', source: 'selected', paint: { 'fill-color': '#0d9488', 'fill-opacity': .4 } });
    map.addLayer({ id: 'basin-lines', type: 'line', source: 'basins', paint: { 'line-color': '#0f766e', 'line-width': 1.25 } });
    map.addLayer({ id: 'river-lines', type: 'line', source: 'rivers', paint: { 'line-color': '#0284c7', 'line-width': ['interpolate', ['linear'], ['zoom'], 6, 1.1, 11, 2.2] } });
    map.addLayer({ id: 'downstream-river-line', type: 'line', source: 'downstream-river', paint: { 'line-color': '#f59e0b', 'line-width': 3, 'line-dasharray': [2, 1.5] } });
    map.addLayer({ id: 'selected-river-line', type: 'line', source: 'selected-river', paint: { 'line-color': '#e11d48', 'line-width': 4 } });
    map.addLayer({ id: 'municipal-lines', type: 'line', source: 'municipal', paint: { 'line-color': '#475569', 'line-width': 1 } });
    map.on('click', 'river-lines', event => { event.originalEvent.stopPropagation(); const id = Number(event.features?.[0]?.properties?.id); if (id) selectRiver(id); });
    map.on('click', 'basin-fill', event => { const id = Number(event.features?.[0]?.properties?.id); if (id) selectBasin(id); });
    map.on('mouseenter', 'river-lines', () => { map.getCanvas().style.cursor = 'pointer'; });
    map.on('mouseleave', 'river-lines', () => { map.getCanvas().style.cursor = ''; });
    applyVisibility();
  }
  function setData(source, data) { const item = state.map?.getSource(source); if (item) item.setData(data); }
  function feature(record) { return { type: 'Feature', id: record.id, properties: { id: record.id, pfaf_id: record.pfaf_id || null }, geometry: record.geometry }; }
  function applyVisibility() {
    const map = state.map; if (!map?.getLayer('basin-lines')) return;
    const visible = id => map.setLayoutProperty(id, 'visibility', 'visible');
    const toggle = (id, input) => map.setLayoutProperty(id, 'visibility', $(input).checked ? 'visible' : 'none');
    toggle('river-lines', 'hy-rivers'); toggle('basin-fill', 'hy-basins'); toggle('basin-lines', 'hy-basins');
    toggle('municipal-lines', 'hy-municipal'); toggle('water-fill', 'hy-water'); toggle('dem-image', 'hy-terrain'); toggle('worldcover-image', 'hy-landcover');
    map.setPaintProperty('selected-fill', 'fill-opacity', Number($('hy-opacity').value) / 100);
    if (document.documentElement.dataset.theme === 'dark') { map.setLayoutProperty('base-light', 'visibility', 'none'); visible('base-dark'); }
    else { map.setLayoutProperty('base-dark', 'visibility', 'none'); visible('base-light'); }
  }
  async function loadRegion() {
    state.loadedInitial = true;
    state.regionAbort?.abort();
    state.basinAbort?.abort();
    state.riverAbort?.abort();
    state.indexAbort?.abort();
    state.waterAbort?.abort();
    const controller = state.regionAbort = new AbortController();
    const sequence = ++state.sequence, region = $('hy-region').value;
    state.region = region; state.basin = null; state.river = null; state.waterIndex = null;
    for (const source of ['municipal', 'water', 'basins', 'selected', 'rivers', 'downstream-river', 'selected-river']) setData(source, empty());
    $('hy-basin').replaceChildren(new Option('Выберите бассейн', ''));
    $('hy-basin-card').textContent = 'Выберите бассейн на карте или в списке.';
    $('hy-river-card').textContent = 'Нажмите на линию реки.';
    $('hy-basin-csv').hidden = $('hy-profile-csv').hidden = true;
    $('hy-index-card').textContent = 'Выберите бассейн. Индекс рассчитывается только внутри пилота.';
    if (state.chart) { state.chart.destroy(); state.chart = null; }
    window.GeoAtlasWorkspace?.detachChartDataTable('hy-profile');
    if (state.map?.getSource('dem')) state.map.getSource('dem').setTiles([`/api/terrain/${region}/hypsometric/{z}/{x}/{y}.png`]);
    if (state.map?.getSource('worldcover')) state.map.getSource('worldcover').setTiles([`/api/analytics/land-cover/tiles/${region}/2021/{z}/{x}/{y}.png`]);
    status('Загрузка картографических слоёв…');
    try {
      const geometry = await get(url('/api/analytics/geometry', { region }), controller.signal);
      if (sequence !== state.sequence) return;
        const features = geometry.features.filter(item => item.oktmo && item.geojson && !item.geometry_error)
        .map(item => ({ type: 'Feature', id: item.oktmo, properties: { oktmo: item.oktmo }, geometry: item.geojson }));
      setData('municipal', { type: 'FeatureCollection', features });
      const bounds = new maplibregl.LngLatBounds(); features.forEach(item => visitCoordinates(item.geometry.coordinates, point => bounds.extend(point)));
      state.bounds = bounds;
      if (!bounds.isEmpty()) state.map.fitBounds(bounds, { padding: 25, duration: 0 });
      if (state.catalog?.regions?.[region]?.available) {
        const [basins, rivers] = await Promise.all([
          get(`/api/hydrology/${region}/layers/basins`, controller.signal),
          get(`/api/hydrology/${region}/layers/rivers`, controller.signal)]);
        if (sequence !== state.sequence) return;
        setData('basins', basins); setData('rivers', rivers);
        for (const item of basins.features) $('hy-basin').add(new Option(`HYBAS ${item.properties.id} · Pfaf ${item.properties.pfaf_id}`, item.properties.id));
        status(`${basins.features.length} бассейновых единиц, ${rivers.features.length} участков речной сети. Выберите водосбор.`);
        if (state.pendingBasin && basins.features.some(item => item.properties.id === state.pendingBasin)) {
          const id = state.pendingBasin; state.pendingBasin = null; selectBasin(id);
        }
      } else status(state.catalog?.reason || 'Гидрологический ресурс недоступен. Остальные карты работают.');
      if ($('hy-water').checked) loadWater(region, sequence);
    } catch (error) { if (error.name !== 'AbortError' && sequence === state.sequence) status(`Слой недоступен: ${error.message}`); }
  }
  function visitCoordinates(value, callback) {
    if (typeof value?.[0] === 'number') callback(value);
    else if (Array.isArray(value)) value.forEach(item => visitCoordinates(item, callback));
  }
  async function loadWater(region, sequence) {
    state.waterAbort?.abort();
    const controller = state.waterAbort = new AbortController();
    try {
      const overlays = await get(url('/api/studio/overlays', { region }), controller.signal);
      if (sequence !== state.sequence) return;
      const water = await get(overlays.hydro_urls.water_bodies, controller.signal);
      if (sequence === state.sequence) setData('water', water);
    } catch (error) { if (error.name !== 'AbortError' && sequence === state.sequence) status(`Водоёмы OSM недоступны: ${error.message}`); }
  }
  async function selectBasin(id) {
    const sequence = state.sequence;
    state.basinAbort?.abort();
    const controller = state.basinAbort = new AbortController();
    const bSeq = ++state.basinSeq;
    try {
      status('Расчёт полного вышележащего бассейна…');
      const item = await get(url(`/api/hydrology/${state.region}/basins/${id}`, { geometry: true }), controller.signal);
      if (sequence !== state.sequence || bSeq !== state.basinSeq) return;
      state.basin = item; $('hy-basin').value = String(id);
      setData('selected', { type: 'FeatureCollection', features: [feature(item)] });
      const bounds = new maplibregl.LngLatBounds(); visitCoordinates(item.geometry.coordinates, point => bounds.extend(point));
      if (!bounds.isEmpty()) state.map.fitBounds(bounds, { padding: 30, maxZoom: 10 });
      $('hy-basin-card').innerHTML = `<p><strong>HYBAS ${id}</strong> · Pfafstetter ${item.pfaf_id}</p>
        <p>Иерархия: главный бассейн ${item.main_bas}, NEXT_DOWN ${item.next_down || '0 (устье/замыкание)'}, вышележащих единиц: ${item.upstream_subbasin_count}.</p>
        ${item.next_down_in_region ? `<button type="button" class="hy-btn-inline" id="hy-next-down">⬇ Вниз по течению (HYBAS ${item.next_down})</button>` : ''}
        <p>Площадь полного водосбора: <b>${number(item.geometry_area_km2)} км²</b>; периметр: ${number(item.geometry_perimeter_km)} км.</p>
        <p>Речная сеть: ${number(item.river_length_km)} км; густота: ${number(item.river_density_km_per_km2, 3)} км/км²; коэффициент компактности: ${number(item.compactness_gravelius, 3)}.</p>
        <p class="hy-muted">${item.coverage}. ${item.river_density_method}.</p>`;
      $('hy-next-down')?.addEventListener('click', () => selectBasin(item.next_down));
      const csv = $('hy-basin-csv'); csv.href = `/api/hydrology/${state.region}/basins/${id}.csv`; csv.hidden = false;
      status(`Выбран полный вышележащий бассейн HYBAS ${id}.`);
      try {
        const context = await get(`/api/hydrology/${state.region}/basins/${id}/context`, controller.signal);
        if (sequence !== state.sequence || bSeq !== state.basinSeq || state.basin?.id !== id) return;
        const section = document.createElement('div');
        section.className = 'hy-context';
        const parts = [`В пределах региона и муниципальных границ: ${number(context.region_intersection_km2)} км² (${number(context.region_intersection_share_pct)} % полного бассейна).`];
        if (context.municipalities.length) parts.push(`Пересекает ${context.municipalities.length} МО: ${context.municipalities.map(m => m.name).join(', ')}.`);
        if (context.dem?.elev_mean_m != null) parts.push(`DSM на покрытой части: ${number(context.dem.elev_min_m)}…${number(context.dem.elev_max_m)} м, средняя ${number(context.dem.elev_mean_m)} м; валидно ${number(context.dem.coverage_pct)} %.`);
        if (context.dem?.slope_mean_deg != null) parts.push(`Средний уклон покрытой части: ${number(context.dem.slope_mean_deg)}°.`);
        if (context.worldcover?.classes?.length) parts.push(`ESA WorldCover 2021: ${context.worldcover.classes.slice(0, 3).map(c => `${c.name} ${number(c.share_pct)} %`).join(', ')}; валидно ${number(context.worldcover.coverage_pct)} % веб-слоя z${context.worldcover.sample_zoom}.`);
        parts.push(context.local_raster_limitation);
        for (const text of parts) { const p = document.createElement('p'); p.textContent = text; section.append(p); }
        $('hy-basin-card').append(section);
      } catch (error) { if (error.name !== 'AbortError' && sequence === state.sequence && bSeq === state.basinSeq) status(`Часть региональной аналитики недоступна: ${error.message}`); }
    } catch (error) { if (error.name !== 'AbortError' && sequence === state.sequence && bSeq === state.basinSeq) status(`Бассейн недоступен: ${error.message}`); }
  }
  async function selectRiver(id) {
    const sequence = state.sequence;
    state.riverAbort?.abort();
    const controller = state.riverAbort = new AbortController();
    const rSeq = ++state.riverSeq;
    try {
      const [river, profile] = await Promise.all([
        get(url(`/api/hydrology/${state.region}/rivers/${id}`, { geometry: true }), controller.signal),
        get(`/api/hydrology/${state.region}/rivers/${id}/profile`, controller.signal)]);
      if (sequence !== state.sequence || rSeq !== state.riverSeq) return;
      state.river = river; setData('selected-river', { type: 'FeatureCollection', features: [feature(river)] });
      setData('downstream-river', river.downstream_geometry ? { type: 'FeatureCollection', features: [{ type: 'Feature', id: id, properties: {}, geometry: river.downstream_geometry }] } : empty());
      $('hy-river-card').innerHTML = `<p><strong>HYRIV ${id}</strong>; порядок Стралера ${river.strahler_order_source} (источник HydroRIVERS).</p>
        <p>Участок: ${number(river.reach_length_km_source, 2)} км; вышележащих: ${river.upstream_reach_count}; нижележащих: ${river.downstream_reach_count}.</p>
        <p>Профиль поверхности DSM: ${number(profile.length_m / 1000, 2)} км, пропусков ${profile.nodata_count}/${profile.samples.length}. Перепад по валидным концам: ${number(profile.surface_fall_m)} м.</p>
        <p class="hy-muted">${profile.limitation}</p>`;
      if (state.chart) state.chart.destroy();
      const canvas = $('hy-profile');
      state.chart = new Chart(canvas, { type: 'line', data: { datasets: [{ label: 'Высота поверхности DSM, м',
        data: profile.samples.map(sample => ({ x: sample.distance_m / 1000, y: sample.elevation_m })),
        borderColor: '#0284c7', backgroundColor: '#0284c733', pointRadius: 0, spanGaps: false }] },
        options: { responsive: true, maintainAspectRatio: false, parsing: false,
          scales: { x: { type: 'linear', title: { display: true, text: 'Км вдоль реки' } },
            y: { title: { display: true, text: 'Высота DSM, м' } } } } });
      window.GeoAtlasWorkspace?.attachChartDataTable(
        canvas,
        `Продольный профиль поверхности DSM: HYRIV ${id}`,
        profile.samples.map(s => `${number(s.distance_m / 1000, 2)} км`),
        [{ label: 'Высота поверхности DSM, м', data: profile.samples.map(s => s.elevation_m) }],
        { labelHeader: 'Расстояние по профилю' }
      );
      const csv = $('hy-profile-csv'); csv.href = `/api/hydrology/${state.region}/rivers/${id}/profile.csv`; csv.hidden = false;
      status(`Выбран участок HYRIV ${id}; направление профиля — вниз по связной сети.`);
    } catch (error) { if (error.name !== 'AbortError' && sequence === state.sequence && rSeq === state.riverSeq) status(`Профиль недоступен: ${error.message}`); }
  }
  async function runWaterIndex() {
    if (!state.basin) { $('hy-index-card').textContent = 'Сначала выберите водосбор.'; return; }
    state.indexAbort?.abort();
    const controller = state.indexAbort = new AbortController();
    const sequence = state.sequence, basinId = state.basin.id, iSeq = ++state.indexSeq;
    const fields = { period: $('hy-period').value, index: $('hy-index').value, threshold: $('hy-threshold').value };
    try {
      const result = await get(url(`/api/hydrology/${state.region}/basins/${basinId}/water-index`, fields), controller.signal);
      if (sequence !== state.sequence || iSeq !== state.indexSeq || state.basin?.id !== basinId) return;
      state.waterIndex = fields;
      $('hy-index-card').textContent = result.pilot_area_km2 ?
        `${result.index.toUpperCase()}, ${result.date}: пересечение с пилотом ${number(result.pilot_area_km2, 2)} км² (${number(result.pilot_share_of_basin_pct, 2)} % бассейна); валидно ${number(result.valid_area_km2, 2)} км². Индекс > ${number(result.threshold, 2)}: ${number(result.above_threshold_area_km2, 2)} км² (${number(result.above_threshold_pct_of_valid)} % валидной площади). Пороговая оценка, не площадь воды всего водосбора. Шаг 20 м.` :
        'Выбранный бассейн не пересекает пилотный спутниковый участок.';
    } catch (error) { if (error.name !== 'AbortError' && sequence === state.sequence && iSeq === state.indexSeq) $('hy-index-card').textContent = `Спутниковая оценка недоступна: ${error.message}`; }
  }
  async function exportPng() {
    const mapCanvas = state.map.getCanvas();
    const w = Math.max(800, mapCanvas.width || 1200), h = (mapCanvas.height || 680) + 116;
    const out = document.createElement('canvas'); out.width = w; out.height = h;
    const ctx = out.getContext('2d');
    ctx.fillStyle = document.documentElement.dataset.theme === 'dark' ? '#0f172a' : '#ffffff';
    ctx.fillRect(0, 0, w, h);
    ctx.fillStyle = document.documentElement.dataset.theme === 'dark' ? '#f8fafc' : '#0f172a';
    ctx.font = '700 20px sans-serif';
    const regName = state.region === 'krasnodar' ? 'Краснодарский край' : 'Ростовская область';
    const details = [state.basin ? `HYBAS ${state.basin.id}` : '', state.river ? `HYRIV ${state.river.id}` : ''].filter(Boolean).join(' · ');
    ctx.fillText(`GeoAtlas ЮФУ · Гидрология · ${regName}${details ? ` (${details})` : ''}`, 20, 32);
    ctx.font = '13px sans-serif';
    ctx.fillStyle = document.documentElement.dataset.theme === 'dark' ? '#cbd5e1' : '#475569';
    ctx.fillText(`Дата: ${new Date().toLocaleDateString('ru-RU')} · Учебная модель (не прогноз паводков и не расход воды)`, 20, 54);
    ctx.drawImage(mapCanvas, 0, 64, w, h - 116);
    const barY = h - 52;
    ctx.fillStyle = document.documentElement.dataset.theme === 'dark' ? '#1e293b' : '#f1f5f9';
    ctx.fillRect(0, barY, w, 52);
    const items = [['#0d9488', 'Водосбор HydroBASINS ур.6'], ['#0284c7', 'Сеть HydroRIVERS v1.0'], ['#f59e0b', 'Путь вниз по течению'], ['#475569', 'Граница МО']];
    let lx = 20; ctx.font = '600 12px sans-serif';
    for (const [col, lbl] of items) {
      ctx.fillStyle = col; ctx.fillRect(lx, barY + 10, 14, 10);
      ctx.fillStyle = document.documentElement.dataset.theme === 'dark' ? '#e2e8f0' : '#0f172a';
      ctx.fillText(lbl, lx + 20, barY + 19); lx += ctx.measureText(lbl).width + 40;
    }
    ctx.fillStyle = document.documentElement.dataset.theme === 'dark' ? '#94a3b8' : '#475569';
    ctx.font = '11px sans-serif';
    ctx.fillText('Источники: HydroSHEDS v1 © WWF (Lehner & Grill); границы © OpenStreetMap (ODbL 1.0); DSM © Copernicus / Airbus; подложка © Esri.', 20, barY + 40);
    const link = document.createElement('a'); link.href = out.toDataURL('image/png');
    link.download = `geoatlas-hydrology-${state.region}.png`; link.click();
  }
  async function exportPdf() {
    $('hy-print-image').src = state.map.getCanvas().toDataURL('image/png');
    if (state.chart?.canvas) $('hy-chart-print').src = state.chart.canvas.toDataURL('image/png');
    await new Promise(resolve => { if ($('hy-print-image').complete) resolve(); else $('hy-print-image').onload = resolve; });
    window.print();
  }
  async function saveProject() {
    if (!state.basin) return status('Сначала выберите бассейн.');
    const title = $('hy-title').value.trim(); if (!title) return status('Укажите название исследования.');
    const payload = { title: `Гидрология · ${title}`, description: 'Учебное исследование бассейна HydroSHEDS v1', region: state.region,
      state: { hydrology: { version: 1, basin_id: state.basin.id, river_id: state.river?.id || null,
        water_index: state.waterIndex }, layers: [], objects: [] } };
    try {
      const update = !!state.projectId;
      const response = await fetch(update ? `/api/laboratory/projects/${state.projectId}` : '/api/laboratory/projects', {
        method: update ? 'PUT' : 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) });
      const body = await response.json(); if (!response.ok) throw new Error(body.detail || `HTTP ${response.status}`);
      state.projectId = body.project.id;
      if (state.assignment) {
        const linked = await fetch(`/api/education/assignments/${state.assignment.id}/work`, { method: 'PUT', credentials: 'same-origin',
          headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ project_id: state.projectId }) });
        if (!linked.ok) throw new Error('Проект сохранён, но связь с заданием не установлена');
      }
      const nextParams = new URLSearchParams({ project: state.projectId });
      if (state.assignment) nextParams.set('assignment', state.assignment.id);
      if (state.returnUrl) nextParams.set('return', state.returnUrl);
      history.replaceState(null, '', `/hydrology?${nextParams}`);
      status(`Исследование №${state.projectId} сохранено в личных проектах лаборатории.`);
    } catch (error) { status(`Не удалось сохранить: ${error.message}`); }
  }
  async function submitProject() {
    if (!state.assignment || !state.projectId) return status('Сначала сохраните исследование.');
    try {
      const response = await fetch(`/api/education/assignments/${state.assignment.id}/submissions`, { method: 'POST',
        credentials: 'same-origin', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ project_id: state.projectId, description: $('hy-title').value.trim() }) });
      const body = await response.json(); if (!response.ok) throw new Error(body.detail || `HTTP ${response.status}`);
      status('Неизменяемый снимок исследования отправлен преподавателю.');
    } catch (error) { status(`Не удалось отправить: ${error.message}`); }
  }
  async function restoreContext() {
    const params = new URLSearchParams(location.search);
    const assignmentId = params.get('assignment');
    if (assignmentId) {
      try {
        const result = await get(`/api/education/assignments/${encodeURIComponent(assignmentId)}`);
        const spec = result.assignment.specification;
        if (!Object.prototype.hasOwnProperty.call(spec.initial_settings || {}, 'hydrology')) return;
        state.assignment = { id: assignmentId, title: spec.title };
        $('hy-submit').hidden = false; $('hy-title').value = spec.title;
        if (spec.region !== state.region) { $('hy-region').value = spec.region; await loadRegion(); }
        status(`Задание «${spec.title}»: сохраните исследование перед отправкой.`);
      } catch (error) { status(`Задание недоступно: ${error.message}`); }
    }
    const projectId = params.get('project');
    if (projectId && /^\d+$/.test(projectId)) {
      try {
        const result = await get(`/api/laboratory/projects/${projectId}`);
        const project = result.project, saved = project.state?.hydrology;
        if (!saved || saved.version !== 1) throw new Error('В проекте нет гидрологического исследования');
        state.projectId = project.id; $('hy-title').value = project.title.replace(/^Гидрология · /, '');
        state.pendingBasin = saved.basin_id;
        if (project.region !== state.region) { $('hy-region').value = project.region; await loadRegion(); }
        else if (state.map?.getSource('basins') && state.catalog?.available) selectBasin(saved.basin_id);
        status(`Открыт личный проект №${project.id}.`);
      } catch (error) { status(`Проект недоступен: ${error.message}`); }
    }
  }
  async function init() {
    const ws = window.GeoAtlasWorkspace;
    const reqParam = new URLSearchParams(location.search).get('region');
    const overrides = (reqParam === 'rostov' || reqParam === 'krasnodar') ? { region: reqParam } : {};
    const restored = ws ? ws.state.load('hydrology', { region: 'rostov' }, overrides) : { region: overrides.region || 'rostov' };
    if (restored.region === 'rostov' || restored.region === 'krasnodar') $('hy-region').value = restored.region;
    const map = new maplibregl.Map({ container: 'hy-map', style: baseStyle(), center: [39.5, 46], zoom: 6,
      preserveDrawingBuffer: true, attributionControl: false }); state.map = map;
    map.addControl(new maplibregl.AttributionControl({ customAttribution: 'HydroSHEDS v1 © WWF; границы и водоёмы © OpenStreetMap (ODbL 1.0); DSM © Copernicus Programme' }));
    map.addControl(new maplibregl.NavigationControl(), 'top-right');
    map.addControl(new maplibregl.ScaleControl({ maxWidth: 110, unit: 'metric' }), 'bottom-right');
    let layersAdded = false;
    const startInitial = () => {
      if (!layersAdded && map.loaded()) { layersAdded = true; addLayers(map); }
      if (!state.loadedInitial && layersAdded && state.catalog) { loadRegion(); }
    };
    map.on('load', startInitial);
    try { state.catalog = await get('/api/hydrology/catalog'); }
    catch (error) { state.catalog = { available: false, reason: error.message }; }
    startInitial();
    restoreContext();
    $('hy-region').addEventListener('change', () => {
      if (ws) ws.state.save('hydrology', { region: $('hy-region').value });
      loadRegion();
    });
    $('hy-basin').addEventListener('change', () => { if ($('hy-basin').value) selectBasin(Number($('hy-basin').value)); });
    for (const input of ['hy-opacity', 'hy-rivers', 'hy-basins', 'hy-municipal', 'hy-water', 'hy-terrain', 'hy-landcover'])
      $(input).addEventListener('input', () => { applyVisibility(); if (input === 'hy-water' && $('hy-water').checked) loadWater(state.region, state.sequence); });
    $('hy-index-run').addEventListener('click', runWaterIndex);
    if (ws) {
      ws.mountAssignmentBackLink($('hy-status'), { id: 'hy-assignment-back', className: 'ga-ws-btn ga-assignment-back', position: 'before' });
      ws.bindFullscreen($('hy-fullscreen'), $('hy-ws-stage'), {
        getMap: () => map,
        labelIdle: 'Полный экран',
        labelActive: 'Выйти из полного экрана',
      });
      ws.mountSearch($('hy-ws-search'), {
        getRegion: () => $('hy-region').value || 'rostov',
        placeholder: 'Поиск муниципалитета / центра…',
        onSelect: async (item) => {
          if (item.region && (item.region === 'rostov' || item.region === 'krasnodar') && item.region !== $('hy-region').value) {
            $('hy-region').value = item.region;
            ws.state.save('hydrology', { region: item.region });
            await loadRegion();
          }
          ws.adaptMap(map).focus(item);
          ws.showObjectCard($('hy-object-card'), item, {
            capabilities: { passport: Boolean(item.oktmo), laboratory: true, analytics: Boolean(item.oktmo), terrain3d: Boolean(item.oktmo) },
            onClose: () => ws.showObjectCard($('hy-object-card'), null),
          });
        },
      });
      // Экспорт HydroSHEDS: строго PNG, PDF и табличный CSV (без GeoJSON).
      ws.mountExportMenu($('hy-ws-export'), [
        { id: 'png', label: 'PNG карты', onClick: exportPng },
        { id: 'pdf', label: 'Печать / PDF', onClick: exportPdf },
        { id: 'basin_csv', label: 'CSV бассейна', onClick: () => { const a = $('hy-basin-csv'); if (a && !a.hidden && a.href) window.open(a.href, '_blank', 'noopener'); } },
        { id: 'profile_csv', label: 'CSV профиля', onClick: () => { const a = $('hy-profile-csv'); if (a && !a.hidden && a.href) window.open(a.href, '_blank', 'noopener'); } },
      ], { label: 'Экспорт' });
      $('hy-ws-reset-extent')?.addEventListener('click', () => {
        if (state.bounds && !state.bounds.isEmpty()) map.fitBounds(state.bounds, { padding: 25, duration: 300 });
      });
      $('hy-ws-reset-state')?.addEventListener('click', () => {
        ws.state.reset('hydrology');
        ws.showObjectCard($('hy-object-card'), null);
        $('hy-region').value = 'rostov';
        loadRegion();
      });
    } else {
      $('hy-fullscreen').addEventListener('click', () => { if (!document.fullscreenElement) $('hy-map-wrap').requestFullscreen(); else document.exitFullscreen(); });
      document.addEventListener('fullscreenchange', () => setTimeout(() => map.resize(), 100), { signal: pageAbort.signal });
    }
    themeObserver = new MutationObserver(applyVisibility);
    themeObserver.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });
    $('hy-png').addEventListener('click', exportPng); $('hy-pdf').addEventListener('click', exportPdf);
    $('hy-save').addEventListener('click', saveProject); $('hy-submit').addEventListener('click', submitProject);
    window.addEventListener('pagehide', () => {
      pageAbort.abort();
      state.regionAbort?.abort();
      state.basinAbort?.abort();
      state.riverAbort?.abort();
      state.indexAbort?.abort();
      state.waterAbort?.abort();
      themeObserver?.disconnect();
      if (state.chart) { try { state.chart.destroy(); } catch (_) {} state.chart = null; }
      ws?.detachChartDataTable('hy-profile');
      try { state.map?.remove(); } catch (_) {}
      state.map = null;
    }, { once: true });
  }
  document.addEventListener('DOMContentLoaded', init);
})();
