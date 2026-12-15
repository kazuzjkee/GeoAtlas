(() => {
    'use strict';
    const $ = id => document.getElementById(id);
    const body = $('pw-body');
    const navigation = [...$('pw-sections').querySelectorAll('a')];
    const roles = { student:'Студент', teacher:'Преподаватель', admin:'Администратор', dean:'Деканат' };
    const regions = { rostov:'Ростовская область', krasnodar:'Краснодарский край', both:'Оба региона' };
    const modules = { laboratory:'Лаборатория', studio:'Map Studio', atlases:'Учебный атлас', hydrology:'Гидрология' };
    const date = ts => ts ? new Date(ts * 1000).toLocaleDateString('ru-RU') : 'Дата неизвестна';
    const percent = (n, count) => count ? Math.round(n * 100 / count) + '%' : '—';
    const region = key => regions[key] || key || 'Регион не указан';
    let data, selected;

    function el(tag, label, cls) {
        const node = document.createElement(tag);
        if (label != null) node.textContent = label;
        if (cls) node.className = cls;
        return node;
    }
    function link(label, url, cls) {
        const a = el('a', label, cls);
        a.href = url;
        return a;
    }
    function actions(...items) {
        const bar = el('div', null, 'pw-actions');
        items.forEach(([label, url], i) => bar.append(link(label, url, i ? 'ga-btn' : 'ga-btn ga-btn-primary')));
        return bar;
    }
    function section(parent, title, more) {
        const group = el('section', null, 'pw-section');
        const head = el('div', null, 'pw-heading');
        head.append(el('h3', title));
        if (more) head.append(link(...more));
        group.append(head);
        parent.append(group);
        return group;
    }
    function row(box, title, detail, url, value) {
        const item = url ? link('', url, 'pw-row') : el('div', null, 'pw-row');
        const info = el('span');
        info.append(el('strong', title));
        if (detail) info.append(el('small', detail));
        item.append(info);
        if (value != null || url) item.append(el('b', value ?? '→'));
        box.append(item);
    }
    function metrics(parent, entries) {
        const grid = el('dl', null, 'pw-metrics');
        for (const [label, value] of entries) {
            const item = el('div');
            item.append(el('dt', label), el('dd', value));
            grid.append(item);
        }
        parent.append(grid);
    }
    function split() {
        const grid = el('div', null, 'pw-columns');
        const left = el('div'), right = el('div');
        grid.append(left, right);
        body.append(grid);
        return [left, right];
    }
    function activity(parent) {
        const box = section(parent, 'Точность ответов', selected === 'overview' ? ['Статистика', '#statistics'] : null);
        const days = data.practice.daily;
        if (!days.length) {
            box.append(el('p', 'Ответьте на первое задание в практикуме. Здесь появится график точности по дням.'));
            box.append(actions(['Начать практикум','/practicum']));
            return;
        }
        const chart = el('div', null, 'pw-chart');
        const scale = el('div', null, 'pw-axis');
        ['100%', '50%', '0%'].forEach(label => scale.append(el('span', label)));
        const plot = el('div', null, 'pw-plot');
        const detail = el('p', '', 'pw-detail');
        days.forEach(({day, answers, correct}) => {
            const hit = el('button');
            hit.type = 'button';
            const value = percent(correct, answers);
            const label = day.split('-').reverse().join('.') + ' · ' + correct + ' из ' + answers + ' верно (' + value + ')';
            hit.setAttribute('aria-label', label);
            const bar = el('span');
            bar.style.height = value;
            hit.append(bar);
            const show = () => {
                detail.textContent = label;
                plot.querySelector('[aria-pressed=true]')?.setAttribute('aria-pressed', 'false');
                hit.setAttribute('aria-pressed', 'true');
            };
            for (const name of ['focus','pointerenter','click']) hit.addEventListener(name, show);
            show();
            plot.append(hit);
        });
        chart.append(scale, plot);
        const bounds = el('div', null, 'pw-dates');
        const short = d => d.day.split('-').reverse().slice(0,2).join('.');
        bounds.append(el('span',short(days[0])));
        if (days.length > 1) bounds.append(el('span', short(days.at(-1))));
        box.append(chart, bounds, detail, el('small', 'Последние 30 дней с ответами, по UTC. Выберите столбец для просмотра даты.'));
    }
    function award(parent, a, compact) {
        const item = el('article', null, 'pw-award' + (a.earned_at ? ' earned' : ''));
        const badge = el('span', a.icon, 'pw-symbol');
        badge.setAttribute('aria-hidden', 'true');
        const info = el('div');
        info.append(el('h4', a.title));
        if (!compact) {
            info.append(el('small', a.description), el('p', a.rule));
            const progress = el('progress');
            progress.max = a.target;
            progress.value = a.progress;
            progress.setAttribute('aria-label', a.title);
            info.append(progress);
        }
        const state = a.earned_at ? 'Получено ' + date(a.earned_at) : a.progress ? 'В процессе' : 'Заблокировано';
        info.append(el('small', state + (compact ? '' : ' · ' + a.progress + ' из ' + a.target)));
        item.append(badge, info);
        parent.append(item);
    }
    function awards() {
        const count = data.achievements.filter(a => a.earned_at).length;
        body.append(el('p', 'Получено ' + count + ' из ' + data.achievements.length + '. Прогресс рассчитывается по истории аккаунта.'));
        const filters = el('div', null, 'pw-actions');
        const list = el('div', null, 'pw-awards');
        const rules = [
            ['Все', () => true], ['Полученные', a => a.earned_at],
            ['В процессе', a => !a.earned_at && a.progress], ['Заблокированные', a => !a.earned_at && !a.progress],
        ];
        for (const [name, match] of rules) {
            const btn = el('button', name, 'ga-btn');
            btn.type = 'button';
            btn.onclick = () => {
                for (const button of filters.children) button.setAttribute('aria-pressed', String(button === btn));
                list.replaceChildren();
                data.achievements.filter(match).forEach(a => award(list, a, false));
                if (!list.childElementCount) list.append(el('p', 'В этой категории пока нет достижений.'));
            };
            filters.append(btn);
        }
        body.append(filters, list);
        filters.firstChild.click();
        try {
            if (localStorage.getItem('geoatlas_achievements')) {
                body.append(el('p', 'На этом устройстве есть старые локальные отметки без привязки к аккаунту. Они сохранены в браузере и не засчитаны как подтверждённые награды.'));
            }
        } catch (_) { /* Storage is optional. */ }
    }
    const projectUrl = p => '/' + p.module + '?' + (p.module === 'atlases' ? 'atlas' : 'project') + '=' + encodeURIComponent(p.id);
    function projects() {
        const input = el('input', null, 'ga-input');
        input.type = 'search';
        input.name = 'project-query';
        input.autocomplete = 'off';
        input.placeholder = 'Название, инструмент или регион';
        input.setAttribute('aria-label', 'Поиск по проектам');
        const list = el('div');
        const show = () => {
            const query = input.value.trim().toLocaleLowerCase('ru');
            list.replaceChildren();
            for (const p of data.projects) {
                const meta = modules[p.module] + ' · ' + region(p.region);
                if ((p.title + ' ' + meta).toLocaleLowerCase('ru').includes(query)) {
                    row(list, p.title, meta + ' · ' + date(p.updated_at), projectUrl(p), 'Открыть →');
                }
            }
            if (!list.childElementCount) list.append(el('p', query ? 'Совпадений нет. Измените запрос.' :
                'Сохраните исследование в лаборатории или карту в конструкторе. Они появятся здесь.'));
        };
        input.addEventListener('input', show);
        if (data.projects.length) body.append(input);
        body.append(list, actions(['Лаборатория','/laboratory'], ['Создать карту','/studio'], ['Учебные атласы','/atlases']));
        show();
    }
    function duelLabel(match) {
        return (match.mode === 'center' ? 'Райцентры' : 'Пазл') + ' · ' + region(match.region);
    }
    function duels() {
        const d = data.duels;
        metrics(body, [['Матчи', d.total], ['Победы', d.wins], ['Поражения', d.losses], ['Ничьи', d.draws]]);
        body.append(actions(['Дуэль на Дону','/map/rostov?workspace=duel'], ['Дуэль на Кубани','/map/krasnodar?workspace=duel'], ['Практикум','/practicum']));
        const box = section(body, 'История матчей');
        box.append(el('p', 'В дуэлях рейтинг не рассчитывается. Счёт указан в порядке «вы — соперник». Сохранившиеся матчи до версии 4.1.2 могут составлять неполную историю.'));
        if (!d.total) box.append(el('p', 'Пока нет завершённых матчей. Выберите регион и пригласите соперника.'));
        for (const match of d.history) {
            row(box, duelLabel(match), date(match.finished_at) + ' · ' + ({win:'Победа',loss:'Поражение',draw:'Ничья'})[match.outcome],
                null, match.score + ' : ' + match.opponent_score);
        }
    }

    function statistics() {
        const {practice:p, tests, education} = data;
        metrics(body, [['Разных заданий',p.tasks], ['Ответов',p.answers], ['Верно',p.correct], ['Точность',percent(p.correct,p.answers)]]);
        const [left, right] = split();
        activity(left);
        const area = section(right, 'Практикум по регионам');
        for (const [id, r] of Object.entries(p.regions)) row(area, region(id), r.correct + ' из ' + r.answers + ' верно', null, percent(r.correct,r.answers));
        area.append(el('p', 'Считаем проверенные ответы и отдельные задания. Завершение целого практикума не фиксируется.'));
        const training = section(left,'Тестирования на карте');
        training.append(el('p', 'Всего — ' + tests.total + '. Лучший результат — ' + (tests.best == null ? 'нет данных' : tests.best + '%') + '. Тренировки оценивает браузер, они не дают наград.'));
        for (const test of tests.recent) row(training, test.quiz_type || 'Тестирование',
            region(test.region) + ' · ' + date(test.created_at) + (test.verification_status === 'verified_exam' ? ' · Проверено' : ' · Не проверено'),
            null, test.accuracy == null ? '—' : test.accuracy + '%');
        const weak = section(right, 'Что повторить');
        if (!p.weak.length) weak.append(el('p', 'Затруднений пока не зафиксировано.'));
        for (const w of p.weak) row(weak, w.name, 'Ошибок — ' + w.errors, w.term ? '/dictionary/' + encodeURIComponent(w.term) : '/practicum');
        row(weak, 'Карточки словаря', 'Просмотрено — ' + p.terms.viewed_count + ' · К повторению — ' + p.terms.due_count, '/dictionary?mode=flashcards');
        if (p.weak.length) row(weak, 'Карта ошибок', 'Открыть на региональной карте', '/map/rostov?workspace=mistakes');
        row(right, 'Проверено заданий', null, '#education', education.completed);
        for (const [key,label] of Object.entries(modules)) {
            const count = data.projects.filter(p => p.module === key).length;
            if (count) row(right, label, 'Сохранённые работы', '#projects', count);
        }
    }
    function overview() {
        const {practice:p, projects, achievements, duels, education} = data;
        const earned = achievements.filter(a => a.earned_at).sort((a,b) => b.earned_at - a.earned_at);
        metrics(body, [['Ответы', p.answers], ['Точность', percent(p.correct, p.answers)], ['Мои проекты',projects.length], ['Награды',earned.length + ' / ' + achievements.length]]);
        const [left, right] = split();
        activity(left);
        const resume = section(right, 'Продолжить работу');
        if (projects.length) row(resume,projects[0].title,modules[projects[0].module],projectUrl(projects[0]));
        row(resume, 'Задания и группы', 'Учебный кабинет','/education');
        row(resume, 'Повторить термины', 'По расписанию — ' + p.terms.due_count,'/dictionary?mode=flashcards');
        const feed = section(left, 'Последние действия');
        const events = [
            ...projects.slice(0,5).map(r => [r.updated_at, r.title, modules[r.module], projectUrl(r)]),
            ...p.recent.map(r => [r.created_at, r.target_object_name || region(r.region), r.is_correct ? 'Практикум · Верно' : 'Практикум · Ошибка', '/practicum']),
            ...duels.history.slice(0,5).map(r => [r.finished_at, duelLabel(r), 'Дуэль', '#duels']),
            ...education.reviews.map(r => [r.created_at, r.title, 'Проверено преподавателем','#education']),
            ...data.tests.recent.map(r => [r.created_at, r.quiz_type, 'Тестирование','#statistics']),
        ];
        for (const [ts,title,detail,url] of events.sort((a,b) => b[0]-a[0]).slice(0,5)) row(feed,title,detail + ' · ' + date(ts),url);
        if (!events.length) feed.append(el('p', 'Начните с региональной карты или сохраните исследование, чтобы вернуться к нему позже.'));
        feed.append(actions(['Карты','/#regions-section'],['Лаборатория','/laboratory'], ['Конструктор карт','/studio']));
        const medals = section(right,'Достижения',['Все награды','#achievements']);
        if (!earned.length) medals.append(el('p', 'Ближайшая цель в практикуме'));
        for (const a of earned.length ? earned.slice(0,3) : achievements.slice(0,1)) award(medals,a,Boolean(earned.length));
        if (p.answers || earned.length) medals.append(link('Перейти к практикуму →','/practicum'));
    }
    async function get(url) {
        const response = await fetch(url, {cache:'no-store', credentials:'same-origin'});
        if (response.status === 401) location.replace('/login?next=/profile');
        if (!response.ok) throw new Error('Request failed');
        return response.json();
    }
    async function learning() {
        body.append(actions(['Учебный кабинет','/education'],['Практические работы','/help#works'],['Атласы','/atlases']));
        const [left,right] = split();
        const busy = el('p', 'Загружаем учебные материалы…');
        left.append(busy);
        const [groups, tasks, alerts] = await Promise.all(['groups','assignments','notifications'].map(
            path => get('/api/education/' + path).catch(() => null)));
        busy.remove();
        const student = data.account.role === 'student';
        const scope = student ? 'student' : 'teacher';
        const assignments = section(left, student ? 'Текущие задания' : 'Мои задания', ['Все задания','/education#edu-' + scope + '-assignments']);
        const statuses = {in_progress:'В работе',revision:'На доработке',overdue:'Срок прошёл',submitted:'На проверке',
            published:'Опубликовано',draft:'Черновик',not_started:'Не начато'};
        const pending = tasks?.assignments.filter(a => !['archived','reviewed'].includes(a.student_status || a.status)) || [];
        if (!pending.length) assignments.append(el('p', tasks ? 'Текущих заданий нет. Откройте банк практических работ для самостоятельной подготовки.' : 'Задания временно недоступны.'));
        for (const a of pending.slice(0,6)) row(assignments, a.specification.title, statuses[a.student_status || a.status], '/education#edu-' + scope + '-assignments');
        const communities = section(right, 'Мои группы');
        for (const g of groups?.groups || []) row(communities,g.name, g.discipline, '/education#edu-' + scope + '-groups');
        if (!groups?.groups.length) communities.append(el('p', !groups ? 'Группы временно недоступны.' :
            student ? 'Запросите у преподавателя код и введите его в учебном кабинете.' : 'Создайте первую группу в учебном кабинете.'));
        if (student || data.education.reviews.length) {
            const results = section(left,'Проверенные задания', ['Результаты','/education#edu-results-history']);
            if (!data.education.reviews.length) results.append(el('p','Результаты появятся после проверки работы преподавателем.'));
            for (const r of data.education.reviews) row(results,r.title,date(r.created_at), null,r.score ?? 'Проверено');
        }
        const notices = section(right,'Уведомления',['Открыть','/education#notifications']);
        if (!alerts?.items.length) notices.append(el('p',alerts ? 'Уведомлений пока нет.' : 'Не удалось получить уведомления.'));
        for (const r of alerts?.items.slice(0,5) || []) row(notices,r.message,date(r.created_at),'/education#notifications');
    }
    function settings() {
        row(body, 'Профиль и конфиденциальность', 'Имя, группа, уведомления, согласия и персональные данные','/account/privacy');
        row(body, 'Безопасность', 'Проверить активные сеансы и завершить другие подключения','/account/privacy');
        row(body, 'Восстановление пароля', 'Восстановить доступ по электронной почте','/forgot-password');
        const exit = el('button','Выйти из аккаунта','ga-btn ga-btn-danger');
        exit.type = 'button';
        exit.onclick = () => window.logoutStudent();
        body.append(exit);
    }
    const views = {overview, achievements:awards, statistics, duels, projects, education:learning, settings};
    function render() {
        const next = navigation.find(a => a.hash === location.hash) || navigation[0];
        selected = next.hash.slice(1);
        for (const item of navigation) {
            if (item === next) item.setAttribute('aria-current', 'page');
            else item.removeAttribute('aria-current');
        }
        $('pw-heading').textContent = next.textContent;
        document.title = next.textContent + ' · Личный кабинет — GeoAtlas';
        body.replaceChildren();
        views[selected]();
    }
    get('/api/profile').then(payload => {
        data = payload;
        const a = data.account;
        const name = a.full_name.trim() || 'Пользователь';
        $('pw-user').textContent = name;
        $('pw-initials').textContent = name.split(/\s+/).slice(0,2).map(s => s[0]).join('').toUpperCase();
        $('pw-role').textContent = [roles[a.role], a.grp, a.university_verified && 'ЮФУ'].filter(Boolean).join(' · ');
        $('pw-meta').textContent = a.created_at ? 'В GeoAtlas с ' + date(a.created_at) : '';
        render();
        window.addEventListener('hashchange', () => {
            render();
            window.scrollTo(0,0);
            $('pw-heading').focus({preventScroll:true});
        });
        window.addEventListener('pageshow', event => { if (event.persisted) location.reload(); });
    }).catch(() => {
        body.replaceChildren(el('p','Личный кабинет временно недоступен.'),link('Загрузить ещё раз','/profile'));
    });
})();
