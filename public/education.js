(function () {
    'use strict';
    const $ = (id) => document.getElementById(id);
    const state = { user: null, groups: [], assignments: [], submissions: [], projects: [], templates: [],
        groupId: null, assignmentId: null, submissionId: null, map: null };
    const STATUS_LABELS = { draft: 'Черновик', published: 'Опубликовано', archived: 'Архив',
        not_started: 'Не начато', in_progress: 'В процессе', submitted: 'Отправлено',
        revision: 'На доработке', reviewed: 'Проверено', overdue: 'Просрочено' };
    const labelStatus = (value) => STATUS_LABELS[value] || value;

    async function api(path, options) {
        const response = await fetch(path, { credentials: 'same-origin', cache: 'no-store',
            headers: { 'Content-Type': 'application/json' }, ...options });
        const data = await response.json().catch(() => ({}));
        if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : `Ошибка HTTP ${response.status}`);
        return data;
    }
    function status(message, error) {
        $('edu-status').textContent = message || '';
        $('edu-status').classList.toggle('error', !!error);
    }
    async function run(work) { status(''); try { await work(); } catch (error) { status(error.message, true); } }
    function empty(box, message) { box.replaceChildren(); if (message) box.appendChild(text('p', message, 'edu-muted')); }
    function text(tag, value, className) { const node = document.createElement(tag); node.textContent = value == null ? '' : String(value); if (className) node.className = className; return node; }
    function button(label, action, className = 'ga-btn') { const node = text('button', label, className); node.type = 'button'; node.addEventListener('click', () => run(action)); return node; }
    function item(title, detail) { const node = document.createElement('div'); node.className = 'edu-item'; node.append(text('strong', title)); if (detail) node.append(text('p', detail, 'edu-meta')); return node; }
    function actions(node, ...children) { const row = document.createElement('div'); row.className = 'edu-actions'; row.append(...children); node.append(row); }
    function date(value) { return value ? new Date(value * 1000).toLocaleString('ru-RU') : 'без срока'; }
    function teacher() { return ['teacher', 'dean', 'admin'].includes(state.user?.role); }
    function renderShortcuts() {
        const box = $('edu-shortcuts');
        const links = teacher()
            ? [['#edu-teacher-submissions', 'Работы на проверку'], ['#edu-assignment-form', 'Создать задание'], ['#edu-teacher-groups', 'Учебные группы']]
            : [['#edu-student-assignments', 'Активные задания'], ['#edu-projects', 'Мои исследования'], ['#edu-student-submissions', 'Работы и оценки']];
        box.replaceChildren();
        links.forEach(([href, label]) => {
            const anchor = text('a', label, 'ga-btn');
            anchor.href = href;
            box.append(anchor);
        });
        box.hidden = false;
    }
    function formValue(form, name) { return form.elements.namedItem(name)?.value?.trim() || ''; }

    function renderOverview(metrics) {
        const box = $('edu-overview'); empty(box); box.hidden = false;
        metrics.forEach(([label, value]) => {
            const card = document.createElement('div'); card.className = 'edu-metric';
            card.append(text('span', label), text('strong', value)); box.append(card);
        });
    }

    async function refresh() {
        const groupData = await api('/api/education/groups');
        state.groups = groupData.groups;
        state.assignments = (await api('/api/education/assignments')).assignments;
        state.submissions = (await api('/api/education/submissions')).submissions;
        if (teacher()) {
            state.templates = (await api('/api/education/templates')).templates;
            renderTeacher();
            renderOverview([['Группы', state.groups.length], ['Задания', state.assignments.length],
                ['На проверке', state.submissions.filter((entry) => entry.status === 'submitted').length],
                ['Проверено', state.submissions.filter((entry) => entry.status === 'reviewed').length]]);
        } else {
            state.projects = (await api('/api/laboratory/projects')).projects;
            state.assignedAtlases = (await api('/api/atlases/assigned/me').catch(() => ({ assigned: [] }))).assigned || [];
            renderStudent();
            const dashboard = await api('/api/student/dashboard');
            renderOverview([['Мои группы', state.groups.length], ['Активные задания', state.assignments.length],
                ['Тесты', dashboard.stats.total_tests], ['Задания практикума', dashboard.practicum.total_attempts]]);
        }
        await renderNotifications();
    }

    function renderTeacher() {
        const box = $('edu-teacher-groups');
        empty(box, state.groups.length ? '' : 'Учебных групп пока нет.');
        state.groups.forEach((group) => {
            const row = item(group.name, `${group.discipline} · ${group.member_count} участников · ${group.archived ? 'архив' : 'активна'}`);
            actions(row, button('Открыть', () => selectGroup(group.id)));
            box.append(row);
        });
        const template = $('edu-template');
        template.replaceChildren(new Option('Новый черновик', ''));
        state.templates.forEach((entry) => template.add(new Option(entry.title, entry.id)));
        const filter = $('edu-filter-assignment');
        const selected = filter.value;
        filter.replaceChildren(new Option('Все задания', ''));
        state.assignments.forEach((entry) => filter.add(new Option(entry.specification.title, entry.id)));
        filter.value = selected && state.assignments.some((entry) => entry.id === selected) ? selected : '';
        renderAssignments();
        renderTeacherSubmissions();
        if (state.groupId && state.groups.some((group) => group.id === state.groupId)) run(() => selectGroup(state.groupId));
        else { state.groupId = null; $('edu-group-management').hidden = true; $('edu-selected-group').textContent = 'Выберите группу.'; }
    }

    async function selectGroup(groupId) {
        state.groupId = groupId;
        const group = (await api(`/api/education/groups/${groupId}`)).group;
        $('edu-selected-group').textContent = `${group.name} · ${group.discipline}${group.archived ? ' · архив' : ''}`;
        $('edu-group-management').hidden = false;
        $('edu-invite-create').disabled = !!group.archived;
        $('edu-group-archive').disabled = !!group.archived;
        $('edu-gradebook').hidden = false;
        $('edu-gradebook').href = `/api/education/groups/${encodeURIComponent(groupId)}/gradebook.csv`;
        const members = $('edu-members');
        empty(members, group.members.length ? '' : 'Участников пока нет.');
        group.members.forEach((member) => {
            const row = item(member.full_name, member.email);
            actions(row, button('Исключить', async () => {
                await api(`/api/education/groups/${groupId}/members/${member.id}`, { method: 'DELETE' });
                await refresh();
            }));
            members.append(row);
        });
        const invites = (await api(`/api/education/groups/${groupId}/invites`)).invites;
        const inviteBox = $('edu-invites');
        empty(inviteBox, invites.length ? '' : 'Приглашений пока нет.');
        invites.forEach((invite) => {
            const row = item(invite.revoked ? 'Отозвано' : `Действует до ${date(invite.expires_at)}`, invite.id);
            if (!invite.revoked) actions(row, button('Отозвать', async () => {
                await api(`/api/education/groups/${groupId}/invites/${invite.id}`, { method: 'DELETE' });
                await selectGroup(groupId);
            }));
            inviteBox.append(row);
        });
        renderAssignments();
        renderTeacherSubmissions();
    }

    function renderAssignments() {
        const box = $('edu-teacher-assignments');
        const list = state.assignments.filter((entry) => !state.groupId || entry.group_id === state.groupId);
        empty(box, list.length ? '' : 'Заданий пока нет.');
        list.forEach((entry) => {
            const row = item(entry.specification.title, `${labelStatus(entry.status)} · версия ${entry.current_version} · ${entry.specification.region}`);
            const controls = [button('Редактировать', () => editAssignment(entry))];
            if (entry.status === 'draft') controls.push(button('Опубликовать', async () => {
                await api(`/api/education/assignments/${entry.id}/status?status=published`, { method: 'PATCH' });
                await refresh();
            }));
            if (entry.status !== 'archived') controls.push(button('В архив', async () => {
                await api(`/api/education/assignments/${entry.id}/status?status=archived`, { method: 'PATCH' });
                await refresh();
            }));
            actions(row, ...controls); box.append(row);
        });
    }

    function fillAssignment(spec) {
        const form = $('edu-assignment-form');
        for (const key of ['title', 'goal', 'description', 'instruction', 'region', 'kind', 'rubric', 'max_score']) {
            if (spec[key] !== undefined) form.elements.namedItem(key).value = spec[key];
        }
        for (const key of ['opens_at', 'due_at']) {
            form.elements.namedItem(key).value = spec[key] ? new Date(spec[key] * 1000).toISOString().slice(0, 16) : '';
        }
        form.elements.namedItem('allow_resubmit').checked = !!spec.allow_resubmit;
    }
    function editAssignment(entry) { state.assignmentId = entry.id; state.groupId = entry.group_id; state.editingLayers = entry.specification.layers || []; state.editingSettings = entry.specification.initial_settings || {}; fillAssignment(entry.specification); $('edu-assignment-form').scrollIntoView({ behavior: 'smooth' }); }
    function resetAssignment() { state.assignmentId = null; state.editingLayers = []; state.editingSettings = {}; $('edu-assignment-form').reset(); }
    function assignmentBody() {
        const form = $('edu-assignment-form');
        const stamp = (name) => { const raw = formValue(form, name); return raw ? new Date(raw).getTime() / 1000 : null; };
        return { title: formValue(form, 'title'), goal: formValue(form, 'goal'), description: formValue(form, 'description'),
            instruction: formValue(form, 'instruction'), region: formValue(form, 'region'), kind: formValue(form, 'kind'),
            opens_at: stamp('opens_at'), due_at: stamp('due_at'), max_score: Number(formValue(form, 'max_score')),
            rubric: formValue(form, 'rubric'), allow_resubmit: form.elements.namedItem('allow_resubmit').checked,
            layers: state.templates.find((entry) => entry.id === $('edu-template').value)?.layers || state.editingLayers || [],
            initial_settings: state.editingSettings || {} };
    }

    function renderTeacherSubmissions() {
        const statusFilter = $('edu-filter-status').value;
        const assignmentFilter = $('edu-filter-assignment').value;
        const studentFilter = $('edu-filter-student').value.toLocaleLowerCase('ru');
        const box = $('edu-teacher-submissions');
        const list = state.submissions.filter((entry) => (!state.groupId || entry.group_id === state.groupId)
            && (!assignmentFilter || entry.assignment_id === assignmentFilter)
            && (!statusFilter || entry.status === statusFilter)
            && (!studentFilter || entry.student_name.toLocaleLowerCase('ru').includes(studentFilter)));
        empty(box, list.length ? '' : 'Работ по выбранному фильтру нет.');
        list.forEach((entry) => {
            const row = item(entry.student_name, `${labelStatus(entry.status)} · попытка ${entry.attempt} · ${date(entry.submitted_at)}`);
            actions(row, button('Открыть работу', () => showSubmission(entry.id)));
            box.append(row);
        });
    }

    function projectModule(project) {
        if (project.state?.hydrology) return { key: 'hydrology', label: 'Гидрология', path: '/hydrology' };
        if (project.state?.studio || project.title?.startsWith('Map Studio · ')) return { key: 'studio', label: 'Map Studio', path: '/studio' };
        if (project.state?.timeline) return { key: 'timeline', label: 'Атлас во времени', path: '/timeline' };
        if (project.state?.sentinel || (project.state?.layers || []).some((l) => l.id === 'sentinel' && l.visible)) return { key: 'sentinel', label: 'ДЗЗ Sentinel-2', path: '/laboratory' };
        return { key: 'laboratory', label: 'Лаборатория', path: '/laboratory' };
    }

    function renderFilteredProjects() {
        const projects = $('edu-projects');
        if (!projects) return;
        const q = ($('edu-proj-q')?.value || '').trim().toLowerCase();
        const mod = $('edu-proj-mod')?.value || 'all';
        const sort = $('edu-proj-sort')?.value || 'date';
        const filtered = state.projects.filter((project) => {
            const pm = projectModule(project);
            if (mod !== 'all' && pm.key !== mod) return false;
            if (q && !(project.title || '').toLowerCase().includes(q)) return false;
            return true;
        });
        filtered.sort((a, b) => sort === 'title'
            ? (a.title || '').localeCompare(b.title || '', 'ru')
            : sort === 'region'
                ? (a.region || '').localeCompare(b.region || '', 'ru')
                : (b.updated_at || 0) - (a.updated_at || 0));
        empty(projects, filtered.length ? '' : 'Сохранённых исследований пока нет.');
        filtered.forEach((project) => {
            const pm = projectModule(project);
            const row = item(project.title, `${pm.label} · ${project.region} · ${date(project.updated_at)}`);
            actions(row, button('Открыть', () => { location.href = `${pm.path}?project=${project.id}`; }));
            projects.append(row);
        });
    }

    function renderStudent() {
        const groups = $('edu-student-groups');
        empty(groups, state.groups.length ? '' : 'Пока нет учебных групп. Введите приглашение преподавателя.');
        state.groups.forEach((group) => {
            const row = item(group.name, `${group.discipline} · ${group.archived ? 'архив' : 'активна'}`);
            actions(row, button('Покинуть', async () => {
                await api(`/api/education/groups/${group.id}/members/${state.user.id}`, { method: 'DELETE' });
                await refresh();
            }));
            groups.append(row);
        });
        renderFilteredProjects();
        const atlBox = $('edu-assigned-atlases');
        if (atlBox) {
            const atlases = state.assignedAtlases || [];
            empty(atlBox, atlases.length ? '' : 'Назначенных атласов пока нет.');
            atlases.forEach((a) => {
                const row = item(`${a.title} (v${a.version})`, `${a.group_name} · отмечено ${a.self_completed_chapters}/${a.total_chapters} гл. · просмотрено ${a.viewed_chapters}/${a.total_chapters}`);
                actions(row, button('Открыть атлас', () => { location.href = `/atlases?atlas=${encodeURIComponent(a.atlas_id)}&version=${a.version}`; }));
                atlBox.append(row);
            });
        }
        const assignments = $('edu-student-assignments');
        empty(assignments, state.assignments.length ? '' : 'Опубликованных заданий пока нет.');
        state.assignments.forEach((entry) => {
            const spec = entry.specification;
            const row = item(spec.title, `${labelStatus(entry.student_status)} · ${spec.region} · срок: ${date(spec.due_at)} · максимум ${spec.max_score} баллов`);
            row.append(text('p', spec.goal));
            const projectSelect = document.createElement('select');
            projectSelect.setAttribute('aria-label', `Исследование для задания ${spec.title}`);
            projectSelect.append(new Option('Выберите сохранённое исследование', ''));
            state.projects.filter((project) => project.region === spec.region).forEach((project) => projectSelect.add(new Option(project.title, String(project.id))));
            if (entry.work_project_id) projectSelect.value = String(entry.work_project_id);
            const description = document.createElement('textarea'); description.placeholder = 'Краткий вывод и пояснение'; description.maxLength = 3000; description.rows = 2;
            row.append(projectSelect, description);
            const submit = button('Отправить исследование', async () => {
                    if (!projectSelect.value) throw new Error('Выберите сохранённое исследование');
                    await api(`/api/education/assignments/${entry.id}/submissions`, { method: 'POST',
                        body: JSON.stringify({ project_id: Number(projectSelect.value), description: description.value.trim() }) });
                    await refresh();
                }, 'ga-btn ga-btn-primary');
            submit.disabled = (spec.opens_at != null && Date.now() / 1000 < spec.opens_at) ||
                (spec.due_at != null && Date.now() / 1000 > spec.due_at) ||
                (entry.student_status === 'reviewed' && !spec.allow_resubmit) ||
                (entry.student_status === 'submitted' && !spec.allow_resubmit);
            const timeAtlas = !!spec.initial_settings?.timeline, studio = !!spec.initial_settings?.studio, hydrology = Object.prototype.hasOwnProperty.call(spec.initial_settings || {}, 'hydrology');
            actions(row, button(hydrology ? 'Открыть Гидрологию' : studio ? 'Открыть конструктор карт' : timeAtlas ? 'Открыть Атлас во времени' : 'Открыть в лаборатории', () => {
                location.href = `${hydrology ? '/hydrology' : studio ? '/studio' : timeAtlas ? '/timeline' : '/laboratory'}?assignment=${encodeURIComponent(entry.id)}`;
            }), submit);
            assignments.append(row);
        });
        const submissions = $('edu-student-submissions');
        empty(submissions, state.submissions.length ? '' : 'Отправленных работ пока нет.');
        state.submissions.forEach((entry) => {
            const title = entry.snapshot.assignment_specification.title;
            const lastReview = entry.reviews.at(-1);
            const row = item(title, `${labelStatus(entry.status)} · попытка ${entry.attempt} · ${date(entry.submitted_at)}`);
            if (lastReview) row.append(text('p', `${lastReview.score === null ? '' : `Балл: ${lastReview.score}. `}${lastReview.comment}`));
            actions(row, button('Детали', () => showSubmission(entry.id)));
            submissions.append(row);
        });
    }

    async function showSubmission(id) {
        const submission = (await api(`/api/education/submissions/${id}`)).submission;
        state.submissionId = id;
        const snap = submission.snapshot;
        $('edu-detail-title').textContent = `${snap.assignment_specification.title} · попытка ${submission.attempt}`;
        const body = $('edu-detail-body'); empty(body);
        const summary = document.createElement('div'); summary.className = 'edu-review-summary';
        summary.append(text('strong', snap.project_title), text('p', snap.description || snap.project_description || 'Без описания'),
            text('p', `Версия задания: ${submission.assignment_version}; регион: ${snap.region}`),
            text('p', `Слои: ${(snap.state.layers || []).filter((layer) => layer.visible).map((layer) => layer.id).join(', ') || 'не указаны'}`),
            text('p', `Пользовательские объекты: ${(snap.state.objects || []).length}`),
            text('p', `Критерии: ${snap.assignment_specification.rubric}`));
        const results = document.createElement('pre'); results.textContent = JSON.stringify({ objects: snap.state.objects || [], compareItems: snap.state.compareItems || [] }, null, 2);
        summary.append(results); body.append(summary);
        if (snap.state.analysisResults?.sentinel) {
            const satellite = snap.state.analysisResults.sentinel;
            summary.append(text('p', `Sentinel-2 L2A · ${satellite.date} · ${satellite.index?.toUpperCase()} · сетка ${satellite.pixel_size_m} м · версия ${satellite.manifest_version}.`));
            const detail = document.createElement('pre'); detail.textContent = JSON.stringify(satellite, null, 2);
            summary.append(detail);
        }
        if (snap.state.timelineAnalysis) {
            const analysis = snap.state.timelineAnalysis;
            summary.append(text('p', `Time Atlas: ${analysis.indicator}; ${analysis.year_a}–${analysis.year_b}; ${analysis.method}; ${analysis.methodology || ''}`));
            summary.append(text('p', `Единица: ${analysis.unit || 'не указана'}; полнота: ${analysis.coverage ?? '—'} из ${analysis.total ?? '—'} МО. ${analysis.quality_note || ''}`));
            const temporalResults = Array.isArray(analysis.results) ? analysis.results : [];
            const chosenResults = analysis.selected?.length ? temporalResults.filter((row) => analysis.selected.includes(row.oktmo)) : temporalResults.slice(0, 10);
            const temporalPre = document.createElement('pre'); temporalPre.textContent = JSON.stringify(chosenResults, null, 2); summary.append(temporalPre);
            const link = document.createElement('a');
            link.href = `/timeline?${new URLSearchParams({ region: snap.region, indicator: analysis.indicator,
                year: String(analysis.year), oktmo: analysis.selected?.[0] || '' })}`;
            link.textContent = 'Открыть временную карту'; summary.append(link);
        }
        if (snap.state.studio) {
            const studio = snap.state.studio, snapshot = studio.snapshot || {};
            summary.append(text('p', `Map Studio: ${studio.source}, ${studio.indicator}, ${studio.year}; ${snapshot.coverage ?? '—'} МО с данными. ${snapshot.unit || ''}`));
            const values = document.createElement('pre'); values.textContent = JSON.stringify({
                values: snapshot.values || {}, limits: snapshot.limits || [], source: snapshot.attribution,
                note: snapshot.note, settings: studio.settings || {} }, null, 2);
            summary.append(values);
        }
        if (snap.state.hydrology) {
            const hydro = snap.state.hydrology;
            summary.append(text('p', `HydroSHEDS ${hydro.source_version || ''}: бассейн HYBAS ${hydro.basin_id}, участок HYRIV ${hydro.river_id || 'не выбран'}. Полный водосбор и пилот Sentinel различаются по охвату.`));
            const details = document.createElement('pre');
            details.textContent = JSON.stringify({ basin: hydro.basin, river: hydro.river, water_index: hydro.water_index }, null, 2);
            summary.append(details);
        }
        if (submission.reviews.length) {
            body.append(text('h3', 'История проверки'));
            submission.reviews.forEach((review) => {
                body.append(item(review.action === 'reviewed' ? `Проверено · ${review.score} баллов` : 'Возвращено на доработку',
                    `${date(review.created_at)} · ${review.comment || 'Без комментария'}`));
            });
        }
        $('edu-review-form').hidden = !teacher() || submission.status !== 'submitted';
        $('edu-review-map').hidden = false;
        $('edu-detail').showModal();
        renderReviewMap(snap);
    }

    function renderReviewMap(snapshot) {
        if (!window.L) { $('edu-review-map').hidden = true; return; }
        if (state.map) { state.map.remove(); state.map = null; }
        const center = snapshot.state.center || (snapshot.region === 'rostov' ? [40.0, 47.2] : [39.0, 44.6]);
        state.map = L.map('edu-review-map', { scrollWheelZoom: false }).setView([center[1], center[0]], snapshot.state.zoom || 7);
        L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', { maxZoom: 19,
            attribution: '© OpenStreetMap contributors' }).addTo(state.map);
        const objects = (snapshot.state.objects || []).filter((object) => object?.type === 'Feature' && object.geometry);
        if (objects.length) {
            const layer = L.geoJSON({ type: 'FeatureCollection', features: objects }).addTo(state.map);
            if (layer.getBounds().isValid()) state.map.fitBounds(layer.getBounds().pad(0.1));
        }
        setTimeout(() => state.map?.invalidateSize(), 100);
    }

    async function renderNotifications() {
        const data = await api('/api/education/notifications');
        $('notifications').hidden = false;
        $('edu-unread-count').textContent = data.unread ? `(${data.unread} новых)` : '';
        const box = $('edu-notifications-list');
        empty(box, data.items.length ? '' : 'Новых уведомлений нет.');
        data.items.forEach((entry) => {
            const row = item(entry.message, date(entry.created_at));
            if (!entry.read_at) actions(row, button('Отметить прочитанным', async () => {
                await api(`/api/education/notifications/${entry.id}/read`, { method: 'POST' });
                await renderNotifications();
            }));
            box.append(row);
        });
    }

    function bind() {
        $('edu-proj-q')?.addEventListener('input', renderFilteredProjects);
        $('edu-proj-mod')?.addEventListener('change', renderFilteredProjects);
        $('edu-proj-sort')?.addEventListener('change', renderFilteredProjects);
        $('edu-group-form').addEventListener('submit', (event) => { event.preventDefault(); run(async () => {
            const form = event.target;
            await api('/api/education/groups', { method: 'POST', body: JSON.stringify({ name: formValue(form, 'name'),
                discipline: formValue(form, 'discipline'), description: formValue(form, 'description') }) });
            form.reset(); await refresh();
        }); });
        $('edu-invite-create').addEventListener('click', () => run(async () => {
            const data = await api(`/api/education/groups/${state.groupId}/invites`, { method: 'POST', body: JSON.stringify({ ttl_hours: 72 }) });
            const box = $('edu-invite-token'); box.hidden = false; box.textContent = `Код приглашения (показывается один раз): ${data.invite.token}`;
            await selectGroup(state.groupId);
        }));
        $('edu-group-archive').addEventListener('click', () => run(async () => {
            await api(`/api/education/groups/${state.groupId}`, { method: 'PATCH', body: JSON.stringify({ archived: true }) });
            await refresh();
        }));
        $('edu-template').addEventListener('change', (event) => {
            const template = state.templates.find((entry) => entry.id === event.target.value);
            if (template) { state.assignmentId = null; state.editingLayers = template.layers; state.editingSettings = template.initial_settings || {}; fillAssignment({ ...template, max_score: 10, description: template.report,
                instruction: `${template.instruction}\nВопросы: ${template.questions.join(' ')}` }); }
        });
        $('edu-assignment-reset').addEventListener('click', resetAssignment);
        $('edu-assignment-form').addEventListener('submit', (event) => { event.preventDefault(); run(async () => {
            if (!state.groupId) throw new Error('Сначала выберите учебную группу');
            const url = state.assignmentId ? `/api/education/assignments/${state.assignmentId}` : `/api/education/groups/${state.groupId}/assignments`;
            await api(url, { method: state.assignmentId ? 'PUT' : 'POST', body: JSON.stringify(assignmentBody()) });
            resetAssignment(); await refresh();
        }); });
        $('edu-filter-status').addEventListener('change', renderTeacherSubmissions);
        $('edu-filter-assignment').addEventListener('change', renderTeacherSubmissions);
        $('edu-filter-student').addEventListener('input', renderTeacherSubmissions);
        $('edu-join-form').addEventListener('submit', (event) => { event.preventDefault(); run(async () => {
            await api('/api/education/join', { method: 'POST', body: JSON.stringify({ token: formValue(event.target, 'token') }) });
            event.target.reset(); await refresh();
        }); });
        $('edu-detail-close').addEventListener('click', () => $('edu-detail').close());
        $('edu-detail').addEventListener('close', () => { if (state.map) { state.map.remove(); state.map = null; } });
        $('edu-return').addEventListener('click', () => run(async () => {
            await api(`/api/education/submissions/${state.submissionId}/review`, { method: 'POST',
                body: JSON.stringify({ action: 'revision', comment: formValue($('edu-review-form'), 'comment') }) });
            $('edu-detail').close(); await refresh();
        }));
        $('edu-review-form').addEventListener('submit', (event) => { event.preventDefault(); run(async () => {
            await api(`/api/education/submissions/${state.submissionId}/review`, { method: 'POST',
                body: JSON.stringify({ action: 'reviewed', score: Number(formValue(event.target, 'score')),
                    comment: formValue(event.target, 'comment') }) });
            $('edu-detail').close(); await refresh();
        }); });
    }

    bind();
    run(async () => {
        const authResponse = await fetch('/api/auth/me', { credentials: 'same-origin', cache: 'no-store' });
        if (authResponse.status === 401) { status(''); $('edu-signin').hidden = false; return; }
        if (!authResponse.ok) throw new Error(`Не удалось проверить вход: HTTP ${authResponse.status}`);
        const auth = await authResponse.json();
        if (!auth.user) { status(''); $('edu-signin').hidden = false; return; }
        state.user = auth.user;
        $(teacher() ? 'edu-teacher' : 'edu-student').hidden = false;
        renderShortcuts();
        await refresh();
    });
})();
