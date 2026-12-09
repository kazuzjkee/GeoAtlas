/* GeoAtlas 3.1.7 — Redesigned Map Manager Wizard & Region Registry */
let mmDraft = null;
let mmPreviewMap = null;
const mm = id => document.getElementById(id);

const MM_STATUS_LABELS = {
    draft: 'Черновик',
    verified: 'Проверен',
    published: 'Опубликован',
    hidden: 'Скрыт',
    error: 'Ошибка',
};
const mmStatusLabel = s => MM_STATUS_LABELS[s] || String(s || '—');
let mmEditingId = null;

function mmFormatBytes(bytes) {
    const n = Number(bytes || 0);
    if (n >= 1024 * 1024) return `${(n / (1024 * 1024)).toFixed(2)} МБ`;
    if (n >= 1024) return `${(n / 1024).toFixed(1)} КБ`;
    return `${n} Б`;
}

function mmNote(text, tone = 'info') {
    const box = mm('mm-message');
    if (!box) return;
    const msg = String(text || '').trim();
    if (!msg) {
        box.textContent = '';
        box.hidden = true;
        box.className = 'mm-alert';
        return;
    }
    const cls = tone === 'error'
        ? 'mm-alert mm-alert-error'
        : tone === 'success'
            ? 'mm-alert mm-alert-success'
            : tone === 'warn'
                ? 'mm-alert mm-alert-warn'
                : 'mm-alert mm-alert-info';
    box.className = cls;
    box.textContent = msg;
    box.hidden = false;
}

function mmSetProgress(visible, percent = 0, label = 'Загрузка и проверка структуры файла…') {
    const box = mm('mm-progress-box');
    const bar = mm('mm-upload-progress');
    const lbl = mm('mm-progress-label');
    const pct = mm('mm-progress-percent');
    if (bar) {
        bar.hidden = !visible;
        if (percent == null) {
            bar.removeAttribute('value');
        } else {
            bar.value = percent;
        }
    }
    if (box) box.hidden = !visible;
    if (lbl) lbl.textContent = label;
    if (pct) pct.textContent = percent == null ? 'Обработка…' : `${percent}%`;
}

function mmRenderSelectedFileCard(file) {
    const emptyBox = mm('mm-dropzone-empty');
    const display = mm('dropzone-file-display');
    const btnUpload = mm('btn-upload-map');
    if (!file) {
        if (emptyBox) emptyBox.hidden = false;
        if (display) {
            display.hidden = true;
            display.replaceChildren();
        }
        if (btnUpload) btnUpload.disabled = true;
        return;
    }
    const ext = (file.name.split('.').pop() || '').toUpperCase();
    if (emptyBox) emptyBox.hidden = true;
    if (display) {
        display.replaceChildren();
        const meta = document.createElement('div');
        meta.className = 'mm-selected-meta';
        const badge = document.createElement('span');
        badge.className = 'mm-selected-type';
        badge.textContent = ext === 'GEOJSON' ? 'GEOJSON' : 'SHP ZIP';
        const textWrap = document.createElement('div');
        const nameEl = document.createElement('div');
        nameEl.className = 'mm-selected-name';
        nameEl.textContent = file.name;
        const sizeEl = document.createElement('div');
        sizeEl.className = 'mm-selected-size';
        sizeEl.textContent = `${mmFormatBytes(file.size)} · готов к загрузке`;
        textWrap.append(nameEl, sizeEl);
        meta.append(badge, textWrap);

        const btns = document.createElement('div');
        btns.className = 'mm-selected-btns';
        const replaceBtn = document.createElement('button');
        replaceBtn.type = 'button';
        replaceBtn.id = 'mm-replace-file';
        replaceBtn.className = 'btn btn-secondary btn-sm';
        replaceBtn.textContent = 'Заменить';
        replaceBtn.addEventListener('click', (e) => {
            e.stopPropagation();
            mm('map-file-input')?.click();
        });
        const clearBtn = document.createElement('button');
        clearBtn.type = 'button';
        clearBtn.id = 'mm-clear-file';
        clearBtn.className = 'btn btn-secondary btn-sm';
        clearBtn.textContent = 'Убрать';
        clearBtn.addEventListener('click', (e) => {
            e.stopPropagation();
            if (typeof resetMapUploadForm === 'function') resetMapUploadForm();
        });
        btns.append(replaceBtn, clearBtn);

        display.append(meta, btns);
        display.hidden = false;
    }
    if (btnUpload) btnUpload.disabled = false;
}

