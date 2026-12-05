(function () {
  'use strict';
  const $ = (id) => document.getElementById(id);

  function routeKey() {
    const seg = location.pathname.replace(/\/+$/, '').split('/').pop() || 'legal';
    return ['privacy', 'terms', 'consent', 'cookies', 'licenses', 'legal'].includes(seg) ? seg : 'legal';
  }

  async function init() {
    const key = routeKey();
    document.querySelectorAll('.lg-tabs a').forEach((a) => a.classList.toggle('active', a.dataset.doc === key));
    try {
      const res = await fetch('/api/legal/documents', { cache: 'no-store' });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || 'Не удалось загрузить документы');
      const doc = (data.documents || []).find((d) => d.doc_key === key) || data.documents?.[0];
      if (!doc) return;
      document.title = `${doc.title} — GeoAtlas`;
      $('lg-title').textContent = doc.title;
      const banner = $('lg-status-banner');
      const approved = data.status === 'approved';
      banner.classList.toggle('approved', approved);
      banner.textContent = approved
        ? `Документ утверждён оператором: ${data.operator?.operator_name || ''}`
        : 'Статус: ЧЕРНОВИК / ПРОЕКТ ДОКУМЕНТА. Не является официально утверждённым актом ЮФУ до согласования с Отделом защиты персональных данных и юридической службой.';
      $('lg-badge').textContent = `Версия ${doc.version} · ${doc.status_label}`;
      $('lg-hash').textContent = `SHA-256: ${String(doc.sha256 || '').slice(0, 16)}…`;
      $('lg-summary').textContent = doc.summary || '';

      const secBox = $('lg-sections');
      secBox.replaceChildren();
      (doc.sections || []).forEach((s) => {
        const div = document.createElement('section');
        div.className = 'lg-sec';
        const h2 = document.createElement('h2'); h2.textContent = s.heading;
        const p = document.createElement('p'); p.textContent = s.body;
        div.append(h2, p);
        secBox.append(div);
      });

      const op = data.operator || {};
      $('lg-operator-box').textContent = `Оператор: ${op.operator_name || '—'} · Контакт: ${op.operator_email || '—'} · Адрес: ${op.operator_address || '—'}`;
    } catch (e) {
      $('lg-status-banner').textContent = e.message;
    }
  }

  document.addEventListener('DOMContentLoaded', init);
})();
