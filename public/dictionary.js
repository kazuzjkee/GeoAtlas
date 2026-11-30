(function () {
    'use strict';

    const FAV_KEY = 'geoatlas_dict_favorites';
    const RECENT_KEY = 'geoatlas_dict_recent';
    const FLASH_KEY = 'geoatlas_flashcards_v2';
    let activeFlashOwnerId = null;
    const flashStorageKey = () => `${FLASH_KEY}:${activeFlashOwnerId ? `user:${activeFlashOwnerId}` : 'guest'}`;

    let dictData = { metadata: {}, categories: [], terms: [] };
    let termsBySlug = new Map();
    let activeCategory = 'all';
    let activeLetter = '';
    let onlyFavorites = false;

    function escapeHtml(str) {
        return String(str ?? '')
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;');
    }

    function normalizeText(str) {
        return String(str ?? '')
            .toLowerCase()
            .replace(/ё/g, 'е')
            .replace(/[^a-zа-я0-9\s-]/gi, ' ')
            .replace(/\s+/g, ' ')
            .trim();
    }

    function stemRuToken(tok) {
        if (tok.length <= 4) return tok;
        return tok.replace(/(ами|ями|ого|его|ому|ему|ыми|ими|ах|ях|ов|ев|ей|ом|ем|ою|ею|ия|ие|ию|ии|ой|ый|ий|ая|яя|ое|ее|ые|ие|ы|и|а|я|у|ю|е|о)$/i, '');
    }

    function getFavorites() {
        try {
            const arr = JSON.parse(localStorage.getItem(FAV_KEY) || '[]');
            return Array.isArray(arr) ? arr : [];
        } catch (e) { return []; }
    }

    function saveFavorites(arr) {
        try { localStorage.setItem(FAV_KEY, JSON.stringify(arr)); } catch (e) {}
    }

    function getRecent() {
        try {
            const arr = JSON.parse(localStorage.getItem(RECENT_KEY) || '[]');
            return Array.isArray(arr) ? arr : [];
        } catch (e) { return []; }
    }

    function pushRecent(slug) {
        const list = getRecent().filter(s => s !== slug);
        list.unshift(slug);
        try { localStorage.setItem(RECENT_KEY, JSON.stringify(list.slice(0, 8))); } catch (e) {}
    }

    function scoreTerm(term, rawQuery) {
        const q = normalizeText(rawQuery);
        if (!q) return 1;

        const titleN = normalizeText(term.title);
        const synN = (term.synonyms || []).map(normalizeText);
        const kwN = (term.keywords || []).map(normalizeText);
        const defsN = normalizeText(`${term.short_def} ${term.academic_def} ${term.simple_explanation} ${term.example}`);

        if (titleN === q) return 1000;
        if (titleN.startsWith(q)) return 600;
        if (titleN.includes(q)) return 400;
        if (synN.some(s => s === q || s.includes(q))) return 280;
        if (kwN.some(k => k === q || k.includes(q))) return 200;
        if (defsN.includes(q)) return 100;

        // Multi-word / stem matching for Russian word forms
        const qTokens = q.split(' ').filter(Boolean).map(stemRuToken);
        if (qTokens.length > 0) {
            const titleStems = titleN.split(' ').map(stemRuToken).join(' ');
            const allText = `${titleN} ${synN.join(' ')} ${kwN.join(' ')} ${defsN}`;
            const allStems = allText.split(' ').map(stemRuToken).join(' ');
            if (qTokens.every(t => titleStems.includes(t))) return 320;
            if (qTokens.every(t => allStems.includes(t))) return 70;
        }
        return 0;
    }

    function renderCategories() {
        const box = document.getElementById('dict-categories');
        if (!box) return;
        const cats = dictData.categories || [];
        box.innerHTML = cats.map(c => `
            <button type="button" class="cat-card ${activeCategory === c.id ? 'active' : ''}" onclick="selectDictCategory('${escapeHtml(c.id)}')">
                <div class="cat-head">
                    <span style="font-weight:800;font-size:15px;">${escapeHtml(c.icon)} ${escapeHtml(c.name)}</span>
                    <span class="cat-count">${c.count}</span>
                </div>
                <div style="font-size:12.5px;color:var(--text-muted);">${escapeHtml(c.description)}</div>
            </button>
        `).join('');
    }

    function renderAlphaBar() {
        const bar = document.getElementById('dict-alpha-bar');
        if (!bar) return;
        const letters = Array.from(new Set(
            (dictData.terms || []).map(t => (t.title || '').trim().charAt(0).toUpperCase().replace('Ё', 'Е')).filter(Boolean)
        )).sort((a, b) => a.localeCompare(b, 'ru'));
        bar.innerHTML = `<button type="button" class="alpha-btn ${activeLetter === '' ? 'active' : ''}" onclick="selectDictLetter('')">Все</button>` +
            letters.map(l => `<button type="button" class="alpha-btn ${activeLetter === l ? 'active' : ''}" onclick="selectDictLetter('${escapeHtml(l)}')">${escapeHtml(l)}</button>`).join('');
    }

    function renderPersonalBars() {
        const wrap = document.getElementById('dict-personal-bars');
        const favWrap = document.getElementById('dict-favorites-wrap');
        const favList = document.getElementById('dict-favorites-list');
        const recWrap = document.getElementById('dict-recent-wrap');
        const recList = document.getElementById('dict-recent-list');
        if (!wrap) return;

        const favs = getFavorites().map(s => termsBySlug.get(s)).filter(Boolean);
        const recs = getRecent().map(s => termsBySlug.get(s)).filter(Boolean);

        if (favs.length === 0 && recs.length === 0) {
            wrap.style.display = 'none';
            return;
        }
        wrap.style.display = 'block';
        if (favWrap && favList) {
            favWrap.style.display = favs.length ? 'block' : 'none';
            favList.innerHTML = favs.map(t => `<button type="button" class="chip" onclick="openDictArticle('${escapeHtml(t.slug)}')">⭐ ${escapeHtml(t.title)}</button>`).join('');
        }
        if (recWrap && recList) {
            recWrap.style.display = recs.length ? 'block' : 'none';
            recList.innerHTML = recs.map(t => `<button type="button" class="chip" onclick="openDictArticle('${escapeHtml(t.slug)}')">${escapeHtml(t.title)}</button>`).join('');
        }
    }

    function renderDictTerms() {
        const searchEl = document.getElementById('dict-search');
        const grid = document.getElementById('dict-terms-grid');
        const empty = document.getElementById('dict-empty-state');
        const countEl = document.getElementById('dict-count-label');
        const clearBtn = document.getElementById('dict-clear-btn');
        const sortSel = document.getElementById('dict-sort-select');
        if (!grid) return;

        const q = searchEl ? searchEl.value.trim() : '';
        if (clearBtn) clearBtn.style.display = (q || activeCategory !== 'all' || activeLetter || onlyFavorites) ? 'inline-flex' : 'none';

        const favSet = new Set(getFavorites());
        let results = [];
        for (const t of (dictData.terms || [])) {
            if (activeCategory !== 'all' && t.category !== activeCategory) continue;
            if (onlyFavorites && !favSet.has(t.slug)) continue;
            if (activeLetter) {
                const first = (t.title || '').trim().charAt(0).toUpperCase().replace('Ё', 'Е');
                if (first !== activeLetter) continue;
            }
            const sc = scoreTerm(t, q);
            if (q && sc <= 0) continue;
            results.push({ term: t, score: sc });
        }

        const sortMode = sortSel ? sortSel.value : 'relevance';
        if (q && sortMode === 'relevance') {
            results.sort((a, b) => b.score - a.score || a.term.title.localeCompare(b.term.title, 'ru'));
        } else {
            results.sort((a, b) => a.term.title.localeCompare(b.term.title, 'ru'));
        }

        if (countEl) countEl.textContent = `Найдено терминов: ${results.length}`;

        if (results.length === 0) {
            grid.innerHTML = '';
            if (empty) empty.style.display = 'block';
            return;
        }
        if (empty) empty.style.display = 'none';

        grid.innerHTML = results.map(({ term: t }) => `
            <article class="term-card" onclick="openDictArticle('${escapeHtml(t.slug)}')">
                <div>
                    <div class="term-card-cat">${escapeHtml(t.category_name)}</div>
                    <h2 class="term-card-title">${escapeHtml(t.title)}</h2>
                    <p class="term-card-def">${escapeHtml(t.short_def)}</p>
                </div>
                <div style="display:flex;justify-content:space-between;align-items:center;font-size:12px;color:var(--text-light);">
                    <span>${favSet.has(t.slug) ? '⭐ В избранном' : 'Открыть статью →'}</span>
                    ${t.formula ? '<span>📐 Формула</span>' : ''}
                </div>
            </article>
        `).join('');
    }
    window.renderDictTerms = renderDictTerms;

    function updateAutocomplete() {
        const searchEl = document.getElementById('dict-search');
        const listEl = document.getElementById('dict-autocomplete');
        if (!searchEl || !listEl) return;
        const q = searchEl.value.trim();
        if (!q || q.length < 2) {
            listEl.style.display = 'none';
            listEl.innerHTML = '';
            return;
        }
        const matches = (dictData.terms || [])
            .map(t => ({ t, s: scoreTerm(t, q) }))
            .filter(x => x.s > 0)
            .sort((a, b) => b.s - a.s)
            .slice(0, 7);

        if (matches.length === 0) {
            listEl.style.display = 'none';
            return;
        }
        listEl.innerHTML = matches.map(({ t }) => `
            <div class="autocomplete-item" role="option" onclick="openDictArticle('${escapeHtml(t.slug)}')">
                <div>
                    <strong>${escapeHtml(t.title)}</strong>
                    <div style="font-size:12px;color:var(--text-light);">${escapeHtml(t.category_name)}</div>
                </div>
                <span style="font-size:12px;color:var(--primary);">Открыть →</span>
            </div>
        `).join('');
        listEl.style.display = 'block';
    }

    window.selectDictCategory = function (catId) {
        activeCategory = (activeCategory === catId) ? 'all' : catId;
        renderCategories();
        renderDictTerms();
    };

    window.selectDictLetter = function (letter) {
        activeLetter = letter;
        renderAlphaBar();
        renderDictTerms();
    };

    window.toggleFavFilter = function () {
        onlyFavorites = !onlyFavorites;
        const btn = document.getElementById('dict-fav-filter-btn');
        if (btn) btn.classList.toggle('btn-primary', onlyFavorites);
        renderDictTerms();
    };

    window.resetDictFilters = function () {
        const searchEl = document.getElementById('dict-search');
        if (searchEl) searchEl.value = '';
        activeCategory = 'all';
        activeLetter = '';
        onlyFavorites = false;
        const btn = document.getElementById('dict-fav-filter-btn');
        if (btn) btn.classList.remove('btn-primary');
        renderCategories();
        renderAlphaBar();
        renderDictTerms();
        updateAutocomplete();
    };

    function getSimilarTerms(term) {
        const relSet = new Set(term.related || []);
        const kwSet = new Set((term.keywords || []).map(k => k.toLowerCase()));
        return (dictData.terms || [])
            .filter(other => other.slug !== term.slug && !relSet.has(other.slug))
            .map(other => {
                let score = other.category === term.category ? 2 : 0;
                for (const k of (other.keywords || [])) {
                    if (kwSet.has(k.toLowerCase())) score += 3;
                }
                return { other, score };
            })
            .filter(x => x.score > 0)
            .sort((a, b) => b.score - a.score)
            .slice(0, 6)
            .map(x => x.other);
    }

    function renderArticle(slug) {
        const catView = document.getElementById('dict-catalog-view');
        const artView = document.getElementById('dict-article-view');
        if (!catView || !artView) return;

        const term = termsBySlug.get(slug);
        catView.style.display = 'none';
        artView.style.display = 'block';

        if (!term) {
            artView.innerHTML = `
                <div class="empty-state">
                    <h2>Термин «${escapeHtml(slug)}» не найден</h2>
                    <p>Возможно, адрес изменён или введён неверный идентификатор.</p>
                    <button type="button" class="btn btn-primary" onclick="backToDictionary()">← Вернуться к словарю</button>
                </div>
            `;
            return;
        }

        pushRecent(term.slug);
        markTermViewed(term.slug);
        renderPersonalBars();

        const isFav = getFavorites().includes(term.slug);
        const relTerms = (term.related || []).map(s => termsBySlug.get(s)).filter(Boolean);
        const simTerms = getSimilarTerms(term);
        const mapLinks = Array.isArray(term.map_links) ? term.map_links : [];
        const analyticsLinks = mapLinks.filter(m => m.type === 'analytics_indicator' || m.type === 'land_cover');
        const cartoLinks = mapLinks.filter(m => m.type === 'quiz_map');

        artView.innerHTML = `
            <div class="breadcrumbs" aria-label="Хлебные крошки">
                <a href="/">Главная</a> <span>/</span>
                <a href="/dictionary" onclick="event.preventDefault(); backToDictionary();">Словарь</a> <span>/</span>
                <a href="/dictionary" onclick="event.preventDefault(); backToDictionary('${escapeHtml(term.category)}');">${escapeHtml(term.category_name)}</a> <span>/</span>
                <strong>${escapeHtml(term.title)}</strong>
            </div>

            <article class="article-card">
                <div style="display:flex;justify-content:space-between;align-items:flex-start;flex-wrap:wrap;gap:12px;">
                    <div>
                        <span class="eyebrow">${escapeHtml(term.category_name)}</span>
                        <h1 class="page-title" style="margin-bottom:4px;">${escapeHtml(term.title)}</h1>
                        ${term.synonyms && term.synonyms.length ? `<div style="font-size:13px;color:var(--text-light);">Синонимы: ${term.synonyms.map(escapeHtml).join(', ')}</div>` : ''}
                    </div>
                    <div style="display:flex;gap:8px;flex-wrap:wrap;">
                        <button type="button" class="btn btn-primary" onclick="openFlashcardsMode('${escapeHtml(term.slug)}')">🧠 Запомнить термин</button>
                        <button type="button" class="btn ${isFav ? 'btn-primary' : ''}" id="article-fav-btn" onclick="toggleArticleFav('${escapeHtml(term.slug)}')">
                            ${isFav ? '⭐ В избранном' : '☆ В избранное'}
                        </button>
                        <button type="button" class="btn" id="article-copy-btn" onclick="copyArticleLink('${escapeHtml(term.slug)}')">🔗 Скопировать ссылку</button>
                        <button type="button" class="btn" onclick="backToDictionary()">← Вернуться к словарю</button>
                    </div>
                </div>

                <div class="article-section">
                    <h3>Кратко</h3>
                    <p style="margin:0 0 8px;font-weight:600;">${escapeHtml(term.short_def)}</p>
                    <p style="margin:0;color:var(--text-muted);"><strong>Простыми словами:</strong> ${escapeHtml(term.simple_explanation)}</p>
                </div>

                <div class="article-section">
                    <h3>Подробно (академическое определение)</h3>
                    <p style="margin:0;">${escapeHtml(term.academic_def)}</p>
                </div>

                <div class="article-section">
                    <h3>На практике</h3>
                    <p style="margin:0 0 8px;"><strong>Применение:</strong> ${escapeHtml(term.practical_use)}</p>
                    <p style="margin:0 0 8px;"><strong>Пример в географии:</strong> ${escapeHtml(term.example)}</p>
                    ${term.formula ? `<div><strong>Формула:</strong> <span class="formula-box">${escapeHtml(term.formula)}</span></div>` : ''}
                    ${term.units ? `<div style="margin-top:6px;"><strong>Единицы измерения:</strong> <code>${escapeHtml(term.units)}</code></div>` : ''}
                </div>

                ${mapLinks.length ? `
                <div class="article-section">
                    <h3>🗺️ Изучить на карте</h3>
                    <div class="chip-row" style="margin-bottom:${analyticsLinks.length ? '10px' : '0'};">
                        ${cartoLinks.map(m => `<a href="${escapeHtml(m.url)}" class="btn btn-sm">${escapeHtml(m.label)} →</a>`).join('')}
                        ${!cartoLinks.length ? `<a href="/analytics" class="btn btn-sm">Открыть интерактивную аналитику →</a>` : ''}
                    </div>
                    ${analyticsLinks.length ? `
                    <div style="margin-top:8px;">
                        <strong style="font-size:13px;">📊 Посмотреть статистику и сравнить территории:</strong>
                        <div class="chip-row" style="margin-top:6px;">
                            ${analyticsLinks.map(m => `<a href="${escapeHtml(m.url)}" class="btn btn-sm btn-primary">${escapeHtml(m.label)} →</a>`).join('')}
                        </div>
                    </div>` : ''}
                </div>` : ''}

                ${(relTerms.length || simTerms.length) ? `
                <div class="article-section">
                    <h3>Тематическая подборка и взаимосвязи</h3>
                    <div style="font-size:12.5px;color:var(--text-muted);margin-bottom:8px;">
                        Раздел: <strong>${escapeHtml(term.category_name)}</strong> → <strong>${escapeHtml(term.title)}</strong>
                    </div>
                    ${relTerms.length ? `
                    <div style="margin-bottom:8px;">
                        <strong style="font-size:12px;color:var(--text-light);">Связанные понятия:</strong>
                        <div class="chip-row" style="margin-top:4px;">
                            ${relTerms.map(r => `<a href="/dictionary/${escapeHtml(r.slug)}" class="chip" onclick="event.preventDefault(); openDictArticle('${escapeHtml(r.slug)}');">${escapeHtml(r.title)}</a>`).join('')}
                        </div>
                    </div>` : ''}
                    ${simTerms.length ? `
                    <div>
                        <strong style="font-size:12px;color:var(--text-light);">Похожие и часто сопоставляемые термины:</strong>
                        <div class="chip-row" style="margin-top:4px;">
                            ${simTerms.map(s => `<a href="/dictionary/${escapeHtml(s.slug)}" class="chip" onclick="event.preventDefault(); openDictArticle('${escapeHtml(s.slug)}');">${escapeHtml(s.title)}</a>`).join('')}
                        </div>
                    </div>` : ''}
                </div>` : ''}

                <div class="article-section">
                    <h3>Источники и литература</h3>
                    <ul style="margin:0;padding-left:18px;font-size:13.5px;color:var(--text-muted);">
                        ${(term.sources || []).map(src => `<li>${escapeHtml(src)}</li>`).join('')}
                    </ul>
                </div>
            </article>
        `;
        document.title = `${term.title} — Географический словарь GeoAtlas`;
        window.scrollTo({ top: 0, behavior: 'smooth' });
    }

    window.openDictArticle = function (slug, pushHist = true) {
        const listEl = document.getElementById('dict-autocomplete');
        if (listEl) listEl.style.display = 'none';
        if (pushHist) {
            history.pushState({ slug }, '', `/dictionary/${encodeURIComponent(slug)}`);
        }
        renderArticle(slug);
    };

    window.backToDictionary = function (catId) {
        const catView = document.getElementById('dict-catalog-view');
        const artView = document.getElementById('dict-article-view');
        const fcView = document.getElementById('dict-flashcards-view');
        if (catView) catView.style.display = 'block';
        if (artView) artView.style.display = 'none';
        if (fcView) fcView.style.display = 'none';
        if (catId) {
            activeCategory = catId;
            renderCategories();
            renderDictTerms();
        }
        document.title = 'Географический словарь — GeoAtlas ЮФУ';
        history.pushState({}, '', '/dictionary');
    };

    window.toggleArticleFav = function (slug) {
        const favs = getFavorites();
        const idx = favs.indexOf(slug);
        if (idx >= 0) favs.splice(idx, 1);
        else favs.unshift(slug);
        saveFavorites(favs);
        renderArticle(slug);
        renderDictTerms();
    };

    window.copyArticleLink = async function (slug) {
        const url = `${window.location.origin}/dictionary/${encodeURIComponent(slug)}`;
        const btn = document.getElementById('article-copy-btn');
        try {
            await navigator.clipboard.writeText(url);
            if (btn) btn.textContent = '✓ Ссылка скопирована';
        } catch (e) {
            if (btn) btn.textContent = url;
        }
        setTimeout(() => { if (btn) btn.textContent = '🔗 Скопировать ссылку'; }, 2200);
    };

    function handleInitialRoute() {
        const path = window.location.pathname.replace(/\/+$/, '');
        const match = path.match(/^\/dictionary\/([^/]+)$/);
        if (match && match[1]) {
            renderArticle(decodeURIComponent(match[1]));
            return;
        }
        const params = new URLSearchParams(window.location.search);
        const q = params.get('q');
        const cat = params.get('category');
        const searchEl = document.getElementById('dict-search');
        if (q && searchEl) searchEl.value = q;
        if (cat && (dictData.categories || []).some(c => c.id === cat)) {
            activeCategory = cat;
            renderCategories();
        }
        renderDictTerms();
    }

    async function initDictionary() {
        try {
            const res = await fetch('/public/dictionary.json');
            dictData = await res.json();
            termsBySlug = new Map((dictData.terms || []).map(t => [t.slug, t]));
        } catch (e) {
            const countEl = document.getElementById('dict-count-label');
            if (countEl) countEl.textContent = 'Не удалось загрузить базу словаря.';
            return;
        }

        renderCategories();
        renderAlphaBar();
        renderPersonalBars();

        const searchEl = document.getElementById('dict-search');
        if (searchEl) {
            searchEl.addEventListener('input', () => {
                updateAutocomplete();
                renderDictTerms();
            });
            document.addEventListener('click', (e) => {
                const listEl = document.getElementById('dict-autocomplete');
                if (listEl && !e.target.closest('.search-wrap')) listEl.style.display = 'none';
            });
        }

        window.addEventListener('popstate', () => {
            const path = window.location.pathname.replace(/\/+$/, '');
            const match = path.match(/^\/dictionary\/([^/]+)$/);
            if (match && match[1]) {
                renderArticle(decodeURIComponent(match[1]));
            } else {
                const catView = document.getElementById('dict-catalog-view');
                const artView = document.getElementById('dict-article-view');
                if (catView) catView.style.display = 'block';
                if (artView) artView.style.display = 'none';
                renderDictTerms();
            }
        });

        handleInitialRoute();
        syncGuestFlashcardsIfAuth();
        const urlParams = new URLSearchParams(window.location.search);
        if (urlParams.get('mode') === 'flashcards') {
            openFlashcardsMode();
        }
    }

    // ==================== FLASHCARDS & TERM PROGRESS ====================
    let fcStateMap = {};
    let fcQueue = [];
    let fcIdx = 0;
    let fcFlipped = false;
    let fcCatFilter = 'all';
    let fcOnlyHard = false;

    function loadLocalFlashcards() {
        try {
            const obj = JSON.parse(localStorage.getItem(flashStorageKey()) || '{}');
            return (obj && typeof obj === 'object') ? obj : {};
        } catch (e) { return {}; }
    }

    function saveLocalFlashcards(map) {
        try { localStorage.setItem(flashStorageKey(), JSON.stringify(map)); } catch (e) {}
    }

    function markTermViewed(slug) {
        fcStateMap = loadLocalFlashcards();
        if (!fcStateMap[slug]) {
            fcStateMap[slug] = { term_slug: slug, viewed: true, card_status: 'none', repetitions: 0, next_review_at: null };
        } else {
            fcStateMap[slug].viewed = true;
        }
        saveLocalFlashcards(fcStateMap);
        fetch('/api/student/terms/progress', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ term_slug: slug, viewed: true }),
        }).catch(() => {});
    }

    async function syncGuestFlashcardsIfAuth() {
        try {
            const identity = await fetch('/api/auth/me');
            if (!identity.ok) {
                activeFlashOwnerId = null;
                fcStateMap = loadLocalFlashcards();
                return;
            }
            const account = (await identity.json()).user;
            activeFlashOwnerId = Number(account?.id) || null;
            fcStateMap = loadLocalFlashcards();
            const items = Object.values(fcStateMap).map(item => ({ ...item, owner_id: activeFlashOwnerId }));
            const res = items.length
                ? await fetch('/api/student/terms/sync', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ items }),
                })
                : await fetch('/api/student/terms/progress');
            if (res.ok) {
                const data = await res.json();
                if (data.items) {
                    fcStateMap = { ...fcStateMap, ...data.items };
                    saveLocalFlashcards(fcStateMap);
                }
            }
        } catch (e) {}
    }

    window.addEventListener('storage', (event) => {
        if (event.key === 'sfeduStudent') {
            activeFlashOwnerId = null;
            fcStateMap = {};
            syncGuestFlashcardsIfAuth();
        }
    });

    window.openFlashcardsMode = function (focusSlug) {
        const catView = document.getElementById('dict-catalog-view');
        const artView = document.getElementById('dict-article-view');
        const fcView = document.getElementById('dict-flashcards-view');
        if (!fcView) return;
        if (catView) catView.style.display = 'none';
        if (artView) artView.style.display = 'none';
        fcView.style.display = 'block';

        fcStateMap = loadLocalFlashcards();
        buildFlashcardsQueue(focusSlug);
        renderFlashcardView();
    };

    function buildFlashcardsQueue(focusSlug) {
        const now = Date.now() / 1000;
        let pool = (dictData.terms || []).slice();
        if (fcCatFilter !== 'all') pool = pool.filter(t => t.category === fcCatFilter);
        if (fcOnlyHard) {
            pool = pool.filter(t => {
                const st = fcStateMap[t.slug];
                return st && (st.card_status === 'repeat' || (st.next_review_at && st.next_review_at <= now));
            });
        }
        pool.sort((a, b) => {
            if (focusSlug && a.slug === focusSlug) return -1;
            if (focusSlug && b.slug === focusSlug) return 1;
            const sa = fcStateMap[a.slug]?.card_status === 'repeat' ? 0 : 1;
            const sb = fcStateMap[b.slug]?.card_status === 'repeat' ? 0 : 1;
            return sa - sb;
        });
        fcQueue = pool;
        fcIdx = 0;
        fcFlipped = false;
    }

    window.onFlashcardFilterChange = function () {
        const catSel = document.getElementById('fc-cat-select');
        const hardChk = document.getElementById('fc-hard-only');
        fcCatFilter = catSel ? catSel.value : 'all';
        fcOnlyHard = hardChk ? hardChk.checked : false;
        buildFlashcardsQueue();
        renderFlashcardView();
    };

    window.flipFlashcard = function () {
        fcFlipped = !fcFlipped;
        renderFlashcardView();
    };

    window.rateFlashcard = function (status) {
        const t = fcQueue[fcIdx];
        if (!t) return;
        const now = Date.now() / 1000;
        const cur = fcStateMap[t.slug] || { term_slug: t.slug, viewed: true, card_status: 'none', repetitions: 0 };
        const reps = status === 'known' ? (Number(cur.repetitions || 0) + 1) : 0;
        const nextSec = status === 'repeat' ? 600 : ([1, 3, 7, 14][Math.min(3, Math.max(0, reps - 1))] * 86400);
        fcStateMap[t.slug] = {
            ...cur,
            owner_id: activeFlashOwnerId,
            card_status: status,
            repetitions: reps,
            last_reviewed_at: now,
            next_review_at: now + nextSec,
        };
        saveLocalFlashcards(fcStateMap);
        fetch('/api/student/terms/progress', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ term_slug: t.slug, viewed: true, card_status: status, event_id: crypto.randomUUID() }),
        }).catch(() => {});

        fcIdx = (fcIdx + 1) % Math.max(1, fcQueue.length);
        fcFlipped = false;
        renderFlashcardView();
    };

    window.nextFlashcard = function () {
        if (!fcQueue.length) return;
        fcIdx = (fcIdx + 1) % fcQueue.length;
        fcFlipped = false;
        renderFlashcardView();
    };

    function renderFlashcardView() {
        const fcView = document.getElementById('dict-flashcards-view');
        if (!fcView) return;
        const cats = (dictData.categories || []).map(c =>
            `<option value="${escapeHtml(c.id)}" ${fcCatFilter === c.id ? 'selected' : ''}>${escapeHtml(c.name)}</option>`
        ).join('');
        const t = fcQueue[fcIdx];
        const st = t ? (fcStateMap[t.slug] || {}) : {};
        const statusBadge = st.card_status === 'repeat' ? '🔄 Нужно повторить' : (st.card_status === 'known' ? `✅ Знаю (повт.: ${st.repetitions || 1})` : '🆕 Новая');

        fcView.innerHTML = `
            <div class="article-card">
                <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:10px;margin-bottom:14px;">
                    <div>
                        <span class="eyebrow">Самооценка и интервальное повторение</span>
                        <h2 style="margin:0;">🃏 Карточки для повторения</h2>
                    </div>
                    <button type="button" class="btn" onclick="backToDictionary()">← Вернуться к словарю</button>
                </div>
                <div style="display:flex;gap:10px;flex-wrap:wrap;align-items:center;margin-bottom:16px;">
                    <select id="fc-cat-select" class="btn" onchange="onFlashcardFilterChange()">
                        <option value="all">Все категории</option>
                        ${cats}
                    </select>
                    <label style="display:inline-flex;align-items:center;gap:6px;font-size:13px;font-weight:600;cursor:pointer;">
                        <input type="checkbox" id="fc-hard-only" ${fcOnlyHard ? 'checked' : ''} onchange="onFlashcardFilterChange()">
                        Только требующие повторения
                    </label>
                    <span style="margin-left:auto;font-size:13px;color:var(--text-light);font-weight:700;">${fcQueue.length ? `${fcIdx + 1} / ${fcQueue.length}` : '0 / 0'}</span>
                </div>
                ${t ? `
                <div onclick="flipFlashcard()" tabindex="0" role="button" aria-label="Перевернуть карточку" style="padding:28px 22px;border-radius:16px;background:var(--bg-sunken);border:1.5px solid var(--border);cursor:pointer;text-align:center;min-height:200px;display:flex;flex-direction:column;justify-content:center;gap:10px;">
                    <div style="font-size:12px;color:var(--text-light);font-weight:700;">${escapeHtml(t.category_name)} · ${statusBadge}</div>
                    <h3 style="margin:0;font-size:24px;">${escapeHtml(t.title)}</h3>
                    ${fcFlipped ? `
                        <p style="margin:8px 0 0;font-size:15px;font-weight:600;">${escapeHtml(t.short_def)}</p>
                        <p style="margin:0;font-size:13.5px;color:var(--text-muted);">${escapeHtml(t.simple_explanation)}</p>
                        <div style="font-size:12.5px;color:var(--text-light);">Пример: ${escapeHtml(t.example)}</div>
                    ` : '<div style="font-size:13px;color:var(--primary);font-weight:600;">Нажмите на карточку, чтобы открыть определение</div>'}
                </div>
                <div style="display:flex;gap:10px;justify-content:center;flex-wrap:wrap;margin-top:16px;">
                    <button type="button" class="btn" onclick="flipFlashcard()">🔄 Перевернуть</button>
                    <button type="button" class="btn" style="border-color:#F59E0B;color:#D97706;" onclick="rateFlashcard('repeat')">🔄 Нужно повторить</button>
                    <button type="button" class="btn btn-primary" onclick="rateFlashcard('known')">✅ Знаю</button>
                    <button type="button" class="btn" onclick="nextFlashcard()">Пропустить →</button>
                </div>` : '<div class="empty-state">Нет карточек для выбранного фильтра. Снимите фильтр «Только требующие повторения» или выберите другую категорию.</div>'}
                <p style="margin:14px 0 0;font-size:12px;color:var(--text-light);text-align:center;">
                    Примечание: карточки предназначены для самооценки и интервального повторения; объективное подтверждение освоения фиксируется в практических заданиях и тестах.
                </p>
            </div>
        `;
    }

    document.addEventListener('DOMContentLoaded', initDictionary);
})();
