(function () {
    'use strict';

    let pracTasks = [];
    let pracIdx = 0;
    let pracMap = null;
    let pracTileLayer = null;
    let pracGeoLayer = null;
    let regionBundle = null;
    const regionGeometry = new Map();
    const pendingGeometry = new Map();
    let taskRequest = null;
    let loadSequence = 0;
    let selectedAnswer = '';
    let selectedName = '';
    let currentSubmissionId = '';
    const answeredMap = new Map();
    const MUNICIPAL_COLOR = '#93C5FD';
    const SELECTED_COLOR = '#2563EB';
    const ESRI_ATTR = 'Tiles &copy; <a href="https://www.esri.com/" target="_blank" rel="noopener noreferrer">Esri</a>';

    function escapeHtml(s) {
        return String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
    }

    function currentTileStyle() {
        return document.documentElement.getAttribute('data-theme') === 'dark' ? 'dark_all' : 'light_all';
    }

    function esriFallbackUrl(theme) {
        const variant = theme === 'dark' ? 'World_Dark_Gray_Base' : 'World_Light_Gray_Base';
        return `https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/${variant}/MapServer/tile/{z}/{y}/{x}`;
    }

    function attachCartoFallback(layer) {
        if (!layer || layer._cartoFallbackBound) return;
        layer._cartoFallbackBound = true;
        layer.on('tileerror', () => {
            if (layer._useEsriFallback) return;
            layer._useEsriFallback = true;
            const theme = document.documentElement.getAttribute('data-theme') === 'dark' ? 'dark' : 'light';
            const control = layer._map?.attributionControl;
            if (control) control.removeAttribution(layer.options.attribution);
            layer.options.attribution = ESRI_ATTR;
            if (control) control.addAttribution(ESRI_ATTR);
            layer.setUrl(esriFallbackUrl(theme));
        });
    }

    window.addEventListener('geoatlas:theme-change', (e) => {
        if (pracTileLayer && typeof pracTileLayer.setUrl === 'function') {
            const theme = (e.detail && e.detail.theme === 'dark') ? 'dark' : 'light';
            const st = theme === 'dark' ? 'dark_all' : 'light_all';
            pracTileLayer.setUrl(pracTileLayer._useEsriFallback ? esriFallbackUrl(theme) : `/tiles/carto/${st}/{z}/{x}/{y}.png`);
        }
    });

    async function loadPracticum() {
        const seq = ++loadSequence;
        const rk = document.getElementById('prac-region')?.value || 'rostov';
        const tt = document.getElementById('prac-type')?.value || 'all';
        const diff = document.getElementById('prac-diff')?.value || 'all';
        const counter = document.getElementById('prac-counter');
        const prompt = document.getElementById('prac-prompt');
        if (counter) counter.textContent = 'Загрузка заданий…';
        if (taskRequest) taskRequest.abort();
        const controller = taskRequest = new AbortController();
        if (!regionGeometry.has(rk) && !pendingGeometry.has(rk)) {
            const pending = fetch(`/api/analytics/geometry?region=${encodeURIComponent(rk)}`)
                .then(response => {
                    if (!response.ok) throw new Error(`HTTP ${response.status}`);
                    return response.json();
                }).then(data => {
                    regionGeometry.set(rk, data);
                    return data;
                }).finally(() => pendingGeometry.delete(rk));
            pendingGeometry.set(rk, pending);
        }
        try {
            const [tasksRes, bundleRes] = await Promise.all([
                fetch(`/api/practicum/tasks?region=${encodeURIComponent(rk)}&task_type=${encodeURIComponent(tt)}&difficulty=${encodeURIComponent(diff)}`,
                    { signal: controller.signal }).then(response => {
                    if (!response.ok) throw new Error(`HTTP ${response.status}`);
                    return response.json();
                }),
                regionGeometry.get(rk) || pendingGeometry.get(rk),
            ]);
            if (seq !== loadSequence) return;
            pracTasks = tasksRes.tasks || [];
            regionBundle = bundleRes;
        } catch (error) {
            if (seq !== loadSequence || error.name === 'AbortError') return;
            const message = `Не удалось загрузить задания (${error.message}). Повторите выбор фильтра.`;
            if (regionBundle?.region !== rk) {
                pracTasks = [];
                regionBundle = null;
                if (pracMap && pracGeoLayer) {
                    pracMap.removeLayer(pracGeoLayer);
                    pracGeoLayer = null;
                }
            }
            if (counter) counter.textContent = 'Ошибка загрузки';
            if (prompt) prompt.textContent = message;
            return;
        }
        pracIdx = 0;
        answeredMap.clear();
        renderPracticumMap();
        renderCurrentTask();
    }
    window.loadPracticum = loadPracticum;

    function renderPracticumMap() {
        if (!regionBundle) return;
        if (!pracMap) {
            pracMap = L.map('prac-map', { attributionControl: true });
            pracTileLayer = L.tileLayer(`/tiles/carto/${currentTileStyle()}/{z}/{x}/{y}.png`, {
                maxZoom: 14,
                attribution: '&copy; OpenStreetMap contributors &copy; CARTO',
            }).addTo(pracMap);
            attachCartoFallback(pracTileLayer);
            setGeoAtlasMapLegend(pracMap, [
                { color: MUNICIPAL_COLOR, label: 'Муниципалитет' },
                { color: SELECTED_COLOR, label: 'Выбранный муниципалитет' },
            ]);
        }
        if (pracGeoLayer) pracMap.removeLayer(pracGeoLayer);

        const gj = (regionBundle.features || []).map(f => ({
            type: 'Feature',
            properties: { oktmo: f.oktmo, name: f.name },
            geometry: f.geojson,
        }));

        pracGeoLayer = L.geoJSON({ type: 'FeatureCollection', features: gj }, {
            style: (feat) => {
                const isSel = selectedAnswer && feat.properties.oktmo === selectedAnswer;
                return {
                    fillColor: isSel ? SELECTED_COLOR : MUNICIPAL_COLOR,
                    weight: isSel ? 2.5 : 1.2,
                    color: isSel ? '#0F172A' : '#475569',
                    fillOpacity: isSel ? 0.65 : 0.28,
                };
            },
            onEachFeature: (feat, layer) => {
                layer.bindTooltip(escapeHtml(feat.properties.name), { sticky: true });
                layer.on('click', () => {
                    const task = pracTasks[pracIdx];
                    if (!task || task.interaction === 'choice') return;
                    selectedAnswer = feat.properties.oktmo;
                    selectedName = feat.properties.name;
                    const infoEl = document.getElementById('prac-selection-info');
                    if (infoEl) infoEl.textContent = `Выбрано на карте: ${selectedName} (ОКТМО ${selectedAnswer})`;
                    pracGeoLayer.setStyle((f2) => {
                        const isSel = f2.properties.oktmo === selectedAnswer;
                        return {
                            fillColor: isSel ? SELECTED_COLOR : MUNICIPAL_COLOR,
                            weight: isSel ? 2.5 : 1.2,
                            color: isSel ? '#0F172A' : '#475569',
                            fillOpacity: isSel ? 0.65 : 0.28,
                        };
                    });
                });
            },
        }).addTo(pracMap);

        if (regionBundle.bounds) pracMap.fitBounds(regionBundle.bounds);
    }

    function renderCurrentTask() {
        const counter = document.getElementById('prac-counter');
        const promptEl = document.getElementById('prac-prompt');
        const typeBadge = document.getElementById('prac-type-badge');
        const diffBadge = document.getElementById('prac-diff-badge');
        const choicesEl = document.getElementById('prac-choices');
        const hintEl = document.getElementById('prac-hint');
        const expEl = document.getElementById('prac-explanation');
        const infoEl = document.getElementById('prac-selection-info');

        selectedAnswer = '';
        selectedName = '';
        if (expEl) expEl.innerHTML = '';
        if (hintEl) { hintEl.style.display = 'none'; hintEl.textContent = ''; }
        if (pracGeoLayer) {
            pracGeoLayer.setStyle(() => ({ fillColor: MUNICIPAL_COLOR, weight: 1.2, color: '#475569', fillOpacity: 0.28 }));
        }

        if (!pracTasks.length) {
            if (counter) counter.textContent = '0 / 0';
            if (promptEl) promptEl.textContent = 'Нет заданий для выбранного фильтра.';
            if (choicesEl) choicesEl.style.display = 'none';
            return;
        }

        const t = pracTasks[pracIdx];
        currentSubmissionId = `prac_${t.task_id}_${Date.now()}_${Math.random().toString(36).slice(2, 7)}`;
        if (counter) counter.textContent = `Задание ${pracIdx + 1} / ${pracTasks.length}`;
        if (typeBadge) typeBadge.textContent = t.task_type_label || t.task_type;
        if (diffBadge) diffBadge.textContent = t.difficulty === 'advanced' ? 'Продвинутый уровень' : 'Базовый уровень';
        if (promptEl) promptEl.textContent = t.prompt;
        if (hintEl) hintEl.textContent = t.hint || '';

        if (t.interaction === 'choice' && Array.isArray(t.options)) {
            if (infoEl) infoEl.textContent = 'Выберите правильное географическое объяснение:';
            if (choicesEl) {
                choicesEl.style.display = 'flex';
                choicesEl.innerHTML = t.options.map(o =>
                    `<button type="button" class="choice-btn" data-opt="${escapeHtml(o.id)}" onclick="selectPracticumChoice('${escapeHtml(o.id)}')">${escapeHtml(o.text)}</button>`
                ).join('');
            }
        } else {
            if (choicesEl) choicesEl.style.display = 'none';
            if (infoEl) infoEl.textContent = 'Нажмите на подходящий муниципалитет на карте.';
        }
    }

    window.selectPracticumChoice = function (optId) {
        selectedAnswer = optId;
        document.querySelectorAll('.choice-btn').forEach(b => b.classList.toggle('selected', b.dataset.opt === optId));
    };

    window.togglePracticumHint = function () {
        const hintEl = document.getElementById('prac-hint');
        if (hintEl && hintEl.textContent) {
            hintEl.style.display = hintEl.style.display === 'none' ? 'block' : 'none';
        }
    };

    window.submitPracticumAnswer = async function () {
        const t = pracTasks[pracIdx];
        if (!t) return;
        if (!selectedAnswer) {
            const infoEl = document.getElementById('prac-selection-info');
            if (infoEl) infoEl.textContent = 'Сначала выберите ответ на карте или из списка!';
            return;
        }
        const res = await fetch('/api/practicum/submit', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                task_id: t.task_id,
                user_answer: selectedAnswer,
                submission_id: currentSubmissionId,
            }),
        });
        if (!res.ok) return;
        const data = await res.json();
        answeredMap.set(t.task_id ?? pracIdx, !!data.is_correct);
        const ex = data.explanation || {};
        const expEl = document.getElementById('prac-explanation');
        if (expEl) {
            expEl.innerHTML = `
                <div class="explain-box ${data.is_correct ? 'explain-ok' : 'explain-err'}">
                    <div style="font-weight:800;font-size:14.5px;color:${data.is_correct ? '#059669' : '#DC2626'};">
                        ${data.is_correct ? '✅ Верно!' : '❌ Неверно'}
                    </div>
                    <div><strong>1. Правильный ответ:</strong> ${escapeHtml(ex.correct_answer)}</div>
                    <div><strong>2. Почему верно:</strong> ${escapeHtml(ex.why_correct)}</div>
                    <div><strong>3. Разбор вашего выбора:</strong> ${escapeHtml(ex.why_user_wrong)}</div>
                    <div><strong>4. Географический контекст:</strong> ${escapeHtml(ex.geo_context)}</div>
                    <div><strong>5. Термин словаря:</strong> <a href="${escapeHtml(ex.term_url)}">${escapeHtml(ex.term_title)} →</a></div>
                    <div><strong>6. Материалы:</strong> <a href="${escapeHtml(ex.analytics_url)}">Открыть в аналитике →</a> · <span style="color:var(--text-light);">${escapeHtml(ex.source)}</span></div>
                </div>
            `;
        }
    };

    window.nextPracticumTask = function () {
        if (!pracTasks.length) return;
        if (pracIdx < pracTasks.length - 1) {
            pracIdx += 1;
            renderCurrentTask();
            return;
        }
        const total = pracTasks.length;
        const answered = answeredMap.size;
        const correct = Array.from(answeredMap.values()).filter(Boolean).length;
        const pct = answered ? Math.round((correct / answered) * 100) : 0;
        const expEl = document.getElementById('prac-explanation');
        if (expEl) {
            expEl.innerHTML = `
                <div class="explain-box explain-ok" id="prac-session-summary">
                    <div style="font-weight:800;font-size:15px;">🏁 Серия заданий завершена</div>
                    <div>Всего заданий в серии: <strong>${total}</strong> · Выполнено с проверкой: <strong>${answered}</strong></div>
                    <div>Верных ответов: <strong>${correct} из ${answered || total}</strong> (${pct}%)</div>
                    <div style="margin-top:4px;">
                        <button type="button" class="btn btn-primary" id="prac-restart-btn">Пройти заново</button>
                    </div>
                </div>
            `;
            document.getElementById('prac-restart-btn')?.addEventListener('click', () => {
                pracIdx = 0;
                answeredMap.clear();
                renderCurrentTask();
            });
            document.getElementById('prac-session-summary')?.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
        }
    };

    document.addEventListener('DOMContentLoaded', () => {
        const ws = window.GeoAtlasWorkspace || null;
        const params = new URLSearchParams(window.location.search);
        const qReg = (params.get('region') || '').trim().toLowerCase();
        const overrides = (qReg === 'rostov' || qReg === 'krasnodar') ? { region: qReg } : {};
        const restored = ws ? ws.state.load('practicum', { region: 'rostov' }, overrides) : { region: overrides.region || 'rostov' };
        const regSel = document.getElementById('prac-region');
        if (regSel && (restored.region === 'rostov' || restored.region === 'krasnodar')) regSel.value = restored.region;
        regSel?.addEventListener('change', () => ws && ws.state.save('practicum', { region: regSel.value }));
        if (ws) {
            ws.bindFullscreen(
                document.getElementById('prac-ws-fullscreen'),
                document.getElementById('prac-ws-stage'),
                { getMap: () => pracMap, labelIdle: '⛶ На весь экран', labelActive: '✕ Свернуть' }
            );
            document.getElementById('prac-ws-reset-extent')?.addEventListener('click', () => {
                if (pracMap && regionBundle?.bounds) pracMap.fitBounds(regionBundle.bounds);
            });
            document.getElementById('prac-ws-reset-state')?.addEventListener('click', () => {
                ws.state.reset('practicum');
                if (regSel) regSel.value = 'rostov';
                loadPracticum();
            });
        }
        loadPracticum();
    });
})();
