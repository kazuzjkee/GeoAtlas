(function () {
  'use strict';
  const $ = (id) => document.getElementById(id);
  const fmt = (ts) => ts ? new Date(ts * 1000).toLocaleString('ru-RU') : '—';
  let curConsentVer = '';
  let curConsentSha = '';

  const REQUEST_TYPE_LABELS = {
    access_info: 'Запрос сведений о ПДн',
    delete_account: 'Удаление / обезличивание аккаунта',
    rectify: 'Уточнение персональных данных',
  };
  const REQUEST_STATUS_LABELS = {
    submitted: '⏳ Зарегистрировано',
    in_review: '🔍 На рассмотрении',
    resolved: '✅ Выполнено',
    rejected: '⛔ Отклонено',
  };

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

  function setStatus(msg, isError = false) {
    const el = $('pr-status');
    if (!el) return;
    el.textContent = msg;
    el.style.borderColor = isError ? 'var(--ga-danger)' : '';
  }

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
      $('pr-notify').disabled = !!data.pd_processing_restricted;
      curConsentVer = data.current_consent_version || '1.0-draft';
      curConsentSha = data.current_consent_sha256 || '';
      $('pr-cur-ver').textContent = curConsentVer;
      if ($('pr-restricted-banner')) $('pr-restricted-banner').hidden = !data.pd_processing_restricted;
      $('pr-consent-transition').hidden = !data.requires_consent_review;
      setStatus(`Статус правовых документов: ${data.legal_status === 'approved' ? 'Утверждено' : 'Черновик'} · Оператор: ${data.operator?.operator_name || '—'}`);

      const cBox = $('pr-consents-list');
      cBox.replaceChildren();
      if (!data.consents?.length) {
        const emptyP = document.createElement('p');
        emptyP.className = 'lg-muted';
        emptyP.textContent = 'Записи о согласиях отсутствуют.';
        cBox.append(emptyP);
      } else {
        data.consents.forEach((c) => {
          const item = document.createElement('div'); item.className = 'lg-item';
          const body = document.createElement('div'); body.className = 'lg-item-body';
          const strong = document.createElement('strong');
          strong.textContent = `${c.doc_key} (${c.doc_version}) · ${c.purpose}`;
          const badge = document.createElement('span');
          badge.className = 'lg-badge';
          badge.textContent = c.status === 'revoked' ? '⛔ Отозвано' : '✅ Действует';
          badge.style.marginLeft = '0.4rem';
          const headWrap = document.createElement('div');
          headWrap.append(strong, badge);
          const meta = document.createElement('div'); meta.className = 'lg-muted';
          meta.textContent = c.status === 'revoked'
            ? `Отозвано: ${fmt(c.revoked_at)} · Выдано: ${fmt(c.granted_at)}`
            : `Выдано: ${fmt(c.granted_at)} · SHA-256: ${String(c.doc_sha256 || '').slice(0, 12)}…`;
          body.append(headWrap, meta);
          item.append(body);
          if (c.status === 'granted') {
            const btn = document.createElement('button');
            btn.type = 'button'; btn.className = 'ga-btn'; btn.textContent = 'Отозвать согласие';
            btn.onclick = async () => {
              try {
                await api(`/api/privacy/consents/${c.id}/revoke`, { method: 'POST', body: JSON.stringify({ reason: 'Отозвано субъектом в кабинете' }) });
                setStatus('Согласие отозвано.');
                await refresh();
              } catch (e) { setStatus(e.message, true); }
            };
            item.append(btn);
          }
          cBox.append(item);
        });
      }

      const rBox = $('pr-requests-list');
      rBox.replaceChildren();
      if (!data.requests?.length) {
        const emptyR = document.createElement('p');
        emptyR.className = 'lg-muted';
        emptyR.style.marginTop = '0.75rem';
        emptyR.textContent = 'Поданных обращений по персональным данным пока нет.';
        rBox.append(emptyR);
      } else {
        (data.requests || []).forEach((r) => {
          const item = document.createElement('div'); item.className = 'lg-item';
          const body = document.createElement('div'); body.className = 'lg-item-body';
          const strong = document.createElement('strong');
          const typeLabel = REQUEST_TYPE_LABELS[r.request_type] || r.request_type;
          const stLabel = REQUEST_STATUS_LABELS[r.status] || r.status;
          strong.textContent = `${typeLabel} (${r.request_type}) · ${stLabel}`;
          const meta = document.createElement('div'); meta.className = 'lg-muted';
          const dueLabel = r.due_at ? ` · Срок 152-ФЗ: ${fmt(r.due_at)} (${r.deadline_basis || ''})` : '';
          const overdueTag = r.is_overdue ? ' · ⏰ [ПРОСРОЧЕНО]' : (r.is_due_soon ? ' · ⚠️ [СКОРО СРОК]' : '');
          meta.textContent = `${fmt(r.created_at)}${dueLabel}${overdueTag}${r.resolution_note ? ' · ' + r.resolution_note : ''}`;
          body.append(strong, meta); item.append(body); rBox.append(item);
        });
      }

      const sBox = $('pr-sessions-list');
      sBox.replaceChildren();
      if (!data.sessions?.length) {
        const emptyS = document.createElement('p');
        emptyS.className = 'lg-muted';
        emptyS.textContent = 'Активных сессий не найдено.';
        sBox.append(emptyS);
      } else {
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
              catch (e) { setStatus(e.message, true); }
            };
            item.append(btn);
          }
          sBox.append(item);
        });
      }
    } catch (e) { setStatus(e.message, true); }
  }

  document.addEventListener('DOMContentLoaded', () => {
    $('pr-profile-form').onsubmit = async (e) => {
      e.preventDefault();
      try {
        await api('/api/privacy/profile', { method: 'PATCH', body: JSON.stringify({ full_name: $('pr-name').value, grp: $('pr-grp').value }) });
        if (!$('pr-notify').disabled) {
          await api('/api/privacy/preferences', { method: 'PATCH', body: JSON.stringify({ optional_email_notifications: $('pr-notify').checked }) });
        }
        setStatus('Профиль и настройки уведомлений обновлены.');
        await refresh();
      } catch (err) { setStatus(err.message, true); }
    };
    $('pr-grant-consent').onclick = async () => {
      try {
        await api('/api/privacy/consents', {
          method: 'POST',
          body: JSON.stringify({
            doc_key: 'consent',
            purpose: 'personal_data_processing',
            doc_version: curConsentVer,
            doc_sha256: curConsentSha,
          }),
        });
        setStatus('Отдельное согласие ПДн зафиксировано.');
        await refresh();
      } catch (err) { setStatus(err.message, true); }
    };
    $('pr-export-btn').onclick = async () => {
      try {
        const dump = await api('/api/privacy/export');
        const blob = new Blob([JSON.stringify(dump, null, 2)], { type: 'application/json;charset=utf-8' });
        const a = document.createElement('a');
        a.href = URL.createObjectURL(blob); a.download = 'geoatlas-personal-data.json'; a.click();
        URL.revokeObjectURL(a.href);
      } catch (err) { setStatus(err.message, true); }
    };
    $('pr-request-form').onsubmit = async (e) => {
      e.preventDefault();
      try {
        await api('/api/privacy/requests', { method: 'POST', body: JSON.stringify({ request_type: $('pr-req-type').value, note: $('pr-req-note').value }) });
        $('pr-req-note').value = '';
        setStatus('Обращение зарегистрировано для рассмотрения оператором.');
        await refresh();
      } catch (err) { setStatus(err.message, true); }
    };
    $('pr-revoke-others').onclick = async () => {
      try {
        const res = await api('/api/privacy/sessions/revoke-others', { method: 'POST', body: '{}' });
        setStatus(`Завершено других сессий: ${res.revoked_count}`);
        await refresh();
      } catch (err) { setStatus(err.message, true); }
    };
    refresh();
  });
})();
