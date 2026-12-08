/* Persistent user map import; all untrusted text goes through textContent. */
let mmDraft = null;
let mmPreviewMap = null;
const mm = id => document.getElementById(id);
const mmNote = text => { mm('mm-message').textContent = text; };
function mmResetState() {
    mmDraft = null;
    mm('mm-wizard').hidden = true;
    mm('mm-preview-panel').hidden = true;
    mm('mm-publish-panel').hidden = true;
    mmStep(1);
    mmNote('');
}
function mmStep(step) {
    document.querySelectorAll('.mm-steps li').forEach((item, index) => {
        item.classList.toggle('active', index === step - 1);
        item.classList.toggle('completed', index < step - 1);
        item.classList.toggle('pending', index > step - 1);
        if (index === step - 1) item.setAttribute('aria-current', 'step');
        else item.removeAttribute('aria-current');
    });
}
function mmUpload(form) {
    const progress = mm('mm-upload-progress');
    progress.hidden = false;
    progress.removeAttribute('value');
    return new Promise((resolve, reject) => {
        const request = new XMLHttpRequest();
        request.open('POST', '/api/upload-map');
        request.withCredentials = true;
        request.upload.onprogress = event => {
            if (!event.lengthComputable) return;
            progress.value = Math.round(event.loaded / event.total * 100);
            mmNote(`Загрузка: ${progress.value}%`);
        };
        request.onerror = () => reject(new Error('Сеть недоступна'));
        request.onload = () => {
            let result = {};
            try { result = JSON.parse(request.responseText); } catch (_) {}
            if (request.status < 200 || request.status >= 300) reject(new Error(result.detail || `HTTP ${request.status}`));
            else resolve(result);
        };
        request.send(form);
    }).finally(() => { progress.hidden = true; });
}
async function mmRequest(url, options = {}) {
    const response = await fetch(url, { credentials: 'same-origin', cache: 'no-store', ...options });
    const result = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(result.detail || `HTTP ${response.status}`);
    return result;
}
function mmSelect(id, fields, preferred) {
    const select = mm(id);
    select.replaceChildren();
    fields.forEach(field => {
        const option = document.createElement('option');
        option.value = field;
        option.textContent = field;
        select.append(option);
    });
    select.value = preferred && fields.includes(preferred) ? preferred : (fields[0] || '');
}
async function handleMapUploadSubmit(event) {
    event.preventDefault();
    const file = selectedMapFile || mm('map-file-input').files[0];
    const title = mm('upload-region-name').value.trim();
    if (!file || !title) { mmNote('Выберите файл и укажите название.'); return; }
    if (file.size > 50 * 1024 * 1024) { mmNote('Файл превышает 50 МБ.'); return; }
    const form = new FormData();
    form.append('file', file);
    form.append('region_name', title);
    if (mmDraft && mmDraft.current_version) form.append('map_id', mmDraft.id);
    mm('btn-upload-map').disabled = true;
    mmStep(1); mmNote('Загрузка и проверка структуры файла…');
    try {
        mmDraft = await mmUpload(form);
        mm('mm-wizard').hidden = false;
        mm('mm-step-title').textContent = '2. Структура данных';
        mm('mm-structure').textContent = `${mmDraft.object_count} полигонов · CRS: ${mmDraft.crs || 'неизвестна, укажите вручную'} · поля: ${mmDraft.fields.join(', ')}`;
        mmSelect('mm-name-field', mmDraft.fields, mmDraft.name_field || mmDraft.fields.find(f => /name|назв/i.test(f)));
        mmSelect('mm-id-field', mmDraft.fields, mmDraft.id_field || mmDraft.fields.find(f => /oktmo|id|код/i.test(f)));
        mm('mm-crs').value = mmDraft.crs || '';
        mm('mm-description').value = mmDraft.description || '';
        mm('mm-source').value = mmDraft.source || '';
        mm('mm-license').value = mmDraft.license || '';
        mm('mm-source-date').value = mmDraft.source_date || '';
        mm('mm-preview-panel').hidden = true;
        mm('mm-publish-panel').hidden = true;
        mmStep(2); mmNote('Структура считана. Выберите атрибуты и проверьте карту.');
        loadMapsList();
    } catch (error) { mmNote(`Ошибка импорта: ${error.message}`); }
    finally { mm('btn-upload-map').disabled = false; }
}
async function mmConfigure() {
    if (!mmDraft) return;
    const values = {
        title: mm('upload-region-name').value.trim(), description: mm('mm-description').value.trim(),
        name_field: mm('mm-name-field').value, id_field: mm('mm-id-field').value,
        source_crs: mm('mm-crs').value.trim(), source: mm('mm-source').value.trim(),
        license: mm('mm-license').value.trim(), source_date: mm('mm-source-date').value.trim(),
        rights_confirmed: false, legal_reviewed: false
    };
    if (!values.source || !values.license) { mmNote('Для проверки укажите источник и лицензию.'); return; }
    if (values.name_field === values.id_field) { mmNote('Поля названия и идентификатора должны различаться.'); return; }
    try {
        mmStep(3); mmNote('Сохранение атрибутов…');
        mmDraft = await mmRequest(`/api/admin/user-maps/${mmDraft.id}/versions/${mmDraft.version}/configure`,
            {method:'PATCH', headers:{'Content-Type':'application/json'}, body:JSON.stringify(values)});
        const data = await mmRequest(`/api/admin/user-maps/${mmDraft.id}/versions/${mmDraft.version}/preview`);
        mm('mm-preview-panel').hidden = false;
        mm('mm-publish-panel').hidden = true;
        if (!mmPreviewMap) {
            mmPreviewMap = L.map('mm-preview-map');
            L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {maxZoom:18,
                attribution:'&copy; OpenStreetMap contributors'}).addTo(mmPreviewMap);
        }
        if (mmPreviewMap.featureLayer) mmPreviewMap.removeLayer(mmPreviewMap.featureLayer);
        mmPreviewMap.featureLayer = L.geoJSON(data, {style:{color:'#2563eb',fillOpacity:.25}}).addTo(mmPreviewMap);
        setTimeout(() => {mmPreviewMap.invalidateSize(); mmPreviewMap.fitBounds(mmPreviewMap.featureLayer.getBounds());}, 50);
        mm('mm-preview-summary').textContent = `Показано ${data.features.length} объектов. Проверьте границы, названия и положение.`;
        mmStep(4); mmNote('Предпросмотр готов. Если данные корректны, запустите проверку.');
    } catch (error) { mmNote(`Ошибка настройки: ${error.message}`); }
}
async function mmVerify() {
    if (!mmDraft) return;
    try {
        mmNote('Проверка геометрии и атрибутов…');
        mmDraft = await mmRequest(`/api/admin/user-maps/${mmDraft.id}/versions/${mmDraft.version}/verify`, {method:'POST'});
        mm('mm-publish-panel').hidden = false; mmStep(5);
        mmNote(`Проверено ${mmDraft.object_count} объектов. SHA-256: ${mmDraft.sha256}`);
        loadMapsList();
    } catch (error) { mmNote(`Проверка не пройдена: ${error.message}`); }
}
async function mmPublish() {
    if (!mmDraft) return;
    if (!mm('mm-rights').checked || !mm('mm-legal').checked) {
        mmNote('Подтвердите права и правовую проверку материала.'); return;
    }
    try {
        const values = {title:mm('upload-region-name').value.trim(), description:mm('mm-description').value.trim(),
            name_field:mm('mm-name-field').value,id_field:mm('mm-id-field').value,
            source_crs:mm('mm-crs').value.trim(),source:mm('mm-source').value.trim(),
            license:mm('mm-license').value.trim(),source_date:mm('mm-source-date').value.trim(),
            rights_confirmed:true,legal_reviewed:true};
        // Configuration invalidates verification; verify the exact approved revision again.
        mmDraft = await mmRequest(`/api/admin/user-maps/${mmDraft.id}/versions/${mmDraft.version}/configure`,
            {method:'PATCH',headers:{'Content-Type':'application/json'},body:JSON.stringify(values)});
        mmDraft = await mmRequest(`/api/admin/user-maps/${mmDraft.id}/versions/${mmDraft.version}/verify`,{method:'POST'});
        mmDraft = await mmRequest(`/api/admin/user-maps/${mmDraft.id}/versions/${mmDraft.version}/publish`,{method:'POST'});
        mmNote(`Карта опубликована: /map/${mmDraft.slug}`);
        mm('mm-publish-panel').hidden = true;
        loadMapsList();
    } catch (error) { mmNote(`Публикация не выполнена: ${error.message}`); }
}
function mmCell(row, value) { const cell=document.createElement('td'); cell.textContent=String(value ?? '—'); row.append(cell); return cell; }
const MM_STATUS_LABELS = { draft: 'Черновик', verified: 'Проверен', published: 'Опубликован', hidden: 'Скрыт', error: 'Ошибка' };
const mmStatusLabel = s => MM_STATUS_LABELS[s] || String(s || '—');
let mmEditingId = null;

