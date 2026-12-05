(function () {
  'use strict';
  const $ = (id) => document.getElementById(id);
  const fmt = (ts) => ts ? new Date(ts * 1000).toLocaleString('ru-RU') : '—';

  async function api(url, opts = {}) {
    const res = await fetch(url, {
      credentials: 'same-origin',
      cache: 'no-store',
      headers: { 'Content-Type': 'application/json', ...(opts.headers || {}) },
      ...opts,
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.detail || `Ошибка HTTP ${res.status}`);
    return data;
  }

  function setStatus(msg) { $('pr-status').textContent = msg; }

  async function refresh() {
    try {
      const me = await api('/api/auth/me').catch(() => null);
      if (!me || !me.authenticated) {
        $('pr-auth-prompt').hidden = false;
        $('pr-content').hidden = true;
        setStatus('Требуется вход в личный аккаунт.');
        return;
      }
      const data = await api('/api/privacy/me');
      $('pr-auth-prompt').hidden = true;
      $('pr-content').hidden = false;
      $('pr-email').value = data.profile?.email || '';
      $('pr-name').value = data.profile?.full_name || '';
      $('pr-grp').value = data.profile?.grp || '';
      $('pr-notify').checked = !!data.preferences?.optional_email_notifications;
      $('pr-cur-ver').textContent = data.current_consent_version || '1.0-draft';
      $('pr-consent-transition').hidden = !data.requires_consent_review;
      setStatus(`Статус правовых документов: ${data.legal_status === 'approved' ? 'Утверждено' : 'Черновик'} · Оператор: ${data.operator?.operator_name || '—'}`);

      const cBox = $('pr-consents-list');
      cBox.replaceChildren();
      if (!data.consents?.length) {
        cBox.textContent = 'Записи о согласиях отсутствуют.';
      } else {
        data.consents.forEach((c) => {
          const item = document.createElement('div'); item.className = 'lg-item';
          const body = document.createElement('div'); body.className = 'lg-item-body';
          const strong = document.createElement('strong');
          strong.textContent = `${c.doc_key} (${c.doc_version}) · ${c.purpose}`;
          const meta = document.createElement('div'); meta.className = 'lg-muted';
          meta.textContent = c.status === 'revoked'
            ? `Отозвано: ${fmt(c.revoked_at)} · Выдано: ${fmt(c.granted_at)}`
            : `Действует · Выдано: ${fmt(c.granted_at)} · SHA-256: ${String(c.doc_sha256 || '').slice(0, 12)}…`;
          body.append(strong, meta);
          item.append(body);
          if (c.status === 'granted') {
            const btn = document.createElement('button');
            btn.type = 'button'; btn.className = 'ga-btn'; btn.textContent = 'Отозвать согласие';
            btn.onclick = async () => {
              try {
                await api(`/api/privacy/consents/${c.id}/revoke`, { method: 'POST', body: JSON.stringify({ reason: 'Отозвано субъектом в кабинете' }) });
                setStatus('Согласие отозвано.');
                await refresh();
              } catch (e) { setStatus(e.message); }
            };
            item.append(btn);
          }
          cBox.append(item);
        });
      }

      const rBox = $('pr-requests-list');
      rBox.replaceChildren();
      (data.requests || []).forEach((r) => {
        const item = document.createElement('div'); item.className = 'lg-item';
        const body = document.createElement('div'); body.className = 'lg-item-body';
        const strong = document.createElement('strong'); strong.textContent = `${r.request_type} · ${r.status}`;
        const meta = document.createElement('div'); meta.className = 'lg-muted';
        meta.textContent = `${fmt(r.created_at)}${r.resolution_note ? ' · ' + r.resolution_note : ''}`;
        body.append(strong, meta); item.append(body); rBox.append(item);
      });

      const sBox = $('pr-sessions-list');
      sBox.replaceChildren();
      (data.sessions || []).forEach((s) => {
        const item = document.createElement('div'); item.className = 'lg-item';
        const body = document.createElement('div'); body.className = 'lg-item-body';
        const strong = document.createElement('strong');
        strong.textContent = `Сессия ${s.session_id}${s.is_current ? ' (текущая)' : ''} · ${s.auth_method}`;
        const meta = document.createElement('div'); meta.className = 'lg-muted';
        meta.textContent = `Создана: ${fmt(s.created_at)} · Истекает: ${fmt(s.expires_at)}`;
        body.append(strong, meta); item.append(body);
        if (!s.is_current) {
          const btn = document.createElement('button');
          btn.type = 'button'; btn.className = 'ga-btn'; btn.textContent = 'Завершить';
          btn.onclick = async () => {
            try { await api(`/api/privacy/sessions/${encodeURIComponent(s.session_id)}`, { method: 'DELETE' }); await refresh(); }
            catch (e) { setStatus(e.message); }
          };
          item.append(btn);
        }
        sBox.append(item);
      });
    } catch (e) { setStatus(e.message); }
  }

  document.addEventListener('DOMContentLoaded', () => {
    $('pr-profile-form').onsubmit = async (e) => {
      e.preventDefault();
      try {
        await api('/api/privacy/profile', { method: 'PATCH', body: JSON.stringify({ full_name: $('pr-name').value, grp: $('pr-grp').value }) });
        await api('/api/privacy/preferences', { method: 'PATCH', body: JSON.stringify({ optional_email_notifications: $('pr-notify').checked }) });
        setStatus('Профиль и настройки уведомлений обновлены.');
        await refresh();
      } catch (err) { setStatus(err.message); }
    };
    $('pr-grant-consent').onclick = async () => {
      try {
        await api('/api/privacy/consents', { method: 'POST', body: JSON.stringify({ doc_key: 'consent', purpose: 'personal_data_processing' }) });
        setStatus('Отдельное согласие ПДн зафиксировано.');
        await refresh();
      } catch (err) { setStatus(err.message); }
    };
    $('pr-export-btn').onclick = async () => {
      try {
        const dump = await api('/api/privacy/export');
        const blob = new Blob([JSON.stringify(dump, null, 2)], { type: 'application/json;charset=utf-8' });
        const a = document.createElement('a');
        a.href = URL.createObjectURL(blob); a.download = 'geoatlas-personal-data.json'; a.click();
        URL.revokeObjectURL(a.href);
      } catch (err) { setStatus(err.message); }
    };
    $('pr-request-form').onsubmit = async (e) => {
      e.preventDefault();
      try {
        await api('/api/privacy/requests', { method: 'POST', body: JSON.stringify({ request_type: $('pr-req-type').value, note: $('pr-req-note').value }) });
        $('pr-req-note').value = '';
        setStatus('Обращение зарегистрировано для рассмотрения оператором.');
        await refresh();
      } catch (err) { setStatus(err.message); }
    };
    $('pr-revoke-others').onclick = async () => {
      try {
        const res = await api('/api/privacy/sessions/revoke-others', { method: 'POST', body: '{}' });
        setStatus(`Завершено других сессий: ${res.revoked_count}`);
        await refresh();
      } catch (err) { setStatus(err.message); }
    };
    refresh();
  });
})();
