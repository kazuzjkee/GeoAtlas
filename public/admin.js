function escapeHtml(str) {
    if (!str) return '';
    return String(str)
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;')
        .replace(/'/g, '&#039;');
}

function resultStatusLabel(result) {
    return result.verification_status === 'verified_exam'
        ? (result.exam_status || 'Проверено сервером')
        : 'Непроверенный тренировочный результат';
}

let allResults = [];
    let allGroups = [];
    let activeSession = null;
    let sessionCountdownTimer = null;
    let allKnownStudents = [];
    let activeFilter = 'all';
    let searchQuery = '';
    let currentTeacher = null;
    let allTeachers = [];
    let rawServerResults = [];
    let rawServerGroups = [];

    function initData() {
        // Загрузка профиля преподавателя
        try {
            const teacherRaw = document.getElementById('server-teacher-data')?.textContent.trim();
            if (teacherRaw && teacherRaw !== '__SERVER_TEACHER_JSON__') {
                currentTeacher = JSON.parse(teacherRaw);
            }
        } catch (e) {}

        try {
            const allTRaw = document.getElementById('server-all-teachers-data')?.textContent.trim();
            if (allTRaw && allTRaw !== '__SERVER_ALL_TEACHERS_JSON__') {
                allTeachers = JSON.parse(allTRaw);
            }
        } catch (e) {}

        if (currentTeacher) {
            const orgTitle = document.getElementById('portal-org-title');
            const teacherNameEl = document.getElementById('teacher-fullname');
            const teacherOrgEl = document.getElementById('teacher-org');
            const teacherIdBadge = document.getElementById('teacher-id-badge');

            if (teacherNameEl && currentTeacher.full_name) {
                teacherNameEl.textContent = currentTeacher.full_name;
            }
            if (teacherOrgEl && currentTeacher.organization) {
                teacherOrgEl.textContent = currentTeacher.organization;
            }
            if (orgTitle && currentTeacher.organization) {
                const isAdminRole = currentTeacher.role === 'admin' || currentTeacher.role === 'dean';
                orgTitle.textContent = `${currentTeacher.organization} — ${isAdminRole ? 'Панель администратора' : 'Панель преподавателя'}`;
                if (isAdminRole) {
                    document.title = `Панель администратора | ${currentTeacher.organization}`;
                    const subEl = document.querySelector('.portal-subtitle');
                    if (subEl) subEl.textContent = 'Обзор платформы, аналитика, диагностика геоданных, управление картами и аудит';
                }
            }
            if (teacherIdBadge) {
                teacherIdBadge.textContent = currentTeacher.teacher_id || currentTeacher.username;
            }
        }

        // Загрузка результатов тестирования
        try {
            const raw = document.getElementById('server-results-data').textContent.trim();
            if (raw && raw !== '__SERVER_RESULTS_JSON__') {
                allResults = JSON.parse(raw);
            }
        } catch (e) {
            allResults = [];
        }

        // Загрузка учебных групп
        try {
            const grpRaw = document.getElementById('server-groups-data')?.textContent.trim();
            if (grpRaw && grpRaw !== '__SERVER_GROUPS_JSON__') {
                allGroups = JSON.parse(grpRaw);
            }
        } catch (e) {}

        buildKnownStudentsRoster();

        // Загрузка параметров активной сессии
        try {
            const sessRaw = document.getElementById('server-session-data')?.textContent.trim();
            if (sessRaw && sessRaw !== '__SERVER_SESSION_JSON__') {
                activeSession = JSON.parse(sessRaw);
            }
        } catch (e) {}


        updateKPIs();
        updateMistakesAnalytics();
        renderGroupsManager();
        renderDispatcherGroups();
        renderTable();

        rawServerResults = allResults.slice();
        rawServerGroups = allGroups.slice();

        const isDean = currentTeacher && (
            currentTeacher.role === 'dean' ||
            currentTeacher.role === 'admin'
        );
        if (isDean) {
            initExecutiveDashboard();
        } else {
            const section = document.getElementById('executive-dashboard-section');
            if (section) section.style.display = 'block';
            const filterWrap = document.getElementById('executive-teacher-filter')?.parentElement;
            if (filterWrap) filterWrap.style.display = 'none';
            updateExecutiveMetrics();
        }

        if (activeSession) {
            checkActiveSessionState();
        }

        // Периодическая проверка активной сессии и обновление монитора
        setInterval(checkActiveSessionLoop, 2500);
    }

    function buildKnownStudentsRoster() {
        const map = {};
        allGroups.forEach(g => {
            (g.students || []).forEach(s => {
                const key = (s.email || s.name || '').trim().toLowerCase();
                if (key && !map[key]) {
                    map[key] = { name: s.name, email: s.email || '' };
                }
            });
        });
        allResults.forEach(r => {
            const email = (r.email || '').trim().toLowerCase();
            const name = r.name;
            if (email && email !== '-' && !map[email]) {
                map[email] = { name: name, email: email };
            }
        });
        allKnownStudents = Object.values(map);
    }

    function updateMistakesAnalytics() {
        const listEl = document.getElementById('mistakes-analytics-list');
        const badgeEl = document.getElementById('analytics-total-mistakes-badge');
        if (!listEl) return;

        const counts = {};
        let totalCount = 0;

        allResults.forEach(r => {
            const log = Array.isArray(r.mistakes_log) ? r.mistakes_log : [];
            log.forEach(item => {
                if (typeof item === 'string' && item.trim()) {
                    const name = item.trim();
                    counts[name] = (counts[name] || 0) + 1;
                    totalCount++;
                } else if (item && typeof item === 'object' && item.name) {
                    const name = String(item.name).trim();
                    counts[name] = (counts[name] || 0) + 1;
                    totalCount++;
                }
            });
        });

        if (badgeEl) {
            badgeEl.textContent = `Всего ошибок: ${totalCount}`;
        }

        const sortedEntries = Object.entries(counts).sort((a, b) => b[1] - a[1]);
        const top5 = sortedEntries.slice(0, 5);

        if (top5.length === 0) {
            listEl.innerHTML = '<div class="analytics-empty-state">Нет зафиксированных ошибок в текущей выборке тестирований</div>';
            return;
        }

        const maxCount = top5[0][1] || 1;

        let html = '';
        top5.forEach(([objName, count], idx) => {
            const pct = Math.max(12, Math.round((count / maxCount) * 100));
            const rank = idx + 1;
            let badgeClass = 'badge-purple';
            if (rank === 1) badgeClass = 'badge-danger';
            else if (rank === 2) badgeClass = 'badge-warning';

            html += `
                <div class="mistake-item">
                    <div class="mistake-item-header">
                        <div class="mistake-item-name">
                            <span class="mistake-rank">#${rank}</span>
                            <strong>${escapeHtml(objName)}</strong>
                        </div>
                        <span class="badge ${badgeClass}">${count} ${getNoun(count, 'ошибка', 'ошибки', 'ошибок')}</span>
                    </div>
                    <div class="mistake-bar-track">
                        <div class="mistake-bar-fill rank-${rank}" style="width: ${pct}%;"></div>
                    </div>
                </div>
            `;
        });

        listEl.innerHTML = html;
    }

    function getNoun(number, one, two, five) {
        let n = Math.abs(number);
        n %= 100;
        if (n >= 5 && n <= 20) return five;
        n %= 10;
        if (n === 1) return one;
        if (n >= 2 && n <= 4) return two;
        return five;
    }

    function updateKPIs() {
        const total = allResults.length;
        const exams = allResults.filter(r => r.is_exam).length;
        const totalViolations = allResults.reduce((sum, r) => sum + (parseInt(r.violations) || 0), 0);
        const validAccuracies = allResults.map(r => r.accuracy == null ? NaN : Number(r.accuracy)).filter(value => Number.isFinite(value) && value >= 0 && value <= 100);
        const avgAcc = validAccuracies.length ? Math.round(validAccuracies.reduce((sum, value) => sum + value, 0) / validAccuracies.length) : null;
        const violatingTests = allResults.filter(r => (parseInt(r.violations) || 0) > 0 || (r.exam_status && r.exam_status.includes('Подозрение'))).length;

        const elTotal = document.getElementById('kpi-total-tests');
        if (elTotal) elTotal.textContent = total;
        const elExam = document.getElementById('kpi-exam-tests');
        if (elExam) elExam.textContent = exams;
        const elAvg = document.getElementById('kpi-avg-accuracy');
        if (elAvg) elAvg.textContent = avgAcc === null ? 'Нет данных' : `${avgAcc}%`;
        const elViolations = document.getElementById('kpi-total-violations');
        if (elViolations) elViolations.textContent = totalViolations;

        const vIcon = document.getElementById('kpi-violations-icon');
        if (vIcon) {
            if (totalViolations > 0) {
                vIcon.className = 'kpi-icon kpi-icon-red';
            } else { vIcon.className = 'kpi-icon kpi-icon-blue'; vIcon.textContent = 'ℹ'; }
        }

        const cntAll = document.getElementById('cnt-all');
        if (cntAll) cntAll.textContent = total;
        const cntExams = document.getElementById('cnt-exams');
        if (cntExams) cntExams.textContent = exams;
        const cntQuizzes = document.getElementById('cnt-quizzes');
        if (cntQuizzes) cntQuizzes.textContent = total - exams;
        const cntViolations = document.getElementById('cnt-violations');
        if (cntViolations) cntViolations.textContent = violatingTests;
        updateMistakesAnalytics();
    }

    // LMS groups management
    function renderGroupsManager() {
        const container = document.getElementById('lms-groups-container');
        const countLabel = document.getElementById('groups-count-label');
        if (countLabel) countLabel.textContent = `${allGroups.length} групп`;
        if (!container) return;

        if (allGroups.length === 0) {
            container.innerHTML = `
                <div style="grid-column: 1 / -1; text-align: center; padding: 24px; color: var(--text-muted);">
                    <div style="font-size: 28px; margin-bottom: 6px;">👥</div>
                    <strong>Нет созданных учебных групп</strong>
                    <div style="font-size: 12px; margin-top: 4px;">Нажмите кнопку «➕ Создать группу», чтобы добавить первый поток студентов.</div>
                </div>
            `;
            return;
        }

        let html = '';
        allGroups.forEach(grp => {
            const students = grp.students || [];
            const pillsHtml = students.length > 0 
                ? students.map(s => `<span class="student-pill"><span class="pill-dot"></span>${escapeHtml(s.name)}</span>`).join('')
                : '<span style="font-size: 11px; color: var(--text-muted);">Состав группы пуст</span>';

            html += `
                <div class="lms-group-card" id="card-${escapeHtml(grp.id)}">
                    <div class="lms-card-header">
                        <div class="lms-group-name">
                            <span>🎓</span>
                            <span>${escapeHtml(grp.name)}</span>
                        </div>
                        <div style="display: flex; gap: 4px;">
                            <button type="button" class="btn btn-secondary btn-sm" onclick="openEditGroupModal('${escapeHtml(grp.id)}')" title="Редактировать состав группы">
                                ✏️
                            </button>
                            <button type="button" class="btn btn-danger btn-sm" onclick="deleteGroup('${escapeHtml(grp.id)}')" title="Удалить группу">
                                🗑️
                            </button>
                        </div>
                    </div>

                    <div class="lms-group-desc">${escapeHtml(grp.description || 'Учебная академическая группа')}</div>

                    <div class="lms-roster-wrap">
                        <div class="lms-roster-header">
                            <span>Состав группы:</span>
                            <span>${students.length} студ.</span>
                        </div>
                        <div class="student-pills-list">
                            ${pillsHtml}
                        </div>
                    </div>

                    <div class="lms-card-actions">
                        <button type="button" class="btn btn-primary btn-sm btn-block" onclick="prepareTestForGroup('${escapeHtml(grp.id)}')">
                            <span>🚀</span> <span>Настроить тест для группы</span>
                        </button>
                    </div>
                </div>
            `;
        });

        container.innerHTML = html;
    }

    function openCreateGroupModal() {
        document.getElementById('edit-group-id').value = '';
        document.getElementById('modal-group-name').value = '';
        document.getElementById('modal-group-desc').value = '';
        document.getElementById('lms-modal-title').textContent = 'Создание новой учебной группы';
        document.getElementById('btn-save-group').innerHTML = '<span>💾</span> <span>Сохранить группу</span>';

        renderModalStudentsChecklist([]);
        const modal = document.getElementById('lms-group-modal');
        if (modal) modal.style.display = 'flex';
    }

    function openEditGroupModal(groupId) {
        const grp = allGroups.find(g => g.id === groupId);
        if (!grp) return;

        document.getElementById('edit-group-id').value = grp.id;
        document.getElementById('modal-group-name').value = grp.name;
        document.getElementById('modal-group-desc').value = grp.description || '';
        document.getElementById('lms-modal-title').textContent = `Редактирование группы: ${grp.name}`;
        document.getElementById('btn-save-group').innerHTML = '<span>💾</span> <span>Обновить группу</span>';

        const selectedEmails = (grp.students || []).map(s => (s.email || s.name || '').trim().toLowerCase());
        renderModalStudentsChecklist(selectedEmails);

        const modal = document.getElementById('lms-group-modal');
        if (modal) modal.style.display = 'flex';
    }

    function closeGroupModal() {
        const modal = document.getElementById('lms-group-modal');
        if (modal) modal.style.display = 'none';
    }

    function renderModalStudentsChecklist(selectedEmails) {
        const container = document.getElementById('modal-students-checklist');
        if (!container) return;

        let html = '';
        allKnownStudents.forEach((st, idx) => {
            const key = (st.email || st.name || '').trim().toLowerCase();
            const isChecked = selectedEmails.includes(key);

            html += `
                <label class="student-check-item">
                    <input type="checkbox" class="student-checkbox" value="${escapeHtml(st.email)}" data-name="${escapeHtml(st.name)}" ${isChecked ? 'checked' : ''} onchange="updateCheckedStudentsCount()">
                    <div style="flex: 1;">
                        <strong style="color: #0F172A;">${escapeHtml(st.name)}</strong>
                        <div style="font-size: 11px; color: var(--text-muted);">${escapeHtml(st.email || '—')}</div>
                    </div>
                </label>
            `;
        });

        container.innerHTML = html;
        updateCheckedStudentsCount();
    }

    function updateCheckedStudentsCount() {
        const count = document.querySelectorAll('.student-checkbox:checked').length;
        const el = document.getElementById('checked-students-count');
        if (el) el.textContent = `Выбрано: ${count}`;
    }

    function addQuickStudentToList() {
        const nameInput = document.getElementById('quick-new-name');
        const emailInput = document.getElementById('quick-new-email');
        const name = (nameInput?.value || '').trim();
        const email = (emailInput?.value || '').trim().toLowerCase();

        if (!name) {
            alert('Пожалуйста, введите ФИО студента');
            return;
        }

        const newSt = { name: name, email: email || `${Date.now()}@sfedu.ru` };
        allKnownStudents.push(newSt);

        // Получаем текущие выбранные чекбоксы
        const currentChecked = Array.from(document.querySelectorAll('.student-checkbox:checked')).map(cb => (cb.value || cb.dataset.name).trim().toLowerCase());
        currentChecked.push((newSt.email || newSt.name).trim().toLowerCase());

        renderModalStudentsChecklist(currentChecked);

        if (nameInput) nameInput.value = '';
        if (emailInput) emailInput.value = '';
        showToast(`Студент ${name} добавлен в каталог`);
    }

    async function saveGroupFromModal() {
        const saveButton = document.getElementById('btn-save-group');
        if (saveButton?.disabled) return;
        const idInput = document.getElementById('edit-group-id').value;
        const nameInput = document.getElementById('modal-group-name').value.trim();
        const descInput = document.getElementById('modal-group-desc').value.trim();

        if (!nameInput) {
            alert('Пожалуйста, укажите название учебной группы');
            return;
        }

        // Собираем отмеченных студентов
        const checkedBoxes = document.querySelectorAll('.student-checkbox:checked');
        const students = Array.from(checkedBoxes).map(cb => ({
            name: cb.dataset.name,
            email: cb.value
        }));

        let groupId = idInput;
        if (!groupId) {
            groupId = 'grp-' + Date.now();
        }

        const groupObj = {
            id: groupId,
            name: nameInput,
            description: descInput,
            students: students,
            created_at: new Date().toLocaleDateString('ru-RU') + ' ' + new Date().toLocaleTimeString('ru-RU', { hour: '2-digit', minute: '2-digit' }),
            teacher_id: (currentTeacher && currentTeacher.teacher_id) ? currentTeacher.teacher_id : 'teacher-geo-01'
        };

        if (saveButton) saveButton.disabled = true;
        try {
            const response = await fetch('/api/admin/groups', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(groupObj)
            });
            if (!response.ok) {
                const error = await response.json().catch(() => ({}));
                throw new Error(error.detail || `Ошибка сервера (${response.status})`);
            }
            const saved = await response.json();
            allGroups = saved.groups;
            rawServerGroups = allGroups.slice();
            closeGroupModal();
            renderGroupsManager();
            renderDispatcherGroups();
            showToast(`Группа «${nameInput}» успешно сохранена!`);
        } catch (error) {
            showToast(`Не удалось сохранить группу: ${error.message}`);
        } finally {
            if (saveButton) saveButton.disabled = false;
        }
    }

    async function deleteGroup(groupId) {
        const grp = allGroups.find(g => g.id === groupId);
        if (!grp) return;

        if (confirm(`Вы действительно хотите удалить группу «${grp.name}»?`)) {
            if (deleteGroup.pending?.has(groupId)) return;
            if (!deleteGroup.pending) deleteGroup.pending = new Set();
            deleteGroup.pending.add(groupId);
            try {
                const response = await fetch(`/api/admin/groups/${encodeURIComponent(groupId)}`, { method: 'DELETE' });
                if (!response.ok) {
                    const error = await response.json().catch(() => ({}));
                    throw new Error(error.detail || `Ошибка сервера (${response.status})`);
                }
                const saved = await response.json();
                allGroups = saved.groups;
                rawServerGroups = allGroups.slice();
                renderGroupsManager();
                renderDispatcherGroups();
                showToast(`Группа «${grp.name}» удалена`);
            } catch (error) {
                showToast(`Не удалось удалить группу: ${error.message}`);
            } finally {
                deleteGroup.pending.delete(groupId);
            }
        }
    }

    // Test dispatcher
    function renderDispatcherGroups() {
        const select = document.getElementById('dispatch-group-select');
        if (!select) return;

        let html = '';
        allGroups.forEach(grp => {
            const count = (grp.students || []).length;
            html += `<option value="${escapeHtml(grp.id)}">${escapeHtml(grp.name)} (${count} студ.)</option>`;
        });

        select.innerHTML = html;
    }

    function prepareTestForGroup(groupId) {
        const select = document.getElementById('dispatch-group-select');
        if (select) select.value = groupId;

        const sec = document.getElementById('test-dispatcher-section');
        if (sec) {
            sec.scrollIntoView({ behavior: 'smooth', block: 'center' });
            sec.style.outline = '3px solid #3B82F6';
            setTimeout(() => { sec.style.outline = 'none'; }, 1500);
        }
    }

    function handleDispatcherGroupChange() {}

    async function launchGroupTest() {
        const launchButton = document.getElementById('btn-launch-dispatch');
        if (launchButton?.disabled) return;
        const groupId = document.getElementById('dispatch-group-select').value;
        const group = allGroups.find(g => g.id === groupId);

        if (!group) {
            alert('Пожалуйста, выберите учебную группу для запуска теста');
            return;
        }

        const mapUrl = document.getElementById('dispatch-region-select').value;
        const regionSelect = document.getElementById('dispatch-region-select');
        const regionName = regionSelect.options[regionSelect.selectedIndex].text;

        const quizType = document.getElementById('dispatch-type-select').value;
        const quizTypeSelect = document.getElementById('dispatch-type-select');
        const quizTypeName = quizTypeSelect.options[quizTypeSelect.selectedIndex].text;

        const questionCount = parseInt(document.getElementById('dispatch-count-select').value, 10);
        const timeLimitMinutes = parseInt(document.getElementById('dispatch-time-select').value, 10);

        if (launchButton) launchButton.disabled = true;
        try {
            const response = await fetch('/api/exam/launch', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                groupId: group.id,
                groupName: group.name,
                mapUrl: mapUrl,
                regionName: regionName,
                quizType: quizType,
                quizTypeName: quizTypeName,
                questionCount: questionCount,
                timeLimitMinutes: timeLimitMinutes,
                teacher_id: (currentTeacher && currentTeacher.teacher_id) ? currentTeacher.teacher_id : ''
            })
            });
            const data = await response.json();
            if (!response.ok) throw new Error(data.detail || 'Сервер не запустил сессию');
            activeSession = data.session;
            checkActiveSessionState();
            showToast(`Синхронная тренировка запущена для группы «${group.name}». Аттестационная оценка пока недоступна.`);
            document.getElementById('active-session-card')?.scrollIntoView({ behavior: 'smooth', block: 'start' });
        } catch (error) {
            showToast(error.message || 'Не удалось запустить сессию');
        } finally {
            if (launchButton) launchButton.disabled = false;
        }
    }

    // Live session monitor
    function checkActiveSessionLoop() {
        fetch('/api/exam/active-session' + (activeSession?.session_id ? `?session_id=${encodeURIComponent(activeSession.session_id)}` : ''))
                .then(r => r.json())
                .then(data => {
                    activeSession = data?.session || null;
                    checkActiveSessionState();
                }).catch(() => {});
    }

    function checkActiveSessionState() {
        const card = document.getElementById('active-session-card');
        if (!activeSession || activeSession.status !== 'active') {
            if (card) card.style.display = 'none';
            if (sessionCountdownTimer) clearInterval(sessionCountdownTimer);
            return;
        }

        if (card) card.style.display = 'block';

        const grpNameEl = document.getElementById('active-group-name');
        const regEl = document.getElementById('active-region-name');
        const testTypeEl = document.getElementById('active-test-type');
        const countEl = document.getElementById('active-count');
        const sessIdEl = document.getElementById('active-session-id');

        if (grpNameEl) grpNameEl.textContent = `Группа: ${activeSession.groupName}`;
        if (regEl) regEl.textContent = activeSession.regionName;
        if (testTypeEl) testTypeEl.textContent = activeSession.quizTypeName;
        if (countEl) countEl.textContent = `${activeSession.questionCount} вопросов`;
        if (sessIdEl) sessIdEl.textContent = activeSession.sessionId;

        updateSessionCountdown();
        if (!sessionCountdownTimer) {
            sessionCountdownTimer = setInterval(updateSessionCountdown, 1000);
        }

        updateActiveSessionStudentsRoster();
    }

    function updateSessionCountdown() {
        if (!activeSession) return;
        const now = Date.now();
        const endTime = activeSession.sessionStartedAt + activeSession.durationMs;
        const remainingSec = Math.max(0, Math.floor((endTime - now) / 1000));

        const mins = Math.floor(remainingSec / 60);
        const secs = remainingSec % 60;
        const timeStr = `${String(mins).padStart(2, '0')}:${String(secs).padStart(2, '0')}`;

        const timerEl = document.getElementById('active-session-timer');
        if (timerEl) {
            timerEl.textContent = timeStr;
            timerEl.style.color = remainingSec < 120 ? '#EF4444' : '#38BDF8';
        }

        if (remainingSec <= 0) {
            activeSession.status = 'completed';
            localStorage.setItem('activeExamSession', JSON.stringify(activeSession));
            if (sessionCountdownTimer) {
                clearInterval(sessionCountdownTimer);
                sessionCountdownTimer = null;
            }
            showToast('⏰ Время синхронного тестирования истекло!');
            updateActiveSessionStudentsRoster();
        }
    }

    function updateActiveSessionStudentsRoster() {
        const tbody = document.getElementById('active-session-students-tbody');
        if (!tbody || !activeSession) return;

        const group = allGroups.find(g => g.id === activeSession.groupId) || { students: activeSession.students || [] };
        const students = group.students || [];

        let html = '';
        students.forEach((st, idx) => {
            // Ищем результаты студента по сессии или по ФИО в интервале сессии
            const submission = allResults.find(r => 
                (r.session_id === activeSession.sessionId || (r.name && r.name.toLowerCase() === st.name.toLowerCase())) &&
                (r.is_exam || r.group === activeSession.groupName)
            );

            let statusBadge = '';
            let scoreStr = '—';
            let violationsStr = '—';
            let tokenStr = '—';

            if (submission) {
                statusBadge = `<span class="status-badge status-green">✓ Сдано (${submission.accuracy}%)</span>`;
                scoreStr = `<b>${escapeHtml(submission.score)}</b> / ${escapeHtml(submission.max_score)}`;
                violationsStr = (submission.violations > 0)
                    ? `<span style="color:#EF4444; font-weight:700;">⚠️ ${submission.violations} уход(а)</span>`
                    : `<span style="color:#10B981; font-weight:700;">0 нарушений</span>`;
                tokenStr = submission.exam_token ? `<span class="token-badge">${escapeHtml(submission.exam_token)}</span>` : '—';
            } else if (activeSession.status === 'active') {
                statusBadge = `<span class="status-badge status-yellow">⏳ В процессе выполнения</span>`;
            } else {
                statusBadge = `<span class="status-badge status-red">❌ Не сдал (Время вышло)</span>`;
            }

            html += `
                <tr>
                    <td style="color:#94A3B8;">${idx + 1}</td>
                    <td><strong style="color:#FFFFFF;">${escapeHtml(st.name)}</strong></td>
                    <td style="color:#94A3B8;">${escapeHtml(st.email || '—')}</td>
                    <td>${statusBadge}</td>
                    <td>${scoreStr}</td>
                    <td>${violationsStr}</td>
                    <td>${tokenStr}</td>
                </tr>
            `;
        });

        tbody.innerHTML = html;
    }

    async function stopCurrentSession() {
        if (!activeSession) return;
        if (confirm(`Принудительно остановить экзаменационную сессию для группы «${activeSession.groupName}»?`)) {
            try {
                const response = await fetch('/api/exam/stop', {
                    method: 'POST', headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ session_id: activeSession.session_id })
                });
                if (!response.ok) throw new Error('Сервер не подтвердил остановку');
            } catch (error) {
                showToast(error.message);
                return;
            }
            activeSession = null;

            if (sessionCountdownTimer) {
                clearInterval(sessionCountdownTimer);
                sessionCountdownTimer = null;
            }

            const card = document.getElementById('active-session-card');
            if (card) card.style.display = 'none';

            showToast('Сессия остановлена преподавателем');
        }
    }

    function copySessionStudentLink() {
        if (!activeSession) return;
        const link = `${window.location.origin}/${activeSession.mapUrl}?session_id=${activeSession.sessionId}&group=${encodeURIComponent(activeSession.groupName)}&start=${activeSession.sessionStartedAt}&time=${activeSession.timeLimitMinutes}&limit=${activeSession.questionCount}&mode=${activeSession.quizType}&region=${encodeURIComponent(activeSession.regionName || '')}`;
        if (navigator.clipboard && navigator.clipboard.writeText) {
            navigator.clipboard.writeText(link).then(() => {
                showToast('Ссылка на тест скопирована в буфер!');
            }).catch(() => {
                prompt('Скопируйте ссылку для студентов:', link);
            });
        } else {
            prompt('Скопируйте ссылку для студентов:', link);
        }
    }

    // Results journal and filters
    function setFilter(filterType) {
        activeFilter = filterType;
        ['all', 'exams', 'quizzes', 'violations'].forEach(f => {
            const btn = document.getElementById(`filter-${f}`);
            if (btn) {
                btn.className = (f === filterType) ? (f === 'exams' ? 'pill-btn active-exam' : f === 'violations' ? 'pill-btn active-danger' : 'pill-btn active') : 'pill-btn';
            }
        });
        renderTable();
    }

    function handleSearchChange() {
        searchQuery = (document.getElementById('searchInput').value || '').trim().toLowerCase();
        renderTable();
    }

    function renderTable() {
        const tbody = document.getElementById('journalTableBody');
        const empty = document.getElementById('emptyPlaceholder');
        if (!tbody) return;

        let filtered = allResults.slice().reverse(); // recent first

        if (activeFilter === 'exams') {
            filtered = filtered.filter(r => r.is_exam);
        } else if (activeFilter === 'quizzes') {
            filtered = filtered.filter(r => !r.is_exam);
        } else if (activeFilter === 'violations') {
            filtered = filtered.filter(r => (parseInt(r.violations) || 0) > 0 || (r.exam_status && (r.exam_status.includes('Подозрение') || r.exam_status.includes('замечанием') || r.exam_status.includes('Аннулировано'))));
        }

        if (searchQuery) {
            filtered = filtered.filter(r => {
                const searchStr = `${r.name || ''} ${r.group || ''} ${r.email || ''} ${r.quiz_type || ''} ${r.exam_token || ''} ${r.exam_status || ''} ${r.session_id || ''}`.toLowerCase();
                return searchStr.includes(searchQuery);
            });
        }

        if (filtered.length === 0) {
            tbody.innerHTML = '';
            if (empty) empty.style.display = 'block';
            return;
        }

        if (empty) empty.style.display = 'none';

        let html = '';
        filtered.forEach(r => {
            const isExam = !!r.is_exam;
            const violations = parseInt(r.violations) || 0;
            const statusRaw = resultStatusLabel(r);

            let statusBadge = '';
            if (statusRaw.includes('Подозрение') || statusRaw.includes('Аннулировано') || violations >= 2) {
                statusBadge = `<span class="status-badge status-red" title="Зафиксировано ${violations} ухода со вкладки">🚨 Подозрение (${violations})</span>`;
            } else if (statusRaw.includes('Время истекло')) {
                statusBadge = `<span class="status-badge status-yellow">⏳ Время истекло</span>`;
            } else if (statusRaw.includes('Завершено досрочно')) {
                statusBadge = `<span class="status-badge status-yellow">⚠️ Завершено досрочно</span>`;
            } else if (statusRaw.includes('замечанием') || violations === 1) {
                statusBadge = `<span class="status-badge status-yellow" title="1 уход с вкладки">⚠️ Замечание (1)</span>`;
            } else {
                statusBadge = `<span class="status-badge ${r.verification_status === 'verified_exam' ? 'status-green' : 'status-yellow'}">${escapeHtml(statusRaw)}</span>`;
            }

            let modeBadge = `<span class="mode-badge mode-quiz">🎓 Викторина</span>`;
            if (isExam) {
                modeBadge = `<span class="mode-badge mode-exam">📝 Экзамен</span>`;
            } else if (r.quiz_type && r.quiz_type.includes('Пазл')) {
                modeBadge = `<span class="mode-badge" style="background:#ECFDF5; color:#059669; border:1px solid #A7F3D0;">🧩 Пазл</span>`;
            }

            let adaptiveBadge = '';
            if (r.is_adaptive) {
                adaptiveBadge = `<span style="display:inline-block;background:#FCE7F3;color:#BE185D;border:1px solid #FBCFE8;padding:2px 8px;border-radius:6px;font-size:10.5px;font-weight:700;margin-left:6px;">🎯 Адаптив</span>`;
            }

            let tokenHtml = '<span style="color: #94A3B8;">—</span>';
            if (r.exam_token && r.exam_token !== '-') {
                tokenHtml = `
                    <span class="token-badge">
                        <span>${escapeHtml(r.exam_token)}</span>
                        <span class="token-copy-icon" onclick="copyToken('${escapeHtml(r.exam_token)}')" title="Скопировать токен">📋</span>
                    </span>
                `;
            }

            const acc = parseInt(r.accuracy) || 0;
            const accClass = acc >= 65 ? 'acc-high' : acc >= 40 ? 'acc-mid' : 'acc-low';

            html += `
                <tr>
                    <td style="color: var(--text-muted); font-size: 12px;">${escapeHtml(r.date || '')}</td>
                    <td>
                        <div style="font-weight: 700; color: #0F172A;">${escapeHtml(r.name || 'Анонимно')}</div>
                        <div style="font-size: 11px; color: var(--text-muted);">${escapeHtml(r.email || '')}</div>
                    </td>
                    <td><span style="font-weight: 600; color: #334155;">${escapeHtml(r.group || '—')}</span></td>
                    <td><span style="color: #0369A1; font-weight: 600;">${escapeHtml(r.quiz_type || 'Общий')}</span></td>
                    <td>${modeBadge}${adaptiveBadge}</td>
                    <td>${statusBadge}</td>
                    <td>${tokenHtml}</td>
                    <td><b>${escapeHtml(r.score)}</b> / <span style="color: var(--text-muted);">${escapeHtml(r.max_score)}</span></td>
                    <td><span class="acc-pill ${accClass}">${acc}%</span></td>
                    <td style="color: var(--text-muted); font-size: 12px;">⏱ ${escapeHtml(r.time_spent || '—')}</td>
                </tr>
            `;
        });

        tbody.innerHTML = html;
    }

    function copyToken(token) {
        if (navigator.clipboard && navigator.clipboard.writeText) {
            navigator.clipboard.writeText(token).then(() => {
                showToast(`Токен ${token} скопирован!`);
            }).catch(() => {
                prompt('Скопируйте токен:', token);
            });
        } else {
            prompt('Скопируйте токен:', token);
        }
    }

    function showToast(text) {
        const toast = document.getElementById('toast');
        const toastText = document.getElementById('toast-text');
        if (toast && toastText) {
            toastText.textContent = text;
            toast.style.display = 'flex';
            setTimeout(() => {
                toast.style.display = 'none';
            }, 2500);
        }
    }

    window.addEventListener('DOMContentLoaded', initData);

    // Map upload dropzone
    let selectedMapFile = null;
    let lastUploadedMapUrl = '';

    function initDropzoneEvents() {
        const dropzone = document.getElementById('map-dropzone');
        if (!dropzone) return;

        ['dragenter', 'dragover'].forEach(eventName => {
            dropzone.addEventListener(eventName, (e) => {
                e.preventDefault();
                e.stopPropagation();
                dropzone.classList.add('dragover');
            });
        });

        ['dragleave', 'drop'].forEach(eventName => {
            dropzone.addEventListener(eventName, (e) => {
                e.preventDefault();
                e.stopPropagation();
                dropzone.classList.remove('dragover');
            });
        });

        dropzone.addEventListener('drop', (e) => {
            const dt = e.dataTransfer;
            if (dt && dt.files && dt.files.length > 0) {
                handleMapFileSelected(dt.files);
            }
        });
    }

    function handleMapFileSelected(files) {
        if (!files || files.length === 0) return;
        const file = files[0];
        if (!/\.(zip|geojson)$/i.test(file.name)) {
            const msg = 'Неподдерживаемый формат. Выберите архив Shapefile (.zip) или файл GeoJSON (.geojson).';
            if (typeof mmNote === 'function') mmNote(msg, 'error');
            showToast('Выберите ZIP Shapefile или GeoJSON', true);
            return;
        }

        selectedMapFile = file;
        if (typeof mmRenderSelectedFileCard === 'function') {
            mmRenderSelectedFileCard(file);
        }
        if (typeof mmNote === 'function') mmNote('');
        hideUploadFeedback();
    }

    function resetMapUploadForm() {
        selectedMapFile = null;
        lastUploadedMapUrl = '';
        const fileInput = document.getElementById('map-file-input');
        if (fileInput) fileInput.value = '';
        const nameInput = document.getElementById('upload-region-name');
        if (nameInput) nameInput.value = '';

        if (typeof mmRenderSelectedFileCard === 'function') {
            mmRenderSelectedFileCard(null);
        }
        hideUploadFeedback();
        if (typeof mmResetState === 'function') mmResetState();
    }

    function hideUploadFeedback() {
        const progressBox = document.getElementById('upload-progress-box');
        const successBox = document.getElementById('upload-success-box');
        const errorBox = document.getElementById('upload-error-box');
        if (progressBox) progressBox.style.display = 'none';
        if (successBox) successBox.style.display = 'none';
        if (errorBox) errorBox.style.display = 'none';
    }

    // Executive dashboard
    function initExecutiveDashboard() {
        const section = document.getElementById('executive-dashboard-section');
        if (section) section.style.display = 'block';

        const filterSelect = document.getElementById('executive-teacher-filter');
        if (filterSelect && allTeachers.length > 0) {
            const seen = new Set();
            filterSelect.innerHTML = '<option value="all">Все доступные преподаватели</option>';
            allTeachers.forEach(t => {
                if (t.role !== 'dean' && t.role !== 'admin' && !seen.has(t.teacher_id)) {
                    seen.add(t.teacher_id);
                    const opt = document.createElement('option');
                    opt.value = t.teacher_id;
                    opt.textContent = t.full_name || t.teacher_id;
                    filterSelect.appendChild(opt);
                }
            });
        }
        updateExecutiveMetrics();
    }

    function updateExecutiveMetrics() {
        const teachersEl = document.getElementById('exec-metric-teachers');
        const avgScoreEl = document.getElementById('exec-metric-avg-score');
        const integrityEl = document.getElementById('exec-metric-integrity');

        const uniqueTeachers = new Set();
        const demonstrationProfiles = {
            'teacher-ivanov': 'Проф. Иванов И. И.', 'teacher-petrov': 'Доц. Петров П. П.',
            'teacher-smirnov': 'Проф. Смирнов А. В.', 'teacher-kuznetsova': 'Доц. Кузнецова М. И.',
        };
        allTeachers.forEach(t => {
            if (t.teacher_id && t.role !== 'dean' && t.role !== 'admin'
                    && demonstrationProfiles[t.teacher_id] !== t.full_name) uniqueTeachers.add(t.teacher_id);
        });

        if (teachersEl) teachersEl.textContent = String(uniqueTeachers.size);

        const graded = allResults.map(r => Number(r.accuracy)).filter(n => Number.isFinite(n) && n >= 0 && n <= 100);
        if (avgScoreEl) avgScoreEl.textContent = graded.length ? `${Math.round(graded.reduce((a, b) => a + b, 0) / graded.length)}%` : 'Нет данных';
        const observed = allResults.filter(r => Number.isFinite(Number(r.violations)) && r.violations !== null && r.violations !== undefined);
        const affected = observed.filter(r => Number(r.violations) > 0).length;
        if (integrityEl) integrityEl.textContent = observed.length ? `${affected} из ${observed.length}` : 'Нет данных';

        renderExecutiveCharts(allResults);
    }

    // Executive analytics charts
    let execGradesChartInstance = null;
    let execActivityChartInstance = null;

    function renderExecutiveCharts(results) {
        if (typeof Chart === 'undefined') {
            console.warn('Chart.js не загружен');
            return;
        }
        const safeResults = results || allResults || [];

        // Распределение оценок
        const pieCanvas = document.getElementById('exec-grades-pie-chart');
        if (pieCanvas) {
            let countExcellent = 0;     // 90%+
            let countGood = 0;          // 70-89%
            let countSatisfactory = 0;   // 50-69%
            let countFailed = 0;        // < 50%

            safeResults.forEach(r => {
                const acc = r.accuracy === null || r.accuracy === undefined || r.accuracy === '' ? NaN : Number(r.accuracy);
                if (!Number.isFinite(acc) || acc < 0 || acc > 100) return;
                if (acc >= 90) countExcellent++;
                else if (acc >= 70) countGood++;
                else if (acc >= 50) countSatisfactory++;
                else countFailed++;
            });

            const totalGraded = countExcellent + countGood + countSatisfactory + countFailed;

            if (execGradesChartInstance) {
                execGradesChartInstance.destroy();
                execGradesChartInstance = null;
            }

            const isDarkExec = document.documentElement.getAttribute('data-theme') === 'dark' || document.body.classList.contains('dark-theme');
            const execLegendColor = isDarkExec ? '#E2E8F0' : '#334155';
            const execGridColor = isDarkExec ? 'rgba(148,163,184,0.18)' : '#F1F5F9';
            const execTickColor = isDarkExec ? '#CBD5E1' : '#64748B';

            const pieCtx = pieCanvas.getContext('2d');
            execGradesChartInstance = new Chart(pieCtx, {
                type: 'doughnut',
                data: {
                    labels: ['Отлично (90%+)', 'Хорошо (70-89%)', 'Удовлетворительно (50-69%)', 'Не сдали (<50%)'],
                    datasets: [{
                        data: [countExcellent, countGood, countSatisfactory, countFailed],
                        backgroundColor: [
                            '#10B981', // Изумрудный (Отлично)
                            '#2563EB', // Насыщенный синий (Хорошо)
                            '#F59E0B', // Янтарный (Удовл.)
                            '#EF4444'  // Красный (Не сдали)
                        ],
                        borderColor: isDarkExec ? '#0F172A' : '#FFFFFF',
                        borderWidth: 2.5,
                        hoverOffset: 6
                    }]
                },
                options: {
                    responsive: true,
                    maintainAspectRatio: false,
                    plugins: {
                        legend: {
                            position: 'bottom',
                            labels: {
                                color: execLegendColor,
                                font: { family: '-apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif', size: 12, weight: '600' },
                                padding: 12,
                                usePointStyle: true,
                                pointStyle: 'circle'
                            }
                        },
                        tooltip: {
                            backgroundColor: 'rgba(15, 23, 42, 0.95)',
                            titleColor: '#F8FAFC',
                            bodyColor: '#E2E8F0',
                            borderColor: 'rgba(255, 255, 255, 0.1)',
                            borderWidth: 1,
                            callbacks: {
                                label: function(context) {
                                    const val = context.raw || 0;
                                    const pct = totalGraded > 0 ? Math.round((val / totalGraded) * 100) : 0;
                                    return ` ${context.label}: ${val} чел. (${pct}%)`;
                                }
                            }
                        }
                    },
                    cutout: '62%'
                }
            });

            const legendSummary = document.getElementById('exec-grades-legend-summary');
            if (legendSummary) {
                legendSummary.innerHTML = `
                    <div><span style="color:#10B981; font-weight:700;">${countExcellent}</span> Отл.</div>
                    <div><span style="color:#3B82F6; font-weight:700;">${countGood}</span> Хор.</div>
                    <div><span style="color:#F59E0B; font-weight:700;">${countSatisfactory}</span> Удовл.</div>
                    <div><span style="color:#EF4444; font-weight:700;">${countFailed}</span> Не сдали</div>
                `;
            }
        }

        // Динамика активности по дням
        const lineCanvas = document.getElementById('exec-activity-line-chart');
        if (lineCanvas) {
            const dateCounts = {};
            let latestDateMs = 0;

            safeResults.forEach(r => {
                if (r.date) {
                    const datePart = r.date.split(' ')[0]; // 'DD.MM.YYYY'
                    dateCounts[datePart] = (dateCounts[datePart] || 0) + 1;
                    const parts = datePart.split('.');
                    if (parts.length === 3) {
                        const t = new Date(parseInt(parts[2], 10), parseInt(parts[1], 10) - 1, parseInt(parts[0], 10)).getTime();
                        if (!isNaN(t) && t > latestDateMs) latestDateMs = t;
                    }
                }
            });

            const anchorMs = latestDateMs > 0 ? latestDateMs : Date.now();
            const days = [];
            for (let i = 6; i >= 0; i--) {
                const d = new Date(anchorMs - i * 24 * 60 * 60 * 1000);
                const dayStr = String(d.getDate()).padStart(2, '0');
                const monthStr = String(d.getMonth() + 1).padStart(2, '0');
                const yearStr = d.getFullYear();
                days.push({
                    full: `${dayStr}.${monthStr}.${yearStr}`,
                    short: `${dayStr}.${monthStr}`
                });
            }

            let labels = days.map(d => d.short);
            let dataPoints = days.map(d => dateCounts[d.full] || 0);

            // Если за последние календарные 7 дней 0, но в базе есть даты, показываем последние 7 активных дат
            const sumPoints = dataPoints.reduce((a, b) => a + b, 0);
            if (sumPoints === 0 && Object.keys(dateCounts).length > 0) {
                const sortedDates = Object.keys(dateCounts).sort((a, b) => {
                    const pa = a.split('.'), pb = b.split('.');
                    return new Date(pa[2], pa[1]-1, pa[0]) - new Date(pb[2], pb[1]-1, pb[0]);
                }).slice(-7);
                labels = [];
                dataPoints = [];
                sortedDates.forEach(dt => {
                    const p = dt.split('.');
                    labels.push(`${p[0]}.${p[1]}`);
                    dataPoints.push(dateCounts[dt]);
                });
            }

            const peakCount = Math.max(0, ...dataPoints);
            const totalPeriodCount = dataPoints.reduce((a, b) => a + b, 0);

            const peakEl = document.getElementById('exec-peak-activity');
            if (peakEl) peakEl.textContent = `${peakCount} тестов/день`;
            const totalEl = document.getElementById('exec-total-period-activity');
            if (totalEl) totalEl.textContent = `${totalPeriodCount} сданных тестов`;

            if (execActivityChartInstance) {
                execActivityChartInstance.destroy();
                execActivityChartInstance = null;
            }

            const isDarkLine = document.documentElement.getAttribute('data-theme') === 'dark' || document.body.classList.contains('dark-theme');
            const execGridColor = isDarkLine ? 'rgba(148,163,184,0.18)' : '#F1F5F9';
            const execTickColor = isDarkLine ? '#CBD5E1' : '#64748B';
            const lineCtx = lineCanvas.getContext('2d');
            const gradient = lineCtx.createLinearGradient(0, 0, 0, 260);
            gradient.addColorStop(0, 'rgba(37, 99, 235, 0.28)');
            gradient.addColorStop(1, 'rgba(37, 99, 235, 0.0)');

            execActivityChartInstance = new Chart(lineCtx, {
                type: 'line',
                data: {
                    labels: labels,
                    datasets: [{
                        label: 'Сдано тестов',
                        data: dataPoints,
                        borderColor: '#2563EB',
                        backgroundColor: gradient,
                        borderWidth: 2.5,
                        fill: true,
                        tension: 0.35,
                        pointBackgroundColor: '#2563EB',
                        pointBorderColor: '#FFFFFF',
                        pointBorderWidth: 2,
                        pointRadius: 4.5,
                        pointHoverRadius: 7
                    }]
                },
                options: {
                    responsive: true,
                    maintainAspectRatio: false,
                    plugins: {
                        legend: { display: false },
                        tooltip: {
                            backgroundColor: 'rgba(15, 23, 42, 0.95)',
                            titleColor: '#F8FAFC',
                            bodyColor: '#E2E8F0',
                            borderColor: 'rgba(255, 255, 255, 0.1)',
                            borderWidth: 1,
                            callbacks: {
                                label: function(context) {
                                    return ` Сдано: ${context.raw} тестов`;
                                }
                            }
                        }
                    },
                    scales: {
                        x: {
                            grid: { color: execGridColor },
                            ticks: { color: execTickColor, font: { size: 11.5, weight: '600' } }
                        },
                        y: {
                            beginAtZero: true,
                            grid: { color: execGridColor },
                            ticks: {
                                color: execTickColor,
                                font: { size: 11.5, weight: '600' },
                                stepSize: 1,
                                precision: 0
                            }
                        }
                    }
                }
            });
        }
    }
    window.renderExecutiveCharts = renderExecutiveCharts;

    function onExecutiveTeacherFilterChange(teacherId) {
        if (teacherId === 'all') {
            allResults = rawServerResults.slice();
            allGroups = rawServerGroups.slice();
        } else {
            allResults = rawServerResults.filter(r => r.teacher_id === teacherId);
            allGroups = rawServerGroups.filter(g => g.teacher_id === teacherId);
        }

        buildKnownStudentsRoster();
        updateKPIs();
        updateMistakesAnalytics();
        renderGroupsManager();
        renderDispatcherGroups();
        renderTable();
        updateExecutiveMetrics();
        showToast(teacherId === 'all' ? 'Показана сводка по всему подразделению' : 'Применен фильтр преподавателя');
    }
    window.onExecutiveTeacherFilterChange = onExecutiveTeacherFilterChange;

    // PDF report export
    function generateExecutivePDFReport() {
        if (typeof html2pdf === 'undefined') {
            alert('Библиотека html2pdf.js еще инициализируется. Пожалуйста, повторите попытку через 2 секунды.');
            return;
        }

        showToast('⏳ Формирование отчета о тренировочных попытках...');

        const dateStr = new Date().toLocaleDateString('ru-RU') + ' ' + new Date().toLocaleTimeString('ru-RU', { hour: '2-digit', minute: '2-digit' });
        const teacherName = currentTeacher?.full_name || 'Не указано';
        const orgName = currentTeacher?.organization || '';
        const deptName = currentTeacher?.department || '';
        const isDean = currentTeacher && (currentTeacher.role === 'dean' || currentTeacher.role === 'admin');

        // Подсчет ключевых метрик для отчета
        const totalTests = allResults.length;
        const examTests = allResults.filter(r => r.is_exam).length;
        const validAccuracies = allResults.map(r => r.accuracy == null ? NaN : Number(r.accuracy)).filter(n => Number.isFinite(n) && n >= 0 && n <= 100);
        const avgAcc = validAccuracies.length ? Math.round(validAccuracies.reduce((sum, n) => sum + n, 0) / validAccuracies.length) : null;
        const totalViolations = allResults.reduce((s, r) => s + (r.violations || 0), 0);

        // Формирование строк таблицы результатов
        let tableRowsHtml = '';
        allResults.slice(0, 35).forEach((r, idx) => {
            const statusClass = r.is_exam ? (r.violations > 0 ? '#DC2626' : '#10B981') : '#2563EB';
            tableRowsHtml += `
                <tr style="border-bottom: 1px solid #E5E7EB; font-size: 11px;">
                    <td style="padding: 6px 8px; text-align: center;">${idx + 1}</td>
                    <td style="padding: 6px 8px;"><strong>${escapeHtml(r.name || 'Анонимно')}</strong></td>
                    <td style="padding: 6px 8px;">${escapeHtml(r.group || '-')}</td>
                    <td style="padding: 6px 8px;">${escapeHtml(r.quiz_type || 'Общий')}</td>
                    <td style="padding: 6px 8px; text-align: center; color: ${statusClass}; font-weight: bold;">${escapeHtml(resultStatusLabel(r))}</td>
                    <td style="padding: 6px 8px; text-align: center; font-weight: bold;">${escapeHtml(r.score)} / ${escapeHtml(r.max_score)}</td>
                    <td style="padding: 6px 8px; text-align: center; font-weight: bold; color: ${r.accuracy >= 70 ? '#059669' : '#DC2626'};">${r.accuracy}%</td>
                    <td style="padding: 6px 8px; text-align: center;">${r.violations || 0}</td>
                    <td style="padding: 6px 8px; text-align: center; color: #6B7280;">${escapeHtml(r.date || '-')}</td>
                </tr>
            `;
        });

        // Создаем временный чистый DOM-элемент строгого академического стиля
        const reportEl = document.createElement('div');
        reportEl.id = 'executive-pdf-container';
        reportEl.style.width = '1000px';
        reportEl.style.padding = '30px 40px';
        reportEl.style.background = '#FFFFFF';
        reportEl.style.color = '#111827';
        reportEl.style.fontFamily = 'Arial, "Segoe UI", sans-serif';

        reportEl.innerHTML = `
            <div style="border-bottom: 3px solid #1E3A8A; padding-bottom: 15px; margin-bottom: 20px; display: flex; justify-content: space-between; align-items: center;">
                <div style="display: flex; align-items: center; gap: 15px;">
                    <div style="font-size: 38px;">🎓</div>
                    <div>
                        <div style="font-size: 14px; font-weight: bold; color: #1E3A8A; text-transform: uppercase; letter-spacing: 0.5px;">GeoAtlas</div>
                        <div style="font-size: 18px; font-weight: 800; color: #0F172A;">Отчёт о тренировочных попытках</div>
                        <div style="font-size: 13px; color: #4B5563;">${escapeHtml([orgName, deptName].filter(Boolean).join(' • ') || 'Организация не указана')}</div>
                    </div>
                </div>
                <div style="text-align: right;">
                    <div style="display: inline-block; background: #EEF2FF; color: #3730A3; font-weight: bold; font-size: 11px; padding: 4px 10px; border-radius: 6px; border: 1px solid #C7D2FE;">
                        ${isDean ? 'Сводка по доступным группам' : 'Тренировочная сводка'}
                    </div>
                    <div style="font-size: 11px; color: #6B7280; margin-top: 5px;">Дата: ${dateStr}</div>
                </div>
            </div>

            <div style="margin-bottom: 20px;">
                <h2 style="font-size: 18px; font-weight: 800; margin: 0 0 5px 0; color: #0F172A; text-align: center; text-transform: uppercase;">
                    Сводный отчёт о тренировочных попытках в GeoAtlas
                </h2>
                <div style="font-size: 12px; color: #6B7280; text-align: center;">
                    Пользователь: <strong>${escapeHtml(teacherName)}</strong> • Баллы и статусы не являются аттестационными оценками
                </div>
            </div>

            <!-- KPI Cards -->
            <div style="display: grid; grid-template-columns: repeat(4, 1fr); gap: 12px; margin-bottom: 25px;">
                <div style="background: #F8FAFC; border: 1px solid #E2E8F0; border-radius: 8px; padding: 12px; text-align: center;">
                    <div style="font-size: 11px; color: #64748B;">Всего попыток</div>
                    <div style="font-size: 20px; font-weight: 800; color: #0284C7; margin-top: 3px;">${totalTests}</div>
                </div>
                <div style="background: #F8FAFC; border: 1px solid #E2E8F0; border-radius: 8px; padding: 12px; text-align: center;">
                    <div style="font-size: 11px; color: #64748B;">Попыток в синхронном режиме</div>
                    <div style="font-size: 20px; font-weight: 800; color: #7C3AED; margin-top: 3px;">${examTests}</div>
                </div>
                <div style="background: #F8FAFC; border: 1px solid #E2E8F0; border-radius: 8px; padding: 12px; text-align: center;">
                    <div style="font-size: 11px; color: #64748B;">Средняя точность ответов</div>
                    <div style="font-size: 20px; font-weight: 800; color: #059669; margin-top: 3px;">${avgAcc}%</div>
                </div>
                <div style="background: #F8FAFC; border: 1px solid #E2E8F0; border-radius: 8px; padding: 12px; text-align: center;">
                    <div style="font-size: 11px; color: #64748B;">Нарушений Anti-Cheat</div>
                    <div style="font-size: 20px; font-weight: 800; color: ${totalViolations > 0 ? '#DC2626' : '#10B981'}; margin-top: 3px;">${totalViolations}</div>
                </div>
            </div>

            <!-- Table -->
            <div style="margin-bottom: 30px;">
                <div style="font-size: 13px; font-weight: 700; color: #1E293B; margin-bottom: 8px; text-transform: uppercase;">
                    Список тренировочных попыток
                </div>
                <table style="width: 100%; border-collapse: collapse; border: 1px solid #CBD5E1; background: #FFFFFF;">
                    <thead>
                        <tr style="background: #F1F5F9; font-size: 11px; color: #475569; text-transform: uppercase; border-bottom: 2px solid #CBD5E1;">
                            <th style="padding: 8px; text-align: center; width: 30px;">№</th>
                            <th style="padding: 8px; text-align: left;">Студент</th>
                            <th style="padding: 8px; text-align: left;">Группа</th>
                            <th style="padding: 8px; text-align: left;">Тема</th>
                            <th style="padding: 8px; text-align: center;">Статус</th>
                            <th style="padding: 8px; text-align: center;">Баллы</th>
                            <th style="padding: 8px; text-align: center;">Успех</th>
                            <th style="padding: 8px; text-align: center;">Фокус</th>
                            <th style="padding: 8px; text-align: center;">Дата</th>
                        </tr>
                    </thead>
                    <tbody>
                        ${tableRowsHtml || '<tr><td colspan="9" style="text-align: center; padding: 20px; color: #9CA3AF;">Нет данных</td></tr>'}
                    </tbody>
                </table>
            </div>

            <!-- Signatures Footer -->
            <div style="display: flex; justify-content: space-between; align-items: flex-end; margin-top: 40px; padding-top: 20px; border-top: 2px dashed #E2E8F0;">
                <div>
                    <div style="font-size: 11px; color: #64748B;">Идентификатор выгрузки: GEOATLAS-${Date.now()}</div>
                    <div style="font-size: 10px; color: #94A3B8; margin-top: 2px;">Сформировано автоматически интерактивным геоатласом GeoAtlas SaaS</div>
                </div>
            </div>
        `;

        // Временно добавляем в DOM вне зоны видимости для генерации
        reportEl.style.position = 'fixed';
        reportEl.style.left = '-9999px';
        reportEl.style.top = '0';
        document.body.appendChild(reportEl);

        const opt = {
            margin: [8, 8, 8, 8],
            filename: 'Report_GeoAtlas.pdf',
            image: { type: 'jpeg', quality: 0.98 },
            html2canvas: { scale: 2, useCORS: true, logging: false },
            jsPDF: { unit: 'mm', format: 'a4', orientation: 'landscape' }
        };

        html2pdf().set(opt).from(reportEl).save().then(() => {
            document.body.removeChild(reportEl);
            showToast('✅ Отчет Report_GeoAtlas.pdf успешно скачан!');
        }).catch(err => {
            console.error('PDF generation error:', err);
            document.body.removeChild(reportEl);
            alert('Ошибка при генерации PDF: ' + err.message);
        });
    }
    window.generateExecutivePDFReport = generateExecutivePDFReport;

    // Admin tabs navigation
    const ADMIN_VALID_TABS = [
        'tab-home-overview', 'tab-testing', 'tab-journal', 'tab-overview', 'tab-maps', 'tab-statistics', 'tab-branding', 'tab-data-quality',
        'tab-backups', 'tab-user-analytics', 'tab-login-analytics', 'tab-usage-maps', 'tab-usage-learning',
        'tab-usage-duels', 'tab-monitoring', 'tab-audit-log', 'tab-legal-compliance'
    ];

    function _isStrictAdminRole() {
        try {
            const raw = document.getElementById('server-teacher-data');
            if (raw) {
                const t = JSON.parse(raw.textContent || '{}');
                if (t && t.role && t.role !== 'admin' && t.role !== 'dean') return false;
            }
        } catch (e) {}
        return true;
    }

    function switchAdminTab(tabId) {
        if (!ADMIN_VALID_TABS.includes(tabId) || (!_isStrictAdminRole() && ['tab-home-overview', 'tab-user-analytics', 'tab-login-analytics', 'tab-usage-maps', 'tab-usage-learning', 'tab-usage-duels', 'tab-monitoring', 'tab-data-quality', 'tab-backups', 'tab-audit-log', 'tab-legal-compliance', 'tab-maps', 'tab-statistics', 'tab-branding'].includes(tabId))) {
            tabId = _isStrictAdminRole() ? 'tab-home-overview' : 'tab-testing';
        }

        document.querySelectorAll('.admin-tab-btn').forEach(btn => {
            const isActive = btn.dataset.tab === tabId;
            btn.classList.toggle('active', isActive);
            btn.setAttribute('aria-selected', isActive ? 'true' : 'false');
        });

        document.querySelectorAll('.admin-tab-pane').forEach(pane => {
            pane.style.display = (pane.id === tabId) ? 'block' : 'none';
        });

        try {
            localStorage.setItem('admin_active_tab', tabId);
        } catch (e) {}

        if (tabId === 'tab-home-overview') {
            loadAdminOverview();
        } else if (tabId === 'tab-statistics') {
            window.loadStatistics?.();
        } else if (tabId === 'tab-maps') {
            if (typeof loadMapsList === 'function') loadMapsList();
        } else if (tabId === 'tab-branding') {
            initBrandSettingsForm();
        } else if (tabId === 'tab-overview') {
            setTimeout(() => renderExecutiveCharts(allResults), 60);
        } else if (tabId === 'tab-data-quality') {
            loadDataQualityReport(false);
        } else if (tabId === 'tab-user-analytics') {
            loadUserAnalytics();
        } else if (tabId === 'tab-login-analytics') {
            loadLoginAnalytics();
        } else if (tabId === 'tab-usage-maps' || tabId === 'tab-usage-learning' || tabId === 'tab-usage-duels') {
            loadUsageAnalytics();
        } else if (tabId === 'tab-monitoring' || tabId === 'tab-backups') {
            loadSystemHealth(false);
        } else if (tabId === 'tab-audit-log') {
            loadAuditLog();
        } else if (tabId === 'tab-legal-compliance') {
            loadLegalComplianceAdmin();
        }
    }
    window.switchAdminTab = switchAdminTab;

    async function loadAdminOverview() {
        try {
            const res = await fetch('/api/admin/overview', { credentials: 'same-origin' });
            if (res.status === 401) {
                window.syncGeoAtlasHeaderAuth?.(null);
                showToast('Сессия администратора истекла. Войдите заново.', true);
                _renderMiniCardGrid('ov-users-grid', [{ label: 'ТРЕБУЕТСЯ ВХОД', value: 'Сессия завершена', sub: 'Перейдите на страницу входа', color: '#D97706' }]);
                return;
            }
            if (!res.ok) throw new Error(`HTTP ${res.status}`);
            const d = await res.json();
            const genEl = document.getElementById('ov-generated-at');
            if (genEl) genEl.textContent = `Обновлено: ${d.generated_at_msk || '—'} (Europe/Moscow). Переиспользуются реальные данные SQLite и мониторинга.`;

            const u = d.users || {};
            _renderMiniCardGrid('ov-users-grid', [
                { label: 'ВСЕГО ПОЛЬЗОВАТЕЛЕЙ', value: u.total ?? 0, sub: `Подтв.: ${u.verified ?? 0} • Неподтв.: ${u.unverified ?? 0}`, color: '#2563EB' },
                { label: 'РЕГИСТРАЦИИ 7 / 30 ДН.', value: `${u.registrations_7d ?? 0} / ${u.registrations_30d ?? 0}`, sub: 'Новые аккаунты', color: '#059669' },
                { label: 'АКТИВНЫЕ 7 / 30 ДН.', value: `${u.active_7d ?? 0} / ${u.active_30d ?? 0}`, sub: 'Уникальные по сессиям входа', color: '#7C3AED' },
            ]);

            const a = d.activity || {};
            _renderMiniCardGrid('ov-activity-grid', [
                { label: 'ПОСЕЩАЕМОСТЬ (СЕГОДНЯ)', value: `${a.logins_today ?? 0} / ${a.unique_users_today ?? 0}`, sub: 'Успешные входы / уник. пользователи (МСК)', color: '#2563EB' },
                { label: 'ОТКРЫТИЙ КАРТ / ПАСПОРТОВ', value: `${a.map_opens ?? 0} / ${a.passport_opens ?? 0}`, sub: 'Реальные события телеметрии', color: '#0284C7' },
                { label: 'ЛАБОРАТОРИЯ (ПРОЕКТЫ)', value: a.lab_projects_count ?? 0, sub: `За 7 дн.: ${a.lab_projects_7d ?? 0} • Авторов: ${a.lab_users_count ?? 0}`, color: '#0EA5E9' },
                { label: 'ТЕСТЫ / ПРАКТИКУМ / ДУЭЛИ', value: `${a.completed_tests ?? 0} / ${a.practicum_attempts ?? 0} / ${a.duels_finished ?? 0}`, sub: `Комнат дуэлей: ${a.duels_created ?? 0}`, color: '#059669' },
            ]);

            const s = d.system || {};
            const terrainMap = s.terrain_layers || {};
            const terrainCount = Object.values(terrainMap).filter(Boolean).length;
            const terrainTotal = Object.keys(terrainMap).length;
            const backupSub = s.backup_status === 'verified_copy'
                ? `Последняя: ${s.latest_backup_at || '—'} (${s.backup_integrity_status || 'ok'})`
                : 'Копии не подтверждены';
            _renderMiniCardGrid('ov-system-grid', [
                { label: 'ПРИЛОЖЕНИЕ И ВЕРСИЯ', value: `${s.app_status === 'ok' ? 'OK' : 'Деградация'} (${s.app_version || '2.3.1'})`, sub: `SQLite: ${s.sqlite_ok ? 'OK' : 'Ошибка'} • Проверка: ${s.checked_at_msk || '—'}`, color: s.app_status === 'ok' && s.sqlite_ok ? '#059669' : '#DC2626' },
                { label: 'ГЕОДАННЫЕ И РЕЛЬЕФ', value: s.geodata_available ? 'Доступны' : 'Внимание', sub: `WorldCover: ${s.worldcover_available ? 'OK' : 'нет'} • Слоёв рельефа: ${terrainCount}/${terrainTotal || 0}`, color: s.geodata_available ? '#059669' : '#D97706' },
                { label: 'ОТКЛИК API И ОШИБКИ', value: `${s.avg_api_response_ms ?? 0} мс`, sub: `24ч ошибки: ${s.errors_24h ?? 0} • 4xx/5xx: ${s.http_4xx ?? 0}/${s.http_5xx ?? 0}`, color: (s.avg_api_response_ms || 0) >= 1000 ? '#DC2626' : (s.avg_api_response_ms || 0) >= 250 ? '#D97706' : '#059669' },
                { label: 'РЕЗЕРВНЫЕ КОПИИ', value: s.backup_status === 'verified_copy' ? 'Проверены' : 'Не подтверждены', sub: backupSub, color: s.backup_status === 'verified_copy' ? '#059669' : '#D97706' },
            ]);

            const evBox = document.getElementById('ov-recent-events');
            const evs = d.recent_events || [];
            if (evBox) {
                if (!evs.length) {
                    evBox.innerHTML = '<div style="color:var(--text-light);">Событий пока не зафиксировано.</div>';
                } else {
                    evBox.innerHTML = evs.map(ev => `
                        <div style="display:flex;justify-content:space-between;gap:8px;padding:6px 0;border-bottom:1px solid var(--border);">
                            <div><strong>${escapeHtml(ev.event_type)}</strong> — ${escapeHtml(ev.summary)}</div>
                            <code style="white-space:nowrap;font-size:11px;color:var(--text-light);">${escapeHtml((ev.created_at_msk || '').slice(5, 16))}</code>
                        </div>
                    `).join('');
                }
            }
        } catch (err) {
            _renderMiniCardGrid('ov-users-grid', [{ label: 'ОШИБКА ОБЗОРА', value: err.message, sub: 'Не удалось загрузить обзор', color: '#DC2626' }]);
        }
    }
    window.loadAdminOverview = loadAdminOverview;

    let lastDataQualityReport = null;

    async function loadDataQualityReport(checkRemote = false) {
        const tbody = document.getElementById('dq-table-body');
        const summaryBox = document.getElementById('dq-summary-cards');
        const remoteBtn = document.getElementById('btn-check-remote-quality');
        if (!tbody) return;
        if (remoteBtn) remoteBtn.disabled = true;
        tbody.innerHTML = '<tr><td colspan="10" style="text-align:center;padding:18px;">⏳ Проверка наборов данных...</td></tr>';

        try {
            const res = await fetch(`/api/admin/data-quality?check_remote=${checkRemote ? 'true' : 'false'}`, { credentials: 'same-origin' });
            if (!res.ok) throw new Error(`HTTP ${res.status}`);
            const report = await res.json();
            lastDataQualityReport = report;
            const s = report.summary || {};

            if (report.monitor_available === false || s.overall_status === 'unavailable') {
                if (summaryBox) summaryBox.innerHTML = '';
                tbody.innerHTML = `<tr><td colspan="10" style="text-align:center;color:#D97706;padding:18px;">⚠️ ${escapeHtml(report.message || 'Мониторинг геоданных временно недоступен в текущем окружении.')}</td></tr>`;
                return;
            }

            if (summaryBox) {
                summaryBox.innerHTML = `
                    <div class="exec-metric-card" style="background: var(--bg-sunken); border: 1px solid var(--border); padding: 14px; border-radius: 10px;">
                        <div style="font-size: 11px; color: var(--text-light); font-weight: 700;">ВСЕГО НАБОРОВ</div>
                        <div style="font-size: 22px; font-weight: 800; margin-top: 4px;">${s.total_datasets || 0}</div>
                    </div>
                    <div class="exec-metric-card" style="background: var(--bg-sunken); border: 1px solid var(--border); padding: 14px; border-radius: 10px;">
                        <div style="font-size: 11px; color: var(--text-light); font-weight: 700;">ПРОШЛИ ПРОВЕРКУ</div>
                        <div style="font-size: 22px; font-weight: 800; color: #059669; margin-top: 4px;">${s.passed || 0}</div>
                    </div>
                    <div class="exec-metric-card" style="background: var(--bg-sunken); border: 1px solid var(--border); padding: 14px; border-radius: 10px;">
                        <div style="font-size: 11px; color: var(--text-light); font-weight: 700;">ПРЕДУПРЕЖДЕНИЯ / ОШИБКИ</div>
                        <div style="font-size: 22px; font-weight: 800; color: ${(s.failed || 0) > 0 ? '#DC2626' : '#D97706'}; margin-top: 4px;">${s.warned || 0} / ${s.failed || 0}</div>
                    </div>
                    <div class="exec-metric-card" style="background: var(--bg-sunken); border: 1px solid var(--border); padding: 14px; border-radius: 10px;">
                        <div style="font-size: 11px; color: var(--text-light); font-weight: 700;">УСТАРЕВШИЕ / НЕ ПРОВЕРЕНО ИЛИ НЕДОСТУПНО</div>
                        <div style="font-size: 22px; font-weight: 800; color: ${(s.stale || 0) > 0 ? '#DC2626' : '#2563EB'}; margin-top: 4px;">${s.stale || 0} / ${(s.unknown || 0) + (s.not_checked || 0)}</div>
                    </div>
                `;
            }

            tbody.innerHTML = (report.datasets || []).map(ds => {
                const checkColor = ds.check_result === 'pass' ? '#059669' : (ds.check_result === 'warn' ? '#D97706' : ds.check_result === 'fail' ? '#DC2626' : '#64748B');
                const checkLabel = { pass: 'Проверено', warn: 'Предупреждение', fail: 'Ошибка',
                    not_applicable: 'Не применимо', not_checked: 'Не проверено' }[ds.check_result] || ds.check_result;
                const freshColors = { fresh: '#059669', attention: '#D97706', stale: '#DC2626', unknown: '#64748B', not_checked: '#64748B' };
                const freshColor = freshColors[ds.freshness_status] || '#64748B';
                const freshnessLabel = { fresh: 'Актуальность подтверждена', stale: 'Обновление доступно', unknown: 'Источник недоступен', not_checked: 'Не проверено', attention: 'Требует внимания' }[ds.freshness_status] || 'Неизвестно';
                const newerBadge = ds.newer_available ? `<div style="font-size:11px;color:#DC2626;font-weight:700;">Доступна ${escapeHtml(ds.remote_version || '')}</div>` : '';
                const warnCount = (ds.warnings || []).length + (ds.errors || []).length;
                return `
                    <tr>
                        <td><strong>${escapeHtml(ds.name)}</strong>${warnCount ? `<div style="font-size:11px;color:#D97706;">Замечаний: ${warnCount}</div>` : ''}</td>
                        <td>${escapeHtml(ds.region)}</td>
                        <td><div>${escapeHtml(ds.source)}</div><div style="font-size:11px;color:var(--text-light);">${escapeHtml(ds.license)}</div></td>
                        <td><div>${escapeHtml(ds.actual_version || ds.declared_version || '—')}</div><div style="font-size:11px;color:var(--text-light);">${escapeHtml(ds.generated_at || ds.last_downloaded_at || '—')}</div></td>
                        <td>${ds.latest_stat_year || '—'}</td>
                        <td>${ds.coverage_pct == null ? '—' : `${ds.coverage_pct}%`}</td>
                        <td>${ds.missing_total}</td>
                        <td><span style="font-weight:700;color:${checkColor};">${escapeHtml(checkLabel)}</span></td>
                        <td><span style="font-weight:700;color:${freshColor};">${freshnessLabel}</span>${newerBadge}</td>
                        <td><button type="button" class="btn btn-secondary btn-sm" onclick="showDataQualityDetails('${escapeHtml(ds.id)}')">Подробнее</button></td>
                    </tr>
                `;
            }).join('');
        } catch (err) {
            tbody.innerHTML = `<tr><td colspan="10" style="text-align:center;color:#DC2626;padding:18px;">Ошибка загрузки отчёта: ${escapeHtml(err.message)}</td></tr>`;
        } finally {
            if (remoteBtn) remoteBtn.disabled = false;
        }
    }
    window.loadDataQualityReport = loadDataQualityReport;

    function showDataQualityDetails(dsId) {
        const panel = document.getElementById('dq-detail-panel');
        if (!panel || !lastDataQualityReport) return;
        const ds = (lastDataQualityReport.datasets || []).find(d => d.id === dsId);
        if (!ds) return;
        const indsHtml = (ds.indicators || []).length
            ? `<table class="journal-table" style="margin-top:10px;"><thead><tr><th>Код</th><th>Показатель</th><th>Единица</th><th>Годы</th><th>Покрытие</th><th>Пропуски</th></tr></thead><tbody>` +
              ds.indicators.map(i => `<tr><td>${escapeHtml(i.code)}</td><td>${escapeHtml(i.name)}</td><td>${escapeHtml(i.unit)}</td><td>${i.first_year || '—'}–${i.latest_year || '—'}</td><td>${i.territories_with_data}/${i.expected_territories} (${i.coverage_pct}%)</td><td>${i.missing_count}</td></tr>`).join('') +
              `</tbody></table>`
            : '<div style="margin-top:8px;font-size:12.5px;color:var(--text-light);">Пространственный слой без временных рядов показателей.</div>';

        const scopeLabels = {
            runtime_compiled: 'подготовленные runtime-ресурсы Docker',
            source_and_runtime: 'исходный SHP и runtime-ресурсы',
            disabled_source: 'отключённый источник',
            source: 'исходный набор'
        };
        const scopeLabel = scopeLabels[ds.diagnostic_scope] || 'исходный набор';
        const infoNotes = (ds.info_notes || []).map(i => `ℹ️ ${i}`);
        const notes = [...(ds.errors || []).map(e => `❌ ${e}`), ...(ds.warnings || []).map(w => `⚠️ ${w}`)];
        panel.innerHTML = `
            <div style="display:flex;justify-content:space-between;align-items:center;gap:12px;">
                <strong>${escapeHtml(ds.name)} (${escapeHtml(ds.id)})</strong>
                <button type="button" class="btn btn-secondary btn-sm" onclick="document.getElementById('dq-detail-panel').style.display='none'">Закрыть</button>
            </div>
            <div style="font-size:12px;color:var(--text-light);margin-top:6px;">
                Владелец: ${escapeHtml(ds.owner_org)} · Проверка: ${escapeHtml(scopeLabel)} · Путь источника: <code>${escapeHtml(ds.local_path)}</code> · Размер источника: ${(ds.size_bytes / 1024).toFixed(1)} КБ · ${escapeHtml(ds.freshness_note || '')}
            </div>
            ${infoNotes.length ? `<div style="margin-top:8px;padding:8px 10px;border-radius:8px;border:1px solid var(--border);background:var(--bg-elevated);font-size:12px;color:var(--text-muted);">${infoNotes.map(escapeHtml).join('<br>')}</div>` : ''}
            ${notes.length ? `<div style="margin-top:8px;font-size:12px;color:#D97706;">${notes.map(escapeHtml).join('<br>')}</div>` : ''}
            ${indsHtml}
        `;
        panel.style.display = 'block';
        try { panel.scrollIntoView({ behavior: 'smooth', block: 'nearest' }); } catch (_) {}
    }
    window.showDataQualityDetails = showDataQualityDetails;

    let uaRegChartInstance = null;
    let uaMapsChartInstance = null;

    async function loadUserAnalytics(daysOverride) {
        const kpiGrid = document.getElementById('ua-kpi-grid');
        const emptyBanner = document.getElementById('ua-empty-banner');
        const periodSel = document.getElementById('ua-period-select');
        const days = Number.isFinite(daysOverride) ? daysOverride : Number(periodSel ? periodSel.value : 30) || 30;
        if (!kpiGrid) return;

        kpiGrid.innerHTML = '<div style="grid-column:1/-1;text-align:center;padding:18px;color:var(--text-light);">⏳ Загрузка статистики...</div>';

        try {
            const [res, lRes] = await Promise.all([
                fetch(`/api/admin/user-analytics?days=${encodeURIComponent(days)}`, { credentials: 'same-origin' }),
                fetch(`/api/admin/login-analytics?days=${encodeURIComponent(days)}`, { credentials: 'same-origin' }),
            ]);
            if (!res.ok) throw new Error(`HTTP ${res.status}`);
            const data = await res.json();
            const lData = lRes.ok ? await lRes.json() : null;
            const ls = lData?.summary || {};
            const ret = ls.retention || {};
            const u = data.users || {};
            const p = data.platform || {};
            const charts = data.charts || {};

            if (emptyBanner) {
                if ((u.total || 0) === 0 && (p.completed_tests || 0) === 0) {
                    emptyBanner.textContent = 'В базе данных пока нет зарегистрированных пользователей и завершённых тестов.';
                    emptyBanner.style.display = 'block';
                } else {
                    emptyBanner.style.display = 'none';
                }
            }

            const fmtRet = (obj) => (obj && obj.rate_pct !== null && obj.rate_pct !== undefined) ? `${obj.rate_pct}%` : '—';
            const cards = [
                { label: 'ВСЕГО ПОЛЬЗОВАТЕЛЕЙ', value: u.total ?? 0, sub: `Подтверждено: ${u.verified ?? 0} · Не подтверждено: ${u.unverified ?? 0}`, color: 'var(--text-main)' },
                { label: 'ПОДТВЕРЖДЁННЫЕ / ОЖИДАЮТ', value: `${u.verified ?? 0} / ${u.unverified ?? 0}`, sub: u.total ? `${Math.round(((u.verified || 0) / u.total) * 100)}% подтвердили email` : 'Нет аккаунтов', color: '#059669' },
                { label: 'РЕГИСТРАЦИИ (СЕГ. / 7Д / 30Д)', value: `${u.registrations_today ?? 0} / ${u.registrations_7d ?? 0} / ${u.registrations_30d ?? 0}`, sub: 'Новые регистрации по периодам', color: '#2563EB' },
                { label: 'DAU / WAU / MAU (ВХОДЫ)', value: lData ? `${ls.dau ?? '—'} / ${ls.wau ?? '—'} / ${ls.mau ?? '—'}` : 'Нет данных', sub: `Возвращаемость: ${ls.returning_rate_pct == null ? 'нет данных' : `${ls.returning_rate_pct}%`}`, color: '#7C3AED' },
                { label: 'RETENTION (D1 / D7 / D30)', value: `${fmtRet(ret.d1)} / ${fmtRet(ret.d7)} / ${fmtRet(ret.d30)}`, sub: 'Когортное удержание (если есть когорты)', color: '#059669' },
                { label: 'ЗАВЕРШЁННЫЕ ТЕСТЫ', value: p.completed_tests ?? 0, sub: `Посещений главной: ${p.site_visits ?? 0}`, color: '#059669' },
                { label: 'ДУЭЛИ (ВСЕГО / ЗАВЕРШЕНО)', value: `${p.duels_total ?? 0} / ${p.duels_finished ?? 0}`, sub: p.duels_note || 'Активные и сохранённые комнаты', color: '#D97706' },
            ];

            kpiGrid.innerHTML = cards.map(c => `
                <div class="exec-metric-card" style="background: var(--bg-sunken); border: 1px solid var(--border); padding: 14px; border-radius: 10px;">
                    <div style="font-size: 11px; color: var(--text-light); font-weight: 700;">${escapeHtml(c.label)}</div>
                    <div style="font-size: 21px; font-weight: 800; color: ${c.color}; margin-top: 4px;">${escapeHtml(String(c.value))}</div>
                    <div style="font-size: 11px; color: var(--text-light); margin-top: 4px;">${escapeHtml(c.sub)}</div>
                </div>
            `).join('');

            const titleEl = document.getElementById('ua-reg-chart-title');
            if (titleEl) {
                titleEl.textContent = `Динамика регистраций и активности за ${data.period_days || days} дн.`;
            }

            if (typeof Chart !== 'undefined') {
                const isDark = document.documentElement.getAttribute('data-theme') === 'dark' || document.body.classList.contains('dark-theme');
                const gridColor = isDark ? 'rgba(148,163,184,0.18)' : 'rgba(15,23,42,0.08)';
                const tickColor = isDark ? '#CBD5E1' : '#64748B';
                const mapLabelMap = { district: 'Районы и округа', river: 'Реки и водоёмы', center: 'Адм. центры', neighbor: 'Топология', puzzle: 'Пазл', rostov: 'Ростовская область', krasnodar: 'Краснодарский край' };

                const regSeries = charts.registrations_by_day || [];
                const actSeries = charts.active_users_by_day || [];
                const regCanvas = document.getElementById('ua-registrations-chart');
                if (regCanvas) {
                    if (uaRegChartInstance) uaRegChartInstance.destroy();
                    uaRegChartInstance = new Chart(regCanvas.getContext('2d'), {
                        type: 'line',
                        data: {
                            labels: regSeries.map(pt => pt.date.slice(5)),
                            datasets: [
                                {
                                    label: 'Регистрации',
                                    data: regSeries.map(pt => pt.count),
                                    borderColor: '#2563EB',
                                    backgroundColor: 'rgba(37, 99, 235, 0.14)',
                                    fill: true,
                                    tension: 0.3,
                                    borderWidth: 2,
                                },
                                {
                                    label: 'Активные пользователи',
                                    data: actSeries.map(pt => pt.count),
                                    borderColor: '#7C3AED',
                                    backgroundColor: 'rgba(124, 58, 237, 0.08)',
                                    fill: false,
                                    tension: 0.3,
                                    borderWidth: 2,
                                },
                            ],
                        },
                        options: {
                            responsive: true,
                            maintainAspectRatio: false,
                            plugins: { legend: { labels: { color: tickColor } } },
                            scales: {
                                x: { ticks: { color: tickColor, maxTicksLimit: 10 }, grid: { color: gridColor } },
                                y: { beginAtZero: true, ticks: { precision: 0, color: tickColor }, grid: { color: gridColor } },
                            },
                        },
                    });
                }

                const mapUsage = p.map_usage || [];
                const mapsEmpty = document.getElementById('ua-maps-empty');
                const mapsWrap = document.getElementById('ua-maps-chart-wrap');
                const mapsCanvas = document.getElementById('ua-maps-chart');
                if (mapUsage.length === 0) {
                    if (mapsEmpty) mapsEmpty.style.display = 'block';
                    if (mapsWrap) mapsWrap.style.display = 'none';
                } else {
                    if (mapsEmpty) mapsEmpty.style.display = 'none';
                    if (mapsWrap) mapsWrap.style.display = 'block';
                    if (mapsCanvas) {
                        if (uaMapsChartInstance) uaMapsChartInstance.destroy();
                        uaMapsChartInstance = new Chart(mapsCanvas.getContext('2d'), {
                            type: 'bar',
                            data: {
                                labels: mapUsage.map(m => mapLabelMap[m.region] || m.region),
                                datasets: [{
                                    label: 'Завершённых тестов',
                                    data: mapUsage.map(m => m.count),
                                    backgroundColor: 'rgba(5, 150, 105, 0.72)',
                                    borderRadius: 6,
                                }],
                            },
                            options: {
                                indexAxis: 'y',
                                responsive: true,
                                maintainAspectRatio: false,
                                plugins: { legend: { display: false } },
                                scales: {
                                    x: { beginAtZero: true, ticks: { precision: 0, color: tickColor }, grid: { color: gridColor } },
                                    y: { ticks: { color: tickColor }, grid: { display: false } },
                                },
                            },
                        });
                    }
                }
            }
        } catch (err) {
            kpiGrid.innerHTML = `<div style="grid-column:1/-1;text-align:center;color:#DC2626;padding:18px;">Ошибка загрузки статистики: ${escapeHtml(err.message)}</div>`;
        }
    }
    window.loadUserAnalytics = loadUserAnalytics;

    let laHourlyChartInstance = null;
    let laDailyChartInstance = null;

    async function loadLoginAnalytics() {
        const kpiGrid = document.getElementById('la-kpi-grid');
        const emptyBanner = document.getElementById('la-empty-banner');
        const dateInput = document.getElementById('la-date-input');
        const periodSel = document.getElementById('la-period-select');
        if (!kpiGrid) return;

        const days = periodSel ? periodSel.value : '30';
        const dateParam = dateInput && dateInput.value ? `&date=${encodeURIComponent(dateInput.value)}` : '';
        kpiGrid.innerHTML = '<div style="grid-column:1/-1;text-align:center;padding:18px;color:var(--text-light);">⏳ Загрузка статистики входов...</div>';

        try {
            const res = await fetch(`/api/admin/login-analytics?days=${encodeURIComponent(days)}${dateParam}`, { credentials: 'same-origin' });
            if (!res.ok) throw new Error(`HTTP ${res.status}`);
            const data = await res.json();
            const s = data.summary || {};

            if (dateInput && !dateInput.value && data.selected_date) {
                dateInput.value = data.selected_date;
            }

            if (emptyBanner) {
                if ((s.total_logins || 0) === 0) {
                    emptyBanner.textContent = 'За выбранный период успешных авторизаций пока не зафиксировано.';
                    emptyBanner.style.display = 'block';
                } else {
                    emptyBanner.style.display = 'none';
                }
            }

            const cards = [
                { label: 'ВСЕГО УСПЕШНЫХ ВХОДОВ', value: s.total_logins ?? 0, sub: 'За выбранный период', color: '#2563EB' },
                { label: 'УНИКАЛЬНЫХ ПОЛЬЗОВАТЕЛЕЙ', value: s.unique_users ?? 0, sub: 'Различные user_id за период', color: '#059669' },
                { label: 'ПОВТОРНЫХ ВХОДОВ', value: s.repeat_logins ?? 0, sub: 'Сверх первого входа за период', color: '#7C3AED' },
                { label: 'ВОШЛИ СЕГОДНЯ (МСК)', value: s.today_unique_users ?? 0, sub: 'Уникальных пользователей за сегодня', color: '#059669' },
                { label: 'САМЫЙ АКТИВНЫЙ ЧАС', value: s.peak_hour_label || '—', sub: s.peak_hour_logins ? `Входов за час: ${s.peak_hour_logins}` : `Нет входов за ${data.selected_date || ''}`, color: '#D97706' },
            ];

            kpiGrid.innerHTML = cards.map(c => `
                <div class="exec-metric-card" style="background: var(--bg-sunken); border: 1px solid var(--border); padding: 14px; border-radius: 10px;">
                    <div style="font-size: 11px; color: var(--text-light); font-weight: 700;">${escapeHtml(c.label)}</div>
                    <div style="font-size: 21px; font-weight: 800; color: ${c.color}; margin-top: 4px;">${escapeHtml(String(c.value))}</div>
                    <div style="font-size: 11px; color: var(--text-light); margin-top: 4px;">${escapeHtml(c.sub)}</div>
                </div>
            `).join('');

            const hourlyTitle = document.getElementById('la-hourly-title');
            if (hourlyTitle) {
                hourlyTitle.textContent = `Почасовая активность за ${data.selected_date || ''} (24 ч, Europe/Moscow)`;
            }

            if (typeof Chart !== 'undefined') {
                const isDark = document.documentElement.getAttribute('data-theme') === 'dark' || document.body.classList.contains('dark-theme');
                const gridColor = isDark ? 'rgba(148,163,184,0.18)' : 'rgba(15,23,42,0.08)';
                const tickColor = isDark ? '#CBD5E1' : '#64748B';
                const mapLabelMap = { district: 'Районы и округа', river: 'Реки и водоёмы', center: 'Адм. центры', neighbor: 'Топология', puzzle: 'Пазл', rostov: 'Ростовская область', krasnodar: 'Краснодарский край' };

                const hourly = data.hourly || [];
                const hourlyCanvas = document.getElementById('la-hourly-chart');
                if (hourlyCanvas) {
                    if (laHourlyChartInstance) laHourlyChartInstance.destroy();
                    laHourlyChartInstance = new Chart(hourlyCanvas.getContext('2d'), {
                        data: {
                            labels: hourly.map(h => h.label),
                            datasets: [
                                {
                                    type: 'bar',
                                    label: 'Успешные входы',
                                    data: hourly.map(h => h.logins),
                                    backgroundColor: 'rgba(37, 99, 235, 0.7)',
                                    borderRadius: 4,
                                },
                                {
                                    type: 'line',
                                    label: 'Уникальные пользователи',
                                    data: hourly.map(h => h.unique_users),
                                    borderColor: '#059669',
                                    backgroundColor: 'rgba(5, 150, 105, 0.15)',
                                    tension: 0.25,
                                    borderWidth: 2,
                                },
                            ],
                        },
                        options: {
                            responsive: true,
                            maintainAspectRatio: false,
                            plugins: { legend: { labels: { color: tickColor } } },
                            scales: {
                                x: { ticks: { color: tickColor, maxTicksLimit: 12 }, grid: { color: gridColor } },
                                y: { beginAtZero: true, ticks: { precision: 0, color: tickColor }, grid: { color: gridColor } },
                            },
                        },
                    });
                }

                const daily = data.daily || [];
                const dailyEmpty = document.getElementById('la-daily-empty');
                const dailyWrap = document.getElementById('la-daily-chart-wrap');
                const dailyCanvas = document.getElementById('la-daily-chart');
                if (daily.length === 0) {
                    if (dailyEmpty) dailyEmpty.style.display = 'block';
                    if (dailyWrap) dailyWrap.style.display = 'none';
                } else {
                    if (dailyEmpty) dailyEmpty.style.display = 'none';
                    if (dailyWrap) dailyWrap.style.display = 'block';
                    if (dailyCanvas) {
                        if (laDailyChartInstance) laDailyChartInstance.destroy();
                        laDailyChartInstance = new Chart(dailyCanvas.getContext('2d'), {
                            data: {
                                labels: daily.map(d => d.date.slice(5)),
                                datasets: [
                                    {
                                        type: 'bar',
                                        label: 'Входы',
                                        data: daily.map(d => d.logins),
                                        backgroundColor: 'rgba(124, 58, 237, 0.65)',
                                        borderRadius: 4,
                                    },
                                    {
                                        type: 'line',
                                        label: 'Уникальные пользователи',
                                        data: daily.map(d => d.unique_users),
                                        borderColor: '#059669',
                                        tension: 0.25,
                                        borderWidth: 2,
                                    },
                                ],
                            },
                            options: {
                                responsive: true,
                                maintainAspectRatio: false,
                                plugins: { legend: { labels: { color: tickColor } } },
                                scales: {
                                    x: { ticks: { color: tickColor, maxTicksLimit: 12 }, grid: { color: gridColor } },
                                    y: { beginAtZero: true, ticks: { precision: 0, color: tickColor }, grid: { color: gridColor } },
                                },
                            },
                        });
                    }
                }
            }
        } catch (err) {
            kpiGrid.innerHTML = `<div style="grid-column:1/-1;text-align:center;color:#DC2626;padding:18px;">Ошибка загрузки статистики входов: ${escapeHtml(err.message)}</div>`;
        }
    }
    window.loadLoginAnalytics = loadLoginAnalytics;

    let analyticsRefreshTimer = null;
    function toggleAnalyticsAutoRefresh(enabled) {
        if (analyticsRefreshTimer) {
            clearInterval(analyticsRefreshTimer);
            analyticsRefreshTimer = null;
        }
        if (enabled) {
            analyticsRefreshTimer = setInterval(() => {
                const active = document.querySelector('.admin-tab-btn.active')?.dataset?.tab;
                if (active === 'tab-user-analytics') loadUserAnalytics();
                else if (active === 'tab-login-analytics') loadLoginAnalytics();
                else if (active === 'tab-usage-maps' || active === 'tab-usage-learning' || active === 'tab-usage-duels') loadUsageAnalytics();
                else if (active === 'tab-monitoring') loadSystemHealth();
                else if (active === 'tab-audit-log') loadAuditLog();
            }, 30000);
        }
    }
    window.toggleAnalyticsAutoRefresh = toggleAnalyticsAutoRefresh;

    let udDailyChartInstance = null;

    function _renderMiniCardGrid(containerId, cards) {
        const el = document.getElementById(containerId);
        if (!el) return;
        el.innerHTML = cards.map(c => `
            <div class="exec-metric-card" style="background: var(--bg-sunken); border: 1px solid var(--border); padding: 14px; border-radius: 10px;">
                <div style="font-size: 11px; color: var(--text-light); font-weight: 700;">${escapeHtml(c.label)}</div>
                <div style="font-size: 21px; font-weight: 800; color: ${c.color || 'var(--text-main)'}; margin-top: 4px;">${escapeHtml(String(c.value))}</div>
                <div style="font-size: 11px; color: var(--text-light); margin-top: 4px;">${escapeHtml(c.sub || '')}</div>
            </div>
        `).join('');
    }

    function _renderMiniListBox(title, rows, cols, emptyText) {
        if (!rows || rows.length === 0) {
            return `<div style="padding:16px;border:1px solid var(--border);border-radius:12px;background:var(--bg-sunken);">
                <h3 style="margin:0 0 10px;font-size:14px;font-weight:700;">${escapeHtml(title)}</h3>
                <div style="font-size:13px;color:var(--text-light);padding:12px 0;">${escapeHtml(emptyText)}</div>
            </div>`;
        }
        const body = rows.map(r => `<tr>${cols.map(c => `<td>${escapeHtml(String(r[c.key] ?? '—'))}</td>`).join('')}</tr>`).join('');
        return `<div style="padding:16px;border:1px solid var(--border);border-radius:12px;background:var(--bg-sunken);">
            <h3 style="margin:0 0 10px;font-size:14px;font-weight:700;">${escapeHtml(title)}</h3>
            <div class="table-responsive"><table class="data-table"><thead><tr>${cols.map(c => `<th>${escapeHtml(c.label)}</th>`).join('')}</tr></thead><tbody>${body}</tbody></table></div>
        </div>`;
    }

    let passportNamesPromise;
    function passportNames() {
        if (!passportNamesPromise) passportNamesPromise = Promise.all(['rostov', 'krasnodar'].map(async region => {
            try {
                const response = await fetch(`/public/maps/${region}_passports.json`);
                if (!response.ok) return [region, {}];
                return [region, (await response.json()).territories || {}];
            } catch (_) { return [region, {}]; }
        })).then(entries => Object.fromEntries(entries));
        return passportNamesPromise;
    }
    function mapLabel(raw) {
        const names = { rostov: 'Ростовская область', krasnodar: 'Краснодарский край',
            compare: 'Сравнение территорий', historical: 'Исторические карты',
            'land-cover': 'Земной покров', maps3d: '3D-карта', timeline: 'Атлас времени',
            studio: 'Конструктор карт', laboratory: 'Пространственная лаборатория',
            'remote-sensing': 'Дистанционное зондирование' };
        const [kind, region] = String(raw || '').split(':');
        if (names[kind]) return region && names[region] ? `${names[kind]} — ${names[region]}` : names[kind];
        return raw;
    }

    async function loadUsageAnalytics() {
        const periodSel = document.getElementById('um-period-select');
        const days = periodSel ? periodSel.value : '30';
        try {
            const res = await fetch(`/api/admin/usage-analytics?days=${encodeURIComponent(days)}`, { credentials: 'same-origin' });
            if (!res.ok) throw new Error(`HTTP ${res.status}`);
            const data = await res.json();
            const maps = data.maps || {};
            const passportIndex = await passportNames();
            const mapRows = (maps.by_map || []).map(row => ({ ...row, map: mapLabel(row.map) }));
            const passportRows = (maps.by_passport || []).map(row => {
                const [region, oktmo] = String(row.territory || '').split(':');
                const name = passportIndex[region]?.[oktmo]?.name;
                return { ...row, territory: name ? `${name} — ${mapLabel(region)}` : row.territory };
            });
            const modeRows = (maps.by_analytics_mode || []).map(row => ({ ...row, mode: mapLabel(row.mode) }));
            const lr = data.learning || {};
            const duels = data.duels || {};

            // Maps tab
            _renderMiniCardGrid('um-kpi-grid', [
                { label: 'ОТКРЫТИЙ КАРТ', value: maps.total_map_opens ?? 0, sub: `Уник. пользователей: ${maps.unique_map_users ?? 0}`, color: '#2563EB' },
                { label: 'ОТКРЫТИЙ ПАСПОРТОВ', value: maps.total_passport_opens ?? 0, sub: 'Географические паспорта', color: '#059669' },
                { label: 'ПЕРЕКЛЮЧЕНИЙ СЛОЁВ', value: maps.total_layer_toggles ?? 0, sub: 'Тематические слои и фильтры', color: '#7C3AED' },
            ]);
            const umTables = document.getElementById('um-tables-grid');
            if (umTables) {
                umTables.innerHTML =
                    _renderMiniListBox('Популярность карт', mapRows, [{ key: 'map', label: 'Карта' }, { key: 'count', label: 'Открытий' }], 'Событий открытия карт пока нет.') +
                    _renderMiniListBox('Популярность паспортов', passportRows, [{ key: 'territory', label: 'Территория' }, { key: 'count', label: 'Открытий' }], 'Событий открытия паспортов пока нет.') +
                    _renderMiniListBox('Режимы аналитики (Земной покров / Исторические / Сравнение)', modeRows, [{ key: 'mode', label: 'Режим' }, { key: 'count', label: 'Открытий' }], 'Событий аналитики пока нет.');
            }

            // Learning tab
            const prac = lr.practicum || {};
            const dict = lr.dictionary || {};
            _renderMiniCardGrid('ul-kpi-grid', [
                { label: 'ЗАВЕРШЕНО ТЕСТОВ', value: lr.completed_tests ?? 0, sub: 'По таблице results', color: '#059669' },
                { label: 'СРЕДНИЙ БАЛЛ ТЕСТОВ', value: lr.avg_score !== null && lr.avg_score !== undefined ? lr.avg_score : 'Нет данных', sub: lr.avg_accuracy_pct !== null && lr.avg_accuracy_pct !== undefined ? `Средняя точность: ${lr.avg_accuracy_pct}%` : 'Недостаточно данных', color: '#2563EB' },
                { label: 'ПРАКТИКУМ НА КАРТЕ', value: prac.attempts ?? 0, sub: prac.accuracy_pct !== null && prac.accuracy_pct !== undefined ? `Верных: ${prac.correct ?? 0} (${prac.accuracy_pct}%)` : 'Попыток пока нет', color: '#7C3AED' },
                { label: 'КАРТОЧКИ СЛОВАРЯ', value: dict.terms_tracked ?? 0, sub: `Знаю: ${dict.terms_known ?? 0} • Повторить: ${dict.terms_repeat ?? 0}`, color: '#D97706' },
            ]);
            const ulTables = document.getElementById('ul-tables-grid');
            if (ulTables) {
                ulTables.innerHTML =
                    _renderMiniListBox('Сложные темы тестов (по точности)', lr.hardest_topics, [{ key: 'topic', label: 'Тема / карта' }, { key: 'attempts', label: 'Попыток' }, { key: 'avg_accuracy', label: 'Точность %' }], 'Нет завершённых тестов.') +
                    _renderMiniListBox('Сложные вопросы и объекты (mistakes_log)', lr.hardest_questions, [{ key: 'question', label: 'Объект / вопрос' }, { key: 'mistakes', label: 'Ошибок' }], 'Ошибок в журнале не зафиксировано.') +
                    _renderMiniListBox('Практикум по типам заданий', prac.by_type, [{ key: 'task_type', label: 'Тип' }, { key: 'attempts', label: 'Попыток' }, { key: 'correct', label: 'Верно' }], 'Попыток практикума пока нет.');
            }

            // Duels tab
            const udNote = document.getElementById('ud-note');
            if (udNote && duels.note) udNote.textContent = duels.note;
            _renderMiniCardGrid('ud-kpi-grid', [
                { label: 'СОЗДАНО ИГР', value: duels.duels_created ?? 0, sub: `Незавершённых: ${duels.duels_unfinished ?? 0}`, color: '#2563EB' },
                { label: 'ЗАВЕРШЕНО ИГР', value: duels.duels_finished ?? 0, sub: 'Успешное завершение или сдача', color: '#059669' },
                { label: 'CENTER / PUZZLE', value: `${duels.center_count ?? 0} / ${duels.puzzle_count ?? 0}`, sub: 'Популярность режимов', color: '#7C3AED' },
                { label: 'УНИКАЛЬНЫХ УЧАСТНИКОВ', value: duels.unique_participants ?? 0, sub: duels.avg_duration_sec !== null ? `Средняя длит.: ${duels.avg_duration_sec} с` : 'Длительность: нет данных', color: '#D97706' },
            ]);

            const udDaily = duels.daily || [];
            const udEmpty = document.getElementById('ud-empty');
            const udWrap = document.getElementById('ud-chart-wrap');
            const udCanvas = document.getElementById('ud-daily-chart');
            if (udDaily.length === 0) {
                if (udEmpty) udEmpty.style.display = 'block';
                if (udWrap) udWrap.style.display = 'none';
            } else if (typeof Chart !== 'undefined' && udCanvas) {
                if (udEmpty) udEmpty.style.display = 'none';
                if (udWrap) udWrap.style.display = 'block';
                const isDark = document.documentElement.getAttribute('data-theme') === 'dark' || document.body.classList.contains('dark-theme');
                const tickColor = isDark ? '#94A3B8' : '#64748B';
                const gridColor = isDark ? 'rgba(148,163,184,0.18)' : 'rgba(15,23,42,0.08)';
                if (udDailyChartInstance) udDailyChartInstance.destroy();
                udDailyChartInstance = new Chart(udCanvas.getContext('2d'), {
                    type: 'bar',
                    data: {
                        labels: udDaily.map(d => d.date.slice(5)),
                        datasets: [
                            { label: 'Создано', data: udDaily.map(d => d.created), backgroundColor: 'rgba(37,99,235,0.65)', borderRadius: 4 },
                            { label: 'Завершено', data: udDaily.map(d => d.finished), backgroundColor: 'rgba(5,150,105,0.75)', borderRadius: 4 },
                        ],
                    },
                    options: {
                        responsive: true,
                        maintainAspectRatio: false,
                        plugins: { legend: { labels: { color: tickColor } } },
                        scales: {
                            x: { ticks: { color: tickColor }, grid: { color: gridColor } },
                            y: { beginAtZero: true, ticks: { precision: 0, color: tickColor }, grid: { color: gridColor } },
                        },
                    },
                });
            }
        } catch (err) {
            showToast(`Ошибка загрузки аналитики: ${err.message}`);
        }
    }
    window.loadUsageAnalytics = loadUsageAnalytics;

    async function loadSystemHealth(runQuickCheck = false) {
        try {
            const url = `/api/admin/system-health${runQuickCheck ? '?run_quick_check=true' : ''}`;
            const res = await fetch(url, { credentials: 'same-origin' });
            if (!res.ok) throw new Error(`HTTP ${res.status}`);
            const h = await res.json();
            const hostNote = document.getElementById('mon-host-note');
            if (hostNote && h.host_metrics_note) {
                hostNote.textContent = `Последняя проверка: ${h.checked_at_msk || '—'} МСК. ${h.host_metrics_note}`;
            }
            const sizeMb = ((h.sqlite_size_bytes || 0) / (1024 * 1024)).toFixed(2);
            const walKb = ((h.wal_size_bytes || 0) / 1024).toFixed(1);
            const geo = h.geodata || {};
            const errs = h.errors_24h || {};
            const memSub = h.container_mem_total_mb
                ? `Контейнер RAM: ${h.container_mem_available_mb ?? '—'} / ${h.container_mem_total_mb} МБ`
                : 'Метрики хоста недоступны в текущей конфигурации';

            const tl = h.terrain_layers || {};
            const tlCount = Object.values(tl).filter(Boolean).length;
            const tlTotal = Object.keys(tl).length;
            const geoQualityText = { pass: 'Проверено', warn: 'Предупреждение', fail: 'Ошибка', ok: 'Доступны', not_checked: 'Не проверено', not_run: 'Не запускалась', unknown: 'Неизвестно' }[geo.quality_status] || geo.quality_status || 'Не проверено';
            _renderMiniCardGrid('mon-kpi-grid', [
                { label: 'ПРИЛОЖЕНИЕ', value: h.app_status === 'ok' ? 'Доступно (OK)' : 'Деградация', sub: `Релиз: ${h.app_version || '2.3.1'} • Commit: ${h.git_commit || 'неизвестен'} • Сборка: ${h.image_build_date || 'неизвестна'} • Запуск: ${h.app_started_at_msk || 'неизвестен'} МСК • Uptime: ${h.uptime_seconds ?? 0} с • ${memSub}`, color: h.app_status === 'ok' ? '#059669' : '#DC2626' },
                { label: 'СРЕДНЕЕ ВРЕМЯ API', value: `${h.avg_api_response_ms ?? 0} мс`, sub: `API-запросов: ${h.api_requests_count ?? 0} • Проектов лаборатории: ${h.lab_projects_count ?? 0}`, color: '#2563EB' },
                { label: 'HTTP 4XX / 5XX', value: `${h.http_4xx ?? 0} / ${h.http_5xx ?? 0}`, sub: `Ошибок 24ч в БД: ${errs.total_errors ?? 0}`, color: (h.http_5xx || 0) > 0 ? '#DC2626' : '#D97706' },
                { label: 'БАЗА SQLITE', value: h.sqlite_ok ? `${sizeMb} МБ` : 'Ошибка', sub: `Журнал изменений: ${walKb} КБ • Таблиц: ${h.sqlite_tables_count ?? 0} • Индексов: ${h.sqlite_indexes_count ?? 0} • Целостность: ${h.sqlite_integrity || '—'}`, color: h.sqlite_ok ? '#059669' : '#DC2626' },
                { label: 'ГЕОДАННЫЕ И РЕЛЬЕФ', value: h.geodata_available ? 'Доступны' : 'Ошибка', sub: `WorldCover: ${h.worldcover_available ? `${geo.worldcover_mbtiles_size_mb} МБ` : 'нет'} • Слоёв рельефа: ${tlCount}/${tlTotal || 0} • Качество: ${geoQualityText}`, color: h.geodata_available ? '#059669' : '#DC2626' },
                { label: 'РЕЗЕРВНЫЕ КОПИИ', value: h.backup_status === 'verified_copy' ? 'Копия проверена' : 'Не подтверждены', sub: `Последняя: ${escapeHtml(h.latest_backup_at || 'нет')} • Целостность: ${escapeHtml(h.backup_integrity_status || 'не проверена')} • Восстановление: ${escapeHtml(h.last_restore_verified_at || 'не проверено')} • Расписание: ${h.backups_configured ? 'заявлено в конфигурации' : 'не настроено'}`, color: h.backup_status === 'verified_copy' ? '#059669' : '#D97706' },
            ]);

            const monDetails = document.getElementById('mon-details-grid');
            if (monDetails) {
                monDetails.innerHTML =
                    _renderMiniListBox('Производительность маршрутов (текущий процесс)', h.route_perf || [], [
                        { key: 'route', label: 'Маршрут' },
                        { key: 'requests', label: 'Запросы' },
                        { key: 'avg_ms', label: 'Ср. мс' },
                        { key: 'errors_5xx', label: '5xx' },
                    ], 'Запросов к API пока не зарегистрировано.') +
                    _renderMiniListBox('Технические ошибки за 24 часа', errs.recent || [], [
                        { key: 'event_id', label: 'ID' },
                        { key: 'route', label: 'Маршрут' },
                        { key: 'status_code', label: 'Код' },
                        { key: 'created_at_msk', label: 'Время (МСК)' },
                    ], 'Ошибок за последние 24 часа не зафиксировано.');
            }

            const backupsBox = document.getElementById('backups-status-box');
            if (backupsBox) {
                if (h.backup_status === 'verified_copy' && (h.backup_items || []).length > 0) {
                    backupsBox.innerHTML = `
                        <div style="padding:12px 14px;border-radius:10px;border:1px solid #059669;background:rgba(5,150,105,0.08);margin-bottom:14px;">
                            <strong>✅ ${escapeHtml(h.backup_note)}</strong>
                            <div>SHA-256 SQLite: <code>${escapeHtml(h.backup_sha256 || 'не проверена')}</code></div>
                            <div>Ресурсы карт: ${h.backup_maps_verified ? `проверены (${escapeHtml(h.backup_maps_archive || '')})` : 'не подтверждены'}</div>
                            <div>Ежедневное расписание: ${h.backups_configured ? 'заявлено в конфигурации' : 'не настроено'}</div>
                        </div>
                        <table class="data-table">
                            <thead><tr><th>Файл копии</th><th>Размер (КБ)</th><th>Дата изменения (МСК)</th></tr></thead>
                            <tbody>${h.backup_items.map(b => `<tr><td><code>${escapeHtml(b.name)}</code></td><td>${b.size_kb}</td><td>${escapeHtml(b.modified_msk)}</td></tr>`).join('')}</tbody>
                        </table>`;
                } else {
                    const planItems = (h.backup_plan || []).map(p => `<li>${escapeHtml(p)}</li>`).join('');
                    backupsBox.innerHTML = `
                        <div style="padding:14px 16px;border-radius:10px;border:1px dashed #D97706;background:rgba(217,119,6,0.08);margin-bottom:14px;">
                            <div style="font-weight:700;margin-bottom:4px;">⚠️ ${escapeHtml(h.backup_note)}</div>
                            <div style="color:var(--text-light);">Автоматическое восстановление не выполняется; проверка использует временную БД.</div>
                        </div>
                        <div style="padding:14px;border:1px solid var(--border);border-radius:10px;background:var(--bg-sunken);">
                            <div style="font-weight:700;margin-bottom:8px;">Рекомендуемый план настройки резервного копирования:</div>
                            <ul style="margin:0;padding-left:20px;line-height:1.6;">${planItems}</ul>
                        </div>`;
                }
            }
        } catch (err) {
            _renderMiniCardGrid('mon-kpi-grid', [{ label: 'ОШИБКА', value: err.message, sub: 'Не удалось получить статус', color: '#DC2626' }]);
        }
    }
    window.loadSystemHealth = loadSystemHealth;

    async function createAdminBackup() {
        const button = document.getElementById('backup-create-btn');
        if (button) button.disabled = true;
        try {
            const response = await fetch('/api/admin/backups', { method: 'POST', credentials: 'same-origin' });
            if (!response.ok) throw new Error(`HTTP ${response.status}`);
            await loadSystemHealth(true);
            showToast('Проверенная копия создана');
        } catch (error) {
            showToast(`Ошибка резервирования: ${error.message}`, true);
        } finally {
            if (button) button.disabled = false;
        }
    }
    async function verifyAdminBackups() {
        const button = document.getElementById('backup-verify-btn');
        if (button) button.disabled = true;
        try {
            await loadSystemHealth(true);
            showToast('Проверка целостности и резервных копий выполнена');
        } catch (error) {
            showToast(`Ошибка проверки: ${error.message}`, true);
        } finally {
            if (button) button.disabled = false;
        }
    }
    window.verifyAdminBackups = verifyAdminBackups;

    async function exportMoodleGrades() {
        try {
            const res = await fetch('/api/admin/export-moodle', { credentials: 'same-origin' });
            if (!res.ok) {
                const err = await res.json().catch(() => ({}));
                showToast(err.detail || `Экспорт недоступен (HTTP ${res.status})`, true);
                return;
            }
            const blob = await res.blob();
            const link = document.createElement('a');
            const url = URL.createObjectURL(blob);
            link.href = url;
            link.download = 'geoatlas_moodle_export.csv';
            document.body.appendChild(link);
            link.click();
            link.remove();
            setTimeout(() => URL.revokeObjectURL(url), 1500);
            showToast('Ведомость для Moodle/1C выгружена');
        } catch (error) {
            showToast(`Ошибка экспорта: ${error.message}`, true);
        }
    }
    window.exportMoodleGrades = exportMoodleGrades;

    window.auditPage = 0;
    const auditLabels = { login_success: 'Успешный вход', user_register: 'Регистрация',
        email_verified: 'Подтверждение почты', test_completed: 'Завершение теста',
        app_error: 'Ошибка приложения', backup_created: 'Создание резервной копии' };
    async function loadAuditLog(page = 0) {
        const tbody = document.getElementById('al-table-body');
        const selType = document.getElementById('al-type-select');
        const selDays = document.getElementById('al-days-select');
        const selCat = document.getElementById('al-cat-select');
        const selStatus = document.getElementById('al-status-select');
        const searchEl = document.getElementById('al-search-input');
        if (!tbody) return;
        const et = selType ? selType.value : 'all';
        const days = selDays ? selDays.value : '30';
        const cat = selCat ? selCat.value : 'all';
        const st = selStatus ? selStatus.value : 'all';
        const sid = searchEl ? searchEl.value.trim() : '';
        tbody.innerHTML = '<tr><td colspan="7" style="text-align:center;padding:16px;">⏳ Загрузка журнала...</td></tr>';
        try {
            const qs = new URLSearchParams({
                event_type: et, days, category: cat, status: st, search_id: sid, limit: '25', page: String(page),
            });
            const res = await fetch(`/api/admin/audit-log?${qs.toString()}`, { credentials: 'same-origin' });
            if (!res.ok) throw new Error(`HTTP ${res.status}`);
            const data = await res.json();
            const events = data.events || [];
            window.auditPage = data.page || 0;
            const prev = document.getElementById('al-prev');
            const next = document.getElementById('al-next');
            if (prev) prev.disabled = window.auditPage === 0;
            if (next) next.disabled = !data.has_more;
            const label = document.getElementById('al-page-label');
            if (label) label.textContent = `Страница ${window.auditPage + 1}`;
            if (events.length === 0) {
                tbody.innerHTML = '<tr><td colspan="7" style="text-align:center;padding:16px;color:var(--text-light);">Событий по выбранным фильтрам не найдено.</td></tr>';
                return;
            }
            tbody.innerHTML = events.map(ev => {
                const badgeCls = ev.status === 'error' ? 'error' : ev.status === 'warning' ? 'warning' : 'ok';
                return `
                <tr>
                    <td><code>${escapeHtml(ev.event_code || ('#' + ev.id))}</code></td>
                    <td><code>${escapeHtml(ev.created_at_msk)}</code></td>
                    <td>${escapeHtml(ev.category || 'system')}</td>
                    <td><span style="font-weight:700;" title="${escapeHtml(ev.event_type)}">${escapeHtml(auditLabels[ev.event_type] || ev.event_type)}</span></td>
                    <td><span class="admin-status-badge ${badgeCls}">${escapeHtml(ev.status || 'success')}</span></td>
                    <td>${escapeHtml(ev.actor_role)}</td>
                    <td>${escapeHtml(ev.summary)}</td>
                </tr>`;
            }).join('');
        } catch (err) {
            tbody.innerHTML = `<tr><td colspan="7" style="text-align:center;color:#DC2626;padding:16px;">Ошибка: ${escapeHtml(err.message)}</td></tr>`;
        }
    }
    window.loadAuditLog = loadAuditLog;

    function initAdminTabs() {
        const isStrictAdmin = _isStrictAdminRole();
        if (!isStrictAdmin) {
            document.querySelectorAll('[data-admin-only="1"]').forEach(el => {
                el.style.display = 'none';
            });
        }
        const hash = (window.location.hash || '').replace('#', '').trim();
        let targetTab = isStrictAdmin ? 'tab-home-overview' : 'tab-testing';

        if (ADMIN_VALID_TABS.includes(`tab-${hash}`)) {
            targetTab = `tab-${hash}`;
        } else if (ADMIN_VALID_TABS.includes(hash)) {
            targetTab = hash;
        } else {
            try {
                const saved = localStorage.getItem('admin_active_tab');
                if (saved && ADMIN_VALID_TABS.includes(saved)) {
                    targetTab = saved;
                }
            } catch (e) {}
        }
        if (!isStrictAdmin && ['tab-home-overview', 'tab-user-analytics', 'tab-login-analytics', 'tab-usage-maps', 'tab-usage-learning', 'tab-usage-duels', 'tab-monitoring', 'tab-data-quality', 'tab-backups', 'tab-audit-log', 'tab-legal-compliance', 'tab-maps', 'tab-statistics', 'tab-branding'].includes(targetTab)) {
            targetTab = 'tab-testing';
        }

        switchAdminTab(targetTab);
    }
    window.addEventListener('DOMContentLoaded', initAdminTabs);

    // White-label branding
    let currentBrandConfig = {
        org_name: "Институт наук о Земле ЮФУ",
        org_short: "ЮФУ",
        brand_title: "GeoAtlas",
        brand_tag: "SFEDU GIS",
        sub_title: "Электронная ведомость проверочных работ, контрольных срезов и мониторинг успеваемости",
        logo_emoji: "🎓",
        logo_url: "",
        allowed_email_domain: "@sfedu.ru",
        primary_color: "#2563EB",
        primary_hover: "#1D4ED8",
        secondary_color: "#0284C7",
        accent_color: "#7C3AED",
        footer_text: "Институт наук о Земле (ИНоЗ) ЮФУ • Кафедра социально-экономической географии и природопользования"
    };

    const UNIVERSITY_PRESETS = {
        sfedu: {
            org_name: "Институт наук о Земле ЮФУ",
            org_short: "ЮФУ",
            brand_tag: "SFEDU GIS",
            sub_title: "Электронная ведомость проверочных работ, контрольных срезов и мониторинг успеваемости",
            logo_emoji: "🎓",
            allowed_email_domain: "@sfedu.ru",
            primary_color: "#2563EB",
            primary_hover: "#1D4ED8",
            accent_color: "#7C3AED"
        },
        msu: {
            org_name: "Географический факультет МГУ им. М.В. Ломоносова",
            org_short: "МГУ",
            brand_tag: "MSU GIS",
            sub_title: "Единая платформа геоинформационного контроля и срезов знаний МГУ",
            logo_emoji: "🏛️",
            allowed_email_domain: "@msu.ru",
            primary_color: "#881337",
            primary_hover: "#9F1239",
            accent_color: "#DC2626"
        },
        spbu: {
            org_name: "Институт наук о Земле СПбГУ",
            org_short: "СПбГУ",
            brand_tag: "SPBU GIS",
            sub_title: "Академический атлас и цифровая ведомость кафедр СПбГУ",
            logo_emoji: "🌊",
            allowed_email_domain: "@spbu.ru",
            primary_color: "#0284C7",
            primary_hover: "#0369A1",
            accent_color: "#38BDF8"
        },
        bmstu: {
            org_name: "МГТУ им. Н.Э. Баумана",
            org_short: "МГТУ",
            brand_tag: "BMSTU GIS",
            sub_title: "Инженерно-географический комплекс мониторинга успеваемости",
            logo_emoji: "⚙️",
            allowed_email_domain: "@bmstu.ru",
            primary_color: "#059669",
            primary_hover: "#047857",
            accent_color: "#10B981"
        },
        hse: {
            org_name: "Факультет географии и геоинформационных технологий НИУ ВШЭ",
            org_short: "НИУ ВШЭ",
            brand_tag: "HSE GIS",
            sub_title: "Цифровая система оценивания компетенций в области геоинформатики",
            logo_emoji: "🦅",
            allowed_email_domain: "@hse.ru",
            primary_color: "#1E3A8A",
            primary_hover: "#172554",
            accent_color: "#6366F1"
        }
    };

    function parseBrandingData() {
        try {
            const raw = document.getElementById('server-branding-data')?.textContent.trim();
            if (raw && raw !== '__SERVER_BRANDING_JSON__') {
                const parsed = JSON.parse(raw);
                currentBrandConfig = Object.assign({}, currentBrandConfig, parsed);
            }
        } catch (e) {}
        applyBrandingToDOM(currentBrandConfig);
    }
    window.addEventListener('DOMContentLoaded', parseBrandingData);

    function applyBrandingToDOM(brand) {
        if (!brand) return;
        document.documentElement.style.setProperty('--primary', brand.primary_color || '#2563EB');
        if (brand.primary_hover) document.documentElement.style.setProperty('--primary-hover', brand.primary_hover);
        if (brand.accent_color) document.documentElement.style.setProperty('--accent', brand.accent_color);

        const titleEl = document.getElementById('portal-org-title');
        if (titleEl && brand.org_name) {
            titleEl.textContent = `${brand.org_name} — ${_isStrictAdminRole() ? 'Панель администратора' : 'Панель преподавателя'}`;
        }
        const orgEl = document.getElementById('teacher-org');
        if (orgEl && brand.org_name) {
            orgEl.textContent = brand.org_name;
        }
        const emblemEl = document.querySelector('.sfedu-emblem');
        if (emblemEl && brand.logo_emoji) {
            emblemEl.textContent = brand.logo_emoji;
        }

        if (!window._geoatlasThemeListenerAdded) {
            window._geoatlasThemeListenerAdded = true;
            document.addEventListener('geoatlas:theme-change', (e) => {
                const isDark = e.detail && e.detail.theme === 'dark';
                if (typeof Chart !== 'undefined') {
                    Chart.defaults.color = isDark ? '#94A3B8' : '#475569';
                    Chart.defaults.borderColor = isDark ? '#1E293B' : '#E2E8F0';
                    // Перерисовать графики
                    if (typeof renderExecutiveCharts === 'function') {
                        renderExecutiveCharts(allResults);
                    }
                }
            });
            if (typeof Chart !== 'undefined') {
                const isDarkInit = (document.documentElement.getAttribute('data-theme') || 'light') === 'dark';
                Chart.defaults.color = isDarkInit ? '#94A3B8' : '#475569';
                Chart.defaults.borderColor = isDarkInit ? '#1E293B' : '#E2E8F0';
            }
        }
    }

    function initBrandSettingsForm() {
        const brand = currentBrandConfig;
        const setVal = (id, val) => {
            const el = document.getElementById(id);
            if (el) el.value = val || '';
        };

        setVal('brand-input-org-name', brand.org_name);
        setVal('brand-input-org-short', brand.org_short);
        setVal('brand-input-brand-tag', brand.brand_tag);
        setVal('brand-input-subtitle', brand.sub_title);
        setVal('brand-input-emoji', brand.logo_emoji || '🎓');
        setVal('brand-input-domain', brand.allowed_email_domain || '');

        setVal('brand-color-primary', brand.primary_color || '#2563EB');
        setVal('brand-hex-primary', brand.primary_color || '#2563EB');
        setVal('brand-color-accent', brand.accent_color || '#7C3AED');
        setVal('brand-hex-accent', brand.accent_color || '#7C3AED');

        updateBrandPreview();
    }

    function syncBrandColor(type, val) {
        if (!val) return;
        if (type === 'primary') {
            const c = document.getElementById('brand-color-primary');
            const h = document.getElementById('brand-hex-primary');
            if (c) c.value = val;
            if (h) h.value = val;
            currentBrandConfig.primary_color = val;
            currentBrandConfig.primary_hover = val;
            document.documentElement.style.setProperty('--primary', val);
        } else if (type === 'accent') {
            const c = document.getElementById('brand-color-accent');
            const h = document.getElementById('brand-hex-accent');
            if (c) c.value = val;
            if (h) h.value = val;
            currentBrandConfig.accent_color = val;
            document.documentElement.style.setProperty('--accent', val);
        }
        updateBrandPreview();
    }
    window.syncBrandColor = syncBrandColor;

    function applyPresetUniversity(key) {
        const preset = UNIVERSITY_PRESETS[key];
        if (!preset) return;
        currentBrandConfig = Object.assign({}, currentBrandConfig, preset);
        initBrandSettingsForm();
        applyBrandingToDOM(currentBrandConfig);
        try {
            localStorage.setItem('geoatlas_branding', JSON.stringify(currentBrandConfig));
        } catch(e) {}
        showToast(`Применен пресет: ${preset.org_short}`);
    }
    window.applyPresetUniversity = applyPresetUniversity;

    function updateBrandPreview() {
        const orgName = (document.getElementById('brand-input-org-name')?.value || 'Институт наук о Земле').trim();
        const brandTag = (document.getElementById('brand-input-brand-tag')?.value || 'GIS').trim();
        const emoji = (document.getElementById('brand-input-emoji')?.value || '🎓').trim();
        const primaryColor = document.getElementById('brand-hex-primary')?.value || '#2563EB';

        const prevOrg = document.getElementById('prev-org-name');
        if (prevOrg) prevOrg.textContent = orgName;
        const prevTag = document.getElementById('prev-brand-tag');
        if (prevTag) {
            prevTag.textContent = brandTag;
            prevTag.style.color = primaryColor;
            prevTag.style.borderColor = primaryColor;
        }
        const prevLogo = document.getElementById('prev-logo-box');
        if (prevLogo) {
            prevLogo.textContent = emoji;
            prevLogo.style.background = primaryColor;
        }
        const prevBtn = document.getElementById('prev-btn-sample');
        if (prevBtn) {
            prevBtn.style.background = primaryColor;
        }
    }
    window.updateBrandPreview = updateBrandPreview;

    async function saveBrandSettings() {
        const payload = {
            org_name: (document.getElementById('brand-input-org-name')?.value || '').trim() || currentBrandConfig.org_name,
            org_short: (document.getElementById('brand-input-org-short')?.value || '').trim() || currentBrandConfig.org_short,
            brand_tag: (document.getElementById('brand-input-brand-tag')?.value || '').trim() || currentBrandConfig.brand_tag,
            sub_title: (document.getElementById('brand-input-subtitle')?.value || '').trim() || currentBrandConfig.sub_title,
            logo_emoji: (document.getElementById('brand-input-emoji')?.value || '🎓').trim(),
            allowed_email_domain: (document.getElementById('brand-input-domain')?.value || '').trim(),
            primary_color: document.getElementById('brand-hex-primary')?.value || '#2563EB',
            primary_hover: document.getElementById('brand-hex-primary')?.value || '#1D4ED8',
            accent_color: document.getElementById('brand-hex-accent')?.value || '#7C3AED'
        };

        const btn = document.getElementById('btn-save-branding');
        if (btn) btn.disabled = true;

        try {
            const res = await fetch('/api/branding', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(payload)
            });

            if (!res.ok) throw new Error(`HTTP ${res.status}`);
            const data = await res.json();
            currentBrandConfig = data.branding || payload;
            applyBrandingToDOM(currentBrandConfig);
            try {
                localStorage.setItem('geoatlas_branding', JSON.stringify(currentBrandConfig));
            } catch(e) {}
            showToast('✅ Брендирование успешно сохранено и применено!');
        } catch (e) {
            showToast('Ошибка при сохранении брендирования', true);
        } finally {
            if (btn) btn.disabled = false;
        }
    }
    window.saveBrandSettings = saveBrandSettings;

    function resetBrandToDefault() {
        applyPresetUniversity('sfedu');
    }
    window.resetBrandToDefault = resetBrandToDefault;

    function _lcFmtTs(ts) {
        return ts ? new Date(ts * 1000).toLocaleString('ru-RU') : '—';
    }

    async function loadLegalComplianceAdmin() {
        const prBody = document.getElementById('lc-privacy-requests-body');
        const repBody = document.getElementById('lc-content-reports-body');
        const kpiRow = document.getElementById('lc-kpi-row');
        if (!prBody || !repBody) return;
        try {
            const [prRes, repRes, fbRes] = await Promise.all([
                fetch('/api/admin/privacy-requests', { credentials: 'same-origin', cache: 'no-store' }),
                fetch('/api/admin/content-reports', { credentials: 'same-origin', cache: 'no-store' }),
                fetch('/api/admin/technical-feedback', { credentials: 'same-origin', cache: 'no-store' }),
            ]);
            if (!prRes.ok || !repRes.ok) throw new Error(`HTTP ${prRes.status}/${repRes.status}`);
            const prList = (await prRes.json()).requests || [];
            const repList = (await repRes.json()).reports || [];
            const fbData = fbRes.ok ? await fbRes.json() : { items: [], counts: {} };
            const fbNewCount = Number((fbData.counts && fbData.counts.new) || 0);

            if (kpiRow) {
                const openPr = prList.filter(r => r.status === 'open' || r.status === 'in_review').length;
                const overduePr = prList.filter(r => r.is_overdue).length;
                const openRep = repList.filter(r => r.status === 'open').length;
                kpiRow.replaceChildren();
                [
                    { label: `Открытых обращений ПДн: ${openPr}`, bg: 'rgba(37,99,235,0.12)' },
                    { label: `Просрочено по 152-ФЗ: ${overduePr}`, bg: overduePr > 0 ? 'rgba(220,38,38,0.18)' : 'rgba(5,150,105,0.12)' },
                    { label: `Открытых жалоб 149-ФЗ: ${openRep}`, bg: openRep > 0 ? 'rgba(217,119,6,0.18)' : 'rgba(5,150,105,0.12)' },
                    { label: `Новых тех. обращений: ${fbNewCount}`, bg: fbNewCount > 0 ? 'rgba(37,99,235,0.18)' : 'rgba(5,150,105,0.12)' },
                ].forEach(b => {
                    const chip = document.createElement('span');
                    chip.style.cssText = `padding:6px 12px;border-radius:999px;font-size:12px;font-weight:700;background:${b.bg};`;
                    chip.textContent = b.label;
                    kpiRow.appendChild(chip);
                });
            }

            prBody.replaceChildren();
            if (!prList.length) {
                const tr = document.createElement('tr');
                const td = document.createElement('td');
                td.colSpan = 6;
                td.textContent = 'Обращений субъектов ПДн пока нет.';
                tr.appendChild(td);
                prBody.appendChild(tr);
            } else {
                prList.forEach(r => {
                    const tr = document.createElement('tr');
                    tr.dataset.requestId = r.id;

                    const tdId = document.createElement('td');
                    tdId.textContent = r.id;

                    const tdUser = document.createElement('td');
                    tdUser.textContent = `${r.full_name || '—'} (${r.email || '—'})`;

                    const tdType = document.createElement('td');
                    const noteTxt = (r.payload && (r.payload.note || r.payload.reason)) || '';
                    tdType.textContent = noteTxt ? `${r.request_type}: ${noteTxt}` : r.request_type;

                    const tdDue = document.createElement('td');
                    const badge = r.is_overdue ? '⚠️ ПРОСРОЧЕНО' : (r.is_due_soon ? '⏳ Скоро срок' : 'В сроке');
                    tdDue.textContent = `${_lcFmtTs(r.due_at)} · ${r.deadline_basis || ''} (${badge})`;
                    if (r.is_overdue) tdDue.style.color = '#DC2626';

                    const tdStatus = document.createElement('td');
                    tdStatus.textContent = r.status;

                    const tdAction = document.createElement('td');
                    const wrap = document.createElement('div');
                    wrap.style.cssText = 'display:flex;gap:6px;flex-wrap:wrap;align-items:center;';
                    const sel = document.createElement('select');
                    sel.className = 'form-control';
                    sel.style.cssText = 'width:auto;min-width:120px;';
                    sel.dataset.role = 'pr-status';
                    [
                        ['in_review', 'На проверке'],
                        ['resolved', 'Выполнено'],
                        ['rejected', 'Отклонено'],
                    ].forEach(([val, lbl]) => {
                        const opt = document.createElement('option');
                        opt.value = val;
                        opt.textContent = lbl;
                        if (r.status === val) opt.selected = true;
                        sel.appendChild(opt);
                    });
                    const inp = document.createElement('input');
                    inp.type = 'text';
                    inp.className = 'form-control';
                    inp.style.cssText = 'min-width:140px;max-width:210px;';
                    inp.placeholder = 'Комментарий решения';
                    inp.value = r.resolution_note || '';
                    inp.dataset.role = 'pr-note';
                    const btn = document.createElement('button');
                    btn.type = 'button';
                    btn.className = 'btn btn-primary';
                    btn.textContent = 'Сохранить';
                    btn.onclick = () => resolvePrivacyRequestRow(r.id, sel.value, inp.value);
                    wrap.append(sel, inp, btn);
                    tdAction.appendChild(wrap);

                    tr.append(tdId, tdUser, tdType, tdDue, tdStatus, tdAction);
                    prBody.appendChild(tr);
                });
            }

            repBody.replaceChildren();
            if (!repList.length) {
                const tr = document.createElement('tr');
                const td = document.createElement('td');
                td.colSpan = 6;
                td.textContent = 'Жалоб на материалы пока нет.';
                tr.appendChild(td);
                repBody.appendChild(tr);
            } else {
                repList.forEach(rep => {
                    const tr = document.createElement('tr');
                    tr.dataset.reportId = rep.id;

                    const tdId = document.createElement('td');
                    tdId.textContent = rep.id;

                    const tdWho = document.createElement('td');
                    tdWho.textContent = rep.reporter_email || '—';

                    const tdTarget = document.createElement('td');
                    tdTarget.textContent = `${rep.target_type}:${rep.target_id}`;

                    const tdReason = document.createElement('td');
                    tdReason.textContent = rep.details ? `${rep.reason} — ${rep.details}` : rep.reason;

                    const tdStatus = document.createElement('td');
                    tdStatus.textContent = rep.status;

                    const tdAct = document.createElement('td');
                    const wrap = document.createElement('div');
                    wrap.style.cssText = 'display:flex;gap:6px;flex-wrap:wrap;align-items:center;';
                    const inp = document.createElement('input');
                    inp.type = 'text';
                    inp.className = 'form-control';
                    inp.style.cssText = 'min-width:130px;max-width:190px;';
                    inp.placeholder = 'Решение администратора';
                    inp.value = rep.admin_note || '';
                    inp.dataset.role = 'rep-note';

                    const mkBtn = (label, action, cls) => {
                        const b = document.createElement('button');
                        b.type = 'button';
                        b.className = cls;
                        b.textContent = label;
                        b.dataset.action = action;
                        b.onclick = () => resolveContentReportRow(rep.id, action, inp.value);
                        return b;
                    };
                    wrap.append(
                        inp,
                        mkBtn('Ограничить', 'restrict', 'btn btn-danger'),
                        mkBtn('Снять', 'unrestrict', 'btn btn-secondary'),
                        mkBtn('Отклонить', 'dismiss', 'btn btn-secondary')
                    );
                    tdAct.appendChild(wrap);

                    tr.append(tdId, tdWho, tdTarget, tdReason, tdStatus, tdAct);
                    repBody.appendChild(tr);
                });
            }
            _renderTechnicalFeedbackRows(fbData.items || []);
        } catch (err) {
            showToast(`Ошибка загрузки ПДн/жалоб: ${err.message}`);
        }
    }
    window.loadLegalComplianceAdmin = loadLegalComplianceAdmin;

    const _FB_STATUS_LABELS = {
        new: 'Новое',
        in_review: 'В работе',
        resolved: 'Решено',
        closed: 'Закрыто',
    };

    function _renderTechnicalFeedbackRows(items) {
        const fbBody = document.getElementById('lc-tech-feedback-body');
        if (!fbBody) return;
        fbBody.replaceChildren();
        if (!items.length) {
            const tr = document.createElement('tr');
            const td = document.createElement('td');
            td.colSpan = 5;
            td.textContent = 'Технических обращений по выбранным фильтрам нет.';
            tr.appendChild(td);
            fbBody.appendChild(tr);
            return;
        }
        items.forEach(item => {
            const tr = document.createElement('tr');
            tr.dataset.feedbackId = item.id;

            const tdId = document.createElement('td');
            const codeEl = document.createElement('code');
            codeEl.textContent = item.id;
            const dateEl = document.createElement('div');
            dateEl.style.cssText = 'font-size:11px;color:var(--text-light);margin-top:3px;';
            dateEl.textContent = _lcFmtTs(item.created_at);
            tdId.append(codeEl, dateEl);

            const tdMeta = document.createElement('td');
            const catEl = document.createElement('strong');
            catEl.textContent = item.category_label || item.category;
            const ctxParts = [
                item.module ? `модуль: ${item.module}` : '',
                item.region ? `регион: ${item.region}` : '',
                item.app_version ? `v${item.app_version}` : '',
            ].filter(Boolean);
            const ctxEl = document.createElement('div');
            ctxEl.style.cssText = 'font-size:11.5px;color:var(--text-light);margin-top:3px;';
            ctxEl.textContent = ctxParts.join(' · ') || 'контекст не указан';
            tdMeta.append(catEl, ctxEl);

            const tdMsg = document.createElement('td');
            const sumEl = document.createElement('div');
            sumEl.style.fontWeight = '600';
            sumEl.textContent = item.summary || '—';
            tdMsg.appendChild(sumEl);
            if (item.details) {
                const detEl = document.createElement('div');
                detEl.style.cssText = 'font-size:12px;color:var(--text-muted);margin-top:3px;white-space:pre-wrap;';
                detEl.textContent = item.details;
                tdMsg.appendChild(detEl);
            }
            if (item.reporter_email) {
                const whoEl = document.createElement('div');
                whoEl.style.cssText = 'font-size:11px;color:var(--text-light);margin-top:3px;';
                whoEl.textContent = `Автор: ${item.reporter_name ? item.reporter_name + ' · ' : ''}${item.reporter_email}`;
                tdMsg.appendChild(whoEl);
            }

            const tdStatus = document.createElement('td');
            const stEl = document.createElement('div');
            stEl.style.fontWeight = '700';
            stEl.textContent = `${_FB_STATUS_LABELS[item.status] || item.status} (${item.status})`;
            tdStatus.appendChild(stEl);
            const hist = Array.isArray(item.history) ? item.history : [];
            if (hist.length) {
                const det = document.createElement('details');
                det.style.cssText = 'margin-top:4px;font-size:11.5px;';
                const sum = document.createElement('summary');
                sum.textContent = `История (${hist.length})`;
                sum.style.cursor = 'pointer';
                const ul = document.createElement('ul');
                ul.style.cssText = 'margin:4px 0 0;padding-left:16px;';
                hist.forEach(h => {
                    const li = document.createElement('li');
                    const transition = h.from_status ? `${h.from_status} → ${h.to_status}` : (h.to_status || 'new');
                    li.textContent = `${_lcFmtTs(h.ts)} · ${transition}${h.note ? ` — ${h.note}` : ''}`;
                    ul.appendChild(li);
                });
                det.append(sum, ul);
                tdStatus.appendChild(det);
            }

            const tdAct = document.createElement('td');
            const wrap = document.createElement('div');
            wrap.style.cssText = 'display:flex;gap:6px;flex-wrap:wrap;align-items:center;';
            const sel = document.createElement('select');
            sel.className = 'form-control';
            sel.style.cssText = 'width:auto;min-width:125px;';
            sel.dataset.role = 'fb-status';
            sel.setAttribute('aria-label', `Статус обращения ${item.id}`);
            Object.entries(_FB_STATUS_LABELS).forEach(([val, lbl]) => {
                const opt = document.createElement('option');
                opt.value = val;
                opt.textContent = lbl;
                if (item.status === val) opt.selected = true;
                sel.appendChild(opt);
            });
            const inp = document.createElement('input');
            inp.type = 'text';
            inp.className = 'form-control';
            inp.style.cssText = 'min-width:140px;max-width:210px;';
            inp.placeholder = 'Комментарий обработки';
            inp.value = item.admin_note || '';
            inp.dataset.role = 'fb-note';
            inp.setAttribute('aria-label', `Комментарий к обращению ${item.id}`);
            const btn = document.createElement('button');
            btn.type = 'button';
            btn.className = 'btn btn-primary';
            btn.textContent = 'Сохранить';
            btn.onclick = () => updateTechnicalFeedbackRow(item.id, sel.value, inp.value);
            wrap.append(sel, inp, btn);
            tdAct.appendChild(wrap);

            tr.append(tdId, tdMeta, tdMsg, tdStatus, tdAct);
            fbBody.appendChild(tr);
        });
    }

    async function loadTechnicalFeedbackAdmin() {
        const statusVal = document.getElementById('lc-fb-status-filter')?.value || '';
        const catVal = document.getElementById('lc-fb-category-filter')?.value || '';
        const qs = new URLSearchParams();
        if (statusVal) qs.set('status', statusVal);
        if (catVal) qs.set('category', catVal);
        try {
            const res = await fetch(`/api/admin/technical-feedback${qs.toString() ? '?' + qs.toString() : ''}`, {
                credentials: 'same-origin',
                cache: 'no-store',
            });
            if (!res.ok) throw new Error(`HTTP ${res.status}`);
            const data = await res.json();
            _renderTechnicalFeedbackRows(data.items || []);
        } catch (err) {
            showToast(`Ошибка загрузки тех. обращений: ${err.message}`);
        }
    }
    window.loadTechnicalFeedbackAdmin = loadTechnicalFeedbackAdmin;

    async function updateTechnicalFeedbackRow(feedbackId, status, note) {
        try {
            const res = await fetch(`/api/admin/technical-feedback/${encodeURIComponent(feedbackId)}`, {
                method: 'PATCH',
                credentials: 'same-origin',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ status, admin_note: note || '' }),
            });
            const data = await res.json().catch(() => ({}));
            if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
            showToast(`Обращение ${feedbackId} обновлено (${status})`);
            await loadLegalComplianceAdmin();
        } catch (err) {
            showToast(`Ошибка обновления ${feedbackId}: ${err.message}`);
        }
    }
    window.updateTechnicalFeedbackRow = updateTechnicalFeedbackRow;

    async function resolvePrivacyRequestRow(reqId, status, note) {
        try {
            const res = await fetch(`/api/admin/privacy-requests/${encodeURIComponent(reqId)}`, {
                method: 'PATCH',
                credentials: 'same-origin',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ status, resolution_note: note || '' }),
            });
            const data = await res.json().catch(() => ({}));
            if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
            showToast(`Обращение ${reqId} обновлено (${status})`);
            await loadLegalComplianceAdmin();
        } catch (err) {
            showToast(`Ошибка обновления ${reqId}: ${err.message}`);
        }
    }
    window.resolvePrivacyRequestRow = resolvePrivacyRequestRow;

    async function resolveContentReportRow(reportId, action, note) {
        try {
            const res = await fetch(`/api/admin/content-reports/${encodeURIComponent(reportId)}`, {
                method: 'PATCH',
                credentials: 'same-origin',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ action, admin_note: note || '' }),
            });
            const data = await res.json().catch(() => ({}));
            if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
            showToast(`Жалоба ${reportId}: ${action}`);
            await loadLegalComplianceAdmin();
        } catch (err) {
            showToast(`Ошибка обработки ${reportId}: ${err.message}`);
        }
    }
    window.resolveContentReportRow = resolveContentReportRow;