function mmCapabilities(item) {
    const labels={map:'Карта',practicum:'Практикум',laboratory:'Лаборатория',statistics:'Статистика',
        terrain:'Рельеф',satellite:'ДЗЗ',hydrology:'Гидрология'};
    return Object.entries(item.capabilities||{}).filter(([,enabled])=>enabled).map(([key])=>labels[key]).join(', ') || 'Нет доступных режимов';
}
function mmButton(container, title, action) {
    const button=document.createElement('button'); button.type='button';button.className='btn btn-secondary btn-sm';
    button.textContent=title;button.addEventListener('click',action);container.append(button);
}
async function loadMapsList() {
    const body=mm('maps-table-body');if (!body) return;
    try {
        const data=await mmRequest('/api/admin/user-maps'); body.replaceChildren();
        for (const item of data.builtin) {
            const row=document.createElement('tr');mmCell(row,`${item.title} · встроенная`);
            mmCell(row,'Опубликована');mmCell(row,`В образе · ${mmCapabilities(item)}`);mmCell(row,'Управляется генератором');body.append(row);
        }
        for (const item of data.imported) {
            const row=document.createElement('tr');
            mmCell(row,`${item.title}\n${item.description || ''}\n${item.object_count} объектов · ${item.source || 'Источник не указан'} · ${item.license || 'Лицензия не указана'}`);
            mmCell(row,`${mmStatusLabel(item.status)} · v${item.version} (${mmStatusLabel(item.version_status)})`);
            mmCell(row,`${(item.size_bytes/1024).toFixed(1)} КБ · ${new Date(item.created_at*1000).toLocaleDateString('ru-RU')}\n${mmCapabilities(item)}\n${item.sha256 || ''}`);
            const actions=mmCell(row,'');actions.textContent='';actions.className='mm-actions';
            if (item.status==='published') {
                const link=document.createElement('a');link.href=`/map/${item.slug}`;link.className='btn btn-secondary btn-sm';link.textContent='Открыть';actions.append(link);
                mmButton(actions,'Скрыть',()=>mmVisibility(item,'hidden'));
            } else if (item.status==='hidden') {
                mmButton(actions,'Показать',()=>mmVisibility(item,'published'));
                mmButton(actions,'Удалить',()=>mmDelete(item));
            }
            else {
                mmButton(actions,'Продолжить',()=>mmResume(item));
                mmButton(actions,'Удалить черновик',()=>mmDelete(item));
            }
            mmButton(actions,'Метаданные',()=>mmOpenMetadataEditor(item));
            if (item.current_version && item.version_status!=='published')
                mmButton(actions,'Продолжить версию',()=>mmResume(item));
            if (item.current_version) mmButton(actions,'Новая версия',()=>{
                mmDraft=item;mm('upload-region-name').value=item.title;mm('map-file-input').click();
                mmNote('Выберите новый файл и загрузите версию. Текущая опубликованная версия остаётся доступной.');
            });
            body.append(row);
        }
    } catch (error) {body.replaceChildren();const row=document.createElement('tr');mmCell(row,`Не удалось загрузить реестр: ${error.message}`);body.append(row);}
}
async function mmResume(item) {
    try {
        mmDraft=await mmRequest(`/api/admin/user-maps/${item.id}`);
        mm('upload-region-name').value=mmDraft.title;mm('mm-wizard').hidden=false;
        mm('mm-structure').textContent=`${mmDraft.object_count} полигонов · ${mmDraft.crs || 'CRS неизвестна'} · ${mmDraft.fields.join(', ')}`;
        mmSelect('mm-name-field',mmDraft.fields,mmDraft.name_field);
        mmSelect('mm-id-field',mmDraft.fields,mmDraft.id_field);
        for (const [id,value] of Object.entries({'mm-crs':mmDraft.crs,'mm-description':mmDraft.description,
            'mm-source':mmDraft.source,'mm-license':mmDraft.license,'mm-source-date':mmDraft.source_date})) mm(id).value=value||'';
        mm('mm-preview-panel').hidden=true;mm('mm-publish-panel').hidden=true;
        mmStep(2);mmNote('Черновик открыт. Проверьте атрибуты и предпросмотр.');
        mm('map-upload-section').scrollIntoView({behavior:'smooth'});
    } catch(error){mmNote(error.message);}
}
async function mmVisibility(item,status){try{await mmRequest(`/api/admin/user-maps/${item.id}/visibility`,
    {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({status})});loadMapsList();}
    catch(error){mmNote(error.message);}}
