(function () {
  'use strict';
  const $ = id => document.getElementById(id);
  const slug = location.pathname.split('/').pop();
  const ws = window.GeoAtlasWorkspace;
  const status = message => { $('um-status').textContent = message; };
  if (!/^map-[0-9a-f]{32}$/.test(slug)) {
    status('Карта не найдена');
    ws?.showContextBanner(document.querySelector('.um-shell'), {
      code: 'invalid_user_map',
      severity: 'error',
      title: 'Некорректный адрес пользовательской карты',
      message: 'Указанный идентификатор карты не соответствует формату опубликованных карт.',
      actions: [{ label: '← Все регионы', href: '/#regions-section' }, { label: 'Учебный кабинет', href: '/education' }],
    });
    return;
  }

  const stateId = `user_map:${slug}`;
  const saved = ws ? ws.state.load(stateId, { layers: { polygons: true, labels: false, opacity: 0.35 } }, {}) : { layers: { polygons: true, labels: false, opacity: 0.35 } };

  const map = L.map('um-map', { zoomControl: true });
  const osm = L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
    attribution: '&copy; OpenStreetMap contributors', maxZoom: 19
  }).addTo(map);
  const carto = L.tileLayer('/tiles/carto/voyager/{z}/{x}/{y}.png', {
    attribution: '&copy; OpenStreetMap contributors · &copy; CARTO', maxZoom: 19
  });
  const esri = L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/{z}/{y}/{x}', {
    attribution: 'Tiles &copy; Esri', maxZoom: 19
  });
  L.control.layers({ 'OpenStreetMap': osm, 'CARTO Voyager': carto, 'Esri World Street Map': esri }, null, { position: 'topright' }).addTo(map);
  map.on('baselayerchange', event => window.GeoAtlasTelemetry?.toggle(`user_map:${slug}:${event.name}`));
  L.control.scale({ position: 'bottomright' }).addTo(map);
  map.setView([47, 40], 6);

  const adapter = ws ? ws.adaptMap(map) : null;
  let shapes = null, target = null, order = [], initialBounds = null, selectedLayer = null, searchItems = [], mapMeta = null;

  const label = feature => String(feature.properties?.name || 'Объект');

  let statistics, selectedMetric;
  function showStatistics() {
    const box = $('um-stats');
    if (!statistics || !selectedMetric) return;
    const meta = statistics.catalog[selectedMetric];
    const code = selectedLayer?.feature.properties.id;
    const series = statistics.series[code]?.[selectedMetric]?.series || {};
    box.querySelector('p').textContent = [meta.name, meta.unit, meta.attribution, ...Object.entries(series)
      .map(([year,value]) => year + ' — ' + (value ?? 'нет данных'))].join(' · ');
  }
  function applyPolygonStyles() {
    if (!shapes) return;
    const opacity = Math.max(0.05, Math.min(1, Number($('um-layer-opacity')?.value || 35) / 100));
    const showPoly = !!$('um-layer-polygons')?.checked;
    const showLabels = !!$('um-layer-labels')?.checked;
    shapes.eachLayer((layer) => {
      const isSel = layer === selectedLayer;
      layer.setStyle({
        color: isSel ? '#DC2626' : '#2563EB',
        weight: showPoly ? (isSel ? 3 : 1.5) : 0,
        opacity: showPoly ? 1 : 0,
        fillColor: isSel ? '#F59E0B' : '#60A5FA',
        fillOpacity: showPoly ? (isSel ? Math.min(0.65, opacity + 0.2) : opacity) : 0,
      });
      if (showLabels) layer.openTooltip();
      else layer.closeTooltip();
    });
  }

  function saveViewState() {
    if (!ws) return;
    const c = map.getCenter();
    ws.state.save(stateId, {
      center: [Number(c.lat.toFixed(5)), Number(c.lng.toFixed(5))],
      zoom: map.getZoom(),
      layers: {
        polygons: !!$('um-layer-polygons')?.checked,
        labels: !!$('um-layer-labels')?.checked,
        opacity: Number($('um-layer-opacity')?.value || 35) / 100,
      },
    });
  }

  function selectFeature(layer, focusZoom = false) {
    selectedLayer = layer;
    applyPolygonStyles();
    if (focusZoom && layer.getBounds) {
      map.fitBounds(layer.getBounds(), { padding: [28, 28], maxZoom: 12 });
    }
    const p = layer.feature.properties || {};
    status(`${label(layer.feature)} · ID: ${p.id ?? '—'}`);
    showStatistics();
    if (ws && mapMeta) {
      const hasStats = Boolean(statistics && Object.keys(statistics.catalog || {}).length);
      const effectiveCaps = { ...(mapMeta.capabilities || {}), statistics: hasStats };
      ws.showObjectCard($('um-object-card'), {
        name: label(layer.feature),
        type_label: 'Объект импортированной карты',
        region: slug,
        region_title: mapMeta.title,
        metrics: { object_id: p.id, license: mapMeta.license },
        source: mapMeta.source,
        capabilities: effectiveCaps,
      }, {
        capabilities: effectiveCaps,
        onClose: () => { selectedLayer = null; applyPolygonStyles(); },
      });
    }
  }

  function startPracticum() {
    if (!order.length) return;
    const labelsToggle = $('um-layer-labels');
    if (labelsToggle && labelsToggle.checked) {
      labelsToggle.checked = false;
      applyPolygonStyles();
    }
    target = order[Math.floor(Math.random() * order.length)];
    $('um-target').textContent = `Найдите на карте: ${label(target.feature)}`;
    status('Выберите соответствующий полигон на карте.');
  }

  $('um-practicum').addEventListener('click', startPracticum);

  if (ws) {
    ws.bindFullscreen($('um-fullscreen'), $('um-map-wrap'), {
      mapAdapter: adapter,
      labelIdle: '⛶ На весь экран',
      labelActive: '✕ Выйти',
    });
    ws.mountSearch($('um-ws-search'), {
      localItems: () => searchItems,
      placeholder: 'Поиск объекта карты…',
      onSelect: (it) => { if (it._layer) selectFeature(it._layer, true); },
    });
  }

  $('um-layer-polygons').checked = saved.layers?.polygons !== false;
  $('um-layer-labels').checked = !!saved.layers?.labels;
  $('um-layer-opacity').value = String(Math.round((saved.layers?.opacity ?? 0.35) * 100));

  ['um-layer-polygons', 'um-layer-labels', 'um-layer-opacity'].forEach((id) => {
    $(id)?.addEventListener('input', () => { applyPolygonStyles(); saveViewState(); });
    $(id)?.addEventListener('change', () => { applyPolygonStyles(); saveViewState(); });
  });

  $('um-reset-extent')?.addEventListener('click', () => {
    if (initialBounds && adapter) adapter.resetExtent(initialBounds);
  });
  $('um-reset-state')?.addEventListener('click', () => {
    ws?.state.reset(stateId);
    $('um-layer-polygons').checked = true;
    $('um-layer-labels').checked = false;
    $('um-layer-opacity').value = '35';
    selectedLayer = null;
    if (ws) ws.showObjectCard($('um-object-card'), null);
    applyPolygonStyles();
    if (initialBounds && adapter) adapter.resetExtent(initialBounds);
  });

  map.on('moveend zoomend', saveViewState);

  function updateUserMapCapabilityNote() {
    const noteEl = document.querySelector('.um-note');
    if (!noteEl || !mapMeta) return;
    const supported = ['просмотр и поиск объектов'];
    if (mapMeta.capabilities?.practicum) supported.push('практикум на карте');
    if (statistics && Object.keys(statistics.catalog || {}).length) supported.push('подключённая статистика');
    noteEl.textContent = `Доступно для этой пользовательской карты: ${supported.join(', ')}. Инструменты встроенных регионов (паспорта МО, Map Studio, Атлас во времени, 3D-рельеф DEM, спутниковый анализ Sentinel-2, Пространственная лаборатория) для импортированных карт не поддерживаются.`;
  }

  Promise.all([
    fetch(`/api/user-maps/${slug}`, { credentials: 'same-origin', cache: 'no-store' }).then(async r => {
      if (!r.ok) { const d = await r.json().catch(() => ({})); const e = Error(d.detail || `HTTP ${r.status}`); e.status = r.status; throw e; }
      return r.json();
    }),
    fetch(`/api/user-maps/${slug}/geometry`, { credentials: 'same-origin' }).then(async r => {
      if (!r.ok) { const d = await r.json().catch(() => ({})); const e = Error(d.detail || `HTTP ${r.status}`); e.status = r.status; throw e; }
      return r.json();
    })
  ]).then(([meta, data]) => {
    mapMeta = meta;
    updateUserMapCapabilityNote();
    ws?.context?.save({
      region: slug,
      regionTitle: meta.title,
      module: 'user_map',
      label: meta.title,
      path: `/region/${encodeURIComponent(slug)}`,
    });
    const loadStatistics = async () => {
      const response = await fetch('/api/user-maps/' + slug + '/statistics');
      if (!response.ok) throw Error('Статистика карты недоступна');
      statistics = await response.json();
      updateUserMapCapabilityNote();
      const box = $('um-stats'), menu = document.createElement('select');
      box.replaceChildren();
      box.hidden = true;
      if (!Object.keys(statistics.catalog).length) { selectedMetric = null; return; }
      menu.setAttribute('aria-label', 'Показатель объекта');
      menu.style.maxWidth = '100%';
      for (const [key,item] of Object.entries(statistics.catalog)) menu.add(new Option(item.name, key));
      if (statistics.catalog[selectedMetric]) menu.value = selectedMetric;
      box.append(menu, document.createElement('p'));
      box.hidden = false;
      menu.onchange = () => { selectedMetric = menu.value; showStatistics(); };
      menu.onchange();
    };
    ws?.watchStatistics?.(loadStatistics);
    loadStatistics().catch(() => status('Статистика карты недоступна'));
    document.title = `${meta.title} — GeoAtlas`;
    $('um-title').textContent = meta.title; $('um-description').textContent = meta.description || '';
    $('um-count').textContent = String(meta.object_count); $('um-source').textContent = meta.source;
    $('um-license').textContent = meta.license; $('um-version').textContent = String(meta.current_version);
    shapes = L.geoJSON(data, {
      onEachFeature: (feature, layer) => {
        const safe = document.createElement('span');
        safe.textContent = label(feature);
        layer.bindTooltip(safe);
        order.push(layer);
        searchItems.push({
          id: feature.properties?.id || '',
          name: label(feature),
          type_label: 'Объект карты',
          _layer: layer,
        });
        layer.on('click', () => {
          if (!target) { selectFeature(layer, false); return; }
          if (feature.properties.id === target.feature.properties.id) {
            status('Верно! Можно выбрать следующий объект.');
            target = null;
            $('um-target').textContent = '';
            selectFeature(layer, false);
          } else {
            status('Попробуйте ещё раз.');
          }
        });
      }
    }).addTo(map);
    if (shapes.getBounds().isValid()) {
      initialBounds = shapes.getBounds();
      if (Array.isArray(saved.center) && saved.center.length === 2 && typeof saved.zoom === 'number') {
        map.setView(saved.center, saved.zoom);
      } else {
        map.fitBounds(initialBounds, { padding: [20, 20] });
      }
    }
    applyPolygonStyles();
    $('um-practicum').hidden = !meta.capabilities.practicum;
    status(`Загружено объектов: ${order.length}.`);
    window.GeoAtlasTelemetry?.open(`user_map:${slug}`);
  }).catch(error => {
    status(`Не удалось открыть карту: ${error.message}`);
    ws?.showContextBanner(document.querySelector('.um-shell'), {
      code: error.status === 404 ? 'not_found' : (error.status === 409 ? 'archived' : 'unavailable'),
      severity: 'error',
      title: error.status === 404 ? 'Пользовательская карта не найдена или скрыта' : 'Пользовательская карта временно недоступна',
      message: error.message,
      actions: [{ label: '← Все регионы', href: '/#regions-section' }, { label: 'Учебный кабинет', href: '/education' }],
    });
  });
})();
