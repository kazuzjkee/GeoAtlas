/* GeoAtlas 3.1.5 — Shared Accessibility (WCAG 2.2 AA) Helpers */
(function () {
    'use strict';

    if (window.GeoAtlasA11y) return;

    const FOCUSABLE_SELECTOR = [
        'a[href]',
        'area[href]',
        'button:not([disabled])',
        'input:not([disabled]):not([type="hidden"])',
        'select:not([disabled])',
        'textarea:not([disabled])',
        'summary',
        '[tabindex]:not([tabindex="-1"])',
    ].join(', ');

    const chartTables = new WeakMap();
    const observedRoots = new WeakSet();
    const enhancedTablists = new WeakSet();
    const trapStack = [];
    const numberFmt = new Intl.NumberFormat('ru-RU', { maximumFractionDigits: 3 });
    let announceTimer = null;
    let initialized = false;

    function isElementVisible(el) {
        if (!el || !el.isConnected) return false;
        if (el.closest('[hidden], [inert], [aria-hidden="true"]')) return false;
        const style = window.getComputedStyle(el);
        if (style.display === 'none' || style.visibility === 'hidden') return false;
        return el.getClientRects().length > 0;
    }

    function getFocusableElements(container) {
        if (!container) return [];
        return Array.from(container.querySelectorAll(FOCUSABLE_SELECTOR)).filter(isElementVisible);
    }

    function resolveMainTarget() {
        const existingMainContent = document.getElementById('main-content');
        if (existingMainContent) return existingMainContent;

        const existingGaMain = document.getElementById('ga-main');
        if (existingGaMain) return existingGaMain;

        const mainEl = document.querySelector('main, [role="main"]');
        if (mainEl) {
            if (!mainEl.id) mainEl.id = 'ga-main';
            return mainEl;
        }

        const fallback = document.querySelector('.container, .shell, [class*="-shell"], body > section, body > article');
        if (fallback) {
            if (!fallback.id) fallback.id = 'ga-main';
            return fallback;
        }
        return null;
    }

    function ensureSkipLink() {
        if (!document.body) return null;
        const target = resolveMainTarget();
        if (target && !target.hasAttribute('tabindex')) {
            target.setAttribute('tabindex', '-1');
        }
        const existing = document.querySelector('.ga-skip-link');
        if (existing) return existing;

        const hrefId = target && target.id ? target.id : 'ga-main';
        const link = document.createElement('a');
        link.className = 'ga-skip-link';
        link.href = `#${hrefId}`;
        link.textContent = 'Перейти к основному содержимому';
        link.addEventListener('click', () => {
            const dest = document.getElementById(hrefId) || resolveMainTarget();
            if (dest && typeof dest.focus === 'function') {
                if (!dest.hasAttribute('tabindex')) dest.setAttribute('tabindex', '-1');
                dest.focus({ preventScroll: false });
            }
        });
        document.body.prepend(link);
        return link;
    }

    function ensureLiveRegion() {
        if (!document.body) return null;
        let region = document.getElementById('ga-a11y-live');
        if (!region) {
            region = document.createElement('div');
            region.id = 'ga-a11y-live';
            region.className = 'ga-sr-only';
            region.setAttribute('aria-live', 'polite');
            region.setAttribute('aria-atomic', 'true');
            region.style.cssText = 'position:absolute;width:1px;height:1px;padding:0;margin:-1px;overflow:hidden;clip:rect(0,0,0,0);white-space:nowrap;border:0;';
            document.body.appendChild(region);
        }
        return region;
    }

    function announce(text, priority) {
        const msg = String(text || '').trim();
        if (!msg) return;
        const region = ensureLiveRegion();
        if (!region) return;
        region.setAttribute('aria-live', priority === 'assertive' ? 'assertive' : 'polite');
        if (announceTimer) {
            clearTimeout(announceTimer);
            announceTimer = null;
        }
        region.textContent = '';
        announceTimer = setTimeout(() => {
            announceTimer = null;
            if (region.isConnected) region.textContent = msg;
        }, 25);
    }

    function trapFocus(dialogEl, returnTarget, options = {}) {
        if (!dialogEl) {
            const noop = () => {};
            noop.release = noop;
            noop.destroy = noop;
            return noop;
        }
        const restoreEl = returnTarget || (document.activeElement && document.activeElement !== document.body ? document.activeElement : null);
        const fallbackEl = options.fallbackFocus || null;
        let active = true;
        const entry = { dialogEl, release: null };
        trapStack.push(entry);

        if (!dialogEl.hasAttribute('tabindex')) {
            dialogEl.setAttribute('tabindex', '-1');
        }

        const initial = options.initialFocus && isElementVisible(options.initialFocus)
            ? options.initialFocus
            : (getFocusableElements(dialogEl)[0] || dialogEl);
        if (initial && typeof initial.focus === 'function' && !dialogEl.contains(document.activeElement)) {
            setTimeout(() => {
                if (active && dialogEl.isConnected) initial.focus({ preventScroll: true });
            }, 0);
        }

        function release(skipRestore = false) {
            if (!active) return;
            active = false;
            const idx = trapStack.indexOf(entry);
            if (idx !== -1) trapStack.splice(idx, 1);
            dialogEl.removeEventListener('keydown', onKeyDown);
            dialogEl.removeEventListener('close', onNativeClose);
            if (!skipRestore) {
                const target = (restoreEl && isElementVisible(restoreEl))
                    ? restoreEl
                    : (fallbackEl && isElementVisible(fallbackEl) ? fallbackEl : null);
                if (target && typeof target.focus === 'function') {
                    target.focus({ preventScroll: true });
                }
            }
        }
        entry.release = release;

        function onNativeClose() {
            release(false);
        }

        function onKeyDown(e) {
            if (!active) return;
            if (trapStack.length && trapStack[trapStack.length - 1] !== entry) return;
            if (e.key === 'Escape') {
                if (typeof options.onClose === 'function') {
                    e.preventDefault();
                    e.stopPropagation();
                    options.onClose();
                    release(false);
                } else if (dialogEl.tagName === 'DIALOG' && dialogEl.open) {
                    e.preventDefault();
                    e.stopPropagation();
                    dialogEl.close();
                }
                return;
            }
            if (e.key !== 'Tab') return;

            const focusables = getFocusableElements(dialogEl);
            if (!focusables.length) {
                e.preventDefault();
                dialogEl.focus();
                return;
            }
            const first = focusables[0];
            const last = focusables[focusables.length - 1];
            const current = document.activeElement;

            if (e.shiftKey) {
                if (current === first || !dialogEl.contains(current)) {
                    e.preventDefault();
                    last.focus();
                }
            } else if (current === last || !dialogEl.contains(current)) {
                e.preventDefault();
                first.focus();
            }
        }

        dialogEl.addEventListener('keydown', onKeyDown);
        if (dialogEl.tagName === 'DIALOG') {
            dialogEl.addEventListener('close', onNativeClose);
        }

        release.release = () => release(false);
        release.destroy = () => release(false);
        return release;
    }

    function formatCellValue(raw) {
        if (raw && typeof raw === 'object' && 'y' in raw) {
            raw = raw.y;
        }
        if (raw === null || raw === undefined || raw === '') return 'Нет данных';
        if (typeof raw === 'number') {
            return Number.isFinite(raw) ? numberFmt.format(raw) : 'Нет данных';
        }
        const n = Number(raw);
        if (typeof raw === 'string' && raw.trim() !== '' && Number.isFinite(n)) {
            return numberFmt.format(n);
        }
        return String(raw);
    }

    function findChartAnchor(canvasEl, options = {}) {
        if (options.anchorEl && options.anchorEl.isConnected) return options.anchorEl;
        const parent = canvasEl.parentElement;
        if (!parent) return canvasEl;
        const cls = parent.className || '';
        const isChartWrapper = /chart|pie/i.test(cls)
            || Boolean(parent.style && (parent.style.height || parent.style.position === 'relative'));
        return isChartWrapper ? parent : canvasEl;
    }

    function detachChartDataTable(canvasOrId) {
        if (!canvasOrId) return;
        let details = null;
        if (typeof canvasOrId === 'string') {
            details = document.querySelector(`details.ga-chart-table-wrap[data-ga-for="${CSS.escape(canvasOrId)}"]`);
        } else {
            details = chartTables.get(canvasOrId) || null;
            if (!details && canvasOrId.id) {
                details = document.querySelector(`details.ga-chart-table-wrap[data-ga-for="${CSS.escape(canvasOrId.id)}"]`);
            }
            chartTables.delete(canvasOrId);
        }
        if (details && details.isConnected) details.remove();
    }

    function attachChartDataTable(canvasEl, title, labels, datasets, options = {}) {
        if (!canvasEl || !canvasEl.isConnected) return null;

        const cleanLabels = Array.isArray(labels) ? labels : [];
        const cleanDatasets = Array.isArray(datasets) ? datasets.filter(Boolean) : [];
        if (!cleanLabels.length || !cleanDatasets.length) {
            detachChartDataTable(canvasEl);
            return null;
        }

        let details = chartTables.get(canvasEl);
        if (!details && canvasEl.id) {
            details = document.querySelector(`details.ga-chart-table-wrap[data-ga-for="${CSS.escape(canvasEl.id)}"]`);
        }
        const anchor = findChartAnchor(canvasEl, options);
        if (!details) {
            details = document.createElement('details');
            details.className = 'ga-chart-table-wrap';
            if (canvasEl.id) details.dataset.gaFor = canvasEl.id;
        }

        if (anchor.parentElement && anchor.parentElement.classList.contains('territory-detail-grid')) {
            details.style.gridColumn = '1 / -1';
        } else {
            details.style.gridColumn = '';
        }

        if (details.previousElementSibling !== anchor) {
            anchor.insertAdjacentElement('afterend', details);
        }
        chartTables.set(canvasEl, details);

        const summary = document.createElement('summary');
        const chartTitle = String(title || 'График').trim();
        summary.textContent = `Таблица данных: ${chartTitle}`;

        const wrap = document.createElement('div');
        wrap.className = 'ga-table-wrap';

        const table = document.createElement('table');
        table.className = 'ga-table';

        const caption = document.createElement('caption');
        caption.className = 'ga-sr-only';
        caption.textContent = chartTitle;
        table.appendChild(caption);

        const thead = document.createElement('thead');
        const headRow = document.createElement('tr');
        const firstTh = document.createElement('th');
        firstTh.scope = 'col';
        firstTh.textContent = options.labelHeader || 'Категория';
        headRow.appendChild(firstTh);

        cleanDatasets.forEach((ds, idx) => {
            const th = document.createElement('th');
            th.scope = 'col';
            th.textContent = ds.label ? String(ds.label) : `Серия ${idx + 1}`;
            headRow.appendChild(th);
        });
        thead.appendChild(headRow);
        table.appendChild(thead);

        const tbody = document.createElement('tbody');
        cleanLabels.forEach((lbl, rowIdx) => {
            const tr = document.createElement('tr');
            const rowTh = document.createElement('th');
            rowTh.scope = 'row';
            rowTh.textContent = String(lbl ?? '—');
            tr.appendChild(rowTh);

            cleanDatasets.forEach((ds) => {
                const td = document.createElement('td');
                const seriesData = Array.isArray(ds.data) ? ds.data : [];
                td.textContent = formatCellValue(seriesData[rowIdx]);
                tr.appendChild(td);
            });
            tbody.appendChild(tr);
        });
        table.appendChild(tbody);
        wrap.appendChild(table);
        details.replaceChildren(summary, wrap);

        return details;
    }

    const CONTROL_LABELS = [
        ['.leaflet-control-zoom-in', 'Увеличить масштаб', true],
        ['.leaflet-control-zoom-out', 'Уменьшить масштаб', true],
        ['.leaflet-control-layers-toggle', 'Слои карты', true],
        ['.leaflet-control-fullscreen-button', 'Полноэкранный режим', true],
        ['.leaflet-popup-close-button', 'Закрыть всплывающее окно', true],
        ['.leaflet-control-attribution', 'Источники картографических данных', false],
        ['.maplibregl-ctrl-zoom-in', 'Увеличить масштаб', true],
        ['.maplibregl-ctrl-zoom-out', 'Уменьшить масштаб', true],
        ['.maplibregl-ctrl-compass', 'Сбросить ориентацию на север', true],
        ['.maplibregl-ctrl-fullscreen', 'Полноэкранный режим', true],
        ['.maplibregl-ctrl-shrink', 'Выйти из полноэкранного режима', true],
        ['.maplibregl-ctrl-attrib-button', 'Сведения об источниках карты', true],
        ['.maplibregl-ctrl-attrib', 'Источники картографических данных', false],
        ['.maplibregl-ctrl-geolocate', 'Моё местоположение', true],
        ['.maplibregl-popup-close-button', 'Закрыть всплывающее окно', true],
    ];

    function shouldReplaceLabel(el, attrName) {
        const current = (el.getAttribute(attrName) || '').trim();
        if (!current) return true;
        return /^(zoom in|zoom out|reset bearing to north|toggle attribution|enter fullscreen|exit fullscreen|close popup|layers|find my location)$/i.test(current);
    }

    function applyMapControlLabels(scope) {
        if (!scope || typeof scope.querySelectorAll !== 'function') return;
        CONTROL_LABELS.forEach(([selector, label, setTitle]) => {
            const nodes = scope.matches && scope.matches(selector)
                ? [scope]
                : Array.from(scope.querySelectorAll(selector));
            nodes.forEach((el) => {
                if (shouldReplaceLabel(el, 'aria-label')) {
                    el.setAttribute('aria-label', label);
                }
                if (setTitle && shouldReplaceLabel(el, 'title')) {
                    el.setAttribute('title', label);
                }
            });
        });
        const canvases = scope.querySelectorAll('.maplibregl-canvas');
        canvases.forEach((canvas) => {
            if (!canvas.getAttribute('aria-label')) {
                const hostLabel = canvas.closest('[aria-label]')?.getAttribute('aria-label');
                canvas.setAttribute('aria-label', hostLabel || 'Интерактивная карта');
            }
        });
    }

    function enhanceMapControls(root) {
        const target = root || document;
        const scanNode = target === document ? document.documentElement : target;
        if (!scanNode) return;
        applyMapControlLabels(scanNode);

        if (observedRoots.has(scanNode) || typeof MutationObserver === 'undefined') return;
        observedRoots.add(scanNode);

        let scheduled = false;
        const observer = new MutationObserver((mutations) => {
            let relevant = false;
            for (const m of mutations) {
                for (const node of m.addedNodes) {
                    if (node.nodeType !== 1) continue;
                    if (node.classList && (
                        node.classList.contains('leaflet-control') ||
                        node.classList.contains('maplibregl-ctrl') ||
                        node.classList.contains('maplibregl-control-container') ||
                        node.querySelector?.('.leaflet-control-zoom-in, .maplibregl-ctrl-zoom-in, .leaflet-control-attribution, .maplibregl-ctrl-attrib')
                    )) {
                        relevant = true;
                        break;
                    }
                }
                if (relevant) break;
            }
            if (!relevant || scheduled) return;
            scheduled = true;
            requestAnimationFrame(() => {
                scheduled = false;
                applyMapControlLabels(scanNode);
            });
        });
        observer.observe(scanNode, { childList: true, subtree: true });
    }

    function bindActionKey(el, handler) {
        if (!el || typeof handler !== 'function') return;
        el.addEventListener('keydown', (e) => {
            if (e.key === 'Enter' || e.key === ' ') {
                e.preventDefault();
                handler(e);
            }
        });
    }

    function initTablistKeyboard(root) {
        const scope = root || document;
        if (!scope || typeof scope.querySelectorAll !== 'function') return;
        scope.querySelectorAll('[role="tablist"]').forEach((tablist) => {
            if (enhancedTablists.has(tablist)) return;
            enhancedTablists.add(tablist);
            tablist.addEventListener('keydown', (e) => {
                const tab = e.target.closest('[role="tab"]');
                if (!tab || !tablist.contains(tab)) return;
                const tabs = Array.from(tablist.querySelectorAll('[role="tab"]')).filter(isElementVisible);
                const idx = tabs.indexOf(tab);
                if (idx === -1 || tabs.length < 2) return;
                const vertical = tablist.getAttribute('aria-orientation') === 'vertical';
                const nextKey = vertical ? 'ArrowDown' : 'ArrowRight';
                const prevKey = vertical ? 'ArrowUp' : 'ArrowLeft';
                let targetIdx = -1;
                if (e.key === nextKey) targetIdx = (idx + 1) % tabs.length;
                else if (e.key === prevKey) targetIdx = (idx - 1 + tabs.length) % tabs.length;
                else if (e.key === 'Home') targetIdx = 0;
                else if (e.key === 'End') targetIdx = tabs.length - 1;
                if (targetIdx !== -1) {
                    e.preventDefault();
                    tabs[targetIdx].focus();
                    tabs[targetIdx].click();
                }
            });
        });
    }

    function init() {
        if (initialized || !document.body) return;
        initialized = true;
        ensureSkipLink();
        ensureLiveRegion();
        enhanceMapControls(document);
        initTablistKeyboard(document);
        window.dispatchEvent(new CustomEvent('geoatlas:a11y-ready'));
    }

    window.GeoAtlasA11y = {
        init,
        announce,
        trapFocus,
        bindActionKey,
        initTablistKeyboard,
        attachChartDataTable,
        detachChartDataTable,
        enhanceMapControls,
        getFocusableElements,
    };

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', init, { once: true });
    } else {
        init();
    }
})();
