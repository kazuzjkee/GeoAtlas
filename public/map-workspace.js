/* GeoAtlas 3.1.5 — Shared Unified Map Workspace Controller & Engine Adapters */
(function () {
    'use strict';

    const STATE_PREFIX = 'geoatlas_ws_v1:';
    const CTX_STORAGE_KEY = 'geoatlas_geo_ctx_v1';
    const CTX_RECENT_KEY = 'geoatlas_geo_recent_v1';
    const CTX_TTL_MS = 30 * 24 * 60 * 60 * 1000;
    const CTX_MAX_RECENT = 8;
    const BUILTIN_REGIONS = {
        rostov: 'Ростовская область',
        krasnodar: 'Краснодарский край',
    };
    const DISABLED_REGIONS = {
        russia: 'Карта России временно отключена на сервере.',
        adygey: 'Республика Адыгея относится к скрытым экспериментальным регионам и недоступна.',
        volgograd: 'Волгоградская область относится к скрытым экспериментальным регионам и недоступна.',
        astrakhan: 'Астраханская область относится к скрытым экспериментальным регионам и недоступна.',
        stavropol: 'Ставропольский край относится к скрытым экспериментальным регионам и недоступен.',
    };
    const MODULE_TITLES = {
        map: 'Региональная карта',
        analytics: 'Аналитика территорий',
        timeline: 'Атлас во времени',
        studio: 'Map Studio',
        laboratory: 'Пространственная лаборатория',
        maps3d: '3D-рельеф и топография',
        'remote-sensing': 'Спутниковый анализ',
        user_map: 'Пользовательская карта',
        education: 'Учебная деятельность',
    };
    const USER_MAP_RE = /^map-[0-9a-f]{32}$/;
    const SAFE_SLUG_RE = /^[a-zA-Z0-9_:-]{1,80}$/;
    let uidSeq = 0;
    const pendingChartTables = new Map();

    function ensureContextStyles() {
        if (document.getElementById('ga-ctx-inline-styles')) return;
        const style = document.createElement('style');
        style.id = 'ga-ctx-inline-styles';
        style.textContent = `
.ga-ctx-banner{display:flex;align-items:flex-start;justify-content:space-between;gap:12px;padding:10px 14px;margin:8px 0 12px;border-radius:12px;border:1px solid var(--ga-warning, #D97706);background:color-mix(in srgb, var(--ga-warning, #D97706) 11%, var(--ga-surface, #FFFFFF));color:var(--ga-text, #0F172A);font-size:13.5px;line-height:1.45;}
.ga-ctx-banner[data-severity="info"]{border-color:var(--ga-primary, #1D4ED8);background:color-mix(in srgb, var(--ga-primary, #1D4ED8) 10%, var(--ga-surface, #FFFFFF));}
.ga-ctx-banner[data-severity="error"]{border-color:var(--ga-danger, #DC2626);background:color-mix(in srgb, var(--ga-danger, #DC2626) 11%, var(--ga-surface, #FFFFFF));}
.ga-ctx-banner-body{display:flex;flex-direction:column;gap:4px;min-width:0;flex:1 1 auto;}
.ga-ctx-banner-title{font-weight:700;}
.ga-ctx-banner-actions{display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-top:4px;}
.ga-ctx-banner-link{display:inline-flex;align-items:center;gap:4px;padding:4px 10px;border-radius:8px;border:1px solid currentColor;color:inherit;text-decoration:none;font-weight:600;font-size:12.5px;background:transparent;cursor:pointer;}
.ga-ctx-banner-close{flex:0 0 auto;min-width:32px;min-height:32px;border-radius:8px;border:1px solid transparent;background:transparent;color:inherit;font-size:16px;line-height:1;cursor:pointer;}
.ga-ctx-banner-close:hover{border-color:currentColor;}
.ga-ws-card-note{margin-top:8px;padding:8px 10px;border-radius:8px;font-size:12.5px;line-height:1.4;background:color-mix(in srgb, var(--ga-primary, #1D4ED8) 8%, transparent);color:var(--ga-text-muted, #475569);}
        `.trim();
        (document.head || document.documentElement).appendChild(style);
    }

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

    function sanitizeString(value, maxLen) {
        if (typeof value !== 'string') return '';
        return value.trim().slice(0, maxLen);
    }

    function validateContextPatch(raw) {
        const clean = {};
        const issues = [];
        if (!raw || typeof raw !== 'object') return { clean, issues };

        if (raw.region !== undefined && raw.region !== null && String(raw.region).trim() !== '') {
            const reg = String(raw.region).trim().toLowerCase();
            if (BUILTIN_REGIONS[reg]) {
                clean.region = reg;
                clean.regionKind = 'builtin';
            } else if (USER_MAP_RE.test(reg)) {
                clean.region = reg;
                clean.regionKind = 'user_map';
            } else if (DISABLED_REGIONS[reg]) {
                issues.push({ code: 'disabled_region', region: reg, message: DISABLED_REGIONS[reg] });
            } else {
                issues.push({ code: 'invalid_region', region: reg, message: `Регион «${reg.slice(0, 48)}» не поддерживается или не найден.` });
            }
        }

        if (raw.oktmo !== undefined && raw.oktmo !== null && String(raw.oktmo).trim() !== '') {
            const ok = String(raw.oktmo).trim();
            if (/^\d{8}$/.test(ok)) clean.oktmo = ok;
            else issues.push({ code: 'invalid_oktmo', value: ok.slice(0, 32), message: 'Код ОКТМО в ссылке имеет неверный формат (ожидается 8 цифр) и был пропущен.' });
        } else if (raw.oktmo === '') {
            clean.oktmo = '';
        }

        if (raw.indicator !== undefined && raw.indicator !== null && String(raw.indicator).trim() !== '') {
            const ind = String(raw.indicator).trim();
            if (SAFE_SLUG_RE.test(ind)) clean.indicator = ind;
        }

        if (raw.year !== undefined && raw.year !== null && String(raw.year).trim() !== '') {
            const yrStr = String(raw.year).trim();
            if (yrStr === 'dem') {
                clean.year = 'dem';
            } else {
                const yrNum = Number(yrStr);
                if (Number.isInteger(yrNum) && yrNum >= 1900 && yrNum <= 2100) clean.year = yrNum;
                else issues.push({ code: 'invalid_year', value: yrStr.slice(0, 16), message: 'Некорректный год в ссылке был сброшен.' });
            }
        }

        if (raw.source !== undefined && ['history', 'terrain', 'landcover', 'custom'].includes(String(raw.source))) {
            clean.source = String(raw.source);
        }

        if (raw.layer !== undefined && raw.layer !== null && String(raw.layer).trim() !== '') {
            const layer = String(raw.layer).trim();
            if (SAFE_SLUG_RE.test(layer)) clean.layer = layer;
        }

        if (raw.period !== undefined && ['spring', 'summer', 'autumn'].includes(String(raw.period))) {
            clean.period = String(raw.period);
        }

        if (raw.mode !== undefined && raw.mode !== null && String(raw.mode).trim() !== '') {
            const mode = String(raw.mode).trim();
            if (SAFE_SLUG_RE.test(mode)) clean.mode = mode;
        }

        if (raw.view !== undefined && ['statistics', 'terrain', 'topo'].includes(String(raw.view))) {
            clean.view = String(raw.view);
        }

        if (raw.tab !== undefined && raw.tab !== null && String(raw.tab).trim() !== '') {
            const tab = String(raw.tab).trim();
            if (SAFE_SLUG_RE.test(tab)) clean.tab = tab;
        }

        if (Array.isArray(raw.center) && raw.center.length === 2) {
            const lon = Number(raw.center[0]);
            const lat = Number(raw.center[1]);
            if (Number.isFinite(lon) && Number.isFinite(lat) && lon >= -180 && lon <= 180 && lat >= -90 && lat <= 90) {
                clean.center = [Number(lon.toFixed(5)), Number(lat.toFixed(5))];
            }
        }

        if (raw.zoom !== undefined && raw.zoom !== null && raw.zoom !== '') {
            const z = Number(raw.zoom);
            if (Number.isFinite(z) && z >= 2 && z <= 19) clean.zoom = Number(z.toFixed(2));
        }

        if (raw.module !== undefined && SAFE_SLUG_RE.test(String(raw.module))) {
            clean.module = String(raw.module);
        }

        if (raw.label !== undefined) {
            const lbl = sanitizeString(raw.label, 120);
            if (lbl) clean.label = lbl;
        }

        if (raw.regionTitle !== undefined) {
            const rt = sanitizeString(raw.regionTitle, 120);
            if (rt) clean.regionTitle = rt;
        }

        if (raw.path !== undefined && typeof raw.path === 'string') {
            const p = raw.path.trim();
            if (p.startsWith('/') && !p.startsWith('//')) clean.path = p.slice(0, 320);
        }

        if (Number.isFinite(Number(raw.updatedAt)) && Number(raw.updatedAt) > 0) {
            clean.updatedAt = Number(raw.updatedAt);
        }

        return { clean, issues };
    }

    function readStorageJson(storage, key) {
        try {
            const raw = storage.getItem(key);
            if (!raw) return null;
            const parsed = JSON.parse(raw);
            return parsed && typeof parsed === 'object' ? parsed : null;
        } catch (_) {
            return null;
        }
    }

    function buildContextUrl(targetPath, ctx = {}, extra = {}) {
        const merged = { ...(ctx || {}), ...(extra || {}) };
        const reg = merged.region;
        const ok = merged.oktmo && /^\d{8}$/.test(String(merged.oktmo)) ? String(merged.oktmo) : '';

        if (targetPath === '/map' || targetPath.startsWith('/map/')) {
            const mapReg = BUILTIN_REGIONS[reg] ? reg : 'rostov';
            const params = new URLSearchParams();
            if (ok) params.set('passport', ok);
            if (merged.centerName) params.set('center', String(merged.centerName));
            const qs = params.toString();
            return `/map/${encodeURIComponent(mapReg)}${qs ? '?' + qs : ''}`;
        }

        const params = new URLSearchParams();
        if (reg && (BUILTIN_REGIONS[reg] || USER_MAP_RE.test(reg))) params.set('region', reg);
        if (ok) params.set('oktmo', ok);

        if (['/analytics', '/timeline', '/studio'].includes(targetPath) && merged.version) params.set('version', String(merged.version));
        if (targetPath === '/analytics') {
            if (merged.tab) params.set('tab', merged.tab);
            if (merged.indicator) params.set('indicator', merged.indicator);
            if (merged.year && merged.year !== 'dem') params.set('year', String(merged.year));
            if (merged.class_id) params.set('class_id', String(merged.class_id));
        } else if (targetPath === '/timeline') {
            if (merged.indicator) params.set('indicator', merged.indicator);
            if (merged.year && merged.year !== 'dem') params.set('year', String(merged.year));
        } else if (targetPath === '/studio') {
            if (merged.source) params.set('source', merged.source);
            if (merged.indicator) params.set('indicator', merged.indicator);
            if (merged.year) params.set('year', String(merged.year));
        } else if (targetPath === '/laboratory') {
            if (merged.layer) params.set('layer', merged.layer);
            if (merged.indicator) params.set('indicator', merged.indicator);
            if (merged.year && merged.year !== 'dem') params.set('year', String(merged.year));
            if (merged.period) params.set('period', merged.period);
            if (merged.mode) params.set('mode', merged.mode);
        } else if (targetPath === '/maps3d') {
            if (merged.view) params.set('view', merged.view);
            if (merged.layer) params.set('layer', merged.layer);
            if (merged.indicator) params.set('indicator', merged.indicator);
            if (merged.year && merged.year !== 'dem') params.set('year', String(merged.year));
        } else if (targetPath === '/remote-sensing') {
            if (merged.period) params.set('period', merged.period);
            if (merged.mode) params.set('mode', merged.mode);
        }

        if (merged.returnUrl) params.set('return', safeReturnUrl(merged.returnUrl));
        const qs = params.toString();
        return `${targetPath}${qs ? '?' + qs : ''}`;
    }

    function showContextBanner(container, notice, options = {}) {
        ensureContextStyles();
        let host = container;
        if (typeof host === 'string') host = document.getElementById(host);
        if (!host) return null;

        let banner = host.querySelector(':scope > .ga-ctx-banner') || (host.classList.contains('ga-ctx-banner') ? host : null);
        if (!notice) {
            if (banner) {
                if (banner === host) { banner.hidden = true; banner.replaceChildren(); }
                else banner.remove();
            }
            return null;
        }

        if (!banner) {
            banner = document.createElement('div');
            banner.className = 'ga-ctx-banner';
            if (options.prepend !== false) host.prepend(banner);
            else host.appendChild(banner);
        }

        const severity = notice.severity || 'warning';
        banner.hidden = false;
        banner.dataset.severity = severity;
        banner.dataset.code = notice.code || 'context_notice';
        banner.setAttribute('role', severity === 'error' ? 'alert' : 'status');
        banner.setAttribute('aria-live', severity === 'error' ? 'assertive' : 'polite');
        banner.replaceChildren();

        const body = document.createElement('div');
        body.className = 'ga-ctx-banner-body';

        if (notice.title) {
            const title = document.createElement('div');
            title.className = 'ga-ctx-banner-title';
            title.textContent = notice.title;
            body.appendChild(title);
        }

        const msg = document.createElement('div');
        msg.textContent = notice.message || '';
        body.appendChild(msg);

        const actions = Array.isArray(notice.actions) ? notice.actions : (Array.isArray(options.actions) ? options.actions : []);
        if (actions.length) {
            const actRow = document.createElement('div');
            actRow.className = 'ga-ctx-banner-actions';
            actions.forEach((act) => {
                if (!act || !act.label) return;
                if (act.href) {
                    const a = document.createElement('a');
                    a.className = 'ga-ctx-banner-link';
                    a.href = act.href;
                    a.textContent = act.label;
                    actRow.appendChild(a);
                } else if (typeof act.onClick === 'function') {
                    const b = document.createElement('button');
                    b.type = 'button';
                    b.className = 'ga-ctx-banner-link';
                    b.textContent = act.label;
                    b.addEventListener('click', act.onClick);
                    actRow.appendChild(b);
                }
            });
            if (actRow.childNodes.length) body.appendChild(actRow);
        }

        const closeBtn = document.createElement('button');
        closeBtn.type = 'button';
        closeBtn.className = 'ga-ctx-banner-close';
        closeBtn.textContent = '✕';
        closeBtn.setAttribute('aria-label', 'Скрыть уведомление о контексте');
        closeBtn.addEventListener('click', () => {
            if (banner === host) { banner.hidden = true; banner.replaceChildren(); }
            else banner.remove();
            if (typeof options.onDismiss === 'function') options.onDismiss();
        });

        banner.append(body, closeBtn);
        if (!options.silent) announce(notice.title ? `${notice.title}. ${notice.message || ''}` : (notice.message || ''));
        return banner;
    }

    const context = {
        BUILTIN_REGIONS,
        DISABLED_REGIONS,
        MODULE_TITLES,
        USER_MAP_RE,
        validate: validateContextPatch,
        buildUrl: buildContextUrl,
        showBanner: showContextBanner,

        isBuiltinRegion(region) {
            return Boolean(region && BUILTIN_REGIONS[String(region).trim().toLowerCase()]);
        },

        isUserMapRegion(region) {
            return Boolean(region && USER_MAP_RE.test(String(region).trim().toLowerCase()));
        },

        regionTitle(region, fallback) {
            const key = String(region || '').trim().toLowerCase();
            if (BUILTIN_REGIONS[key]) return BUILTIN_REGIONS[key];
            if (fallback) return fallback;
            if (USER_MAP_RE.test(key)) return 'Пользовательская карта';
            return key || 'Регион';
        },

        parseUrl(search) {
            const params = new URLSearchParams(search !== undefined ? search : location.search);
            const raw = {};
            const keys = ['region', 'oktmo', 'indicator', 'year', 'source', 'layer', 'period', 'mode', 'view', 'tab'];
            keys.forEach((k) => {
                if (params.has(k) && params.get(k) !== null && params.get(k).trim() !== '') {
                    raw[k] = params.get(k).trim();
                }
            });
            if (!raw.oktmo && params.has('passport') && params.get('passport').trim() !== '') {
                raw.oktmo = params.get('passport').trim();
            }
            return raw;
        },

        readStored(ttlMs = CTX_TTL_MS) {
            const now = Date.now();
            const pick = (storage, src) => {
                const parsed = readStorageJson(storage, CTX_STORAGE_KEY);
                if (!parsed) return null;
                if (parsed.updatedAt && now - Number(parsed.updatedAt) > ttlMs) {
                    return { stale: true, source: src, data: parsed };
                }
                const { clean } = validateContextPatch(parsed);
                return { stale: false, source: src, data: clean };
            };
            const sess = pick(window.sessionStorage, 'session');
            if (sess && !sess.stale && Object.keys(sess.data).length) return sess;
            const loc = pick(window.localStorage, 'local');
            if (loc && !loc.stale && Object.keys(loc.data).length) return loc;
            if (sess?.stale || loc?.stale) return { stale: true, source: sess?.stale ? 'session' : 'local', data: {} };
            return { stale: false, source: 'none', data: {} };
        },

        resolve(moduleId, options = {}) {
            const supported = Array.isArray(options.supportedRegions) ? options.supportedRegions : ['rostov', 'krasnodar'];
            const allowUserMap = Boolean(options.allowUserMap);
            const defaults = { region: 'rostov', ...(options.defaults || {}) };
            const ttlMs = Number.isFinite(options.ttlMs) ? options.ttlMs : CTX_TTL_MS;
            const urlRaw = options.urlParams || this.parseUrl(options.search);
            const urlCheck = validateContextPatch(urlRaw);

            let notice = null;
            let resolvedSource = 'default';
            let base = { ...defaults };

            if (!options.pinned) {
                const stored = this.readStored(ttlMs);
                if (stored.stale && !Object.keys(urlRaw).length) {
                    notice = {
                        code: 'stale_context',
                        severity: 'info',
                        title: 'Сохранённый географический контекст устарел',
                        message: `Загружен регион по умолчанию (${BUILTIN_REGIONS[defaults.region] || defaults.region}).`,
                        fallbackRegion: defaults.region,
                    };
                } else if (stored.data && Object.keys(stored.data).length) {
                    const storedReg = stored.data.region;
                    const storedRegAllowed = !storedReg
                        || supported.includes(storedReg)
                        || (allowUserMap && USER_MAP_RE.test(storedReg));
                    if (storedRegAllowed) {
                        base = { ...base, ...stored.data };
                        resolvedSource = stored.source;
                    } else if (!urlRaw.region) {
                        // Do not carry a custom user_map into builtin-only tools silently; keep default and inform only if user explicitly passed URL.
                        const { region: _dropReg, regionKind: _dropKind, oktmo: _dropOk, ...rest } = stored.data;
                        base = { ...base, ...rest };
                    }
                }
            } else {
                resolvedSource = 'pinned';
            }

            // Apply validated URL overrides (always highest precedence after pinned assignment/project).
            if (Object.keys(urlCheck.clean).length) {
                const reqReg = urlCheck.clean.region;
                if (reqReg && !supported.includes(reqReg) && !(allowUserMap && USER_MAP_RE.test(reqReg))) {
                    const isCustom = USER_MAP_RE.test(reqReg);
                    notice = {
                        code: isCustom ? 'unsupported_user_map' : 'unsupported_region',
                        severity: 'warning',
                        title: isCustom ? 'Модуль недоступен для пользовательской карты' : 'Регион не поддерживается модулем',
                        message: isCustom
                            ? `Инструмент «${MODULE_TITLES[moduleId] || moduleId}» работает только со встроенными регионами (Ростовская область, Краснодарский край). Открыт регион по умолчанию: ${BUILTIN_REGIONS[defaults.region] || defaults.region}.`
                            : `Регион «${reqReg}» не поддерживается в «${MODULE_TITLES[moduleId] || moduleId}». Открыт регион по умолчанию: ${BUILTIN_REGIONS[defaults.region] || defaults.region}.`,
                        requestedRegion: reqReg,
                        fallbackRegion: defaults.region,
                        actions: isCustom ? [{ label: '← Вернуться к пользовательской карте', href: `/region/${encodeURIComponent(reqReg)}` }] : [],
                    };
                    const { region: _r, regionKind: _rk, oktmo: _o, ...otherUrl } = urlCheck.clean;
                    base = { ...base, ...otherUrl, region: defaults.region, regionKind: 'builtin' };
                } else {
                    if (reqReg && reqReg !== base.region) {
                        delete base.oktmo;
                        delete base.label;
                        delete base.path;
                        delete base.regionTitle;
                    }
                    if (urlCheck.clean.oktmo !== undefined && urlCheck.clean.oktmo !== base.oktmo) delete base.label;
                    base = { ...base, ...urlCheck.clean };
                    if (resolvedSource !== 'pinned') resolvedSource = 'url';
                }
            }

            if (urlCheck.issues.length && !notice) {
                const first = urlCheck.issues[0];
                const isDisabled = first.code === 'disabled_region';
                notice = {
                    code: first.code,
                    severity: isDisabled ? 'warning' : 'info',
                    title: isDisabled ? 'Выбранный регион временно недоступен' : 'Параметры перехода скорректированы',
                    message: `${first.message} Используется: ${BUILTIN_REGIONS[base.region] || base.region}.`,
                    requestedRegion: first.region || null,
                    fallbackRegion: base.region,
                };
            }

            if (!supported.includes(base.region) && !(allowUserMap && USER_MAP_RE.test(base.region))) {
                base.region = defaults.region;
                base.regionKind = 'builtin';
            }

            return { context: base, source: resolvedSource, notice };
        },

        save(patch, options = {}) {
            if (!patch || typeof patch !== 'object') return null;
            const { clean } = validateContextPatch(patch);
            if (!Object.keys(clean).length) return null;
            const now = Date.now();
            const prev = readStorageJson(window.sessionStorage, CTX_STORAGE_KEY)
                || readStorageJson(window.localStorage, CTX_STORAGE_KEY)
                || {};
            const merged = { ...prev, ...clean, updatedAt: now };
            const changedRegion = clean.region && clean.region !== prev.region;
            if (changedRegion && clean.oktmo === undefined) delete merged.oktmo;
            if (changedRegion && !clean.regionTitle) delete merged.regionTitle;
            if (changedRegion || merged.oktmo !== prev.oktmo) {
                if (!clean.label) delete merged.label;
                if (!clean.path) delete merged.path;
            }
            try { window.sessionStorage.setItem(CTX_STORAGE_KEY, JSON.stringify(merged)); } catch (_) {}
            try { window.localStorage.setItem(CTX_STORAGE_KEY, JSON.stringify(merged)); } catch (_) {}

            if (!options.skipRecent && merged.region) {
                try {
                    const list = readStorageJson(window.localStorage, CTX_RECENT_KEY);
                    const prevList = Array.isArray(list) ? list : [];
                    const mod = merged.module || options.module || 'map';
                    const entryPath = merged.path || options.path || (location.pathname + location.search);
                    const entry = {
                        module: mod,
                        moduleTitle: MODULE_TITLES[mod] || mod,
                        path: safeReturnUrl(entryPath),
                        region: merged.region,
                        regionKind: merged.regionKind || (USER_MAP_RE.test(merged.region) ? 'user_map' : 'builtin'),
                        regionTitle: this.regionTitle(merged.region, merged.regionTitle),
                        oktmo: merged.oktmo || '',
                        indicator: merged.indicator || '',
                        year: merged.year || '',
                        layer: merged.layer || '',
                        label: merged.label || '',
                        updatedAt: now,
                    };
                    const dedupKey = `${entry.module}|${entry.region}|${entry.oktmo}|${entry.indicator}`;
                    const filtered = prevList.filter((it) => it && `${it.module}|${it.region}|${it.oktmo || ''}|${it.indicator || ''}` !== dedupKey);
                    filtered.unshift(entry);
                    window.localStorage.setItem(CTX_RECENT_KEY, JSON.stringify(filtered.slice(0, CTX_MAX_RECENT)));
                } catch (_) {}
            }
            if (typeof window.CustomEvent === 'function')
                window.dispatchEvent(new CustomEvent('geoatlas:place', {detail:merged}));
            return merged;
        },

        getRecent(limit = 6, ttlMs = CTX_TTL_MS) {
            const list = readStorageJson(window.localStorage, CTX_RECENT_KEY);
            if (!Array.isArray(list)) return [];
            const now = Date.now();
            return list
                .filter((it) => it && typeof it === 'object' && it.region && (!it.updatedAt || now - Number(it.updatedAt) <= ttlMs))
                .slice(0, limit);
        },

        clearRecent() {
            try { window.localStorage.removeItem(CTX_RECENT_KEY); } catch (_) {}
            try { window.sessionStorage.removeItem(CTX_STORAGE_KEY); } catch (_) {}
            try { window.localStorage.removeItem(CTX_STORAGE_KEY); } catch (_) {}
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
        const isUserMap = USER_MAP_RE.test(reg);
        const ctxExtra = {
            region: reg,
            oktmo: item.oktmo || '',
            indicator: options.indicator || item.indicator || '',
            year: options.year || item.year || '',
            layer: options.layer || item.layer || '',
            source: options.source || item.sourceKind || '',
        };
        if (isBuiltin) {
            const links = [];
            if (caps.passport && item.oktmo) links.push([buildContextUrl(`/map/${reg}`, ctxExtra), '📋 Паспорт']);
            if (caps.analytics && item.oktmo) links.push([buildContextUrl('/analytics', ctxExtra), '📊 Статистика']);
            if (caps.timeline) links.push([buildContextUrl('/timeline', ctxExtra), '⏳ Динамика']);
            if (caps.studio) links.push([buildContextUrl('/studio', ctxExtra), '🎨 Map Studio']);
            if (caps.laboratory) links.push([buildContextUrl('/laboratory', ctxExtra), '🧪 Лаборатория']);
            if (caps.terrain3d && item.oktmo) links.push([buildContextUrl('/maps3d', { ...ctxExtra, view: 'terrain' }), '🏔️ 3D-рельеф']);
            if (caps.remoteSensing) links.push([buildContextUrl('/remote-sensing', ctxExtra), '🛰️ Спутник']);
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
        } else if (isUserMap) {
            ensureContextStyles();
            const supportedLabels = [];
            if (caps.practicum) supportedLabels.push('Практикум на карте');
            if (caps.statistics) supportedLabels.push('Подключённая статистика');
            const note = document.createElement('div');
            note.className = 'ga-ws-card-note';
            note.textContent = supportedLabels.length
                ? `Пользовательская карта: доступны ${supportedLabels.join(', ')}. Модули встроенных регионов (паспорта, Map Studio, Атлас во времени, 3D DEM, Sentinel-2, Лаборатория) не поддерживаются для импортированной геометрии.`
                : 'Пользовательская карта: доступны просмотр, поиск и базовые слои. Модули встроенных регионов (паспорта, Map Studio, Атлас во времени, 3D DEM, Sentinel-2, Лаборатория) не поддерживаются для импортированной геометрии.';
            container.appendChild(note);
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
        context,
        showContextBanner,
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
