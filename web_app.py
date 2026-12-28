"""Client-side SaaS web application script for TaskWidget Offline.

100% vanilla ES2020 JavaScript with inline Lucide-style SVG icons, zero external
dependencies, full keyboard accessibility, Light/Dark theme persistence, SSE live
sync, and complete RBAC + 2-stage workflow coverage.
"""

APP_JS = r"""(() => {
  'use strict';

  // =========================================================================
  // Icons (Lucide-style crisp 1.75px stroke inline SVGs)
  // =========================================================================
  const I = {
    logo: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M9 11l3 3L22 4"/><path d="M21 12v7a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11"/></svg>',
    dashboard: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="3" width="7" height="9" rx="1.5"/><rect x="14" y="3" width="7" height="5" rx="1.5"/><rect x="14" y="12" width="7" height="9" rx="1.5"/><rect x="3" y="16" width="7" height="5" rx="1.5"/></svg>',
    tasks: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round"><path d="M9 11l3 3L22 4"/><path d="M21 12v7a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11"/></svg>',
    calendar: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="4" width="18" height="18" rx="2"/><line x1="16" y1="2" x2="16" y2="6"/><line x1="8" y1="2" x2="8" y2="6"/><line x1="3" y1="10" x2="21" y2="10"/></svg>',
    upload: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="17 8 12 3 7 8"/><line x1="12" y1="3" x2="12" y2="15"/></svg>',
    users: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round"><path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M22 21v-2a4 4 0 0 0-3-3.87"/><path d="M16 3.13a4 4 0 0 1 0 7.75"/></svg>',
    plus: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><line x1="12" y1="5" x2="12" y2="19"/><line x1="5" y1="12" x2="19" y2="12"/></svg>',
    search: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round"><circle cx="11" cy="11" r="8"/><line x1="21" y1="21" x2="16.65" y2="16.65"/></svg>',
    sun: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M6.34 17.66l-1.41 1.41M19.07 4.93l-1.41 1.41"/></svg>',
    moon: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round"><path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"/></svg>',
    logout: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round"><path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4"/><polyline points="16 17 21 12 16 7"/><line x1="21" y1="12" x2="9" y2="12"/></svg>',
    menu: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><line x1="3" y1="6" x2="21" y2="6"/><line x1="3" y1="12" x2="21" y2="12"/><line x1="3" y1="18" x2="21" y2="18"/></svg>',
    close: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/></svg>',
    table: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="3" width="18" height="18" rx="2"/><line x1="3" y1="9" x2="21" y2="9"/><line x1="3" y1="15" x2="21" y2="15"/><line x1="9" y1="9" x2="9" y2="21"/></svg>',
    grid: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/></svg>',
    message: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round"><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/></svg>',
    clock: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/></svg>',
    alert: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"/><line x1="12" y1="8" x2="12" y2="12"/><line x1="12" y1="16" x2="12.01" y2="16"/></svg>',
    check: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="20 6 9 17 4 12"/></svg>',
    play: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round"><polygon points="6 4 20 12 6 20 6 4"/></svg>',
    send: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round"><line x1="22" y1="2" x2="11" y2="13"/><polygon points="22 2 15 22 11 13 2 9 22 2"/></svg>',
    rotate: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round"><polyline points="1 4 1 10 7 10"/><path d="M3.51 15a9 9 0 1 0 2.13-9.36L1 10"/></svg>',
    edit: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round"><path d="M11 4H4a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-7"/><path d="M18.5 2.5a2.121 2.121 0 0 1 3 3L12 15l-4 1 1-4 9.5-9.5z"/></svg>',
    trash: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round"><polyline points="3 6 5 6 21 6"/><path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/><path d="M10 11v6"/><path d="M14 11v6"/><path d="M9 6V4a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v2"/></svg>',
    lock: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="11" width="18" height="11" rx="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/></svg>',
    eye: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round"><path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"/><circle cx="12" cy="12" r="3"/></svg>',
    eyeOff: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round"><path d="M17.94 17.94A10.07 10.07 0 0 1 12 20c-7 0-11-8-11-8a18.45 18.45 0 0 1 5.06-5.94"/><path d="M9.9 4.24A9.12 9.12 0 0 1 12 4c7 0 11 8 11 8a18.5 18.5 0 0 1-2.16 3.19"/><line x1="1" y1="1" x2="23" y2="23"/></svg>',
    building: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round"><rect x="4" y="2" width="16" height="20" rx="2"/><line x1="9" y1="22" x2="9" y2="18"/><line x1="15" y1="22" x2="15" y2="18"/><line x1="8" y1="6" x2="10" y2="6"/><line x1="14" y1="6" x2="16" y2="6"/><line x1="8" y1="10" x2="10" y2="10"/><line x1="14" y1="10" x2="16" y2="10"/><line x1="8" y1="14" x2="10" y2="14"/><line x1="14" y1="14" x2="16" y2="14"/></svg>',
    chevLeft: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="15 18 9 12 15 6"/></svg>',
    chevRight: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="9 18 15 12 9 6"/></svg>',
    refresh: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round"><polyline points="23 4 23 10 17 10"/><path d="M20.49 15a9 9 0 1 1-2.12-9.36L23 10"/></svg>',
    file: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/></svg>',
    paperclip: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round"><path d="M21.44 11.05l-9.19 9.19a6 6 0 0 1-8.49-8.49l9.19-9.19a4 4 0 0 1 5.66 5.66l-9.2 9.19a2 2 0 0 1-2.83-2.83l8.49-8.48"/></svg>',
    download: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" y1="15" x2="12" y2="3"/></svg>',
    archive: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round"><polyline points="21 8 21 21 3 21 3 8"/><rect x="1" y="3" width="22" height="5"/><line x1="10" y1="12" x2="14" y2="12"/></svg>',
    barChart: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round"><line x1="18" y1="20" x2="18" y2="10"/><line x1="12" y1="20" x2="12" y2="4"/><line x1="6" y1="20" x2="6" y2="14"/></svg>',
    database: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round"><ellipse cx="12" cy="5" rx="9" ry="3"/><path d="M21 12c0 1.66-4 3-9 3s-9-1.34-9-3"/><path d="M3 5v14c0 1.66 4 3 9 3s9-1.34 9-3V5"/></svg>',
  };

  const ROLE_LABELS = {
    employee: 'Сотрудник',
    dept_head: 'Начальник отдела',
    unit_head: 'Руководитель подразделения',
    admin: 'Администратор',
  };

  const ACTION_LABELS = {
    created: 'Создано',
    start: 'Взято в работу',
    submit: 'Сдано на проверку',
    accept: 'Принято',
    return: 'Возвращено на доработку',
    reopen: 'Открыто заново',
    edited: 'Изменено',
    imported: 'Импорт из Word',
    archived: 'Перемещено в архив',
    restored: 'Восстановлено из архива',
    reschedule_requested: 'Запрошен перенос срока',
    reschedule_approved: 'Перенос срока согласован',
    reschedule_rejected: 'Перенос срока отклонён',
    plan_updated: 'Обновлено по плану',
    plan_bound: 'Привязано к плану',
  };

  const MONTHS_RU = [
    'Январь', 'Февраль', 'Март', 'Апрель', 'Май', 'Июнь',
    'Июль', 'Август', 'Сентябрь', 'Октябрь', 'Ноябрь', 'Декабрь',
  ];

  // =========================================================================
  // Application State
  // =========================================================================
  // Remove legacy script-readable session tokens after upgrading.
  localStorage.removeItem('tw_token');
  sessionStorage.removeItem('tw_token');
  const savedTheme = localStorage.getItem('tw_theme');
  const state = {
    theme: ['light', 'dark'].includes(savedTheme) ? savedTheme : (window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light'),
    user: null,
    tasks: [],
    archivedTasks: [],
    archivedLoaded: false,
    users: [],
    departments: [],
    loading: false,
    error: '',
    sseConnected: false,
    sseSource: null,
    onlineCount: Number(document.body.dataset.online || 0),
    page: 'dashboard', // dashboard | tasks | calendar | import | reports | admin
    taskView: localStorage.getItem('tw_view') || 'table', // table | cards
    taskPage: 0, pageKey: '',
    filterStatus: 'all', // all | open | in_progress | review | returned | overdue | done | unbound
    filterScope: 'all', // all | mine | personal | archived
    filterAssignee: '',
    sortBy: 'date_asc', // date_asc | date_desc | status | title
    search: '',
    userSearch: '',
    sidebarOpen: false,
    selectedTaskId: null,
    drawerJustOpened: false,
    drawerTab: 'comments', // comments | files | history
    commentSending: false,
    commentCooldownUntil: 0,
    commentCooldownTimer: null,
    taskHistory: [],
    historyLoading: false,
    attBusy: false,
    calYear: new Date().getFullYear(),
    calMonth: new Date().getMonth(),
    calSelectedDate: todayIso(),
    importFile: null,
    importPlanName: 'План работы',
    importPeriod: '',
    importDeptId: '',
    importPreview: null,
    importResult: null,
    importErrorDetails: null,
    importBusy: false,
    reportDateFrom: '',
    reportDateTo: '',
    reportIncludeArchived: false,
    reportBusy: false,
    backupBusy: false,
    modal: null, // { type, ... }
  };

  // =========================================================================
  // Utilities
  // =========================================================================
  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({
      '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
    }[c]));
  }

  function todayIso() {
    const d = new Date();
    const y = d.getFullYear();
    const m = String(d.getMonth() + 1).padStart(2, '0');
    const day = String(d.getDate()).padStart(2, '0');
    return `${y}-${m}-${day}`;
  }

  function formatDate(iso) {
    if (!iso || iso.length < 10) return '—';
    const [y, m, d] = iso.slice(0, 10).split('-');
    if (!y || !m || !d) return iso;
    return `${d}.${m}.${y}`;
  }

  function formatBytes(n) {
    const b = Number(n || 0);
    if (b < 1024) return `${b} Б`;
    if (b < 1024 * 1024) return `${(b / 1024).toFixed(1)} КБ`;
    return `${(b / (1024 * 1024)).toFixed(1)} МБ`;
  }

  function findTaskById(id) {
    return state.tasks.find((x) => x.id === id) || state.archivedTasks.find((x) => x.id === id) || null;
  }

  function initials(name) {
    const parts = String(name || '?').trim().split(/\s+/).filter(Boolean);
    if (parts.length >= 2) return (parts[0][0] + parts[1][0]).toUpperCase();
    return String(name || '?').slice(0, 2).toUpperCase();
  }

  function isOverdue(t) {
    return !t.done && Boolean(t.date) && t.date < todayIso();
  }

  function taskStatusInfo(t) {
    if (t.done) {
      return { key: 'done', label: t.accepted ? 'Принято' : 'Выполнено', cls: 'badge-success' };
    }
    if (t.review) {
      const stage = t.review_stage === 'unit_head' ? 'На проверке (рук.)' : 'На проверке (отдел)';
      return { key: 'review', label: stage, cls: 'badge-warning' };
    }
    if (t.returned) {
      return { key: 'returned', label: 'На доработке', cls: 'badge-danger' };
    }
    if (t.in_progress) {
      return { key: 'in_progress', label: 'В работе', cls: 'badge-info' };
    }
    return { key: 'open', label: 'Новое', cls: 'badge-neutral' };
  }

  function isManager(u = state.user) {
    return u && ['dept_head', 'unit_head', 'admin'].includes(u.role);
  }

  function isAdminOrUnit(u = state.user) {
    return u && ['unit_head', 'admin'].includes(u.role);
  }

  function canReviewTask(t, u = state.user) {
    if (!u || !t.review || t.done) return false;
    const stage = t.review_stage || 'dept_head';
    if (u.role === 'admin') return true;
    if (stage === 'unit_head') return u.role === 'unit_head';
    if (stage === 'dept_head') return u.role === 'dept_head' || u.role === 'unit_head';
    return false;
  }

  function canEditOrDelete(t, u = state.user) {
    if (!u) return false;
    if (t.is_personal) return t.owner_id === u.id;
    if (u.role === 'unit_head' || u.role === 'admin') return true;
    if (u.role === 'dept_head') {
      if (t.direct_from_unit_head) return false;
      return t.department_id === u.department_id || t.assignee_id === u.id || t.created_by_id === u.id;
    }
    return false;
  }

  function isSharedAssigneeText(txt) {
    const raw = String(txt || '').trim().toLowerCase().replace(/ё/g, 'е');
    const norm = raw.replace(/[^a-zа-я0-9]+/g, ' ').trim();
    return (
      ['все', 'все сотрудники', 'общая', 'отдел', 'всему подразделению', 'всем'].includes(norm)
      || norm.startsWith('отдел ')
      || norm.startsWith('подразделение ')
      || norm.startsWith('все сотрудники')
      || raw.startsWith('отдел:')
      || raw.startsWith('подразделение:')
      || raw.startsWith('все (')
      || raw.startsWith('всем (')
    );
  }

  function renderCommentsHtml(questions) {
    if (!questions || questions.length === 0) {
      return '<p class="field-hint" style="margin:6px 0;">Сообщений пока нет. Напишите уточнение или комментарий ниже.</p>';
    }
    return questions.map((m) => `
      <div class="comment-item ${m.is_admin ? 'manager' : ''}">
        <div class="comment-head">
          <span class="comment-author">${esc(m.author)}</span>
          <span class="comment-time tabular">${esc(m.created_at || '')}</span>
        </div>
        <div class="comment-text">${esc(m.text)}</div>
      </div>
    `).join('');
  }

  function syncCommentCooldownBtn() {
    const btn = document.getElementById('commentSubmitBtn');
    if (!btn) return;
    const rem = state.commentCooldownUntil - Date.now();
    if (state.commentSending) {
      btn.disabled = true;
      btn.textContent = 'Отправка...';
    } else if (rem > 50) {
      const sec = Math.max(1, Math.ceil(rem / 1000));
      btn.disabled = true;
      btn.innerHTML = `${I.send}<span>Ждите (${sec}с)</span>`;
    } else {
      btn.disabled = false;
      btn.innerHTML = `${I.send}<span>Отправить</span>`;
      if (state.commentCooldownTimer) {
        clearInterval(state.commentCooldownTimer);
        state.commentCooldownTimer = null;
      }
    }
  }

  function startCommentCooldown(seconds = 3) {
    state.commentCooldownUntil = Date.now() + seconds * 1000;
    if (state.commentCooldownTimer) clearInterval(state.commentCooldownTimer);
    syncCommentCooldownBtn();
    state.commentCooldownTimer = setInterval(syncCommentCooldownBtn, 250);
  }

  function replaceLocalTask(original, changes) {
    for (const key of ['tasks', 'archivedTasks']) {
      const index = state[key].indexOf(original);
      if (index < 0) continue;
      const next = state[key].slice();
      next[index] = { ...original, ...changes };
      state[key] = next;
      return next[index];
    }
    return null;
  }

  function markTaskRead(taskId) {
    const t = findTaskById(taskId);
    if (!t || !(Number(t.unread_count || 0) > 0)) return;
    replaceLocalTask(t, { unread_count: 0 });
    api(`/api/tasks/${encodeURIComponent(taskId)}/read`, { method: 'POST' }).catch(() => {});
  }

  function patchOpenDrawerInPlace(task) {
    if (!task || state.selectedTaskId !== task.id) return false;
    if (!document.getElementById('drawerBackdrop')) return false;
    const qs = task.questions || [];
    const atts = task.attachments || [];
    const unread = Number(task.unread_count || 0);
    const tabC = document.getElementById('drawerTabComments');
    if (tabC) {
      tabC.innerHTML = `Обсуждение (${qs.length})${unread > 0 ? ` <span class="badge-unread" style="margin-left:4px;">+${unread}</span>` : ''}`;
    }
    const tabF = document.getElementById('drawerTabFiles');
    if (tabF) tabF.textContent = `Файлы (${atts.length})`;
    const listEl = document.getElementById('drawerCommentsList');
    if (state.drawerTab === 'comments' && listEl) {
      const bodyEl = listEl.closest('.drawer-body');
      const nearBottom = bodyEl && bodyEl.scrollHeight - bodyEl.scrollTop - bodyEl.clientHeight < 48;
      listEl.innerHTML = renderCommentsHtml(qs);
      if (nearBottom) bodyEl.scrollTop = bodyEl.scrollHeight;
      return true;
    }
    return false;
  }

  function canStartOrSubmit(t, u = state.user) {
    if (!u || t.done || t.review || t.archived) return false;
    if (t.is_personal) return t.owner_id === u.id;
    const isCo = Array.isArray(t.coassignee_ids) && t.coassignee_ids.includes(u.id);
    if (u.role === 'employee') return t.assignee_id === null || t.assignee_id === u.id || isCo;
    return true;
  }

  async function downloadBlob(url, fallbackName) {
    const headers = webRequestHeaders();
    const res = await fetch(url, { headers, credentials: 'same-origin', redirect: 'error' });
    if (!res.ok) {
      let msg = `Ошибка скачивания (${res.status})`;
      try { const d = await res.json(); if (d && d.detail) msg = d.detail; } catch (_) {}
      throw new Error(msg);
    }
    const blob = await res.blob();
    let filename = fallbackName || 'download';
    const cd = res.headers.get('content-disposition') || '';
    const mStar = cd.match(/filename\*=UTF-8''([^;]+)/i);
    const mPlain = cd.match(/filename="([^"]+)"/i);
    if (mStar) filename = decodeURIComponent(mStar[1]);
    else if (mPlain) filename = mPlain[1];
    const objUrl = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = objUrl;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(objUrl), 2000);
  }

  function themeActionLabel() {
    return state.theme === 'dark' ? 'Переключить на светлую тему' : 'Переключить на тёмную тему';
  }

  function themeToggleContent(full = false, iconOnly = false) {
    const icon = state.theme === 'dark' ? I.sun : I.moon;
    const label = state.theme === 'dark' ? 'Светлая' : 'Тёмная';
    return icon + (iconOnly ? '' : `<span>${label}${full ? ' тема' : ''}</span>`);
  }

  function applyTheme(theme, persist = true) {
    state.theme = theme === 'dark' ? 'dark' : 'light';
    document.documentElement.setAttribute('data-theme', state.theme);
    if (persist) localStorage.setItem('tw_theme', state.theme);
    // CSS tokens update the whole document. Never destroy form contents, file inputs,
    // keyboard focus or open dialogs merely because the user changes appearance.
    document.querySelectorAll('[data-action="toggle-theme"]').forEach((button) => {
      button.setAttribute('aria-label', themeActionLabel());
      button.title = themeActionLabel();
      button.innerHTML = themeToggleContent(Boolean(button.closest('.auth-topbar')), button.classList.contains('theme-quick'));
    });
  }

  function toggleTheme() {
    applyTheme(state.theme === 'dark' ? 'light' : 'dark');
  }

  // =========================================================================
  // Toast Notifications
  // =========================================================================
  function toast(message, type = 'info') {
    const container = document.getElementById('toasts');
    if (!container) return;
    const el = document.createElement('div');
    el.className = `toast ${type}`;
    el.setAttribute('role', 'status');
    const icon = type === 'success' ? I.check : type === 'error' ? I.alert : I.message;
    el.innerHTML = `<span style="color:var(--${type === 'error' ? 'danger' : type === 'success' ? 'success' : 'accent'});flex-shrink:0;display:inline-flex;margin-top:1px">${icon}</span><div style="flex:1;min-width:0">${esc(message)}</div>`;
    container.appendChild(el);
    setTimeout(() => {
      el.style.opacity = '0';
      el.style.transform = 'translateY(6px)';
      el.style.transition = 'opacity 180ms ease, transform 180ms ease';
      setTimeout(() => el.remove(), 200);
    }, 3800);
  }

  // =========================================================================
  // HTTP & SSE API Layer
  // =========================================================================
  function webRequestHeaders(extra = {}) {
    const headers = Object.assign({}, extra, { 'X-Poryadok-Web': '1' });
    if (state.user) headers['X-Poryadok-User'] = String(state.user.id);
    return headers;
  }

  async function api(path, opts = {}) {
    const headers = webRequestHeaders(opts.headers || {});
    if (opts.json !== undefined) {
      headers['Content-Type'] = 'application/json';
      opts.body = JSON.stringify(opts.json);
    }
    const res = await fetch(path, { method: opts.method || 'GET', headers, body: opts.body, credentials: 'same-origin', redirect: 'error' });
    let data = null;
    const ct = res.headers.get('content-type') || '';
    if (ct.includes('application/json')) {
      data = await res.json().catch(() => null);
    } else {
      data = await res.text().catch(() => '');
    }
    if (res.status === 401 && path !== '/api/login') {
      clearSession();
      throw new Error((data && data.detail) || 'Сессия истекла, войдите снова');
    }
    if (!res.ok) {
      throw new Error((data && data.detail) || `Ошибка запроса (${res.status})`);
    }
    return data;
  }

  function clearSession() {
    closeSSE();
    clearTimeout(searchTimer);
    state.page = 'dashboard';
    state.search = state.userSearch = state.filterAssignee = '';
    state.filterScope = state.filterStatus = 'all';
    state.taskPage = 0;
    state.sidebarOpen = false;
    state.taskHistory = [];
    state.importFile = state.importPreview = state.importResult = state.clientUpdate = null;
    state.importErrorDetails = null;
    state.error = '';
    state.loading = false;
    resetMetrics();
    state.user = null;
    state.tasks = [];
    state.archivedTasks = [];
    state.archivedLoaded = false;
    state.users = [];
    state.departments = [];
    state.selectedTaskId = null;
    state.modal = null;
    localStorage.removeItem('tw_token');
    sessionStorage.removeItem('tw_token');
    render();
  }

  function closeSSE() {
    if (state.sseSource) {
      state.sseSource.close();
      state.sseSource = null;
    }
    state.sseConnected = false;
  }

  function connectSSE(onFirst) {
    closeSSE();
    if (!state.user || typeof EventSource === 'undefined') return;
    const url = '/api/events?only_mine=false&delta=1';
    let snapshot = null;
    const es = new EventSource(url);
    state.sseSource = es;

    // A connected socket can still be waiting for its initial snapshot.
    es.onopen = () => { if (es !== state.sseSource) es.close(); };
    es.onmessage = (ev) => {
      try {
        if (state.sseSource !== es) return;
        const payload = JSON.parse(ev.data);
        if (payload.user && state.user && payload.user.id !== state.user.id) {
          es.close();
          location.reload();
          return;
        }
        const previous = snapshot;
        snapshot = reconstructSseTasks(snapshot, payload);
        state.sseConnected = true;
        updateLiveBadge();
        if (onFirst) {
          const accept = onFirst;
          onFirst = null;
          if (accept(snapshot)) return;
        }
        // UI writes use copy-on-write. An unchanged delta need not scan the view.
        const unchanged = payload.type === 'delta' && !payload.changed.length &&
          !payload.removed.length && !payload.order && state.tasks === previous;
        applySsePayload({ ...payload, tasks: snapshot }, unchanged);
      } catch (_) {
        es.close();
        state.sseConnected = false;
        updateLiveBadge();
        setTimeout(() => { if (state.user && state.sseSource === es) connectSSE(); }, 500);
      }
    };
    es.onerror = () => {
      if (state.sseSource !== es) return;
      snapshot = null;
      state.sseConnected = false;
      updateLiveBadge();
      // A revoked/expired cookie can make EventSource stop reconnecting.
      if (state.user) api('/api/me').catch(() => {});
    };
  }

  function reconstructSseTasks(previous, payload) {
    if (payload.type !== 'delta') {
      if (!Array.isArray(payload.tasks)) throw new Error('Missing SSE snapshot');
      return payload.tasks;
    }
    if (!Array.isArray(previous) || !Array.isArray(payload.changed) || !Array.isArray(payload.removed)) {
      throw new Error('Missing SSE delta base');
    }
    if (!payload.changed.length && !payload.removed.length && !payload.order &&
        (payload.total_visible === undefined || payload.total_visible === previous.length)) return previous;
    const tasks = new Map(previous.map(t => [t.id, t]));
    for (const id of payload.removed) {
      if (!tasks.delete(id)) throw new Error('Unknown SSE deletion');
    }
    for (const task of payload.changed) tasks.set(task.id, task);
    const order = payload.order || Array.from(tasks.keys());
    if (order.length !== tasks.size || new Set(order).size !== tasks.size || order.some(id => !tasks.has(id)) ||
        (payload.total_visible !== undefined && payload.total_visible !== tasks.size)) {
      throw new Error('Invalid SSE delta ordering');
    }
    return order.map(id => tasks.get(id));
  }

  function applySsePayload(payload, unchanged = false) {
    if (!payload || !Array.isArray(payload.tasks)) return;
    if (payload.user && state.user && payload.user.id !== state.user.id) { location.reload(); return; }
    // Broadcasts can carry an unchanged view for this user. Do not disturb live controls.
    const needsRender = state.loading || Boolean(state.error) ||
      (!unchanged && (state.tasks.length !== payload.tasks.length ||
        payload.tasks.some((task, i) => task !== state.tasks[i] &&
          (payload.type === 'delta' || JSON.stringify(task) !== JSON.stringify(state.tasks[i])))));
    state.tasks = payload.tasks;
    state.loading = false;
    state.error = '';
    if (payload.event && payload.event.kind) handleSseEvent(payload.event);
    if (state.modal || !needsRender) return;
    if (state.page === 'server' && !state.selectedTaskId) {
      // The metrics timer owns this panel. Refresh navigation without resetting it.
      const nav = document.querySelector('.sidebar-nav [data-nav="tasks"]');
      if (nav) {
        const stats = computeStats(state.tasks);
        const count = stats.unreadMsgs || (stats.total - stats.done);
        const old = nav.querySelector('.nav-count');
        if (old) old.remove();
        if (count) {
          const badge = document.createElement('span');
          badge.className = 'nav-count tabular' + (stats.unreadMsgs ? ' unread' : '');
          badge.textContent = String(count);
          if (stats.unreadMsgs) badge.title = 'Непрочитанные сообщения';
          nav.appendChild(badge);
        }
      }
      return;
    }
    const openTask = state.selectedTaskId && findTaskById(state.selectedTaskId);
    if (openTask && state.drawerTab === 'comments' && payload.event &&
        payload.event.kind === 'question_added' && payload.event.task_id === openTask.id) {
      markTaskRead(openTask.id);
    }
    renderLiveUpdate();
  }

  function renderLiveUpdate() {
    const root = document.getElementById('app');
    const active = document.activeElement;
    const hasFocus = active && root && root.contains(active);
    // Match controls by stable identity, not their position in reordered task lists.
    const keys = hasFocus ? Array.from(active.attributes).filter((a) =>
      a.name.startsWith('data-') || a.name === 'aria-label') : [];
    const selection = hasFocus && typeof active.selectionStart === 'number'
      ? [active.selectionStart, active.selectionEnd, active.selectionDirection] : null;
    const drafts = ['commentInput', 'drawerCompletionRef'].map((id) => document.getElementById(id))
      .filter((el) => el && el.value !== el.defaultValue)
      .map((el) => [el.id, el.value]);
    const scrollX = window.scrollX;
    const scrollY = window.scrollY;
    const drawerBody = document.querySelector('.drawer-body');
    const drawerScroll = drawerBody ? drawerBody.scrollTop : 0;
    const table = document.querySelector('.table-wrap');
    const tableScroll = table ? table.scrollLeft : 0;

    state.drawerJustOpened = false;
    if (state.page === 'tasks' && !state.selectedTaskId && patchTaskList()) return;
    render();
    for (const [id, value] of drafts) {
      const el = document.getElementById(id);
      if (el) el.value = value; // Preserve even a deliberately cleared completion reference.
    }
    if (hasFocus) {
      let el = active.id ? document.getElementById(active.id) : null;
      if (!el && keys.length) {
        const matches = Array.from(root.querySelectorAll(active.tagName)).filter((candidate) =>
          keys.every((a) => candidate.getAttribute(a.name) === a.value));
        if (matches.length === 1) el = matches[0];
      }
      if (el && !el.disabled) {
        el.focus({ preventScroll: true });
        if (selection && typeof el.selectionStart === 'number') el.setSelectionRange(...selection);
      }
    }
    const newDrawerBody = document.querySelector('.drawer-body');
    if (newDrawerBody && drawerBody) newDrawerBody.scrollTop = drawerScroll;
    const newTable = document.querySelector('.table-wrap');
    if (newTable && table) newTable.scrollLeft = tableScroll;
    window.scrollTo(scrollX, scrollY);
  }

  function handleSseEvent(ev) {
    if (ev.kind === 'question_added' && ev.author !== (state.user && state.user.full_name)) {
      toast(`Новое сообщение от ${ev.author}: ${String(ev.text || '').slice(0, 60)}`, 'info');
    } else if (ev.kind === 'word_imported') {
      toast(`Импортировано задач из Word: ${ev.added}`, 'success');
    } else if (ev.kind === 'plan_replaced') {
      toast(`План «${ev.plan_name || ''}» (${ev.period || ''}) обновлён: +${ev.added || 0}, в архив ${ev.archived || 0}`, 'success');
    } else if (ev.kind === 'direct_assigned') {
      toast(`Прямое поручение: ${ev.title || ''}`, 'info');
    }
  }

  function updateLiveBadge() {
    const dot = document.getElementById('liveDot');
    const txt = document.getElementById('liveText');
    if (dot) dot.className = 'live-dot' + (state.sseConnected ? '' : ' offline');
    if (txt) txt.textContent = state.sseConnected ? 'В сети • SSE' : 'Переподключение...';
  }

  // Use the initial SSE payload as the first read. Keep HTTP fallback for
  // older browsers, proxy buffering or an unavailable event stream.
  function initialTasks(actor) {
    if (typeof EventSource === 'undefined') return api('/api/tasks?only_mine=false');
    return new Promise((resolve, reject) => {
      let waiting = true;
      const fallback = () => {
        waiting = false;
        if (state.user !== actor) return resolve([]);
        api('/api/tasks?only_mine=false').then(resolve, reject);
      };
      const timer = setTimeout(fallback, 2500);
      try {
        connectSSE((tasks) => {
          if (!waiting) return false;
          clearTimeout(timer);
          waiting = false;
          resolve(tasks);
          return true;
        });
      } catch (_) {
        clearTimeout(timer);
        fallback();
      }
    });
  }

  async function loadTasks() {
    const actor = state.user;
    const before = state.tasks;
    const tasks = await api('/api/tasks?only_mine=false');
    if (actor !== state.user) return;
    if (state.tasks === before) state.tasks = Array.isArray(tasks) ? tasks : [];
    if (state.archivedLoaded || state.filterScope === 'archived') {
      const arc = await api('/api/tasks?only_mine=false&archived=only');
      if (state.user !== actor) return;
      state.archivedTasks = Array.isArray(arc) ? arc : [];
      state.archivedLoaded = true;
    }
  }

  async function refreshData(initial = false) {
    const actor = state.user;
    const before = state.tasks;
    state.loading = true;
    state.error = '';
    render();
    try {
      const reqs = [
        initial ? initialTasks(actor) : api('/api/tasks?only_mine=false'),
        api('/api/departments'),
        api('/api/users'),
      ];
      const [tasks, departments, users] = await Promise.all(reqs);
      if (state.user !== actor) return;
      if (state.tasks === before) state.tasks = Array.isArray(tasks) ? tasks : [];
      state.departments = Array.isArray(departments) ? departments : [];
      state.users = Array.isArray(users) ? users : [];
      if (state.filterScope === 'archived') {
        const arc = await api('/api/tasks?only_mine=false&archived=only');
        if (state.user !== actor) return;
        state.archivedTasks = Array.isArray(arc) ? arc : [];
        state.archivedLoaded = true;
      }
      state.loading = false;
    } catch (err) {
      if (state.user !== actor) return;
      state.loading = false;
      state.error = err.message || 'Не удалось загрузить данные';
    }
    render();
  }

  function openServerLink() {
    if (location.hash === '#server' && state.user && state.user.role === 'admin') {
      state.page = 'server';
      render();
      fetchMetrics();
    }
  }

  async function initSession() {
    applyTheme(state.theme);
    try {
      state.user = await api('/api/me');
      await refreshData(true);
      openServerLink();
    } catch (_) {
      clearSession();
    }
  }

  // =========================================================================
  // Computed Stats & Filtering
  // =========================================================================
  function computeStats(tasks) {
    let total = tasks.length;
    let open = 0, inProgress = 0;
    let review = 0;
    let overdue = 0;
    let done = 0;
    let returned = 0;
    let unbound = 0;
    let unreadMsgs = 0;
    let unreadTasks = 0;
    for (const t of tasks) {
      const uc = Number(t.unread_count || 0);
      if (uc > 0) {
        unreadMsgs += uc;
        unreadTasks++;
      }
      if (t.done) {
        done++;
      } else {
        if (isOverdue(t)) overdue++;
        if (t.review) review++;
        else if (t.returned) returned++;
        else if (t.in_progress) inProgress++;
        else open++;
      }
      if (t.needs_binding && !t.done) unbound++;
    }
    const pct = total ? Math.round((done / total) * 100) : 0;
    return { total, open, inProgress, review, overdue, done, returned, unbound, unreadMsgs, unreadTasks, pct };
  }

  async function loadArchivedTasks() {
    const actor = state.user;
    state.loading = true;
    render();
    try {
      const arc = await api('/api/tasks?only_mine=false&archived=only');
      if (state.user !== actor) return;
      state.archivedTasks = Array.isArray(arc) ? arc : [];
      state.archivedLoaded = true;
    } catch (err) {
      if (state.user === actor) toast(err.message, 'error');
    } finally {
      if (state.user === actor) {
        state.loading = false;
        render();
      }
    }
  }

  function scopedTasks() {
    const q = state.search.trim().toLowerCase();
    const source = state.filterScope === 'archived' ? state.archivedTasks : state.tasks;
    return source.filter((t) => {
      if (state.filterScope === 'mine' && !t.is_mine) return false;
      if (state.filterScope === 'personal' && !t.is_personal) return false;
      if (state.filterAssignee && String(t.assignee_id || '') !== state.filterAssignee) return false;

      if (q) {
        const hay = `${t.title} ${t.assignee} ${(t.coassignees || []).join(' ')} ${t.project} ${t.tag} ${t.created_by}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }

  function getFilteredTasks(scoped = scopedTasks()) {
    const list = scoped.filter((t) => {
      switch (state.filterStatus) {
        case 'all': return true;
        case 'overdue': return isOverdue(t);
        case 'unread': return Number(t.unread_count || 0) > 0;
        case 'unbound': return t.needs_binding && !t.done;
        default: return taskStatusInfo(t).key === state.filterStatus;
      }
    });
    list.sort((a, b) => {
      if (state.sortBy === 'date_asc') return (a.date || '9999').localeCompare(b.date || '9999');
      if (state.sortBy === 'date_desc') return (b.date || '').localeCompare(a.date || '');
      if (state.sortBy === 'title') return (a.title || '').localeCompare(b.title || '', 'ru');
      if (state.sortBy === 'status') {
        const rank = (x) => (x.done ? 5 : isOverdue(x) ? 0 : x.returned ? 1 : x.review ? 2 : x.in_progress ? 3 : 4);
        return rank(a) - rank(b);
      }
      return 0;
    });
    return list;
  }

  // =========================================================================
  // Actions
  // =========================================================================
  async function handleLogin(ev) {
    ev.preventDefault();
    const form = ev.target;
    const login = form.login.value.trim();
    const password = form.password.value;
    const remember = form.remember.checked;
    const errEl = document.getElementById('loginErr');
    const btn = form.querySelector('button[type="submit"]');

    if (!login || !password) {
      if (errEl) { errEl.textContent = 'Введите логин и пароль'; errEl.classList.remove('hidden'); }
      return;
    }
    btn.disabled = true;
    btn.textContent = 'Вход...';
    try {
      const data = await api('/api/login', { method: 'POST', json: { login, password, remember } });
      state.user = data.user;
      localStorage.setItem('tw_session_change', String(Date.now()));
      await refreshData(true);
      openServerLink();
      toast(`Добро пожаловать, ${state.user.full_name}`, 'success');
    } catch (err) {
      if (errEl) {
        errEl.innerHTML = `${I.alert}<span>${esc(err.message || 'Ошибка входа')}</span>`;
        errEl.classList.remove('hidden');
      }
      btn.disabled = false;
      btn.textContent = 'Войти в систему';
    }
  }

  async function handleLogout() {
    try { await api('/api/logout', { method: 'POST' }); } catch (err) {
      if (state.user) { toast(err.message || 'Не удалось выйти: нет связи с сервером', 'error'); return; }
    }
    clearSession();
    localStorage.setItem('tw_session_change', String(Date.now()));
    toast('Вы вышли из системы', 'info');
  }

  async function runWorkflowAction(taskId, action, reason = '', newDate = '', completionRef = undefined) {
    try {
      const actor = state.user;
      const original = findTaskById(taskId);
      const body = { action };
      if (reason) body.reason = reason;
      if (newDate) body.new_date = newDate;
      if (completionRef !== undefined) body.completion_ref = completionRef;
      const updated = await api(`/api/tasks/${encodeURIComponent(taskId)}`, { method: 'PATCH', json: body });
      if (state.user !== actor) return;
      if (action === 'restore' && original && state.archivedTasks.includes(original)) {
        state.archivedTasks = state.archivedTasks.filter((t) => t.id !== updated.id);
        if (!state.tasks.some((t) => t.id === updated.id)) state.tasks = [updated, ...state.tasks];
      } else {
        if (original && original.id === updated.id) replaceLocalTask(original, updated);
      }
      const labels = {
        start: 'Поручение взято в работу',
        submit: updated.done ? 'Задача завершена' : 'Сдано на проверку',
        accept: updated.done ? 'Поручение принято окончательно' : 'Передано руководителю подразделения',
        return: 'Возвращено на доработку',
        reopen: 'Поручение открыто заново',
        restore: 'Поручение восстановлено из архива',
        request_reschedule: updated.requested_date ? 'Запрос переноса срока отправлен' : 'Срок перенесён',
        approve_reschedule: 'Перенос срока согласован',
        reject_reschedule: 'Запрос переноса отклонён',
      };
      toast(labels[action] || 'Статус обновлён', 'success');
      if (state.selectedTaskId === taskId && state.drawerTab === 'history') {
        loadTaskHistory(taskId);
      }
      render();
    } catch (err) {
      toast(err.message, 'error');
    }
  }

  async function uploadAttachment(taskId, file) {
    if (!file) return;
    state.attBusy = true;
    render();
    try {
      const buf = await file.arrayBuffer();
      const att = await api(`/api/tasks/${encodeURIComponent(taskId)}/attachments`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/octet-stream',
          'X-Filename': encodeURIComponent(file.name),
        },
        body: buf,
      });
      const task = findTaskById(taskId);
      if (task) {
        const list = task.attachments || [];
        if (!list.some((a) => a.id === att.id)) replaceLocalTask(task, { attachments: list.concat([att]) });
      }
      toast(`Файл прикреплён: ${att.original_name}`, 'success');
    } catch (err) {
      toast(err.message, 'error');
    } finally {
      state.attBusy = false;
      render();
    }
  }

  async function deleteAttachment(attId, taskId) {
    try {
      await api(`/api/attachments/${encodeURIComponent(attId)}`, { method: 'DELETE' });
      const task = findTaskById(taskId);
      if (task) {
        replaceLocalTask(task, { attachments: (task.attachments || []).filter((a) => a.id !== attId) });
      }
      toast('Вложение удалено', 'success');
      render();
    } catch (err) {
      toast(err.message, 'error');
    }
  }

  async function exportReport(fmt) {
    state.reportBusy = true;
    render();
    try {
      const qs = new URLSearchParams({ format: fmt });
      if (state.reportMonth) {
        qs.set('month', state.reportMonth);
      } else {
        if (state.reportDateFrom) qs.set('date_from', state.reportDateFrom);
        if (state.reportDateTo) qs.set('date_to', state.reportDateTo);
      }
      if (state.reportIncludeArchived) qs.set('include_archived', 'true');
      await downloadBlob(`/api/reports/export?${qs.toString()}`, `otchet_poryadok_${state.reportMonth || 'all'}.${fmt}`);
      toast(`Отчёт (${fmt.toUpperCase()}) сформирован`, 'success');
    } catch (err) {
      toast(err.message, 'error');
    } finally {
      state.reportBusy = false;
      render();
    }
  }

  async function loadClientUpdateInfo() {
    try {
      state.clientUpdate = await api('/api/client/update');
    } catch (_) {
      state.clientUpdate = null;
    }
  }

  async function uploadClientUpdate(e) {
    e.preventDefault();
    const form = e.target;
    const arch = form.arch.value;
    const version = form.version.value.trim();
    const notes = ''; // Release notes are signed in the package.
    const file = form.exe_file.files && form.exe_file.files[0];
    if (!version || !file) {
      toast('Укажите версию и выберите подписанный ZIP обновления', 'error');
      return;
    }
    state.updateBusy = true;
    render();
    try {
      const qs = new URLSearchParams({ arch, version, notes });
      const res = await fetch(`/api/admin/client-update?${qs.toString()}`, {
        method: 'POST',
        credentials: 'same-origin',
        redirect: 'error',
        headers: webRequestHeaders({ 'Content-Type': 'application/octet-stream' }),
        body: file,
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || `Ошибка ${res.status}`);
      await loadClientUpdateInfo();
      toast(`Обновление v${version} (${arch}) загружено на сервер`, 'success');
    } catch (err) {
      toast(err.message, 'error');
    } finally {
      state.updateBusy = false;
      render();
    }
  }

  async function downloadBackup() {
    state.backupBusy = true;
    render();
    try {
      await downloadBlob('/api/admin/backup', 'poryadok_backup.zip');
      toast('Резервная копия БД скачана', 'success');
    } catch (err) {
      toast(err.message, 'error');
    } finally {
      state.backupBusy = false;
      render();
    }
  }

  async function loadTaskHistory(taskId) {
    state.historyLoading = true;
    render();
    try {
      state.taskHistory = await api(`/api/tasks/${encodeURIComponent(taskId)}/history`);
    } catch (err) {
      state.taskHistory = [];
      toast(err.message, 'error');
    }
    state.historyLoading = false;
    render();
  }

  async function submitComment(ev, taskId) {
    ev.preventDefault();
    if (state.commentSending || Date.now() < state.commentCooldownUntil) {
      syncCommentCooldownBtn();
      return;
    }
    const input = ev.target.commentText;
    const text = input.value.trim();
    if (!text) return;
    state.commentSending = true;
    syncCommentCooldownBtn();
    try {
      const msg = await api(`/api/tasks/${encodeURIComponent(taskId)}/questions`, { method: 'POST', json: { text } });
      let task = state.tasks.find((t) => t.id === taskId);
      if (task) {
        const qs = task.questions || [];
        if (!qs.some((m) => m.id === msg.id)) {
          task = replaceLocalTask(task, { questions: qs.concat([msg]) });
        }
      }
      const currentInput = state.selectedTaskId === taskId ? document.getElementById('commentInput') : null;
      if (input.value.trim() === text) input.value = '';
      if (currentInput && currentInput.value.trim() === text) currentInput.value = '';
      toast('Сообщение отправлено', 'success');
      if (!patchOpenDrawerInPlace(task)) {
        state.drawerJustOpened = false;
        render();
      }
      startCommentCooldown(3);
    } catch (err) {
      toast(err.message, 'error');
    } finally {
      state.commentSending = false;
      syncCommentCooldownBtn();
    }
  }

  // Send only what the user changed, plus the values the form was opened with: the server
  // answers 409 when somebody else has changed the same fields meanwhile.
  function keepChangedTaskFields(f, payload, task) {
    const expected = {};
    for (const key of ['title', 'date', 'project', 'tag']) {
      if (f[key].value === f[key].defaultValue) delete payload[key];
      else expected[key] = task[key];
    }
    if ('assignee_id' in payload) {
      const initial = Array.from(f.assignee_id.options).find((o) => o.defaultSelected);
      const coChanged = Array.from(f.querySelectorAll('input[name="coassignee_id"]')).some((el) => el.checked !== el.defaultChecked);
      if (f.assignee_id.value !== (initial ? initial.value : '')) {
        expected.assignee_id = task.assignee_id;
        expected.department_id = task.department_id;
      } else {
        for (const key of ['assignee_id', 'shared_scope', 'department_id']) delete payload[key];
      }
      if (coChanged || payload.shared_scope) expected.coassignee_ids = task.coassignee_ids || [];
      else delete payload.coassignee_ids;
    }
    if (Object.keys(expected).length) payload.expected = expected;
  }

  async function submitTaskModal(ev) {
    ev.preventDefault();
    const f = ev.target;
    const isEdit = state.modal && state.modal.type === 'edit_task';
    const title = f.title.value.trim();
    if (!title) { toast('Укажите название поручения', 'error'); return; }
    const payload = {
      title,
      date: f.date.value || todayIso(),
      project: f.project.value.trim() || 'План работы',
      tag: f.tag.value.trim() || 'Без тега',
    };
    if (!isEdit) {
      payload.is_personal = f.is_personal ? f.is_personal.checked : false;
    }
    if (f.assignee_id && (!payload.is_personal)) {
      const v = String(f.assignee_id.value || '');
      if (v === 'shared:unit') {
        payload.shared_scope = 'unit';
        payload.assignee_id = null;
        payload.coassignee_ids = [];
      } else if (v.startsWith('shared:dept:')) {
        payload.shared_scope = 'department';
        payload.department_id = Number(v.slice(12));
        payload.assignee_id = null;
        payload.coassignee_ids = [];
      } else {
        payload.assignee_id = v ? Number(v) : null;
        const coChks = f.querySelectorAll('input[name="coassignee_id"]:checked');
        payload.coassignee_ids = Array.from(coChks).map((el) => Number(el.value)).filter((id) => id !== payload.assignee_id);
      }
    }
    if (isEdit) {
      keepChangedTaskFields(f, payload, state.modal.task);
      if (!payload.expected) { state.modal = null; render(); return; }
    }
    const btn = f.querySelector('button[type="submit"]');
    btn.disabled = true;
    try {
      if (isEdit) {
        const original = findTaskById(state.modal.task.id);
        const updated = await api(`/api/tasks/${encodeURIComponent(state.modal.task.id)}`, { method: 'PATCH', json: payload });
        if (original && original.id === updated.id) replaceLocalTask(original, updated);
        toast('Поручение обновлено', 'success');
      } else {
        const created = await api('/api/tasks', { method: 'POST', json: payload });
        const item = Object.assign({ is_mine: created.assignee_id === state.user.id || created.is_personal }, created);
        if (!state.tasks.some((t) => t.id === item.id)) {
          state.tasks = [item, ...state.tasks];
        }
        toast('Поручение создано', 'success');
      }
      state.modal = null;
      render();
    } catch (err) {
      toast(err.message, 'error');
      btn.disabled = false;
    }
  }

  async function deleteTask(taskId, permanent = false) {
    try {
      const url = `/api/tasks/${encodeURIComponent(taskId)}${permanent ? '?permanent=true' : ''}`;
      const res = await api(url, { method: 'DELETE' });
      state.tasks = state.tasks.filter((t) => t.id !== taskId);
      state.archivedTasks = state.archivedTasks.filter((t) => t.id !== taskId);
      if (state.selectedTaskId === taskId) state.selectedTaskId = null;
      state.modal = null;
      toast(res && res.status === 'archived' ? 'Поручение перемещено в архив' : 'Поручение удалено', 'success');
      render();
    } catch (err) {
      toast(err.message, 'error');
    }
  }

  async function submitDeptModal(ev) {
    ev.preventDefault();
    const f = ev.target;
    const name = f.name.value.trim();
    const parent_id = f.parent_id.value ? Number(f.parent_id.value) : null;
    if (!name) { toast('Введите название подразделения', 'error'); return; }
    const isEdit = state.modal && state.modal.type === 'edit_dept' && state.modal.dept;
    try {
      if (isEdit) {
        await api(`/api/departments/${state.modal.dept.id}`, { method: 'PATCH', json: { name, parent_id } });
      } else {
        await api('/api/departments', { method: 'POST', json: { name, parent_id } });
      }
      state.departments = await api('/api/departments');
      state.users = await api('/api/users').catch(() => state.users);
      state.modal = null;
      toast(isEdit ? 'Подразделение обновлено' : 'Подразделение создано', 'success');
      render();
    } catch (err) {
      toast(err.message, 'error');
    }
  }

  async function deleteDepartment(deptId) {
    try {
      await api(`/api/departments/${deptId}`, { method: 'DELETE' });
      state.departments = await api('/api/departments');
      state.users = await api('/api/users').catch(() => state.users);
      state.modal = null;
      toast('Подразделение удалено', 'success');
      render();
    } catch (err) {
      toast(err.message, 'error');
    }
  }

  async function deleteUser(userId) {
    try {
      await api(`/api/users/${userId}`, { method: 'DELETE' });
      state.users = await api('/api/users');
      await loadTasks();
      state.modal = null;
      toast('Пользователь удалён', 'success');
      render();
    } catch (err) {
      toast(err.message, 'error');
    }
  }

  async function submitPasswordModal(ev) {
    ev.preventDefault();
    const f = ev.target;
    if (f.new_password.value !== f.repeat_password.value) { toast('Новые пароли не совпадают', 'error'); return; }
    const btn = f.querySelector('button[type="submit"]');
    btn.disabled = true;
    try {
      await api('/api/me/password', { method: 'POST', json: { old_password: f.old_password.value, new_password: f.new_password.value } });
      state.modal = null;
      render();
      toast('Пароль изменён', 'success');
    } catch (err) {
      toast(err.message, 'error');
      btn.disabled = false;
    }
  }

  async function submitUserModal(ev) {
    ev.preventDefault();
    const f = ev.target;
    const isEdit = state.modal && state.modal.type === 'edit_user';
    const payload = {
      full_name: f.full_name.value.trim(),
      role: f.role.value,
      department_id: f.department_id.value ? Number(f.department_id.value) : null,
    };
    if (isEdit) {
      payload.login = f.login.value.trim();
      payload.is_active = f.is_active.checked;
      if (f.password.value) payload.password = f.password.value;
    } else {
      payload.login = f.login.value.trim();
      payload.password = f.password.value;
    }
    try {
      if (isEdit) {
        await api(`/api/users/${state.modal.user.id}`, { method: 'PATCH', json: payload });
        toast('Учётная запись обновлена', 'success');
      } else {
        await api('/api/users', { method: 'POST', json: payload });
        toast('Пользователь создан', 'success');
      }
      state.users = await api('/api/users');
      state.modal = null;
      render();
    } catch (err) {
      toast(err.message, 'error');
    }
  }

  async function postBinaryJson(url, arrayBuf) {
    const headers = webRequestHeaders({ 'Content-Type': 'application/octet-stream' });
    const resp = await fetch(url, { method: 'POST', headers, body: arrayBuf, credentials: 'same-origin', redirect: 'error' });
    let data = {};
    try { data = await resp.json(); } catch (_) {}
    if (!resp.ok) {
      const err = new Error((data && data.detail) || `Ошибка сервера (${resp.status})`);
      err.payload = data;
      err.status = resp.status;
      throw err;
    }
    return data;
  }

  async function runDocxImport() {
    if (!state.importFile) { toast('Выберите файл .docx', 'error'); return; }
    state.importBusy = true;
    state.importResult = null;
    state.importPreview = null;
    state.importErrorDetails = null;
    state.modal = null;
    render();
    try {
      const buf = await state.importFile.arrayBuffer();
      const params = new URLSearchParams({ replace: 'false' });
      if (state.importPeriod.trim()) params.set('period', state.importPeriod.trim());
      const res = await postBinaryJson(`/api/import-docx?${params.toString()}`, buf);
      state.importResult = res;
      state.importFile = null;
      toast(`Импорт завершён: добавлено ${res.added}`, 'success');
      await refreshData();
    } catch (err) {
      state.importErrorDetails = (err && err.payload) ? err.payload : { detail: err.message };
      toast(err.message, 'error');
    } finally {
      state.importBusy = false;
      render();
    }
  }

  async function runDocxPlanPreview() {
    if (!state.importFile) { toast('Выберите файл .docx', 'error'); return; }
    state.importBusy = true;
    state.importResult = null;
    state.importPreview = null;
    state.importErrorDetails = null;
    render();
    try {
      const buf = await state.importFile.arrayBuffer();
      const params = new URLSearchParams();
      const pname = state.importPlanName.trim() || state.importFile.name.replace(/\.docx$/i, '') || 'План работы';
      params.set('plan_name', pname);
      if (state.importPeriod.trim()) params.set('period', state.importPeriod.trim());
      if (state.importDeptId) params.set('department_id', state.importDeptId);
      const preview = await postBinaryJson(`/api/import-docx/preview?${params.toString()}`, buf);
      state.importPreview = preview;
      toast('Предпросмотр обновления плана сформирован', 'info');
    } catch (err) {
      state.importErrorDetails = (err && err.payload) ? err.payload : { detail: err.message };
      toast(err.message, 'error');
    } finally {
      state.importBusy = false;
      render();
    }
  }

  async function applyDocxPlanPreview() {
    const pv = state.importPreview;
    if (!pv || !pv.can_apply || !pv.op_id) return;
    state.importBusy = true;
    render();
    try {
      const res = await api('/api/import-docx/apply', {
        method: 'POST',
        json: { op_id: pv.op_id, file_sha256: pv.file_sha256 },
      });
      state.importPreview = null;
      state.importFile = null;
      state.importResult = {
        planApplied: true,
        plan_name: res.plan_name,
        period: res.period,
        added: res.added,
        updated: res.updated,
        archived: res.archived,
        unchanged: res.unchanged,
        needs_binding: res.needs_binding || 0,
      };
      toast(`План «${res.plan_name}» (${res.period}) успешно обновлён`, 'success');
      await refreshData();
    } catch (err) {
      toast(err.message, 'error');
    } finally {
      state.importBusy = false;
      render();
    }
  }

  // =========================================================================
  // Rendering: Auth Screen
  // =========================================================================
  function renderAuth() {
    return `
      <div class="auth-screen">
        <div class="auth-topbar">
          <button type="button" class="btn btn-secondary btn-sm" data-action="toggle-theme" title="${themeActionLabel()}" aria-label="${themeActionLabel()}">
            ${themeToggleContent(true)}
          </button>
        </div>
        <main class="auth-card" aria-labelledby="authTitle">
          <div class="auth-brand">
            <div class="brand-mark">${I.logo}</div>
            <div>
              <h1 id="authTitle" class="auth-title">Порядок</h1>
              <p class="auth-subtitle">Локальная система поручений</p>
            </div>
          </div>

          <form id="loginForm" class="auth-form" novalidate>
            <div id="loginErr" class="auth-alert hidden" role="alert"></div>

            <div class="field">
              <label class="field-label" for="loginInput">Логин</label>
              <input id="loginInput" name="login" type="text" class="input" autocomplete="username" placeholder="Например: admin или ivanov" required autofocus>
            </div>

            <div class="field">
              <label class="field-label" for="passInput">Пароль</label>
              <div class="input-wrap">
                <input id="passInput" name="password" type="password" class="input has-right" autocomplete="current-password" placeholder="Введите пароль" required>
                <button type="button" class="input-action" id="togglePassBtn" aria-label="Показать пароль">${I.eye}</button>
              </div>
            </div>

            <label class="checkbox-row">
              <input type="checkbox" name="remember" checked>
              <span>Запомнить вход на этом компьютере</span>
            </label>

            <button type="submit" class="btn btn-primary btn-lg" style="width:100%">Войти в систему</button>
          </form>

          <div class="auth-footer">
            <span>SQLite • Локальная сеть</span>
            <span class="tabular">Подключений: ${state.onlineCount}</span>
          </div>
        </main>
      </div>
    `;
  }

  // =========================================================================
  // Rendering: Dashboard View
  // =========================================================================
  function monthLabelRu(ym) {
    const names = [
      '', 'Январь', 'Февраль', 'Март', 'Апрель', 'Май', 'Июнь',
      'Июль', 'Август', 'Сентябрь', 'Октябрь', 'Ноябрь', 'Декабрь',
    ];
    const parts = String(ym || '').split('-');
    if (parts.length === 2) {
      const m = Number(parts[1]);
      if (m >= 1 && m <= 12) return `${names[m]} ${parts[0]}`;
    }
    return ym || 'Без даты';
  }

  function renderMonthlyReportSection(showDateRange) {
    const monthFilter = String(state.reportMonth || '').trim();
    const df = !monthFilter ? String(state.reportDateFrom || '').trim() : '';
    const dt = !monthFilter ? String(state.reportDateTo || '').trim() : '';
    const workTasks = state.tasks
      .filter((t) => !t.is_personal)
      .filter((t) => {
        const d = String(t.date || '').slice(0, 10);
        if (monthFilter) return d.slice(0, 7) === monthFilter;
        if (df && d < df) return false;
        if (dt && d > dt) return false;
        return true;
      })
      .sort((a, b) => String(a.date || '').localeCompare(String(b.date || '')));

    const groups = [];
    const byYm = new Map();
    for (const t of workTasks) {
      const ym = String(t.date || '').slice(0, 7) || 'Без даты';
      if (!byYm.has(ym)) {
        const g = { ym, items: [] };
        byYm.set(ym, g);
        groups.push(g);
      }
      byYm.get(ym).items.push(t);
    }

    const canExport = isManager();
    return `
      <section class="card" style="margin-top:18px;">
        <div class="card-header" style="flex-wrap:wrap;gap:12px;">
          <div>
            <h2 class="card-title">Отчёт по месяцам</h2>
            <p class="card-subtitle">Таблица: Дата • Поручение • Исполнитель • Реквизит выполнения (${workTasks.length})</p>
          </div>
          <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
            <input id="repMonth" type="month" class="input" style="width:auto;min-width:160px;" value="${esc(monthFilter)}" aria-label="Месяц отчёта">
            ${monthFilter ? `<button type="button" class="btn btn-ghost btn-sm" data-action="clear-report-month">Все месяцы</button>` : ''}
            ${canExport ? `
              <button type="button" class="btn btn-primary btn-sm" data-action="export-docx" ${state.reportBusy ? 'disabled' : ''}>
                ${I.download}<span>${state.reportBusy ? 'Формирование...' : 'Word (.docx)'}</span>
              </button>
              <button type="button" class="btn btn-secondary btn-sm" data-action="export-csv" ${state.reportBusy ? 'disabled' : ''}>
                ${I.file}<span>CSV (Excel)</span>
              </button>
            ` : ''}
          </div>
        </div>
        ${showDateRange ? `
          <div class="card-body" style="padding-bottom:0;display:flex;flex-direction:column;gap:12px;">
            <div class="field-row">
              <div class="field">
                <label class="field-label" for="repDateFrom">С даты (если не выбран месяц)</label>
                <input id="repDateFrom" type="date" class="input" value="${esc(state.reportDateFrom)}">
              </div>
              <div class="field">
                <label class="field-label" for="repDateTo">По дату (если не выбран месяц)</label>
                <input id="repDateTo" type="date" class="input" value="${esc(state.reportDateTo)}">
              </div>
            </div>
            <label class="checkbox-row">
              <input type="checkbox" id="repIncArchived" ${state.reportIncludeArchived ? 'checked' : ''}>
              <span>Включить архивные поручения при выгрузке</span>
            </label>
          </div>
        ` : ''}
        <div class="card-body" style="display:flex;flex-direction:column;gap:16px;">
          ${groups.length === 0 ? `
            <p class="field-hint" style="margin:0;">За выбранный период рабочих поручений нет.</p>
          ` : groups.map((g) => `
            <div>
              <div style="font-size:13.5px;font-weight:650;margin-bottom:8px;display:flex;align-items:center;justify-content:space-between;">
                <span>${esc(monthLabelRu(g.ym))}</span>
                <span class="badge badge-neutral tabular">${g.items.length}</span>
              </div>
              <div class="table-wrap">
                <table class="data-table">
                  <thead>
                    <tr>
                      <th style="width:115px;">Дата</th>
                      <th>Поручение</th>
                      <th style="width:220px;">Исполнитель</th>
                      <th style="width:220px;">Реквизит выполнения</th>
                    </tr>
                  </thead>
                  <tbody>
                    ${g.items.map((t) => {
                      const co = Array.isArray(t.coassignees) && t.coassignees.length ? `, ${t.coassignees.join(', ')}` : '';
                      const execName = (t.assignee || 'Не назначен') + co;
                      const refVal = (t.completion_ref || '').trim();
                      return `
                        <tr class="clickable" data-open-task="${esc(t.id)}">
                          <td class="tabular" style="white-space:nowrap;">${formatDate(t.date)}</td>
                          <td><span style="font-weight:550;">${esc(t.title)}</span></td>
                          <td>${esc(execName)}</td>
                          <td style="color:${refVal ? 'inherit' : 'var(--text-muted)'};">${esc(refVal || '—')}</td>
                        </tr>
                      `;
                    }).join('')}
                  </tbody>
                </table>
              </div>
            </div>
          `).join('')}
        </div>
      </section>
    `;
  }

  function renderDashboard() {
    const s = computeStats(state.tasks);
    const attention = state.tasks
      .filter((t) => !t.done && (isOverdue(t) || t.returned || (t.review && canReviewTask(t))))
      .sort((a, b) => (a.date || '9999').localeCompare(b.date || '9999'))
      .slice(0, 8);

    const byDept = new Map();
    for (const d of state.departments) byDept.set(d.id, { name: d.name, total: 0, done: 0, overdue: 0 });
    for (const t of state.tasks) {
      if (t.is_personal) continue;
      const key = t.department_id || 0;
      if (!byDept.has(key)) byDept.set(key, { name: 'Без отдела', total: 0, done: 0, overdue: 0 });
      const row = byDept.get(key);
      row.total++;
      if (t.done) row.done++;
      else if (isOverdue(t)) row.overdue++;
    }
    const deptRows = Array.from(byDept.values()).filter((r) => r.total > 0);

    return `
      <section aria-label="Ключевые показатели">
        <div class="kpi-grid">
          <button type="button" class="kpi-card" data-jump-status="all">
            <div class="kpi-top"><span>Всего поручений</span><span class="kpi-icon" style="background:var(--accent-soft);color:var(--accent)">${I.tasks}</span></div>
            <div class="kpi-value tabular">${s.total}</div>
            <div class="kpi-foot tabular">Выполнено ${s.pct}%</div>
          </button>
          <button type="button" class="kpi-card" data-jump-status="in_progress">
            <div class="kpi-top"><span>В работе</span><span class="kpi-icon" style="background:var(--info-bg);color:var(--info)">${I.play}</span></div>
            <div class="kpi-value tabular">${s.inProgress}</div>
            <div class="kpi-foot">Активные задачи</div>
          </button>
          <button type="button" class="kpi-card" data-jump-status="review">
            <div class="kpi-top"><span>На проверке</span><span class="kpi-icon" style="background:var(--warning-bg);color:var(--warning)">${I.clock}</span></div>
            <div class="kpi-value tabular">${s.review}</div>
            <div class="kpi-foot">Ожидают решения</div>
          </button>
          <button type="button" class="kpi-card" data-jump-status="overdue">
            <div class="kpi-top"><span>Просрочено</span><span class="kpi-icon" style="background:var(--danger-bg);color:var(--danger)">${I.alert}</span></div>
            <div class="kpi-value tabular" style="${s.overdue ? 'color:var(--danger)' : ''}">${s.overdue}</div>
            <div class="kpi-foot">${s.returned ? `На доработке: ${s.returned}` : 'Срок истёк'}</div>
          </button>
          <button type="button" class="kpi-card" data-jump-status="done">
            <div class="kpi-top"><span>Завершено</span><span class="kpi-icon" style="background:var(--success-bg);color:var(--success)">${I.check}</span></div>
            <div class="kpi-value tabular">${s.done}</div>
            <div class="kpi-foot">Принятые поручения</div>
          </button>
          <button type="button" class="kpi-card" data-jump-status="unread">
            <div class="kpi-top"><span>Непрочитанные</span><span class="kpi-icon" style="background:var(--danger-bg);color:var(--danger)">${I.message}</span></div>
            <div class="kpi-value tabular" style="${s.unreadMsgs ? 'color:var(--danger)' : ''}">${s.unreadMsgs}</div>
            <div class="kpi-foot">${s.unreadTasks ? `В ${s.unreadTasks} задачах` : 'Все прочитаны'}</div>
          </button>
        </div>
      </section>

      <div class="dashboard-grid">
        <section class="card">
          <div class="card-header">
            <div>
              <h2 class="card-title">Требуют внимания</h2>
              <p class="card-subtitle">Просроченные, возвращённые и ожидающие вашей проверки</p>
            </div>
            <button type="button" class="btn btn-ghost btn-sm" data-nav="tasks">Все поручения →</button>
          </div>
          ${attention.length === 0 ? `
            <div class="empty-state">
              <div class="empty-icon">${I.check}</div>
              <h3 class="empty-title">Всё под контролем</h3>
              <p class="empty-desc">Нет просроченных поручений или задач, требующих срочного действия.</p>
            </div>
          ` : `
            <div class="table-wrap">
              <table class="data-table">
                <thead>
                  <tr><th>Поручение</th><th>Статус</th><th>Срок</th></tr>
                </thead>
                <tbody>
                  ${attention.map((t) => {
                    const st = taskStatusInfo(t);
                    const ov = isOverdue(t);
                    return `
                      <tr class="clickable" data-open-task="${esc(t.id)}">
                        <td>
                          <div class="task-title-cell">
                            <span class="task-title-main" style="display:inline-flex;align-items:center;gap:6px;flex-wrap:wrap;">${esc(t.title)}${Number(t.unread_count || 0) > 0 ? `<span class="badge-unread" title="Непрочитанные сообщения">+${Number(t.unread_count)}</span>` : ''}</span>
                            <span class="task-meta-inline">${esc(t.assignee || 'Не назначен')} • ${esc(t.project)}</span>
                          </div>
                        </td>
                        <td><span class="badge ${st.cls}"><span class="badge-dot"></span>${esc(st.label)}</span></td>
                        <td class="tabular" style="white-space:nowrap;${ov ? 'color:var(--danger);font-weight:600' : 'color:var(--text-secondary)'}">${formatDate(t.date)}</td>
                      </tr>
                    `;
                  }).join('')}
                </tbody>
              </table>
            </div>
          `}
        </section>

        <div style="display:flex;flex-direction:column;gap:18px;">
          <section class="card">
            <div class="card-header">
              <div>
                <h2 class="card-title">Прогресс выполнения</h2>
                <p class="card-subtitle tabular">${s.done} из ${s.total} поручений завершено</p>
              </div>
              <span class="badge badge-accent tabular">${s.pct}%</span>
            </div>
            <div class="card-body">
              <div class="progress-bar-wrap" role="progressbar" aria-valuenow="${s.pct}" aria-valuemin="0" aria-valuemax="100">
                <div class="progress-bar-fill" style="width:${s.pct}%"></div>
              </div>
              ${s.unbound > 0 && isManager() ? `
                <div style="margin-top:14px;padding:10px 12px;border-radius:var(--radius-md);background:var(--warning-bg);border:1px solid var(--warning-border);color:var(--warning-text);font-size:12.5px;display:flex;align-items:center;justify-content:space-between;gap:8px;">
                  <span>Требуют привязки исполнителя: <strong class="tabular">${s.unbound}</strong></span>
                  <button type="button" class="btn btn-sm btn-secondary" data-jump-status="unbound">Открыть</button>
                </div>
              ` : ''}
            </div>
          </section>

          <section class="card">
            <div class="card-header">
              <div>
                <h2 class="card-title">Нагрузка по отделам</h2>
                <p class="card-subtitle">Рабочие поручения по подразделениям</p>
              </div>
            </div>
            <div class="card-body" style="display:flex;flex-direction:column;gap:12px;">
              ${deptRows.length === 0 ? '<p class="field-hint" style="margin:0">Нет рабочих поручений по подразделениям.</p>' : deptRows.map((r) => {
                const p = r.total ? Math.round((r.done / r.total) * 100) : 0;
                return `
                  <div>
                    <div style="display:flex;justify-content:space-between;font-size:13px;margin-bottom:5px;gap:8px;">
                      <span class="truncate" style="font-weight:550">${esc(r.name)}</span>
                      <span class="tabular" style="color:var(--text-muted);white-space:nowrap">${r.done}/${r.total}${r.overdue ? ` • <span style="color:var(--danger)">${r.overdue} проср.</span>` : ''}</span>
                    </div>
                    <div class="progress-bar-wrap" style="height:6px;"><div class="progress-bar-fill" style="width:${p}%"></div></div>
                  </div>
                `;
              }).join('')}
            </div>
          </section>
        </div>
      </div>

      ${renderMonthlyReportSection(false)}
    `;
  }

  // =========================================================================
  // Rendering: Tasks View (Table + Cards)
  // =========================================================================
  function renderTasks() {
    const scoped = scopedTasks();
    const s = computeStats(scoped);
    const results = getFilteredTasks(scoped);
    const pageKey = JSON.stringify([state.filterStatus, state.filterScope, state.filterAssignee, state.search, state.sortBy]);
    if (pageKey !== state.pageKey) {
      state.pageKey = pageKey;
      state.taskPage = 0;
    }
    const size = 100;
    const pages = Math.ceil(results.length / size);
    state.taskPage = Math.max(0, Math.min(state.taskPage, pages - 1));
    const offset = size * state.taskPage;
    const list = results.slice(offset, offset + size);
    const pager = pages <= 1 ? '' : `
      <nav class="task-pager" aria-label="Страницы поручений">
        <span class="tabular" aria-live="polite">${offset+1}–${offset+list.length} из ${results.length}</span>
        <button type="button" class="btn btn-secondary btn-sm" data-action="previous-page" ${state.taskPage === 0 ? 'disabled' : ''}>Назад</button>
        <button type="button" class="btn btn-secondary btn-sm" data-action="next-page" ${state.taskPage+1 === pages ? 'disabled' : ''}>Далее</button>
      </nav>`;
    const pills = [
      { id: 'all', label: 'Все', cnt: s.total },
      { id: 'open', label: 'Новые', cnt: s.open },
      { id: 'in_progress', label: 'В работе', cnt: s.inProgress },
      { id: 'review', label: 'На проверке', cnt: s.review },
      { id: 'returned', label: 'На доработке', cnt: s.returned },
      { id: 'overdue', label: 'Просрочено', cnt: s.overdue },
      { id: 'unread', label: 'Непрочитанные', cnt: s.unreadTasks },
      { id: 'done', label: 'Завершено', cnt: s.done },
    ];
    if ((s.unbound > 0 || state.filterStatus === 'unbound') && isManager()) pills.push({ id: 'unbound', label: 'Без привязки', cnt: s.unbound });

    return `
      <div class="toolbar">
        <div class="filter-pills" role="group" aria-label="Фильтр по статусу">
          ${pills.map((p) => `
            <button type="button" class="pill ${state.filterStatus === p.id ? 'active' : ''}" data-filter-status="${p.id}">
              <span>${p.label}</span><span class="pill-cnt tabular">${p.cnt}</span>
            </button>
          `).join('')}
        </div>

        <div class="toolbar-controls">
          <select class="select" id="scopeFilter" aria-label="Область задач">
            <option value="all" ${state.filterScope === 'all' ? 'selected' : ''}>Все доступные</option>
            <option value="mine" ${state.filterScope === 'mine' ? 'selected' : ''}>Только мои</option>
            <option value="personal" ${state.filterScope === 'personal' ? 'selected' : ''}>Личные задачи</option>
            <option value="archived" ${state.filterScope === 'archived' ? 'selected' : ''}>Архив задач</option>
          </select>

          ${isManager() && state.users.length ? `
            <select class="select" id="assigneeFilter" aria-label="Фильтр по исполнителю">
              <option value="">Все исполнители</option>
              ${state.users.map((u) => `<option value="${u.id}" ${state.filterAssignee === String(u.id) ? 'selected' : ''}>${esc(u.full_name)}</option>`).join('')}
            </select>
          ` : ''}

          <select class="select" id="sortFilter" aria-label="Сортировка">
            <option value="date_asc" ${state.sortBy === 'date_asc' ? 'selected' : ''}>Срок: сначала ближайшие</option>
            <option value="date_desc" ${state.sortBy === 'date_desc' ? 'selected' : ''}>Срок: сначала поздние</option>
            <option value="status" ${state.sortBy === 'status' ? 'selected' : ''}>По приоритету статуса</option>
            <option value="title" ${state.sortBy === 'title' ? 'selected' : ''}>По названию (А–Я)</option>
          </select>

          <div class="segmented" role="group" aria-label="Вид отображения">
            <button type="button" class="${state.taskView === 'table' ? 'active' : ''}" data-set-view="table" title="Таблица">${I.table}<span>Таблица</span></button>
            <button type="button" class="${state.taskView === 'cards' ? 'active' : ''}" data-set-view="cards" title="Карточки">${I.grid}<span>Карточки</span></button>
          </div>
        </div>
      </div>

      ${!state.loading && !state.error ? pager : ''}
      ${state.loading ? renderSkeleton() : state.error ? renderErrorState() : list.length === 0 ? `
        <div class="card">
          <div class="empty-state">
            <div class="empty-icon">${I.tasks}</div>
            <h3 class="empty-title">Поручения не найдены</h3>
            <p class="empty-desc">Измените фильтры поиска или создайте новое поручение.</p>
            <div style="display:flex;gap:8px;margin-top:6px;">
              ${(state.filterStatus !== 'all' || state.search || state.filterScope !== 'all' || state.filterAssignee) ? '<button type="button" class="btn btn-secondary btn-sm" data-action="reset-filters">Сбросить фильтры</button>' : ''}
              <button type="button" class="btn btn-primary btn-sm" data-action="open-new-task">${I.plus}<span>Новое поручение</span></button>
            </div>
          </div>
        </div>
      ` : state.taskView === 'cards' ? renderTaskCards(list) : renderTaskTable(list)}
    `;
  }

  // Keep the search box, filters and unchanged rows mounted during live updates.
  // Structural changes (empty state, page count, added filters) use normal render.
  function patchTaskList() {
    const main = document.getElementById('mainContent');
    if (!main) return false;
    const template = document.createElement('template');
    template.innerHTML = renderTasks();
    const next = template.content;
    const selector = 'tr[data-open-task], article[data-open-task]';
    const rows = main.querySelectorAll(selector);
    const fresh = next.querySelectorAll(selector);
    if (!rows.length || rows.length !== fresh.length ||
        Array.from(rows).some((row, i) => row.dataset.openTask !== fresh[i].dataset.openTask)) return false;
    const fields = '.filter-pills, .task-pager';
    const current = main.querySelectorAll(fields);
    const updates = next.querySelectorAll(fields);
    if (!current.length || current.length !== updates.length) return false;
    const stats = computeStats(state.tasks);
    const nav = document.querySelector('.sidebar-nav [data-nav="tasks"]');
    const badge = nav.querySelector('.nav-count');
    const count = stats.unreadMsgs || (stats.total - stats.done);
    if (Boolean(count) !== Boolean(badge) ||
        (badge && badge.classList.contains('unread') !== Boolean(stats.unreadMsgs))) return false;
    const changes = [...Array.from(rows, (el,i) => [el, fresh[i]]),
                     ...Array.from(current, (el,i) => [el, updates[i]])]
      .filter(([a,b]) => !a.isEqualNode(b));
    if (changes.some(([a]) => a.contains(document.activeElement))) return false;
    for (const [a,b] of changes) a.replaceWith(b);
    if (badge) badge.textContent = String(count);
    document.querySelector('.topbar-subtitle').textContent = 'Всего доступно: ' + stats.total;
    return true;
  }

  function renderTaskTable(list) {
    return `
      <div class="card">
        <div class="table-wrap">
          <table class="data-table">
            <thead>
              <tr>
                <th>Поручение</th>
                <th>Исполнитель</th>
                <th>Статус</th>
                <th>Срок</th>
                <th>Обсуждение</th>
                <th style="text-align:right">Действие</th>
              </tr>
            </thead>
            <tbody>
              ${list.map((t) => {
                const st = taskStatusInfo(t);
                const ov = isOverdue(t);
                const qCount = (t.questions || []).length;
                return `
                  <tr class="clickable" data-open-task="${esc(t.id)}">
                    <td>
                      <div class="task-title-cell">
                        <span class="task-title-main ${t.done ? 'done' : ''}">${esc(t.title)}</span>
                        <div class="task-meta-inline">
                          ${t.is_personal ? '<span class="badge badge-violet">Личная</span>' : ''}
                          ${t.direct_from_unit_head ? '<span class="badge badge-accent">Прямое</span>' : ''}
                          ${t.needs_binding && !t.done ? '<span class="badge badge-warning">Привязать</span>' : ''}
                          <span>${esc(t.project)}</span>
                          ${t.tag && t.tag !== 'Без тега' ? `<span>• ${esc(t.tag)}</span>` : ''}
                        </div>
                      </div>
                    </td>
                    <td style="white-space:nowrap;">
                      <div style="display:flex;align-items:center;gap:8px;">
                        <span class="avatar avatar-sm">${esc(initials(t.assignee || '?'))}</span>
                        <span>${esc(t.assignee || 'Не назначен')}</span>
                      </div>
                    </td>
                    <td><span class="badge ${st.cls}"><span class="badge-dot"></span>${esc(st.label)}</span></td>
                    <td class="tabular" style="white-space:nowrap;${ov ? 'color:var(--danger);font-weight:600' : 'color:var(--text-secondary)'}">
                      ${formatDate(t.date)}${ov ? ' • Проср.' : ''}
                    </td>
                    <td class="tabular" style="color:var(--text-muted);white-space:nowrap;">
                      <span style="display:inline-flex;align-items:center;gap:6px;">${I.message}<span>${qCount}</span>${Number(t.unread_count || 0) > 0 ? `<span class="badge-unread" title="Непрочитанные сообщения">+${Number(t.unread_count)}</span>` : ''}</span>
                    </td>
                    <td style="text-align:right;white-space:nowrap;" data-stop-prop="1">
                      ${renderQuickActionBtn(t)}
                    </td>
                  </tr>
                `;
              }).join('')}
            </tbody>
          </table>
        </div>
      </div>
    `;
  }

  function renderTaskCards(list) {
    return `
      <div class="task-cards-grid">
        ${list.map((t) => {
          const st = taskStatusInfo(t);
          const ov = isOverdue(t);
          const qCount = (t.questions || []).length;
          return `
            <article class="task-card" data-open-task="${esc(t.id)}">
              <div class="task-card-top">
                <span class="badge ${st.cls}"><span class="badge-dot"></span>${esc(st.label)}</span>
                <span class="tabular" style="font-size:12px;${ov ? 'color:var(--danger);font-weight:600' : 'color:var(--text-muted)'}">${formatDate(t.date)}</span>
              </div>
              <h3 class="task-card-title ${t.done ? 'done' : ''}">${esc(t.title)}</h3>
              <div class="task-meta-inline">
                ${t.is_personal ? '<span class="badge badge-violet">Личная</span>' : ''}
                ${t.direct_from_unit_head ? '<span class="badge badge-accent">Прямое</span>' : ''}
                ${t.needs_binding && !t.done ? '<span class="badge badge-warning">Требует привязки</span>' : ''}
                <span>${esc(t.project)}</span>
              </div>
              <div class="task-card-footer">
                <div style="display:flex;align-items:center;gap:7px;min-width:0;">
                  <span class="avatar avatar-sm">${esc(initials(t.assignee || '?'))}</span>
                  <span class="truncate">${esc(t.assignee || 'Не назначен')}</span>
                </div>
                <div style="display:flex;align-items:center;gap:8px;flex-shrink:0;" data-stop-prop="1">
                  <span class="tabular" style="display:inline-flex;align-items:center;gap:4px;">${I.message}${qCount}${Number(t.unread_count || 0) > 0 ? `<span class="badge-unread" title="Непрочитанные сообщения">+${Number(t.unread_count)}</span>` : ''}</span>
                  ${renderQuickActionBtn(t)}
                </div>
              </div>
            </article>
          `;
        }).join('')}
      </div>
    `;
  }

  function renderQuickActionBtn(t) {
    if (t.archived) {
      return isManager()
        ? `<button type="button" class="btn btn-secondary btn-sm" data-wf="restore" data-task-id="${esc(t.id)}">${I.rotate}<span>Восстановить</span></button>`
        : `<button type="button" class="btn btn-ghost btn-sm" data-open-task="${esc(t.id)}">Открыть</button>`;
    }
    if (canReviewTask(t)) {
      return `<button type="button" class="btn btn-success-soft btn-sm" data-wf="accept" data-task-id="${esc(t.id)}">${I.check}<span>Принять</span></button>`;
    }
    if (canStartOrSubmit(t)) {
      if (!t.in_progress && !t.returned) {
        return `<button type="button" class="btn btn-secondary btn-sm" data-wf="start" data-task-id="${esc(t.id)}">${I.play}<span>В работу</span></button>`;
      }
      return `<button type="button" class="btn btn-primary btn-sm" data-wf="submit" data-task-id="${esc(t.id)}">${I.send}<span>${t.is_personal ? 'Завершить' : 'Сдать'}</span></button>`;
    }
    return `<button type="button" class="btn btn-ghost btn-sm" data-open-task="${esc(t.id)}">Открыть</button>`;
  }

  // =========================================================================
  // Rendering: Calendar View
  // =========================================================================
  function renderCalendar() {
    const year = state.calYear;
    const month = state.calMonth;
    const first = new Date(year, month, 1);
    const startDow = (first.getDay() + 6) % 7; // Mon = 0
    const startDate = new Date(year, month, 1 - startDow);
    const today = todayIso();

    const byDate = new Map();
    for (const t of state.tasks) {
      if (!t.date) continue;
      const d = t.date.slice(0, 10);
      if (!byDate.has(d)) byDate.set(d, []);
      byDate.get(d).push(t);
    }

    const cells = [];
    for (let i = 0; i < 42; i++) {
      const cur = new Date(startDate.getFullYear(), startDate.getMonth(), startDate.getDate() + i);
      const iso = `${cur.getFullYear()}-${String(cur.getMonth() + 1).padStart(2, '0')}-${String(cur.getDate()).padStart(2, '0')}`;
      const dayTasks = byDate.get(iso) || [];
      const hasOverdue = dayTasks.some((t) => isOverdue(t));
      const cls = [
        'cal-cell',
        cur.getMonth() !== month ? 'other-month' : '',
        iso === today ? 'today' : '',
        iso === state.calSelectedDate ? 'selected' : '',
        dayTasks.length ? 'has-tasks' : '',
        hasOverdue ? 'has-overdue' : '',
      ].filter(Boolean).join(' ');

      cells.push(`
        <div class="${cls}" data-cal-date="${iso}" role="button" tabindex="0" aria-label="${formatDate(iso)}, задач: ${dayTasks.length}">
          <span class="cal-day-num tabular">${cur.getDate()}</span>
          <div class="cal-dots">
            ${dayTasks.slice(0, 2).map((t) => {
              const c = t.done ? 'done' : isOverdue(t) ? 'overdue' : t.review ? 'review' : '';
              return `<div class="cal-chip ${c}">${esc(t.title)}</div>`;
            }).join('')}
            ${dayTasks.length > 2 ? `<div class="cal-chip">+${dayTasks.length - 2} ещё</div>` : ''}
          </div>
        </div>
      `);
    }

    const selectedTasks = byDate.get(state.calSelectedDate) || [];

    return `
      <div class="calendar-layout">
        <section class="card">
          <div class="card-header">
            <div style="display:flex;align-items:center;gap:10px;">
              <h2 class="card-title">${MONTHS_RU[month]} ${year}</h2>
            </div>
            <div style="display:flex;align-items:center;gap:6px;">
              <button type="button" class="btn btn-secondary btn-sm" data-cal-nav="today">Сегодня</button>
              <button type="button" class="btn btn-secondary btn-icon btn-sm" data-cal-nav="prev" aria-label="Предыдущий месяц">${I.chevLeft}</button>
              <button type="button" class="btn btn-secondary btn-icon btn-sm" data-cal-nav="next" aria-label="Следующий месяц">${I.chevRight}</button>
            </div>
          </div>
          <div class="cal-grid">
            ${['Пн', 'Вт', 'Ср', 'Чт', 'Пт', 'Сб', 'Вс'].map((d) => `<div class="cal-dow">${d}</div>`).join('')}
            ${cells.join('')}
          </div>
        </section>

        <section class="card">
          <div class="card-header">
            <div>
              <h2 class="card-title tabular">${formatDate(state.calSelectedDate)}</h2>
              <p class="card-subtitle">Поручений на дату: ${selectedTasks.length}</p>
            </div>
            <button type="button" class="btn btn-primary btn-sm" data-action="open-new-task-date" data-date="${state.calSelectedDate}">${I.plus}<span>Добавить</span></button>
          </div>
          <div class="card-body" style="display:flex;flex-direction:column;gap:10px;">
            ${selectedTasks.length === 0 ? `
              <div class="empty-state" style="padding:24px 12px;">
                <div class="empty-icon">${I.calendar}</div>
                <p class="empty-desc">На выбранную дату поручений нет.</p>
              </div>
            ` : selectedTasks.map((t) => {
              const st = taskStatusInfo(t);
              return `
                <div class="task-card" style="padding:12px;" data-open-task="${esc(t.id)}">
                  <div class="task-card-top">
                    <span class="badge ${st.cls}"><span class="badge-dot"></span>${esc(st.label)}</span>
                    <span style="font-size:12px;color:var(--text-muted)">${esc(t.assignee || 'Не назначен')}</span>
                  </div>
                  <div class="task-title-main ${t.done ? 'done' : ''}">${esc(t.title)}</div>
                </div>
              `;
            }).join('')}
          </div>
        </section>
      </div>
    `;
  }

  // =========================================================================
  // Rendering: Word Import View
  // =========================================================================
  function renderImport() {
    const pv = state.importPreview;
    const errInfo = state.importErrorDetails;
    const deptOptions = isAdminOrUnit()
      ? `<option value="">Всё подразделение</option>` + state.departments.map((d) => `<option value="${d.id}" ${String(d.id) === String(state.importDeptId) ? 'selected' : ''}>${esc(d.name)}</option>`).join('')
      : state.departments.filter((d) => state.user && d.id === state.user.department_id).map((d) => `<option value="${d.id}" selected>${esc(d.name)}</option>`).join('');

    return `
      <div class="card" style="max-width:840px;">
        <div class="card-header">
          <div>
            <h2 class="card-title">Импорт плана из Word (.docx)</h2>
            <p class="card-subtitle">Безопасная загрузка поручений: добавление новых строк без удаления существующих задач или контролируемое обновление конкретного плана через предпросмотр.</p>
          </div>
        </div>
        <div class="card-body" style="display:flex;flex-direction:column;gap:16px;">
          <div id="docxDropzone" class="dropzone" tabindex="0" role="button" aria-label="Выбрать файл Word .docx">
            <input id="docxInput" type="file" accept=".docx" class="hidden">
            <div class="dropzone-icon">${I.upload}</div>
            ${state.importFile ? `
              <div style="font-weight:600;margin-bottom:4px;">${esc(state.importFile.name)}</div>
              <div class="field-hint tabular">${Math.max(1, Math.round(state.importFile.size / 1024))} КБ • Нажмите, чтобы выбрать другой файл</div>
            ` : `
              <div style="font-weight:600;margin-bottom:4px;">Перетащите файл .docx сюда или нажмите для выбора</div>
              <div class="field-hint">Поддерживаются стандартные таблицы Microsoft Word (.docx) до 50 МБ</div>
            `}
          </div>

          <div class="field-row">
            <div class="field">
              <label class="field-label" for="importPlanNameInp">Название плана (для обновления)</label>
              <input id="importPlanNameInp" type="text" class="input" placeholder="План работы" value="${esc(state.importPlanName)}">
            </div>
            <div class="field">
              <label class="field-label" for="importPeriodInp">Период (ГГГГ-ММ, если нет в шапке)</label>
              <input id="importPeriodInp" type="text" class="input" placeholder="Например: 2026-12" value="${esc(state.importPeriod)}">
            </div>
            <div class="field">
              <label class="field-label" for="importDeptSel">Подразделение / отдел</label>
              <select id="importDeptSel" class="select">${deptOptions}</select>
            </div>
          </div>

          <div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap;">
            <button type="button" class="btn btn-primary" id="startImportBtn" ${(!state.importFile || state.importBusy) ? 'disabled' : ''}>
              ${I.upload}<span>${state.importBusy ? 'Обработка...' : 'Добавить новые поручения'}</span>
            </button>
            <button type="button" class="btn btn-secondary" id="previewPlanReplaceBtn" ${(!state.importFile || state.importBusy) ? 'disabled' : ''}>
              ${I.eye}<span>Предпросмотр обновления плана</span>
            </button>
            ${(state.importFile || pv || errInfo) ? '<button type="button" class="btn btn-ghost" id="clearImportBtn">Сбросить</button>' : ''}
          </div>

          ${errInfo ? `
            <div style="padding:14px 16px;border-radius:var(--radius-md);background:var(--danger-bg);border:1px solid var(--danger-border);display:flex;flex-direction:column;gap:8px;">
              <strong style="color:var(--danger);">Импорт остановлен (ни одна запись в базе не изменена)</strong>
              <div style="font-size:13px;">${esc(errInfo.detail || 'Проверьте документ')}</div>
              ${Array.isArray(errInfo.errors) && errInfo.errors.length ? `
                <ul style="margin:4px 0 0 18px;padding:0;font-size:12.5px;display:flex;flex-direction:column;gap:4px;">
                  ${errInfo.errors.map((e) => `<li>${esc(e.reason || '')}</li>`).join('')}
                </ul>
              ` : ''}
            </div>
          ` : ''}

          ${pv ? `
            <div style="padding:16px;border-radius:var(--radius-md);border:1px solid var(--border-subtle);background:var(--bg-surface-subtle);display:flex;flex-direction:column;gap:12px;">
              <div>
                <strong>Предпросмотр обновления плана: «${esc(pv.plan_name)}» (${esc(pv.period)}) • ${esc(pv.department_name || '')}</strong>
                <div class="field-hint">Личные задачи, другие планы и защищённые поручения (выполненные / на проверке / с запросом переноса) никогда не удаляются.</div>
              </div>
              <div class="tabular" style="display:grid;grid-template-columns:repeat(auto-fit,minmax(130px,1fr));gap:8px;font-size:12.5px;">
                <div>Новых: <b>${pv.counts.to_add}</b></div>
                <div>Без изменений: <b>${pv.counts.unchanged}</b></div>
                <div>Обновится срок/рекв.: <b>${pv.counts.to_update}</b></div>
                <div>К архивации: <b>${pv.counts.to_archive}</b></div>
                <div>Защищено: <b>${pv.counts.protected}</b></div>
                <div>Конфликтов: <b style="${pv.counts.conflicts ? 'color:var(--danger)' : ''}">${pv.counts.conflicts}</b></div>
              </div>
              ${Array.isArray(pv.warnings) && pv.warnings.length ? `
                <div class="banner-warn" style="font-size:12.5px;">
                  ${pv.warnings.map((w) => `<div>• ${esc(w)}</div>`).join('')}
                </div>
              ` : ''}
              ${Array.isArray(pv.conflicts) && pv.conflicts.length ? `
                <div style="padding:10px 12px;border-radius:8px;background:var(--danger-bg);border:1px solid var(--danger-border);font-size:12.5px;">
                  <strong style="color:var(--danger);">Обнаружены конфликты — применение заблокировано до устранения:</strong>
                  <ul style="margin:6px 0 0 18px;padding:0;">
                    ${pv.conflicts.map((c) => `<li><b>${esc(c.title || '')}</b> (${esc(c.existing_task_id || ('стр. ' + (c.source_row || '?')))}): ${esc(c.reason || '')}</li>`).join('')}
                  </ul>
                </div>
              ` : ''}
              ${Array.isArray(pv.to_archive) && pv.to_archive.length ? `
                <div style="font-size:12.5px;">
                  <strong>Поручения выбранного плана, предлагаемые к мягкой архивации (${pv.to_archive.length}):</strong>
                  <ul style="margin:6px 0 0 18px;padding:0;max-height:160px;overflow:auto;">
                    ${pv.to_archive.map((a) => `<li class="tabular"><code>${esc(String(a.id).slice(0, 8))}</code> • ${formatDate(a.date)} • ${esc(a.assignee || 'Не назначен')} — ${esc(a.title)}</li>`).join('')}
                  </ul>
                </div>
              ` : ''}
              <div style="display:flex;gap:10px;flex-wrap:wrap;">
                <button type="button" class="btn btn-primary" id="applyPlanReplaceBtn" ${(!pv.can_apply || state.importBusy) ? 'disabled' : ''}>
                  ${I.check}<span>Подтвердить обновление плана</span>
                </button>
                <button type="button" class="btn btn-ghost" id="cancelPlanPreviewBtn" ${state.importBusy ? 'disabled' : ''}>Отмена</button>
              </div>
            </div>
          ` : ''}

          ${state.importResult ? `
            <div style="padding:14px 16px;border-radius:var(--radius-md);background:var(--success-bg);border:1px solid var(--success-border);color:var(--success-text);display:flex;flex-direction:column;gap:8px;">
              <strong>${state.importResult.planApplied ? `План «${esc(state.importResult.plan_name)}» (${esc(state.importResult.period)}) обновлён` : 'Импорт успешно выполнен'}</strong>
              <div class="tabular" style="font-size:13px;">
                ${state.importResult.planApplied
                  ? `Добавлено: <b>${state.importResult.added}</b> • Обновлено: <b>${state.importResult.updated}</b> • В архив: <b>${state.importResult.archived}</b> • Без изменений: <b>${state.importResult.unchanged}</b>`
                  : `Добавлено: <b>${state.importResult.added}</b> • Пропущено дублей: <b>${state.importResult.skipped_duplicates || 0}</b> • Всего в системе: <b>${state.importResult.total}</b> • Требуют привязки: <b>${state.importResult.needs_binding}</b>`
                }
              </div>
              ${Array.isArray(state.importResult.warnings) && state.importResult.warnings.length ? `
                <div style="font-size:12px;">Предупреждения: ${state.importResult.warnings.map((w) => esc(w.reason || w)).join(' | ')}</div>
              ` : ''}
              ${Array.isArray(state.importResult.conflicts) && state.importResult.conflicts.length ? `
                <div style="font-size:12px;">Расхождения реквизитов (${state.importResult.conflicts.length}): ${state.importResult.conflicts.map((c) => `${esc(c.title)} («${esc(c.existing_completion_ref)}» ≠ «${esc(c.incoming_completion_ref)}»)`).join('; ')}</div>
              ` : ''}
              ${state.importResult.needs_binding > 0 ? '<div><button type="button" class="btn btn-secondary btn-sm" data-jump-status="unbound">Перейти к непривязанным задачам</button></div>' : ''}
            </div>
          ` : ''}
        </div>
      </div>
    `;
  }

  // =========================================================================
  // Rendering: Reports Export View
  // =========================================================================
  function renderReports() {
    return renderMonthlyReportSection(true);
  }

  // =========================================================================
  // Rendering: Admin (Departments & Users) View
  // =========================================================================
  // Admin-only monitoring. Poll only while this tab is visible and on the server page.
  let metricsTimer, metricsActor, metricsSnapshot, metricsError = '';
  function resetMetrics() {
    clearTimeout(metricsTimer);
    metricsActor = metricsSnapshot = null;
    metricsError = '';
  }

  async function fetchMetrics() {
    clearTimeout(metricsTimer);
    const actor = state.user;
    if (!actor || actor.role !== 'admin' || state.page !== 'server' || metricsActor) return;
    if (document.hidden) {
      metricsTimer = setTimeout(fetchMetrics, 10000);
      return;
    }
    metricsActor = actor;
    try {
      const data = await api('/api/admin/metrics');
      if (state.user !== actor) return;
      metricsSnapshot = data;
      metricsError = '';
    } catch (e) {
      if (state.user === actor) metricsError = e.message;
    } finally {
      if (metricsActor === actor) metricsActor = null;
      if (state.user === actor && state.page === 'server') {
        const panel = document.getElementById('serverMetrics');
        if (panel) panel.innerHTML = metricsCards();
        metricsTimer = setTimeout(fetchMetrics, 10000);
      }
    }
  }

  function metricsCards() {
    const m = metricsSnapshot;
    if (metricsError) return `<p role="alert" class="field-hint">Обновить показатели не удалось. ${esc(metricsError)}</p>`;
    if (!m) return '<p role="status" class="field-hint">Загружаем показатели…</p>';
    const elapsed = Math.floor(m.uptime / 3600) + ' ч ' + Math.floor(m.uptime / 60) % 60 + ' мин';
    const cache = m.cache;
    const total = cache.hits + cache.misses;
    const tiles = [
      ['Подключения SSE', m.streams + ' / ' + m.capacity, 'Открытые потоки событий'],
      ['Загрузка CPU', m.cpu == null ? '—' : m.cpu + ' %', 'Процесс сервера, доля всех ядер'],
      ['Память', m.rss == null ? '—' : formatBytes(m.rss), 'Рабочий набор процесса'],
      ['Получение задач · p95', m.task_p95 == null ? '—' : m.task_p95 + ' мс', 'Формирование ответа · замеров ' + m.samples],
      ['База данных', formatBytes(m.database), 'Журнал WAL · ' + formatBytes(m.wal)],
      ['Попадания в кэш', total ? Math.round(cache.hits * 100 / total) + ' %' : '—', cache.entries + ' записей · ' + formatBytes(cache.bytes)],
    ];
    return `
      <div class="server-strip">
        <span class="badge badge-success"><span class="badge-dot"></span>Сервер доступен</span>
        <span>Порядок ${esc(m.version)}</span>
        <span>${m.tls ? 'HTTPS' : 'HTTP · локально'} · порт ${esc(m.port)}</span>
        <span>Без перезапуска ${esc(elapsed)}</span>
      </div>
      <div class="server-grid">${tiles.map(([label, value, note]) => `
        <section class="card card-body">
          <h3 class="card-title">${esc(label)}</h3>
          <div class="server-number tabular">${esc(value)}</div>
          <span class="card-subtitle">${esc(note)}</span>
        </section>`).join('')}</div>
      <section class="card card-body">
        <h3 class="card-title">Последние ошибки HTTP</h3>
        <p class="card-subtitle">Всего ответов с запуска · ${esc(m.responses)}. В журнале хранятся только время и код последних 12 ошибок.</p>
        ${m.errors.length ? `<div class="server-strip">${m.errors.map(e => `<span class="badge badge-warning tabular">${esc(new Date(e.at * 1000).toLocaleTimeString('ru-RU'))} · HTTP ${esc(e.status)}</span>`).join('')}</div>` : '<p class="field-hint">Ошибок пока нет</p>'}
      </section>`;
  }

  function renderServer() {
    return `
      <div class="server-tools">
        <button type="button" class="btn btn-primary" data-action="download-backup" ${state.backupBusy ? 'disabled' : ''}>${I.database} Резервная копия</button>
        <button type="button" class="btn btn-secondary" data-nav="admin">Сотрудники и обновления</button>
        <a class="btn btn-secondary" href="/#server" target="_blank" rel="noopener">Открыть отдельно</a>
      </div>
      <div id="serverMetrics">${metricsCards()}</div>`;
  }

  function renderAdmin() {
    const q = state.userSearch.trim().toLowerCase();
    const filteredUsers = state.users.filter((u) => {
      if (!q) return true;
      return `${u.login} ${u.full_name} ${u.department_name} ${ROLE_LABELS[u.role] || u.role}`.toLowerCase().includes(q);
    });

    const deptById = new Map(state.departments.map((d) => [d.id, d]));

    return `
      <div style="display:flex;flex-direction:column;gap:20px;">
        <section class="card">
          <div class="card-header">
            <div>
              <h2 class="card-title">Подразделения и отделы</h2>
              <p class="card-subtitle">Иерархическая структура для маршрутизации приёмки</p>
            </div>
            <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
              ${isAdminOrUnit() ? `<button type="button" class="btn btn-secondary btn-sm" data-action="download-backup" ${state.backupBusy ? 'disabled' : ''}>${I.database}<span>${state.backupBusy ? 'Создание...' : 'Резервная копия БД'}</span></button>` : ''}
              <button type="button" class="btn btn-primary btn-sm" data-action="open-new-dept">${I.plus}<span>Создать отдел</span></button>
            </div>
          </div>
          <div class="card-body">
            ${state.departments.length === 0 ? '<p class="field-hint">Подразделения ещё не созданы.</p>' : `
              <div style="display:grid;grid-template-columns:repeat(auto-fill, minmax(230px, 1fr));gap:12px;">
                ${state.departments.map((d) => {
                  const parent = d.parent_id ? deptById.get(d.parent_id) : null;
                  const members = state.users.filter((u) => u.department_id === d.id).length;
                  return `
                    <div style="padding:14px;border-radius:var(--radius-md);border:1px solid var(--border-subtle);background:var(--bg-surface-subtle);display:flex;flex-direction:column;gap:6px;">
                      <div style="display:flex;align-items:center;gap:8px;font-weight:600;">
                        <span style="color:var(--accent);display:inline-flex;">${I.building}</span>
                        <span class="truncate">${esc(d.name)}</span>
                      </div>
                      <div style="font-size:12px;color:var(--text-muted);">
                        ${parent ? `В составе: ${esc(parent.name)}` : 'Корневое подразделение'}
                      </div>
                      <div style="font-size:12px;color:var(--text-secondary);" class="tabular">Сотрудников: ${members}</div>
                      ${isAdminOrUnit() ? `
                        <div style="display:flex;gap:6px;margin-top:6px;">
                          <button type="button" class="btn btn-ghost btn-sm" data-action="open-edit-dept" data-dept-id="${d.id}">${I.edit}<span>Изменить</span></button>
                          <button type="button" class="btn btn-ghost btn-sm" style="color:var(--danger)" data-action="confirm-delete-dept" data-dept-id="${d.id}">${I.trash}<span>Удалить</span></button>
                        </div>
                      ` : ''}
                    </div>
                  `;
                }).join('')}
              </div>
            `}
          </div>
        </section>

        <section class="card">
          <div class="card-header">
            <div>
              <h2 class="card-title">Учётные записи (${filteredUsers.length})</h2>
              <p class="card-subtitle">Управление ролями, отделами и доступом сотрудников</p>
            </div>
            <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
              <div class="input-wrap" style="width:220px;">
                <span class="input-icon">${I.search}</span>
                <input type="search" id="userSearchInput" class="input has-left" style="height:32px;" placeholder="Поиск сотрудника..." value="${esc(state.userSearch)}">
              </div>
              <button type="button" class="btn btn-primary btn-sm" data-action="open-new-user">${I.plus}<span>Новый пользователь</span></button>
            </div>
          </div>
          <div class="table-wrap">
            <table class="data-table">
              <thead>
                <tr><th>Сотрудник</th><th>Логин</th><th>Роль</th><th>Отдел</th><th>Статус</th><th style="text-align:right">Действия</th></tr>
              </thead>
              <tbody>
                ${filteredUsers.map((u) => `
                  <tr>
                    <td>
                      <div style="display:flex;align-items:center;gap:9px;">
                        <span class="avatar avatar-sm">${esc(initials(u.full_name))}</span>
                        <span style="font-weight:550">${esc(u.full_name)}</span>
                      </div>
                    </td>
                    <td style="font-family:var(--font-mono);font-size:12.5px;color:var(--text-secondary)">${esc(u.login)}</td>
                    <td><span class="badge ${u.role === 'admin' ? 'badge-violet' : u.role === 'unit_head' ? 'badge-accent' : u.role === 'dept_head' ? 'badge-info' : 'badge-neutral'}">${esc(ROLE_LABELS[u.role] || u.role)}</span></td>
                    <td>${esc(u.department_name || '—')}</td>
                    <td><span class="badge ${u.is_active ? 'badge-success' : 'badge-danger'}">${u.is_active ? 'Активен' : 'Отключён'}</span></td>
                    <td style="text-align:right;white-space:nowrap;">
                      ${state.user.role === 'admin' || !['unit_head', 'admin'].includes(u.role) ? `<button type="button" class="btn btn-ghost btn-sm" data-edit-user="${u.id}">${I.edit}<span>Изменить</span></button>` : ''}
                      ${isAdminOrUnit() && state.user && u.id !== state.user.id && (state.user.role === 'admin' || !['unit_head', 'admin'].includes(u.role)) ? `<button type="button" class="btn btn-ghost btn-sm" style="color:var(--danger)" data-action="confirm-delete-user" data-user-id="${u.id}">${I.trash}<span>Удалить</span></button>` : ''}
                    </td>
                  </tr>
                `).join('')}
              </tbody>
            </table>
          </div>
        </section>

        ${state.user && state.user.role === 'admin' ? (() => {
          const upd = state.clientUpdate || {};
          const builds = upd.builds || {};
          const b64 = builds.x64;
          const b86 = builds.x86;
          return `
            <section class="card">
              <div class="card-header">
                <div>
                  <h2 class="card-title">Обновление клиентов по сети</h2>
                  <p class="card-subtitle">Загрузите подписанный ZIP для x64 или x86. Клиенты проверят подпись доверенного издателя и SHA-256 до установки.</p>
                </div>
                ${upd.version ? `<span class="badge badge-accent tabular">v${esc(upd.version)}</span>` : '<span class="badge badge-neutral">Не загружено</span>'}
              </div>
              <div class="card-body" style="display:flex;flex-direction:column;gap:14px;">
                <div style="display:flex;gap:12px;flex-wrap:wrap;font-size:12.5px;color:var(--text-secondary);">
                  <span><strong>x64:</strong> ${b64 ? `v${esc(b64.version || upd.version)} (${formatBytes(b64.size)}, ${esc(b64.updated_at || '')})` : 'нет файла'}</span>
                  <span><strong>x86 (32-bit):</strong> ${b86 ? `v${esc(b86.version || upd.version)} (${formatBytes(b86.size)}, ${esc(b86.updated_at || '')})` : 'нет файла'}</span>
                </div>
                <form id="clientUpdateForm" style="display:flex;flex-direction:column;gap:10px;">
                  <div class="field-row">
                    <div class="field">
                      <label class="field-label" for="updArch">Разрядность</label>
                      <select id="updArch" name="arch" class="select">
                        <option value="x64">x64 (64-bit Windows)</option>
                        <option value="x86">x86 (32-bit / универсальная)</option>
                      </select>
                    </div>
                    <div class="field">
                      <label class="field-label" for="updVersion">Версия клиента *</label>
                      <input id="updVersion" name="version" type="text" class="input" required placeholder="Например: 7.4.1" value="${esc(upd.version || '7.4.1')}">
                    </div>
                  </div>
                  <div class="field-row" style="align-items:flex-end;">
                    <div class="field" style="flex:1;">
                      <label class="field-label" for="updFile">Подписанный ZIP обновления *</label>
                      <input id="updFile" name="exe_file" type="file" accept=".zip,application/zip" class="input" required>
                    </div>
                    <button type="submit" class="btn btn-primary" ${state.updateBusy ? 'disabled' : ''}>
                      ${I.upload}<span>${state.updateBusy ? 'Загрузка...' : 'Выложить обновление'}</span>
                    </button>
                  </div>
                </form>
              </div>
            </section>
          `;
        })() : ''}
      </div>
    `;
  }

  // =========================================================================
  // Rendering: Task Detail Slide-Over Drawer
  // =========================================================================
  function renderTaskDrawer() {
    if (!state.selectedTaskId) return '';
    const t = findTaskById(state.selectedTaskId);
    if (!t) return '';
    const st = taskStatusInfo(t);
    const ov = isOverdue(t);
    const questions = t.questions || [];
    const attachments = t.attachments || [];
    const coassignees = t.coassignees || [];

    const animCls = state.drawerJustOpened ? '' : ' no-anim';
    return `
      <div class="drawer-backdrop${animCls}" id="drawerBackdrop" role="dialog" aria-modal="true" aria-labelledby="drawerTitle">
        <aside class="drawer${animCls}">
          <div class="drawer-header">
            <div style="min-width:0;">
              <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;margin-bottom:6px;">
                ${t.archived ? '<span class="badge badge-neutral">В архиве</span>' : `<span class="badge ${st.cls}"><span class="badge-dot"></span>${esc(st.label)}</span>`}
                ${t.is_personal ? '<span class="badge badge-violet">Личная</span>' : ''}
                ${t.direct_from_unit_head ? '<span class="badge badge-accent">Прямое поручение</span>' : ''}
                ${ov && !t.archived ? '<span class="badge badge-danger">Просрочено</span>' : ''}
              </div>
              <h2 id="drawerTitle" style="margin:0;font-size:16.5px;font-weight:650;line-height:1.35;">${esc(t.title)}</h2>
            </div>
            <button type="button" class="btn btn-ghost btn-icon" data-action="close-drawer" aria-label="Закрыть панель">${I.close}</button>
          </div>

          <div class="drawer-body">
            ${t.needs_binding && !t.done && !t.archived ? `
              <div class="banner-warn">
                <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;">
                  <span>Исполнитель из Word не привязан к учётной записи.</span>
                  ${canEditOrDelete(t) ? `<button type="button" class="btn btn-secondary btn-sm" data-action="open-edit-task" data-task-id="${esc(t.id)}">Привязать</button>` : ''}
                </div>
              </div>
            ` : ''}

            ${t.requested_date && !t.done && !t.archived ? `
              <div class="banner-warn">
                <div><strong>Запрос переноса срока на ${formatDate(t.requested_date)}</strong>${t.requested_date_by_name ? ` (${esc(t.requested_date_by_name)})` : ''}</div>
                ${t.requested_date_reason ? `<div>Причина: ${esc(t.requested_date_reason)}</div>` : ''}
                ${isManager() ? `
                  <div style="display:flex;gap:8px;flex-wrap:wrap;">
                    <button type="button" class="btn btn-success-soft btn-sm" data-wf="approve_reschedule" data-task-id="${esc(t.id)}">${I.check}<span>Согласовать</span></button>
                    <button type="button" class="btn btn-danger-soft btn-sm" data-action="open-reject-reschedule" data-task-id="${esc(t.id)}">${I.close}<span>Отклонить</span></button>
                  </div>
                ` : ''}
              </div>
            ` : ''}

            <div class="meta-grid">
              <div><div class="meta-item-label">Исполнитель</div><div class="meta-item-val">${esc(t.assignee || 'Не назначен')}</div></div>
              <div><div class="meta-item-label">Срок</div><div class="meta-item-val tabular" style="${ov ? 'color:var(--danger)' : ''}">${formatDate(t.date)}</div></div>
              <div><div class="meta-item-label">Проект / План</div><div class="meta-item-val">${esc(t.project || '—')}</div></div>
              <div><div class="meta-item-label">Постановщик</div><div class="meta-item-val">${esc(t.created_by || '—')}</div></div>
              ${coassignees.length ? `<div style="grid-column:1 / -1;"><div class="meta-item-label">Соисполнители</div><div class="meta-item-val">${esc(coassignees.join(', '))}</div></div>` : ''}
            </div>

            <div class="field" style="background:var(--bg-surface-subtle);border:1px solid var(--border-subtle);padding:12px;border-radius:var(--radius-md);">
              <label class="field-label" for="drawerCompletionRef">Реквизит выполнения (вносит исполнитель: № акта / № дела)</label>
              <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;">
                <input id="drawerCompletionRef" type="text" class="input" placeholder="Например: Акт №12 от 18.12.2026 / Дело №4-15" value="${esc(t.completion_ref || '')}" ${t.archived ? 'readonly aria-readonly="true"' : ''} style="flex:1;min-width:160px;">
                ${!t.archived ? `<button type="button" class="btn btn-secondary btn-sm" data-action="save-completion-ref" data-task-id="${esc(t.id)}">Сохранить</button>` : ''}
                ${(canStartOrSubmit(t) && !t.archived) ? `<button type="button" class="btn btn-primary btn-sm" data-action="save-and-submit-ref" data-task-id="${esc(t.id)}">${I.send}<span>Отправить</span></button>` : ''}
              </div>
            </div>

            <div class="workflow-bar">
              ${t.archived ? `
                ${isManager() ? `<button type="button" class="btn btn-primary btn-sm" data-wf="restore" data-task-id="${esc(t.id)}">${I.rotate}<span>Восстановить из архива</span></button>` : ''}
                ${isAdminOrUnit() ? `<button type="button" class="btn btn-danger-soft btn-sm" data-action="confirm-perm-delete-task" data-task-id="${esc(t.id)}">${I.trash}<span>Удалить навсегда</span></button>` : ''}
              ` : `
                ${canStartOrSubmit(t) && !t.in_progress ? `<button type="button" class="btn btn-secondary btn-sm" data-wf="start" data-task-id="${esc(t.id)}">${I.play}<span>Взять в работу</span></button>` : ''}
                ${canStartOrSubmit(t) ? `<button type="button" class="btn btn-primary btn-sm" data-wf="submit" data-task-id="${esc(t.id)}">${I.send}<span>${t.is_personal ? 'Завершить' : 'Сдать на проверку'}</span></button>` : ''}
                ${canReviewTask(t) ? `<button type="button" class="btn btn-success-soft btn-sm" data-wf="accept" data-task-id="${esc(t.id)}">${I.check}<span>${(t.review_stage === 'dept_head' && state.user.role === 'dept_head') ? 'Принять и передать выше' : 'Принять окончательно'}</span></button>` : ''}
                ${canReviewTask(t) ? `<button type="button" class="btn btn-danger-soft btn-sm" data-action="open-return" data-task-id="${esc(t.id)}">${I.rotate}<span>Вернуть на доработку</span></button>` : ''}
                ${t.done && canEditOrDelete(t) ? `<button type="button" class="btn btn-secondary btn-sm" data-wf="reopen" data-task-id="${esc(t.id)}">${I.rotate}<span>Открыть заново</span></button>` : ''}
                ${!t.done && !t.requested_date ? `<button type="button" class="btn btn-ghost btn-sm" data-action="open-reschedule" data-task-id="${esc(t.id)}">${I.calendar}<span>Перенос срока</span></button>` : ''}
                ${canEditOrDelete(t) ? `<button type="button" class="btn btn-ghost btn-sm" data-action="open-edit-task" data-task-id="${esc(t.id)}">${I.edit}<span>Изменить</span></button>` : ''}
                ${canEditOrDelete(t) ? `<button type="button" class="btn btn-ghost btn-sm" style="color:var(--danger)" data-action="confirm-delete-task" data-task-id="${esc(t.id)}">${t.is_personal ? I.trash : I.archive}<span>${t.is_personal ? 'Удалить' : 'В архив'}</span></button>` : ''}
                ${!t.is_personal && isAdminOrUnit() ? `<button type="button" class="btn btn-danger-soft btn-sm" data-action="confirm-perm-delete-task" data-task-id="${esc(t.id)}">${I.trash}<span>Удалить навсегда</span></button>` : ''}
              `}
            </div>

            <div>
              <div class="tabs" role="tablist">
                <button type="button" id="drawerTabComments" class="tab-btn ${state.drawerTab === 'comments' ? 'active' : ''}" data-drawer-tab="comments" role="tab">Обсуждение (${questions.length})${Number(t.unread_count || 0) > 0 ? ` <span class="badge-unread" style="margin-left:4px;">+${Number(t.unread_count)}</span>` : ''}</button>
                <button type="button" id="drawerTabFiles" class="tab-btn ${state.drawerTab === 'files' ? 'active' : ''}" data-drawer-tab="files" role="tab">Файлы (${attachments.length})</button>
                <button type="button" class="tab-btn ${state.drawerTab === 'history' ? 'active' : ''}" data-drawer-tab="history" role="tab">История</button>
              </div>

              ${state.drawerTab === 'comments' ? `
                <div style="margin-top:14px;display:flex;flex-direction:column;gap:12px;">
                  <div class="comment-list" id="drawerCommentsList">
                    ${renderCommentsHtml(questions)}
                  </div>
                  ${!t.archived ? `
                    <form id="commentForm" data-task-id="${esc(t.id)}" style="display:flex;flex-direction:column;gap:8px;margin-top:4px;">
                      <label class="sr-only" for="commentInput">Новое сообщение</label>
                      <textarea id="commentInput" name="commentText" class="textarea" rows="2" placeholder="Написать комментарий по поручению..."></textarea>
                      <div style="display:flex;justify-content:flex-end;">
                        <button type="submit" id="commentSubmitBtn" class="btn btn-primary btn-sm">${I.send}<span>Отправить</span></button>
                      </div>
                    </form>
                  ` : ''}
                </div>
              ` : state.drawerTab === 'files' ? `
                <div style="margin-top:14px;display:flex;flex-direction:column;gap:12px;">
                  <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
                    ${!t.archived ? `
                      <input type="file" id="attFileInput" class="hidden" data-task-id="${esc(t.id)}">
                      <button type="button" class="btn btn-primary btn-sm" id="attUploadBtn" ${state.attBusy ? 'disabled' : ''}>${I.paperclip}<span>${state.attBusy ? 'Загрузка...' : 'Прикрепить файл'}</span></button>
                    ` : ''}
                    <button type="button" class="btn btn-secondary btn-sm" data-action="download-task-zip" data-task-id="${esc(t.id)}">${I.download}<span>Скачать ZIP-архив задачи</span></button>
                  </div>
                  <div class="att-list">
                    ${attachments.length === 0 ? '<p class="field-hint" style="margin:6px 0;">Вложений пока нет. Поддерживаются Word, Excel, PDF, изображения, TXT и архивы (до 5 файлов по 50 МБ).</p>' : attachments.map((a) => `
                      <div class="att-item">
                        <div class="att-info">
                          <div class="att-name truncate">${esc(a.original_name)}</div>
                          <div class="att-meta tabular">${formatBytes(a.size_bytes)} • ${esc(a.uploaded_by_name || a.uploaded_by || '')} ${esc(a.created_at || '')}</div>
                        </div>
                        <div class="att-actions">
                          <button type="button" class="btn btn-ghost btn-icon btn-sm" data-dl-att="${esc(a.id)}" data-att-name="${esc(a.original_name)}" title="Скачать" aria-label="Скачать файл">${I.download}</button>
                          ${(!t.archived && (canEditOrDelete(t) || a.uploaded_by_id === state.user.id)) ? `<button type="button" class="btn btn-ghost btn-icon btn-sm" style="color:var(--danger)" data-del-att="${esc(a.id)}" data-task-id="${esc(t.id)}" title="Удалить" aria-label="Удалить файл">${I.trash}</button>` : ''}
                        </div>
                      </div>
                    `).join('')}
                  </div>
                </div>
              ` : `
                <div style="margin-top:14px;">
                  ${state.historyLoading ? '<div class="skeleton" style="height:64px;"></div>' : state.taskHistory.length === 0 ? '<p class="field-hint">Записей истории нет.</p>' : `
                    <div class="timeline">
                      ${state.taskHistory.map((h) => `
                        <div class="timeline-item">
                          <div style="min-width:0;flex:1;">
                            <div style="display:flex;justify-content:space-between;gap:8px;flex-wrap:wrap;">
                              <strong>${esc(ACTION_LABELS[h.action] || h.action)}</strong>
                              <span class="tabular" style="font-size:11.5px;color:var(--text-muted)">${esc(h.created_at || '')}</span>
                            </div>
                            <div style="font-size:12.5px;color:var(--text-secondary)">${esc(h.actor_name)}</div>
                            ${h.note ? `<div style="font-size:12.5px;color:var(--text-muted);margin-top:2px;">${esc(h.note)}</div>` : ''}
                          </div>
                        </div>
                      `).join('')}
                    </div>
                  `}
                </div>
              `}
            </div>
          </div>
        </aside>
      </div>
    `;
  }

  // =========================================================================
  // Rendering: Modals (Task Create/Edit, Return Reason, Dept, User, Confirm)
  // =========================================================================
  function renderModal() {
    if (!state.modal) return '';
    const m = state.modal;

    if (m.type === 'new_task' || m.type === 'edit_task') {
      const t = m.task || {};
      const isEdit = m.type === 'edit_task';
      const defaultDate = t.date || m.date || todayIso();
      return `
        <div class="modal-backdrop" id="modalBackdrop" role="dialog" aria-modal="true" aria-labelledby="modalTitle">
          <div class="modal">
            <div class="modal-header">
              <h2 id="modalTitle" class="modal-title">${isEdit ? 'Редактирование поручения' : 'Новое поручение'}</h2>
              <button type="button" class="btn btn-ghost btn-icon btn-sm" data-action="close-modal" aria-label="Закрыть">${I.close}</button>
            </div>
            <form id="taskModalForm">
              <div class="modal-body">
                <div class="field">
                  <label class="field-label" for="mTitle">Формулировка поручения *</label>
                  <textarea id="mTitle" name="title" class="textarea" rows="3" required placeholder="Опишите суть поручения...">${esc(t.title || '')}</textarea>
                </div>
                <div class="field-row">
                  <div class="field">
                    <label class="field-label" for="mDate">Срок выполнения</label>
                    <input id="mDate" name="date" type="date" class="input" value="${esc(defaultDate.slice(0, 10))}">
                  </div>
                  <div class="field">
                    <label class="field-label" for="mProject">Проект / План</label>
                    <input id="mProject" name="project" type="text" class="input" value="${esc(t.project || 'План работы')}">
                  </div>
                </div>
                <div class="field-row">
                  <div class="field">
                    <label class="field-label" for="mTag">Тег</label>
                    <input id="mTag" name="tag" type="text" class="input" value="${esc(t.tag || 'Без тега')}">
                  </div>
                  ${(!t.is_personal && (state.users.length || state.departments.length)) ? `
                    <div class="field" id="assigneeFieldWrap">
                      <label class="field-label" for="mAssignee">Исполнитель</label>
                      <select id="mAssignee" name="assignee_id" class="select">
                        <option value="">По умолчанию (себе)</option>
                        ${isManager() ? `
                          <optgroup label="Общая задача">
                            ${isAdminOrUnit() ? `<option value="shared:unit" ${(isEdit && t.assignee_id === null && isSharedAssigneeText(t.assignee) && !t.department_id) ? 'selected' : ''}>Все сотрудники (всё подразделение)</option>` : ''}
                            ${state.departments
                              .filter((d) => isAdminOrUnit() || (state.user && d.id === state.user.department_id))
                              .map((d) => `<option value="shared:dept:${d.id}" ${(isEdit && t.assignee_id === null && isSharedAssigneeText(t.assignee) && t.department_id === d.id) ? 'selected' : ''}>Отдел: ${esc(d.name)}</option>`)
                              .join('')}
                          </optgroup>
                        ` : ''}
                        <optgroup label="Сотрудники">
                          ${state.users
                            .filter((u) => u.is_active && (isAdminOrUnit() || (state.user && state.user.role === 'dept_head' ? u.department_id === state.user.department_id : u.id === state.user.id)))
                            .map((u) => `<option value="${u.id}" ${t.assignee_id === u.id ? 'selected' : ''}>${esc(u.full_name)} (${esc(u.department_name || ROLE_LABELS[u.role])})</option>`)
                            .join('')}
                        </optgroup>
                      </select>
                    </div>
                  ` : ''}
                </div>
                ${(!t.is_personal && state.users.length) ? `
                  <div class="field" id="coassigneeFieldWrap">
                    <span class="field-label">Соисполнители (опционально)</span>
                    <div class="coassignee-box">
                      ${state.users
                        .filter((u) => u.is_active && (isAdminOrUnit() || (state.user && state.user.role === 'dept_head' ? u.department_id === state.user.department_id : false)))
                        .map((u) => `
                        <label class="checkbox-row" style="font-size:13px;">
                          <input type="checkbox" name="coassignee_id" value="${u.id}" ${(t.coassignee_ids || []).includes(u.id) ? 'checked' : ''}>
                          <span>${esc(u.full_name)} <span style="color:var(--text-muted)">(${esc(u.department_name || ROLE_LABELS[u.role])})</span></span>
                        </label>
                      `).join('')}
                    </div>
                  </div>
                ` : ''}
                ${!isEdit ? `
                  <label class="checkbox-row">
                    <input type="checkbox" name="is_personal" id="mPersonalChk">
                    <span>Личная задача (видна только вам, скрыта даже от руководителей)</span>
                  </label>
                ` : ''}
              </div>
              <div class="modal-footer">
                <button type="button" class="btn btn-secondary" data-action="close-modal">Отмена</button>
                <button type="submit" class="btn btn-primary">${isEdit ? 'Сохранить изменения' : 'Создать поручение'}</button>
              </div>
            </form>
          </div>
        </div>
      `;
    }

    if (m.type === 'reschedule_task') {
      const t = findTaskById(m.taskId) || {};
      return `
        <div class="modal-backdrop" id="modalBackdrop" role="dialog" aria-modal="true" aria-labelledby="modalTitle">
          <div class="modal">
            <div class="modal-header">
              <h2 id="modalTitle" class="modal-title">Перенос срока выполнения</h2>
              <button type="button" class="btn btn-ghost btn-icon btn-sm" data-action="close-modal" aria-label="Закрыть">${I.close}</button>
            </div>
            <form id="rescheduleModalForm" data-task-id="${esc(m.taskId)}">
              <div class="modal-body">
                <div class="field">
                  <label class="field-label" for="reschDate">Новая дата срока *</label>
                  <input id="reschDate" name="new_date" type="date" class="input" required value="${esc((t.date || todayIso()).slice(0, 10))}">
                </div>
                <div class="field">
                  <label class="field-label" for="reschReason">Причина переноса *</label>
                  <textarea id="reschReason" name="reason" class="textarea" rows="3" required placeholder="Обоснуйте необходимость переноса срока..."></textarea>
                </div>
              </div>
              <div class="modal-footer">
                <button type="button" class="btn btn-secondary" data-action="close-modal">Отмена</button>
                <button type="submit" class="btn btn-primary">Отправить запрос</button>
              </div>
            </form>
          </div>
        </div>
      `;
    }

    if (m.type === 'reject_reschedule') {
      return `
        <div class="modal-backdrop" id="modalBackdrop" role="dialog" aria-modal="true" aria-labelledby="modalTitle">
          <div class="modal">
            <div class="modal-header">
              <h2 id="modalTitle" class="modal-title">Отклонение переноса срока</h2>
              <button type="button" class="btn btn-ghost btn-icon btn-sm" data-action="close-modal" aria-label="Закрыть">${I.close}</button>
            </div>
            <form id="rejectRescheduleForm" data-task-id="${esc(m.taskId)}">
              <div class="modal-body">
                <div class="field">
                  <label class="field-label" for="rejReason">Комментарий / причина отказа</label>
                  <textarea id="rejReason" name="reason" class="textarea" rows="3" placeholder="Почему перенос срока не может быть согласован..."></textarea>
                </div>
              </div>
              <div class="modal-footer">
                <button type="button" class="btn btn-secondary" data-action="close-modal">Отмена</button>
                <button type="submit" class="btn btn-danger">Отклонить запрос</button>
              </div>
            </form>
          </div>
        </div>
      `;
    }

    if (m.type === 'return_task') {
      return `
        <div class="modal-backdrop" id="modalBackdrop" role="dialog" aria-modal="true" aria-labelledby="modalTitle">
          <div class="modal">
            <div class="modal-header">
              <h2 id="modalTitle" class="modal-title">Возврат на доработку</h2>
              <button type="button" class="btn btn-ghost btn-icon btn-sm" data-action="close-modal" aria-label="Закрыть">${I.close}</button>
            </div>
            <form id="returnModalForm" data-task-id="${esc(m.taskId)}">
              <div class="modal-body">
                <div class="field">
                  <label class="field-label" for="returnReason">Замечание для исполнителя *</label>
                  <textarea id="returnReason" name="reason" class="textarea" rows="3" required placeholder="Укажите, что именно необходимо доработать..."></textarea>
                  <span class="field-hint">Замечание будет добавлено в обсуждение и журнал истории.</span>
                </div>
              </div>
              <div class="modal-footer">
                <button type="button" class="btn btn-secondary" data-action="close-modal">Отмена</button>
                <button type="submit" class="btn btn-danger">Вернуть на доработку</button>
              </div>
            </form>
          </div>
        </div>
      `;
    }

    if (m.type === 'submit_ref') {
      const t = state.tasks.find((x) => x.id === m.taskId);
      const noRef = Boolean(m.noRef);
      const refVal = String(m.refVal || '');
      return `
        <div class="modal-backdrop" id="modalBackdrop" role="dialog" aria-modal="true">
          <div class="modal" style="max-width:460px;">
            <div class="modal-header">
              <h2 class="modal-title">Реквизит выполнения</h2>
              <button type="button" class="btn btn-ghost btn-icon" data-action="close-modal" aria-label="Закрыть">${I.close}</button>
            </div>
            <form id="submitRefModalForm" data-task-id="${esc(m.taskId)}">
              <div class="modal-body" style="display:flex;flex-direction:column;gap:12px;">
                ${t ? `<div style="font-weight:600;">${esc(t.title)}</div>` : ''}
                <div class="field">
                  <label class="field-label" for="submitRefInput">Напоминание: укажите № акта, № дела или иной реквизит выполнения</label>
                  <input id="submitRefInput" name="completion_ref" type="text" class="input" value="${esc(refVal)}" placeholder="Например: Акт №12 от 18.12.2026 / Дело №4-15" ${noRef ? 'disabled' : 'autofocus'}>
                  <span class="field-hint">Реквизит попадёт в карточку задачи и в ежемесячный отчёт.</span>
                </div>
                <label class="checkbox-row">
                  <input type="checkbox" id="submitNoRefChk" ${noRef ? 'checked' : ''}>
                  <span>Без реквизитов</span>
                </label>
              </div>
              <div class="modal-footer" style="justify-content:space-between;gap:8px;">
                <button type="button" class="btn btn-ghost" data-action="close-modal">Отмена</button>
                <button type="button" class="btn btn-primary" data-action="confirm-submit-ref" data-task-id="${esc(m.taskId)}">Отправить</button>
              </div>
            </form>
          </div>
        </div>
      `;
    }

    if (m.type === 'new_dept' || m.type === 'edit_dept') {
      const ed = m.type === 'edit_dept' ? m.dept : null;
      const parentOpts = state.departments.filter((d) => !ed || d.id !== ed.id);
      return `
        <div class="modal-backdrop" id="modalBackdrop" role="dialog" aria-modal="true" aria-labelledby="modalTitle">
          <div class="modal">
            <div class="modal-header">
              <h2 id="modalTitle" class="modal-title">${ed ? 'Изменить / переподчинить подразделение' : 'Новое подразделение / отдел'}</h2>
              <button type="button" class="btn btn-ghost btn-icon btn-sm" data-action="close-modal" aria-label="Закрыть">${I.close}</button>
            </div>
            <form id="deptModalForm">
              <div class="modal-body">
                <div class="field">
                  <label class="field-label" for="dName">Название *</label>
                  <input id="dName" name="name" type="text" class="input" required placeholder="Например: Отдел разработки" value="${esc(ed ? ed.name : '')}">
                </div>
                <div class="field">
                  <label class="field-label" for="dParent">Вышестоящее подразделение</label>
                  <select id="dParent" name="parent_id" class="select">
                    <option value="">Корневое подразделение</option>
                    ${parentOpts.map((d) => `<option value="${d.id}" ${ed && ed.parent_id === d.id ? 'selected' : ''}>${esc(d.name)}</option>`).join('')}
                  </select>
                </div>
              </div>
              <div class="modal-footer">
                <button type="button" class="btn btn-secondary" data-action="close-modal">Отмена</button>
                <button type="submit" class="btn btn-primary">${ed ? 'Сохранить' : 'Создать'}</button>
              </div>
            </form>
          </div>
        </div>
      `;
    }

    if (m.type === 'change_password') {
      return `
        <div class="modal-backdrop" id="modalBackdrop" role="dialog" aria-modal="true" aria-labelledby="modalTitle">
          <div class="modal" style="max-width:420px;">
            <div class="modal-header">
              <h2 id="modalTitle" class="modal-title">Смена пароля</h2>
              <button type="button" class="btn btn-ghost btn-icon btn-sm" data-action="close-modal" aria-label="Закрыть">${I.close}</button>
            </div>
            <form id="passwordModalForm">
              <div class="modal-body">
                <div class="field">
                  <label class="field-label" for="pwOld">Текущий пароль *</label>
                  <input id="pwOld" name="old_password" type="password" class="input" required autocomplete="current-password">
                </div>
                <div class="field">
                  <label class="field-label" for="pwNew">Новый пароль *</label>
                  <input id="pwNew" name="new_password" type="password" class="input" required minlength="8" autocomplete="new-password">
                  <span class="field-hint">Не менее 8 символов. Остальные входы под вашей учётной записью завершатся.</span>
                </div>
                <div class="field">
                  <label class="field-label" for="pwRepeat">Новый пароль ещё раз *</label>
                  <input id="pwRepeat" name="repeat_password" type="password" class="input" required minlength="8" autocomplete="new-password">
                </div>
              </div>
              <div class="modal-footer">
                <button type="button" class="btn btn-secondary" data-action="close-modal">Отмена</button>
                <button type="submit" class="btn btn-primary">Сменить пароль</button>
              </div>
            </form>
          </div>
        </div>
      `;
    }

    if (m.type === 'new_user' || m.type === 'edit_user') {
      const isEdit = m.type === 'edit_user';
      const u = m.user || {};
      return `
        <div class="modal-backdrop" id="modalBackdrop" role="dialog" aria-modal="true" aria-labelledby="modalTitle">
          <div class="modal">
            <div class="modal-header">
              <h2 id="modalTitle" class="modal-title">${isEdit ? `Редактирование: ${esc(u.login)}` : 'Новый пользователь'}</h2>
              <button type="button" class="btn btn-ghost btn-icon btn-sm" data-action="close-modal" aria-label="Закрыть">${I.close}</button>
            </div>
            <form id="userModalForm">
              <div class="modal-body">
                <div class="field">
                  <label class="field-label" for="uLoginInput">Логин *</label>
                  <input id="uLoginInput" name="login" type="text" class="input" required value="${esc(u.login || '')}" placeholder="Например: ivanov">
                </div>
                <div class="field">
                  <label class="field-label" for="uFullNameInput">ФИО *</label>
                  <input id="uFullNameInput" name="full_name" type="text" class="input" required value="${esc(u.full_name || '')}" placeholder="Иванов С.И.">
                </div>
                <div class="field-row">
                  <div class="field">
                    <label class="field-label" for="uRoleInput">Роль</label>
                    <select id="uRoleInput" name="role" class="select">
                      ${(state.user.role === 'admin' ? ['employee', 'dept_head', 'unit_head', 'admin'] : ['employee', 'dept_head']).map((r) => `<option value="${r}" ${(u.role || 'employee') === r ? 'selected' : ''}>${ROLE_LABELS[r]}</option>`).join('')}
                    </select>
                  </div>
                  <div class="field">
                    <label class="field-label" for="uDeptInput">Отдел</label>
                    <select id="uDeptInput" name="department_id" class="select">
                      <option value="">Без отдела</option>
                      ${state.departments.map((d) => `<option value="${d.id}" ${u.department_id === d.id ? 'selected' : ''}>${esc(d.name)}</option>`).join('')}
                    </select>
                  </div>
                </div>
                <div class="field">
                  <label class="field-label" for="uPassInput">${isEdit ? 'Новый пароль (оставьте пустым, чтобы не менять)' : 'Пароль *'}</label>
                  <input id="uPassInput" name="password" type="password" class="input" minlength="8" autocomplete="new-password" ${isEdit ? '' : 'required'} placeholder="${isEdit ? 'Без изменений' : 'Не менее 8 символов'}">
                </div>
                ${isEdit ? `
                  <label class="checkbox-row">
                    <input type="checkbox" name="is_active" ${u.is_active ? 'checked' : ''}>
                    <span>Учётная запись активна (снятие завершает активные сессии)</span>
                  </label>
                ` : ''}
              </div>
              <div class="modal-footer">
                <button type="button" class="btn btn-secondary" data-action="close-modal">Отмена</button>
                <button type="submit" class="btn btn-primary">${isEdit ? 'Сохранить' : 'Создать пользователя'}</button>
              </div>
            </form>
          </div>
        </div>
      `;
    }

    if (m.type === 'confirm') {
      return `
        <div class="modal-backdrop" id="modalBackdrop" role="dialog" aria-modal="true" aria-labelledby="modalTitle">
          <div class="modal" style="max-width:420px;">
            <div class="modal-header">
              <h2 id="modalTitle" class="modal-title">${esc(m.title)}</h2>
              <button type="button" class="btn btn-ghost btn-icon btn-sm" data-action="close-modal" aria-label="Закрыть">${I.close}</button>
            </div>
            <div class="modal-body">
              <p style="margin:0;color:var(--text-secondary);font-size:13.5px;">${esc(m.message)}</p>
            </div>
            <div class="modal-footer">
              <button type="button" class="btn btn-secondary" data-action="close-modal">Отмена</button>
              <button type="button" class="btn btn-danger" id="confirmOkBtn">${esc(m.confirmLabel || 'Подтвердить')}</button>
            </div>
          </div>
        </div>
      `;
    }
    return '';
  }

  function renderSkeleton() {
    return `
      <div class="card"><div class="card-body" style="display:flex;flex-direction:column;gap:12px;">
        <div class="skeleton" style="height:20px;width:40%;"></div>
        <div class="skeleton" style="height:44px;width:100%;"></div>
        <div class="skeleton" style="height:44px;width:100%;"></div>
        <div class="skeleton" style="height:44px;width:100%;"></div>
      </div></div>
    `;
  }

  function renderErrorState() {
    return `
      <div class="card">
        <div class="empty-state">
          <div class="empty-icon" style="background:var(--danger-bg);color:var(--danger)">${I.alert}</div>
          <h3 class="empty-title">Ошибка загрузки данных</h3>
          <p class="empty-desc">${esc(state.error)}</p>
          <button type="button" class="btn btn-secondary btn-sm" data-action="refresh">${I.refresh}<span>Повторить</span></button>
        </div>
      </div>
    `;
  }

  // =========================================================================
  // Rendering: Main App Shell
  // =========================================================================
  function renderApp() {
    const s = computeStats(state.tasks);
    const pageMeta = {
      dashboard: { title: 'Обзор', sub: 'Сводка по поручениям и приоритетные задачи' },
      tasks: { title: 'Поручения', sub: `Всего доступно: ${s.total}` },
      calendar: { title: 'Календарь сроков', sub: 'Планирование и контроль дедлайнов' },
      import: { title: 'Импорт из Word', sub: 'Загрузка ежемесячного плана (.docx)' },
      reports: { title: 'Отчёты', sub: 'Выгрузка поручений в Word (.docx) и CSV' },
      server: { title: 'Сервер', sub: 'Обновление показателей каждые 10 секунд' },
      admin: { title: 'Команда и отделы', sub: 'Подразделения, роли и учётные записи' },
    }[state.page] || { title: 'Порядок', sub: '' };

    const navItems = [
      { id: 'dashboard', label: 'Обзор', icon: I.dashboard },
      { id: 'tasks', label: 'Поручения', icon: I.tasks, count: s.total - s.done, unread: s.unreadMsgs },
      { id: 'calendar', label: 'Календарь', icon: I.calendar },
    ];
    const adminNav = [];
    if (isManager()) {
      adminNav.push({ id: 'import', label: 'Импорт Word', icon: I.upload });
      adminNav.push({ id: 'reports', label: 'Отчёты', icon: I.barChart });
    }
    if (isAdminOrUnit()) adminNav.push({ id: 'admin', label: 'Команда и отделы', icon: I.users, count: state.users.length || '' });

    if (state.user.role === 'admin') adminNav.push({ id: 'server', label: 'Сервер', icon: I.database, count: '' });
    let viewHtml = '';
    if (state.page === 'dashboard') viewHtml = renderDashboard();
    else if (state.page === 'tasks') viewHtml = renderTasks();
    else if (state.page === 'calendar') viewHtml = renderCalendar();
    else if (state.page === 'import') viewHtml = renderImport();
    else if (state.page === 'reports') viewHtml = renderReports();
    else if (state.page === 'admin') viewHtml = renderAdmin();
    else if (state.page === 'server' && state.user.role === 'admin') viewHtml = renderServer();

    return `
      <a href="#mainContent" class="skip-link">Перейти к содержимому</a>
      <div class="app-shell">
        <div class="sidebar-backdrop ${state.sidebarOpen ? 'open' : ''}" id="sidebarBackdrop"></div>
        <aside class="sidebar ${state.sidebarOpen ? 'open' : ''}" aria-label="Боковая навигация">
          <div class="sidebar-header">
            <div class="sidebar-brand">
              <div class="brand-mark">${I.logo}</div>
              <div class="sidebar-brand-text">
                <div class="sidebar-brand-name truncate">Порядок</div>
                <div class="sidebar-brand-sub">
                  <span id="liveDot" class="live-dot ${state.sseConnected ? '' : 'offline'}"></span>
                  <span id="liveText">${state.sseConnected ? 'В сети • SSE' : 'Локальная сеть'}</span>
                </div>
              </div>
            </div>
            <button type="button" class="btn btn-ghost btn-icon btn-sm mobile-menu-btn" data-action="close-sidebar" aria-label="Закрыть меню">${I.close}</button>
          </div>

          <nav class="sidebar-nav">
            <div class="nav-section-label">Рабочее пространство</div>
            ${navItems.map((n) => `
              <button type="button" class="nav-item ${state.page === n.id ? 'active' : ''}" data-nav="${n.id}" aria-current="${state.page === n.id ? 'page' : 'false'}">
                ${n.icon}<span>${n.label}</span>
                ${n.unread ? `<span class="nav-count unread tabular" title="Непрочитанные сообщения">${n.unread}</span>` : (n.count ? `<span class="nav-count tabular">${n.count}</span>` : '')}
              </button>
            `).join('')}

            ${adminNav.length ? `
              <div class="nav-section-label">Управление</div>
              ${adminNav.map((n) => `
                <button type="button" class="nav-item ${state.page === n.id ? 'active' : ''}" data-nav="${n.id}" aria-current="${state.page === n.id ? 'page' : 'false'}">
                  ${n.icon}<span>${n.label}</span>
                  ${n.count !== '' && n.count !== undefined ? `<span class="nav-count tabular">${n.count}</span>` : ''}
                </button>
              `).join('')}
            ` : ''}
          </nav>

          <div class="sidebar-footer">
            <div class="user-chip">
              <span class="avatar">${esc(initials(state.user.full_name))}</span>
              <div class="user-chip-info">
                <div class="user-chip-name truncate">${esc(state.user.full_name)}</div>
                <div class="user-chip-role truncate">${esc(ROLE_LABELS[state.user.role] || state.user.role)}</div>
              </div>
            </div>
            <div class="sidebar-footer-actions">
              <button type="button" class="btn btn-secondary btn-sm" data-action="toggle-theme" title="${themeActionLabel()}" aria-label="${themeActionLabel()}">
                ${themeToggleContent()}
              </button>
              <button type="button" class="btn btn-ghost btn-sm" data-action="change-password" title="Сменить пароль" aria-label="Сменить пароль">${I.lock}</button>
              <button type="button" class="btn btn-ghost btn-sm" data-action="logout" title="Выйти из аккаунта">
                ${I.logout}<span>Выйти</span>
              </button>
            </div>
          </div>
        </aside>

        <div class="main-col">
          <header class="topbar">
            <button type="button" class="btn btn-ghost btn-icon mobile-menu-btn" data-action="open-sidebar" aria-label="Открыть меню">${I.menu}</button>
            <div class="topbar-title-wrap">
              <h1 class="topbar-title truncate">${pageMeta.title}</h1>
              <div class="topbar-subtitle truncate">${pageMeta.sub}</div>
            </div>

            <div class="global-search input-wrap">
              <span class="input-icon">${I.search}</span>
              <input id="globalSearch" type="search" class="input has-left" style="padding-right:52px;" placeholder="Поиск поручений..." value="${esc(state.search)}" aria-label="Поиск поручений">
              <span class="kbd">Ctrl+K</span>
            </div>

            <div class="topbar-actions">
              <button type="button" class="btn btn-ghost btn-icon theme-quick" data-action="toggle-theme" title="${themeActionLabel()}" aria-label="${themeActionLabel()}">${themeToggleContent(false, true)}</button>
              <button type="button" class="btn btn-ghost btn-icon" data-action="refresh" title="Обновить данные" aria-label="Обновить данные">${I.refresh}</button>
              <button type="button" class="btn btn-primary" data-action="open-new-task" aria-label="Новое поручение">
                ${I.plus}<span class="btn-label-hide">Новое поручение</span>
              </button>
            </div>
          </header>

          <main id="mainContent" class="content" tabindex="-1">
            ${viewHtml}
          </main>
        </div>
      </div>

      ${renderTaskDrawer()}
      ${renderModal()}
    `;
  }

  // =========================================================================
  // Master Render & Event Binding
  // =========================================================================
  function render() {
    const root = document.getElementById('app');
    if (!root) return;
    const activeId = document.activeElement && document.activeElement.id;
    const selStart = document.activeElement && document.activeElement.selectionStart;

    root.innerHTML = state.user ? renderApp() : renderAuth();
    state.drawerJustOpened = false;
    bindEvents();
    syncCommentCooldownBtn();

    if (activeId && ['globalSearch', 'userSearchInput'].includes(activeId)) {
      const el = document.getElementById(activeId);
      if (el) {
        el.focus();
        if (typeof selStart === 'number') el.setSelectionRange(selStart, selStart);
      }
    }
  }

  let searchTimer;
  function bindEvents() {
    const loginForm = document.getElementById('loginForm');
    if (loginForm) {
      loginForm.addEventListener('submit', handleLogin);
      const togglePass = document.getElementById('togglePassBtn');
      const passInput = document.getElementById('passInput');
      if (togglePass && passInput) {
        togglePass.addEventListener('click', () => {
          const showing = passInput.type === 'text';
          passInput.type = showing ? 'password' : 'text';
          togglePass.innerHTML = showing ? I.eye : I.eyeOff;
          togglePass.setAttribute('aria-label', showing ? 'Показать пароль' : 'Скрыть пароль');
        });
      }
    }

    const globalSearch = document.getElementById('globalSearch');
    if (globalSearch) {
      globalSearch.addEventListener('input', (e) => {
        state.search = e.target.value;
        clearTimeout(searchTimer);
        searchTimer = setTimeout(() => {
          if (!state.user || !globalSearch.isConnected) return;
          state.page = 'tasks';
          render();
        }, 170);
      });
    }

    const userSearch = document.getElementById('userSearchInput');
    if (userSearch) {
      userSearch.addEventListener('input', (e) => {
        state.userSearch = e.target.value;
        render();
      });
    }

    const scopeFilter = document.getElementById('scopeFilter');
    if (scopeFilter) {
      scopeFilter.addEventListener('change', (e) => {
        state.filterScope = e.target.value;
        if (state.filterScope === 'archived') {
          loadArchivedTasks();
        } else {
          render();
        }
      });
    }

    const assigneeFilter = document.getElementById('assigneeFilter');
    if (assigneeFilter) assigneeFilter.addEventListener('change', (e) => { state.filterAssignee = e.target.value; render(); });

    const sortFilter = document.getElementById('sortFilter');
    if (sortFilter) sortFilter.addEventListener('change', (e) => { state.sortBy = e.target.value; render(); });

    const sidebarBackdrop = document.getElementById('sidebarBackdrop');
    if (sidebarBackdrop) sidebarBackdrop.addEventListener('click', () => { state.sidebarOpen = false; render(); });

    const drawerBackdrop = document.getElementById('drawerBackdrop');
    if (drawerBackdrop) {
      let drawerDownOnBackdrop = false;
      drawerBackdrop.addEventListener('mousedown', (e) => {
        drawerDownOnBackdrop = e.target === drawerBackdrop;
      });
      drawerBackdrop.addEventListener('click', (e) => {
        if (drawerDownOnBackdrop && e.target === drawerBackdrop) {
          state.selectedTaskId = null;
          render();
        }
        drawerDownOnBackdrop = false;
      });
    }

    const modalBackdrop = document.getElementById('modalBackdrop');
    if (modalBackdrop && state.modal && state.modal.type === 'confirm') {
      let modalDownOnBackdrop = false;
      modalBackdrop.addEventListener('mousedown', (e) => {
        modalDownOnBackdrop = e.target === modalBackdrop;
      });
      modalBackdrop.addEventListener('click', (e) => {
        if (modalDownOnBackdrop && e.target === modalBackdrop) {
          state.modal = null;
          render();
        }
        modalDownOnBackdrop = false;
      });
    }

    const commentForm = document.getElementById('commentForm');
    if (commentForm) commentForm.addEventListener('submit', (e) => submitComment(e, commentForm.dataset.taskId));

    const taskModalForm = document.getElementById('taskModalForm');
    if (taskModalForm) {
      taskModalForm.addEventListener('submit', submitTaskModal);
      const personalChk = document.getElementById('mPersonalChk');
      const wrap = document.getElementById('assigneeFieldWrap');
      const coWrap = document.getElementById('coassigneeFieldWrap');
      if (personalChk) {
        personalChk.addEventListener('change', () => {
          if (wrap) wrap.classList.toggle('hidden', personalChk.checked);
          if (coWrap) coWrap.classList.toggle('hidden', personalChk.checked);
        });
      }
    }

    const rescheduleModalForm = document.getElementById('rescheduleModalForm');
    if (rescheduleModalForm) {
      rescheduleModalForm.addEventListener('submit', async (e) => {
        e.preventDefault();
        const newDate = e.target.new_date.value;
        const reason = e.target.reason.value.trim();
        if (!newDate || !reason) { toast('Укажите новую дату и причину переноса', 'error'); return; }
        const tid = rescheduleModalForm.dataset.taskId;
        state.modal = null;
        await runWorkflowAction(tid, 'request_reschedule', reason, newDate);
      });
    }

    const rejectRescheduleForm = document.getElementById('rejectRescheduleForm');
    if (rejectRescheduleForm) {
      rejectRescheduleForm.addEventListener('submit', async (e) => {
        e.preventDefault();
        const reason = e.target.reason.value.trim() || 'Перенос отклонён';
        const tid = rejectRescheduleForm.dataset.taskId;
        state.modal = null;
        await runWorkflowAction(tid, 'reject_reschedule', reason);
      });
    }

    const attUploadBtn = document.getElementById('attUploadBtn');
    const attFileInput = document.getElementById('attFileInput');
    if (attUploadBtn && attFileInput) {
      attUploadBtn.addEventListener('click', () => attFileInput.click());
      attFileInput.addEventListener('change', () => {
        if (attFileInput.files && attFileInput.files[0]) {
          uploadAttachment(attFileInput.dataset.taskId, attFileInput.files[0]);
          attFileInput.value = '';
        }
      });
    }

    const repMonth = document.getElementById('repMonth');
    if (repMonth) repMonth.addEventListener('change', (e) => { state.reportMonth = e.target.value; render(); });
    const repDateFrom = document.getElementById('repDateFrom');
    if (repDateFrom) repDateFrom.addEventListener('change', (e) => { state.reportDateFrom = e.target.value; render(); });
    const repDateTo = document.getElementById('repDateTo');
    if (repDateTo) repDateTo.addEventListener('change', (e) => { state.reportDateTo = e.target.value; render(); });
    const repIncArchived = document.getElementById('repIncArchived');
    if (repIncArchived) repIncArchived.addEventListener('change', (e) => { state.reportIncludeArchived = e.target.checked; });

    const returnModalForm = document.getElementById('returnModalForm');
    if (returnModalForm) {
      returnModalForm.addEventListener('submit', async (e) => {
        e.preventDefault();
        const reason = e.target.reason.value.trim();
        if (!reason) { toast('Укажите причину возврата', 'error'); return; }
        const tid = returnModalForm.dataset.taskId;
        state.modal = null;
        await runWorkflowAction(tid, 'return', reason);
      });
    }

    const submitRefModalForm = document.getElementById('submitRefModalForm');
    if (submitRefModalForm) {
      const refInp = document.getElementById('submitRefInput');
      const noRefChk = document.getElementById('submitNoRefChk');
      if (refInp) {
        refInp.addEventListener('input', (e) => {
          if (state.modal && state.modal.type === 'submit_ref') state.modal.refVal = e.target.value;
        });
      }
      if (noRefChk) {
        noRefChk.addEventListener('change', (e) => {
          if (state.modal && state.modal.type === 'submit_ref') {
            state.modal.noRef = e.target.checked;
            if (e.target.checked) state.modal.refVal = '';
            render();
          }
        });
      }
      submitRefModalForm.addEventListener('submit', async (e) => {
        e.preventDefault();
        await confirmSubmitWithRef(submitRefModalForm.dataset.taskId);
      });
    }

    const deptModalForm = document.getElementById('deptModalForm');
    if (deptModalForm) deptModalForm.addEventListener('submit', submitDeptModal);

    const userModalForm = document.getElementById('userModalForm');
    const passwordModalForm = document.getElementById('passwordModalForm');
    if (passwordModalForm) passwordModalForm.addEventListener('submit', submitPasswordModal);
    if (userModalForm) userModalForm.addEventListener('submit', submitUserModal);

    const clientUpdateForm = document.getElementById('clientUpdateForm');
    if (clientUpdateForm) clientUpdateForm.addEventListener('submit', uploadClientUpdate);

    const confirmOkBtn = document.getElementById('confirmOkBtn');
    if (confirmOkBtn && state.modal && typeof state.modal.onConfirm === 'function') {
      confirmOkBtn.addEventListener('click', () => state.modal.onConfirm());
    }

    // Word import dropzone
    const dz = document.getElementById('docxDropzone');
    const fi = document.getElementById('docxInput');
    if (dz && fi) {
      dz.addEventListener('click', () => fi.click());
      dz.addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); fi.click(); } });
      dz.addEventListener('dragover', (e) => { e.preventDefault(); dz.classList.add('dragover'); });
      dz.addEventListener('dragleave', () => dz.classList.remove('dragover'));
      dz.addEventListener('drop', (e) => {
        e.preventDefault();
        dz.classList.remove('dragover');
        if (e.dataTransfer.files && e.dataTransfer.files[0]) {
          state.importFile = e.dataTransfer.files[0];
          state.importPreview = null;
          state.importErrorDetails = null;
          if (!state.importPlanName || state.importPlanName === 'План работы') {
            state.importPlanName = state.importFile.name.replace(/\.docx$/i, '') || 'План работы';
          }
          render();
        }
      });
      fi.addEventListener('change', () => {
        if (fi.files && fi.files[0]) {
          state.importFile = fi.files[0];
          state.importPreview = null;
          state.importErrorDetails = null;
          if (!state.importPlanName || state.importPlanName === 'План работы') {
            state.importPlanName = state.importFile.name.replace(/\.docx$/i, '') || 'План работы';
          }
          render();
        }
      });
    }
    const planNameInp = document.getElementById('importPlanNameInp');
    if (planNameInp) planNameInp.addEventListener('input', (e) => { state.importPlanName = e.target.value; });
    const periodInp = document.getElementById('importPeriodInp');
    if (periodInp) periodInp.addEventListener('input', (e) => { state.importPeriod = e.target.value; });
    const deptSel = document.getElementById('importDeptSel');
    if (deptSel) deptSel.addEventListener('change', (e) => { state.importDeptId = e.target.value; });

    const startImportBtn = document.getElementById('startImportBtn');
    if (startImportBtn) startImportBtn.addEventListener('click', () => runDocxImport());

    const previewPlanBtn = document.getElementById('previewPlanReplaceBtn');
    if (previewPlanBtn) previewPlanBtn.addEventListener('click', () => runDocxPlanPreview());

    const applyPlanBtn = document.getElementById('applyPlanReplaceBtn');
    if (applyPlanBtn) applyPlanBtn.addEventListener('click', () => applyDocxPlanPreview());

    const cancelPlanBtn = document.getElementById('cancelPlanPreviewBtn');
    if (cancelPlanBtn) cancelPlanBtn.addEventListener('click', () => { state.importPreview = null; render(); });

    const clearImportBtn = document.getElementById('clearImportBtn');
    if (clearImportBtn) {
      clearImportBtn.addEventListener('click', () => {
        state.importFile = null;
        state.importPreview = null;
        state.importResult = null;
        state.importErrorDetails = null;
        render();
      });
    }
  }

  async function confirmSubmitWithRef(tid) {
    const inp = document.getElementById('submitRefInput');
    const chk = document.getElementById('submitNoRefChk');
    const noRef = chk ? chk.checked : Boolean(state.modal && state.modal.noRef);
    const refVal = noRef ? '' : ((inp ? inp.value.trim() : '') || String((state.modal && state.modal.refVal) || '').trim());
    if (!noRef && !refVal) {
      toast('Введите реквизит выполнения или отметьте «Без реквизитов»', 'error');
      return;
    }
    state.modal = null;
    render();
    await runWorkflowAction(tid, 'submit', '', '', refVal);
  }

  // Global delegated click handler
  document.addEventListener('click', (e) => {
    const target = e.target.closest('[data-action], [data-nav], [data-jump-status], [data-filter-status], [data-set-view], [data-wf], [data-open-task], [data-drawer-tab], [data-cal-nav], [data-cal-date], [data-edit-user], [data-dl-att], [data-del-att]');
    if (!target) return;

    if (target.closest('[data-stop-prop="1"]') && target.hasAttribute('data-open-task') && e.target.closest('button[data-wf]')) {
      return;
    }

    if (target.dataset.wf) {
      e.stopPropagation();
      const tid = target.dataset.taskId;
      const wf = target.dataset.wf;
      if (wf === 'submit') {
        const t = state.tasks.find((x) => x.id === tid);
        if (t && !t.is_personal) {
          const inp = (state.selectedTaskId === tid) ? document.getElementById('drawerCompletionRef') : null;
          const curRef = (inp ? inp.value.trim() : '') || String(t.completion_ref || '').trim();
          if (!curRef) {
            state.modal = { type: 'submit_ref', taskId: tid };
            render();
            return;
          }
          runWorkflowAction(tid, 'submit', '', '', curRef);
          return;
        }
      }
      runWorkflowAction(tid, wf);
      return;
    }

    if (target.dataset.nav) {
      state.page = target.dataset.nav;
      if (state.page === 'server') fetchMetrics();
      state.sidebarOpen = false;
      if (state.page === 'admin' && isAdminOrUnit()) loadClientUpdateInfo().then(() => render());
      render();
      return;
    }

    if (target.dataset.jumpStatus) {
      state.search = state.filterAssignee = '';
      state.filterScope = 'all';
      state.filterStatus = target.dataset.jumpStatus;
      state.page = 'tasks';
      render();
      return;
    }

    if (target.dataset.filterStatus) {
      state.filterStatus = target.dataset.filterStatus;
      render();
      return;
    }

    if (target.dataset.setView) {
      state.taskView = target.dataset.setView;
      localStorage.setItem('tw_view', state.taskView);
      render();
      return;
    }

    if (target.dataset.openTask) {
      state.drawerJustOpened = state.selectedTaskId !== target.dataset.openTask;
      state.selectedTaskId = target.dataset.openTask;
      state.drawerTab = 'comments';
      markTaskRead(target.dataset.openTask);
      render();
      return;
    }

    if (target.dataset.drawerTab) {
      state.drawerTab = target.dataset.drawerTab;
      if (state.drawerTab === 'comments' && state.selectedTaskId) {
        markTaskRead(state.selectedTaskId);
      }
      if (state.drawerTab === 'history' && state.selectedTaskId) {
        loadTaskHistory(state.selectedTaskId);
      } else {
        render();
      }
      return;
    }

    if (target.dataset.calNav) {
      const dir = target.dataset.calNav;
      if (dir === 'today') {
        const now = new Date();
        state.calYear = now.getFullYear();
        state.calMonth = now.getMonth();
        state.calSelectedDate = todayIso();
      } else if (dir === 'prev') {
        state.calMonth--;
        if (state.calMonth < 0) { state.calMonth = 11; state.calYear--; }
      } else if (dir === 'next') {
        state.calMonth++;
        if (state.calMonth > 11) { state.calMonth = 0; state.calYear++; }
      }
      render();
      return;
    }

    if (target.dataset.calDate) {
      state.calSelectedDate = target.dataset.calDate;
      render();
      return;
    }

    if (target.dataset.editUser) {
      const u = state.users.find((x) => String(x.id) === target.dataset.editUser);
      if (u) { state.modal = { type: 'edit_user', user: u }; render(); }
      return;
    }

    if (target.dataset.dlAtt) {
      downloadBlob(`/api/attachments/${encodeURIComponent(target.dataset.dlAtt)}`, target.dataset.attName || 'file')
        .catch((err) => toast(err.message, 'error'));
      return;
    }

    if (target.dataset.delAtt) {
      const attId = target.dataset.delAtt;
      const tid = target.dataset.taskId;
      state.modal = {
        type: 'confirm',
        title: 'Удалить вложение?',
        message: 'Файл будет удалён с сервера без возможности восстановления.',
        confirmLabel: 'Удалить',
        onConfirm: () => { state.modal = null; deleteAttachment(attId, tid); },
      };
      render();
      return;
    }

    const act = target.dataset.action;
    if (act === 'toggle-theme') toggleTheme();
    else if (act === 'logout') handleLogout();
    else if (act === 'change-password') { state.modal = { type: 'change_password' }; render(); }
    else if (act === 'previous-page' || act === 'next-page') {
      state.taskPage += act === 'next-page' ? 1 : -1;
      render();
      window.scrollTo(0, 0);
    }
    else if (act === 'refresh') {
      if (state.page === 'server') fetchMetrics();
      else refreshData();
    }
    else if (act === 'open-sidebar') { state.sidebarOpen = true; render(); }
    else if (act === 'close-sidebar') { state.sidebarOpen = false; render(); }
    else if (act === 'close-drawer') { state.selectedTaskId = null; render(); }
    else if (act === 'close-modal') { state.modal = null; render(); }
    else if (act === 'reset-filters') {
      state.filterStatus = 'all'; state.filterScope = 'all'; state.filterAssignee = ''; state.search = '';
      render();
    } else if (act === 'open-new-task') {
      state.modal = { type: 'new_task' };
      render();
    } else if (act === 'open-new-task-date') {
      state.modal = { type: 'new_task', date: target.dataset.date };
      render();
    } else if (act === 'open-edit-task') {
      const t = findTaskById(target.dataset.taskId);
      if (t) { state.modal = { type: 'edit_task', task: t }; render(); }
    } else if (act === 'open-return') {
      state.modal = { type: 'return_task', taskId: target.dataset.taskId };
      render();
    } else if (act === 'open-reschedule') {
      state.modal = { type: 'reschedule_task', taskId: target.dataset.taskId };
      render();
    } else if (act === 'open-reject-reschedule') {
      state.modal = { type: 'reject_reschedule', taskId: target.dataset.taskId };
      render();
    } else if (act === 'download-task-zip') {
      downloadBlob(`/api/tasks/${encodeURIComponent(target.dataset.taskId)}/archive`, 'task_archive.zip')
        .catch((err) => toast(err.message, 'error'));
    } else if (act === 'confirm-submit-ref') {
      confirmSubmitWithRef(target.dataset.taskId);
    } else if (act === 'save-completion-ref') {
      const inp = document.getElementById('drawerCompletionRef');
      const val = inp ? inp.value.trim() : '';
      api(`/api/tasks/${encodeURIComponent(target.dataset.taskId)}`, {
        method: 'PATCH',
        json: { completion_ref: val },
      })
        .then(() => { toast('Реквизит выполнения сохранён', 'success'); return loadTasks(); })
        .then(() => render())
        .catch((err) => toast(err.message, 'error'));
    } else if (act === 'save-and-submit-ref') {
      const tid = target.dataset.taskId;
      const t = findTaskById(tid);
      const inp = document.getElementById('drawerCompletionRef');
      const val = inp ? inp.value.trim() : '';
      if (t && !t.is_personal && !val) {
        state.modal = { type: 'submit_ref', taskId: tid };
        render();
      } else {
        runWorkflowAction(tid, 'submit', '', '', val);
      }
    } else if (act === 'clear-report-month') {
      state.reportMonth = '';
      render();
    } else if (act === 'export-docx') {
      exportReport('docx');
    } else if (act === 'export-csv') {
      exportReport('csv');
    } else if (act === 'download-backup') {
      downloadBackup();
    } else if (act === 'confirm-delete-task') {
      const tid = target.dataset.taskId;
      const t = findTaskById(tid);
      const isPers = Boolean(t && t.is_personal);
      state.modal = {
        type: 'confirm',
        title: isPers ? 'Удалить личную задачу?' : 'Переместить поручение в архив?',
        message: isPers
          ? 'Личная задача, её обсуждение и файлы будут удалены без возможности восстановления.'
          : 'Поручение будет скрыто из активного списка. Файлы, обсуждение и история сохранятся в архиве.',
        confirmLabel: isPers ? 'Удалить' : 'В архив',
        onConfirm: () => deleteTask(tid, false),
      };
      render();
    } else if (act === 'confirm-perm-delete-task') {
      const tid = target.dataset.taskId;
      state.modal = {
        type: 'confirm',
        title: 'Удалить поручение навсегда?',
        message: 'Поручение, все прикреплённые файлы, обсуждение и история будут удалены окончательно.',
        confirmLabel: 'Удалить навсегда',
        onConfirm: () => deleteTask(tid, true),
      };
      render();
    } else if (act === 'open-new-dept') {
      state.modal = { type: 'new_dept' };
      render();
    } else if (act === 'open-edit-dept') {
      const did = Number(target.dataset.deptId);
      const dept = state.departments.find((d) => d.id === did);
      if (dept) { state.modal = { type: 'edit_dept', dept }; render(); }
    } else if (act === 'confirm-delete-dept') {
      const did = Number(target.dataset.deptId);
      const dept = state.departments.find((d) => d.id === did);
      state.modal = {
        type: 'confirm',
        title: `Удалить «${dept ? dept.name : 'подразделение'}»?`,
        message: 'Дочерние отделы будут переподчинены вышестоящему уровню, а сотрудники и задачи сохранятся без привязки к этому отделу.',
        confirmLabel: 'Удалить',
        onConfirm: () => deleteDepartment(did),
      };
      render();
    } else if (act === 'confirm-delete-user') {
      const uid = Number(target.dataset.userId);
      const u = state.users.find((x) => x.id === uid);
      state.modal = {
        type: 'confirm',
        title: `Удалить пользователя «${u ? u.full_name : ''}»?`,
        message: 'Учётная запись и личные задачи будут удалены. Рабочие поручения останутся в системе в статусе «Требует привязки» для переназначения.',
        confirmLabel: 'Удалить пользователя',
        onConfirm: () => deleteUser(uid),
      };
      render();
    } else if (act === 'open-new-user') {
      state.modal = { type: 'new_user' };
      render();
    }
  });

  // Global keyboard shortcuts (Ctrl+K search, Escape closes modals/drawers)
  document.addEventListener('keydown', (e) => {
    if ((e.key === 'Enter' || e.key === ' ') && e.target.matches('[data-cal-date]')) {
      e.preventDefault();
      const date = e.target.dataset.calDate;
      e.target.click();
      document.querySelector('[data-cal-date="' + date + '"]')?.focus({ preventScroll: true });
    } else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
      e.preventDefault();
      const el = document.getElementById('globalSearch');
      if (el) { el.focus(); el.select(); }
    } else if (e.key === 'Escape') {
      if (state.modal) { state.modal = null; render(); }
      else if (state.selectedTaskId) { state.selectedTaskId = null; render(); }
      else if (state.sidebarOpen) { state.sidebarOpen = false; render(); }
    }
  });

  // Cookies are shared by tabs. Reload when another tab intentionally switches
  // accounts or logs out; guarded authenticated requests also prevent stale writes.
  window.addEventListener('storage', (ev) => {
    if (ev.key === 'tw_session_change') location.reload();
    else if (ev.key === 'tw_theme' && ['light', 'dark'].includes(ev.newValue)) applyTheme(ev.newValue, false);
  });
  initSession();
})();
"""
