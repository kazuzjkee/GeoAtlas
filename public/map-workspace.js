/* GeoAtlas 3.1.5 — Shared Unified Map Workspace Controller & Engine Adapters */
(function () {
    'use strict';

    const STATE_PREFIX = 'geoatlas_ws_v1:';
    let uidSeq = 0;
    const pendingChartTables = new Map();

    function ensureA11yScript() {
        if (window.GeoAtlasA11y) return;
        if (document.querySelector('script[src*="/public/a11y.js"]')) return;
        const script = document.createElement('script');
        script.src = '/public/a11y.js';
        script.defer = true;
        (document.head || document.documentElement).appendChild(script);
    }

    function announce(text, priority) {
        if (window.GeoAtlasA11y && typeof window.GeoAtlasA11y.announce === 'function') {
            window.GeoAtlasA11y.announce(text, priority);
        }
    }

    function attachChartDataTable(canvasEl, title, labels, datasets, options) {
        if (!canvasEl) return null;
        if (window.GeoAtlasA11y && typeof window.GeoAtlasA11y.attachChartDataTable === 'function') {
            pendingChartTables.delete(canvasEl);
            return window.GeoAtlasA11y.attachChartDataTable(canvasEl, title, labels, datasets, options);
        }
        pendingChartTables.set(canvasEl, { canvasEl, title, labels, datasets, options });
        return null;
    }

    function detachChartDataTable(canvasOrId) {
        if (!canvasOrId) return;
        pendingChartTables.delete(canvasOrId);
        if (window.GeoAtlasA11y && typeof window.GeoAtlasA11y.detachChartDataTable === 'function') {
            window.GeoAtlasA11y.detachChartDataTable(canvasOrId);
        }
    }

    window.addEventListener('geoatlas:a11y-ready', () => {
        if (!window.GeoAtlasA11y) return;
        pendingChartTables.forEach((entry) => {
            if (entry.canvasEl && entry.canvasEl.isConnected) {
                window.GeoAtlasA11y.attachChartDataTable(entry.canvasEl, entry.title, entry.labels, entry.datasets, entry.options);
            }
        });
        pendingChartTables.clear();
    });

    function safeReturnUrl(raw) {
        if (!raw || typeof raw !== 'string') return '/education';
        const trimmed = raw.trim();
        if (trimmed.startsWith('/') && !trimmed.startsWith('//')) return trimmed;
        try {
            const parsed = new URL(trimmed, location.origin);
            if (parsed.origin === location.origin) return parsed.pathname + parsed.search + parsed.hash;
        } catch (_) {}
        return '/education';
    }

    function mountAssignmentBackLink(container, options = {}) {
        const params = new URLSearchParams(location.search);
        const assignmentId = (params.get('assignment') || '').trim();
        if (!assignmentId || !container) return null;

        const existing = document.querySelector('a[data-ga-assignment-back="1"]');
        if (existing) existing.remove();

        const link = document.createElement('a');
        link.className = options.className || 'ga-ws-btn ga-assignment-back';
        if (options.id) link.id = options.id;
        link.href = safeReturnUrl(params.get('return'));
        link.textContent = options.label || '← К заданию';
        link.setAttribute('aria-label', 'Вернуться к заданию');
        link.dataset.gaAssignmentBack = '1';

        const pos = options.position || 'append';
        if (pos === 'prepend') container.prepend(link);
        else if (pos === 'before') container.before(link);
        else if (pos === 'after') container.after(link);
        else container.appendChild(link);
        return link;
    }

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', ensureA11yScript, { once: true });
    } else {
        ensureA11yScript();
    }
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
        if (container._gaSearchAbort) container._gaSearchAbort.abort();
        const mountAbort = new AbortController();
        container._gaSearchAbort = mountAbort;

        container.replaceChildren();
        container.classList.add('ga-ws-search');

        const listId = container.id ? `${container.id}-listbox` : `ga-ws-listbox-${++uidSeq}`;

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
        input.setAttribute('aria-controls', listId);

        const clearBtn = document.createElement('button');
        clearBtn.type = 'button';
        clearBtn.className = 'ga-ws-search-clear';
        clearBtn.textContent = '×';
        clearBtn.setAttribute('aria-label', 'Очистить поиск');
        clearBtn.hidden = true;

        const list = document.createElement('ul');
        list.id = listId;
        list.className = 'ga-ws-search-list';
        list.setAttribute('role', 'listbox');
        list.setAttribute('aria-label', 'Результаты поиска');
        list.hidden = true;

        wrap.append(input, clearBtn);
        container.append(wrap, list);

        let items = [];
        let activeIdx = -1;
        let timer = null;
        let abortCtrl = null;

        function syncActiveOption() {
            const optionRows = list.querySelectorAll('li[role="option"]');
            optionRows.forEach((li, idx) => {
                const isSel = idx === activeIdx;
                li.setAttribute('aria-selected', isSel ? 'true' : 'false');
                const btn = li.querySelector('.ga-ws-search-item');
                if (btn) btn.classList.toggle('active', isSel);
            });
            const activeLi = activeIdx >= 0 ? optionRows[activeIdx] : null;
            if (activeLi && activeLi.id) {
                input.setAttribute('aria-activedescendant', activeLi.id);
                activeLi.scrollIntoView({ block: 'nearest' });
            } else {
                input.removeAttribute('aria-activedescendant');
            }
        }

        function closeList() {
            list.hidden = true;
            input.setAttribute('aria-expanded', 'false');
            input.removeAttribute('aria-activedescendant');
            activeIdx = -1;
            syncActiveOption();
        }

        function renderResults(results) {
            items = results || [];
            activeIdx = -1;
            input.removeAttribute('aria-activedescendant');
            list.replaceChildren();
            if (!items.length) {
                if (input.value.trim()) {
                    const empty = document.createElement('li');
                    empty.className = 'ga-ws-search-sub';
                    empty.setAttribute('role', 'status');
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
                li.id = `${listId}-opt-${idx}`;
                li.setAttribute('role', 'option');
                li.setAttribute('aria-selected', 'false');
                const btn = document.createElement('button');
                btn.type = 'button';
                btn.tabIndex = -1;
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
                btn.addEventListener('mouseenter', () => {
                    activeIdx = idx;
                    syncActiveOption();
                });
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
                if (q !== String(input.value || '').trim()) return;
                renderResults(data.results || []);
            } catch (err) {
                if (err && err.name !== 'AbortError') closeList();
            }
        }

        input.addEventListener('input', () => {
            clearBtn.hidden = !input.value;
            clearTimeout(timer);
            if (abortCtrl) abortCtrl.abort();
            closeList();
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
            const optionRows = list.querySelectorAll('li[role="option"]');
            if (e.key === 'ArrowDown' && optionRows.length) {
                e.preventDefault();
                if (list.hidden) {
                    list.hidden = false;
                    input.setAttribute('aria-expanded', 'true');
                }
                activeIdx = (activeIdx + 1) % optionRows.length;
                syncActiveOption();
            } else if (e.key === 'ArrowUp' && optionRows.length) {
                e.preventDefault();
                activeIdx = (activeIdx - 1 + optionRows.length) % optionRows.length;
                syncActiveOption();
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
        }, { signal: mountAbort.signal });
        return { input, clear: () => clearBtn.click(), refresh: () => runQuery(input.value) };
    }

    function showObjectCard(container, item, options = {}) {
        if (!container) return;
        if (container._gaCardAbort) {
            container._gaCardAbort.abort();
            container._gaCardAbort = null;
        }
        if (!item) {
            const focusInside = document.activeElement && container.contains(document.activeElement);
            const restoreEl = container._gaReturnFocus;
            container.hidden = true;
            container.replaceChildren();
            if (focusInside && restoreEl && restoreEl.isConnected && typeof restoreEl.focus === 'function') {
                restoreEl.focus({ preventScroll: true });
            }
            container._gaReturnFocus = null;
            return;
        }

        const capturedReturn = options.returnFocusTo
            || (document.activeElement && document.activeElement !== document.body && !container.contains(document.activeElement)
                ? document.activeElement
                : container._gaReturnFocus || null);
        container._gaReturnFocus = capturedReturn;

        const cardAbort = new AbortController();
        container._gaCardAbort = cardAbort;

        container.classList.add('ga-ws-card');
        container.setAttribute('role', 'region');
        container.setAttribute('aria-label', `Карточка объекта: ${item.name || 'Объект'}`);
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

        function closeCard() {
            const restoreEl = container._gaReturnFocus;
            container.hidden = true;
            if (container._gaCardAbort) {
                container._gaCardAbort.abort();
                container._gaCardAbort = null;
            }
            if (typeof options.onClose === 'function') options.onClose();
            const fallbackInput = container.closest('.an-ws-stage, .tl-workspace, .hy-ws-stage, .st-center, .lab-shell, .um-shell')?.querySelector('.ga-ws-search-input');
            const target = (restoreEl && restoreEl.isConnected) ? restoreEl : fallbackInput;
            if (target && typeof target.focus === 'function') {
                target.focus({ preventScroll: true });
            }
            container._gaReturnFocus = null;
        }

        const closeBtn = document.createElement('button');
        closeBtn.type = 'button';
        closeBtn.className = 'ga-ws-card-close';
        closeBtn.textContent = '✕';
        closeBtn.setAttribute('aria-label', 'Закрыть карточку объекта');
        closeBtn.addEventListener('click', closeCard);
        head.append(left, closeBtn);
        container.appendChild(head);

        container.addEventListener('keydown', (e) => {
            if (e.key === 'Escape') {
                e.preventDefault();
                closeCard();
            }
        }, { signal: cardAbort.signal });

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

        if (!options.silent) {
            const parts = [item.name || 'Объект', item.type_label, item.region_title].filter(Boolean);
            announce(`Выбран объект: ${parts.join(', ')}`);
        }
    }

    function mountExportMenu(container, items, options = {}) {
        if (!container) return null;
        if (container._gaExportAbort) container._gaExportAbort.abort();
        const exportAbort = new AbortController();
        container._gaExportAbort = exportAbort;

        container.replaceChildren();
        container.classList.add('ga-ws-export-wrap');

        const seq = ++uidSeq;
        const btn = document.createElement('button');
        btn.id = container.id ? `${container.id}-btn` : `ga-ws-export-btn-${seq}`;
        btn.type = 'button';
        btn.className = options.buttonClass || 'ga-ws-btn';
        btn.textContent = options.label || '⬇ Экспорт ▾';
        btn.setAttribute('aria-expanded', 'false');
        btn.setAttribute('aria-haspopup', 'menu');

        const menu = document.createElement('div');
        menu.id = container.id ? `${container.id}-menu` : `ga-ws-export-menu-${seq}`;
        menu.className = 'ga-ws-export-menu';
        menu.setAttribute('role', 'menu');
        menu.setAttribute('aria-labelledby', btn.id);
        menu.hidden = true;
        btn.setAttribute('aria-controls', menu.id);

        function getMenuItems() {
            return Array.from(menu.querySelectorAll('[role="menuitem"]:not([disabled])'));
        }

        function positionMenu() {
            const rect = btn.getBoundingClientRect();
            const vw = window.innerWidth || document.documentElement.clientWidth || 1024;
            const vh = window.innerHeight || document.documentElement.clientHeight || 768;
            const mw = Math.max(menu.offsetWidth || 185, 185);
            const mh = menu.offsetHeight || 160;
            const left = Math.min(Math.max(8, rect.right - mw), Math.max(8, vw - mw - 8));
            let top = rect.bottom + 4;
            if (top + mh > vh - 8 && rect.top - mh - 4 >= 8) {
                top = rect.top - mh - 4;
            } else {
                top = Math.min(top, Math.max(8, vh - mh - 8));
            }
            menu.style.left = `${Math.round(left)}px`;
            menu.style.top = `${Math.round(top)}px`;
        }

        function openMenu(focusTarget) {
            const portalHost = document.fullscreenElement || document.body;
            menu.classList.add('ga-ws-export-menu-fixed');
            menu.hidden = false;
            if (portalHost && menu.parentNode !== portalHost) {
                portalHost.appendChild(menu);
            }
            positionMenu();
            btn.setAttribute('aria-expanded', 'true');
            const list = getMenuItems();
            if (list.length) {
                const target = focusTarget === 'last' ? list[list.length - 1] : list[0];
                if (focusTarget) target.focus();
            }
        }

        function closeMenu(restoreFocus) {
            if (menu.hidden) return;
            menu.hidden = true;
            menu.classList.remove('ga-ws-export-menu-fixed');
            menu.style.left = '';
            menu.style.top = '';
            if (container.isConnected && menu.parentNode !== container) {
                container.appendChild(menu);
            }
            btn.setAttribute('aria-expanded', 'false');
            if (restoreFocus && btn.isConnected) btn.focus();
        }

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
                    closeMenu(true);
                    if (typeof it.onClick === 'function') it.onClick();
                });
                menu.appendChild(itemBtn);
            });
        }
        populate(items);

        btn.addEventListener('click', (e) => {
            e.stopPropagation();
            if (menu.hidden) openMenu(false);
            else closeMenu(false);
        });
        btn.addEventListener('keydown', (e) => {
            if (e.key === 'ArrowDown') {
                e.preventDefault();
                openMenu('first');
            } else if (e.key === 'ArrowUp') {
                e.preventDefault();
                openMenu('last');
            }
        });
        menu.addEventListener('keydown', (e) => {
            const list = getMenuItems();
            if (!list.length) return;
            const cur = list.indexOf(document.activeElement);
            if (e.key === 'ArrowDown') {
                e.preventDefault();
                list[(cur + 1) % list.length].focus();
            } else if (e.key === 'ArrowUp') {
                e.preventDefault();
                list[(cur - 1 + list.length) % list.length].focus();
            } else if (e.key === 'Home') {
                e.preventDefault();
                list[0].focus();
            } else if (e.key === 'End') {
                e.preventDefault();
                list[list.length - 1].focus();
            } else if (e.key === 'Tab') {
                closeMenu(false);
            } else if (e.key === 'Escape') {
                e.preventDefault();
                e.stopPropagation();
                closeMenu(true);
            }
        });
        document.addEventListener('click', (e) => {
            if (!container.contains(e.target) && !menu.contains(e.target) && !menu.hidden) closeMenu(false);
        }, { signal: exportAbort.signal });
        document.addEventListener('keydown', (e) => {
            if (e.key === 'Escape' && !menu.hidden) closeMenu(true);
        }, { signal: exportAbort.signal });
        window.addEventListener('scroll', (e) => {
            if (!menu.hidden && !(e.target instanceof Node && menu.contains(e.target))) {
                closeMenu(false);
            }
        }, { capture: true, passive: true, signal: exportAbort.signal });
        window.addEventListener('resize', () => {
            if (!menu.hidden) closeMenu(false);
        }, { passive: true, signal: exportAbort.signal });
        exportAbort.signal.addEventListener('abort', () => {
            if (menu.parentNode && menu.parentNode !== container) {
                menu.remove();
            }
        });
        container.append(btn, menu);
        return { update: populate, button: btn, menu };
    }

    function bindFullscreen(button, targetEl, options = {}) {
        if (!button || !targetEl) return null;
        if (button._gaFsAbort) button._gaFsAbort.abort();
        const fsAbort = new AbortController();
        button._gaFsAbort = fsAbort;

        const adapter = options.mapAdapter || (options.getMap ? adaptMap(options.getMap()) : null);
        let wasActive = false;

        const setFsState = (active) => {
            const changed = wasActive !== active;
            wasActive = active;
            targetEl.classList.toggle('ga-ws-fullscreen-active', active);
            button.setAttribute('aria-pressed', active ? 'true' : 'false');
            if (options.labelActive && options.labelIdle) {
                button.textContent = active ? options.labelActive : options.labelIdle;
            }
            if (typeof options.onChange === 'function') options.onChange(active);
            if (changed) {
                if (!active && button.isConnected) {
                    button.focus({ preventScroll: true });
                }
                announce(active ? 'Полноэкранный режим карты включён' : 'Полноэкранный режим карты выключен');
            }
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
        }, { signal: fsAbort.signal });
        document.addEventListener('fullscreenchange', () => {
            setFsState(document.fullscreenElement === targetEl);
        }, { signal: fsAbort.signal });
        document.addEventListener('keydown', (e) => {
            if (e.key === 'Escape' && (targetEl.classList.contains('ga-ws-fullscreen-active') || document.fullscreenElement === targetEl)) {
                if (document.fullscreenElement) document.exitFullscreen?.().catch(() => {});
                setFsState(false);
            }
        }, { signal: fsAbort.signal });
        return { exit: () => setFsState(false) };
    }

    // Only tools using published observations subscribe. Keep geometry and pinned snapshots intact.
    function watchStatistics(onChange) {
        let revision, pending = false;
        async function check() {
            if (document.hidden || pending) return;
            pending = true;
            try {
                const response = await fetch('/api/statistics/revision', {cache: 'no-store'});
                if (!response.ok) return;
                const current = (await response.json()).revision;
                if (revision !== undefined && current !== revision) await onChange();
                revision = current;
            } catch {
                // Keep the last usable view offline and retry when connectivity returns.
            } finally { pending = false; }
        }
        check();
        window.addEventListener('focus', check);
        window.addEventListener('online', check);
        document.addEventListener('visibilitychange', check);
        const timer = setInterval(check, 60000);
        window.addEventListener('pagehide', event => {
            if (event.persisted) return;
            clearInterval(timer);
            window.removeEventListener('focus', check);
            window.removeEventListener('online', check);
            document.removeEventListener('visibilitychange', check);
        });
    }

    window.GeoAtlasWorkspace = {
        watchStatistics,
        LAYER_GROUP_ORDER,
        normalizeQuery,
        state,
        adaptMap,
        mountSearch,
        showObjectCard,
        mountExportMenu,
        bindFullscreen,
        announce,
        attachChartDataTable,
        detachChartDataTable,
        mountAssignmentBackLink,
        safeReturnUrl,
    };
})();
