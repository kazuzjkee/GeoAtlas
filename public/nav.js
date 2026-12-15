(function () {
    'use strict';

    const openedMaps = new Set();
    window.GeoAtlasTelemetry = {
        send(eventType, target) {
            fetch('/api/telemetry/event', { method: 'POST', credentials: 'same-origin',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ event_type: eventType, target: String(target || '').slice(0, 120) }),
                keepalive: true }).catch(() => {});
        },
        open(target) {
            if (!target || openedMaps.has(target)) return;
            openedMaps.add(target);
            this.send('map_open', target);
        },
        toggle(target) { this.send('layer_toggle', target); },
    };

    function ensureA11yScript() {
        if (window.GeoAtlasA11y) return;
        if (document.querySelector('script[src*="/public/a11y.js"]')) return;
        const script = document.createElement('script');
        script.src = '/public/a11y.js';
        script.defer = true;
        (document.head || document.documentElement).appendChild(script);
    }

    ensureA11yScript();

    function renderSharedHeader() {
        const header = document.querySelector('header.top-navbar[data-geoatlas-nav]');
        if (!header) return;
        const path = location.pathname;
        const active = path === '/' ? 'home' : path.startsWith('/dictionary') ? 'dictionary'
            : path.startsWith('/analytics') ? 'analytics' : path.startsWith('/timeline') ? 'analytics' : path.startsWith('/maps3d') ? 'maps3d'
            : path.startsWith('/laboratory') ? 'laboratory' : path.startsWith('/studio') ? 'studio' : path.startsWith('/remote-sensing') ? 'remote-sensing' : path.startsWith('/hydrology') ? 'laboratory' : path.startsWith('/atlases') ? 'atlases' : path.startsWith('/education') ? 'education'
            : path === '/help' ? 'help' : path.startsWith('/methodology') ? 'methodology' : path.startsWith('/legal') ? 'legal'
            : path.startsWith('/account/privacy') ? 'privacy-cabinet'
            : path.startsWith('/practicum') ? 'practicum' : path.startsWith('/admin') ? 'admin' : '';
        const link = (href, key, label, cls = 'nav-flat-link', extra = '') => {
            const roleAttr = cls.includes('nav-more-item') && !extra.includes('role=') ? ' role="menuitem"' : '';
            return `<a href="${href}" class="${cls}${active === key ? ' active' : ''}"${active === key ? ' aria-current="page"' : ''}${roleAttr}${extra}>${label}</a>`;
        };
        const primary = [
            ['/','home','Главная'], ['/#regions-section','maps','Карты'],
            ['/analytics','analytics','Аналитика'], ['/laboratory','laboratory','Лаборатория'],
            ['/education','education','Обучение'],
        ];
        const groups = [
            ['Картография', [
                ['/maps3d','maps3d','Рельеф и топография'],
                ['/studio','studio','Конструктор карт'],
            ]],
            ['Исследования', [
                ['/remote-sensing','remote-sensing','Спутниковые исследования'],
                ['/analytics?tab=compare','compare','Сравнение территорий'],
                ['/analytics?tab=timeline','timeline','Динамика по годам'],
            ]],
            ['Образование', [
                ['/atlases','atlases','Учебные атласы'],
                ['/practicum','practicum','Практикум на карте'],
                ['/dictionary','dictionary','Географический словарь'],
            ]],
            ['Справочные материалы', [
                ['/help','help','Справочный центр'],
                ['/methodology','methodology','Источники и методология'],
                ['/account/privacy','privacy-cabinet','Конфиденциальность'],
            ]],
        ];
        const moreActive = groups.some(([, items]) => items.some(([, key]) => active === key));
        function primaryLinks(mobile) {
            return primary.map(([href, key, label]) => link(href, key, label,
                (mobile ? 'nav-drawer-link' : 'nav-flat-link') + ' nav-main-' + key)).join('');
        }
        function workspaceMenu(mobile) {
            return groups.map(([title,items]) => {
                const links = items.map(([href,key,label]) =>
                    link(href, key, label, mobile ? 'nav-drawer-link' : 'nav-more-item')).join('');
                if (mobile) return '<div class="nav-drawer-section-title">' + title + '</div><div class="nav-drawer-grid">' + links + '</div>';
                return '<div class="nav-tool-group" role="group" aria-label="' + title + '"><div class="nav-more-group-title" role="presentation">' + title + '</div>' + links + '</div>';
            }).join('');
        }
        const icon = path => '<svg aria-hidden="true" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="' + path + '"/></svg>';
        const profileIcon = icon('M4 21a8 7 0 0 1 16 0M16 7a4 4 0 1 1-8 0 4 4 0 1 1 8 0');
        const staffIcon = icon('M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z');
        header.innerHTML = `
            <div class="nav-inner">
                <div class="brand-block">
                    <a href="https://sfedu.ru/" target="_blank" rel="noopener noreferrer" class="brand-logo-wrap" aria-label="Официальный сайт ЮФУ">
                        <img src="/public/images/logo-sfedu-on-dark.png" alt="Логотип ЮФУ" class="logo-light-theme">
                        <img src="/public/images/logo-sfedu-on-light.png" alt="Логотип ЮФУ" class="logo-dark-theme">
                    </a>
                    <a href="/" class="brand-text-link"><span class="brand-title">GeoAtlas</span><span class="brand-subtitle">ИНоЗ ЮФУ</span></a>
                </div>
                <nav class="nav-center-block" aria-label="Основная навигация">
                    ${primaryLinks(false)}
                    <div class="nav-more-wrap"><button type="button" id="ga-more-btn" class="nav-flat-link${moreActive ? ' active' : ''}" aria-expanded="false" aria-haspopup="true" aria-controls="ga-more-menu" onclick="toggleNavMore(event)">Все инструменты ${icon('M6 9l6 6 6-6')}</button>
                        <div id="ga-more-menu" class="nav-more-menu" role="menu" aria-label="Все инструменты" aria-hidden="true">
                            ${workspaceMenu(false)}
                            <button type="button" class="nav-more-item nav-more-action" role="menuitem" data-ga-feedback-trigger="nav">Сообщить о проблеме</button>
                        </div></div>
                </nav>
                <div class="nav-actions">
                    <span class="nav-place" hidden></span>
                    <button type="button" id="theme-toggle" class="nav-btn" title="Переключить тему" aria-label="Переключить тему" onclick="toggleTheme()"><span class="theme-night">${icon('M21 13A9 9 0 0 1 11 3a9 9 0 1 0 10 10Z')}</span><span class="theme-day">${icon('M17 12a5 5 0 1 1-10 0 5 5 0 1 1 10 0M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1 1m12 12 1 1M5 19l1-1M18 6l1-1')}</span></button>
                    <a href="/education#notifications" id="ga-notification-link" class="nav-btn" hidden title="Уведомления" aria-label="Уведомления">${icon('M5 10a7 7 0 0 1 14 0c0 4 2 6 2 7H3c0-1 2-3 2-7M10 20q2 3 4 0')}<span id="ga-notification-count" hidden></span></a>
                    <a href="/admin" class="nav-btn nav-desktop-secondary ga-role-admin" hidden>Кабинет</a>
                    <button type="button" id="auth-top-btn" class="nav-btn" title="Вход">Вход</button>
                    <button type="button" id="student-profile-badge" class="nav-btn student-badge" hidden title="Личный кабинет" aria-label="Личный кабинет" aria-expanded="false" aria-controls="ga-user-menu">${profileIcon}<span id="student-badge-name" class="badge-name">Студент</span><span id="student-badge-group" class="badge-group"></span><span aria-hidden="true" class="ga-user-chevron">⌄</span></button>
                    <nav class="ga-user-menu" id="ga-user-menu" aria-label="Меню пользователя" hidden>
                        <strong id="ga-user-name"></strong>
                        <a href="/profile">Личный кабинет</a>
                        <a href="/profile#achievements">Достижения</a>
                        <a href="/profile#projects">Мои проекты</a>
                        <a href="/profile#settings">Настройки</a>
                        <button type="button" data-sign-out>Выйти из аккаунта</button>
                        <span role="alert"></span>
                    </nav>
                    <button type="button" id="ga-mobile-toggle" class="nav-mobile-toggle" aria-expanded="false" aria-controls="ga-mobile-drawer" aria-label="Открыть меню навигации" onclick="toggleMobileNav(event)">${icon('M3 6h18M3 12h18M3 18h18')}</button>
                </div>
            </div>
            <div id="ga-mobile-drawer" class="nav-mobile-drawer" aria-label="Мобильное меню" aria-hidden="true">
                <div class="nav-drawer-grid">${primaryLinks(true)}</div>
                ${workspaceMenu(true)}
                <div class="nav-drawer-grid">
                    <a href="/education#notifications" class="nav-drawer-link">Уведомления <span id="ga-mobile-notification-count" hidden></span></a>
                    <button type="button" class="nav-drawer-link" data-ga-feedback-trigger="mobile">Сообщить о проблеме</button>
                    <a href="/admin" class="nav-drawer-link ga-role-admin" hidden>Кабинет преподавателя</a>
                    <button type="button" class="nav-drawer-link ga-account-link">Вход</button>
                </div>
            </div>`;
        const place = header.querySelector('.nav-place');
        function showPlace(ctx) {
            const names = {rostov:'Ростовская область', krasnodar:'Краснодарский край'};
            const region = names[ctx?.region];
            place.hidden = !region;
            if (!region) return;
            const item = ctx.oktmo && (ctx.label || 'ОКТМО ' + ctx.oktmo);
            place.title = item ? region + ' · ' + item : region;
            place.textContent = item ? (ctx.region === 'rostov' ? 'РО' : 'КК') + ' · ' + item : region;
        }
        const query = new URLSearchParams(location.search);
        showPlace({region: query.get('region') || path.match(/^\/map\/(rostov|krasnodar)/)?.[1],
            oktmo: query.get('oktmo') || query.get('passport')});
        window.addEventListener('geoatlas:place', e => showPlace(e.detail));
        const setRoleAdminLinks = (user) => {
            header.dataset.authenticated = user ? 'true' : 'false';
            const role = user && user.role ? String(user.role) : '';
            const isStaff = ['admin', 'teacher', 'dean'].includes(role);
            const targetHref = role === 'teacher' ? '/education' : '/admin';
            header.querySelectorAll('.nav-main-education').forEach(el => { el.hidden = role === 'teacher'; });
            header.querySelectorAll('.ga-role-admin').forEach((item) => {
                item.hidden = !isStaff;
                if (item.tagName === 'A') {
                    item.href = targetHref;
                    const label = role === 'teacher' ? 'Кабинет преподавателя' : 'Панель администратора';
                    item.title = label;
                    item.setAttribute('aria-label', label);
                    item.innerHTML = staffIcon;
                    item.removeAttribute('aria-current');
                    item.classList.toggle('active', active === 'admin');
                    if (item.classList.contains('nav-drawer-link')) item.append(label);
                    else if (role === 'teacher') item.append('Обучение');
                    if (role === 'teacher') {
                        item.classList.toggle('active', active === 'education');
                        if (active === 'education') item.setAttribute('aria-current','page');
                    }
                }
            });
        };

        const refreshNotifications = () => {
            const count = header.querySelector('#ga-notification-count');
            const mobileCount = header.querySelector('#ga-mobile-notification-count');
            const mobileToggle = header.querySelector('#ga-mobile-toggle');
            if (header.dataset.authenticated !== 'true') {
                if (count) { count.textContent = ''; count.hidden = true; }
                if (mobileCount) { mobileCount.textContent = ''; mobileCount.hidden = true; }
                if (mobileToggle) delete mobileToggle.dataset.unread;
                return Promise.resolve();
            }
            return fetch('/api/education/notifications', { credentials: 'same-origin', cache: 'no-store' })
                .then((response) => response.ok ? response.json() : null)
                .then((data) => {
                    const unread = Number(data && data.unread || 0);
                    if (!unread) {
                        if (count) { count.textContent = ''; count.hidden = true; }
                        if (mobileCount) { mobileCount.textContent = ''; mobileCount.hidden = true; }
                        if (mobileToggle) delete mobileToggle.dataset.unread;
                        return;
                    }
                    const badgeTxt = unread > 99 ? '99+' : String(unread);
                    if (count) { count.textContent = badgeTxt; count.hidden = false; }
                    if (mobileCount) { mobileCount.textContent = badgeTxt; mobileCount.hidden = false; }
                    if (mobileToggle) mobileToggle.dataset.unread = badgeTxt;
                }).catch(() => {});
        };

        const syncHeaderAuth = (user) => {
            const authBtn = header.querySelector('#auth-top-btn');
            const profileBadge = header.querySelector('#student-profile-badge');
            const badgeName = header.querySelector('#student-badge-name');
            const badgeGroup = header.querySelector('#student-badge-group');
            const accountLink = header.querySelector('.ga-account-link');
            const notifLink = header.querySelector('#ga-notification-link');
            if (user && (user.email || user.name || user.full_name)) {
                header.dataset.authenticated = 'true';
                header.dataset.role = user.role || '';
                if (authBtn) { authBtn.hidden = true; authBtn.style.removeProperty('display'); }
                if (profileBadge) { profileBadge.hidden = false; profileBadge.style.removeProperty('display'); }
                if (badgeName) badgeName.textContent = user.name || user.full_name || 'Пользователь';
                if (badgeGroup) badgeGroup.textContent = user.group || '';
                header.querySelector('#ga-user-name').textContent = badgeName.textContent;
                if (accountLink) accountLink.textContent = 'Личный кабинет';
                setRoleAdminLinks(user);
                if (notifLink) notifLink.hidden = false;
                refreshNotifications();
            } else {
                header.dataset.authenticated = 'false';
                header.dataset.role = '';
                if (authBtn) { authBtn.hidden = false; authBtn.style.removeProperty('display'); }
                if (profileBadge) { profileBadge.hidden = true; profileBadge.style.removeProperty('display'); }
                if (badgeName) badgeName.textContent = 'Войти';
                if (badgeGroup) badgeGroup.textContent = '';
                if (accountLink) accountLink.textContent = 'Вход';
                setRoleAdminLinks(null);
                if (notifLink) notifLink.hidden = true;
                refreshNotifications();
            }
        };

        window.syncGeoAtlasHeaderAuth = syncHeaderAuth;
        window.refreshGeoAtlasNotifications = refreshNotifications;

        const badge = header.querySelector('#student-profile-badge');
        const panel = header.querySelector('#ga-user-menu');
        const closeAccount = (restore) => {
            if (panel.hidden) return;
            panel.hidden = true;
            badge.setAttribute('aria-expanded', 'false');
            if (restore) badge.focus({ preventScroll: true });
        };
        badge.addEventListener('click', () => {
            if (!panel.hidden) return closeAccount(false);
            closeMoreMenu(false);
            closeMobileDrawer(false);
            panel.hidden = false;
            badge.setAttribute('aria-expanded', 'true');
            panel.querySelector('a').focus({ preventScroll: true });
        });
        document.addEventListener('keydown', e => { if (e.key === 'Escape') closeAccount(true); });
        for (const event of ['click', 'focusin']) {
            document.addEventListener(event, e => {
                if (!panel.contains(e.target) && !badge.contains(e.target)) closeAccount(false);
            });
        }
        panel.addEventListener('click', e => { if (e.target.closest('a')) closeAccount(false); });
        header.querySelector('#auth-top-btn').addEventListener('click', () => location.assign('/login'));
        header.querySelector('.ga-account-link').addEventListener('click', () =>
            location.assign(header.dataset.authenticated === 'true' ? '/profile' : '/login'));
        window.openStudentDashboardModal = window.openStudentProfileModal = () => location.assign('/profile');
        window.logoutStudent = async () => {
            try {
                const response = await fetch('/api/auth/logout', {method:'POST', credentials:'same-origin'});
                if (!response.ok) throw new Error();
                try { localStorage.removeItem('sfeduStudent'); } catch (_) {}
                location.replace('/');
            } catch (_) {
                const alert = document.querySelector('#profile-error') || panel.querySelector('[role=alert]');
                alert.hidden = false;
                alert.textContent = 'Не удалось выйти. Проверьте подключение и повторите попытку.';
            }
        };
        document.querySelectorAll('[data-sign-out]').forEach(button => button.addEventListener('click', window.logoutStudent));
        header.addEventListener('click', (event) => {
            const anchor = event.target.closest('a[href]');
            if (!anchor || event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
            const target = new URL(anchor.href, location.href);
            if (target.origin !== location.origin || !['/analytics', '/timeline', '/studio', '/laboratory', '/hydrology'].includes(target.pathname)) return;
            const region = Array.from(document.querySelectorAll('#lab-region, #st-region, #tl-region, #hy-region, #hist-region, #lc-region'))
                .find((select) => select.getClientRects().length)?.value
                || new URLSearchParams(location.search).get('region') || document.body.dataset.region;
            if (region !== 'rostov' && region !== 'krasnodar') return;
            target.searchParams.set('region', region);
            anchor.href = target.pathname + target.search + target.hash;
        });
        fetch('/api/auth/me', { credentials: 'same-origin', cache: 'no-store' }).then((response) => response.ok ? response.json() : null)
            .then((result) => {
                const user = result && result.user;
                syncHeaderAuth(user || null);
            }).catch(() => { syncHeaderAuth(null); });
    }

    function renderSharedFooter() {
        const home = document.querySelector('[data-geoatlas-footer="home"]');
        const path = location.pathname;
        const platformLinks = [
            ['/#architecture-section', 'О проекте'],
            ['/help', 'Центр помощи'],
            ['/methodology', 'Источники и методология'],
            ['/legal#contacts', 'Контактная информация'],
        ];
        const legalLinks = [
            ['/privacy', 'Политика обработки персональных данных'],
            ['/terms', 'Пользовательское соглашение'],
            ['/consent', 'Согласие на обработку персональных данных'],
            ['/cookies', 'Использование cookies'],
            ['/licenses', 'Лицензии и правообладатели'],
            ['/legal', 'Правовая информация'],
        ];
        const buildList = (items, withFeedbackBtn = false) => {
            const ul = document.createElement('ul');
            ul.className = 'ga-footer-list';
            items.forEach(([href, label]) => {
                const li = document.createElement('li');
                const a = document.createElement('a');
                a.href = href;
                a.textContent = label;
                li.appendChild(a);
                ul.appendChild(li);
            });
            if (withFeedbackBtn) {
                const li = document.createElement('li');
                const btn = document.createElement('button');
                btn.type = 'button';
                btn.className = 'ga-footer-action-btn';
                btn.dataset.gaFeedbackTrigger = 'footer';
                btn.textContent = 'Сообщить о проблеме';
                li.appendChild(btn);
                ul.appendChild(li);
            }
            return ul;
        };
        const buildPopover = () => {
            const box = document.createElement('div');
            box.className = 'ga-footer-popover';
            const pTitle = document.createElement('div');
            pTitle.className = 'ga-footer-col-title';
            pTitle.textContent = 'Платформа';
            const lTitle = document.createElement('div');
            lTitle.className = 'ga-footer-col-title';
            lTitle.textContent = 'Правовая информация';
            box.append(pTitle, buildList(platformLinks, true), lTitle, buildList(legalLinks));
            return box;
        };

        const labBar = document.getElementById('lab-statusbar');
        if (labBar) {
            if (!labBar.querySelector('.ga-footer-drawer')) {
                const details = document.createElement('details');
                details.className = 'ga-footer-drawer ga-footer-inline';
                const sum = document.createElement('summary');
                sum.textContent = 'Правовая информация ▴';
                details.append(sum, buildPopover());
                labBar.appendChild(details);
            }
            return;
        }

        if (document.body.classList.contains('m3d-body')) {
            if (!document.querySelector('.ga-footer-floating')) {
                const details = document.createElement('details');
                details.className = 'ga-footer-drawer ga-footer-floating';
                const sum = document.createElement('summary');
                sum.textContent = 'Правовая информация ▴';
                details.append(sum, buildPopover());
                document.body.appendChild(details);
            }
            return;
        }

        let footer = home || document.querySelector('footer.ga-site-footer');
        const isCompact = (footer && footer.dataset.geoatlasFooter === 'compact')
            || ['/analytics', '/practicum', '/timeline', '/studio', '/remote-sensing', '/hydrology'].some(p => path.startsWith(p))
            || path.startsWith('/map/');
        if (!footer) {
            footer = document.createElement('footer');
            footer.className = isCompact ? 'ga-site-footer ga-footer-compact' : 'ga-site-footer';
            document.body.appendChild(footer);
        } else {
            footer.classList.add('ga-site-footer');
            if (isCompact) footer.classList.add('ga-footer-compact');
        }
        if (footer.dataset.rendered === '1') return;
        footer.dataset.rendered = '1';
        footer.replaceChildren();

        if (isCompact) {
            const inner = document.createElement('div');
            inner.className = 'ga-footer-compact-inner';
            const brand = document.createElement('span');
            brand.className = 'ga-footer-brand-line';
            brand.textContent = 'GeoAtlas · ИНоЗ ЮФУ';
            const nav = document.createElement('nav');
            nav.className = 'ga-footer-inline-links';
            nav.setAttribute('aria-label', 'Правовая информация и сведения');
            [...platformLinks, ...legalLinks].forEach(([href, label]) => {
                const a = document.createElement('a');
                a.href = href;
                a.textContent = label;
                nav.appendChild(a);
            });
            const fbBtn = document.createElement('button');
            fbBtn.type = 'button';
            fbBtn.className = 'ga-footer-action-btn';
            fbBtn.dataset.gaFeedbackTrigger = 'footer-compact';
            fbBtn.textContent = 'Сообщить о проблеме';
            nav.appendChild(fbBtn);
            inner.append(brand, nav);
            footer.appendChild(inner);
            return;
        }

        const columns = [
            ['Инструменты', [
                ['/#regions-section','Региональные карты'], ['/#passport-showcase-section','Муниципальные паспорта'],
                ['/analytics','Аналитика территорий'], ['/maps3d','Рельеф и топография'],
                ['/laboratory','Географическая лаборатория'], ['/studio','Конструктор карт'],
            ]],
            ['Образование', [
                ['/practicum','Практикум на карте'], ['/education','Учебные группы и задания'],
                ['/atlases','Учебные атласы'], ['/dictionary','Географический словарь'],
                ['/help#works','Практические работы'],
            ]],
            ['Научные данные', [
                ['/methodology#sources','Источники и версии наборов'], ['/methodology','Методология расчётов'],
                ['/methodology#limits','Ограничения данных'], ['/licenses','Лицензии и правообладатели'],
            ]],
            ['Поддержка', [
                ['/help','Справочный центр'], ['/help#tools','Руководства'], ['/help#faq','Частые вопросы'],
            ]],
        ];
        footer.innerHTML = `
            <div class="ga-footer-inner">
                <div class="ga-footer-brand" id="architecture-section">
                    <div class="ga-footer-identity">
                        <a class="brand-logo-wrap" href="https://sfedu.ru/" aria-label="Южный федеральный университет">
                            <img class="logo-light-theme" width="50" src="/public/images/logo-sfedu-on-dark.png" alt="ЮФУ">
                            <img class="logo-dark-theme" width="50" src="/public/images/logo-sfedu-on-light.png" alt="ЮФУ">
                        </a>
                        <h2 class="ga-footer-title" id="about-heading">GeoAtlas</h2>
                    </div>
                    <p class="ga-footer-desc">Карты, статистика и инструменты пространственного анализа для изучения юга России.</p>
                    <p class="ga-footer-desc">Институт наук о Земле<br><a href="https://sfedu.ru/">Южный федеральный университет ↗</a></p>
                </div>
            </div>
            <div class="ga-footer-bottom"></div>`;
        for (const [title, items] of columns) {
            const col = document.createElement('div');
            const heading = document.createElement('h3');
            heading.className = 'ga-footer-col-title';
            heading.textContent = title;
            const list = buildList(items, title === 'Поддержка');
            if (title === 'Поддержка') {
                const li = document.createElement('li');
                const button = document.createElement('button');
                button.type = 'button';
                button.className = 'ga-footer-action-btn';
                button.dataset.gaFeedbackTrigger = 'general';
                button.textContent = 'Обратная связь';
                li.append(button);
                list.append(li);
            }
            col.append(heading, list);
            footer.querySelector('.ga-footer-inner').appendChild(col);
        }
        const bottom = footer.querySelector('.ga-footer-bottom');
        bottom.append(buildList(legalLinks.filter(([href]) => href !== '/licenses')));
        const version = document.createElement('span');
        version.textContent = 'GeoAtlas · 4.1.2';
        bottom.append(version);
    }

    renderSharedHeader();
    renderSharedFooter();

    let drawerTrapRelease = null;

    function closeMoreMenu(restoreFocus) {
        const btn = document.getElementById('ga-more-btn');
        const menu = document.getElementById('ga-more-menu');
        if (!menu || !menu.classList.contains('open')) return;
        menu.classList.remove('open');
        menu.setAttribute('aria-hidden', 'true');
        if (btn) {
            btn.setAttribute('aria-expanded', 'false');
            if (restoreFocus) btn.focus();
        }
    }

    function closeMobileDrawer(restoreFocus) {
        const toggle = document.getElementById('ga-mobile-toggle');
        const drawer = document.getElementById('ga-mobile-drawer');
        if (!drawer || !drawer.classList.contains('open')) return;
        drawer.classList.remove('open');
        drawer.setAttribute('aria-hidden', 'true');
        if (drawerTrapRelease) {
            const rel = drawerTrapRelease;
            drawerTrapRelease = null;
            rel(true);
        }
        if (toggle) {
            toggle.setAttribute('aria-expanded', 'false');
            toggle.setAttribute('aria-label', 'Открыть меню навигации');
            toggle.querySelector('path').setAttribute('d', 'M3 6h18M3 12h18M3 18h18');
            if (restoreFocus) toggle.focus();
        }
    }

    window.toggleNavMore = function (event) {
        if (event) event.stopPropagation();
        const btn = document.getElementById('ga-more-btn');
        const menu = document.getElementById('ga-more-menu');
        if (!btn || !menu) return;
        const willOpen = !menu.classList.contains('open');
        closeMobileDrawer(false);
        menu.classList.toggle('open', willOpen);
        menu.setAttribute('aria-hidden', willOpen ? 'false' : 'true');
        btn.setAttribute('aria-expanded', willOpen ? 'true' : 'false');
        if (willOpen && event && event.detail === 0) {
            const firstItem = menu.querySelector('.nav-more-item');
            if (firstItem) firstItem.focus();
        }
    };

    window.toggleMobileNav = function (event) {
        if (event) event.stopPropagation();
        const toggle = document.getElementById('ga-mobile-toggle');
        const drawer = document.getElementById('ga-mobile-drawer');
        if (!toggle || !drawer) return;
        const willOpen = !drawer.classList.contains('open');
        closeMoreMenu(false);
        drawer.classList.toggle('open', willOpen);
        drawer.setAttribute('aria-hidden', willOpen ? 'false' : 'true');
        toggle.setAttribute('aria-expanded', willOpen ? 'true' : 'false');
        toggle.setAttribute('aria-label', willOpen ? 'Закрыть меню навигации' : 'Открыть меню навигации');
        toggle.querySelector('path').setAttribute('d', willOpen ? 'M5 5l14 14M19 5L5 19' : 'M3 6h18M3 12h18M3 18h18');
        if (willOpen) {
            if (window.GeoAtlasA11y && typeof window.GeoAtlasA11y.trapFocus === 'function') {
                drawerTrapRelease = window.GeoAtlasA11y.trapFocus(drawer, toggle, {
                    initialFocus: event && event.detail === 0 ? drawer.querySelector('.nav-drawer-link') : null,
                    onClose: () => closeMobileDrawer(true),
                });
            } else if (event && event.detail === 0) {
                drawer.querySelector('.nav-drawer-link')?.focus();
            }
        } else if (drawerTrapRelease) {
            const rel = drawerTrapRelease;
            drawerTrapRelease = null;
            rel(true);
        }
    };

    /* Shared Technical User Feedback Modal (zero automatic PII/secrets/tokens) */
    const FEEDBACK_CATEGORIES = [
        ['map_layer', 'Карта и слои'],
        ['data_stats', 'Данные и статистика'],
        ['ui_a11y', 'Интерфейс и доступность'],
        ['auth_access', 'Вход и доступ'],
        ['performance', 'Производительность'],
        ['education', 'Обучение и задания'],
        ['other', 'Другое'],
    ];
    let feedbackMetaCache = null;
    let feedbackTrapRelease = null;

    function detectSafeFeedbackModule() {
        const p = (location.pathname || '/').toLowerCase();
        if (p === '/') return 'home';
        if (p.startsWith('/map/')) return 'maps';
        if (p.startsWith('/analytics')) return 'analytics';
        if (p.startsWith('/timeline')) return 'timeline';
        if (p.startsWith('/studio')) return 'studio';
        if (p.startsWith('/laboratory')) return 'laboratory';
        if (p.startsWith('/maps3d')) return 'maps3d';
        if (p.startsWith('/remote-sensing')) return 'remote-sensing';
        if (p.startsWith('/hydrology')) return 'hydrology';
        if (p.startsWith('/practicum')) return 'practicum';
        if (p.startsWith('/education')) return 'education';
        if (p.startsWith('/atlases')) return 'atlases';
        if (p.startsWith('/dictionary')) return 'dictionary';
        if (p.startsWith('/help')) return 'help';
        if (p.startsWith('/methodology')) return 'methodology';
        if (p.startsWith('/admin')) return 'admin';
        if (p.startsWith('/account/privacy') || p.startsWith('/legal') || p.startsWith('/privacy') || p.startsWith('/terms')) return 'legal';
        return 'other';
    }

    function detectSafeFeedbackRegion() {
        const sel = Array.from(document.querySelectorAll('#lab-region, #st-region, #tl-region, #hy-region, #hist-region, #lc-region, #rs-region, #m3d-region, #prac-region'))
            .find((el) => el.getClientRects && el.getClientRects().length);
        const val = (sel && sel.value) || document.body.dataset.region || '';
        if (val === 'rostov' || val === 'krasnodar') return val;
        const m = (location.pathname || '').match(/^\/map\/(rostov|krasnodar)(?:\/|$)/i);
        return m ? m[1].toLowerCase() : '';
    }

    function ensureFeedbackDialog() {
        let dlg = document.getElementById('ga-feedback-dialog');
        if (dlg) return dlg;
        dlg = document.createElement('dialog');
        dlg.id = 'ga-feedback-dialog';
        dlg.className = 'ga-feedback-dialog';
        dlg.setAttribute('aria-labelledby', 'ga-fb-title');
        dlg.setAttribute('aria-describedby', 'ga-fb-privacy-note');
        dlg.innerHTML = `
            <div class="ga-fb-head">
                <h2 id="ga-fb-title">Сообщить о технической проблеме</h2>
                <button type="button" class="ga-btn ga-btn-ghost ga-btn-icon" id="ga-fb-close" aria-label="Закрыть окно">✕</button>
            </div>
            <form id="ga-fb-form" class="ga-fb-body" novalidate>
                <div id="ga-fb-privacy-note" class="ga-notice">
                    Персональные данные, cookie, токены и параметры URL не собираются автоматически. Все поля контекста ниже можно отредактировать или очистить.
                </div>
                <div id="ga-fb-auth-warn" class="ga-alert ga-alert-warning" hidden>
                    <span>Для отправки обращения необходимо войти в аккаунт. <a id="ga-fb-login-link" href="/login">Перейти ко входу ↗</a></span>
                </div>
                <div class="ga-fb-field">
                    <label for="ga-fb-category">Категория проблемы</label>
                    <select id="ga-fb-category" class="ga-select" required>
                        ${FEEDBACK_CATEGORIES.map(([id, lbl]) => `<option value="${id}">${lbl}</option>`).join('')}
                    </select>
                </div>
                <div class="ga-fb-meta-grid">
                    <div class="ga-fb-field">
                        <label for="ga-fb-module">Раздел / модуль</label>
                        <input type="text" id="ga-fb-module" class="ga-input" maxlength="80" placeholder="Например: maps">
                    </div>
                    <div class="ga-fb-field">
                        <label for="ga-fb-region">Регион</label>
                        <input type="text" id="ga-fb-region" class="ga-input" maxlength="80" placeholder="Необязательно">
                    </div>
                    <div class="ga-fb-field">
                        <label for="ga-fb-version">Версия GeoAtlas</label>
                        <input type="text" id="ga-fb-version" class="ga-input" maxlength="40" value="3.8.0">
                    </div>
                </div>
                <div class="ga-fb-field">
                    <label for="ga-fb-summary">Краткое описание (обязательно)</label>
                    <input type="text" id="ga-fb-summary" class="ga-input" maxlength="200" required placeholder="Что пошло не так?">
                </div>
                <div class="ga-fb-field">
                    <label for="ga-fb-details">Подробности и шаги воспроизведения</label>
                    <textarea id="ga-fb-details" class="ga-textarea" rows="4" maxlength="2000" placeholder="Опишите шаги, ожидаемый и фактический результат. Не указывайте пароли и личные данные."></textarea>
                </div>
                <div id="ga-fb-status" class="ga-alert" role="status" aria-live="polite" hidden></div>
                <div class="ga-fb-actions">
                    <button type="button" class="ga-btn ga-btn-secondary" id="ga-fb-cancel">Отмена</button>
                    <button type="submit" class="ga-btn ga-btn-primary" id="ga-fb-submit">Отправить обращение</button>
                </div>
            </form>`;
        document.body.appendChild(dlg);

        const closeDlg = () => {
            if (dlg.open) dlg.close();
        };
        dlg.querySelector('#ga-fb-close').addEventListener('click', closeDlg);
        dlg.querySelector('#ga-fb-cancel').addEventListener('click', closeDlg);
        dlg.addEventListener('click', (ev) => {
            if (ev.target === dlg) closeDlg();
        });
        dlg.addEventListener('close', () => {
            if (feedbackTrapRelease) {
                const rel = feedbackTrapRelease;
                feedbackTrapRelease = null;
                rel(false);
            }
        });

        const form = dlg.querySelector('#ga-fb-form');
        form.addEventListener('submit', async (ev) => {
            ev.preventDefault();
            const statusEl = dlg.querySelector('#ga-fb-status');
            const submitBtn = dlg.querySelector('#ga-fb-submit');
            const summary = (dlg.querySelector('#ga-fb-summary').value || '').trim();
            if (!summary) {
                statusEl.hidden = false;
                statusEl.className = 'ga-alert ga-alert-danger';
                statusEl.textContent = 'Укажите краткое описание проблемы.';
                dlg.querySelector('#ga-fb-summary').focus();
                return;
            }
            submitBtn.disabled = true;
            submitBtn.setAttribute('aria-busy', 'true');
            statusEl.hidden = true;
            try {
                const res = await fetch('/api/feedback', {
                    method: 'POST',
                    credentials: 'same-origin',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        category: dlg.querySelector('#ga-fb-category').value,
                        module: (dlg.querySelector('#ga-fb-module').value || '').trim(),
                        region: (dlg.querySelector('#ga-fb-region').value || '').trim(),
                        app_version: (dlg.querySelector('#ga-fb-version').value || '').trim(),
                        summary,
                        details: (dlg.querySelector('#ga-fb-details').value || '').trim(),
                    }),
                });
                const data = await res.json().catch(() => ({}));
                if (!res.ok) {
                    throw new Error(data.detail || `HTTP ${res.status}`);
                }
                const fbId = data.feedback && data.feedback.id ? data.feedback.id : '';
                statusEl.hidden = false;
                statusEl.className = 'ga-alert ga-alert-success';
                statusEl.textContent = fbId
                    ? `Обращение ${fbId} принято и передано администратору.`
                    : 'Обращение принято и передано администратору.';
                dlg.querySelector('#ga-fb-summary').value = '';
                dlg.querySelector('#ga-fb-details').value = '';
                window.GeoAtlasA11y?.announce(statusEl.textContent, 'polite');
            } catch (err) {
                statusEl.hidden = false;
                statusEl.className = 'ga-alert ga-alert-danger';
                statusEl.textContent = `Не удалось отправить обращение: ${err.message}`;
                window.GeoAtlasA11y?.announce(statusEl.textContent, 'assertive');
            } finally {
                submitBtn.disabled = false;
                submitBtn.removeAttribute('aria-busy');
            }
        });
        return dlg;
    }

    window.openGeoAtlasFeedbackModal = function (opts = {}) {
        const triggerEl = opts.triggerEl || (document.activeElement && document.activeElement !== document.body ? document.activeElement : null);
        closeMoreMenu(false);
        closeMobileDrawer(false);
        document.querySelectorAll('.ga-footer-drawer[open]').forEach((d) => { d.open = false; });

        const dlg = ensureFeedbackDialog();
        const header = document.querySelector('header.top-navbar[data-geoatlas-nav]');
        const isAuthed = !header || header.dataset.authenticated !== 'false';
        const authWarn = dlg.querySelector('#ga-fb-auth-warn');
        const submitBtn = dlg.querySelector('#ga-fb-submit');
        const loginLink = dlg.querySelector('#ga-fb-login-link');
        if (loginLink) loginLink.href = '/login?next=' + encodeURIComponent(location.pathname || '/');
        if (authWarn) authWarn.hidden = isAuthed;
        if (submitBtn) submitBtn.disabled = !isAuthed;

        const statusEl = dlg.querySelector('#ga-fb-status');
        if (statusEl) { statusEl.hidden = true; statusEl.textContent = ''; }
        dlg.querySelector('#ga-fb-module').value = opts.module !== undefined ? String(opts.module) : detectSafeFeedbackModule();
        dlg.querySelector('#ga-fb-region').value = opts.region !== undefined ? String(opts.region) : detectSafeFeedbackRegion();
        dlg.querySelector('#ga-fb-title').textContent = opts.category === 'other'
            ? 'Обратная связь' : 'Сообщить о технической проблеме';
        if (opts.category && FEEDBACK_CATEGORIES.some(([id]) => id === opts.category)) {
            dlg.querySelector('#ga-fb-category').value = opts.category;
        }

        const applyVersion = (ver) => {
            const verEl = dlg.querySelector('#ga-fb-version');
            if (verEl && ver) verEl.value = ver;
        };
        if (feedbackMetaCache && feedbackMetaCache.app_version) {
            applyVersion(feedbackMetaCache.app_version);
        } else {
            fetch('/api/feedback/meta', { credentials: 'same-origin' })
                .then((r) => r.ok ? r.json() : null)
                .then((meta) => {
                    if (meta) {
                        feedbackMetaCache = meta;
                        applyVersion(meta.app_version);
                    }
                }).catch(() => {});
        }

        if (!dlg.open) dlg.showModal();
        const fallbackFocus = document.getElementById('ga-more-btn') || document.getElementById('ga-mobile-toggle');
        if (window.GeoAtlasA11y && typeof window.GeoAtlasA11y.trapFocus === 'function') {
            feedbackTrapRelease = window.GeoAtlasA11y.trapFocus(dlg, triggerEl, {
                initialFocus: dlg.querySelector('#ga-fb-category'),
                fallbackFocus,
            });
        } else {
            dlg.querySelector('#ga-fb-category')?.focus();
        }
    };

    document.addEventListener('focusout', (e) => {
        const moreWrap = document.querySelector('.nav-more-wrap');
        if (moreWrap && moreWrap.contains(e.target)) {
            const next = e.relatedTarget;
            if (!next || !moreWrap.contains(next)) {
                closeMoreMenu(false);
            }
        }
    });

    window.closeGeoAtlasNavMenus = function () {
        closeMoreMenu(false);
        closeMobileDrawer(false);
    };

    document.addEventListener('click', (e) => {
        const fbTrigger = e.target.closest('[data-ga-feedback-trigger]');
        if (fbTrigger) {
            e.preventDefault();
            e.stopPropagation();
            const general = fbTrigger.dataset.gaFeedbackTrigger === 'general';
            window.openGeoAtlasFeedbackModal({ triggerEl: fbTrigger, category: general ? 'other' : undefined });
            return;
        }
        if (!e.target.closest('.ga-footer-drawer')) {
            document.querySelectorAll('.ga-footer-drawer[open]').forEach((d) => { d.open = false; });
        }
        if (!e.target.closest('.nav-more-wrap')) {
            closeMoreMenu(false);
        }
        const drawer = document.getElementById('ga-mobile-drawer');
        if (drawer && drawer.classList.contains('open')) {
            if (!e.target.closest('.top-navbar')) {
                closeMobileDrawer(false);
            } else if (e.target.closest('.nav-drawer-link')) {
                closeMobileDrawer(false);
            }
        }
        if (e.target.closest('.nav-more-item')) {
            closeMoreMenu(false);
        }
    });

    document.addEventListener('keydown', (e) => {
        const moreBtn = document.getElementById('ga-more-btn');
        const moreMenu = document.getElementById('ga-more-menu');
        if (e.key === 'Escape') {
            closeMoreMenu(true);
            closeMobileDrawer(true);
            document.querySelectorAll('.ga-footer-drawer[open]').forEach((d) => {
                const hadFocus = d.contains(document.activeElement);
                d.open = false;
                if (hadFocus) d.querySelector('summary')?.focus();
            });
            return;
        }
        if (moreBtn && document.activeElement === moreBtn && e.key === 'ArrowDown') {
            e.preventDefault();
            if (moreMenu && !moreMenu.classList.contains('open')) {
                window.toggleNavMore({ stopPropagation() {}, detail: 0 });
            } else if (moreMenu) {
                moreMenu.querySelector('.nav-more-item')?.focus();
            }
            return;
        }
        if (moreMenu && moreMenu.classList.contains('open') && moreMenu.contains(document.activeElement)) {
            const items = Array.from(moreMenu.querySelectorAll('.nav-more-item'));
            const idx = items.indexOf(document.activeElement);
            if (!items.length || idx === -1) return;
            if (e.key === 'ArrowDown') {
                e.preventDefault();
                items[(idx + 1) % items.length].focus();
            } else if (e.key === 'ArrowUp') {
                e.preventDefault();
                items[(idx - 1 + items.length) % items.length].focus();
            } else if (e.key === 'Home') {
                e.preventDefault();
                items[0].focus();
            } else if (e.key === 'End') {
                e.preventDefault();
                items[items.length - 1].focus();
            } else if (e.key === ' ') {
                e.preventDefault();
                document.activeElement.click();
            }
        }
    });

    window.addEventListener('resize', () => {
        if (window.innerWidth > 1024) {
            closeMobileDrawer(false);
        }
    });
})();
