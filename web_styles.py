"""Design system CSS for TaskWidget Offline web application.

Self-contained, 100% offline stylesheet (no CDN/external fonts) with Light/Dark
themes, WCAG 2.2 AA contrast tokens, responsive layout, and functional motion.
"""

APP_CSS = r"""/* ==========================================================================
   TaskWidget Design System — Tokens (Light & Dark)
   ========================================================================== */
:root {
  color-scheme: light;
  /* Calm blue/slate surfaces; text accents and solid actions are distinct. */
  --bg-app: #f4f6fb;
  --bg-sidebar: #ffffff;
  --bg-surface: #ffffff;
  --bg-surface-subtle: #f1f5fa;
  --bg-surface-hover: #f6f9fd;
  --bg-surface-active: #eaf1ff;
  --bg-overlay: rgba(15, 23, 42, 0.48);
  --auth-glow: rgba(37, 99, 235, 0.07);

  --border-subtle: #dce4ef;
  --border-default: #c5d0df;
  --border-strong: #94a3b8;
  --control-border: #74869c;

  --text-primary: #17263c;
  --text-secondary: #44556c;
  --text-muted: #5a6c85;
  --text-inverse: #ffffff;
  --disabled-bg: #e8eef5;
  --disabled-text: #5a6c85;

  --accent: #1d4ed8;
  --accent-solid: #2563eb;
  --accent-hover: #1d4ed8;
  --accent-soft: #eaf1ff;
  --accent-border: #9dbbf4;
  --ring: rgba(37, 99, 235, 0.28);

  /* Semantic statuses: contrast-safe foreground + soft tint or solid action. */
  --success: #047857;
  --success-solid: #047857;
  --success-hover: #065f46;
  --success-bg: #ecfdf5;
  --success-border: #a7f3d0;
  --success-text: #065f46;

  --warning: #92400e;
  --warning-bg: #fffbeb;
  --warning-border: #f7d58b;
  --warning-text: #92400e;

  --danger: #b91c1c;
  --danger-solid: #b91c1c;
  --danger-hover: #991b1b;
  --danger-bg: #fef2f2;
  --danger-border: #f5baba;
  --danger-text: #991b1b;

  --info: #0369a1;
  --info-bg: #f0f9ff;
  --info-border: #bae6fd;
  --info-text: #075985;

  --violet: #6d28d9;
  --violet-bg: #f5f3ff;
  --violet-border: #ddd6fe;
  --violet-text: #5b21b6;

  /* Typography */
  --font-sans: "Segoe UI Variable", "Segoe UI", -apple-system, BlinkMacSystemFont, "Inter", Roboto, Helvetica, Arial, sans-serif;
  --font-mono: "Cascadia Code", "Consolas", ui-monospace, SFMono-Regular, Menlo, monospace;

  /* Radii */
  --radius-xs: 4px;
  --radius-sm: 6px;
  --radius-md: 9px;
  --radius-lg: 14px;
  --radius-xl: 18px;
  --radius-full: 9999px;

  /* Shadows */
  --shadow-xs: 0 1px 2px rgba(15, 23, 42, 0.04);
  --shadow-sm: 0 1px 3px rgba(15, 23, 42, 0.06), 0 1px 2px rgba(15, 23, 42, 0.04);
  --shadow-md: 0 4px 12px rgba(15, 23, 42, 0.08), 0 2px 4px rgba(15, 23, 42, 0.04);
  --shadow-lg: 0 16px 36px rgba(15, 23, 42, 0.14), 0 4px 12px rgba(15, 23, 42, 0.06);

  /* Layout */
  --sidebar-w: 248px;
  --header-h: 64px;

  /* Motion */
  --ease: cubic-bezier(0.2, 0, 0, 1);
  --dur-fast: 140ms;
  --dur-med: 220ms;
}

[data-theme="dark"] {
  color-scheme: dark;
  --bg-app: #0f141e;
  --bg-sidebar: #131c2a;
  --bg-surface: #172333;
  --bg-surface-subtle: #1d2c40;
  --bg-surface-hover: #24354c;
  --bg-surface-active: #1f3658;
  --bg-overlay: rgba(2, 6, 23, 0.74);
  --auth-glow: rgba(96, 165, 250, 0.10);

  --border-subtle: #2b3c53;
  --border-default: #41536c;
  --border-strong: #657f9d;
  --control-border: #7890aa;

  --text-primary: #f1f5fb;
  --text-secondary: #c6d3e4;
  --text-muted: #adbed2;
  --text-inverse: #ffffff;
  --disabled-bg: #26364b;
  --disabled-text: #adbed2;

  --accent: #9cc4ff;
  --accent-solid: #2a65e7;
  --accent-hover: #2f6dea;
  --accent-soft: #203653;
  --accent-border: #466c9f;
  --ring: rgba(156, 196, 255, 0.35);

  --success: #6ee7b7;
  --success-solid: #087c59;
  --success-hover: #047857;
  --success-bg: #173a35;
  --success-border: #2a715b;
  --success-text: #86efc0;

  --warning: #fcd34d;
  --warning-bg: #403522;
  --warning-border: #886b30;
  --warning-text: #fcd34d;

  --danger: #fca5a5;
  --danger-solid: #c12a2a;
  --danger-hover: #b91c1c;
  --danger-bg: #412a34;
  --danger-border: #84505c;
  --danger-text: #fecaca;

  --info: #7dd3fc;
  --info-bg: #19374e;
  --info-border: #376684;
  --info-text: #a5e1ff;

  --violet: #c4b5fd;
  --violet-bg: #332c4b;
  --violet-border: #6c5a91;
  --violet-text: #d5c9ff;

  --shadow-xs: 0 1px 2px rgba(0, 0, 0, 0.25);
  --shadow-sm: 0 2px 6px rgba(0, 0, 0, 0.32);
  --shadow-md: 0 8px 20px rgba(0, 0, 0, 0.42);
  --shadow-lg: 0 20px 44px rgba(0, 0, 0, 0.6);
}

/* ==========================================================================
   Reset & Base
   ========================================================================== */
*, *::before, *::after { box-sizing: border-box; }

html, .sidebar-nav, .drawer-body, .modal, .table-wrap, .coassignee-box {
  scrollbar-color: var(--control-border) var(--bg-app);
  scrollbar-width: thin;
}

html, body {
  margin: 0;
  padding: 0;
  height: 100%;
  background: var(--bg-app);
  color: var(--text-primary);
  font-family: var(--font-sans);
  font-size: 14px;
  line-height: 1.5;
  -webkit-font-smoothing: antialiased;
  overflow-x: hidden;
}

button, input, select, textarea {
  font: inherit;
  color: inherit;
}

a { color: var(--accent); text-decoration: none; }
a:hover { text-decoration: underline; }

:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: 2px;
}

.sr-only {
  position: absolute;
  width: 1px;
  height: 1px;
  padding: 0;
  margin: -1px;
  overflow: hidden;
  clip: rect(0, 0, 0, 0);
  white-space: nowrap;
  border: 0;
}

.skip-link {
  position: fixed;
  top: -100px;
  left: 16px;
  z-index: 9999;
  padding: 8px 14px;
  background: var(--accent-solid);
  color: var(--text-inverse);
  border-radius: var(--radius-md);
  font-weight: 600;
  transition: top var(--dur-fast) var(--ease);
}
.skip-link:focus { top: 12px; }

.hidden { display: none !important; }
.tabular { font-variant-numeric: tabular-nums; }
.truncate { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }

/* ==========================================================================
   Buttons
   ========================================================================== */
.btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  height: 36px;
  padding: 0 14px;
  border-radius: var(--radius-md);
  border: 1px solid transparent;
  font-size: 13.5px;
  font-weight: 600;
  line-height: 1.15;
  cursor: pointer;
  white-space: nowrap;
  transition: background var(--dur-fast) var(--ease), border-color var(--dur-fast) var(--ease),
              color var(--dur-fast) var(--ease), transform var(--dur-fast) var(--ease), box-shadow var(--dur-fast) var(--ease);
}
.btn:active:not(:disabled) { transform: scale(0.98); }
.btn svg { width: 16px; height: 16px; flex-shrink: 0; }

.btn-primary {
  background: var(--accent-solid);
  color: var(--text-inverse);
  box-shadow: var(--shadow-xs);
}
.btn-primary:hover:not(:disabled) { background: var(--accent-hover); }

.btn-secondary {
  background: var(--bg-surface);
  color: var(--text-primary);
  border-color: var(--control-border);
  box-shadow: var(--shadow-xs);
}
.btn-secondary:hover:not(:disabled) {
  background: var(--bg-surface-hover);
  border-color: var(--accent);
}

.btn-ghost {
  background: transparent;
  color: var(--text-secondary);
}
.btn-ghost:hover:not(:disabled) {
  background: var(--bg-surface-subtle);
  color: var(--text-primary);
}

.btn-danger {
  background: var(--danger-solid);
  color: var(--text-inverse);
  border-color: var(--danger-solid);
}
.btn-danger:hover:not(:disabled) { background: var(--danger-hover); }

.btn-danger-soft {
  background: var(--danger-bg);
  color: var(--danger-text);
  border-color: var(--danger-border);
}
.btn-danger-soft:hover:not(:disabled) {
  background: var(--danger-solid);
  color: var(--text-inverse);
  border-color: var(--danger);
}

.btn-success-soft {
  background: var(--success-bg);
  color: var(--success-text);
  border-color: var(--success-border);
}
.btn-success-soft:hover:not(:disabled) {
  background: var(--success-solid);
  color: var(--text-inverse);
  border-color: var(--success);
}

.btn-sm { height: 30px; padding: 0 10px; font-size: 12.5px; gap: 6px; }
.btn-sm svg { width: 14px; height: 14px; }
.btn-lg { height: 42px; padding: 0 18px; font-size: 14.5px; }
.btn-icon { width: 34px; height: 34px; padding: 0; }
.btn-icon.btn-sm { width: 28px; height: 28px; }

.btn:disabled {
  opacity: 1;
  color: var(--disabled-text);
  background: var(--disabled-bg);
  border-color: var(--border-default);
  box-shadow: none;
  cursor: not-allowed;
}

/* ==========================================================================
   Form Controls
   ========================================================================== */
.field { display: flex; flex-direction: column; gap: 7px; min-width: 0; }
.field-row { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: 14px; }
.field-label {
  font-size: 12.5px;
  font-weight: 500;
  color: var(--text-secondary);
}
.field-hint { font-size: 12px; color: var(--text-muted); }

.input, .select, .textarea {
  width: 100%;
  background: var(--bg-surface);
  color: var(--text-primary);
  border: 1px solid var(--control-border);
  border-radius: var(--radius-md);
  padding: 0 12px;
  height: 38px;
  min-width: 0;
  font-size: 13.5px;
  transition: border-color var(--dur-fast) var(--ease), box-shadow var(--dur-fast) var(--ease);
}
.textarea {
  height: auto;
  min-height: 84px;
  padding: 9px 11px;
  resize: vertical;
  line-height: 1.5;
}
.input:hover, .select:hover, .textarea:hover { border-color: var(--accent); }
.input:focus, .select:focus, .textarea:focus {
  outline: 2px solid var(--accent);
  outline-offset: 1px;
  border-color: var(--accent);
  box-shadow: 0 0 0 4px var(--ring);
}
.input::placeholder, .textarea::placeholder { color: var(--text-muted); opacity: 1; }
.select option, .select optgroup { background: var(--bg-surface); color: var(--text-primary); }
.input:disabled, .select:disabled, .textarea:disabled,
.input[readonly], .textarea[readonly] {
  background: var(--disabled-bg);
  color: var(--disabled-text);
  border-color: var(--border-default);
}
.input:disabled, .select:disabled, .textarea:disabled { cursor: not-allowed; }
input[type="checkbox"], input[type="radio"] { accent-color: var(--accent-solid); }
.input[type="file"] {
  height: auto;
  min-height: 38px;
  padding: 4px 8px 4px 4px;
  cursor: pointer;
  overflow: hidden;
}
.input[type="file"]::file-selector-button {
  font: inherit;
  color: var(--text-primary);
  background: var(--bg-surface-subtle);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-sm);
  padding: 5px 9px;
  margin-right: 8px;
  cursor: pointer;
}
.input[type="file"]::file-selector-button:hover {
  background: var(--bg-surface-active);
  border-color: var(--accent);
}

.input-wrap { position: relative; display: flex; align-items: center; }
.input-wrap .input-icon {
  position: absolute;
  left: 11px;
  color: var(--text-muted);
  pointer-events: none;
  display: inline-flex;
}
.input-wrap .input-icon svg { width: 15px; height: 15px; }
.input-wrap .input.has-left { padding-left: 34px; }
.input-wrap .input.has-right { padding-right: 38px; }
.input-wrap .input-action {
  position: absolute;
  right: 4px;
  background: transparent;
  border: none;
  color: var(--text-muted);
  width: 28px;
  height: 28px;
  border-radius: var(--radius-sm);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
}
.input-wrap .input-action:hover { color: var(--text-primary); background: var(--bg-surface-subtle); }

.checkbox-row {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  font-size: 13.5px;
  color: var(--text-secondary);
  cursor: pointer;
  user-select: none;
}
.checkbox-row input[type="checkbox"] {
  width: 16px;
  height: 16px;
  accent-color: var(--accent-solid);
  cursor: pointer;
  margin: 0;
}

/* ==========================================================================
   Badges & Pills
   ========================================================================== */
.badge {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 2px 8px;
  border-radius: var(--radius-full);
  font-size: 12px;
  font-weight: 500;
  line-height: 1.4;
  border: 1px solid transparent;
  white-space: nowrap;
}
.badge-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: currentColor;
  flex-shrink: 0;
}
.badge-neutral { background: var(--bg-surface-subtle); color: var(--text-secondary); border-color: var(--border-subtle); }
.badge-info { background: var(--info-bg); color: var(--info-text); border-color: var(--info-border); }
.badge-warning { background: var(--warning-bg); color: var(--warning-text); border-color: var(--warning-border); }
.badge-danger { background: var(--danger-bg); color: var(--danger-text); border-color: var(--danger-border); }
.badge-success { background: var(--success-bg); color: var(--success-text); border-color: var(--success-border); }
.badge-violet { background: var(--violet-bg); color: var(--violet-text); border-color: var(--violet-border); }
.badge-accent { background: var(--accent-soft); color: var(--accent); border-color: var(--accent-border); }

/* ==========================================================================
   Login Screen
   ========================================================================== */
.auth-screen {
  min-height: 100vh;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  padding: 76px 18px 28px;
  background: radial-gradient(ellipse at 50% 20%, var(--auth-glow), transparent 60%), var(--bg-app);
  position: relative;
}
.auth-topbar {
  position: fixed;
  top: 16px;
  right: 16px;
  display: flex;
  align-items: center;
  gap: 8px;
}
.auth-card {
  width: 100%;
  max-width: 420px;
  background: var(--bg-surface);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-xl);
  padding: 34px 32px;
  box-shadow: var(--shadow-md);
}
.auth-brand {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-bottom: 24px;
}
.brand-mark {
  width: 44px;
  height: 44px;
  border-radius: 12px;
  background: var(--accent-solid);
  color: var(--text-inverse);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  font-weight: 700;
  flex-shrink: 0;
  box-shadow: var(--shadow-xs);
}
.brand-mark svg { width: 23px; height: 23px; }
.auth-title { margin: 0; font-size: 23px; font-weight: 700; letter-spacing: -0.02em; }
.auth-subtitle { margin: 2px 0 0; font-size: 13px; color: var(--text-muted); }
.auth-form { display: flex; flex-direction: column; gap: 16px; }
.auth-alert {
  padding: 10px 12px;
  border-radius: var(--radius-md);
  background: var(--danger-bg);
  border: 1px solid var(--danger-border);
  color: var(--danger-text);
  font-size: 13px;
  display: flex;
  align-items: flex-start;
  gap: 8px;
}
.auth-footer {
  margin-top: 20px;
  padding-top: 16px;
  border-top: 1px solid var(--border-subtle);
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: 12px;
  color: var(--text-muted);
}

/* ==========================================================================
   App Shell (Sidebar + Header + Main)
   ========================================================================== */
.app-shell {
  display: flex;
  min-height: 100vh;
  width: 100%;
}

.sidebar {
  width: var(--sidebar-w);
  flex-shrink: 0;
  background: var(--bg-sidebar);
  border-right: 1px solid var(--border-subtle);
  display: flex;
  flex-direction: column;
  position: fixed;
  top: 0;
  bottom: 0;
  left: 0;
  z-index: 40;
  transition: transform var(--dur-med) var(--ease);
}

.sidebar-header {
  height: var(--header-h);
  padding: 0 16px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  border-bottom: 1px solid var(--border-subtle);
  gap: 10px;
}
.sidebar-brand {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
}
.sidebar-brand .brand-mark { width: 30px; height: 30px; border-radius: 8px; }
.sidebar-brand .brand-mark svg { width: 16px; height: 16px; }
.sidebar-brand-text { min-width: 0; }
.sidebar-brand-name {
  font-size: 14.5px;
  font-weight: 650;
  letter-spacing: -0.015em;
  line-height: 1.2;
}
.sidebar-brand-sub {
  font-size: 11.5px;
  color: var(--text-muted);
  display: flex;
  align-items: center;
  gap: 5px;
}
.live-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--success);
  display: inline-block;
  flex-shrink: 0;
}
.live-dot.offline { background: var(--warning); }

.sidebar-nav {
  flex: 1;
  overflow-y: auto;
  padding: 12px 10px;
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.nav-section-label {
  padding: 12px 10px 6px;
  font-size: 11px;
  font-weight: 600;
  text-transform: uppercase;
  letter-spacing: 0.05em;
  color: var(--text-muted);
}
.nav-item {
  display: flex;
  align-items: center;
  gap: 10px;
  width: 100%;
  min-height: 40px;
  padding: 9px 11px;
  border-radius: var(--radius-md);
  border: 1px solid transparent;
  background: transparent;
  color: var(--text-secondary);
  font-size: 13.5px;
  font-weight: 500;
  cursor: pointer;
  text-align: left;
  transition: background var(--dur-fast) var(--ease), color var(--dur-fast) var(--ease);
}
.nav-item svg { width: 17px; height: 17px; flex-shrink: 0; opacity: 0.85; }
.nav-item:hover { background: var(--bg-surface-subtle); color: var(--text-primary); }
.nav-item.active {
  background: var(--bg-surface-active);
  color: var(--accent);
  border-color: var(--accent-border);
  font-weight: 650;
}
.nav-item.active svg { opacity: 1; }
.nav-count {
  margin-left: auto;
  font-size: 11.5px;
  font-weight: 600;
  padding: 1px 7px;
  border-radius: var(--radius-full);
  background: var(--bg-surface-subtle);
  color: var(--text-secondary);
}
.nav-item.active .nav-count:not(.unread) {
  background: var(--accent-solid);
  color: var(--text-inverse);
}

.sidebar-footer {
  padding: 12px;
  border-top: 1px solid var(--border-subtle);
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.user-chip {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 6px;
  border-radius: var(--radius-md);
}
.avatar {
  width: 34px;
  height: 34px;
  border-radius: var(--radius-full);
  background: var(--accent-soft);
  color: var(--accent);
  border: 1px solid var(--accent-border);
  font-size: 12.5px;
  font-weight: 650;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}
.avatar-sm { width: 26px; height: 26px; font-size: 11px; }
.user-chip-info { min-width: 0; flex: 1; }
.user-chip-name { font-size: 13px; font-weight: 600; line-height: 1.25; }
.user-chip-role { font-size: 11.5px; color: var(--text-muted); line-height: 1.25; }

.sidebar-footer-actions {
  display: flex;
  gap: 6px;
}
.sidebar-footer-actions .btn { flex: 1; }

.sidebar-backdrop {
  position: fixed;
  inset: 0;
  background: var(--bg-overlay);
  z-index: 35;
  opacity: 0;
  pointer-events: none;
  transition: opacity var(--dur-med) var(--ease);
}
.sidebar-backdrop.open { opacity: 1; pointer-events: auto; }

/* Main Column */
.main-col {
  flex: 1;
  min-width: 0;
  margin-left: var(--sidebar-w);
  display: flex;
  flex-direction: column;
  min-height: 100vh;
}

.topbar {
  height: var(--header-h);
  position: sticky;
  top: 0;
  z-index: 25;
  background: var(--bg-surface);
  border-bottom: 1px solid var(--border-subtle);
  padding: 0 24px;
  display: flex;
  align-items: center;
  gap: 14px;
}
.mobile-menu-btn, .theme-quick { display: none; }
.topbar-title-wrap { min-width: 0; flex: 1; }
.topbar-title {
  margin: 0;
  font-size: 17px;
  font-weight: 700;
  letter-spacing: -0.015em;
  line-height: 1.25;
}
.topbar-subtitle { font-size: 12px; color: var(--text-muted); }

.global-search {
  width: 280px;
  position: relative;
}
.global-search .kbd {
  position: absolute;
  right: 8px;
  top: 50%;
  transform: translateY(-50%);
  font-size: 11px;
  font-family: var(--font-mono);
  color: var(--text-muted);
  background: var(--bg-surface-subtle);
  border: 1px solid var(--border-subtle);
  padding: 1px 5px;
  border-radius: 4px;
  pointer-events: none;
}

.topbar-actions { display: flex; align-items: center; gap: 8px; flex-shrink: 0; }

.content {
  flex: 1;
  padding: 24px;
  max-width: 1440px;
  width: 100%;
  margin: 0 auto;
}

/* ==========================================================================
   Cards, KPI Grid & Sections
   ========================================================================== */
.card {
  background: var(--bg-surface);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-lg);
  box-shadow: var(--shadow-xs);
  min-width: 0;
}
.card-header {
  padding: 16px 20px;
  border-bottom: 1px solid var(--border-subtle);
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}
.card-title { margin: 0; font-size: 15.5px; font-weight: 650; letter-spacing: -0.01em; }
.card-subtitle { margin: 2px 0 0; font-size: 12.5px; color: var(--text-muted); }
.card-body { padding: 18px 20px; }

.kpi-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 14px;
  margin-bottom: 20px;
}
.kpi-card {
  background: var(--bg-surface);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-lg);
  padding: 16px 18px;
  text-align: left;
  cursor: pointer;
  display: flex;
  flex-direction: column;
  gap: 10px;
  transition: border-color var(--dur-fast) var(--ease), box-shadow var(--dur-fast) var(--ease), transform var(--dur-fast) var(--ease);
}
.kpi-card:hover {
  border-color: var(--border-strong);
  box-shadow: var(--shadow-sm);
  transform: translateY(-1px);
}
.kpi-card.active {
  border-color: var(--accent);
  box-shadow: 0 0 0 2px var(--ring);
}
.kpi-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  color: var(--text-muted);
  font-size: 12.5px;
  font-weight: 500;
}
.kpi-icon {
  width: 28px;
  height: 28px;
  border-radius: var(--radius-md);
  display: inline-flex;
  align-items: center;
  justify-content: center;
}
.kpi-icon svg { width: 15px; height: 15px; }
.kpi-value {
  font-size: 29px;
  font-weight: 700;
  letter-spacing: -0.025em;
  line-height: 1.1;
}
.kpi-foot { font-size: 12px; color: var(--text-muted); }

.dashboard-grid {
  display: grid;
  grid-template-columns: minmax(0, 1.55fr) minmax(0, 1fr);
  gap: 18px;
}

.progress-bar-wrap {
  height: 8px;
  width: 100%;
  background: var(--bg-surface-subtle);
  border-radius: var(--radius-full);
  overflow: hidden;
}
.progress-bar-fill {
  height: 100%;
  background: var(--accent);
  border-radius: var(--radius-full);
  transition: width 350ms var(--ease);
}

/* ==========================================================================
   Toolbar & Filter Pills
   ========================================================================== */
.toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  margin-bottom: 16px;
}
.filter-pills {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}
.pill {
  height: 30px;
  padding: 0 11px;
  border-radius: var(--radius-full);
  border: 1px solid var(--border-subtle);
  background: var(--bg-surface);
  color: var(--text-secondary);
  font-size: 12.5px;
  font-weight: 500;
  cursor: pointer;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  transition: background var(--dur-fast) var(--ease), border-color var(--dur-fast) var(--ease), color var(--dur-fast) var(--ease);
}
.pill:hover { background: var(--bg-surface-subtle); color: var(--text-primary); }
.pill.active {
  background: var(--accent-soft);
  border-color: var(--accent-border);
  color: var(--accent);
  font-weight: 600;
}
.pill-cnt {
  font-size: 11px;
  opacity: 0.85;
}

.toolbar-controls {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.toolbar-controls .select { height: 32px; width: auto; min-width: 148px; font-size: 12.5px; }

.segmented {
  display: inline-flex;
  padding: 2px;
  border-radius: var(--radius-md);
  background: var(--bg-surface-subtle);
  border: 1px solid var(--border-subtle);
}
.segmented button {
  height: 26px;
  padding: 0 10px;
  border: none;
  border-radius: 6px;
  background: transparent;
  color: var(--text-secondary);
  font-size: 12.5px;
  font-weight: 500;
  cursor: pointer;
  display: inline-flex;
  align-items: center;
  gap: 5px;
  transition: background var(--dur-fast) var(--ease), color var(--dur-fast) var(--ease);
}
.segmented button svg { width: 14px; height: 14px; }
.segmented button.active {
  background: var(--bg-surface);
  color: var(--text-primary);
  box-shadow: var(--shadow-xs);
}

/* ==========================================================================
   Data Tables
   ========================================================================== */
.table-wrap {
  width: 100%;
  overflow-x: auto;
  -webkit-overflow-scrolling: touch;
}
.data-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 13.5px;
}
.data-table th {
  text-align: left;
  padding: 10px 14px;
  font-size: 11.5px;
  font-weight: 600;
  text-transform: uppercase;
  letter-spacing: 0.04em;
  color: var(--text-muted);
  background: var(--bg-surface-subtle);
  border-bottom: 1px solid var(--border-subtle);
  white-space: nowrap;
}
.data-table th.sortable { cursor: pointer; user-select: none; }
.data-table th.sortable:hover { color: var(--text-primary); }
.data-table td {
  padding: 12px 14px;
  border-bottom: 1px solid var(--border-subtle);
  vertical-align: middle;
}
.data-table tbody tr {
  transition: background var(--dur-fast) var(--ease);
}
.data-table tbody tr.clickable { cursor: pointer; }
.data-table tbody tr:hover { background: var(--bg-surface-hover); }
.data-table tbody tr:last-child td { border-bottom: none; }

.task-title-cell {
  display: flex;
  flex-direction: column;
  gap: 4px;
  min-width: 220px;
  max-width: 440px;
}
.task-title-main {
  font-weight: 550;
  color: var(--text-primary);
  line-height: 1.35;
}
.task-title-main.done {
  text-decoration: line-through;
  color: var(--text-muted);
}
.task-meta-inline {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
  font-size: 11.5px;
  color: var(--text-muted);
}

/* ==========================================================================
   Task Cards View
   ========================================================================== */
.server-tools, .server-strip {
  display: flex; flex-wrap: wrap; align-items: center; gap: 10px 16px;
  margin-bottom: 16px;
}
.server-strip { font-size: 13px; color: var(--text-secondary); }
#serverMetrics .card .server-strip { margin: 14px 0 0; }
.server-grid {
  display: grid; gap: 14px; margin-bottom: 18px;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 245px), 1fr));
}
.server-number {
  margin: 10px 0 4px; font-size: 26px; font-weight: 650;
  letter-spacing: -.025em; color: var(--text-primary);
}
.task-pager {
  display: flex;
  gap: 8px;
  align-items: center;
  justify-content: flex-end;
  flex-wrap: wrap;
  margin-bottom: 12px;
  color: var(--text-secondary);
  font-size: 13px;
}
.task-pager span { margin-right: auto; }
#drawerTitle, .task-meta-inline > span { overflow-wrap: anywhere; }
.drawer-header { max-height: 36vh; overflow-y: auto; }
.task-cards-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(min(100%, 310px), 1fr));
  gap: 14px;
}
.task-card {
  background: var(--bg-surface);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-lg);
  padding: 17px;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 12px;
  cursor: pointer;
  transition: border-color var(--dur-fast) var(--ease), box-shadow var(--dur-fast) var(--ease), transform var(--dur-fast) var(--ease);
}
.task-card:hover {
  border-color: var(--border-strong);
  box-shadow: var(--shadow-sm);
  transform: translateY(-1px);
}
.task-card-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.task-card-title {
  margin: 0;
  font-size: 14.5px;
  font-weight: 600;
  line-height: 1.35;
  color: var(--text-primary);
}
.task-card-title, .task-title-main, .meta-item-val, .card-subtitle { overflow-wrap: anywhere; }
.task-card-title.done { text-decoration: line-through; color: var(--text-muted); }
.task-card-footer {
  margin-top: auto;
  padding-top: 10px;
  border-top: 1px solid var(--border-subtle);
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  font-size: 12.5px;
  color: var(--text-muted);
}

/* ==========================================================================
   Calendar View
   ========================================================================== */
.calendar-layout {
  display: grid;
  grid-template-columns: minmax(0, 1.55fr) minmax(300px, 1fr);
  gap: 18px;
  align-items: start;
}
.cal-grid {
  display: grid;
  grid-template-columns: repeat(7, minmax(0, 1fr));
  border-top: 1px solid var(--border-subtle);
  border-left: 1px solid var(--border-subtle);
}
.cal-dow {
  padding: 8px 6px;
  text-align: center;
  font-size: 11.5px;
  font-weight: 600;
  color: var(--text-muted);
  background: var(--bg-surface-subtle);
  border-right: 1px solid var(--border-subtle);
  border-bottom: 1px solid var(--border-subtle);
}
.cal-cell {
  min-height: 82px;
  padding: 6px;
  border-right: 1px solid var(--border-subtle);
  border-bottom: 1px solid var(--border-subtle);
  background: var(--bg-surface);
  cursor: pointer;
  display: flex;
  flex-direction: column;
  gap: 4px;
  transition: background var(--dur-fast) var(--ease);
}
.cal-cell:hover { background: var(--bg-surface-hover); }
.cal-cell.other-month { color: var(--text-muted); background: var(--bg-surface-subtle); }
.cal-cell.selected { background: var(--accent-soft); box-shadow: inset 0 0 0 2px var(--accent); }
.cal-day-num {
  font-size: 12px;
  font-weight: 600;
  width: 24px;
  height: 24px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border-radius: var(--radius-full);
}
.cal-cell.today .cal-day-num {
  background: var(--accent-solid);
  color: var(--text-inverse);
}
.cal-dots {
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.cal-chip {
  font-size: 11px;
  padding: 1px 5px;
  border-radius: 4px;
  background: var(--bg-surface-subtle);
  color: var(--text-secondary);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.cal-chip.overdue { background: var(--danger-bg); color: var(--danger-text); }
.cal-chip.review { background: var(--warning-bg); color: var(--warning-text); }
.cal-chip.done { background: var(--success-bg); color: var(--success-text); }

/* ==========================================================================
   Slide-over Drawer (Task Detail)
   ========================================================================== */
.drawer-backdrop {
  position: fixed;
  inset: 0;
  background: var(--bg-overlay);
  z-index: 60;
  display: flex;
  justify-content: flex-end;
  animation: fadeIn var(--dur-fast) var(--ease);
}
.drawer {
  width: 100%;
  max-width: 580px;
  height: 100%;
  background: var(--bg-surface);
  border-left: 1px solid var(--border-subtle);
  box-shadow: var(--shadow-lg);
  display: flex;
  flex-direction: column;
  animation: slideInRight var(--dur-med) var(--ease);
}
.drawer-backdrop.no-anim,
.drawer.no-anim { animation: none !important; }
.badge-unread {
  background: var(--danger-solid);
  color: var(--text-inverse);
  font-weight: 700;
  font-size: 11px;
  padding: 2px 7px;
  border-radius: 999px;
  display: inline-flex;
  align-items: center;
  gap: 4px;
  line-height: 1.25;
}
.nav-count.unread {
  background: var(--danger-solid);
  color: var(--text-inverse);
}
.drawer-header {
  padding: 16px 20px;
  border-bottom: 1px solid var(--border-subtle);
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
}
.drawer-body {
  flex: 1;
  overflow-y: auto;
  padding: 18px 20px;
  display: flex;
  flex-direction: column;
  gap: 18px;
}
.meta-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 12px;
  padding: 14px;
  background: var(--bg-surface-subtle);
  border-radius: var(--radius-md);
  border: 1px solid var(--border-subtle);
}
.meta-item-label { font-size: 11.5px; color: var(--text-muted); margin-bottom: 2px; }
.meta-item-val { font-size: 13.5px; font-weight: 550; }

.workflow-bar {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.tabs {
  display: flex;
  gap: 4px;
  border-bottom: 1px solid var(--border-subtle);
  flex-wrap: wrap;
}
.tab-btn {
  padding: 8px 14px;
  border: none;
  border-bottom: 2px solid transparent;
  background: transparent;
  color: var(--text-muted);
  font-size: 13.5px;
  font-weight: 550;
  cursor: pointer;
  margin-bottom: -1px;
  transition: color var(--dur-fast) var(--ease), border-color var(--dur-fast) var(--ease);
}
.tab-btn:hover { color: var(--text-primary); }
.tab-btn.active { color: var(--accent); border-bottom-color: var(--accent); }

.comment-list, .timeline {
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.comment-item {
  padding: 12px 14px;
  border-radius: var(--radius-md);
  background: var(--bg-surface-subtle);
  border: 1px solid var(--border-subtle);
}
.comment-item.manager {
  background: var(--accent-soft);
  border-color: var(--accent-border);
}
.comment-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 6px;
  font-size: 12px;
}
.comment-author { font-weight: 600; color: var(--text-primary); }
.comment-time { color: var(--text-muted); }
.comment-text { font-size: 13.5px; white-space: pre-wrap; word-break: break-word; }

.timeline-item {
  display: flex;
  gap: 12px;
  font-size: 13px;
  padding-bottom: 12px;
  border-left: 2px solid var(--border-subtle);
  margin-left: 6px;
  padding-left: 14px;
  position: relative;
}
.timeline-item::before {
  content: "";
  position: absolute;
  left: -6px;
  top: 4px;
  width: 10px;
  height: 10px;
  border-radius: 50%;
  background: var(--accent);
  border: 2px solid var(--bg-surface);
}
.timeline-item:last-child { border-left-color: transparent; padding-bottom: 0; }

.att-list { display: flex; flex-direction: column; gap: 8px; }
.att-item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 10px 12px;
  border-radius: var(--radius-md);
  background: var(--bg-surface-subtle);
  border: 1px solid var(--border-subtle);
}
.att-info { min-width: 0; flex: 1; }
.att-name { font-size: 13px; font-weight: 550; color: var(--text-primary); }
.att-meta { font-size: 11.5px; color: var(--text-muted); }
.att-actions { display: flex; align-items: center; gap: 4px; flex-shrink: 0; }

.coassignee-box {
  max-height: 128px;
  overflow-y: auto;
  border: 1px solid var(--border-default);
  border-radius: var(--radius-md);
  padding: 8px 10px;
  background: var(--bg-surface);
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.banner-warn {
  padding: 11px 13px;
  border-radius: var(--radius-md);
  background: var(--warning-bg);
  border: 1px solid var(--warning-border);
  color: var(--warning-text);
  font-size: 12.5px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

/* ==========================================================================
   Modal Dialogs
   ========================================================================== */
.modal-backdrop {
  position: fixed;
  inset: 0;
  background: var(--bg-overlay);
  z-index: 80;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 16px;
  animation: fadeIn var(--dur-fast) var(--ease);
}
.modal {
  width: 100%;
  max-width: 530px;
  max-height: 90vh;
  overflow-y: auto;
  background: var(--bg-surface);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-xl);
  box-shadow: var(--shadow-lg);
  animation: modalIn var(--dur-med) var(--ease);
}
.modal-header {
  padding: 16px 20px;
  border-bottom: 1px solid var(--border-subtle);
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}
.modal-title { margin: 0; font-size: 15.5px; font-weight: 650; }
.modal-body {
  padding: 18px 20px;
  display: flex;
  flex-direction: column;
  gap: 14px;
}
.modal-footer {
  padding: 14px 20px;
  border-top: 1px solid var(--border-subtle);
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 8px;
  flex-wrap: wrap;
}

/* ==========================================================================
   Upload Dropzone (Word Import)
   ========================================================================== */
.dropzone {
  border: 2px dashed var(--control-border);
  border-radius: var(--radius-lg);
  padding: 36px 20px;
  text-align: center;
  background: var(--bg-surface-subtle);
  cursor: pointer;
  transition: border-color var(--dur-fast) var(--ease), background var(--dur-fast) var(--ease);
}
.dropzone:hover, .dropzone.dragover {
  border-color: var(--accent);
  background: var(--accent-soft);
}
.dropzone-icon {
  width: 44px;
  height: 44px;
  margin: 0 auto 12px;
  border-radius: var(--radius-lg);
  background: var(--bg-surface);
  border: 1px solid var(--border-subtle);
  color: var(--accent);
  display: flex;
  align-items: center;
  justify-content: center;
}

/* ==========================================================================
   Empty, Loading & Error States
   ========================================================================== */
.empty-state {
  padding: 44px 20px;
  text-align: center;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 10px;
}
.empty-icon {
  width: 44px;
  height: 44px;
  border-radius: var(--radius-lg);
  background: var(--bg-surface-subtle);
  color: var(--text-muted);
  display: flex;
  align-items: center;
  justify-content: center;
}
.empty-title { margin: 0; font-size: 15px; font-weight: 600; }
.empty-desc { margin: 0; font-size: 13px; color: var(--text-muted); max-width: 360px; }

.skeleton {
  background: linear-gradient(90deg, var(--bg-surface-subtle) 25%, var(--bg-surface-hover) 50%, var(--bg-surface-subtle) 75%);
  background-size: 200% 100%;
  animation: shimmer 1.4s infinite;
  border-radius: var(--radius-sm);
}

/* ==========================================================================
   Toasts
   ========================================================================== */
.toast-container {
  position: fixed;
  bottom: 20px;
  right: 20px;
  z-index: 100;
  display: flex;
  flex-direction: column;
  gap: 8px;
  max-width: 360px;
  width: calc(100vw - 32px);
  pointer-events: none;
}
.toast {
  pointer-events: auto;
  background: var(--bg-surface);
  border: 1px solid var(--border-subtle);
  border-left: 3px solid var(--accent);
  border-radius: var(--radius-md);
  padding: 12px 14px;
  box-shadow: var(--shadow-md);
  display: flex;
  align-items: flex-start;
  gap: 10px;
  font-size: 13px;
  animation: slideUp var(--dur-med) var(--ease);
}
.toast.success { border-left-color: var(--success); }
.toast.error { border-left-color: var(--danger); }
.toast.warning { border-left-color: var(--warning); }

/* ==========================================================================
   Animations
   ========================================================================== */
@keyframes fadeIn { from { opacity: 0; } to { opacity: 1; } }
@keyframes modalIn { from { opacity: 0; transform: scale(0.96) translateY(6px); } to { opacity: 1; transform: scale(1) translateY(0); } }
@keyframes slideInRight { from { transform: translateX(100%); } to { transform: translateX(0); } }
@keyframes slideUp { from { opacity: 0; transform: translateY(10px); } to { opacity: 1; transform: translateY(0); } }
@keyframes shimmer { 0% { background-position: 200% 0; } 100% { background-position: -200% 0; } }

@media (prefers-reduced-motion: reduce) {
  /* Giving every element a nonzero duration activates the default
     transition-property: all, even on body/root. Disable transitions outright. */
  *, *::before, *::after { animation-duration: 0.01ms !important; transition: none !important; }
}

/* ==========================================================================
   Responsive Breakpoints (Laptop, Tablet, Mobile)
   ========================================================================== */
@media (min-width: 1500px) {
  .kpi-grid { grid-template-columns: repeat(6, minmax(0, 1fr)); }
}

@media (max-width: 1180px) {
  .dashboard-grid { grid-template-columns: minmax(0, 1fr); }
  .calendar-layout { grid-template-columns: minmax(0, 1fr); }
  .data-table th, .data-table td { padding: 10px 10px; }
  .task-title-cell { min-width: 170px; }
}

@media (max-width: 900px) {
  .sidebar { transform: translateX(-100%); }
  .sidebar.open { transform: translateX(0); box-shadow: var(--shadow-lg); }
  .main-col { margin-left: 0; }
  .mobile-menu-btn, .theme-quick { display: inline-flex; }
  .global-search { width: 200px; }
  .topbar { padding: 0 14px; }
  .content { padding: 16px; }
}

@media (max-width: 640px) {
  .kpi-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; }
  .kpi-card { padding: 12px 14px; }
  .kpi-value { font-size: 22px; }
  .topbar { height: auto; flex-wrap: wrap; padding-block: 9px; }
  .global-search { display: block; order: 3; width: 100%; }
  .global-search .kbd { display: none; }
  .global-search #globalSearch { padding-right: 12px !important; }
  .task-card-footer, .task-card-top { flex-wrap: wrap; }
  .task-card-footer > div { max-width: 100%; flex-wrap: wrap; }
  .toolbar-controls, .toolbar-controls .select { min-width: 0; max-width: 100%; }
  .field-row { grid-template-columns: 1fr; }
  .meta-grid { grid-template-columns: 1fr; }
  .task-cards-grid { grid-template-columns: minmax(0, 1fr); }
  .task-title-cell { min-width: 140px; }
  .cal-cell { min-height: 58px; padding: 4px; }
  .cal-chip { display: none; }
  .cal-cell.has-tasks::after {
    content: "";
    width: 6px;
    height: 6px;
    border-radius: 50%;
    background: var(--accent);
    margin: auto auto 2px;
  }
  .cal-cell.has-overdue::after { background: var(--danger); }
  .topbar { gap: 7px; padding: 9px 10px; }
  .topbar-actions { gap: 4px; }
  .topbar-title { font-size: 15px; }
  .topbar-subtitle { font-size: 11px; }
  .topbar-actions .btn-label-hide, .theme-quick span { display: none; }
  .topbar-actions .btn-primary { width: 36px; padding: 0; }
  .auth-card { padding: 27px 22px; }
  .content { padding: 12px; }
  .card-header, .card-body, .drawer-header, .drawer-body, .modal-header, .modal-body, .modal-footer { padding-left: 14px; padding-right: 14px; }
  .pill, .toolbar-controls .select { min-height: 34px; }
  .tabs .tab-btn { padding: 8px; }
  .toast-container { right: 12px; bottom: 12px; }
  .drawer { max-width: 100%; }
}
"""