async function mmDelete(item){if(!confirm(`Удалить карту «${item.title}» и все её версии? Ссылки на неё перестанут работать.`))return;
    try{await mmRequest(`/api/admin/user-maps/${item.id}`,{method:'DELETE'});loadMapsList();}
    catch(error){mmNote(error.message);}}
async function mmOpenMetadataEditor(item){
    mmEditingId = item.id;
    mm('mm-edit-title').value = item.title || '';
    mm('mm-edit-description').value = item.description || '';
    mm('mm-edit-source').value = item.source || '';
    mm('mm-edit-license').value = item.license || '';
    mm('mm-edit-source-date').value = item.source_date || '';
    mm('mm-meta-message').textContent = '';
    mm('mm-meta-panel').hidden = false;
}
async function mmSaveMetadata(){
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
                source_date: mm('mm-edit-source-date').value.trim()
            })
        });
        mm('mm-meta-panel').hidden = true;
        mmEditingId = null;
        mmNote('Метаданные региона обновлены.');
        loadMapsList();
    } catch (error) { mm('mm-meta-message').textContent = error.message; }
}
document.addEventListener('DOMContentLoaded',()=>{
    mmStep(1);
    mm('mm-configure')?.addEventListener('click',mmConfigure);
    mm('mm-verify')?.addEventListener('click',mmVerify);
    mm('mm-publish')?.addEventListener('click',mmPublish);
    mm('mm-meta-save')?.addEventListener('click',mmSaveMetadata);
    mm('mm-meta-cancel')?.addEventListener('click',()=>{ mm('mm-meta-panel').hidden=true; mmEditingId=null; });
    loadMapsList();
});