function mmResetState() {
    mmDraft = null;
    mm('mm-wizard').hidden = true;
    mm('mm-preview-panel').hidden = true;
    mm('mm-publish-panel').hidden = true;
    mmSetProgress(false);
    mmStep(1);
    mmNote('');
}

function mmStep(step) {
    document.querySelectorAll('.mm-steps li').forEach((item, index) => {
        const isCurrent = index === step - 1;
        const isCompleted = index < step - 1;
        item.classList.toggle('active', isCurrent);
        item.classList.toggle('completed', isCompleted);
        item.classList.toggle('pending', index > step - 1);
        const numBadge = item.querySelector('.mm-step-num');
        if (numBadge) numBadge.textContent = isCompleted ? '✓' : String(index + 1);
        if (isCurrent) item.setAttribute('aria-current', 'step');
        else item.removeAttribute('aria-current');
    });
}

function mmUpload(form) {
    mmSetProgress(true, 0, 'Передача файла на сервер…');
    return new Promise((resolve, reject) => {
        const request = new XMLHttpRequest();
        request.open('POST', '/api/upload-map');
        request.withCredentials = true;
        request.upload.onprogress = event => {
            if (!event.lengthComputable) return;
            const pct = Math.round((event.loaded / event.total) * 100);
            const label = pct >= 100
                ? 'Проверка геометрии и атрибутов на сервере…'
                : `Загрузка файла: ${pct}%`;
            mmSetProgress(true, pct >= 100 ? null : pct, label);
            mmNote(label, 'info');
        };
        request.onerror = () => reject(new Error('Сеть недоступна. Повторите загрузку.'));
        request.onload = () => {
            let result = {};
            try { result = JSON.parse(request.responseText); } catch (_) {}
            if (request.status < 200 || request.status >= 300) {
                reject(new Error(result.detail || `Ошибка сервера (HTTP ${request.status})`));
            } else {
                resolve(result);
            }
        };
        request.send(form);
    }).finally(() => { mmSetProgress(false); });
}

async function mmRequest(url, options = {}) {
    const response = await fetch(url, { credentials: 'same-origin', cache: 'no-store', ...options });
    const result = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(result.detail || `Ошибка сервера (HTTP ${response.status})`);
    return result;
}

function mmSelect(id, fields, preferred) {
    const select = mm(id);
    if (!select) return;
    select.replaceChildren();
    fields.forEach(field => {
        const option = document.createElement('option');
        option.value = field;
        option.textContent = field;
        select.append(option);
    });
    select.value = preferred && fields.includes(preferred) ? preferred : (fields[0] || '');
}

function mmCreateKpiCard(label, value) {
    const card = document.createElement('div');
    card.className = 'mm-kpi-item';
    const lbl = document.createElement('div');
    lbl.className = 'mm-kpi-label';
    lbl.textContent = label;
    const val = document.createElement('div');
    val.className = 'mm-kpi-val';
    val.textContent = String(value ?? '—');
    card.append(lbl, val);
    return card;
}

function mmPlural(n, one, few, many) {
    const k = Math.abs(Number(n) || 0) % 100;
    const d = k % 10;
    if (k >= 11 && k <= 19) return many;
    if (d === 1) return one;
    if (d >= 2 && d <= 4) return few;
    return many;
}

