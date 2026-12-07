/* GeoAtlas 3.1.2 — Shared Unified Map Workspace Controller & Engine Adapters */
(function () {
    'use strict';

    const STATE_PREFIX = 'geoatlas_ws_v1:';
    const ALLOWED_STATE_KEYS = new Set([
        'region', 'center', 'zoom', 'pitch', 'bearing', 'basemap',
        'layers', 'selectedId', 'panels', 'view', 'indicator', 'year', 'tab',
        'mode', 'oktmo', 'terrainStyle', 'yearIdx',
    ]);
    const LAYER_GROUP_ORDER = [
        ['admin', 'Административные границы'],
        ['settlements', 'Населённые пункты'],
        ['hydro_osm', 'Реки и водоёмы'],
        ['terrain', 'Рельеф'],
        ['landcover', 'Земной покров'],
        ['statistics', 'Статистика'],
        ['satellite', 'Спутниковые наблюдения'],
        ['hydrology', 'Гидрология'],
    ];

    function normalizeQuery(text) {
        return String(text || '')
            .trim()
            .toLowerCase()
            .replace(/ё/g, 'е')
            .replace(/\s+/g, ' ');
    }

    function pickSafePatch(patch) {
        const clean = {};
        if (!patch || typeof patch !== 'object') return clean;
        Object.keys(patch).forEach((k) => {
            if (ALLOWED_STATE_KEYS.has(k) && patch[k] !== undefined) {
                clean[k] = patch[k];
            }
        });
        return clean;
    }

    const state = {
        load(moduleId, defaults, urlOverrides) {
            let stored = {};
            try {
                const raw = localStorage.getItem(STATE_PREFIX + moduleId);
                if (raw) stored = pickSafePatch(JSON.parse(raw));
            } catch (_) {}
            return { ...(defaults || {}), ...stored, ...pickSafePatch(urlOverrides) };
        },
        save(moduleId, patch) {
            try {
                const prev = this.load(moduleId, {}, {});
                const merged = { ...prev, ...pickSafePatch(patch) };
                localStorage.setItem(STATE_PREFIX + moduleId, JSON.stringify(merged));
            } catch (_) {}
        },
        reset(moduleId) {
            try { localStorage.removeItem(STATE_PREFIX + moduleId); } catch (_) {}
        },
    };

    function adaptMap(map) {
        if (!map) return { resize() {}, focus() {}, resetExtent() {} };
        const isLeaflet = typeof map.invalidateSize === 'function';
        return {
            isLeaflet,
            resize() {
                if (isLeaflet) map.invalidateSize();
                else if (typeof map.resize === 'function') map.resize();
            },
            focus(item, zoomFallback) {
                if (!item) return;
                if (Array.isArray(item.bbox) && item.bbox.length === 4) {
                    const [w, s, e, n] = item.bbox;
                    if (isLeaflet) {
                        map.fitBounds([[s, w], [n, e]], { padding: [24, 24], maxZoom: 12 });
                    } else if (typeof map.fitBounds === 'function') {
                        map.fitBounds([[w, s], [e, n]], { padding: 36, maxZoom: 12, duration: 450 });
                    }
                    return;
                }
                if (item.lat != null && item.lon != null) {
                    const z = zoomFallback || (item.type === 'settlement' ? 11 : 10);
                    if (isLeaflet) map.flyTo([item.lat, item.lon], z, { duration: 0.45 });
                    else if (typeof map.flyTo === 'function') map.flyTo({ center: [item.lon, item.lat], zoom: z, duration: 450 });
                }
            },
            resetExtent(bounds) {
                if (!bounds) return;
                if (isLeaflet) map.fitBounds(bounds, { padding: [20, 20] });
                else if (typeof map.fitBounds === 'function') map.fitBounds(bounds, { padding: 30, duration: 400 });
            },
        };
    }

    function mountSearch(container, options = {}) {
        if (!container) return null;
        container.replaceChildren();
        container.classList.add('ga-ws-search');

        const wrap = document.createElement('div');
        wrap.className = 'ga-ws-search-wrap';
        const input = document.createElement('input');
        input.type = 'search';
        input.className = 'ga-ws-search-input';
        input.placeholder = options.placeholder || 'Поиск МО, города, объекта…';
        input.setAttribute('aria-label', options.ariaLabel || 'Поиск географических объектов');
        input.setAttribute('role', 'combobox');
        input.setAttribute('aria-autocomplete', 'list');
        input.setAttribute('aria-expanded', 'false');

        const clearBtn = document.createElement('button');
        clearBtn.type = 'button';
        clearBtn.className = 'ga-ws-search-clear';
        clearBtn.textContent = '×';
        clearBtn.setAttribute('aria-label', 'Очистить поиск');
        clearBtn.hidden = true;

        const list = document.createElement('ul');
        list.className = 'ga-ws-search-list';
        list.setAttribute('role', 'listbox');
        list.hidden = true;

        wrap.append(input, clearBtn);
        container.append(wrap, list);

        let items = [];
        let activeIdx = -1;
        let timer = null;
        let abortCtrl = null;

        function closeList() {
            list.hidden = true;
            input.setAttribute('aria-expanded', 'false');
            activeIdx = -1;
        }

        function renderResults(results) {
            items = results || [];
            activeIdx = -1;
            list.replaceChildren();
            if (!items.length) {
                if (input.value.trim()) {
                    const empty = document.createElement('li');
                    empty.className = 'ga-ws-search-sub';
                    empty.style.padding = '8px 10px';
                    empty.textContent = 'Ничего не найдено';
                    list.appendChild(empty);
                    list.hidden = false;
                    input.setAttribute('aria-expanded', 'true');
                } else {
                    closeList();
                }
                return;
            }
            items.forEach((it, idx) => {
                const li = document.createElement('li');
                li.setAttribute('role', 'option');
                const btn = document.createElement('button');
                btn.type = 'button';
                btn.className = 'ga-ws-search-item';
                const title = document.createElement('strong');
                title.textContent = it.name || 'Объект';
                const sub = document.createElement('span');
                sub.className = 'ga-ws-search-sub';
                sub.textContent = it.type_label || it.region_title || '';
                btn.append(title, sub);
                btn.addEventListener('click', () => {
                    input.value = it.name || '';
                    clearBtn.hidden = !input.value;
                    closeList();
                    if (typeof options.onSelect === 'function') options.onSelect(it);
                });
                btn.addEventListener('mouseenter', () => { activeIdx = idx; });
                li.appendChild(btn);
                list.appendChild(li);
            });
            list.hidden = false;
            input.setAttribute('aria-expanded', 'true');
        }

        async function runQuery(rawQuery) {
            const q = String(rawQuery || '').trim();
            if (typeof options.localItems === 'function') {
                const nq = normalizeQuery(q);
                const source = options.localItems() || [];
                const filtered = nq
                    ? source.filter((it) => normalizeQuery(`${it.name || ''} ${it.id || ''} ${it.oktmo || ''}`).includes(nq))
                    : source.slice(0, 10);
                renderResults(filtered.slice(0, 12));
                return;
            }
            if (abortCtrl) abortCtrl.abort();
            abortCtrl = new AbortController();
            const region = typeof options.getRegion === 'function' ? options.getRegion() : (options.region || 'rostov');
            try {
                const url = `/api/map-workspace/search?region=${encodeURIComponent(region)}&q=${encodeURIComponent(q)}&limit=12`;
                const res = await fetch(url, { credentials: 'same-origin', signal: abortCtrl.signal });
                if (!res.ok) return;
                const data = await res.json();
                renderResults(data.results || []);
            } catch (err) {
                if (err && err.name !== 'AbortError') closeList();
            }
        }

        input.addEventListener('input', () => {
            clearBtn.hidden = !input.value;
            clearTimeout(timer);
            timer = setTimeout(() => runQuery(input.value), 160);
        });
        input.addEventListener('focus', () => {
            if (!items.length && !input.value.trim()) runQuery('');
            else if (items.length) {
                list.hidden = false;
                input.setAttribute('aria-expanded', 'true');
            }
        });
        input.addEventListener('keydown', (e) => {
            const buttons = list.querySelectorAll('.ga-ws-search-item');
            if (e.key === 'ArrowDown' && buttons.length) {
                e.preventDefault();
                activeIdx = (activeIdx + 1) % buttons.length;
                buttons.forEach((b, i) => b.classList.toggle('active', i === activeIdx));
                buttons[activeIdx].scrollIntoView({ block: 'nearest' });
            } else if (e.key === 'ArrowUp' && buttons.length) {
                e.preventDefault();
                activeIdx = (activeIdx - 1 + buttons.length) % buttons.length;
                buttons.forEach((b, i) => b.classList.toggle('active', i === activeIdx));
                buttons[activeIdx].scrollIntoView({ block: 'nearest' });
            } else if (e.key === 'Enter' && items.length) {
                e.preventDefault();
                const chosen = items[activeIdx >= 0 ? activeIdx : 0];
                if (chosen) {
                    input.value = chosen.name || '';
                    clearBtn.hidden = !input.value;
                    closeList();
                    if (typeof options.onSelect === 'function') options.onSelect(chosen);
                }
            } else if (e.key === 'Escape') {
                closeList();
            }
        });
        clearBtn.addEventListener('click', () => {
            input.value = '';
            clearBtn.hidden = true;
            closeList();
            input.focus();
            if (typeof options.onClear === 'function') options.onClear();
        });
        document.addEventListener('click', (e) => {
            if (!container.contains(e.target)) closeList();
        });
        return { input, clear: () => clearBtn.click(), refresh: () => runQuery(input.value) };
    }

    function showObjectCard(container, item, options = {}) {
        if (!container) return;
        if (!item) {
            container.hidden = true;
            container.replaceChildren();
            return;
        }
        container.classList.add('ga-ws-card');
        container.hidden = false;
        container.replaceChildren();

        const head = document.createElement('div');
        head.className = 'ga-ws-card-head';
        const left = document.createElement('div');
        const badge = document.createElement('span');
        badge.className = 'ga-ws-card-badge';
        badge.textContent = item.type_label || 'Географический объект';
        const title = document.createElement('h3');
        title.className = 'ga-ws-card-title';
        title.textContent = item.name || 'Объект';
        const sub = document.createElement('div');
        sub.className = 'ga-ws-search-sub';
        sub.textContent = item.region_title || '';
        left.append(badge, title, sub);

        const closeBtn = document.createElement('button');
        closeBtn.type = 'button';
        closeBtn.className = 'ga-ws-card-close';
        closeBtn.textContent = '✕';
        closeBtn.setAttribute('aria-label', 'Закрыть карточку объекта');
        closeBtn.addEventListener('click', () => {
            container.hidden = true;
            if (typeof options.onClose === 'function') options.onClose();
        });
        head.append(left, closeBtn);
        container.appendChild(head);

        const m = item.metrics || {};
        const metricsBox = document.createElement('div');
        metricsBox.className = 'ga-ws-card-metrics';
        const addMetric = (lbl, val) => {
            if (val === undefined || val === null || val === '') return;
            const span = document.createElement('span');
            span.textContent = `${lbl}: ${val}`;
            metricsBox.appendChild(span);
        };
        addMetric('ОКТМО', item.oktmo);
        addMetric('Код объекта', m.object_id);
        addMetric('Площадь', m.area_km2 != null ? `${m.area_km2} км²` : null);
        addMetric(
            m.population_year ? `Население (${m.population_year})` : 'Население',
            m.population != null ? Number(m.population).toLocaleString('ru-RU') : null
        );
        addMetric('Центр', m.admin_center);
        addMetric('Лицензия', m.license);
        if (metricsBox.childNodes.length) container.appendChild(metricsBox);

        if (item.source) {
            const src = document.createElement('div');
            src.className = 'ga-ws-card-source';
            src.textContent = `Источник: ${item.source}`;
            container.appendChild(src);
        }

        const caps = options.capabilities || item.capabilities || {};
        const reg = item.region || '';
        const isBuiltin = reg === 'rostov' || reg === 'krasnodar';
        if (isBuiltin) {
            const links = [];
            if (caps.passport && item.oktmo) links.push([`/map/${reg}?passport=${encodeURIComponent(item.oktmo)}`, '📋 Паспорт']);
            if (caps.analytics && item.oktmo) links.push([`/analytics?region=${encodeURIComponent(reg)}&oktmo=${encodeURIComponent(item.oktmo)}`, '📊 Статистика']);
            if (caps.laboratory) links.push([`/laboratory?region=${encodeURIComponent(reg)}${item.oktmo ? '&oktmo=' + encodeURIComponent(item.oktmo) : ''}`, '🧪 Лаборатория']);
            if (caps.terrain3d && item.oktmo) links.push([`/maps3d?region=${encodeURIComponent(reg)}&view=terrain&oktmo=${encodeURIComponent(item.oktmo)}`, '🏔️ 3D-рельеф']);
            if (caps.studio) links.push([`/studio?region=${encodeURIComponent(reg)}`, '🎨 Map Studio']);
            if (caps.timeline) links.push([`/timeline?region=${encodeURIComponent(reg)}`, '⏳ Динамика']);
            if (links.length) {
                const act = document.createElement('div');
                act.className = 'ga-ws-card-actions';
                links.forEach(([href, lbl]) => {
                    const a = document.createElement('a');
                    a.href = href;
                    a.textContent = lbl;
                    act.appendChild(a);
                });
                container.appendChild(act);
            }
        }
    }

    function mountExportMenu(container, items, options = {}) {
        if (!container) return null;
        container.replaceChildren();
        container.classList.add('ga-ws-export-wrap');
        const btn = document.createElement('button');
        btn.type = 'button';
        btn.className = options.buttonClass || 'ga-ws-btn';
        btn.textContent = options.label || '⬇ Экспорт ▾';
        btn.setAttribute('aria-expanded', 'false');
        btn.setAttribute('aria-haspopup', 'menu');

        const menu = document.createElement('div');
        menu.className = 'ga-ws-export-menu';
        menu.setAttribute('role', 'menu');
        menu.hidden = true;

        function populate(currentItems) {
            menu.replaceChildren();
            (currentItems || []).filter((it) => it && !it.hidden).forEach((it) => {
                const itemBtn = document.createElement('button');
                itemBtn.type = 'button';
                itemBtn.className = 'ga-ws-export-item';
                itemBtn.setAttribute('role', 'menuitem');
                itemBtn.textContent = it.label;
                if (it.id) itemBtn.dataset.exportFormat = it.id;
                itemBtn.disabled = !!it.disabled;
                itemBtn.addEventListener('click', () => {
                    menu.hidden = true;
                    btn.setAttribute('aria-expanded', 'false');
                    if (typeof it.onClick === 'function') it.onClick();
                });
                menu.appendChild(itemBtn);
            });
        }
        populate(items);

        btn.addEventListener('click', (e) => {
            e.stopPropagation();
            const open = menu.hidden;
            menu.hidden = !open;
            btn.setAttribute('aria-expanded', open ? 'true' : 'false');
        });
        document.addEventListener('click', (e) => {
            if (!container.contains(e.target) && !menu.hidden) {
                menu.hidden = true;
                btn.setAttribute('aria-expanded', 'false');
            }
        });
        document.addEventListener('keydown', (e) => {
            if (e.key === 'Escape' && !menu.hidden) {
                menu.hidden = true;
                btn.setAttribute('aria-expanded', 'false');
                btn.focus();
            }
        });
        container.append(btn, menu);
        return { update: populate, button: btn, menu };
    }

    function bindFullscreen(button, targetEl, options = {}) {
        if (!button || !targetEl) return null;
        const adapter = options.mapAdapter || (options.getMap ? adaptMap(options.getMap()) : null);
        const setFsState = (active) => {
            targetEl.classList.toggle('ga-ws-fullscreen-active', active);
            button.setAttribute('aria-pressed', active ? 'true' : 'false');
            if (options.labelActive && options.labelIdle) {
                button.textContent = active ? options.labelActive : options.labelIdle;
            }
            if (typeof options.onChange === 'function') options.onChange(active);
            setTimeout(() => {
                const m = adapter || (options.getMap ? adaptMap(options.getMap()) : null);
                if (m) m.resize();
            }, 80);
        };
        button.addEventListener('click', () => {
            const nativeActive = document.fullscreenElement === targetEl;
            const cssActive = targetEl.classList.contains('ga-ws-fullscreen-active');
            if (nativeActive) {
                document.exitFullscreen?.();
            } else if (cssActive) {
                setFsState(false);
            } else if (targetEl.requestFullscreen) {
                targetEl.requestFullscreen().then(() => setFsState(true)).catch(() => setFsState(true));
            } else {
                setFsState(true);
            }
        });
        document.addEventListener('fullscreenchange', () => {
            setFsState(document.fullscreenElement === targetEl);
        });
        document.addEventListener('keydown', (e) => {
            if (e.key === 'Escape' && (targetEl.classList.contains('ga-ws-fullscreen-active') || document.fullscreenElement === targetEl)) {
                if (document.fullscreenElement) document.exitFullscreen?.().catch(() => {});
                setFsState(false);
            }
        });
        return { exit: () => setFsState(false) };
    }

    window.GeoAtlasWorkspace = {
        LAYER_GROUP_ORDER,
        normalizeQuery,
        state,
        adaptMap,
        mountSearch,
        showObjectCard,
        mountExportMenu,
        bindFullscreen,
    };
})();
