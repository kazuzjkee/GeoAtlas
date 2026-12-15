(function () {
    'use strict';
    const $ = (id) => document.getElementById(id);
    const state = {
        user: null,
        groups: [],
        assignments: [],
        submissions: [],
        projects: [],
        templates: [],
        atlases: [],
        assignedAtlases: [],
        dashboard: null,
        notifications: { items: [], unread: 0 },
        groupId: null,
        assignmentId: null,
        submissionId: null,
        editingLayers: [],
        editingSettings: {},
        lastInviteToken: '',
        dialogOpener: null,
        map: null,
    };

    const REGION_LABELS = { rostov: 'Ростовская область', krasnodar: 'Краснодарский край', both: 'Оба региона' };
    const INDICATOR_LABELS = {
        population_avg: 'Среднегодовая численность населения',
        population_density: 'Плотность населения',
        natural_growth: 'Естественный прирост',
        migration_growth: 'Миграционный прирост',
        avg_wage: 'Среднемесячная заработная плата',
        investments: 'Инвестиции в основной капитал',
        housing_commissioned: 'Ввод жилья',
        preschool_places: 'Места в дошкольных учреждениях',
        doctors_per_10k: 'Обеспеченность врачами',
        retail_turnover: 'Оборот розничной торговли',
        budget_revenue: 'Доходы местного бюджета',
        industrial_output: 'Промышленное производство',
    };
    const STATUS_META = {
        overdue: { icon: '⏰', label: 'Просрочено', rank: 0 },
        revision: { icon: '↩️', label: 'Требует доработки', rank: 1 },
        in_progress: { icon: '📝', label: 'В процессе', rank: 2 },
        not_started: { icon: '🆕', label: 'Не начато', rank: 3 },
        submitted: { icon: '⏳', label: 'Отправлено · На проверке', rank: 4 },
        reviewed: { icon: '✅', label: 'Проверено', rank: 5 },
        draft: { icon: '📝', label: 'Черновик', rank: 6 },
        published: { icon: '📢', label: 'Опубликовано', rank: 6 },
        archived: { icon: '📦', label: 'Архив', rank: 7 },
    };
    const TOOL_META = {
        laboratory: { path: '/laboratory', label: 'Открыть в лаборатории', name: 'Пространственная лаборатория' },
        studio: { path: '/studio', label: 'Открыть конструктор карт', name: 'Map Studio' },
        timeline: { path: '/timeline', label: 'Открыть Атлас во времени', name: 'Атлас во времени' },
        hydrology: { path: '/hydrology', label: 'Открыть Гидрологию', name: 'Гидрология' },
    };

    const metaStatus = (value) => STATUS_META[value] || { icon: '•', label: String(value || '—'), rank: 9 };
    const labelStatus = (value) => metaStatus(value).label;
    const regionName = (value) => REGION_LABELS[value] || value || '—';

    function statusPill(value) {
        const m = metaStatus(value);
        const span = document.createElement('span');
        span.className = `edu-pill edu-pill-${String(value || 'draft').replace(/[^a-z_]/gi, '')}`;
        span.textContent = `${m.icon} ${m.label}`;
        return span;
    }

    function announce(msg) {
        if (window.GeoAtlasA11y && typeof window.GeoAtlasA11y.announce === 'function') {
            window.GeoAtlasA11y.announce(msg);
        }
    }

    async function api(path, options) {
        const response = await fetch(path, {
            credentials: 'same-origin',
            cache: 'no-store',
            headers: { 'Content-Type': 'application/json' },
            ...options,
        });
        const data = await response.json().catch(() => ({}));
        if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : `Ошибка HTTP ${response.status}`);
        return data;
    }

    function status(message, error) {
        const box = $('edu-status');
        if (!box) return;
        box.textContent = message || '';
        box.classList.toggle('error', !!error);
    }

    async function run(work) {
        status('');
        try {
            await work();
        } catch (error) {
            status(error.message, true);
        }
    }

    function empty(box, message) {
        if (!box) return;
        box.replaceChildren();
        if (message) {
            const p = text('p', message, 'edu-empty');
            box.appendChild(p);
        }
    }

    function text(tag, value, className) {
        const node = document.createElement(tag);
        node.textContent = value == null ? '' : String(value);
        if (className) node.className = className;
        return node;
    }

    function button(label, action, className = 'ga-btn') {
        const node = text('button', label, className);
        node.type = 'button';
        node.addEventListener('click', () => run(action));
        return node;
    }

    function item(title, detail, pillValue = null) {
        const node = document.createElement('div');
        node.className = 'edu-item';
        const head = document.createElement('div');
        head.className = 'edu-item-head';
        head.append(text('strong', title));
        if (pillValue) head.append(statusPill(pillValue));
        node.append(head);
        if (detail) node.append(text('p', detail, 'edu-meta'));
        return node;
    }

    function nextSteps(box, items) {
        const links = items.map(([url, label]) => {
            const link = text('a', label, 'edu-step-link');
            link.href = url;
            return link;
        });
        actions(box, ...links);
    }

    function actions(node, ...children) {
        const row = document.createElement('div');
        row.className = 'edu-actions';
        row.append(...children);
        node.append(row);
    }

    function date(value) {
        return value ? new Date(value * 1000).toLocaleString('ru-RU') : 'без срока';
    }

    function teacher() {
        return ['teacher', 'dean', 'admin'].includes(state.user?.role);
    }

    function formValue(form, name) {
        return form.elements.namedItem(name)?.value?.trim() || '';
    }

    function assignmentTool(spec) {
        const s = spec?.initial_settings || {};
        if (Object.prototype.hasOwnProperty.call(s, 'hydrology')) return 'hydrology';
        if (s.studio) return 'studio';
        if (s.timeline) return 'timeline';
        return 'laboratory';
    }

    function assignmentToolUrl(entry) {
        const toolKey = assignmentTool(entry.specification);
        const tool = TOOL_META[toolKey] || TOOL_META.laboratory;
        const params = new URLSearchParams({ assignment: entry.id, return: '/education' });
        return { url: `${tool.path}?${params.toString()}`, label: tool.label, name: tool.name };
    }

    function sortStudentAssignments(list) {
        return [...list].sort((a, b) => {
            const ra = metaStatus(a.student_status).rank;
            const rb = metaStatus(b.student_status).rank;
            if (ra !== rb) return ra - rb;
            const da = a.specification?.due_at;
            const db = b.specification?.due_at;
            if (da != null && db != null && da !== db) return da - db;
            if (da != null && db == null) return -1;
            if (da == null && db != null) return 1;
            return (b.updated_at || 0) - (a.updated_at || 0);
        });
    }

    function renderShortcuts() {
        const box = $('edu-shortcuts');
        const pendingCount = state.submissions.filter((entry) => entry.status === 'submitted').length;
        const links = teacher()
            ? [
                ['#edu-teacher-submissions', pendingCount ? `Работы на проверку (${pendingCount})` : 'Работы на проверку'],
                ['#edu-assignment-form', 'Создать задание'],
                ['#edu-teacher-groups', 'Учебные группы'],
                ['/atlases', 'Конструктор атласов'],
            ]
            : [
                ['#edu-student-assignments', 'Активные задания'],
                ['#edu-projects', 'Мои исследования'],
                ['#edu-student-submissions', 'Работы и оценки'],
                ['#edu-results-history', 'История результатов'],
            ];
        box.replaceChildren();
        links.forEach(([href, label]) => {
            const anchor = text('a', label, 'ga-btn');
            anchor.href = href;
            box.append(anchor);
        });
        box.hidden = false;
    }

    function renderOverview(metrics) {
        const box = $('edu-overview');
        empty(box);
        box.hidden = false;
        metrics.forEach(([label, value, hint]) => {
            const card = document.createElement('div');
            card.className = 'edu-metric';
            card.append(text('span', label), text('strong', value));
            if (hint) card.append(text('small', hint));
            box.append(card);
        });
    }

    async function refresh() {
        const [groupData, assignmentData, submissionData, notifData] = await Promise.all([
            api('/api/education/groups'),
            api('/api/education/assignments'),
            api('/api/education/submissions'),
            api('/api/education/notifications').catch(() => ({ items: [], unread: 0 })),
        ]);
        state.groups = groupData.groups || [];
        state.assignments = assignmentData.assignments || [];
        state.submissions = submissionData.submissions || [];
        state.notifications = notifData || { items: [], unread: 0 };

        if (teacher()) {
            const [tplData, atlasData, projData] = await Promise.all([
                api('/api/education/templates'),
                api('/api/atlases?scope=all').catch(() => ({ atlases: [] })),
                api('/api/laboratory/projects').catch(() => ({ projects: [] })),
            ]);
            state.templates = tplData.templates || [];
            state.atlases = atlasData.atlases || [];
            state.projects = projData.projects || [];
            renderTeacher();
            const submitted = state.submissions.filter((entry) => entry.status === 'submitted').length;
            const revision = state.submissions.filter((entry) => entry.status === 'revision').length;
            const reviewed = state.submissions.filter((entry) => entry.status === 'reviewed').length;
            const publishedAsg = state.assignments.filter((entry) => entry.status === 'published').length;
            renderOverview([
                ['Группы', state.groups.length, `активных: ${state.groups.filter((g) => !g.archived).length}`],
                ['Задания', state.assignments.length, `опубликовано: ${publishedAsg}`],
                ['На проверке', submitted, revision ? `на доработке: ${revision}` : 'ожидают оценки'],
                ['Проверено', reviewed, 'оценено вручную'],
                ['Уведомления', state.notifications.unread || 0, `всего: ${(state.notifications.items || []).length}`],
            ]);
        } else {
            const [projData, atlasData, dashData] = await Promise.all([
                api('/api/laboratory/projects'),
                api('/api/atlases/assigned/me').catch(() => ({ assigned: [] })),
                api('/api/student/dashboard').catch(() => null),
            ]);
            state.projects = projData.projects || [];
            state.assignedAtlases = atlasData.assigned || [];
            state.dashboard = dashData;
            renderStudent();

            const totalAsg = state.assignments.length;
            const attentionAsg = state.assignments.filter((a) => ['overdue', 'revision', 'in_progress', 'not_started'].includes(a.student_status)).length;
            const reviewedSubs = state.submissions.filter((s) => s.status === 'reviewed').length;
            const doneAsg = state.assignments.filter((a) => ['submitted', 'reviewed'].includes(a.student_status)).length;
            const pct = totalAsg > 0 ? `${Math.round((doneAsg / totalAsg) * 100)}%` : '0%';
            renderOverview([
                ['Мои группы', state.groups.length, state.groups.length ? 'активное обучение' : 'вступите по коду'],
                ['Текущие задания', attentionAsg, `всего назначено: ${totalAsg}`],
                ['Проверенные работы', reviewedSubs, `всего попыток: ${state.submissions.length}`],
                ['Назначенные атласы', state.assignedAtlases.length, 'учебные модули'],
                ['Прогресс заданий', pct, totalAsg ? `сдано ${doneAsg} из ${totalAsg}` : 'пока нет заданий'],
                ['Уведомления', state.notifications.unread || 0, `всего: ${(state.notifications.items || []).length}`],
            ]);
        }
        renderShortcuts();
        renderWorkspaceHub();
        renderNotificationsData(state.notifications);
    }

    function renderWorkspaceHub() {
        const hub = $('edu-workspace-hub');
        const recentCtxBox = $('edu-recent-context');
        const recentProjBox = $('edu-recent-projects');
        if (!hub || !recentCtxBox || !recentProjBox) return;

        const wsCtx = window.GeoAtlasWorkspace?.context;
        const recent = wsCtx ? wsCtx.getRecent(5) : [];
        empty(recentCtxBox, recent.length ? '' : 'Недавних переходов по картам пока нет. Откройте карту, аналитику, Map Studio или лабораторию — контекст сохранится автоматически.');
        if (!recent.length) nextSteps(recentCtxBox, [
            ['/#regions-section', 'Выбрать регион'], ['/analytics?tab=compare', 'Сравнить территории'],
        ]);
        recent.forEach((entry) => {
            const detailParts = [
                entry.regionTitle || regionName(entry.region),
                entry.oktmo ? `ОКТМО ${entry.oktmo}` : '',
                entry.indicator ? `показатель: ${INDICATOR_LABELS[entry.indicator] || entry.indicator}` : '',
                entry.year ? `год: ${entry.year}` : '',
                entry.updatedAt ? new Date(entry.updatedAt).toLocaleString('ru-RU') : '',
            ].filter(Boolean);
            const title = entry.label ? `${entry.moduleTitle || entry.module}: ${entry.label}` : (entry.moduleTitle || entry.module);
            const row = item(title, detailParts.join(' · '));
            const resumeLink = text('a', 'Продолжить →', 'ga-btn ga-btn-primary');
            resumeLink.href = entry.path || '/analytics';
            actions(row, resumeLink);
            recentCtxBox.append(row);
        });
        if ($('edu-recent-clear')) $('edu-recent-clear').hidden = !recent.length;

        empty(recentProjBox);
        const recentProjects = [...(state.projects || [])]
            .sort((a, b) => (b.updated_at || 0) - (a.updated_at || 0))
            .slice(0, 3);
        recentProjects.forEach((project) => {
            const pm = projectModule(project);
            const row = item(project.title, `${pm.label} · ${regionName(project.region)} · обновлено ${date(project.updated_at)}`);
            const openLink = text('a', 'Открыть проект', 'ga-btn');
            openLink.href = `${pm.path}?${new URLSearchParams({ project: String(project.id), return: '/education' }).toString()}`;
            actions(row, openLink);
            recentProjBox.append(row);
        });

        if (!teacher()) {
            const nextAsg = sortStudentAssignments(state.assignments).find((a) => ['overdue', 'revision', 'in_progress', 'not_started'].includes(a.student_status));
            if (nextAsg) {
                const toolInfo = assignmentToolUrl(nextAsg);
                const row = item(`Задание: ${nextAsg.specification.title}`, `${regionName(nextAsg.specification.region)} · срок: ${date(nextAsg.specification.due_at)}`, nextAsg.student_status);
                const openLink = text('a', toolInfo.label, 'ga-btn ga-btn-primary');
                openLink.href = toolInfo.url;
                actions(row, openLink);
                recentProjBox.append(row);
            }
            const firstAtlas = (state.assignedAtlases || [])[0];
            if (firstAtlas) {
                const row = item(`Атлас: ${firstAtlas.title} (v${firstAtlas.version})`, `${firstAtlas.group_name} · ${firstAtlas.self_completed_chapters}/${firstAtlas.total_chapters} гл.`);
                const atlasLink = text('a', 'Продолжить атлас', 'ga-btn');
                atlasLink.href = `/atlases?${new URLSearchParams({ atlas: firstAtlas.atlas_id, version: String(firstAtlas.version), return: '/education' }).toString()}`;
                actions(row, atlasLink);
                recentProjBox.append(row);
            }
        } else {
            const pendingSub = state.submissions.find((s) => s.status === 'submitted');
            if (pendingSub) {
                const row = item(`На проверке: ${pendingSub.student_name}`, `${pendingSub.snapshot?.assignment_specification?.title || pendingSub.assignment_id} · попытка ${pendingSub.attempt}`, pendingSub.status);
                actions(row, button('Открыть работу', () => showSubmission(pendingSub.id), 'ga-btn ga-btn-primary'));
                recentProjBox.append(row);
            }
        }

        if (!recentProjBox.childNodes.length) {
            empty(recentProjBox, teacher()
                ? 'Нет работ на проверке. Подберите практическую работу для своей группы или подготовьте карту к занятию.'
                : 'Сохранённых проектов и активных задач пока нет. Создайте карту или сохраните исследование, чтобы позже продолжить его здесь.');
            nextSteps(recentProjBox, [
                [teacher() ? '/help#works' : '/laboratory', teacher() ? 'Банк практических работ' : 'Начать исследование'],
                ['/studio', 'Создать карту'],
            ]);
        }
        hub.hidden = false;
    }

    function renderTeacher() {
        const box = $('edu-teacher-groups');
        empty(box, state.groups.length ? '' : 'Учебных групп пока нет. Создайте первую группу в форме выше, чтобы пригласить студентов и выдавать задания.');
        state.groups.forEach((group) => {
            const row = item(group.name, `${group.discipline} · ${group.member_count} участников · ${group.archived ? 'архив' : 'активна'}`);
            row.dataset.groupId = group.id;
            if (state.groupId === group.id) row.classList.add('is-highlight');
            actions(row, button(state.groupId === group.id ? 'Выбрана' : 'Открыть', () => selectGroup(group.id)));
            box.append(row);
        });

        const groupSel = $('edu-asg-group');
        if (groupSel) {
            const prevG = groupSel.value || state.groupId || '';
            groupSel.replaceChildren();
            if (!state.groups.length) {
                groupSel.add(new Option('Сначала создайте группу', ''));
            } else {
                state.groups.forEach((g) => groupSel.add(new Option(`${g.name} (${g.discipline})`, g.id)));
                if (prevG && state.groups.some((g) => g.id === prevG)) groupSel.value = prevG;
                else if (state.groups[0]) groupSel.value = state.groups[0].id;
            }
        }

        const template = $('edu-template');
        const tplVal = template.value;
        template.replaceChildren(new Option('Новый черновик', ''));
        state.templates.forEach((entry) => template.add(new Option(entry.title, entry.id)));
        if (tplVal && state.templates.some((e) => e.id === tplVal)) template.value = tplVal;

        const atlasSel = $('edu-assignment-atlas');
        if (atlasSel) {
            const prevAtlas = atlasSel.value;
            atlasSel.replaceChildren(new Option('Без привязки к атласу', ''));
            state.atlases.forEach((a) => atlasSel.add(new Option(`${a.title} (${a.status === 'published' ? `v${a.current_version}` : 'черновик'})`, a.id)));
            if (prevAtlas && state.atlases.some((a) => a.id === prevAtlas)) atlasSel.value = prevAtlas;
        }

        const filter = $('edu-filter-assignment');
        const selected = filter.value;
        filter.replaceChildren(new Option('Все задания', ''));
        state.assignments.forEach((entry) => filter.add(new Option(entry.specification.title, entry.id)));
        filter.value = selected && state.assignments.some((entry) => entry.id === selected) ? selected : '';

        const scopeBar = $('edu-teacher-scope-bar');
        const activeGroup = state.groups.find((g) => g.id === state.groupId);
        if (scopeBar) {
            scopeBar.hidden = !activeGroup;
            if (activeGroup) $('edu-teacher-scope-label').textContent = `Активный фильтр по группе: ${activeGroup.name} (${activeGroup.discipline})`;
        }

        renderAssignments();
        renderTeacherSubmissions();
        if (state.groupId && state.groups.some((group) => group.id === state.groupId)) {
            run(() => selectGroup(state.groupId));
        } else {
            state.groupId = null;
            $('edu-group-management').hidden = true;
            $('edu-gradebook').hidden = true;
            $('edu-selected-group').textContent = 'Выберите группу слева для управления составом, приглашениями и журналом.';
        }
    }

    async function selectGroup(groupId) {
        if (state.groupId !== groupId) {
            state.lastInviteToken = '';
            const tokenBox = $('edu-invite-token');
            if (tokenBox) { tokenBox.hidden = true; tokenBox.textContent = ''; }
            const copyRow = $('edu-invite-copy-row');
            if (copyRow) copyRow.hidden = true;
            const copyStatus = $('edu-invite-copy-status');
            if (copyStatus) copyStatus.textContent = '';
        }
        state.groupId = groupId;
        document.querySelectorAll('#edu-teacher-groups [data-group-id]').forEach((row) => {
            const active = row.dataset.groupId === groupId;
            row.classList.toggle('is-highlight', active);
            const btn = row.querySelector('button');
            if (btn) btn.textContent = active ? 'Выбрана' : 'Открыть';
        });
        const groupSel = $('edu-asg-group');
        if (groupSel && Array.from(groupSel.options).some((o) => o.value === groupId)) {
            groupSel.value = groupId;
        }
        const group = (await api(`/api/education/groups/${groupId}`)).group;
        $('edu-selected-group').textContent = `${group.name} · ${group.discipline}${group.archived ? ' · архив' : ''}`;
        $('edu-group-management').hidden = false;
        $('edu-invite-create').disabled = !!group.archived;
        $('edu-group-archive').disabled = !!group.archived;
        $('edu-gradebook').hidden = false;
        $('edu-gradebook').href = `/api/education/groups/${encodeURIComponent(groupId)}/gradebook.csv`;

        const scopeBar = $('edu-teacher-scope-bar');
        if (scopeBar) {
            scopeBar.hidden = false;
            $('edu-teacher-scope-label').textContent = `Активный фильтр по группе: ${group.name} (${group.discipline})`;
        }

        const members = $('edu-members');
        empty(members, group.members.length ? '' : 'В этой группе пока нет студентов. Нажмите «Создать приглашение на 72 часа» и передайте код студентам.');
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
        empty(inviteBox, invites.length ? '' : 'Приглашений пока нет. Нажмите «Создать приглашение на 72 часа» выше.');
        invites.forEach((invite) => {
            const row = item(invite.revoked ? 'Отозвано' : `Действует до ${date(invite.expires_at)}`, `ID: ${invite.id}`);
            if (!invite.revoked) {
                actions(row, button('Отозвать', async () => {
                    await api(`/api/education/groups/${groupId}/invites/${invite.id}`, { method: 'DELETE' });
                    await selectGroup(groupId);
                }));
            }
            inviteBox.append(row);
        });
        renderAssignments();
        renderTeacherSubmissions();
    }

    function renderAssignments() {
        const box = $('edu-teacher-assignments');
        const list = state.assignments.filter((entry) => !state.groupId || entry.group_id === state.groupId);
        empty(box, list.length ? '' : (state.groupId ? 'В выбранной группе заданий пока нет. Заполните конструктор заданий слева и нажмите «Сохранить задание».' : 'Заданий пока нет. Выберите группу и создайте задание по шаблону или с нуля.'));
        list.forEach((entry) => {
            const spec = entry.specification;
            const tool = TOOL_META[assignmentTool(spec)]?.name || 'Лаборатория';
            const atlasTitle = spec.initial_settings?.atlas_title;
            const detail = [
                `версия ${entry.current_version}`,
                regionName(spec.region),
                `инструмент: ${tool}`,
                spec.due_at ? `срок: ${date(spec.due_at)}` : 'без срока',
                atlasTitle ? `атлас: ${atlasTitle}` : '',
            ].filter(Boolean).join(' · ');
            const row = item(spec.title, detail, entry.status);
            const controls = [button('Редактировать', () => editAssignment(entry))];
            if (entry.status === 'draft') {
                controls.push(button('Опубликовать', async () => {
                    await api(`/api/education/assignments/${entry.id}/status?status=published`, { method: 'PATCH' });
                    await refresh();
                }));
            }
            if (entry.status !== 'archived') {
                controls.push(button('В архив', async () => {
                    await api(`/api/education/assignments/${entry.id}/status?status=archived`, { method: 'PATCH' });
                    await refresh();
                }));
            }
            actions(row, ...controls);
            box.append(row);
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
        if ($('edu-assignment-tool')) $('edu-assignment-tool').value = assignmentTool(spec);
        if ($('edu-assignment-atlas')) $('edu-assignment-atlas').value = spec.initial_settings?.atlas_id || '';
    }

    function editAssignment(entry) {
        state.assignmentId = entry.id;
        state.groupId = entry.group_id;
        state.editingLayers = entry.specification.layers || [];
        state.editingSettings = JSON.parse(JSON.stringify(entry.specification.initial_settings || {}));
        fillAssignment(entry.specification);
        $('edu-assignment-form').scrollIntoView({ behavior: 'smooth' });
    }

    function resetAssignment() {
        state.assignmentId = null;
        state.editingLayers = [];
        state.editingSettings = {};
        $('edu-assignment-form').reset();
        if ($('edu-assignment-tool')) $('edu-assignment-tool').value = 'laboratory';
        if ($('edu-assignment-atlas')) $('edu-assignment-atlas').value = '';
    }

    function assignmentBody() {
        const form = $('edu-assignment-form');
        const stamp = (name) => { const raw = formValue(form, name); return raw ? new Date(raw).getTime() / 1000 : null; };
        const settings = JSON.parse(JSON.stringify(state.editingSettings || {}));
        const selectedTool = $('edu-assignment-tool')?.value || 'laboratory';
        const prevStudio = settings.studio;
        const prevTimeline = settings.timeline;
        const prevHydro = settings.hydrology;
        delete settings.studio;
        delete settings.timeline;
        delete settings.hydrology;
        if (selectedTool === 'studio') {
            settings.studio = prevStudio || { source: 'history', indicator: 'population_density', method: 'choropleth' };
        } else if (selectedTool === 'timeline') {
            settings.timeline = prevTimeline || { indicator: 'population_avg' };
        } else if (selectedTool === 'hydrology') {
            settings.hydrology = prevHydro || {};
        }

        const atlasId = $('edu-assignment-atlas')?.value || '';
        if (atlasId) {
            const atlasObj = state.atlases.find((a) => a.id === atlasId);
            settings.atlas_id = atlasId;
            if (atlasObj) settings.atlas_title = atlasObj.title;
        } else {
            delete settings.atlas_id;
            delete settings.atlas_title;
        }

        return {
            title: formValue(form, 'title'),
            goal: formValue(form, 'goal'),
            description: formValue(form, 'description'),
            instruction: formValue(form, 'instruction'),
            region: formValue(form, 'region'),
            kind: formValue(form, 'kind'),
            opens_at: stamp('opens_at'),
            due_at: stamp('due_at'),
            max_score: Number(formValue(form, 'max_score')),
            rubric: formValue(form, 'rubric'),
            allow_resubmit: form.elements.namedItem('allow_resubmit').checked,
            layers: state.templates.find((entry) => entry.id === $('edu-template').value)?.layers || state.editingLayers || [],
            initial_settings: settings,
        };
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
        empty(box, list.length ? '' : 'Работ по выбранному фильтру нет. Когда студенты отправят исследования, они появятся в таблице для ручной проверки.');
        if (!list.length) return;

        const table = document.createElement('table');
        table.className = 'edu-table';
        const thead = document.createElement('thead');
        const hrow = document.createElement('tr');
        ['Студент', 'Задание', 'Статус', 'Попытка / Дата', 'Оценка и комментарий', 'Действие'].forEach((h) => hrow.append(text('th', h)));
        thead.append(hrow);

        const tbody = document.createElement('tbody');
        list.forEach((entry) => {
            const tr = document.createElement('tr');
            tr.className = 'edu-item';
            const lastReview = (entry.reviews || []).at(-1);
            const title = entry.snapshot?.assignment_specification?.title || entry.assignment_id;
            const scoreTxt = lastReview
                ? `${lastReview.score != null ? `${lastReview.score} балл.` : 'Без оценки'}${lastReview.comment ? ` · ${lastReview.comment}` : ''}`
                : 'Ожидает проверки';
            const tdStudent = text('td', entry.student_name);
            const tdTitle = text('td', title);
            const tdStatus = document.createElement('td');
            tdStatus.append(statusPill(entry.status));
            const tdMeta = text('td', `Попытка ${entry.attempt} · ${date(entry.submitted_at)}`);
            const tdScore = text('td', scoreTxt);
            const tdAct = document.createElement('td');
            tdAct.append(button('Открыть работу', () => showSubmission(entry.id)));
            tr.append(tdStudent, tdTitle, tdStatus, tdMeta, tdScore, tdAct);
            tbody.append(tr);
        });
        table.append(thead, tbody);
        box.append(table);
    }

    function projectModule(project) {
        const title = project.title || '';
        const desc = project.description || '';
        if (project.state?.hydrology || /^Гидрология\s*·/i.test(title)) {
            return { key: 'hydrology', label: 'Гидрология', path: '/hydrology' };
        }
        if (project.state?.studio || /^Map Studio\s*·/i.test(title)) {
            return { key: 'studio', label: 'Map Studio', path: '/studio' };
        }
        if (project.state?.timeline || project.state?.timelineAnalysis || /Time Atlas/i.test(desc)) {
            return { key: 'timeline', label: 'Атлас во времени', path: '/timeline' };
        }
        if (project.state?.sentinel || (project.state?.layers || []).some((l) => l.id === 'sentinel' && l.visible) || /Sentinel|ДЗЗ/i.test(`${title} ${desc}`)) {
            return { key: 'sentinel', label: 'ДЗЗ Sentinel-2', path: '/laboratory' };
        }
        return { key: 'laboratory', label: 'Лаборатория', path: '/laboratory' };
    }

    function findLinkedAssignmentForProject(project) {
        const workMatch = state.assignments.find((a) => Number(a.work_project_id) === Number(project.id));
        if (workMatch) return { assignment: workMatch, linked: true };
        const subMatch = state.submissions.find((s) => Number(s.snapshot?.project_id) === Number(project.id));
        if (subMatch) {
            const asg = state.assignments.find((a) => a.id === subMatch.assignment_id);
            if (asg) return { assignment: asg, linked: true };
        }
        const regionMatch = state.assignments.find((a) => a.specification?.region === project.region && ['overdue', 'revision', 'in_progress', 'not_started'].includes(a.student_status));
        if (regionMatch) return { assignment: regionMatch, linked: false };
        return null;
    }

    function jumpToAssignmentCard(assignmentId, projectId = null) {
        const card = $(`edu-assignment-${assignmentId}`);
        if (!card) return;
        if (projectId) {
            const sel = card.querySelector('select');
            if (sel && Array.from(sel.options).some((opt) => opt.value === String(projectId))) {
                sel.value = String(projectId);
            }
        }
        card.classList.add('is-highlight');
        card.scrollIntoView({ behavior: 'smooth', block: 'center' });
        setTimeout(() => card.classList.remove('is-highlight'), 2200);
        announce('Переход к карточке задания');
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

        const countEl = $('edu-projects-count');
        if (countEl) {
            countEl.textContent = state.projects.length
                ? `Показано исследований: ${filtered.length} из ${state.projects.length}`
                : '';
        }

        empty(projects, filtered.length ? '' : (state.projects.length ? 'По заданным фильтрам исследования не найдены.' : 'Сохранённых исследований пока нет. Откройте лабораторию или конструктор карт и сохраните первый проект.'));
        if (!state.projects.length) nextSteps(projects, [['/laboratory', 'Лаборатория'], ['/studio', 'Конструктор карт']]);
        filtered.forEach((project) => {
            const pm = projectModule(project);
            const row = item(project.title, `${regionName(project.region)} · обновлено ${date(project.updated_at)}`);
            const badge = text('span', pm.label, 'edu-pill');
            row.querySelector('.edu-item-head')?.append(badge);

            const btns = [
                button('Открыть', () => {
                    const params = new URLSearchParams({ project: String(project.id), return: '/education' });
                    location.href = `${pm.path}?${params.toString()}`;
                }),
            ];
            const linkInfo = findLinkedAssignmentForProject(project);
            if (linkInfo) {
                btns.push(button(linkInfo.linked ? 'К заданию' : 'Выбрать для задания', () => {
                    jumpToAssignmentCard(linkInfo.assignment.id, project.id);
                }));
            }
            actions(row, ...btns);
            projects.append(row);
        });
    }

    function renderPriorityFeed(sortedAssignments) {
        const feed = $('edu-priority-feed');
        if (!feed) return;
        empty(feed);
        if (!sortedAssignments.length) {
            empty(feed, state.groups.length
                ? 'Заданий пока нет. До следующего занятия можно пройти практикум или изучить учебный атлас.'
                : 'Для участия в группе запросите у преподавателя код приглашения. Для самостоятельной работы группа не нужна.');
            nextSteps(feed, [
                [state.groups.length ? '/atlases' : '#edu-join-token', state.groups.length ? 'Открыть атласы' : 'Ввести код'],
                ['/practicum', 'Перейти к практикуму'],
            ]);
            return;
        }

        const urgent = sortedAssignments.filter((entry) => ['overdue', 'revision', 'in_progress', 'not_started'].includes(entry.student_status));
        const itemsToShow = urgent.length ? urgent.slice(0, 6) : sortedAssignments.slice(0, 4);

        itemsToShow.forEach((entry) => {
            const spec = entry.specification;
            const st = entry.student_status;
            const card = document.createElement('article');
            card.className = `edu-priority-item${st === 'overdue' ? ' is-overdue' : st === 'revision' ? ' is-revision' : ''}`;

            const top = document.createElement('div');
            const head = document.createElement('div');
            head.className = 'edu-item-head';
            head.append(text('strong', spec.title), statusPill(st));
            const dueText = spec.due_at ? `Срок: ${date(spec.due_at)}` : 'Без срока сдачи';
            const toolInfo = assignmentToolUrl(entry);
            top.append(
                head,
                text('p', `${regionName(spec.region)} · ${dueText} · до ${spec.max_score} балл.`, 'edu-meta'),
                text('p', spec.goal, 'edu-meta'),
            );

            const btns = [
                button(toolInfo.label, () => { location.href = toolInfo.url; }, st === 'overdue' || st === 'revision' ? 'ga-btn ga-btn-primary' : 'ga-btn'),
                button('К карточке задания', () => jumpToAssignmentCard(entry.id)),
            ];
            if (spec.initial_settings?.atlas_id) {
                const atlasLink = text('a', '📚 Атлас', 'ga-btn');
                atlasLink.href = `/atlases?atlas=${encodeURIComponent(spec.initial_settings.atlas_id)}&return=${encodeURIComponent('/education')}`;
                btns.push(atlasLink);
            }
            card.append(top);
            actions(card, ...btns);
            feed.append(card);
        });
    }

    function renderResultsHistory() {
        const sumBox = $('edu-results-summary');
        const wrap = $('edu-results-history');
        if (!sumBox || !wrap) return;
        sumBox.replaceChildren();
        wrap.replaceChildren();

        const dash = state.dashboard;
        if (!dash) {
            wrap.append(text('p', 'Сведения о результатах временно недоступны.', 'edu-empty'));
            return;
        }
        const stats = dash.stats || {};
        const prac = dash.practicum || {};
        const terms = dash.terms || {};
        const chips = [
            `Тесты на карте: ${stats.total_tests ?? 0}`,
            `Средняя точность: ${stats.avg_accuracy != null ? `${stats.avg_accuracy}%` : '—'}`,
            `Практикум: ${prac.total_attempts ?? 0}${prac.accuracy != null ? ` (${prac.accuracy}%)` : ''}`,
            `Термины к повторению: ${terms.due_count ?? 0}`,
        ];
        chips.forEach((lbl) => sumBox.append(text('span', lbl, 'edu-pill')));

        const tests = Array.isArray(dash.recent_history) ? dash.recent_history : [];
        const attempts = Array.isArray(prac.recent_attempts) ? prac.recent_attempts : [];
        if (!tests.length && !attempts.length) {
            const box = document.createElement('div');
            box.className = 'edu-empty';
            box.append(
                text('p', 'Пройденных тестов и попыток в практикуме пока нет.'),
                (() => {
                    const row = document.createElement('div');
                    row.className = 'edu-actions';
                    const a1 = text('a', 'Перейти к картам и тестам', 'ga-btn');
                    a1.href = '/#regions-section';
                    const a2 = text('a', 'Открыть Практикум', 'ga-btn');
                    a2.href = '/practicum';
                    row.append(a1, a2);
                    return row;
                })(),
            );
            wrap.append(box);
            return;
        }

        const VERIF_LABELS = {
            verified_exam: '✅ Экзамен',
            practice_unverified: '📝 Тренировка',
            legacy_unverified: '• Архивная запись',
        };
        const table = document.createElement('table');
        table.className = 'edu-table';
        const thead = document.createElement('thead');
        const hrow = document.createElement('tr');
        ['Дата', 'Модуль / Тип', 'Регион', 'Результат', 'Статус'].forEach((h) => hrow.append(text('th', h)));
        thead.append(hrow);
        const tbody = document.createElement('tbody');

        tests.forEach((r) => {
            const tr = document.createElement('tr');
            tr.append(
                text('td', r.date || (r.created_at ? date(r.created_at) : '—')),
                text('td', `Тест на карте (${r.quiz_type || 'общий'})`),
                text('td', regionName(r.region || 'rostov')),
                text('td', `${r.score ?? 0}/${r.max_score ?? 0} (${r.accuracy ?? 0}%)`),
                text('td', VERIF_LABELS[r.verification_status] || '📝 Тренировка'),
            );
            tbody.append(tr);
        });
        attempts.forEach((p) => {
            const tr = document.createElement('tr');
            tr.append(
                text('td', p.date || '—'),
                text('td', `Практикум · ${p.target_object_name || p.task_type || 'задание'}`),
                text('td', regionName(p.region || 'rostov')),
                text('td', p.is_correct ? 'Верно' : 'Ошибка'),
                text('td', '🧭 Практикум на карте'),
            );
            tbody.append(tr);
        });
        table.append(thead, tbody);
        wrap.append(table);
    }

    function renderStudent() {
        const groups = $('edu-student-groups');
        empty(groups, state.groups.length ? '' : 'Пока нет учебных групп. Введите код приглашения от преподавателя.');
        state.groups.forEach((group) => {
            const row = item(group.name, `${group.discipline} · ${group.archived ? 'архив' : 'активна'}`);
            actions(row, button('Покинуть', async () => {
                await api(`/api/education/groups/${group.id}/members/${state.user.id}`, { method: 'DELETE' });
                await refresh();
            }));
            groups.append(row);
        });

        const sortedAssignments = sortStudentAssignments(state.assignments);
        renderPriorityFeed(sortedAssignments);
        renderFilteredProjects();

        const atlBox = $('edu-assigned-atlases');
        if (atlBox) {
            const atlases = state.assignedAtlases || [];
            empty(atlBox, atlases.length ? '' : 'Назначенных учебных атласов пока нет. В библиотеке можно выбрать атлас для самостоятельного изучения.');
            atlases.forEach((a) => {
                const pct = a.total_chapters > 0 ? Math.round((a.self_completed_chapters / a.total_chapters) * 100) : 0;
                const duePart = a.due_at ? ` · срок: ${date(a.due_at)}` : '';
                const row = item(
                    `${a.title} (v${a.version})`,
                    `${a.group_name} · отмечено ${a.self_completed_chapters}/${a.total_chapters} гл. · просмотрено ${a.viewed_chapters}/${a.total_chapters}${duePart}`,
                );
                const bar = document.createElement('div');
                bar.className = 'edu-progress-bar';
                bar.setAttribute('aria-label', `Прогресс изучения атласа: ${pct}%`);
                const fill = document.createElement('span');
                fill.style.width = `${pct}%`;
                bar.append(fill);
                row.append(bar);
                actions(row, button('Открыть атлас', () => {
                    const params = new URLSearchParams({
                        atlas: a.atlas_id,
                        version: String(a.version),
                        return: '/education',
                    });
                    location.href = `/atlases?${params.toString()}`;
                }));
                atlBox.append(row);
            });
        }

        const assignments = $('edu-student-assignments');
        empty(assignments, sortedAssignments.length ? '' : 'Здесь появятся задания преподавателя с описанием работы и сроком сдачи.');
        sortedAssignments.forEach((entry) => {
            const spec = entry.specification;
            const row = item(
                spec.title,
                `${regionName(spec.region)} · срок: ${date(spec.due_at)} · максимум ${spec.max_score} баллов`,
                entry.student_status,
            );
            row.id = `edu-assignment-${entry.id}`;
            row.append(text('p', spec.goal));

            const selectLabel = document.createElement('label');
            selectLabel.textContent = 'Выберите сохранённое исследование';
            const projectSelect = document.createElement('select');
            projectSelect.setAttribute('aria-label', `Исследование для задания ${spec.title}`);
            projectSelect.append(new Option('Выберите сохранённое исследование', ''));
            state.projects
                .filter((project) => project.region === spec.region)
                .forEach((project) => projectSelect.add(new Option(project.title, String(project.id))));
            if (entry.work_project_id) projectSelect.value = String(entry.work_project_id);
            selectLabel.append(projectSelect);

            const noteLabel = document.createElement('label');
            noteLabel.textContent = 'Краткий вывод и пояснение';
            const description = document.createElement('textarea');
            description.placeholder = 'Краткий вывод и пояснение к работе';
            description.maxLength = 3000;
            description.rows = 2;
            noteLabel.append(description);

            row.append(selectLabel, noteLabel);

            const submit = button('Отправить исследование', async () => {
                if (!projectSelect.value) throw new Error('Выберите сохранённое исследование');
                await api(`/api/education/assignments/${entry.id}/submissions`, {
                    method: 'POST',
                    body: JSON.stringify({ project_id: Number(projectSelect.value), description: description.value.trim() }),
                });
                await refresh();
            }, 'ga-btn ga-btn-primary');
            submit.disabled = (spec.opens_at != null && Date.now() / 1000 < spec.opens_at)
                || (spec.due_at != null && Date.now() / 1000 > spec.due_at)
                || (entry.student_status === 'reviewed' && !spec.allow_resubmit)
                || (entry.student_status === 'submitted' && !spec.allow_resubmit);

            const toolInfo = assignmentToolUrl(entry);
            const openBtn = button(toolInfo.label, () => { location.href = toolInfo.url; });
            const actChildren = [openBtn, submit];
            if (spec.initial_settings?.atlas_id) {
                const atlasLink = text('a', `📚 ${spec.initial_settings.atlas_title || 'Учебный атлас'}`, 'ga-btn');
                atlasLink.href = `/atlases?atlas=${encodeURIComponent(spec.initial_settings.atlas_id)}&return=${encodeURIComponent('/education')}`;
                actChildren.push(atlasLink);
            }
            actions(row, ...actChildren);
            assignments.append(row);
        });

        const submissions = $('edu-student-submissions');
        empty(submissions, state.submissions.length ? '' : 'Отправленных работ пока нет. После сдачи здесь появятся статус проверки и комментарий преподавателя.');
        state.submissions.forEach((entry) => {
            const title = entry.snapshot.assignment_specification.title;
            const lastReview = entry.reviews.at(-1);
            const row = item(title, `попытка ${entry.attempt} · ${date(entry.submitted_at)}`, entry.status);
            if (lastReview) {
                row.append(text('p', `${lastReview.score === null ? '' : `Балл: ${lastReview.score}. `}${lastReview.comment || ''}`));
            }
            actions(row, button('Детали', () => showSubmission(entry.id)));
            submissions.append(row);
        });

        renderResultsHistory();
    }

    async function showSubmission(id) {
        state.dialogOpener = document.activeElement;
        const submission = (await api(`/api/education/submissions/${id}`)).submission;
        state.submissionId = id;
        const snap = submission.snapshot;
        $('edu-detail-title').textContent = `${snap.assignment_specification.title} · попытка ${submission.attempt}`;
        const body = $('edu-detail-body');
        empty(body);
        const objCount = (snap.state.objects || []).length;
        const cmpCount = (snap.state.compareItems || []).length;
        const summary = document.createElement('div');
        summary.className = 'edu-review-summary';
        summary.append(
            statusPill(submission.status),
            text('strong', `${snap.project_title}${submission.student_name ? ` · ${submission.student_name}` : ''}`),
            text('p', snap.description || snap.project_description || 'Без описания'),
            text('p', `Версия задания: ${submission.assignment_version}; регион: ${regionName(snap.region)}; макс. балл: ${snap.assignment_specification.max_score ?? '—'}`),
            text('p', `Слои: ${(snap.state.layers || []).filter((layer) => layer.visible).map((layer) => layer.id).join(', ') || 'не указаны'}`),
            text('p', `Пользовательские объекты: ${objCount}${cmpCount ? `; сравнений территорий: ${cmpCount}` : ''}`),
            text('p', `Критерии: ${snap.assignment_specification.rubric}`),
        );
        if (objCount || cmpCount) {
            const techDetails = document.createElement('details');
            const techSum = document.createElement('summary');
            techSum.textContent = 'Технические данные снимка (JSON)';
            techSum.style.cursor = 'pointer';
            const results = document.createElement('pre');
            results.textContent = JSON.stringify({ objects: snap.state.objects || [], compareItems: snap.state.compareItems || [] }, null, 2);
            techDetails.append(techSum, results);
            summary.append(techDetails);
        }
        body.append(summary);

        if (snap.state.analysisResults?.sentinel) {
            const satellite = snap.state.analysisResults.sentinel;
            summary.append(text('p', `Sentinel-2 L2A · ${satellite.date} · ${satellite.index?.toUpperCase()} · сетка ${satellite.pixel_size_m} м · версия ${satellite.manifest_version}.`));
            const detail = document.createElement('pre');
            detail.textContent = JSON.stringify(satellite, null, 2);
            summary.append(detail);
        }
        if (snap.state.timelineAnalysis) {
            const analysis = snap.state.timelineAnalysis;
            summary.append(text('p', `Time Atlas: ${analysis.indicator}; ${analysis.year_a}–${analysis.year_b}; ${analysis.method}; ${analysis.methodology || ''}`));
            summary.append(text('p', `Единица: ${analysis.unit || 'не указана'}; полнота: ${analysis.coverage ?? '—'} из ${analysis.total ?? '—'} МО. ${analysis.quality_note || ''}`));
            const temporalResults = Array.isArray(analysis.results) ? analysis.results : [];
            const chosenResults = analysis.selected?.length ? temporalResults.filter((row) => analysis.selected.includes(row.oktmo)) : temporalResults.slice(0, 10);
            const temporalPre = document.createElement('pre');
            temporalPre.textContent = JSON.stringify(chosenResults, null, 2);
            summary.append(temporalPre);
            const link = document.createElement('a');
            link.href = `/timeline?${new URLSearchParams({
                region: snap.region,
                indicator: analysis.indicator,
                ...(Number.isInteger(analysis.datasetVersion) ? {version:analysis.datasetVersion} : {}),
                year: String(analysis.year),
                oktmo: analysis.selected?.[0] || '',
            })}`;
            link.textContent = 'Открыть временную карту';
            summary.append(link);
        }
        if (snap.state.studio) {
            const studio = snap.state.studio;
            const snapshot = studio.snapshot || {};
            summary.append(text('p', `Map Studio: ${studio.source}, ${studio.indicator}, ${studio.year}; ${snapshot.coverage ?? '—'} МО с данными. ${snapshot.unit || ''}`));
            const values = document.createElement('pre');
            values.textContent = JSON.stringify({
                values: snapshot.values || {},
                limits: snapshot.limits || [],
                source: snapshot.attribution,
                note: snapshot.note,
                settings: studio.settings || {},
            }, null, 2);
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
                body.append(item(
                    review.action === 'reviewed' ? `Проверено · ${review.score} баллов` : 'Возвращено на доработку',
                    `${date(review.created_at)} · ${review.comment || 'Без комментария'}`,
                    review.action,
                ));
            });
        }
        $('edu-review-form').hidden = !teacher() || submission.status !== 'submitted';
        $('edu-review-map').hidden = false;
        const dlg = $('edu-detail');
        dlg.showModal();
        if (window.GeoAtlasA11y && typeof window.GeoAtlasA11y.trapFocus === 'function') {
            window.GeoAtlasA11y.trapFocus(dlg, state.dialogOpener);
        }
        renderReviewMap(snap);
    }

    function renderReviewMap(snapshot) {
        if (!window.L) { $('edu-review-map').hidden = true; return; }
        if (state.map) { state.map.remove(); state.map = null; }
        const center = snapshot.state.center || (snapshot.region === 'rostov' ? [40.0, 47.2] : [39.0, 44.6]);
        state.map = L.map('edu-review-map', { scrollWheelZoom: false }).setView([center[1], center[0]], snapshot.state.zoom || 7);
        L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
            maxZoom: 19,
            attribution: '© OpenStreetMap contributors',
        }).addTo(state.map);
        const objects = (snapshot.state.objects || []).filter((object) => object?.type === 'Feature' && object.geometry);
        if (objects.length) {
            const layer = L.geoJSON({ type: 'FeatureCollection', features: objects }).addTo(state.map);
            if (layer.getBounds().isValid()) state.map.fitBounds(layer.getBounds().pad(0.1));
        }
        setTimeout(() => state.map?.invalidateSize(), 100);
    }

    function renderNotificationsData(data) {
        const sec = $('notifications');
        sec.hidden = false;
        $('edu-unread-count').textContent = data.unread ? `(${data.unread} новых)` : '';
        const box = $('edu-notifications-list');
        empty(box, data.items.length ? '' : 'Новых уведомлений нет.');
        data.items.forEach((entry) => {
            const kindLabels = {
                submission_new: 'Получена работа',
                review_done: 'Работа проверена',
                assignment_new: 'Новое задание',
                assignment_updated: 'Задание обновлено',
                assignment_due: 'Срок сдачи скоро истекает',
                atlas_assigned: 'Назначен учебный атлас',
            };
            const headLabel = kindLabels[entry.kind] ? `${kindLabels[entry.kind]} — ${entry.message}` : entry.message;
            const row = item(headLabel, date(entry.created_at));
            if (!entry.read_at) {
                actions(row, button('Отметить прочитанным', async () => {
                    await api(`/api/education/notifications/${entry.id}/read`, { method: 'POST' });
                    const updated = await api('/api/education/notifications');
                    state.notifications = updated;
                    renderNotificationsData(updated);
                    if (typeof window.refreshGeoAtlasNotifications === 'function') {
                        window.refreshGeoAtlasNotifications();
                    }
                }));
            }
            box.append(row);
        });
        if (location.hash === '#notifications' && !sec._scrolled) {
            sec._scrolled = true;
            setTimeout(() => sec.scrollIntoView({ behavior: 'smooth', block: 'start' }), 80);
        }
    }

    async function copyInviteToken() {
        if (!state.lastInviteToken) return;
        const statusEl = $('edu-invite-copy-status');
        try {
            if (navigator.clipboard && navigator.clipboard.writeText) {
                await navigator.clipboard.writeText(state.lastInviteToken);
            } else {
                const ta = document.createElement('textarea');
                ta.value = state.lastInviteToken;
                ta.style.position = 'fixed';
                ta.style.opacity = '0';
                document.body.appendChild(ta);
                ta.select();
                document.execCommand('copy');
                ta.remove();
            }
            if (statusEl) statusEl.textContent = 'Код скопирован в буфер обмена.';
            announce('Код приглашения скопирован');
        } catch (_) {
            if (statusEl) statusEl.textContent = 'Скопируйте код из поля выше вручную.';
        }
    }

    function bind() {
        $('edu-recent-clear')?.addEventListener('click', () => {
            window.GeoAtlasWorkspace?.context?.clearRecent();
            renderWorkspaceHub();
            announce('История недавних переходов очищена');
        });
        $('edu-proj-q')?.addEventListener('input', renderFilteredProjects);
        $('edu-proj-mod')?.addEventListener('change', renderFilteredProjects);
        $('edu-proj-sort')?.addEventListener('change', renderFilteredProjects);

        $('edu-teacher-scope-clear')?.addEventListener('click', () => {
            state.groupId = null;
            renderTeacher();
        });

        $('edu-group-form').addEventListener('submit', (event) => {
            event.preventDefault();
            run(async () => {
                const form = event.target;
                await api('/api/education/groups', {
                    method: 'POST',
                    body: JSON.stringify({
                        name: formValue(form, 'name'),
                        discipline: formValue(form, 'discipline'),
                        description: formValue(form, 'description'),
                    }),
                });
                form.reset();
                await refresh();
            });
        });

        $('edu-invite-create').addEventListener('click', () => run(async () => {
            const data = await api(`/api/education/groups/${state.groupId}/invites`, { method: 'POST', body: JSON.stringify({ ttl_hours: 72 }) });
            state.lastInviteToken = data.invite.token;
            const box = $('edu-invite-token');
            box.hidden = false;
            box.textContent = `Код приглашения на 72 часа (передайте группе; отображается в этом окне): ${data.invite.token}`;
            if ($('edu-invite-copy-row')) $('edu-invite-copy-row').hidden = false;
            if ($('edu-invite-copy-status')) $('edu-invite-copy-status').textContent = '';
            await selectGroup(state.groupId);
        }));

        $('edu-invite-copy')?.addEventListener('click', copyInviteToken);

        $('edu-group-archive').addEventListener('click', () => run(async () => {
            await api(`/api/education/groups/${state.groupId}`, { method: 'PATCH', body: JSON.stringify({ archived: true }) });
            await refresh();
        }));

        $('edu-template').addEventListener('change', (event) => {
            const template = state.templates.find((entry) => entry.id === event.target.value);
            if (template) {
                state.assignmentId = null;
                state.editingLayers = template.layers;
                state.editingSettings = JSON.parse(JSON.stringify(template.initial_settings || {}));
                fillAssignment({
                    ...template,
                    max_score: 10,
                    description: template.report,
                    instruction: `${template.instruction}\nВопросы: ${template.questions.join(' ')}`,
                });
            }
        });

        $('edu-assignment-reset').addEventListener('click', resetAssignment);
        $('edu-assignment-form').addEventListener('submit', (event) => {
            event.preventDefault();
            run(async () => {
                const chosenGroup = formValue(event.target, 'group_id') || state.groupId;
                if (!chosenGroup) throw new Error('Сначала создайте или выберите учебную группу');
                state.groupId = chosenGroup;
                const url = state.assignmentId ? `/api/education/assignments/${state.assignmentId}` : `/api/education/groups/${chosenGroup}/assignments`;
                await api(url, { method: state.assignmentId ? 'PUT' : 'POST', body: JSON.stringify(assignmentBody()) });
                resetAssignment();
                await refresh();
            });
        });

        $('edu-filter-status').addEventListener('change', renderTeacherSubmissions);
        $('edu-filter-assignment').addEventListener('change', renderTeacherSubmissions);
        $('edu-filter-student').addEventListener('input', renderTeacherSubmissions);

        $('edu-join-form').addEventListener('submit', (event) => {
            event.preventDefault();
            run(async () => {
                const tok = formValue(event.target, 'token');
                if (!tok) throw new Error('Введите код приглашения преподавателя.');
                await api('/api/education/join', { method: 'POST', body: JSON.stringify({ token: tok }) });
                event.target.reset();
                await refresh();
            });
        });

        $('edu-detail-close').addEventListener('click', () => $('edu-detail').close());
        $('edu-detail').addEventListener('close', () => {
            if (state.map) { state.map.remove(); state.map = null; }
            if (state.dialogOpener && typeof state.dialogOpener.focus === 'function') {
                state.dialogOpener.focus();
                state.dialogOpener = null;
            }
        });

        $('edu-return').addEventListener('click', () => run(async () => {
            await api(`/api/education/submissions/${state.submissionId}/review`, {
                method: 'POST',
                body: JSON.stringify({ action: 'revision', comment: formValue($('edu-review-form'), 'comment') }),
            });
            $('edu-detail').close();
            await refresh();
        }));

        $('edu-review-form').addEventListener('submit', (event) => {
            event.preventDefault();
            run(async () => {
                await api(`/api/education/submissions/${state.submissionId}/review`, {
                    method: 'POST',
                    body: JSON.stringify({
                        action: 'reviewed',
                        score: Number(formValue(event.target, 'score')),
                        comment: formValue(event.target, 'comment'),
                    }),
                });
                $('edu-detail').close();
                await refresh();
            });
        });
    }

    bind();
    run(async () => {
        const authResponse = await fetch('/api/auth/me', { credentials: 'same-origin', cache: 'no-store' });
        if (authResponse.status === 401) { status(''); $('edu-signin').hidden = false; return; }
        if (!authResponse.ok) throw new Error(`Не удалось проверить вход: HTTP ${authResponse.status}`);
        const auth = await authResponse.json();
        if (!auth.user) { status(''); $('edu-signin').hidden = false; return; }
        state.user = auth.user;
        await refresh();
        $(teacher() ? 'edu-teacher' : 'edu-student').hidden = false;
    });
})();