function mmRenderStructure(draft) {
    const geomTypes = (draft.geometry_types && draft.geometry_types.length) ? draft.geometry_types.join(', ') : 'Polygon / MultiPolygon';
    const sizeText = mmFormatBytes(draft.upload_size_bytes || draft.size_bytes || 0);
    const files = draft.source_files || [];
    mm('mm-step-title').textContent = '2. Структура данных';
    mm('mm-draft-badge').textContent = `Версия v${draft.version} · ${mmStatusLabel(draft.version_status || draft.status)}`;
    mm('mm-structure').textContent = `${draft.object_count} ${mmPlural(draft.object_count, 'полигон', 'полигона', 'полигонов')} (${geomTypes}) · CRS: ${draft.crs || 'не определена — укажите на шаге 3'} · поля: ${(draft.fields || []).join(', ')}`;

    const cardsBox = mm('mm-structure-cards');
    if (cardsBox) {
        cardsBox.replaceChildren(
            mmCreateKpiCard('Тип геометрии', geomTypes),
            mmCreateKpiCard('Количество объектов', `${draft.object_count} пол.`),
            mmCreateKpiCard('Система координат (CRS)', draft.crs || 'Не определена (.prj отсутствует)'),
            mmCreateKpiCard('Размер набора', sizeText),
            mmCreateKpiCard('Результат чтения', 'Структура считана ✓'),
            mmCreateKpiCard('Доступно полей', `${(draft.fields || []).length} шт.`)
        );
    }

    const filesBox = mm('mm-structure-files');
    if (filesBox) {
        filesBox.replaceChildren();
        files.forEach(fname => {
            const chip = document.createElement('span');
            chip.className = 'mm-file-chip';
            chip.textContent = fname;
            filesBox.append(chip);
        });
    }

    const warnBox = mm('mm-structure-warnings');
    const warnings = draft.warnings || [];
    if (warnBox) {
        if (warnings.length) {
            warnBox.textContent = `⚠️ ${warnings.join(' ')}`;
            warnBox.hidden = false;
        } else {
            warnBox.textContent = '';
            warnBox.hidden = true;
        }
    }
}

function mmRenderAttrPreview() {
    const wrap = mm('mm-attr-preview-wrap');
    const tbody = mm('mm-attr-preview-body');
    if (!wrap || !tbody || !mmDraft) return;
    const rows = mmDraft.sample_rows || [];
    const nameCol = mm('mm-name-field')?.value || '';
    const idCol = mm('mm-id-field')?.value || '';
    const thName = mm('mm-attr-th-name');
    const thId = mm('mm-attr-th-id');
    if (thName) thName.textContent = nameCol ? `Название (${nameCol})` : 'Название';
    if (thId) thId.textContent = idCol ? `Идентификатор (${idCol})` : 'Идентификатор';

    tbody.replaceChildren();
    if (!rows.length) {
        wrap.hidden = true;
        return;
    }
    const seenIds = new Set();
    rows.forEach((row, idx) => {
        const tr = document.createElement('tr');
        const tdIdx = document.createElement('td');
        tdIdx.textContent = String(idx + 1);
        const nVal = String(row[nameCol] ?? '').trim();
        const iVal = String(row[idCol] ?? '').trim();
        const tdName = document.createElement('td');
        tdName.textContent = nVal || '— (пусто)';
        if (!nVal) tdName.className = 'mm-cell-warn';
        const tdId = document.createElement('td');
        const isDup = iVal && seenIds.has(iVal);
        if (iVal) seenIds.add(iVal);
        tdId.textContent = isDup ? `${iVal} (повтор)` : (iVal || '— (пусто)');
        if (!iVal || isDup) tdId.className = 'mm-cell-warn';
        tr.append(tdIdx, tdName, tdId);
        tbody.append(tr);
    });
    wrap.hidden = false;
}

function mmPopulateDraftForm(draft) {
    mm('mm-wizard').hidden = false;
    mmRenderStructure(draft);
    mmSelect('mm-name-field', draft.fields, draft.name_field || draft.fields.find(f => /name|назв|title/i.test(f)));
    mmSelect('mm-id-field', draft.fields, draft.id_field || draft.fields.find(f => /oktmo|id|код/i.test(f)));
    mm('mm-crs').value = draft.crs || '';
    mm('mm-description').value = draft.description || '';
    mm('mm-source').value = draft.source || '';
    mm('mm-license').value = draft.license || '';
    mm('mm-source-date').value = draft.source_date || '';
    mm('mm-preview-panel').hidden = true;
    mm('mm-publish-panel').hidden = true;
    mmRenderAttrPreview();
    setTimeout(() => {
        try { mm('mm-step-2-card')?.scrollIntoView({ behavior: 'smooth', block: 'start' }); } catch (_) {}
    }, 60);
}

