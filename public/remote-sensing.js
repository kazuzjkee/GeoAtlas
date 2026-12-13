(() => {
  'use strict';
  const pageAbort = new AbortController();
  const $ = id => document.getElementById(id);
  const api = (path, fields) => `${path}?${new URLSearchParams(fields)}`;
  const get = async (url, signal = pageAbort.signal) => { const response = await fetch(url, { credentials: 'same-origin', signal });
    if (!response.ok) { const body = await response.json().catch(() => ({})); throw new Error(body.detail || `HTTP ${response.status}`); }
    return response.json(); };
  const isAbort = error => error?.name === 'AbortError' || pageAbort.signal.aborted;
  const status = message => { $('rs-status').textContent = message; };
  const state = { catalog: null, maps: [], geometry: null, mapFeatures: null, overlays: null, region: 'rostov', chart: null,
    sequence: 0, selected: null, selectedPoint: null, sync: false, pointAbort: null, muniAbort: null };
  const indexModes = new Set(['ndvi', 'ndwi', 'ndbi', 'mndwi', 'ndmi']);
  const formulas = { ndvi: 'NDVI=(B08−B04)/(B08+B04)', ndwi: 'NDWI=(B03−B08)/(B03+B08)',
    ndbi: 'NDBI=(B11−B08)/(B11+B08)', mndwi: 'MNDWI=(B03−B11)/(B03+B11)',
    ndmi: 'NDMI=(B08−B11)/(B08+B11)' };
  const titles = { spring: 'Весна', summer: 'Лето', autumn: 'Осень' };
  const mode = () => $('rs-mode').value;
  const currentIndex = () => indexModes.has(mode()) ? mode() : 'ndvi';
  const available = period => state.catalog?.regions?.[state.region]?.[period]?.available;
  const format = value => value == null ? 'Нет данных' : new Intl.NumberFormat('ru-RU', { maximumFractionDigits: 3 }).format(value);
  const basemap = () => ({ version: 8, sources: {
    light: { type: 'raster', tiles: ['https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Light_Gray_Base/MapServer/tile/{z}/{y}/{x}'], tileSize: 256, attribution: '© Esri' },
    dark: { type: 'raster', tiles: ['https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Dark_Gray_Base/MapServer/tile/{z}/{y}/{x}'], tileSize: 256, attribution: '© Esri' }
  }, layers: [{ id: 'base-light', type: 'raster', source: 'light' },
    { id: 'base-dark', type: 'raster', source: 'dark', layout: { visibility: 'none' } }] });

  function createMap(container) {
    const map = new maplibregl.Map({ container, style: basemap(), center: [39.5, 46], zoom: 6,
      pitch: 0, preserveDrawingBuffer: true, attributionControl: false });
    map.addControl(new maplibregl.AttributionControl({ customAttribution: 'Copernicus Sentinel data 2025 / Element 84 · границы © OpenStreetMap (ODbL 1.0)' }));
    map.addControl(new maplibregl.NavigationControl(), 'top-right');
    map.addControl(new maplibregl.ScaleControl({ maxWidth: 110, unit: 'metric' }), 'bottom-right');
    map.on('load', () => {
      map.addSource('municipal', { type: 'geojson', data: { type: 'FeatureCollection', features: [] }, promoteId: 'oktmo' });
      map.addLayer({ id: 'municipal-hit', type: 'fill', source: 'municipal', paint: { 'fill-color': '#ffffff', 'fill-opacity': .001 } });
      map.addLayer({ id: 'municipal-lines', type: 'line', source: 'municipal', paint: { 'line-color': '#334155', 'line-width': 1.2 } });
      map.addSource('rivers', { type: 'geojson', data: { type: 'FeatureCollection', features: [] } });
      map.addSource('water-bodies', { type: 'geojson', data: { type: 'FeatureCollection', features: [] } });
      map.addLayer({ id: 'water-fill', type: 'fill', source: 'water-bodies', paint: { 'fill-color': '#38bdf8', 'fill-opacity': .4 }, layout: { visibility: 'none' } });
      map.addLayer({ id: 'river-lines', type: 'line', source: 'rivers', paint: { 'line-color': '#0284c7', 'line-width': 1 }, layout: { visibility: 'none' } });
      map.addSource('centers', { type: 'geojson', data: { type: 'FeatureCollection', features: [] } });
      map.addLayer({ id: 'center-points', type: 'circle', source: 'centers', paint: { 'circle-radius': 3, 'circle-color': '#dc2626', 'circle-stroke-color': '#fff', 'circle-stroke-width': 1 }, layout: { visibility: 'none' } });
      map.on('click', event => inspectPoint(event.lngLat.lng, event.lngLat.lat));
      map.on('click', 'municipal-hit', event => { const code = event.features?.[0]?.properties?.oktmo;
        if (code) inspectMunicipality(code); });
      map.on('move', () => { if (state.sync || !$('rs-compare').checked) return;
        const other = state.maps.find(item => item !== map); if (!other?.getSource('municipal')) return;
        state.sync = true; other.jumpTo({ center: map.getCenter(), zoom: map.getZoom(), bearing: map.getBearing(), pitch: 0 }); state.sync = false; });
      applyMap(map);
      applyGeometry(map);
    });
    return map;
  }

  async function loadGeometry(region, sequence) {
    const [geometry, overlays] = await Promise.all([
      get(api('/api/analytics/geometry', { region })), get(api('/api/studio/overlays', { region }))]);
    if (sequence !== state.sequence) return;
    state.geometry = geometry; state.overlays = overlays;
    const features = geometry.features.filter(item => item.oktmo && item.geojson && !item.geometry_error)
      .map(item => ({ type: 'Feature', id: item.oktmo, properties: { oktmo: item.oktmo, name: item.name }, geometry: item.geojson }));
    state.mapFeatures = features;
    for (const map of state.maps) {
      if (!map.getSource('municipal')) continue;
      applyGeometry(map);
      applyMap(map);
    }
    if ($('rs-hydro').checked) loadHydro(region, sequence);
  }

  function applyGeometry(map) {
    if (!map.getSource('municipal') || !state.mapFeatures || !state.overlays) return;
    map.getSource('municipal').setData({ type: 'FeatureCollection', features: state.mapFeatures });
    map.getSource('centers').setData({ type: 'FeatureCollection', features: state.overlays.centers.map(item => ({
      type: 'Feature', geometry: { type: 'Point', coordinates: [item.lon, item.lat] }, properties: { name: item.name } })) });
  }

  async function loadHydro(region, sequence) {
    if (!state.overlays) return;
    try {
      const urls = state.overlays.hydro_urls;
      const [rivers, water] = await Promise.all([get(urls.rivers), get(urls.water_bodies)]);
      if (sequence !== state.sequence || !$('rs-hydro').checked) return;
      for (const map of state.maps) if (map.getSource('municipal')) {
        map.getSource('rivers').setData(rivers); map.getSource('water-bodies').setData(water);
      }
    } catch (error) { if (!isAbort(error)) status(`Гидрография недоступна: ${error.message}`); }
  }

  function imageUrl(period, difference = false) {
    return difference ? api('/api/remote-sensing/difference', { region: state.region,
      first: $('rs-period').value, second: $('rs-period-b').value, index: mode(), v: state.catalog.version }) :
      api('/api/remote-sensing/image', { region: state.region, period, mode: mode(), v: state.catalog.version });
  }
  function applyMap(map) {
    if (!map.getSource('municipal') || !state.catalog) return;
    const second = map === state.maps[1], period = second ? $('rs-period-b').value : $('rs-period').value;
    const info = state.catalog.regions[state.region]?.[period];
    const show = Boolean(info?.available);
    if (show) {
      const difference = !second && $('rs-compare').checked && $('rs-difference').checked && indexModes.has(mode());
      const url = imageUrl(period, difference);
      if (map.getSource('observation')) map.getSource('observation').updateImage({ url, coordinates: info.grid.corners_lonlat });
      else {
        map.addSource('observation', { type: 'image', url, coordinates: info.grid.corners_lonlat });
        map.addLayer({ id: 'observation-layer', type: 'raster', source: 'observation', paint: { 'raster-opacity': .85 } }, 'municipal-hit');
      }
      map.setLayoutProperty('observation-layer', 'visibility', 'visible');
      map.setPaintProperty('observation-layer', 'raster-opacity', Number($('rs-opacity').value) / 100);
    } else if (map.getLayer('observation-layer')) map.setLayoutProperty('observation-layer', 'visibility', 'none');
    map.setLayoutProperty('base-light', 'visibility', document.documentElement.dataset.theme === 'dark' ? 'none' : 'visible');
    map.setLayoutProperty('base-dark', 'visibility', document.documentElement.dataset.theme === 'dark' ? 'visible' : 'none');
    for (const id of ['municipal-hit', 'municipal-lines']) map.setLayoutProperty(id, 'visibility', $('rs-boundaries').checked ? 'visible' : 'none');
    for (const id of ['river-lines', 'water-fill']) map.setLayoutProperty(id, 'visibility', $('rs-hydro').checked ? 'visible' : 'none');
    map.setLayoutProperty('center-points', 'visibility', $('rs-centers').checked ? 'visible' : 'none');
  }

  function updateLegend() {
    const info = state.catalog?.regions?.[state.region]?.[$('rs-period').value];
    const box = $('rs-legend'); box.replaceChildren();
    const difference = $('rs-compare').checked && $('rs-difference').checked && indexModes.has(mode());
    const title = document.createElement('strong'); title.textContent = `${difference ? 'Разность ' : ''}${mode().toUpperCase()} · ${info?.date?.slice(0, 10) || 'Нет данных'}${difference ? ' → ' + state.catalog.regions[state.region]?.[$('rs-period-b').value]?.date?.slice(0, 10) : ''}`;
    box.append(title);
    const gradient = document.createElement('div'); gradient.className = `rs-gradient ${difference ? 'difference' : indexModes.has(mode()) ? 'index' : ''}`; box.append(gradient);
    const method = document.createElement('p'); method.textContent = difference ?
      'B − A, фиксированная шкала −0,6…+0,6; только совместно валидные пиксели.' : indexModes.has(mode()) ?
      'Фиксированная шкала −1…+1; прозрачность = NoData / облачность.' :
      'Фиксированное растяжение отражательной способности; RGB только для отображения.'; box.append(method);
    const detail = document.createElement('p'); detail.textContent = `Пилотная сетка 20 м · валидно ${format(info?.local_valid_pct)} % внутри участка.`;
    box.append(detail);
  }
  function updateMeta() {
    const metaSeq = state.metaSeq = (state.metaSeq || 0) + 1;
    const info = state.catalog?.regions?.[state.region]?.[$('rs-period').value];
    const block = $('rs-meta'); block.replaceChildren();
    const rows = info ? [
      `Дата: ${info.date.slice(0, 10)}`, `Сцена: ${info.scene_id}`, `Платформа: ${info.platform}`,
      `Processing baseline: ${info.processing_baseline}`, `Облачность всей сцены: ${format(info.scene_cloud_pct)} %`,
      `Валидно внутри пилотного участка: ${format(info.local_valid_pct)} %`,
      `Площадь участка: ${(info.grid.width * info.grid.height * info.grid.pixel_size_m ** 2 / 1e6).toFixed(2)} км²`,
      `Сетка точечных значений: ${info.grid.pixel_size_m} м (нативные B11/SCL — 20 м)`,
      formulas[mode()] || 'RGB-композиция предназначена только для визуального анализа.'] : [];
    rows.forEach(value => { const p = document.createElement('p'); p.textContent = value; block.append(p); });
    if ($('rs-compare').checked && indexModes.has(mode())) {
      get(api('/api/remote-sensing/comparison', { region: state.region, first: $('rs-period').value,
        second: $('rs-period-b').value, index: mode() })).then(result => {
        if (metaSeq !== state.metaSeq) return;
        const p = document.createElement('p');
        p.textContent = `Совместно валидно: ${format(result.joint_valid_area_km2)} км² из ${format(result.pilot_area_km2)} км² пилота.`;
        block.append(p);
      }).catch(() => {});
    }
    if (!info?.available) status('Численные спутниковые ресурсы не установлены. Остальные разделы GeoAtlas доступны.');
    else status('Пилотный спутниковый участок доступен. Нажмите на карту для численного значения.');
  }
  function compareLayout() {
    const active = $('rs-compare').checked;
    $('rs-period-b-wrap').hidden = !active; $('rs-difference').disabled = !active || !indexModes.has(mode());
    if ($('rs-difference').disabled) $('rs-difference').checked = false;
    $('rs-map-b').hidden = !active; $('rs-badge-b').hidden = !active;
    const mobile = matchMedia('(max-width: 700px)').matches;
    $('rs-swipe-wrap').hidden = !active || mobile; $('rs-mobile-switch').hidden = !active || !mobile;
    $('rs-map-b').style.clipPath = active && !mobile ? `inset(0 0 0 ${$('rs-swipe').value}%)` : '';
    if (active && mobile) { $('rs-map-b').style.visibility = 'hidden'; $('rs-badge-b').hidden = true; }
    else $('rs-map-b').style.visibility = '';
    state.maps.forEach(map => { map.resize(); applyMap(map); });
  }
  async function inspectPoint(lon, lat) {
    state.selectedPoint = [lon, lat];
    if (!available($('rs-period').value)) return;
    state.pointAbort?.abort();
    const pointCtrl = state.pointAbort = new AbortController();
    const signal = AbortSignal.any ? AbortSignal.any([pageAbort.signal, pointCtrl.signal]) : pointCtrl.signal;
    const selectedIndex = currentIndex();
    try {
      const item = await get(api('/api/remote-sensing/point', { region: state.region,
        period: $('rs-period').value, index: selectedIndex, lon, lat }), signal);
      if (pointCtrl !== state.pointAbort || pageAbort.signal.aborted) return;
      $('rs-point').textContent = `${selectedIndex.toUpperCase()} · ${format(item.value)} · ${item.date.slice(0, 10)} · пиксель сетки ${item.pixel_size_m} м${item.status === 'NoData' ? ' (вне покрытия или скрыт маской)' : ''}`;
      const entries = await Promise.all(Object.keys(state.catalog.regions[state.region]).map(async period => {
        if (!available(period)) return [period, null];
        const result = await get(api('/api/remote-sensing/point', { region: state.region, period,
          index: selectedIndex, lon, lat }), signal); return [period, result.value]; }));
      if (pointCtrl !== state.pointAbort || pageAbort.signal.aborted) return;
      if (state.chart) state.chart.destroy();
      state.chart = new Chart($('rs-chart'), { type: 'line', data: { labels: entries.map(([period]) => titles[period]),
        datasets: [{ label: selectedIndex.toUpperCase(), data: entries.map(([, value]) => value),
          borderColor: '#2563eb', backgroundColor: '#60a5fa', spanGaps: false }] },
      options: { responsive: true, maintainAspectRatio: false, animation: false, scales: { y: { min: -1, max: 1 } } } });
    } catch (error) { if (error?.name !== 'AbortError' && !pageAbort.signal.aborted) status(error.message); }
  }
  async function inspectMunicipality(oktmo) {
    state.selected = oktmo; $('rs-csv').disabled = !available($('rs-period').value);
    syncRsContext(true);
    state.muniAbort?.abort();
    const muniCtrl = state.muniAbort = new AbortController();
    const signal = AbortSignal.any ? AbortSignal.any([pageAbort.signal, muniCtrl.signal]) : muniCtrl.signal;
    try {
      const item = await get(api('/api/remote-sensing/municipality', { region: state.region,
        period: $('rs-period').value, index: currentIndex(), oktmo }), signal);
      if (muniCtrl !== state.muniAbort || pageAbort.signal.aborted) return;
      $('rs-municipal').textContent = `${item.municipality} · ОКТМО ${oktmo}. Среднее ${format(item.mean)}, медиана ${format(item.median)}; валидная площадь ${format(item.valid_area_m2 / 1e6)} км² из ${format(item.total_area_m2 / 1e6)} км² внутри пилота. Покрытие ${format(item.coverage_pct)} %. На весь муниципалитет не экстраполировать.`;
    } catch (error) { if (error?.name !== 'AbortError' && !pageAbort.signal.aborted) $('rs-municipal').textContent = error.message; }
  }
  async function changeRegion() {
    state.region = $('rs-region').value; state.selected = null; $('rs-csv').disabled = true;
    $('rs-municipal').textContent = ''; $('rs-point').textContent = 'Нажмите на карту для численного значения индекса.';
    const sequence = ++state.sequence; state.geometry = null; state.mapFeatures = null; state.overlays = null;
    for (const map of state.maps) if (map.getSource('municipal')) {
      map.getSource('municipal').setData({ type: 'FeatureCollection', features: [] });
      map.getSource('rivers').setData({ type: 'FeatureCollection', features: [] });
      map.getSource('water-bodies').setData({ type: 'FeatureCollection', features: [] });
      map.getSource('centers').setData({ type: 'FeatureCollection', features: [] });
    }
    await loadGeometry(state.region, sequence).catch(error => { if (!isAbort(error)) status(error.message); });
    if (state.geometry) window.GeoAtlasTelemetry?.open(`remote-sensing:${state.region}`);
    const info = state.catalog.regions[state.region]?.[$('rs-period').value];
    if (info) {
      const bounds = info.grid.corners_lonlat.reduce((box, point) => box.extend(point),
        new maplibregl.LngLatBounds(info.grid.corners_lonlat[0], info.grid.corners_lonlat[0]));
      state.maps[0].fitBounds(bounds, { padding: 35, duration: 0 });
      if (state.maps[1].getSource('municipal')) state.maps[1].fitBounds(bounds, { padding: 35, duration: 0 });
    }
    redraw();
  }
  function syncRsContext(save = false) {
    const ws = window.GeoAtlasWorkspace;
    if (!ws?.context) return;
    const period = $('rs-period')?.value || 'spring';
    const curMode = mode();
    const labLink = document.querySelector('.rs-actions a[href^="/laboratory"]');
    if (labLink) {
      labLink.href = ws.context.buildUrl('/laboratory', {
        region: state.region,
        oktmo: state.selected || '',
        layer: 'sentinel',
        period,
        mode: curMode,
      });
    }
    if (save) {
      ws.context.save({
        region: state.region,
        oktmo: state.selected || '',
        period,
        mode: curMode,
        layer: 'sentinel',
        module: 'remote-sensing',
        path: ws.context.buildUrl('/remote-sensing', { region: state.region, oktmo: state.selected || '', period, mode: curMode }),
      });
    }
  }
  function redraw() { state.maps.forEach(applyMap); updateLegend(); updateMeta(); compareLayout(); syncRsContext(true);
    if (state.selectedPoint) inspectPoint(...state.selectedPoint); if (state.selected) inspectMunicipality(state.selected); }

  async function exportPng() {
    try {
      const map = state.maps[0];
      await new Promise(resolve => { map.once('idle', resolve); map.triggerRepaint(); setTimeout(resolve, 8000); });
      const source = map.getCanvas(), canvas = document.createElement('canvas');
      canvas.width = source.width + 300; canvas.height = source.height + 205;
      const context = canvas.getContext('2d'); context.fillStyle = '#fff'; context.fillRect(0, 0, canvas.width, canvas.height);
      context.fillStyle = '#111827'; context.font = 'bold 20px sans-serif'; context.fillText('GeoAtlas · Спутниковый анализ', 20, 30);
      context.font = '13px sans-serif'; const info = state.catalog.regions[state.region][$('rs-period').value];
      context.fillText(`${info.date.slice(0, 10)} · ${info.scene_id} · ${mode().toUpperCase()} · сетка 20 м`, 20, 55);
      context.drawImage(source, 0, 75);
      context.fillStyle = '#111827'; context.font = '12px sans-serif';
      ['Copernicus Sentinel data 2025 / Element 84', 'Подложка © Esri · границы © OpenStreetMap (ODbL 1.0)',
        `Исходные каналы 10/20 м · пилот 20 м · SCL маска · валидно ${format(info.local_valid_pct)} %`,
        'За пределами пилота и для облачных пикселей: NoData.',
        formulas[mode()] || 'RGB-композиция только для отображения.'].forEach((line, i) =>
          context.fillText(line, 20, source.height + 100 + i * 18));
      const left = source.width + 14, title = `${mode().toUpperCase()} · ${info.date.slice(0, 10)}`;
      context.font = 'bold 16px sans-serif'; context.fillText(title, left, 105, 275);
      if (indexModes.has(mode()) || $('rs-difference').checked) {
        const gradient = context.createLinearGradient(left, 0, left + 260, 0);
        const colors = $('rs-difference').checked ? ['#2166ac', '#92c5de', '#f7f7f7', '#f4a582', '#b2182b'] :
          ['#313695', '#4575b4', '#f7f7f7', '#fee08b', '#91cf60', '#1a9850', '#006837'];
        colors.forEach((color, i) => gradient.addColorStop(i / (colors.length - 1), color));
        context.fillStyle = gradient; context.fillRect(left, 126, 260, 19);
        context.fillStyle = '#111827'; context.font = '12px sans-serif';
        context.fillText($('rs-difference').checked ? '−0,6' : '−1', left, 163);
        context.fillText('0', left + 127, 163); context.fillText($('rs-difference').checked ? '+0,6' : '+1', left + 240, 163);
      } else { context.font = '12px sans-serif'; context.fillText('RGB · фиксированное растяжение', left, 136, 270); }
      context.fillText(`Валидно ${format(info.local_valid_pct)} % внутри пилота`, left, 190, 275);
      context.fillText('Облака / вне участка: NoData', left, 210, 275);
      const link = document.createElement('a'); link.href = canvas.toDataURL('image/png');
      link.download = `geoatlas-sentinel-${state.region}-${$('rs-period').value}.png`; link.click();
    } catch (error) { status(`Экспорт PNG недоступен: ${error.message}`); }
  }

  async function main() {
    try { state.catalog = await get('/api/remote-sensing/catalog'); }
    catch (error) { if (!isAbort(error)) status(`Каталог недоступен: ${error.message}`); return; }
    const ws = window.GeoAtlasWorkspace;
    const params = new URLSearchParams(location.search);
    const ctxRes = ws?.context
      ? ws.context.resolve('remote-sensing', { defaults: { region: 'rostov' } })
      : { context: { region: params.get('region') || 'rostov', oktmo: params.get('oktmo') || '', period: params.get('period') || '', mode: params.get('mode') || '' }, notice: null };
    if (ws && ctxRes.notice) {
      ws.showContextBanner(document.querySelector('.rs-shell'), ctxRes.notice);
    }
    const reqReg = ctxRes.context.region;
    const overrides = (reqReg && state.catalog.regions[reqReg]) ? { region: reqReg } : {};
    if (ctxRes.context.mode) overrides.mode = ctxRes.context.mode;
    const restored = ws ? ws.state.load('remote-sensing', { region: 'rostov' }, overrides) : { region: overrides.region || 'rostov', mode: overrides.mode };
    state.region = state.catalog.regions[restored.region] ? restored.region : 'rostov';
    $('rs-region').value = state.region;
    if (restored.mode && Array.from($('rs-mode').options).some(o => o.value === restored.mode)) {
      $('rs-mode').value = restored.mode;
    }
    for (const id of ['rs-period', 'rs-period-b']) {
      Object.entries(state.catalog.regions[state.region]).forEach(([period, info]) => {
        const option = new Option(`${titles[period]} · ${info.date.slice(0, 10)}`, period); $(id).add(option); }); }
    const reqPeriod = ctxRes.context.period;
    $('rs-period').value = (reqPeriod && state.catalog.regions[state.region]?.[reqPeriod]) ? reqPeriod : 'spring';
    $('rs-period-b').value = 'summer';
    const initialOktmo = /^\d{8}$/.test(ctxRes.context.oktmo || '') ? ctxRes.context.oktmo : '';
    state.maps = [createMap('rs-map-a'), createMap('rs-map-b')];
    $('rs-region').onchange = async () => { for (const id of ['rs-period', 'rs-period-b']) {
      $(id).replaceChildren(); Object.entries(state.catalog.regions[$('rs-region').value]).forEach(([period, info]) =>
        $(id).add(new Option(`${titles[period]} · ${info.date.slice(0, 10)}`, period))); }
      $('rs-period').value = 'spring'; $('rs-period-b').value = 'summer';
      if (ws) ws.state.save('remote-sensing', { region: $('rs-region').value });
      await changeRegion(); };
    for (const id of ['rs-period', 'rs-period-b', 'rs-mode', 'rs-opacity', 'rs-boundaries', 'rs-centers', 'rs-compare', 'rs-difference'])
      $(id).onchange = event => { if (event?.isTrusted && ['rs-mode','rs-boundaries','rs-centers'].includes(id)) window.GeoAtlasTelemetry?.toggle(`remote-sensing:${state.region}:${id}`);
        if (ws && id === 'rs-mode') ws.state.save('remote-sensing', { mode: $('rs-mode').value }); redraw(); };
    $('rs-hydro').onchange = event => { if (event?.isTrusted) window.GeoAtlasTelemetry?.toggle(`remote-sensing:${state.region}:hydro`); redraw(); if ($('rs-hydro').checked) loadHydro(state.region, state.sequence); };
    $('rs-swipe').oninput = compareLayout;
    $('rs-show-a').onclick = () => { $('rs-map-b').style.visibility = 'hidden'; $('rs-badge-a').hidden = false; $('rs-badge-b').hidden = true; };
    $('rs-show-b').onclick = () => { $('rs-map-b').style.visibility = 'visible'; $('rs-badge-a').hidden = true; $('rs-badge-b').hidden = false; state.maps[1].resize(); };
    const rsPdfHandler = async () => {
      try { const map = state.maps[0];
        await new Promise(resolve => { map.once('idle', resolve); map.triggerRepaint(); setTimeout(resolve, 8000); });
        const image = $('rs-print-image'); image.src = map.getCanvas().toDataURL('image/png');
        await image.decode(); window.print(); } catch (error) { status(`Печать недоступна: ${error.message}`); } };
    const rsCsvHandler = () => { if (!state.selected) return; location.href = api('/api/remote-sensing/municipality.csv',
      { region: state.region, period: $('rs-period').value, index: currentIndex(), oktmo: state.selected }); };
    $('rs-png').onclick = exportPng; $('rs-pdf').onclick = rsPdfHandler; $('rs-csv').onclick = rsCsvHandler;
    if (ws) {
      ws.bindFullscreen($('rs-fullscreen'), $('rs-ws-stage'), {
        getMap: () => state.maps[0],
        labelIdle: 'Полный экран',
        labelActive: 'Выйти из полного экрана',
        onChange: () => state.maps.forEach(map => map.resize()),
      });
      ws.mountSearch($('rs-ws-search'), {
        getRegion: () => state.region || 'rostov',
        placeholder: 'Поиск муниципалитета / центра…',
        onSelect: async (item) => {
          if (item.region && state.catalog.regions[item.region] && item.region !== state.region) {
            $('rs-region').value = item.region;
            ws.state.save('remote-sensing', { region: item.region });
            await $('rs-region').onchange();
          }
          if (state.maps[0]) ws.adaptMap(state.maps[0]).focus(item);
          ws.showObjectCard($('rs-object-card'), item, {
            capabilities: { passport: Boolean(item.oktmo), laboratory: true, analytics: Boolean(item.oktmo), terrain3d: Boolean(item.oktmo), studio: true, timeline: true },
            layer: 'sentinel',
            onClose: () => ws.showObjectCard($('rs-object-card'), null),
          });
          if (item.oktmo) inspectMunicipality(item.oktmo);
        },
      });
      ws.mountExportMenu($('rs-ws-export'), [
        { id: 'png', label: 'PNG карты', onClick: exportPng },
        { id: 'pdf', label: 'Печать / PDF', onClick: rsPdfHandler },
        { id: 'csv', label: 'CSV территории', onClick: rsCsvHandler },
      ], { label: 'Экспорт' });
      $('rs-ws-reset-extent')?.addEventListener('click', () => {
        const info = state.catalog?.regions?.[state.region]?.[$('rs-period').value];
        const corners = info?.grid?.corners_lonlat;
        if (corners && state.maps[0]) {
          const b = corners.reduce((acc, pt) => acc.extend(pt), new maplibregl.LngLatBounds(corners[0], corners[0]));
          state.maps[0].fitBounds(b, { padding: 30, duration: 300 });
        }
      });
      $('rs-ws-reset-state')?.addEventListener('click', async () => {
        ws.state.reset('remote-sensing');
        ws.showObjectCard($('rs-object-card'), null);
        $('rs-region').value = 'rostov';
        $('rs-mode').value = 'natural';
        await $('rs-region').onchange();
      });
    } else {
      $('rs-fullscreen').onclick = () => { const frame = $('rs-map-wrap');
        if (document.fullscreenElement) document.exitFullscreen(); else frame.requestFullscreen(); };
      document.addEventListener('fullscreenchange', () => state.maps.forEach(map => map.resize()));
    }
    const observer = new MutationObserver(redraw); observer.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });
    window.addEventListener('resize', compareLayout);
    window.addEventListener('pagehide', () => {
      state.pointAbort?.abort();
      state.muniAbort?.abort();
      pageAbort.abort();
      window.removeEventListener('resize', compareLayout);
      state.chart?.destroy();
      state.maps.forEach(map => map.remove());
      observer.disconnect();
    }, { once: true });
    await changeRegion();
    if (initialOktmo) await inspectMunicipality(initialOktmo);
    syncRsContext(true);
  }
  main();
})();
