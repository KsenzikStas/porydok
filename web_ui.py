"""HTML shell and asset exports for TaskWidget Offline web application."""
from __future__ import annotations

import html

from web_app import APP_JS
from web_styles import APP_CSS

UI_VERSION = "7.2.0"
THEME_JS = """(function() {
  var t = localStorage.getItem('tw_theme');
  if (t !== 'dark' && t !== 'light') {
    t = window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
  }
  document.documentElement.setAttribute('data-theme', t);
})();"""


def render_web_panel(online_count: int) -> str:
    safe_cnt = html.escape(str(online_count))
    return f"""<!doctype html>
<html lang="ru">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Порядок</title>
  <link rel="stylesheet" href="/assets/app.css?v={UI_VERSION}">
  <script src="/assets/theme.js?v={UI_VERSION}"></script>
</head>
<body data-online="{safe_cnt}">
  <div id="app"></div>
  <div id="toasts" class="toast-container" aria-live="polite" aria-atomic="true"></div>
  <script src="/assets/app.js?v={UI_VERSION}" defer></script>
</body>
</html>"""


__all__ = ["APP_CSS", "APP_JS", "THEME_JS", "UI_VERSION", "render_web_panel"]