async function handleMapUploadSubmit(event) {
    event.preventDefault();
    const file = selectedMapFile || mm('map-file-input')?.files?.[0];
    const title = mm('upload-region-name').value.trim();
    if (!title) {
        mmNote('Укажите название карты или региона перед загрузкой.', 'error');
        mm('upload-region-name')?.focus();
        return;
    }
    if (!file) {
        mmNote('Выберите ZIP-архив с Shapefile или файл GeoJSON.', 'error');
        mm('mm-choose-file')?.focus();
        return;
    }
    if (file.size > 50 * 1024 * 1024) {
        mmNote('Размер файла превышает ограничение 50 МБ.', 'error');
        return;
    }
    const form = new FormData();
    form.append('file', file);
    form.append('region_name', title);
    if (mmDraft && mmDraft.current_version) form.append('map_id', mmDraft.id);
    mm('btn-upload-map').disabled = true;
    mmStep(1);
    mmNote('Загрузка и проверка структуры файла…', 'info');
    try {
        mmDraft = await mmUpload(form);
        mmPopulateDraftForm(mmDraft);
        mmStep(2);
        mmNote('Структура считана. Проверьте найденные файлы, поля атрибутов и перейдите к предпросмотру.', 'success');
        loadMapsList();
    } catch (error) {
        mmNote(`Ошибка импорта: ${error.message}`, 'error');
    } finally {
        mm('btn-upload-map').disabled = false;
    }
}

async function mmConfigure() {
    if (!mmDraft) return;
    const values = {
        title: mm('upload-region-name').value.trim(),
        description: mm('mm-description').value.trim(),
        name_field: mm('mm-name-field').value,
        id_field: mm('mm-id-field').value,
        source_crs: mm('mm-crs').value.trim(),
        source: mm('mm-source').value.trim(),
        license: mm('mm-license').value.trim(),
        source_date: mm('mm-source-date').value.trim(),
        rights_confirmed: false,
        legal_reviewed: false,
    };
    if (!values.source || !values.license) {
        mmNote('Для продолжения укажите источник данных и лицензию (условия использования).', 'error');
        return;
    }
    if (values.name_field === values.id_field) {
        mmNote('Поле названия и поле идентификатора должны различаться. Выберите разные столбцы.', 'error');
        return;
    }
    try {
        mmStep(3);
        mmNote('Сохранение атрибутов и построение предпросмотра…', 'info');
        mmDraft = await mmRequest(`/api/admin/user-maps/${mmDraft.id}/versions/${mmDraft.version}/configure`,
            { method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(values) });
        const data = await mmRequest(`/api/admin/user-maps/${mmDraft.id}/versions/${mmDraft.version}/preview`);
        mm('mm-preview-panel').hidden = false;
        mm('mm-publish-panel').hidden = true;
        if (!mmPreviewMap) {
            mmPreviewMap = L.map('mm-preview-map');
            L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
                maxZoom: 18,
                attribution: '&copy; OpenStreetMap contributors',
            }).addTo(mmPreviewMap);
        }
        if (mmPreviewMap.featureLayer) mmPreviewMap.removeLayer(mmPreviewMap.featureLayer);
        const baseStyle = { color: '#1D4ED8', weight: 1.8, fillColor: '#2563EB', fillOpacity: 0.25 };
        const activeStyle = { color: '#0F172A', weight: 2.8, fillColor: '#F59E0B', fillOpacity: 0.48 };
        let selectedLayer = null;
        mmPreviewMap.featureLayer = L.geoJSON(data, {
            style: () => baseStyle,
            onEachFeature: (feature, layer) => {
                const props = feature.properties || {};
                const labelText = props.id ? `${props.name || 'Объект'} (${props.id})` : (props.name || 'Объект');
                layer.bindTooltip(labelText, { sticky: true });
                layer.on('click', () => {
                    if (selectedLayer && mmPreviewMap.featureLayer) {
                        mmPreviewMap.featureLayer.resetStyle(selectedLayer);
                    }
                    selectedLayer = layer;
                    layer.setStyle(activeStyle);
                    const selBadge = mm('mm-preview-selected');
                    if (selBadge) selBadge.textContent = `Выбран: ${labelText}`;
                });
            },
        }).addTo(mmPreviewMap);

        const bbox = Array.isArray(data.bbox) && data.bbox.length === 4
            ? `${data.bbox[1]}..${data.bbox[3]}° с.ш., ${data.bbox[0]}..${data.bbox[2]}° в.д.`
            : 'Определён по объектам';
        const metricsBox = mm('mm-preview-metrics');
        if (metricsBox) {
            metricsBox.replaceChildren(
                mmCreateKpiCard('Охват (WGS 84)', bbox),
                mmCreateKpiCard('Объектов на карте', `${data.features.length}`),
                mmCreateKpiCard('Типы геометрии', (data.geometry_types || []).join(', ') || 'Polygon'),
                mmCreateKpiCard('Валидация координат', 'Преобразовано в EPSG:4326 ✓')
            );
        }
        mm('mm-preview-selected').textContent = 'Нажмите на объект на карте';
        setTimeout(() => {
            mmPreviewMap.invalidateSize();
            if (mmPreviewMap.featureLayer.getBounds().isValid()) {
                mmPreviewMap.fitBounds(mmPreviewMap.featureLayer.getBounds(), { padding: [18, 18] });
            }
        }, 60);
        mm('mm-preview-summary').textContent = `Показано ${data.features.length} ${mmPlural(data.features.length, 'объект', 'объекта', 'объектов')}. Проверьте положение на карте, кликнув по полигонам, и запустите проверку.`;
        mmStep(4);
        mmNote('Предпросмотр готов. Если границы и подписи корректны, выполните финальную проверку.', 'success');
        setTimeout(() => {
            try { mm('mm-preview-panel')?.scrollIntoView({ behavior: 'smooth', block: 'start' }); } catch (_) {}
        }, 60);
    } catch (error) {
        mmNote(`Ошибка настройки или предпросмотра: ${error.message}`, 'error');
    }
}

