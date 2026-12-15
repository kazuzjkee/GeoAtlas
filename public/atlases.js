(() => {
  'use strict';
  const $ = (id) => document.getElementById(id);
  const el = (tag, cls, txt) => {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (txt != null) n.textContent = String(txt);
    return n;
  };
  const REGION_NAMES = { rostov: 'Ростовская область', krasnodar: 'Краснодарский край', both: 'Ростовская обл. и Краснодарский край' };
  const CATEGORY_NAMES = {
    regional: 'Региональная география', physical: 'Физическая география',
    economic: 'Социально-экономическая', environmental: 'Природопользование',
    methodology: 'Методология и ДЗЗ', custom: 'Авторский курс',
  };
  const BLOCK_LABELS = {
    text: 'Учебный текст', geo_description: 'Географическое описание',
    interactive_map: 'Интерактивная карта', passport: 'Муниципальный паспорт',
    chart: 'Статистическая диаграмма', map3d: '3D-карта', elevation_profile: 'Высотный профиль',
    time_atlas: 'Историческая карта Time Atlas', map_studio: 'Карта Map Studio',
    remote_sensing: 'Спутниковое наблюдение', hydrology: 'Гидрологическое исследование',
    assignment: 'Практическое задание', quiz_questions: 'Контрольные вопросы',
  };

  const state = {
    user: null, isTeacher: false, library: [], assignedMap: {},
    currentDetail: null, currentVersionData: null, activeChapterIdx: 0,
    charts: [], hydroCatalog: null, sentinelCatalog: null,
    draft: null, draftId: null, draftRev: 1, draftPublishedVersion: 0, builderChapterIdx: 0,
    groups: [], labProjects: [], groupTasksCache: {}, returnUrl: null,
  };

  const status = (msg) => { $('at-status').textContent = msg; };
  const fmtDate = (ts) => ts ? new Date(ts * 1000).toLocaleDateString('ru-RU') : '—';
  const fmtNum = (v, d = 1) => v == null ? 'Нет данных' : new Intl.NumberFormat('ru-RU', { maximumFractionDigits: d }).format(v);

  async function api(path, opts = {}) {
    const res = await fetch(path, {
      credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json', ...(opts.headers || {}) },
      ...opts,
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
    return data;
  }

  function showView(view) {
    $('at-library-view').hidden = view !== 'library';
    $('at-reader-view').hidden = view !== 'reader';
    $('at-builder-view').hidden = view !== 'builder';
  }

  function destroyCharts() {
    state.charts.forEach((c) => { try { c.destroy(); } catch (_) {} });
    state.charts = [];
  }

  function hasActiveFilters() {
    return Boolean($('at-q').value.trim() || $('at-region').value || $('at-category').value || $('at-discipline').value.trim() || $('at-scope').value !== 'all');
  }

  function resetFilters() {
    $('at-q').value = '';
    $('at-region').value = '';
    $('at-category').value = '';
    $('at-discipline').value = '';
    $('at-scope').value = 'all';
    loadLibrary();
  }

  function moduleDeepLink(blk) {
    const reg = encodeURIComponent(blk.region || 'rostov');
    const ret = encodeURIComponent(location.pathname + location.search);
    switch (blk.type) {
      case 'interactive_map':
        return { href: `/public/maps/${blk.region === 'krasnodar' ? 'krasnodar' : 'rostov'}_quiz_map.html`, label: '🗺️ Открыть интерактивную карту' };
      case 'passport':
        return { href: `/analytics?region=${reg}${blk.oktmo ? `&oktmo=${encodeURIComponent(blk.oktmo)}` : ''}`, label: '📑 Открыть паспорт в Аналитике' };
      case 'chart':
      case 'time_atlas':
        return { href: `/timeline?region=${reg}${blk.indicator ? `&indicator=${encodeURIComponent(blk.indicator)}` : ''}`, label: '⏳ Открыть Атлас во времени' };
      case 'map3d':
        return { href: `/maps3d?region=${reg}&view=${encodeURIComponent(blk.view || 'terrain')}${blk.style ? `&layer=${encodeURIComponent(blk.style)}` : ''}`, label: '🧊 Открыть 3D-карту' };
      case 'elevation_profile':
        return { href: `/maps3d?region=${reg}&view=terrain`, label: '⛰️ Открыть профили на 3D-рельефе' };
      case 'map_studio':
        return { href: blk.project_id ? `/studio?project=${blk.project_id}` : `/studio?region=${reg}`, label: '🎨 Открыть в Map Studio' };
      case 'remote_sensing':
        return { href: `/remote-sensing?region=${reg}`, label: '🛰️ Открыть спутниковый анализ' };
      case 'hydrology':
        return { href: `/hydrology?region=${reg}`, label: '💧 Открыть модуль Гидрология' };
      case 'assignment':
        return { href: blk.assignment_id ? `/laboratory?assignment=${encodeURIComponent(blk.assignment_id)}&return=${ret}` : '/education', label: '🎓 Перейти к практической работе' };
      default:
        return null;
    }
  }

  async function refreshAssignedProgress() {
    if (!state.user) { state.assignedMap = {}; return; }
    try {
      const data = await api('/api/atlases/assigned/me');
      const map = {};
      for (const a of data.assigned || []) map[a.atlas_id] = a;
      state.assignedMap = map;
    } catch (_) {
      state.assignedMap = {};
    }
  }

  async function loadLibrary() {
    const params = new URLSearchParams({
      q: $('at-q').value.trim(),
      region: $('at-region').value,
      category: $('at-category').value,
      discipline: $('at-discipline').value.trim(),
      scope: $('at-scope').value,
    });
    try {
      const [data] = await Promise.all([api(`/api/atlases?${params}`), refreshAssignedProgress()]);
      state.library = data.atlases || [];
      renderLibrary();
      const countText = `Найдено атласов: ${state.library.length}`;
      if ($('at-library-count')) $('at-library-count').textContent = countText;
      if ($('at-reset-filters')) $('at-reset-filters').hidden = !hasActiveFilters();
      status('');
    } catch (e) { status(`Ошибка загрузки библиотеки: ${e.message}`); }
  }

  function renderLibrary() {
    const grid = $('at-library-grid');
    grid.replaceChildren();
    if (!state.library.length) {
      const emptyBox = el('div', 'at-empty');
      emptyBox.append(
        el('strong', '', hasActiveFilters() ? 'Подходящих атласов не найдено' : 'В библиотеке пока нет доступных атласов'),
        el('p', 'at-muted', hasActiveFilters() ? 'Попробуйте изменить поисковый запрос, регион, категорию или фильтр доступности.' : 'Пока можно изучить карты регионов или выполнить самостоятельную работу в практикуме.'),
      );
      if (hasActiveFilters()) {
        const rst = el('button', 'ga-btn', 'Сбросить все фильтры');
        rst.type = 'button';
        rst.onclick = resetFilters;
        emptyBox.append(rst);
      }
      grid.append(emptyBox);
      return;
    }
    for (const a of state.library) {
      const card = el('article', 'at-atlas-card');
      const top = el('div');
      const badges = el('div', 'at-badges');
      const statusLabel = a.status === 'published'
        ? `✓ Опубликован v${a.current_version}`
        : a.status === 'archived'
          ? '📦 В архиве'
          : '📝 Черновик';
      badges.append(el('span', `at-badge ${a.status === 'published' ? 'pub' : ''}`, statusLabel));
      if (a.assigned_to_me) badges.append(el('span', 'at-badge grp', '👥 Назначен группе'));
      badges.append(el('span', 'at-badge', REGION_NAMES[a.region] || a.region));
      badges.append(el('span', 'at-badge', CATEGORY_NAMES[a.category] || a.category));

      const h3 = el('h3', '', a.title);
      h3.style.margin = '0.25rem 0 0.35rem';
      const meta = el('p', 'at-muted', `${a.discipline} · Глав: ${a.chapter_count} · Автор: ${a.author_name} · Обновлён: ${fmtDate(a.updated_at)}`);
      const desc = el('p', 'at-muted', a.description || a.goals || '');
      desc.style.marginTop = '0.45rem';
      top.append(badges, h3, meta, desc);

      const assigned = state.assignedMap[a.id];
      if (assigned && assigned.total_chapters > 0) {
        const pct = Math.round((assigned.self_completed_chapters / assigned.total_chapters) * 100);
        const progWrap = el('div', 'at-progress-wrap');
        const bar = el('div', 'at-progress-bar');
        const fill = document.createElement('span');
        fill.style.width = `${pct}%`;
        bar.append(fill);
        const duePart = assigned.due_at ? ` · срок: ${fmtDate(assigned.due_at)}` : '';
        progWrap.append(
          bar,
          el('p', 'at-muted', `Прогресс (${assigned.group_name}): ${assigned.self_completed_chapters}/${assigned.total_chapters} гл. отмечено · ${assigned.viewed_chapters}/${assigned.total_chapters} просм.${duePart}`),
        );
        top.append(progWrap);
      }

      const acts = el('div', 'at-card-actions');
      if (a.current_version > 0 || a.can_edit) {
        const openBtn = el('button', 'ga-btn ga-btn-primary', a.current_version > 0 ? 'Открыть' : 'Предпросмотр черновика');
        openBtn.type = 'button';
        openBtn.onclick = () => openReader(a.id, a.current_version || 0);
        acts.append(openBtn);
      }
      if (a.can_edit) {
        const editBtn = el('button', 'ga-btn', 'Конструктор');
        editBtn.type = 'button';
        editBtn.onclick = () => openBuilder(a.id);
        acts.append(editBtn);
      }
      if (state.isTeacher) {
        const cloneBtn = el('button', 'ga-btn', 'Копировать');
        cloneBtn.type = 'button';
        cloneBtn.onclick = async () => {
          try {
            const res = await api(`/api/atlases/${encodeURIComponent(a.id)}/clone`, { method: 'POST' });
            status(`Создана копия «${res.atlas.title}»`);
            openBuilder(res.atlas.id);
          } catch (e) { status(e.message); }
        };
        acts.append(cloneBtn);
      }
      card.append(top, acts);
      grid.append(card);
    }
  }

  async function ensureCatalogs() {
    if (!state.hydroCatalog) state.hydroCatalog = await api('/api/hydrology/catalog').catch(() => ({ available: false }));
    if (!state.sentinelCatalog) state.sentinelCatalog = await api('/api/remote-sensing/catalog').catch(() => ({ regions: {} }));
  }

  async function openReader(atlasId, version = null, chapterId = null) {
    showView('reader');
    destroyCharts();
    try {
      const detail = (await api(`/api/atlases/${encodeURIComponent(atlasId)}`)).atlas;
      state.currentDetail = detail;
      const ver = version != null ? Number(version) : (detail.current_version || 0);
      const verSel = $('at-ver-select');
      verSel.replaceChildren();
      if (detail.can_edit) verSel.add(new Option('Черновик (предпросмотр)', '0'));
      for (const v of detail.versions || []) verSel.add(new Option(`Версия v${v.version} (${fmtDate(v.published_at)})`, String(v.version)));
      verSel.value = String(ver);
      const vdata = await api(`/api/atlases/${encodeURIComponent(atlasId)}/versions/${ver}`);
      state.currentVersionData = vdata;
      const c = vdata.content;
      $('at-reader-title').textContent = c.title;
      $('at-reader-sub').textContent = `${c.discipline} · ${REGION_NAMES[c.region] || c.region} · ${vdata.version === 0 ? 'Черновик (v0)' : `Версия v${vdata.version}`} · Автор: ${vdata.author_name}`;
      $('at-edit-atlas-btn').hidden = !detail.can_edit;
      if ($('at-preview-banner')) $('at-preview-banner').hidden = !(detail.can_edit && vdata.version === 0);
      if ($('at-report-btn')) $('at-report-btn').hidden = !(state.user && !detail.is_system && !detail.can_edit);
      $('at-open-assign-btn').hidden = !(state.isTeacher && detail.current_version > 0);
      $('at-assign-panel').hidden = true;

      const nextUrl = new URLSearchParams({ atlas: atlasId, version: String(ver) });
      if (state.returnUrl) nextUrl.set('return', state.returnUrl);
      history.replaceState(null, '', `/atlases?${nextUrl.toString()}`);

      const chs = c.chapters || [];
      let idx = 0;
      if (chapterId) {
        const found = chs.findIndex((x) => x.id === chapterId);
        if (found >= 0) idx = found;
      }
      state.activeChapterIdx = idx;
      await ensureCatalogs();
      renderChapterList();
      renderLinkedAssignments();
      if (chs.length) await selectChapter(idx);
      else {
        $('at-chapter-body').textContent = 'В этом атласе пока нет глав.';
        $('at-chapter-footer').hidden = true;
      }
      status(`Открыт атлас «${c.title}» (${vdata.version === 0 ? 'черновик' : `v${vdata.version}`})`);
    } catch (e) { status(`Ошибка открытия атласа: ${e.message}`); }
  }

  function formatChapterTitle(idx, title) {
    const clean = String(title || '').trim();
    if (!clean) return `Глава ${idx + 1}`;
    return /^(?:глава\s*)?\d+\b/i.test(clean) ? clean : `${idx + 1}. ${clean}`;
  }

  function renderChapterList() {
    const vdata = state.currentVersionData;
    const chs = vdata?.content?.chapters || [];
    const nav = $('at-chapters-nav');
    nav.replaceChildren();
    let viewed = 0, done = 0;
    chs.forEach((ch, idx) => {
      const pr = vdata.progress?.[ch.id];
      if (pr?.viewed_at) viewed++;
      if (pr?.self_completed_at) done++;
      const btn = el('button', `at-ch-btn${idx === state.activeChapterIdx ? ' active' : ''}`);
      btn.type = 'button';
      if (idx === state.activeChapterIdx) btn.setAttribute('aria-current', 'step');
      btn.append(el('span', '', formatChapterTitle(idx, ch.title)));
      const pillTxt = pr?.self_completed_at ? '✓ Пройдено' : pr?.viewed_at ? '👁 Просмотрено' : '○ Не открыто';
      const assignMark = (vdata.assigned_chapters || []).includes(ch.id) ? ' · 📌 Назначено' : '';
      btn.append(el('span', `at-ch-pill${pr?.self_completed_at ? ' done' : ''}`, `${pillTxt}${assignMark}`));
      btn.onclick = () => selectChapter(idx);
      nav.append(btn);
    });
    $('at-progress-summary').textContent = `${done}/${chs.length} отм., ${viewed}/${chs.length} просм.`;
    if ($('at-progress-fill')) {
      $('at-progress-fill').style.width = chs.length ? `${Math.round((done / chs.length) * 100)}%` : '0%';
    }
  }

  function renderLinkedAssignments() {
    const list = state.currentVersionData?.linked_assignments || [];
    const box = $('at-linked-assignments');
    box.replaceChildren();
    box.hidden = !list.length;
    if (!list.length) return;
    box.append(el('strong', '', 'Связанные задания Education'));
    for (const a of list) {
      const sub = a.submission;
      const st = sub ? `Статус: ${sub.status}${sub.score != null ? ` · Балл: ${sub.score}` : ''}` : 'Не отправлено';
      const row = el('div', 'at-ch-pill', `${a.title} — ${st}`);
      box.append(row);
    }
    const link = el('a', 'ga-btn', 'Перейти в Education');
    link.href = '/education';
    box.append(link);
  }

  async function selectChapter(idx) {
    const vdata = state.currentVersionData;
    const chs = vdata?.content?.chapters || [];
    if (!chs[idx]) return;
    state.activeChapterIdx = idx;
    destroyCharts();
    renderChapterList();

    const ch = chs[idx];
    if (state.user && vdata.version > 0) {
      api(`/api/atlases/${encodeURIComponent(vdata.atlas_id)}/versions/${vdata.version}/chapters/${encodeURIComponent(ch.id)}/progress`, {
        method: 'PUT',
        body: JSON.stringify({ viewed: true }),
      }).then((res) => {
        vdata.progress[ch.id] = res.progress;
        renderChapterList();
        updateProgressFooter(ch);
      }).catch(() => {});
    }

    const body = $('at-chapter-body');
    body.replaceChildren();
    const hdr = el('header', 'at-chapter-header');
    hdr.append(el('h2', '', formatChapterTitle(idx, ch.title)));
    if (ch.goal) hdr.append(el('p', 'at-muted', `Учебная цель: ${ch.goal}`));
    if (ch.sources?.length) hdr.append(el('p', 'at-muted', `Источники: ${ch.sources.join('; ')}`));
    body.append(hdr);

    for (const blk of ch.blocks || []) {
      const card = el('section', 'at-block-card');
      card.append(el('span', 'at-badge', BLOCK_LABELS[blk.type] || blk.type));
      card.append(el('h3', '', blk.title));
      if (blk.body) card.append(el('p', 'at-block-text', blk.body));
      if (blk.instruction) card.append(el('p', 'at-block-text', blk.instruction));

      const metaBits = [];
      if (blk.region) metaBits.push(`Регион: ${REGION_NAMES[blk.region] || blk.region}`);
      if (blk.indicator) metaBits.push(`Показатель: ${blk.indicator}`);
      if (blk.oktmo) metaBits.push(`ОКТМО: ${blk.oktmo}`);
      if (blk.year) metaBits.push(`Год: ${blk.year}`);
      if (blk.layers?.length) metaBits.push(`Слои: ${blk.layers.join(', ')}`);
      if (blk.data_version) metaBits.push(`Версия данных: ${blk.data_version}`);
      if (blk.project_id) metaBits.push(`Проект №${blk.project_id}${blk.project_title ? ` (${blk.project_title})` : ''}`);
      if (metaBits.length) {
        const metaRow = el('div', 'at-block-meta');
        metaBits.forEach((m) => metaRow.append(el('span', 'at-badge', m)));
        card.append(metaRow);
      }

      if (blk.type === 'hydrology') {
        const reg = blk.region || 'rostov';
        const avail = state.hydroCatalog?.available && state.hydroCatalog?.regions?.[reg]?.available;
        const msg = avail
          ? `Локальный пилот HydroSHEDS v1 активен: ${state.hydroCatalog.regions[reg].basin_count} бассейнов, ${state.hydroCatalog.regions[reg].river_reach_count} участков.`
          : 'Ограничение: локальный ресурс HydroSHEDS v1 не установлен (лицензия WWF ограничивает публичное распространение). Используйте слой рек и водоёмов OpenStreetMap.';
        card.append(el('p', 'at-muted', msg));
      } else if (blk.type === 'remote_sensing') {
        const reg = blk.region || 'rostov';
        const avail = state.sentinelCatalog?.regions?.[reg]?.summer?.available;
        card.append(el('p', 'at-muted', avail
          ? 'Пилот Sentinel-2 L2A (20 м, 104,86 км²) доступен. Наблюдения не распространяются на весь регион.'
          : 'Пилотный архив Sentinel-2 не установлен на сервере; проверьте раздел «Источники и методология».'));
      } else if (blk.type === 'chart' && blk.indicator && blk.region) {
        const wrap = el('div', 'at-chart-box');
        const canvas = document.createElement('canvas');
        canvas.setAttribute('aria-label', blk.title || 'Статистическая диаграмма');
        wrap.append(canvas);
        card.append(wrap);
        lazyRenderChart(canvas, blk);
      } else if (blk.type === 'passport' && blk.oktmo && blk.region) {
        const kpiRow = el('div', 'at-kpi-row');
        kpiRow.append(el('span', 'at-muted', 'Загрузка сводки паспорта…'));
        card.append(kpiRow);
        lazyRenderPassport(kpiRow, blk);
      } else if (blk.type === 'quiz_questions' && blk.questions?.length) {
        blk.questions.forEach((q, qi) => {
          const qItem = el('div', 'at-quiz-q');
          qItem.append(el('strong', '', `Вопрос ${qi + 1}. `), document.createTextNode(q));
          card.append(qItem);
        });
        card.append(el('p', 'at-muted', 'Самопроверка усвоения материала (не является автоматической оценкой).'));
      }

      if (blk.note) card.append(el('p', 'at-muted', `Примечание: ${blk.note}`));
      const dl = moduleDeepLink(blk);
      if (dl) {
        const actRow = el('div', 'at-hero-actions');
        actRow.style.marginTop = '0.55rem';
        const a = el('a', 'ga-btn', dl.label);
        a.href = dl.href;
        actRow.append(a);
        card.append(actRow);
      }
      body.append(card);
    }

    $('at-chapter-footer').hidden = false;
    const prevBtn = $('at-prev-ch');
    const nextBtn = $('at-next-ch');
    prevBtn.disabled = idx === 0;
    nextBtn.disabled = idx >= chs.length - 1;
    prevBtn.title = idx > 0 ? `Предыдущая глава: ${chs[idx - 1].title}` : '';
    nextBtn.title = idx < chs.length - 1 ? `Следующая глава: ${chs[idx + 1].title}` : '';
    if ($('at-chapter-position')) {
      $('at-chapter-position').textContent = `Глава ${idx + 1} из ${chs.length}`;
    }
    updateProgressFooter(ch);
  }

  function updateProgressFooter(ch) {
    const vdata = state.currentVersionData;
    const pr = vdata?.progress?.[ch.id];
    const btn = $('at-self-complete-btn');
    btn.hidden = !(state.user && vdata?.version > 0);
    btn.textContent = pr?.self_completed_at ? '✓ Пройдено (снять отметку)' : '✓ Отметить главу пройденной';
    $('at-chapter-progress-note').textContent = pr?.self_completed_at
      ? 'Глава отмечена вами как пройденная (отдельно от факта просмотра).'
      : pr?.viewed_at ? 'Просмотр зафиксирован.' : '';
  }

  async function lazyRenderChart(canvas, blk) {
    try {
      const data = await api(`/api/timeline/series?region=${encodeURIComponent(blk.region)}&indicator=${encodeURIComponent(blk.indicator)}`);
      const years = data.years || [];
      const row = (blk.oktmo && data.series?.[blk.oktmo]) || Object.values(data.series || {})[0];
      if (!row || !years.length || typeof Chart === 'undefined') return;
      const pts = years.map((y) => ({ x: y, y: row[String(y)] ?? null }));
      const dsLabel = `${blk.title} (${data.meta?.unit || ''})`;
      const chrt = new Chart(canvas, {
        type: 'line',
        data: { datasets: [{ label: dsLabel, data: pts, borderColor: '#2563EB', backgroundColor: '#2563EB22', spanGaps: false }] },
        options: { responsive: true, maintainAspectRatio: false, scales: { x: { type: 'linear', ticks: { precision: 0 } } } },
      });
      state.charts.push(chrt);
      if (window.GeoAtlasA11y && typeof window.GeoAtlasA11y.attachChartDataTable === 'function') {
        window.GeoAtlasA11y.attachChartDataTable(canvas, blk.title, years.map(String), [{ label: dsLabel, data: pts.map((p) => p.y) }]);
      }
    } catch (_) {}
  }

  async function lazyRenderPassport(container, blk) {
    try {
      const p = await api(`/api/passports/${encodeURIComponent(blk.region)}/${encodeURIComponent(blk.oktmo)}/profile`);
      container.replaceChildren();
      const mapInd = {};
      (p.indicators || []).forEach((i) => { mapInd[i.key] = i; });
      const kpis = [
        ['Территория', p.feature?.name || blk.oktmo],
        ['Площадь', `${fmtNum(p.feature?.area_km2)} км²`],
        ['Население', mapInd.population_avg?.latest_value != null ? `${fmtNum(mapInd.population_avg.latest_value, 0)} (${mapInd.population_avg.latest_year})` : 'Нет данных'],
        ['Плотность', mapInd.population_density?.latest_value != null ? `${fmtNum(mapInd.population_density.latest_value, 1)} чел/км²` : 'Нет данных'],
      ];
      for (const [lbl, val] of kpis) {
        const box = el('div', 'at-kpi');
        box.append(el('div', 'at-kpi-lbl', lbl), el('div', 'at-kpi-val', val));
        container.append(box);
      }
    } catch (_) { container.textContent = 'Сводка паспорта недоступна.'; }
  }

  function exportAtlasPdf() {
    const vdata = state.currentVersionData;
    if (!vdata) return;
    const c = vdata.content;
    const book = $('at-print-book');
    book.replaceChildren();

    const cover = el('div', 'at-print-cover');
    cover.append(
      el('p', 'at-eyebrow', 'GeoAtlas Edu · ИНоЗ ЮФУ · Статическое учебное пособие'),
      el('h1', '', c.title),
      el('p', '', `Дисциплина: ${c.discipline}`),
      el('p', '', `Регион: ${REGION_NAMES[c.region] || c.region}`),
      el('p', '', `Автор: ${vdata.author_name} · Версия: v${vdata.version} · Дата формирования: ${new Date().toLocaleDateString('ru-RU')}`),
      c.description ? el('p', '', c.description) : '',
      c.goals ? el('p', '', `Учебные цели: ${c.goals}`) : '',
      el('p', 'at-muted', 'Ограничение: данный PDF является статическим учебным пособием и не заменяет интерактивную веб-ГИС GeoAtlas. Ссылки внутри глав ведут к соответствующим интерактивным модулям. Наблюдения Sentinel-2 ограничены пилотными участками по 104,86 км², а HydroSHEDS v1 зависит от локальной лицензионной установки.')
    );
    book.append(cover);

    const toc = el('div', 'at-print-toc');
    toc.append(el('h2', '', 'Оглавление'));
    const ul = el('ul');
    ul.style.listStyle = 'none';
    ul.style.paddingLeft = '0';
    (c.chapters || []).forEach((ch) => ul.append(el('li', '', ch.title)));
    toc.append(ul);
    book.append(toc);

    (c.chapters || []).forEach((ch) => {
      const sec = el('section', 'at-print-chapter');
      sec.append(el('h2', '', ch.title));
      if (ch.goal) sec.append(el('p', '', `Цель главы: ${ch.goal}`));
      (ch.blocks || []).forEach((blk) => {
        const pb = el('div', 'at-print-block');
        pb.append(el('strong', '', `[${BLOCK_LABELS[blk.type] || blk.type}] ${blk.title}`));
        if (blk.body) pb.append(el('p', 'at-block-text', blk.body));
        if (blk.instruction) pb.append(el('p', 'at-block-text', blk.instruction));
        if (blk.questions?.length) blk.questions.forEach((q, qi) => pb.append(el('p', '', `${qi + 1}. ${q}`)));
        const dl = moduleDeepLink(blk);
        if (dl) pb.append(el('p', 'at-muted', `Интерактивный ресурс: ${location.origin}${dl.href}`));
        if (blk.note) pb.append(el('p', 'at-muted', blk.note));
        sec.append(pb);
      });
      if (ch.sources?.length) sec.append(el('p', 'at-muted', `Источники главы: ${ch.sources.join('; ')}`));
      book.append(sec);
    });
    window.print();
  }

  async function openAssignPanel() {
    const panel = $('at-assign-panel');
    panel.hidden = !panel.hidden;
    if (panel.hidden) return;
    try {
      const [grps, prog] = await Promise.all([
        api('/api/education/groups'),
        api(`/api/atlases/${encodeURIComponent(state.currentDetail.id)}/progress`),
      ]);
      state.groups = grps.groups || [];
      const gSel = $('at-assign-group');
      gSel.replaceChildren();
      for (const g of state.groups) gSel.add(new Option(`${g.name} (${g.discipline})`, g.id));
      const cSel = $('at-assign-chapters');
      cSel.replaceChildren();
      for (const ch of state.currentVersionData?.content?.chapters || []) cSel.add(new Option(ch.title, ch.id));
      await loadGroupTasksForAssign();
      renderGroupProgressTable(prog.groups || []);
      panel.scrollIntoView({ behavior: 'smooth', block: 'start' });
    } catch (e) { status(e.message); }
  }

  async function loadGroupTasksForAssign() {
    const gid = $('at-assign-group').value;
    const tSel = $('at-assign-tasks');
    tSel.replaceChildren();
    if (!gid) return;
    try {
      const data = await api(`/api/education/assignments?group_id=${encodeURIComponent(gid)}`);
      for (const a of data.assignments || []) tSel.add(new Option(a.specification?.title || a.id, a.id));
    } catch (_) {}
  }

  function renderGroupProgressTable(groups) {
    const wrap = $('at-group-progress-wrap');
    wrap.replaceChildren();
    if (!groups.length) {
      wrap.append(el('p', 'at-muted', 'Атлас ещё не назначен учебным группам.'));
      return;
    }
    for (const grp of groups) {
      wrap.append(el('p', '', `${grp.group_name} (версия v${grp.atlas_version})`));
      const tbl = el('table', 'at-table');
      const thead = el('thead');
      thead.innerHTML = '<tr><th>Студент</th><th>Просмотрено глав</th><th>Отмечено пройденными</th><th>Связанные задания</th></tr>';
      const tbody = el('tbody');
      for (const st of grp.students || []) {
        const tr = el('tr');
        const asgText = (st.assignments || []).map((a) => a.submission ? `${a.submission.status}${a.submission.score != null ? ` (${a.submission.score})` : ''}` : 'не сдано').join(', ') || '—';
        tr.append(
          el('td', '', st.full_name),
          el('td', '', `${st.viewed_chapters} / ${st.total_chapters}`),
          el('td', '', `${st.self_completed_chapters} / ${st.total_chapters}`),
          el('td', '', asgText),
        );
        tbody.append(tr);
      }
      tbl.append(thead, tbody);
      wrap.append(tbl);
    }
  }

  function updateBuilderVersionInfo() {
    const elInfo = $('at-b-version-info');
    if (!elInfo) return;
    const verTxt = state.draftPublishedVersion > 0
      ? `Опубликована версия v${state.draftPublishedVersion}`
      : 'Ещё не опубликован';
    elInfo.textContent = `${verTxt} · Черновик rev ${state.draftRev}. Публикация создаёт новую версию без изменения существующих версий и прогресса.`;
  }

  // ===== КОНСТРУКТОР АТЛАСОВ =====
  async function openBuilder(atlasId = null) {
    if (!state.isTeacher) return status('Доступно только преподавателю.');
    destroyCharts();
    status('Загрузка конструктора...');
    try {
      state.labProjects = (await api('/api/laboratory/projects').catch(() => ({ projects: [] }))).projects || [];
      if (atlasId) {
        const d = (await api(`/api/atlases/${encodeURIComponent(atlasId)}`)).atlas;
        state.draftId = d.id;
        state.draftRev = d.draft_rev;
        state.draftPublishedVersion = d.current_version || 0;
        state.draft = d.draft || { title: d.title, discipline: d.discipline, region: d.region, category: d.category, description: d.description, goals: d.goals, chapters: [] };
      } else {
        state.draftId = null;
        state.draftRev = 1;
        state.draftPublishedVersion = 0;
        state.draft = {
          title: 'Новый учебный атлас', discipline: 'География', region: 'rostov', category: 'custom',
          description: '', goals: '',
          chapters: [{ id: `ch_${Date.now()}`, title: 'Глава 1. Введение', goal: '', sources: [], blocks: [{ id: `b_${Date.now()}`, type: 'text', title: 'Вводный текст', body: '' }] }],
        };
      }
      state.builderChapterIdx = 0;
      $('at-b-title').value = state.draft.title || '';
      $('at-b-discipline').value = state.draft.discipline || '';
      $('at-b-region').value = state.draft.region || 'rostov';
      $('at-b-category').value = state.draft.category || 'regional';
      $('at-b-desc').value = state.draft.description || '';
      $('at-b-goals').value = state.draft.goals || '';
      updateBuilderVersionInfo();
      renderBuilderChapters();
      renderBuilderChapterEditor();
      showView('builder');
      status(state.draftId ? `Редактирование черновика (rev ${state.draftRev})` : 'Создание нового черновика атласа');
    } catch (e) { status(e.message); }
  }

  function syncDraftMeta() {
    state.draft.title = $('at-b-title').value;
    state.draft.discipline = $('at-b-discipline').value;
    state.draft.region = $('at-b-region').value;
    state.draft.category = $('at-b-category').value;
    state.draft.description = $('at-b-desc').value;
    state.draft.goals = $('at-b-goals').value;
  }

  function labeledField(labelText, control) {
    const lbl = el('label', '', labelText);
    lbl.append(control);
    return lbl;
  }

  function renderBuilderChapters() {
    const list = $('at-b-chapters');
    list.replaceChildren();
    const chs = state.draft?.chapters || [];
    chs.forEach((ch, idx) => {
      const row = el('div', `at-b-row${idx === state.builderChapterIdx ? ' active' : ''}`);
      const lbl = el('button', 'at-ch-btn', formatChapterTitle(idx, ch.title));
      lbl.type = 'button';
      lbl.style.flex = '1';
      lbl.style.border = '0';
      lbl.style.background = 'transparent';
      lbl.onclick = () => { state.builderChapterIdx = idx; renderBuilderChapters(); renderBuilderChapterEditor(); };
      const btns = el('div', 'at-b-mini-btns');
      const up = el('button', '', '↑'); up.type = 'button'; up.disabled = idx === 0; up.setAttribute('aria-label', `Переместить главу «${ch.title}» вверх`);
      up.onclick = () => { [chs[idx - 1], chs[idx]] = [chs[idx], chs[idx - 1]]; state.builderChapterIdx = idx - 1; renderBuilderChapters(); };
      const dn = el('button', '', '↓'); dn.type = 'button'; dn.disabled = idx >= chs.length - 1; dn.setAttribute('aria-label', `Переместить главу «${ch.title}» вниз`);
      dn.onclick = () => { [chs[idx + 1], chs[idx]] = [chs[idx], chs[idx + 1]]; state.builderChapterIdx = idx + 1; renderBuilderChapters(); };
      const del = el('button', '', '✕'); del.type = 'button'; del.setAttribute('aria-label', `Удалить главу «${ch.title}»`);
      del.onclick = () => { chs.splice(idx, 1); state.builderChapterIdx = Math.max(0, state.builderChapterIdx - 1); renderBuilderChapters(); renderBuilderChapterEditor(); };
      btns.append(up, dn, del);
      row.append(lbl, btns);
      list.append(row);
    });
  }

  function renderBuilderChapterEditor() {
    const ed = $('at-b-ch-editor');
    ed.replaceChildren();
    const ch = state.draft?.chapters?.[state.builderChapterIdx];
    if (!ch) { ed.textContent = 'Добавьте главу слева.'; return; }

    const form = el('div', 'at-block-form');
    const tIn = el('input'); tIn.value = ch.title || ''; tIn.placeholder = 'Название главы';
    tIn.oninput = () => { ch.title = tIn.value; renderBuilderChapters(); };
    const gIn = el('input'); gIn.value = ch.goal || ''; gIn.placeholder = 'Учебная цель главы';
    gIn.oninput = () => { ch.goal = gIn.value; };
    const sIn = el('input'); sIn.value = (ch.sources || []).join('; '); sIn.placeholder = 'Источники через ;';
    sIn.oninput = () => { ch.sources = sIn.value.split(';').map((x) => x.trim()).filter(Boolean); };
    form.append(
      el('strong', '', 'Параметры главы'),
      labeledField('Название главы', tIn),
      labeledField('Учебная цель', gIn),
      labeledField('Источники (через ;)', sIn),
    );
    ed.append(form);

    const addBar = el('div', 'at-hero-actions');
    const typeSel = el('select');
    typeSel.setAttribute('aria-label', 'Тип нового блока');
    Object.entries(BLOCK_LABELS).forEach(([k, v]) => typeSel.add(new Option(v, k)));
    const addBtn = el('button', 'ga-btn', '+ Добавить блок'); addBtn.type = 'button';
    addBtn.onclick = () => {
      ch.blocks = ch.blocks || [];
      ch.blocks.push({ id: `blk_${Date.now()}_${ch.blocks.length}`, type: typeSel.value, title: BLOCK_LABELS[typeSel.value], region: state.draft.region === 'both' ? 'rostov' : state.draft.region });
      renderBuilderChapterEditor();
    };
    addBar.append(typeSel, addBtn);
    ed.append(addBar);

    (ch.blocks || []).forEach((blk, bidx) => {
      const bf = el('div', 'at-block-form');
      const hdr = el('div', 'at-sidebar-hdr');
      hdr.append(el('strong', '', `${bidx + 1}. ${BLOCK_LABELS[blk.type] || blk.type}`));
      const mb = el('div', 'at-b-mini-btns');
      const u = el('button', '', '↑'); u.type = 'button'; u.disabled = bidx === 0; u.setAttribute('aria-label', 'Переместить блок вверх');
      u.onclick = () => { [ch.blocks[bidx - 1], ch.blocks[bidx]] = [ch.blocks[bidx], ch.blocks[bidx - 1]]; renderBuilderChapterEditor(); };
      const d = el('button', '', '↓'); d.type = 'button'; d.disabled = bidx >= ch.blocks.length - 1; d.setAttribute('aria-label', 'Переместить блок вниз');
      d.onclick = () => { [ch.blocks[bidx + 1], ch.blocks[bidx]] = [ch.blocks[bidx], ch.blocks[bidx + 1]]; renderBuilderChapterEditor(); };
      const rm = el('button', '', '✕'); rm.type = 'button'; rm.setAttribute('aria-label', 'Удалить блок');
      rm.onclick = () => { ch.blocks.splice(bidx, 1); renderBuilderChapterEditor(); };
      mb.append(u, d, rm);
      hdr.append(mb);
      bf.append(hdr);

      const bt = el('input'); bt.value = blk.title || ''; bt.placeholder = 'Заголовок блока';
      bt.oninput = () => { blk.title = bt.value; };
      bf.append(labeledField('Заголовок блока', bt));

      if (['text', 'geo_description'].includes(blk.type)) {
        const ta = el('textarea'); ta.rows = 3; ta.value = blk.body || ''; ta.placeholder = 'Учебный текст';
        ta.oninput = () => { blk.body = ta.value; };
        bf.append(labeledField('Учебный текст', ta));
      } else if (blk.type === 'quiz_questions') {
        const ta = el('textarea'); ta.rows = 3; ta.value = (blk.questions || []).join('\n'); ta.placeholder = 'Каждый вопрос с новой строки';
        ta.oninput = () => { blk.questions = ta.value.split('\n').map((x) => x.trim()).filter(Boolean); };
        bf.append(labeledField('Вопросы (каждый с новой строки)', ta));
      } else if (blk.type === 'assignment') {
        const ta = el('textarea'); ta.rows = 2; ta.value = blk.instruction || ''; ta.placeholder = 'Инструкция к заданию';
        ta.oninput = () => { blk.instruction = ta.value; };
        bf.append(labeledField('Инструкция к заданию', ta));
      } else {
        const rs = el('select');
        [['rostov', 'Ростовская обл.'], ['krasnodar', 'Краснодарский край']].forEach(([v, l]) => rs.add(new Option(l, v)));
        rs.value = blk.region || 'rostov';
        rs.onchange = () => { blk.region = rs.value; };
        bf.append(labeledField('Регион', rs));
        if (['passport', 'chart'].includes(blk.type)) {
          const ok = el('input'); ok.value = blk.oktmo || ''; ok.placeholder = 'Код ОКТМО (например 60701000)';
          ok.oninput = () => { blk.oktmo = ok.value.trim(); };
          bf.append(labeledField('Код ОКТМО', ok));
        }
        if (['chart', 'time_atlas', 'map_studio'].includes(blk.type)) {
          const ind = el('input'); ind.value = blk.indicator || ''; ind.placeholder = 'Показатель (напр. population_avg)';
          ind.oninput = () => { blk.indicator = ind.value.trim(); };
          bf.append(labeledField('Показатель', ind));
        }
        if (state.labProjects.length) {
          const ps = el('select');
          ps.add(new Option('— Привязать личный проект лаборатории —', ''));
          state.labProjects.forEach((p) => ps.add(new Option(`#${p.id} ${p.title} (${p.region})`, String(p.id))));
          if (blk.project_id) ps.value = String(blk.project_id);
          ps.onchange = () => { blk.project_id = ps.value ? Number(ps.value) : null; };
          bf.append(labeledField('Проект лаборатории', ps));
        }
      }
      const nt = el('input'); nt.value = blk.note || ''; nt.placeholder = 'Методическое примечание / ограничение';
      nt.oninput = () => { blk.note = nt.value; };
      bf.append(labeledField('Методическое примечание', nt));
      ed.append(bf);
    });
  }

  async function saveDraft() {
    syncDraftMeta();
    const body = { ...state.draft, expected_rev: state.draftRev };
    if (state.draftId) {
      const res = await api(`/api/atlases/${encodeURIComponent(state.draftId)}`, { method: 'PUT', body: JSON.stringify(body) });
      state.draftRev = res.atlas.draft_rev;
      updateBuilderVersionInfo();
      status(`Черновик сохранён (rev ${state.draftRev}).`);
    } else {
      const res = await api('/api/atlases', { method: 'POST', body: JSON.stringify(body) });
      state.draftId = res.atlas.id;
      state.draftRev = res.atlas.draft_rev;
      state.draftPublishedVersion = res.atlas.current_version || 0;
      updateBuilderVersionInfo();
      status(`Создан новый атлас «${res.atlas.title}».`);
    }
  }

  async function publishFromBuilder() {
    await saveDraft();
    const res = await api(`/api/atlases/${encodeURIComponent(state.draftId)}/publish`, {
      method: 'POST', body: JSON.stringify({ visibility: $('at-b-pub-vis').value }),
    });
    state.draftPublishedVersion = res.atlas.version;
    updateBuilderVersionInfo();
    status(`Опубликована версия v${res.atlas.version}`);
    return res.atlas;
  }

  async function init() {
    const params = new URLSearchParams(location.search);
    const ret = params.get('return');
    if (ret && ret.startsWith('/') && !ret.startsWith('//')) {
      state.returnUrl = ret;
      if ($('at-return-link')) {
        $('at-return-link').href = ret;
        $('at-return-link').hidden = false;
      }
    }

    try {
      const me = await api('/api/auth/me').catch(() => ({ user: null }));
      state.user = me.user || null;
      state.isTeacher = !!(state.user && ['teacher', 'dean', 'admin'].includes(state.user.role));
      $('at-new-btn').hidden = !state.isTeacher;
      $('at-scope').querySelector('option[value="mine"]').hidden = !state.isTeacher;
      $('at-scope').querySelector('option[value="assigned"]').hidden = !state.user;
    } catch (_) {}

    ['at-q', 'at-region', 'at-category', 'at-discipline', 'at-scope'].forEach((id) => {
      $(id).addEventListener(id === 'at-q' || id === 'at-discipline' ? 'input' : 'change', loadLibrary);
    });
    $('at-reset-filters')?.addEventListener('click', resetFilters);
    $('at-new-btn').onclick = () => openBuilder(null);
    $('at-back-lib').onclick = () => {
      destroyCharts();
      showView('library');
      history.replaceState(null, '', state.returnUrl ? `/atlases?return=${encodeURIComponent(state.returnUrl)}` : '/atlases');
      loadLibrary();
    };
    $('at-b-back').onclick = () => { showView('library'); loadLibrary(); };
    $('at-ver-select').onchange = () => openReader(state.currentDetail.id, Number($('at-ver-select').value));
    $('at-pdf-btn').onclick = exportAtlasPdf;
    if ($('at-report-btn')) $('at-report-btn').onclick = async () => {
      if (!state.currentDetail) return;
      const reason = window.prompt('Укажите причину обращения по атласу (кратко):');
      if (!reason || !reason.trim()) return;
      try {
        await api('/api/legal/reports', { method: 'POST', body: JSON.stringify({ target_type: 'atlas', target_id: state.currentDetail.id, reason: reason.trim() }) });
        status('Обращение зарегистрировано для проверки администратором.');
      } catch (err) { status(err.message); }
    };
    $('at-edit-atlas-btn').onclick = () => openBuilder(state.currentDetail.id);
    $('at-preview-to-builder')?.addEventListener('click', () => openBuilder(state.currentDetail.id));
    $('at-preview-publish')?.addEventListener('click', async () => {
      if (!state.currentDetail) return;
      try {
        const res = await api(`/api/atlases/${encodeURIComponent(state.currentDetail.id)}/publish`, {
          method: 'POST', body: JSON.stringify({ visibility: $('at-b-pub-vis')?.value || 'published' }),
        });
        status(`Опубликована версия v${res.atlas.version}`);
        await openReader(state.currentDetail.id, res.atlas.version);
      } catch (e) { status(e.message); }
    });
    $('at-open-assign-btn').onclick = openAssignPanel;
    $('at-close-assign-btn').onclick = () => { $('at-assign-panel').hidden = true; };
    $('at-assign-group').onchange = loadGroupTasksForAssign;
    $('at-assign-form').onsubmit = async (e) => {
      e.preventDefault();
      try {
        const chapters = Array.from($('at-assign-chapters').selectedOptions).map((o) => o.value);
        const tasks = Array.from($('at-assign-tasks').selectedOptions).map((o) => o.value);
        const dueStr = $('at-assign-due').value;
        const due_at = dueStr ? Math.floor(new Date(dueStr).getTime() / 1000) : null;
        await api(`/api/atlases/${encodeURIComponent(state.currentDetail.id)}/assign`, {
          method: 'POST',
          body: JSON.stringify({
            group_id: $('at-assign-group').value,
            atlas_version: Number($('at-ver-select').value) || state.currentDetail.current_version,
            chapter_ids: chapters, linked_assignment_ids: tasks, due_at,
          }),
        });
        status('Атлас назначен группе.');
        const prog = await api(`/api/atlases/${encodeURIComponent(state.currentDetail.id)}/progress`);
        renderGroupProgressTable(prog.groups || []);
      } catch (err) { status(err.message); }
    };
    $('at-prev-ch').onclick = () => selectChapter(state.activeChapterIdx - 1);
    $('at-next-ch').onclick = () => selectChapter(state.activeChapterIdx + 1);
    $('at-self-complete-btn').onclick = async () => {
      const vdata = state.currentVersionData;
      const ch = vdata?.content?.chapters?.[state.activeChapterIdx];
      if (!ch || !vdata.version) return;
      const doneNow = !!vdata.progress?.[ch.id]?.self_completed_at;
      try {
        const res = await api(`/api/atlases/${encodeURIComponent(vdata.atlas_id)}/versions/${vdata.version}/chapters/${encodeURIComponent(ch.id)}/progress`, {
          method: 'PUT', body: JSON.stringify({ viewed: true, self_completed: !doneNow }),
        });
        vdata.progress[ch.id] = res.progress;
        renderChapterList();
        updateProgressFooter(ch);
      } catch (err) { status(err.message); }
    };

    $('at-b-add-ch').onclick = () => {
      state.draft.chapters.push({ id: `ch_${Date.now()}`, title: `Глава ${state.draft.chapters.length + 1}`, goal: '', sources: [], blocks: [] });
      state.builderChapterIdx = state.draft.chapters.length - 1;
      renderBuilderChapters(); renderBuilderChapterEditor();
    };
    $('at-b-save').onclick = async () => { try { await saveDraft(); } catch (e) { status(e.message); } };
    $('at-b-publish').onclick = async () => { try { await publishFromBuilder(); } catch (e) { status(e.message); } };
    $('at-b-preview').onclick = async () => {
      try { await saveDraft(); openReader(state.draftId, 0); } catch (e) { status(e.message); }
    };
    $('at-b-archive').onclick = async () => {
      if (!state.draftId) return;
      try {
        await api(`/api/atlases/${encodeURIComponent(state.draftId)}/archive`, { method: 'POST', body: JSON.stringify({ archived: true }) });
        status('Атлас отправлен в архив.');
        showView('library'); loadLibrary();
      } catch (e) { status(e.message); }
    };

    const aid = params.get('atlas');
    const ver = params.get('version');
    window.addEventListener('pagehide', () => destroyCharts(), { once: true });
    await loadLibrary();
    if (aid) openReader(aid, ver != null ? Number(ver) : null);
  }

  document.addEventListener('DOMContentLoaded', init);
})();