async function mmVerify() {
    if (!mmDraft) return;
    try {
        mmNote('Выполнение финальной проверки геометрии, CRS и уникальности идентификаторов…', 'info');
        mmDraft = await mmRequest(`/api/admin/user-maps/${mmDraft.id}/versions/${mmDraft.version}/verify`, { method: 'POST' });

        const sumBox = mm('mm-publish-summary');
        if (sumBox) {
            sumBox.replaceChildren(
                mmCreateKpiCard('Карта и версия', `${mmDraft.title} (v${mmDraft.version})`),
                mmCreateKpiCard('Проверено объектов', `${mmDraft.object_count}`),
                mmCreateKpiCard('Размер GeoJSON', mmFormatBytes(mmDraft.size_bytes)),
                mmCreateKpiCard('Источник и лицензия', `${mmDraft.source} · ${mmDraft.license}`),
                mmCreateKpiCard('Контрольная сумма SHA-256', `${String(mmDraft.sha256 || '').slice(0, 16)}…`)
            );
        }
        const capsBox = mm('mm-publish-capabilities');
        if (capsBox) {
            capsBox.replaceChildren();
            const capItems = [
                ['🗺️ Интерактивная карта', true],
                ['🎯 Практикум «Найти объект»', Number(mmDraft.object_count) >= 2],
                ['🧪 Лаборатория и статистика — не поддерживаются для импорта', false],
            ];
            capItems.forEach(([label, ok]) => {
                const pill = document.createElement('span');
                pill.className = `mm-pill ${ok ? 'mm-pill-success' : 'mm-pill-muted'}`;
                pill.textContent = label;
                capsBox.append(pill);
            });
        }

        mm('mm-publish-panel').hidden = false;
        mmStep(5);
        mmNote(`Проверено ${mmDraft.object_count} ${mmPlural(mmDraft.object_count, 'объект', 'объекта', 'объектов')}. SHA-256: ${mmDraft.sha256}`, 'success');
        setTimeout(() => {
            try { mm('mm-publish-panel')?.scrollIntoView({ behavior: 'smooth', block: 'start' }); } catch (_) {}
        }, 60);
        loadMapsList();
    } catch (error) {
        mmNote(`Проверка не пройдена: ${error.message}`, 'error');
    }
}

async function mmPublish() {
    if (!mmDraft) return;
    if (!mm('mm-rights').checked || !mm('mm-legal').checked) {
        mmNote('Подтвердите права на публикацию и соответствие требованиям законодательства РФ.', 'warn');
        return;
    }
    try {
        const values = {
            title: mm('upload-region-name').value.trim(),
            description: mm('mm-description').value.trim(),
            name_field: mm('mm-name-field').value,
            id_field: mm('mm-id-field').value,
            source_crs: mm('mm-crs').value.trim(),
            source: mm('mm-source').value.trim(),
            license: mm('mm-license').value.trim(),
            source_date: mm('mm-source-date').value.trim(),
            rights_confirmed: true,
            legal_reviewed: true,
        };
        // Configuration invalidates verification; verify the exact approved revision again.
        mmDraft = await mmRequest(`/api/admin/user-maps/${mmDraft.id}/versions/${mmDraft.version}/configure`,
            { method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(values) });
        mmDraft = await mmRequest(`/api/admin/user-maps/${mmDraft.id}/versions/${mmDraft.version}/verify`, { method: 'POST' });
        mmDraft = await mmRequest(`/api/admin/user-maps/${mmDraft.id}/versions/${mmDraft.version}/publish`, { method: 'POST' });
        mmNote(`Карта опубликована: /map/${mmDraft.slug}`, 'success');
        mm('mm-publish-panel').hidden = true;
        setTimeout(() => {
            try { mm('upload-status')?.scrollIntoView({ behavior: 'smooth', block: 'center' }); } catch (_) {}
        }, 60);
        loadMapsList();
    } catch (error) {
        mmNote(`Публикация не выполнена: ${error.message}`, 'error');
    }
}

function mmCell(row, value) {
    const cell = document.createElement('td');
    cell.textContent = String(value ?? '—');
    row.append(cell);
    return cell;
}

function mmStatusPill(text, tone) {
    const span = document.createElement('span');
    span.className = `mm-pill mm-pill-${tone}`;
    span.textContent = text;
    return span;
}

function mmCapabilities(item) {
    const labels = {
        map: 'Карта',
        practicum: 'Практикум',
        laboratory: 'Лаборатория',
        statistics: 'Статистика',
        terrain: 'Рельеф',
        satellite: 'ДЗЗ',
        hydrology: 'Гидрология',
    };
    return Object.entries(item.capabilities || {})
        .filter(([, enabled]) => enabled)
        .map(([key]) => labels[key])
        .filter(Boolean);
}

function mmButton(container, title, action) {
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'btn btn-secondary btn-sm';
    button.textContent = title;
    button.addEventListener('click', action);
    container.append(button);
}

async function loadMapsList() {
    const body = mm('maps-table-body');
    if (!body) return;
    try {
        const data = await mmRequest('/api/admin/user-maps');
        body.replaceChildren();
        const counts = mm('mm-registry-counts');
        if (counts) {
            counts.textContent = `Встроенных регионов: ${(data.builtin || []).length} · Импортированных: ${(data.imported || []).length}`;
        }

        for (const item of (data.builtin || [])) {
            const row = document.createElement('tr');
            row.className = 'mm-row-builtin';
            const infoCell = mmCell(row, '');
            infoCell.textContent = '';
            const titleRow = document.createElement('div');
            titleRow.className = 'mm-reg-title-row';
            const titleStrong = document.createElement('strong');
            titleStrong.textContent = item.title;
            titleRow.append(titleStrong, mmStatusPill('Встроенная (генератор)', 'info'));
            const subLine = document.createElement('div');
            subLine.className = 'mm-reg-meta-line';
            subLine.textContent = 'Предкомпилированные ресурсы образа (main.py)';
            infoCell.append(titleRow, subLine);

            const statusCell = mmCell(row, '');
            statusCell.textContent = '';
            statusCell.append(mmStatusPill('Опубликована', 'success'));

            const resCell = mmCell(row, '');
            resCell.textContent = '';
            const caps = mmCapabilities(item);
            const capsText = document.createElement('div');
            capsText.className = 'mm-reg-meta-line';
            capsText.textContent = `В образе · ${caps.join(', ') || 'Нет режимов'}`;
            resCell.append(capsText);

            const actCell = mmCell(row, '');
            actCell.textContent = '';
            const lockNote = document.createElement('div');
            lockNote.className = 'mm-reg-meta-line';
            lockNote.textContent = '🔒 Управляется генератором (защищена от удаления)';
            actCell.append(lockNote);
            body.append(row);
        }

        for (const item of (data.imported || [])) {
            const row = document.createElement('tr');
            const infoCell = mmCell(row, '');
            infoCell.textContent = '';
            const titleRow = document.createElement('div');
            titleRow.className = 'mm-reg-title-row';
            const titleStrong = document.createElement('strong');
            titleStrong.textContent = item.title;
            titleRow.append(titleStrong, mmStatusPill('Импортированная', 'muted'));
            infoCell.append(titleRow);
            if (item.description) {
                const descLine = document.createElement('div');
                descLine.className = 'mm-reg-meta-line';
                descLine.textContent = item.description;
                infoCell.append(descLine);
            }
            const srcLine = document.createElement('div');
            srcLine.className = 'mm-reg-meta-line';
            srcLine.textContent = `${item.object_count} объектов · ${item.source || 'Источник не указан'} · ${item.license || 'Лицензия не указана'}`;
            infoCell.append(srcLine);

            const statusCell = mmCell(row, '');
            statusCell.textContent = '';
            const tone = item.status === 'published'
                ? 'success'
                : item.status === 'error'
                    ? 'danger'
                    : item.status === 'hidden'
                        ? 'warn'
                        : 'info';
            statusCell.append(mmStatusPill(mmStatusLabel(item.status), tone));
            const verLine = document.createElement('div');
            verLine.className = 'mm-reg-meta-line';
            verLine.style.marginTop = '4px';
            verLine.textContent = `Версия v${item.version} (${mmStatusLabel(item.version_status)})`;
            statusCell.append(verLine);

            const resCell = mmCell(row, '');
            resCell.textContent = '';
            const resLine1 = document.createElement('div');
            resLine1.className = 'mm-reg-meta-line';
            resLine1.textContent = `${mmFormatBytes(item.size_bytes)} · ${new Date(item.created_at * 1000).toLocaleDateString('ru-RU')}`;
            const resCaps = document.createElement('div');
            resCaps.className = 'mm-reg-meta-line';
            resCaps.textContent = mmCapabilities(item).join(', ') || 'Нет доступных режимов';
            resCell.append(resLine1, resCaps);
            if (item.sha256) {
                const sha = document.createElement('code');
                sha.className = 'mm-sha-code';
                sha.title = item.sha256;
                sha.textContent = `SHA-256: ${item.sha256.slice(0, 16)}…`;
                resCell.append(sha);
            }

            const actions = mmCell(row, '');
            actions.textContent = '';
            actions.className = 'mm-actions';
            if (item.status === 'published') {
                const link = document.createElement('a');
                link.href = `/map/${item.slug}`;
                link.className = 'btn btn-secondary btn-sm';
                link.textContent = 'Открыть';
                actions.append(link);
                mmButton(actions, 'Скрыть', () => mmVisibility(item, 'hidden'));
            } else if (item.status === 'hidden') {
                mmButton(actions, 'Показать', () => mmVisibility(item, 'published'));
                mmButton(actions, 'Удалить', () => mmDelete(item));
            } else {
                mmButton(actions, 'Продолжить', () => mmResume(item));
                mmButton(actions, 'Удалить черновик', () => mmDelete(item));
            }
            mmButton(actions, 'Метаданные', () => mmOpenMetadataEditor(item));
            if (item.current_version && item.version_status !== 'published') {
                mmButton(actions, 'Продолжить версию', () => mmResume(item));
            }
            if (item.current_version) {
                mmButton(actions, 'Новая версия', () => {
                    mmDraft = item;
                    mm('upload-region-name').value = item.title;
                    mm('map-file-input').click();
                    mmNote('Выберите новый файл для создания новой версии. Текущая опубликованная карта продолжит работать до публикации.', 'info');
                });
            }
            body.append(row);
        }
    } catch (error) {
        body.replaceChildren();
        const row = document.createElement('tr');
        mmCell(row, `Не удалось загрузить реестр: ${error.message}`);
        body.append(row);
    }
}

async function mmResume(item) {
    try {
        mmDraft = await mmRequest(`/api/admin/user-maps/${item.id}`);
        mm('upload-region-name').value = mmDraft.title;
        mmPopulateDraftForm(mmDraft);
        mmStep(2);
        mmNote('Черновик открыт. Проверьте атрибуты и предпросмотр.', 'info');
        mm('map-upload-section')?.scrollIntoView({ behavior: 'smooth' });
    } catch (error) {
        mmNote(error.message, 'error');
    }
}

async function mmVisibility(item, status) {
    try {
        await mmRequest(`/api/admin/user-maps/${item.id}/visibility`,
            { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ status }) });
        loadMapsList();
    } catch (error) {
        mmNote(error.message, 'error');
    }
}

async function mmDelete(item) {
    if (!confirm(`Удалить карту «${item.title}» и все её версии? Ссылки на неё перестанут работать.`)) return;
    try {
        await mmRequest(`/api/admin/user-maps/${item.id}`, { method: 'DELETE' });
        loadMapsList();
    } catch (error) {
        mmNote(error.message, 'error');
    }
}

async function mmOpenMetadataEditor(item) {
    mmEditingId = item.id;
    mm('mm-edit-title').value = item.title || '';
    mm('mm-edit-description').value = item.description || '';
    mm('mm-edit-source').value = item.source || '';
    mm('mm-edit-license').value = item.license || '';
    mm('mm-edit-source-date').value = item.source_date || '';
    mm('mm-meta-message').textContent = '';
    mm('mm-meta-panel').hidden = false;
}

async function mmSaveMetadata() {
    if (!mmEditingId) return;
    try {
        await mmRequest(`/api/admin/user-maps/${mmEditingId}/metadata`, {
            method: 'PATCH',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                title: mm('mm-edit-title').value.trim(),
                description: mm('mm-edit-description').value.trim(),
                source: mm('mm-edit-source').value.trim(),
                license: mm('mm-edit-license').value.trim(),
                source_date: mm('mm-edit-source-date').value.trim(),
            }),
        });
        mm('mm-meta-panel').hidden = true;
        mmEditingId = null;
        mmNote('Метаданные региона обновлены.', 'success');
        loadMapsList();
    } catch (error) {
        mm('mm-meta-message').textContent = error.message;
    }
}

document.addEventListener('DOMContentLoaded', () => {
    mmStep(1);
    const dropzone = mm('map-dropzone');
    const fileInput = mm('map-file-input');
    mm('mm-choose-file')?.addEventListener('click', (e) => {
        e.stopPropagation();
        fileInput?.click();
    });
    dropzone?.addEventListener('click', (e) => {
        if (e.target.closest('button, a, input')) return;
        fileInput?.click();
    });
    mm('mm-name-field')?.addEventListener('change', mmRenderAttrPreview);
    mm('mm-id-field')?.addEventListener('change', mmRenderAttrPreview);
    mm('mm-configure')?.addEventListener('click', mmConfigure);
    mm('mm-verify')?.addEventListener('click', mmVerify);
    mm('mm-publish')?.addEventListener('click', mmPublish);
    mm('mm-meta-save')?.addEventListener('click', mmSaveMetadata);
    mm('mm-meta-cancel')?.addEventListener('click', () => {
        mm('mm-meta-panel').hidden = true;
        mmEditingId = null;
    });
    loadMapsList();
});
