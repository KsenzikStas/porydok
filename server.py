from __future__ import annotations

import calendar
from collections import deque
import datetime
import functools
import hashlib
import html
import io
import ipaddress
import json
import os
import queue
import re
import socket
import ssl
import sys
import threading
import time
import traceback
import uuid
import xml.etree.ElementTree as ET
import zipfile
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import parse_qs, quote, unquote, urlparse

from storage import ConflictError, MANAGER_ROLES, MAX_ATTACHMENT_BYTES, RateLimitError, SQLiteTaskStore, normalize_text
from web_ui import APP_CSS, APP_JS, THEME_JS, UI_VERSION, render_web_panel

if getattr(sys, "frozen", False):
    BASE_DIR = os.path.dirname(sys.executable)
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))

DB_FILE = os.path.join(BASE_DIR, "server_tasks.db")
LEGACY_DATA_FILE = os.path.join(BASE_DIR, "server_tasks.json")
CONFIG_FILE = os.path.join(BASE_DIR, "server_config.json")

DEFAULT_SERVER_CONFIG = {
    "host": "127.0.0.1",
    "port": 8000,
    "tls_certfile": "",
    "tls_keyfile": "",
}

MONTH_MAP = {
    "января": 1, "январь": 1,
    "февраля": 2, "февраль": 2,
    "марта": 3, "март": 3,
    "апреля": 4, "апрель": 4,
    "мая": 5, "май": 5,
    "июня": 6, "июнь": 6,
    "июля": 7, "июль": 7,
    "августа": 8, "август": 8,
    "сентября": 9, "сентябрь": 9,
    "октября": 10, "октябрь": 10,
    "ноября": 11, "ноябрь": 11,
    "декабря": 12, "декабрь": 12,
}

W_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
MAX_REQUEST_BYTES = MAX_ATTACHMENT_BYTES  # 50 MiB limit for attachments and DOCX uploads
MAX_DOCX_XML_BYTES = 16 * 1024 * 1024
MAX_DOCX_ENTRIES = 2048
REQUEST_TIMEOUT_SECONDS = 30
MAX_CONNECTIONS = 256
MAX_SSE_CONNECTIONS = 192
LOGIN_WINDOW_SECONDS = 300
LOGIN_ACCOUNT_LIMIT = 10  # failures per account from one address
LOGIN_IP_LIMIT = 120
LOGIN_ACCOUNT_TOTAL_LIMIT = 300  # per account from all addresses; above LOGIN_IP_LIMIT, so one address cannot lock out others
SSE_TOUCH_SECONDS = 300


def load_server_config(path: str = CONFIG_FILE) -> Dict[str, Any]:
    cfg = dict(DEFAULT_SERVER_CONFIG)
    if os.path.exists(path):
        # Never fall back to defaults silently: the server would start on another address, without TLS.
        try:
            with open(path, "r", encoding="utf-8-sig") as f:
                loaded = json.load(f)
        except OSError as exc:
            raise ValueError(f"Не удалось прочитать файл настроек {path}: {exc}") from exc
        except ValueError as exc:  # JSONDecodeError, UnicodeDecodeError
            raise ValueError(
                f"Файл настроек {path} повреждён: {exc}. Проверьте запятые, кавычки и кодировку UTF-8; "
                "в путях Windows пишите \\\\ или / вместо одиночной \\."
            ) from exc
        if not isinstance(loaded, dict):
            raise ValueError(f"Файл настроек {path} должен содержать JSON-объект {{...}}")
        cfg.update({k: v for k, v in loaded.items() if k in DEFAULT_SERVER_CONFIG})
    else:
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(cfg, f, ensure_ascii=False, indent=2)
        except OSError:
            pass
    return cfg


def _month_end(year: int, month: int) -> datetime.date:
    return datetime.date(year, month, calendar.monthrange(year, month)[1])


def _last_workday(year: int, month: int) -> datetime.date:
    d = _month_end(year, month)
    while d.weekday() >= 5:  # 5=Sat, 6=Sun
        d -= datetime.timedelta(days=1)
    return d


class DocxValidationError(ValueError):
    """Raised when one or more rows in a Word plan have invalid dates or unsupported deadlines."""

    def __init__(self, message: str, errors: Optional[List[Dict[str, Any]]] = None, warnings: Optional[List[Dict[str, Any]]] = None):
        super().__init__(message)
        self.errors = list(errors or [])
        self.warnings = list(warnings or [])


KNOWN_MONTHLY_PHRASES = (
    "в течение месяца",
    "в течении месяца",
    "в течение периода",
    "в течении периода",
    "до конца месяца",
    "ежемесячно",
    "постоянно",
    "в необходимых случаях",
    "по мере необходимости",
    "по мере поступления",
    "согласно плану",
    "по отдельному плану",
    "по отдельному графику",
    "весь период",
    "на протяжении месяца",
    "ежеквартально",
)


def extract_plan_period_info(root: ET.Element) -> Tuple[Optional[int], Optional[int], bool, str]:
    """Извлекает (год, месяц, найден_ли_период, заголовок_шапки) из шапки документа Word."""
    body = root.find(f"{W_NS}body")
    header_chunks: List[str] = []
    if body is not None:
        for child in body:
            if child.tag == f"{W_NS}tbl":
                break
            if child.tag == f"{W_NS}p":
                txt = "".join(t.text for t in child.findall(f".//{W_NS}t") if t.text).strip()
                if txt:
                    header_chunks.append(txt)
    header_raw = re.sub(r"\s+", " ", " ".join(header_chunks)).strip()
    header_text = header_raw.lower()
    for m in re.finditer(r"\b([а-яё]+)\s+(\d{4})\b", header_text):
        if m.group(1) in MONTH_MAP:
            return int(m.group(2)), MONTH_MAP[m.group(1)], True, header_raw[:160]
    return None, None, False, header_raw[:160]


def extract_plan_period(root: ET.Element) -> Tuple[int, int]:
    """Совместимая обёртка: возвращает (год, месяц) из шапки документа или текущий месяц."""
    yr, mo, found, _hdr = extract_plan_period_info(root)
    if found and yr is not None and mo is not None:
        return yr, mo
    today = datetime.date.today()
    return today.year, today.month


def _infer_year_for_month(target_month: int, plan_year: int, plan_month: int) -> Tuple[int, bool]:
    if plan_month == 12 and target_month in (1, 2, 3):
        return plan_year + 1, True
    if target_month < plan_month and (plan_month - target_month) >= 9:
        return plan_year + 1, True
    return plan_year, False


def _find_earliest_explicit_date(
    segment: str,
    raw_label: str,
    plan_year: Optional[int],
    plan_month: Optional[int],
    period_known: bool,
) -> Optional[Tuple[str, List[str]]]:
    """Ищет самую раннюю по позиции в строке явную дату и проверяет её по календарю.

    Если найден явный шаблон даты с несуществующим числом (например, 31.02.2026 или 31 февраля),
    немедленно выбрасывает ValueError без отката к 'концу месяца'.
    """
    candidates: List[Tuple[int, int, str, re.Match]] = []

    for m in re.finditer(r"(?<!\d)(\d{4})-(\d{1,2})-(\d{1,2})(?!\d)", segment):
        candidates.append((m.start(), 0, "iso", m))
    for m in re.finditer(r"(?<!\d)(\d{1,2})[./](\d{1,2})[./](\d{2,4})(?!\d)", segment):
        candidates.append((m.start(), 1, "dmy_num", m))
    for m in re.finditer(r"(?<!\d)(\d{1,2})\s+([а-яё]+)(?:\s+(\d{4}))?", segment):
        if m.group(2) in MONTH_MAP:
            candidates.append((m.start(), 2, "dmy_ru", m))
    for m in re.finditer(r"(?<!\d)(\d{1,2})[./](\d{1,2})(?![./\d])", segment):
        candidates.append((m.start(), 3, "dm_num", m))

    if not candidates:
        return None

    candidates.sort(key=lambda item: (item[0], item[1]))
    _pos, _prio, kind, m = candidates[0]
    if len(candidates) > 1:
        _pos2, _prio2, end_kind, end_m = candidates[1]
        if _PERIOD_JOINER.fullmatch(segment[m.end():end_m.start()]):
            # A period («с X по Y», «X – Y»): the deadline is its last day.
            end_iso, end_warnings = _resolve_explicit_date(end_kind, end_m, raw_label, plan_year, plan_month, period_known)
            end = datetime.date.fromisoformat(end_iso)
            start_has_year = kind in ("iso", "dmy_num") or (kind == "dmy_ru" and m.group(3))
            if start_has_year:
                start_iso, _ = _resolve_explicit_date(kind, m, raw_label, plan_year, plan_month, period_known)
                if start_iso > end_iso:
                    raise ValueError(f"В сроке «{raw_label}» окончание раньше начала")
            else:
                start_month = MONTH_MAP[m.group(2)] if kind == "dmy_ru" else int(m.group(2))
                start_day = int(m.group(1))
                start_year = end.year - 1 if (start_month, start_day) > (end.month, end.day) else end.year
                try:
                    datetime.date(start_year, start_month, start_day)
                except ValueError as exc:
                    raise ValueError(f"Некорректная календарная дата в сроке «{raw_label}»") from exc
            return end_iso, end_warnings
    return _resolve_explicit_date(kind, m, raw_label, plan_year, plan_month, period_known)


_PERIOD_JOINER = re.compile(r"\s*(?:г\.|г|года)?\s*(?:[-–—]|по|до)\s*")


def _resolve_explicit_date(
    kind: str,
    m: "re.Match",
    raw_label: str,
    plan_year: Optional[int],
    plan_month: Optional[int],
    period_known: bool,
) -> Tuple[str, List[str]]:
    warnings: List[str] = []

    if kind == "iso":
        year, month, day = int(m.group(1)), int(m.group(2)), int(m.group(3))
    elif kind == "dmy_num":
        day, month, year = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if year < 100:
            year += 2000
    elif kind == "dmy_ru":
        day = int(m.group(1))
        month = MONTH_MAP[m.group(2)]
        if m.group(3):
            year = int(m.group(3))
        else:
            if not period_known or plan_year is None or plan_month is None:
                raise ValueError(
                    f"В сроке «{raw_label}» не указан год, а период плана в шапке документа не определён"
                )
            year, rolled = _infer_year_for_month(month, plan_year, plan_month)
            if rolled:
                warnings.append(
                    f"Для срока «{raw_label}» без указания года вычислен {year} год ({day:02d}.{month:02d}.{year})"
                )
    else:  # dm_num ('До 10.01')
        day, month = int(m.group(1)), int(m.group(2))
        if not period_known or plan_year is None or plan_month is None:
            raise ValueError(
                f"В сроке «{raw_label}» не указан год, а период плана в шапке документа не определён"
            )
        year, _rolled = _infer_year_for_month(month, plan_year, plan_month)
        warnings.append(
            f"Для срока «{raw_label}» без года предложен {day:02d}.{month:02d}.{year} (вычислен {year} год)"
        )

    try:
        dt = datetime.date(year, month, day)
    except ValueError as exc:
        raise ValueError(f"Некорректная календарная дата в сроке «{raw_label}»") from exc
    return dt.isoformat(), warnings


def parse_ru_dates_detailed(
    raw: str,
    plan_year: Optional[int],
    plan_month: Optional[int],
    period_known: bool = True,
) -> Tuple[List[str], List[str]]:
    """Stage 2.2-2.3: Разбирает ячейку 'Срок проведения' с учётом позиции в строке и проверкой календаря.

    Возвращает (список_ISO_дат, список_предупреждений). При пустом, некорректном или неподдерживаемом сроке
    выбрасывает ValueError вместо молчаливой подстановки конца месяца.
    """
    raw_clean = re.sub(r"\s+", " ", str(raw or "")).strip()
    if not raw_clean:
        raise ValueError("Срок выполнения отсутствует")
    text = raw_clean.lower().replace("ё", "е")
    main_part = re.sub(r"\([^)]*\)", " ", text).strip()

    def require_period() -> Tuple[int, int]:
        if not period_known or plan_year is None or plan_month is None:
            raise ValueError(
                f"Для расчёта срока «{raw_clean}» требуется период плана (месяц и год не найдены в шапке документа)"
            )
        return plan_year, plan_month

    # 1. Еженедельно (по пятницам / понедельникам / ...; по умолчанию пятница)
    if "еженедельн" in text:
        py, pm = require_period()
        wd = 4  # Friday default
        for stem, day_num in (
            ("понедельник", 0), ("вторник", 1), ("сред", 2),
            ("четверг", 3), ("пятниц", 4), ("суббот", 5), ("воскресен", 6),
        ):
            if stem in text:
                wd = day_num
                break
        days_in_m = calendar.monthrange(py, pm)[1]
        dates: List[str] = []
        for d in range(1, days_in_m + 1):
            dt = datetime.date(py, pm, d)
            if dt.weekday() == wd:
                iso = dt.isoformat()
                if iso not in dates:
                    dates.append(iso)
        return (dates if dates else [_month_end(py, pm).isoformat()]), []

    # 2. Последний рабочий день месяца
    if "последний рабочий день" in text:
        py, pm = require_period()
        lwd = _last_workday(py, pm).isoformat()
        warn = (
            f"Срок «{raw_clean}» рассчитан как {lwd} по пятидневной рабочей неделе (пн–пт) "
            "без учёта производственного календаря праздников"
        )
        return [lwd], [warn]

    # 3. Явная дата: сначала вне скобок, затем (если вне скобок нет даты) во всей строке
    if main_part:
        found_main = _find_earliest_explicit_date(main_part, raw_clean, plan_year, plan_month, period_known)
        if found_main is not None:
            return [found_main[0]], found_main[1]

    # 4. Диапазон месяцев вне скобок: 'Январь-февраль' / 'Январь – март'
    target_for_months = main_part or text
    m_rng = re.search(r"\b([а-я]+)\s*[-–—]\s*([а-я]+)\b", target_for_months)
    if m_rng and m_rng.group(1) in MONTH_MAP and m_rng.group(2) in MONTH_MAP:
        py, _pm = require_period()
        m1, m2 = MONTH_MAP[m_rng.group(1)], MONTH_MAP[m_rng.group(2)]
        yr2 = py + (1 if m2 < m1 else 0)
        return [_month_end(yr2, m2).isoformat()], []

    # 5. Просто название месяца вне скобок ('Январь', 'Февраль')
    for tok in re.findall(r"[а-я]+", target_for_months):
        if tok in MONTH_MAP:
            py, pm = require_period()
            mm = MONTH_MAP[tok]
            yr, rolled = _infer_year_for_month(mm, py, pm)
            warns = [f"Для срока «{raw_clean}» вычислен {yr} год"] if rolled else []
            return [_month_end(yr, mm).isoformat()], warns

    # 6. Допустимые общие формулировки плана на месяц
    if any(phrase in text for phrase in KNOWN_MONTHLY_PHRASES):
        py, pm = require_period()
        return [_month_end(py, pm).isoformat()], []

    # 7. Справочная дата в скобках, если основной текст не содержал ни даты, ни известной фразы
    found_any = _find_earliest_explicit_date(text, raw_clean, plan_year, plan_month, period_known)
    if found_any is not None:
        return [found_any[0]], found_any[1]

    raise ValueError(f"Нераспознанный формат срока выполнения: «{raw_clean}»")


def parse_ru_dates_for_plan(raw: str, plan_year: int, plan_month: int) -> List[str]:
    """Возвращает 1 или несколько ISO-дат для ячейки 'Срок проведения' с учётом месяца из шапки плана."""
    dates, _warnings = parse_ru_dates_detailed(raw, plan_year, plan_month, period_known=True)
    return dates


def _extract_cell_text(tc: ET.Element) -> str:
    paragraphs: List[str] = []
    for p in tc.findall(f".//{W_NS}p"):
        texts = [t.text for t in p.findall(f".//{W_NS}t") if t.text]
        line = "".join(texts).strip()
        if line:
            paragraphs.append(line)
    return "\n".join(paragraphs).strip()


def _extract_grid_span(tc: ET.Element) -> int:
    tc_pr = tc.find(f"{W_NS}tcPr")
    if tc_pr is not None:
        gs = tc_pr.find(f"{W_NS}gridSpan")
        if gs is not None:
            val = gs.attrib.get(f"{W_NS}val") or gs.attrib.get("val")
            if val and val.isdigit():
                return max(1, int(val))
    return 1


_FIO_SURNAME_FIRST = re.compile(
    r"(?<![А-ЯЁа-яё-])([А-ЯЁ][а-яё]{1,}(?:-[А-ЯЁ][а-яё]{1,})?)\s+([А-ЯЁ])\.\s*([А-ЯЁ])\."
)
_FIO_INITIALS_FIRST = re.compile(
    r"(?<![А-ЯЁа-яё.])([А-ЯЁ])\.\s*([А-ЯЁ])\.\s+([А-ЯЁ][а-яё]{1,}(?:-[А-ЯЁ][а-яё]{1,})?)(?![а-яё])"
)


def extract_assignees_from_text(raw: str) -> List[str]:
    """Извлекает из ячейки 'Ответственные за выполнение' список чистых 'Фамилия И.О.' без званий, должностей и скобок."""
    text = str(raw or "")
    if not text.strip():
        return []
    found: List[Tuple[int, str]] = []
    used_spans: List[Tuple[int, int]] = []

    for m in _FIO_SURNAME_FIRST.finditer(text):
        surname, i1, i2 = m.group(1), m.group(2), m.group(3)
        found.append((m.start(), f"{surname} {i1}.{i2}."))
        used_spans.append((m.start(), m.end()))

    for m in _FIO_INITIALS_FIRST.finditer(text):
        s, e = m.start(), m.end()
        if any(not (e <= us or s >= ue) for us, ue in used_spans):
            continue
        i1, i2, surname = m.group(1), m.group(2), m.group(3)
        found.append((s, f"{surname} {i1}.{i2}."))
        used_spans.append((s, e))

    found.sort(key=lambda pair: pair[0])
    result: List[str] = []
    seen = set()
    for _, name in found:
        key = name.lower()
        if key not in seen:
            seen.add(key)
            result.append(name)
    return result


_DONE_WITH_REF = re.compile(
    r"^(?:выполнено|исполнено|готово|завершено)(?![а-яё])\s*[.,:;(\-–—]*\s*((?:по\s+|согласно\s+)?(?:"
    r"(?:акт|дел[оау]|приказ|протокол|исх|вх|письм|рапорт|отч[её]т|справк|докладн|служебн|запис|распоряж|договор|накладн)[^\d]{0,40}\d"
    r"|(?:№|n)\s*\d|\d{1,2}[./]\d{1,2}(?!\d)|\d{4}-\d{2}-\d{2}"
    r"|\d{1,2}\s+(?:январ|феврал|март|апрел|ма[яй]|июн|июл|август|сентябр|октябр|ноябр|декабр)"
    r").*)$",
    re.IGNORECASE,
)
_DONE_NEGATION = re.compile(r"(?<![а-яё])(?:не|нет|без|кроме|осталось|частично|частями|проект|готовится)(?![а-яё])|%", re.IGNORECASE)


def classify_docx_status(status_mark: str) -> Dict[str, Any]:
    """Stage 2.4: Явное распознавание колонки 'Отметка об исполнении'.

    Произвольный текст (например, 'Акт №15' или 'Дело №4-15, л. 23') сохраняется как реквизит
    без автоматического закрытия задачи и с предупреждением. Статусы 'Не исполнено', 'В процессе',
    'Просрочено' никогда не закрывают поручение.
    """
    clean = re.sub(r"\s+", " ", str(status_mark or "")).strip()
    low = clean.lower().replace("ё", "е")

    if low in ("", "-", "—", "нет", "не выполнено", "не исполнено", "не готово", "новая", "новое", "просрочено", "не сдано"):
        return {
            "done": False,
            "in_progress": False,
            "review": False,
            "returned": False,
            "completion_ref": "",
            "status_raw": clean,
            "warning": "",
        }
    if low in ("в работе", "в процессе", "исполняется", "выполняется"):
        return {
            "done": False,
            "in_progress": True,
            "review": False,
            "returned": False,
            "completion_ref": "",
            "status_raw": clean,
            "warning": "",
        }
    if low in ("на проверке", "на согласовании"):
        return {
            "done": False,
            "in_progress": False,
            "review": True,
            "returned": False,
            "completion_ref": "",
            "status_raw": clean,
            "warning": "",
        }
    if low in ("на доработке", "на доработку", "возвращено"):
        return {
            "done": False,
            "in_progress": False,
            "review": False,
            "returned": True,
            "completion_ref": "",
            "status_raw": clean,
            "warning": "",
        }
    if low in ("выполнено", "исполнено", "готово", "завершено", "да", "+"):
        return {
            "done": True,
            "in_progress": False,
            "review": False,
            "returned": False,
            "completion_ref": "",
            "status_raw": clean,
            "warning": "",
        }
    # Only «выполнено + реквизит» closes a task. «Выполнено частично», «готово к проверке» etc. do not.
    m_done_ref = _DONE_WITH_REF.match(clean)
    if m_done_ref and _DONE_NEGATION.search(m_done_ref.group(1)):
        m_done_ref = None
    if m_done_ref:
        ref_tail = m_done_ref.group(1).rstrip(")").strip()[:300]
        return {
            "done": True,
            "in_progress": False,
            "review": False,
            "returned": False,
            "completion_ref": ref_tail,
            "status_raw": clean,
            "warning": "",
        }

    return {
        "done": False,
        "in_progress": False,
        "review": False,
        "returned": False,
        "completion_ref": clean[:300],
        "status_raw": clean,
        "warning": f"Отметка «{clean}» сохранена в реквизиты выполнения без автоматического закрытия задачи",
    }


def parse_docx_document(file_bytes: bytes, period_override: str = "") -> Dict[str, Any]:
    """Stage 2.4-2.5: Полный разбор и проверка всех строк Word (.docx) до записи в БД."""
    try:
        zf_ctx = zipfile.ZipFile(io.BytesIO(file_bytes))
    except zipfile.BadZipFile as exc:
        raise ValueError("Файл не является корректным документом Word (.docx)") from exc

    with zf_ctx as zf:
        entries = zf.infolist()
        if len(entries) > MAX_DOCX_ENTRIES or sum(e.file_size for e in entries) > MAX_REQUEST_BYTES * 4:
            raise ValueError("Распакованный документ превышает допустимый размер")
        documents = [e for e in entries if e.filename == "word/document.xml"]
        if len(documents) != 1:
            raise ValueError("Файл не является корректным документом Word (.docx)")
        if documents[0].file_size > MAX_DOCX_XML_BYTES:
            raise ValueError("XML документа превышает допустимый размер")
        with zf.open(documents[0]) as doc:
            xml_bytes = doc.read(MAX_DOCX_XML_BYTES + 1)
        if len(xml_bytes) > MAX_DOCX_XML_BYTES:
            raise ValueError("XML документа превышает допустимый размер")

    declarations = xml_bytes.replace(b"\x00", b"")
    if b"<!DOCTYPE" in declarations or b"<!ENTITY" in declarations:
        raise ValueError("Документ содержит небезопасные XML-объявления")
    root = ET.fromstring(xml_bytes)

    plan_year, plan_month, period_found, header_title = extract_plan_period_info(root)
    override_clean = str(period_override or "").strip()
    if override_clean:
        if not re.fullmatch(r"\d{4}-\d{2}", override_clean):
            raise ValueError("Период плана должен быть в формате ГГГГ-ММ")
        oy, om = int(override_clean[:4]), int(override_clean[5:7])
        if not (1 <= om <= 12):
            raise ValueError("Месяц периода плана должен быть от 01 до 12")
        plan_year, plan_month, period_found = oy, om, True

    parsed: List[Dict[str, Any]] = []
    last_row_tasks: List[Dict[str, Any]] = []
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []
    today = datetime.date.today()
    source_row_num = 0

    for tbl in root.findall(f".//{W_NS}tbl"):
        current_group = "План работы"
        for tr in tbl.findall(f"{W_NS}tr"):
            source_row_num += 1
            tcs = tr.findall(f"{W_NS}tc")
            if not tcs:
                continue

            raw_cells = [(_extract_cell_text(tc), _extract_grid_span(tc)) for tc in tcs]
            non_empty = [txt for txt, _span in raw_cells if txt]
            if not non_empty:
                continue

            if len(raw_cells) == 1 and raw_cells[0][0]:
                current_group = re.sub(r"\s+", " ", raw_cells[0][0])
                last_row_tasks = []
                continue

            cols: List[str] = []
            for txt, span in raw_cells:
                cols.append(txt)
                for _ in range(span - 1):
                    cols.append("")

            if len(cols) < 4:
                continue

            row_joined = " ".join(cols).lower()
            if "мероприят" in row_joined and ("срок" in row_joined or "ответствен" in row_joined):
                continue

            if all(c.isdigit() for c in cols if c):
                continue

            row_no_label = re.sub(r"\s+", " ", cols[0]).strip() if cols else ""
            title = re.sub(r"\s+", " ", cols[1]).strip() if len(cols) > 1 else ""
            deadline_raw = cols[2] if len(cols) > 2 else ""
            raw_assignee = cols[3] if len(cols) > 3 else ""
            status_mark = cols[4].strip() if len(cols) > 4 else ""

            extracted_names = extract_assignees_from_text(raw_assignee)

            # Строка-продолжение таблицы (пустое мероприятие и срок, но указаны дополнительные ответственные)
            if not title:
                if last_row_tasks and not deadline_raw.strip() and extracted_names:
                    for prev in last_row_tasks:
                        existing = {prev["assignee"].lower()} | {n.lower() for n in prev.get("coassignee_names", [])}
                        for nm in extracted_names:
                            if not prev["assignee"]:
                                prev["assignee"] = nm
                                existing.add(nm.lower())
                            elif nm.lower() not in existing:
                                prev.setdefault("coassignee_names", []).append(nm)
                                existing.add(nm.lower())
                continue

            if extracted_names:
                assignee = extracted_names[0]
                coassignee_names = extracted_names[1:]
            else:
                assignee = re.sub(r"\s+", " ", raw_assignee).strip()
                coassignee_names = []

            display_row = f"№{row_no_label} (стр. {source_row_num})" if row_no_label else f"стр. {source_row_num}"
            try:
                iso_dates, date_warns = parse_ru_dates_detailed(
                    deadline_raw, plan_year, plan_month, period_known=period_found
                )
            except ValueError as exc:
                errors.append(
                    {
                        "source_row": source_row_num,
                        "row_label": display_row,
                        "title": title,
                        "field": "deadline",
                        "raw_value": re.sub(r"\s+", " ", deadline_raw).strip(),
                        "reason": f"Строка {display_row} («{title[:60]}»): {exc}",
                    }
                )
                last_row_tasks = []
                continue

            for dw in date_warns:
                warnings.append(
                    {
                        "source_row": source_row_num,
                        "row_label": display_row,
                        "title": title,
                        "raw_value": re.sub(r"\s+", " ", deadline_raw).strip(),
                        "reason": f"Строка {display_row}: {dw}",
                    }
                )

            st_info = classify_docx_status(status_mark)
            if st_info["warning"]:
                warnings.append(
                    {
                        "source_row": source_row_num,
                        "row_label": display_row,
                        "title": title,
                        "raw_value": st_info["status_raw"],
                        "reason": f"Строка {display_row}: {st_info['warning']}",
                    }
                )

            row_created: List[Dict[str, Any]] = []
            for iso_date in iso_dates:
                due_dt = datetime.date.fromisoformat(iso_date)
                days_left = (due_dt - today).days
                if st_info["done"]:
                    color, tag = "#D8F3DC", "Без тега"
                elif days_left < 0:
                    color, tag = "#F2948A", "Очень срочно!!!"
                elif days_left <= 3:
                    color, tag = "#B8D4F8", "Важно!"
                else:
                    color, tag = "#D8F3DC", "Без тега"

                t_dict = {
                    "id": str(uuid.uuid4()),
                    "source_row": source_row_num,
                    "title": title,
                    "date": iso_date,
                    "deadline_raw": re.sub(r"\s+", " ", deadline_raw).strip(),
                    "assignee": assignee,
                    "coassignee_names": list(coassignee_names),
                    "completion_ref": st_info["completion_ref"],
                    "status_raw": st_info["status_raw"],
                    "start_hour": None,
                    "duration": 1,
                    "color": color,
                    "tag": tag,
                    "project": current_group,
                    "done": st_info["done"],
                    "in_progress": st_info["in_progress"],
                    "review": st_info["review"],
                    "returned": st_info["returned"],
                    "created_by": "word_import",
                    "questions": [],
                }
                parsed.append(t_dict)
                row_created.append(t_dict)
            last_row_tasks = row_created

    period_str = f"{plan_year:04d}-{plan_month:02d}" if (period_found and plan_year and plan_month) else ""
    return {
        "tasks": parsed,
        "errors": errors,
        "warnings": warnings,
        "period": period_str,
        "period_found": period_found,
        "header_title": header_title,
    }


def parse_docx_tasks(file_bytes: bytes, period_override: str = "") -> List[Dict[str, Any]]:
    """Парсит таблицы Word (.docx); при наличии ошибочных строк выбрасывает DocxValidationError до записи."""
    doc = parse_docx_document(file_bytes, period_override=period_override)
    if doc["errors"]:
        first_msg = doc["errors"][0]["reason"]
        suffix = f" (всего ошибок: {len(doc['errors'])})" if len(doc["errors"]) > 1 else ""
        raise DocxValidationError(first_msg + suffix, errors=doc["errors"], warnings=doc["warnings"])
    return doc["tasks"]


def sse_delta(previous: List[Dict[str, Any]], payload: Dict[str, Any]) -> Dict[str, Any]:
    """Diff against the last snapshot actually written to this connection.

    The broker continues queuing full snapshots, so skipped/coalesced queued events
    never invalidate the receiver's base. A large change sends a full snapshot.
    """
    current = payload["tasks"]
    before = {task["id"]: task for task in previous}
    after = {task["id"]: task for task in current}
    changed = [task for task in current if before.get(task["id"]) != task]
    removed = [key for key in before if key not in after]
    if changed or removed:
        if len(changed) + len(removed) >= max(1, len(current) // 2):
            return payload
    result = {key: value for key, value in payload.items() if key != "tasks"}
    result.update(type="delta", changed=changed, removed=removed)
    if list(before) != list(after):
        result["order"] = list(after)
    return result


class EventBroker:
    """Персонализированная рассылка SSE-снимков с соблюдением прав доступа."""

    def __init__(self, store: SQLiteTaskStore):
        self.store = store
        self._lock = threading.Lock()
        self._subscribers: Dict[str, Dict[str, Any]] = {}
        self._dispatch_q: queue.Queue = queue.Queue()
        self._stopped = False
        self._dispatcher = threading.Thread(target=self._dispatch_loop, daemon=True)
        self._dispatcher.start()

    def stop(self) -> None:
        self._stopped = True
        self._dispatch_q.put((None, -1))
        if threading.current_thread() is not self._dispatcher:
            self._dispatcher.join(timeout=2.0)

    @staticmethod
    def _coalesce_batch(
        raw_batch: List[Tuple[Optional[Dict[str, Any]], Optional[int]]]
    ) -> List[Tuple[Optional[Dict[str, Any]], Optional[int]]]:
        """Stage 6.1: Объединяет только повторные безымянные запросы обновления снимка,
        сохраняя КАЖДОЕ отдельное уведомление (event_info != None) в исходном порядке."""
        if len(raw_batch) <= 1:
            return raw_batch
        events_ordered: List[Tuple[Optional[Dict[str, Any]], Optional[int]]] = []
        need_global_sync = False
        user_syncs: List[int] = []
        for ev, uid in raw_batch:
            if ev is not None:
                events_ordered.append((ev, uid))
                # A global event broadcast already delivers fresh snapshots to all users up to this point
                if uid is None:
                    need_global_sync = False
                    user_syncs.clear()
                elif uid in user_syncs:
                    user_syncs.remove(uid)
            else:
                if uid is None:
                    need_global_sync = True
                    user_syncs.clear()
                elif not need_global_sync and uid not in user_syncs:
                    user_syncs.append(uid)
        if need_global_sync:
            events_ordered.append((None, None))
        else:
            for uid in user_syncs:
                events_ordered.append((None, uid))
        return events_ordered

    def _dispatch_loop(self) -> None:
        while not self._stopped:
            first = self._dispatch_q.get()
            if self._stopped or first[1] == -1:
                break
            raw_batch = [first]
            while True:
                try:
                    nxt = self._dispatch_q.get_nowait()
                    if nxt[1] == -1:
                        self._stopped = True
                        break
                    raw_batch.append(nxt)
                except queue.Empty:
                    break
            if self._stopped:
                break
            for event_info, only_user_id in self._coalesce_batch(raw_batch):
                if self._stopped:
                    break
                try:
                    self._deliver(event_info=event_info, only_user_id=only_user_id)
                except Exception as exc:
                    sys.stderr.write(f"[SSE] Ошибка цикла рассылки: {type(exc).__name__}\n")

    def subscribe(self, user: Dict[str, Any], only_mine: bool) -> Tuple[str, queue.Queue]:
        sub_id = str(uuid.uuid4())
        q: queue.Queue = queue.Queue(maxsize=64)
        with self._lock:
            self._subscribers[sub_id] = {
                "user_id": user["id"],
                "full_name": user["full_name"],
                "only_mine": only_mine,
                "queue": q,
            }
        return sub_id, q

    def unsubscribe(self, sub_id: str) -> None:
        with self._lock:
            self._subscribers.pop(sub_id, None)

    def online_count(self) -> int:
        with self._lock:
            return len(self._subscribers)

    def build_payload(
        self,
        user: Dict[str, Any],
        only_mine: bool,
        event_info: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        tasks = self.store.list_tasks_for_user(user, only_mine=only_mine)
        payload: Dict[str, Any] = {
            "type": "sync",
            "workflow": True,
            "v7_auth": True,
            "tasks": tasks,
            "user": user,
            "is_admin": user["role"] in MANAGER_ROLES,
            "role": user["role"],
            "total_visible": len(tasks),
        }
        if event_info:
            targets = event_info.get("notify_user_ids")
            if targets is None or user["id"] in targets:
                payload["event"] = {k: v for k, v in event_info.items() if k != "notify_user_ids"}
        return payload

    def broadcast(
        self,
        event_info: Optional[Dict[str, Any]] = None,
        only_user_id: Optional[int] = None,
    ) -> None:
        self._dispatch_q.put((event_info, only_user_id))

    def _deliver(
        self,
        event_info: Optional[Dict[str, Any]] = None,
        only_user_id: Optional[int] = None,
    ) -> None:
        with self._lock:
            items = list(self._subscribers.items())
        if not items:
            return
        user_cache: Dict[int, Optional[Dict[str, Any]]] = {}
        tasks_cache: Dict[Tuple[int, bool], List[Dict[str, Any]]] = {}
        for sub_id, info in items:
            uid = info.get("user_id")
            if only_user_id is not None and uid != only_user_id:
                continue
            try:
                if uid not in user_cache:
                    user_cache[uid] = self.store.get_user(uid)
                fresh_user = user_cache[uid]
                if not fresh_user or not fresh_user["is_active"]:
                    continue
                only_mine = bool(info["only_mine"])
                t_key = (int(uid), only_mine)
                if t_key not in tasks_cache:
                    tasks_cache[t_key] = self.store.list_tasks_for_user(fresh_user, only_mine=only_mine)
                tasks = tasks_cache[t_key]
                payload: Dict[str, Any] = {
                    "type": "sync",
                    "workflow": True,
                    "v7_auth": True,
                    "tasks": tasks,
                    "user": fresh_user,
                    "is_admin": fresh_user["role"] in MANAGER_ROLES,
                    "role": fresh_user["role"],
                    "total_visible": len(tasks),
                }
                if event_info:
                    targets = event_info.get("notify_user_ids")
                    if targets is None or fresh_user["id"] in targets:
                        payload["event"] = {k: v for k, v in event_info.items() if k != "notify_user_ids"}
                q: queue.Queue = info["queue"]
                try:
                    q.put_nowait(payload)
                except queue.Full:
                    try:
                        q.get_nowait()
                    except queue.Empty:
                        pass
                    try:
                        q.put_nowait(payload)
                    except queue.Full:
                        pass
            except Exception as exc:
                # Stage 6.2: Log delivery failure WITHOUT leaking task contents, and continue to remaining subscribers
                sys.stderr.write(f"[SSE] Сбой доставки подписчику sub={str(sub_id)[:8]} uid={uid}: {type(exc).__name__}\n")


def _resident_bytes() -> Optional[int]:
    """Current process working set. Missing OS counters are not an error."""
    try:
        if sys.platform == "win32":
            import ctypes
            class Counters(ctypes.Structure):
                _fields_ = [("size", ctypes.c_uint32), ("faults", ctypes.c_uint32),
                            ("peak", ctypes.c_size_t), ("working", ctypes.c_size_t),
                            ("other", ctypes.c_size_t * 6)]
            stats = Counters()
            stats.size = ctypes.sizeof(stats)
            if ctypes.windll.psapi.GetProcessMemoryInfo(ctypes.c_void_p(-1), ctypes.byref(stats), stats.size):
                return stats.working
        elif sys.platform.startswith("linux"):
            with open("/proc/self/statm", encoding="ascii") as f:
                return int(f.read().split()[1]) * os.sysconf("SC_PAGE_SIZE")
    except (AttributeError, OSError, ValueError, IndexError):
        pass
    return None


class TaskHTTPServer(ThreadingHTTPServer):
    # Bounded listen backlog for synchronized desktop reconnects; the separate
    # MAX_CONNECTIONS semaphore still limits active workers. Default TCPServer backlog is 5.
    request_queue_size = min(128, MAX_CONNECTIONS)
    daemon_threads = True

    def __init__(self, server_address: Tuple[str, int], store: SQLiteTaskStore,
                 tls_context: Optional[ssl.SSLContext] = None):
        self.store = store
        self.tls_context = tls_context
        self._stats_lock = threading.Lock()
        self._started = self._sample_time = time.monotonic()
        self._sample_cpu = time.process_time()
        self._cpu_percent = None
        self._task_ms = deque(maxlen=200)
        self._recent_errors = deque(maxlen=12)
        self._responses = 0
        self._connections = threading.BoundedSemaphore(MAX_CONNECTIONS)
        self._sse_connections = threading.BoundedSemaphore(MAX_SSE_CONNECTIONS)
        self._login_lock = threading.Lock()
        self._login_attempts: Dict[Tuple[str, ...], List[float]] = {}
        super().__init__(server_address, TaskRequestHandler)
        self.broker = EventBroker(store)

    def metrics(self) -> Dict[str, Any]:
        with self._stats_lock:
            now = time.monotonic()
            elapsed = now - self._sample_time
            if elapsed >= 1:
                cpu = time.process_time()
                self._cpu_percent = round(100 * (cpu - self._sample_cpu) / elapsed / (os.cpu_count() or 1), 2)
                self._sample_time, self._sample_cpu = now, cpu
            samples = sorted(self._task_ms)
            result = dict(version=UI_VERSION, uptime=int(now - self._started),
                          cpu=self._cpu_percent, responses=self._responses,
                          errors=list(reversed(self._recent_errors)), samples=len(samples),
                          task_p95=round(samples[(95 * len(samples) - 1) // 100], 1) if samples else None)
        def size(path):
            try:
                return os.path.getsize(path)
            except OSError:
                return 0
        result.update(rss=_resident_bytes(), streams=self.broker.online_count(),
                      capacity=MAX_SSE_CONNECTIONS, port=self.server_address[1],
                      tls=self.tls_context is not None, cache=self.store.cache_metrics(),
                      database=size(self.store.db_path), wal=size(str(self.store.db_path) + "-wal"))
        return result

    @staticmethod
    def _login_keys(login: str, ip: str) -> Tuple[Tuple[str, ...], ...]:
        account = normalize_text(login[:256])
        return ("account", account, ip), ("account", account), ("ip", ip)

    def login_succeeded(self, login: str, ip: str) -> None:
        """Give back the attempt reserved by allow_login: only failures count towards the limits."""
        with self._login_lock:
            for key in self._login_keys(login, ip):
                times = self._login_attempts.get(key)
                if times:
                    times.pop()

    def allow_login(self, login: str, ip: str) -> bool:
        now = time.monotonic()
        with self._login_lock:
            cutoff = now - LOGIN_WINDOW_SECONDS
            for key, times in list(self._login_attempts.items()):
                fresh = [t for t in times if t > cutoff]
                if fresh:
                    self._login_attempts[key] = fresh
                else:
                    del self._login_attempts[key]
            keys = self._login_keys(login, ip)
            limits = (LOGIN_ACCOUNT_LIMIT, LOGIN_ACCOUNT_TOTAL_LIMIT, LOGIN_IP_LIMIT)
            if any(len(self._login_attempts.get(k, [])) >= limit for k, limit in zip(keys, limits)):
                return False
            # Bound memory even under many distinct bogus logins.
            if len(self._login_attempts) >= 10000 and any(k not in self._login_attempts for k in keys):
                return False
            for k in keys:
                self._login_attempts.setdefault(k, []).append(now)
            return True

    def process_request(self, request: Any, client_address: Any) -> None:
        if not self._connections.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            request.settimeout(REQUEST_TIMEOUT_SECONDS)
            try:
                request.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            except OSError:
                pass
            super().process_request(request, client_address)
        except BaseException:
            self._connections.release()
            raise

    def process_request_thread(self, request: Any, client_address: Any) -> None:
        try:
            # Handshake in bounded worker, not in the accept loop.
            if self.tls_context is not None:
                request.settimeout(15)
                try:
                    request = self.tls_context.wrap_socket(request, server_side=True)
                except OSError:
                    self.shutdown_request(request)
                    return
                request.settimeout(REQUEST_TIMEOUT_SECONDS)
            super().process_request_thread(request, client_address)
        finally:
            self._connections.release()

    def server_close(self) -> None:
        try:
            self.broker.stop()
        except Exception:
            pass
        super().server_close()


def _json_on_crash(method):
    """An unexpected error must reach the client as a JSON 500, not as a dropped connection."""
    @functools.wraps(method)
    def wrapper(self):
        self._response_started = False
        try:
            method(self)
        except (ConnectionError, socket.timeout):
            raise  # The client is gone; BaseHTTPRequestHandler closes the connection.
        except Exception:
            traceback.print_exc()
            self.close_connection = True
            if not self._response_started:
                self._send_json(500, {"detail": "Внутренняя ошибка сервера. Подробности — в окне сервера."})
    return wrapper


class TaskRequestHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server: TaskHTTPServer  # type: ignore[assignment]

    def log_message(self, format: str, *args: Any) -> None:
        # Avoid leaking query tokens in console logs
        msg = format % args
        msg = re.sub(r"(token=)[^&\s]+", r"\1***", msg)
        sys.stdout.write(f"[{datetime.datetime.now().strftime('%H:%M:%S')}] {self.address_string()} - {msg}\n")
        sys.stdout.flush()

    def handle(self):
        try:
            super().handle()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            # Browser navigated away or the client closed a keep-alive connection.
            self.close_connection = True

    def send_response(self, code, message=None):
        self._response_started = True
        with self.server._stats_lock:
            self.server._responses += 1
            if code >= 400:
                # Do not log paths, query strings, credentials, names or bodies.
                self.server._recent_errors.append({"at": int(time.time()), "status": int(code)})
        super().send_response(code, message)

    def _send_security_headers(self) -> None:
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; connect-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")

    def _send_json(self, status: int, data: Any, *, session_cookie: Optional[str] = None) -> None:
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self._send_json_body(status, body, session_cookie=session_cookie)

    def _send_json_body(self, status: int, body: bytes, *, session_cookie: Optional[str] = None) -> None:
        self.send_response(status)
        self._send_security_headers()
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        if status >= 400:
            self.close_connection = True
            self.send_header("Connection", "close")
        if session_cookie is not None:
            self.send_header("Set-Cookie", session_cookie)
        self.end_headers()
        self.wfile.write(body)

    def _send_text(self, status: int, content_type: str, text: str, cache_control: str = "no-store") -> None:
        body = text.encode("utf-8")
        self.send_response(status)
        self._send_security_headers()
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache_control)
        self.end_headers()
        self.wfile.write(body)

    def _send_html(self, status: int, html_text: str) -> None:
        self._send_text(status, "text/html; charset=utf-8", html_text, "no-store")

    def _send_file(self, filename: str, mime_type: str, data: bytes) -> None:
        ascii_fallback = re.sub(r"[^A-Za-z0-9._-]+", "_", filename).strip("_") or "download"
        encoded = quote(filename, safe="")
        self.send_response(200)
        self._send_security_headers()
        self.send_header("Content-Type", mime_type)
        self.send_header("Content-Disposition", f'attachment; filename="{ascii_fallback}"; filename*=UTF-8\'\'{encoded}')
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _send_file_stream(self, filename: str, mime_type: str, file_path: str, size_bytes: int) -> None:
        """Stage 4.4: Потоковая отправка файла чанками по 64 КБ с точным Content-Length без загрузки в ОЗУ."""
        ascii_fallback = re.sub(r"[^A-Za-z0-9._-]+", "_", filename).strip("_") or "download"
        encoded = quote(filename, safe="")
        self.send_response(200)
        self._send_security_headers()
        self.send_header("Content-Type", mime_type)
        self.send_header("Content-Disposition", f'attachment; filename="{ascii_fallback}"; filename*=UTF-8\'\'{encoded}')
        self.send_header("Content-Length", str(size_bytes))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        with open(file_path, "rb") as f:
            while True:
                chunk = f.read(65536)
                if not chunk:
                    break
                self.wfile.write(chunk)

    def _read_body(self) -> bytes:
        if self.headers.get("Transfer-Encoding") or len(self.headers.get_all("Content-Length", [])) > 1:
            raise ValueError("Недопустимый формат тела запроса")
        length = int(self.headers.get("Content-Length", "0") or "0")
        if length < 0 or length > MAX_REQUEST_BYTES:
            raise ValueError("Размер тела запроса превышает допустимый предел")
        body = self.rfile.read(length) if length > 0 else b""
        if len(body) != length:
            raise ValueError("Тело запроса получено не полностью")
        return body

    def _read_json(self) -> Dict[str, Any]:
        raw = self._read_body()
        if not raw:
            return {}
        data = json.loads(raw.decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError("Ожидался JSON-объект")
        return data

    def _same_web_origin(self) -> bool:
        origin = self.headers.get("Origin")
        scheme = "https" if self.server.tls_context is not None else "http"
        host = self.headers.get("Host", "")
        return origin is None or bool(host and origin.lower() == f"{scheme}://{host}".lower())

    def _web_request(self) -> bool:
        # A custom header cannot be forged by a cross-origin HTML form; browsers
        # require a CORS preflight for cross-origin JS, and this server permits no CORS.
        return self.headers.get("X-Poryadok-Web") == "1" and self._same_web_origin()

    def _cookie_name(self) -> str:
        return "__Host-poryadok_session" if self.server.tls_context is not None else "poryadok_session"

    def _session_cookie(self, token: str, *, remember: bool = False, clear: bool = False) -> str:
        cookie = SimpleCookie()
        name = self._cookie_name()
        cookie[name] = token
        morsel = cookie[name]
        morsel["path"] = "/"
        morsel["httponly"] = True
        if self.server.tls_context is not None:
            morsel["secure"] = True
        if clear:
            morsel["max-age"] = 0
        elif remember:
            morsel["max-age"] = 30 * 24 * 60 * 60
        # Python 3.7 SimpleCookie does not yet know the SameSite attribute.
        return morsel.OutputString() + "; SameSite=Strict"

    def _extract_token(self, qs: Optional[Dict[str, List[str]]] = None) -> str:
        auth = self.headers.get("Authorization", "")
        if auth.lower().startswith("bearer "):
            return auth[7:].strip()
        hdr = self.headers.get("X-Session-Token", "").strip()
        if hdr:
            return hdr
        # Browser cookies are ambient authority: require a same-origin custom
        # header for writes; EventSource and other reads need no query tokens.
        if not self._same_web_origin() or (self.command not in ("GET", "HEAD") and not self._web_request()):
            return ""
        try:
            cookie = SimpleCookie(self.headers.get("Cookie", ""))
        except CookieError:
            return ""
        session = cookie.get(self._cookie_name())
        return session.value if session else ""

    def _require_user(self, qs: Optional[Dict[str, List[str]]] = None) -> Optional[Dict[str, Any]]:
        token = self._extract_token(qs)
        user = self.server.store.get_user_by_token(token)
        if not user:
            self._send_json(401, {"detail": "Требуется вход по логину и паролю"})
            return None
        # All tabs share the browser cookie. Never let a tab still showing one
        # user's UI mutate or fetch another user's data after a login elsewhere.
        expected_user = self.headers.get("X-Poryadok-User")
        if expected_user is not None or (self.command not in ("GET", "HEAD") and self._web_request()):
            if expected_user != str(user["id"]):
                self._send_json(401, {"detail": "Учётная запись изменилась. Обновите страницу и войдите снова."})
                return None
        return user

    @_json_on_crash
    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        qs = parse_qs(parsed.query)

        if path == "/":
            self._send_html(200, render_web_panel(self.server.broker.online_count()))
            return

        if path == "/assets/app.css":
            self._send_text(200, "text/css; charset=utf-8", APP_CSS, "no-cache")
            return

        if path == "/assets/theme.js":
            self._send_text(200, "application/javascript; charset=utf-8", THEME_JS, "no-cache")
            return

        if path == "/assets/app.js":
            self._send_text(200, "application/javascript; charset=utf-8", APP_JS, "no-cache")
            return

        if path == "/favicon.ico":
            self.send_response(204)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return

        user = self._require_user(qs)
        if not user:
            return

        if path == "/api/admin/metrics":
            if user["role"] != "admin":
                self._send_json(403, {"detail": "Только для администратора"})
                return
            self._send_json(200, self.server.metrics())
            return

        if path == "/api/me":
            self._send_json(200, user)
            return

        if path == "/api/departments":
            self._send_json(200, self.server.store.list_departments())
            return

        if path == "/api/users":
            self._send_json(200, self.server.store.list_users(user))
            return

        if path == "/api/tasks":
            only_mine = qs.get("only_mine", ["false"])[0].lower() == "true"
            archived_mode = qs.get("archived", ["active"])[0].lower()
            if archived_mode not in ("active", "only", "all"):
                archived_mode = "active"
            try:
                started = time.monotonic()
                limit = int(qs["limit"][0]) if "limit" in qs else None
                offset = int(qs.get("offset", ["0"])[0])
                if ((limit is not None and not 1 <= limit <= 500) or offset < 0
                        or (offset and limit is None)):
                    raise ValueError()
            except ValueError:
                self._send_json(400, {"detail": "Укажите limit от 1 до 500 и неотрицательный offset"})
                return
            try:
                body = self.server.store.list_tasks_json_for_user(
                    user, only_mine=only_mine, archived_mode=archived_mode, limit=limit, offset=offset)
                with self.server._stats_lock:
                    self.server._task_ms.append((time.monotonic() - started) * 1000)
            except PermissionError as exc:
                self._send_json(403, {"detail": str(exc)})
                return
            self._send_json_body(200, body)
            return

        if path == "/api/plans":
            try:
                self._send_json(200, self.server.store.list_plans(user))
            except PermissionError as exc:
                self._send_json(403, {"detail": str(exc)})
            return

        if path == "/api/admin/attachments-audit":
            try:
                self._send_json(200, self.server.store.audit_attachments(user))
            except PermissionError as exc:
                self._send_json(403, {"detail": str(exc)})
            return

        if path == "/api/admin/backup":
            tmp_zip = ""
            try:
                bname, tmp_zip, bsize = self.server.store.create_backup_zip_file(user)
                self._send_file_stream(bname, "application/zip", tmp_zip, bsize)
            except PermissionError as exc:
                self._send_json(403, {"detail": str(exc)})
            except (FileNotFoundError, ValueError) as exc:
                self._send_json(409, {"detail": str(exc)})
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
                pass
            finally:
                if tmp_zip and os.path.exists(tmp_zip):
                    try:
                        os.remove(tmp_zip)
                    except OSError:
                        pass
            return

        if path == "/api/reports/export":
            fmt = qs.get("format", ["docx"])[0].strip().lower()
            date_from = qs.get("date_from", [""])[0].strip()
            date_to = qs.get("date_to", [""])[0].strip()
            month = qs.get("month", [""])[0].strip()
            inc_arc = qs.get("include_archived", ["false"])[0].lower() == "true"
            try:
                rname, rmime, rdata = self.server.store.export_report(
                    user, fmt=fmt, date_from=date_from, date_to=date_to, include_archived=inc_arc, month=month
                )
            except PermissionError as exc:
                self._send_json(403, {"detail": str(exc)})
                return
            except ValueError as exc:
                self._send_json(400, {"detail": str(exc)})
                return
            self._send_file(rname, rmime, rdata)
            return

        m_hist = re.fullmatch(r"/api/tasks/([^/]+)/history", path)
        if m_hist:
            try:
                hist = self.server.store.get_history(user, m_hist.group(1))
            except PermissionError as exc:
                self._send_json(403, {"detail": str(exc)})
                return
            if hist is None:
                self._send_json(404, {"detail": "Задача не найдена"})
                return
            self._send_json(200, hist)
            return

        m_att_list = re.fullmatch(r"/api/tasks/([^/]+)/attachments", path)
        if m_att_list:
            try:
                atts = self.server.store.list_attachments(user, m_att_list.group(1))
            except PermissionError as exc:
                self._send_json(403, {"detail": str(exc)})
                return
            if atts is None:
                self._send_json(404, {"detail": "Задача не найдена"})
                return
            self._send_json(200, atts)
            return

        m_arc = re.fullmatch(r"/api/tasks/([^/]+)/archive", path)
        if m_arc:
            tmp_zip = ""
            try:
                arc = self.server.store.build_task_archive_file(user, m_arc.group(1))
                if arc is None:
                    self._send_json(404, {"detail": "Задача не найдена"})
                    return
                arc_name, tmp_zip, arc_size = arc
            except PermissionError as exc:
                self._send_json(403, {"detail": str(exc)})
                return
            except (FileNotFoundError, ValueError) as exc:
                self._send_json(409, {"detail": str(exc)})
                return
            except OSError:
                self._send_json(500, {"detail": "Не удалось подготовить ZIP-архив"})
                return
            try:
                self._send_file_stream(arc_name, "application/zip", tmp_zip, arc_size)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
                pass
            finally:
                try:
                    os.remove(tmp_zip)
                except OSError:
                    pass
            return

        m_att_dl = re.fullmatch(r"/api/attachments/([^/]+)", path)
        if m_att_dl:
            try:
                res = self.server.store.get_attachment_file_info(user, m_att_dl.group(1))
            except PermissionError as exc:
                self._send_json(403, {"detail": str(exc)})
                return
            except FileNotFoundError as exc:
                self._send_json(404, {"detail": str(exc)})
                return
            if res is None:
                self._send_json(404, {"detail": "Вложение не найдено"})
                return
            meta, full_path, size_bytes = res
            try:
                self._send_file_stream(meta["original_name"], meta["mime_type"], full_path, size_bytes)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
                pass
            return

        if path == "/api/client/update":
            arch = qs.get("arch", [""])[0].strip().lower()
            self._send_json(200, self.server.store.get_client_update_info(arch))
            return

        if path == "/api/client/update/download":
            arch = qs.get("arch", ["x64"])[0].strip().lower()
            res = self.server.store.get_client_update_binary(arch)
            if not res:
                self._send_json(404, {"detail": "Обновление для этой разрядности не загружено на сервер"})
                return
            fname, raw = res
            self._send_file(fname, "application/octet-stream", raw)
            return

        if path == "/api/events":
            only_mine = qs.get("only_mine", ["false"])[0].lower() == "true"
            supports_delta = qs.get("delta", ["0"])[0] == "1"
            self._handle_sse(user, only_mine, supports_delta)
            return

        self._send_json(404, {"detail": "Маршрут не найден"})

    def _handle_sse(self, user: Dict[str, Any], only_mine: bool, supports_delta: bool = False) -> None:
        if not self.server._sse_connections.acquire(blocking=False):
            self._send_json(503, {"detail": "Слишком много подключений событий"})
            return
        try:
            self._serve_sse(user, only_mine, supports_delta)
        finally:
            self.server._sse_connections.release()

    def _serve_sse(self, user: Dict[str, Any], only_mine: bool, supports_delta: bool = False) -> None:
        self.send_response(200)
        self._send_security_headers()
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "keep-alive")
        self.end_headers()

        token = self._extract_token()
        # The desktop client only listens, so its open stream counts as activity (up to the 12-hour maximum).
        # A browser tab authenticates by cookie and keeps the idle timeout.
        desktop = self.headers.get("Authorization", "").lower().startswith("bearer ")
        touched = time.monotonic()
        sub_id, q = self.server.broker.subscribe(user, only_mine)
        try:
            if not self.server.store.get_user_by_token(token, touch=False):
                return
            initial = self.server.broker.build_payload(user, only_mine)
            if not self.server.store.get_user_by_token(token, touch=False):
                return
            self._write_sse(initial)
            previous = initial["tasks"] if supports_delta else []
            del initial
            while True:
                try:
                    payload = q.get(timeout=15)
                except queue.Empty:
                    payload = None
                touch = desktop and time.monotonic() - touched >= SSE_TOUCH_SECONDS
                if not self.server.store.get_user_by_token(token, touch=touch):
                    break
                if touch:
                    touched = time.monotonic()
                if payload is None:
                    self.wfile.write(b": ping\n\n")
                    self.wfile.flush()
                else:
                    self._write_sse(sse_delta(previous, payload) if supports_delta else payload)
                    if supports_delta:
                        previous = payload["tasks"]
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
            pass
        finally:
            self.close_connection = True
            self.server.broker.unsubscribe(sub_id)

    def _write_sse(self, payload: Dict[str, Any]) -> None:
        line = "data: " + json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n\n"
        self.wfile.write(line.encode("utf-8"))
        self.wfile.flush()

    @_json_on_crash
    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        qs = parse_qs(parsed.query)

        if path == "/api/login":
            if self.headers.get("X-Poryadok-Web") == "1" and not self._web_request():
                self._send_json(403, {"detail": "Недопустимый источник веб-запроса"})
                return
            try:
                body = self._read_json()
            except (ValueError, json.JSONDecodeError) as exc:
                self._send_json(400, {"detail": str(exc)})
                return
            login = str(body.get("login", "")).strip()
            password = str(body.get("password", ""))
            remember = bool(body.get("remember", False))
            if not self.server.allow_login(login, self.client_address[0]):
                self._send_json(429, {"detail": "Слишком много попыток входа. Повторите через 5 минут"})
                return
            auth_res = self.server.store.authenticate(login, password, remember=remember)
            if not auth_res:
                self._send_json(401, {"detail": "Неверный логин или пароль"})
                return
            self.server.login_succeeded(login, self.client_address[0])
            token, user = auth_res
            response = {
                "user": user,
                "login": user["login"],
                "is_admin": user["is_admin"],
                "role": user["role"],
            }
            if self._web_request():
                previous_token = self._extract_token()
                if previous_token and previous_token != token:
                    self.server.store.logout(previous_token)
                self._send_json(200, response, session_cookie=self._session_cookie(token, remember=remember))
            else:
                response["token"] = token
                self._send_json(200, response)
            return

        if path == "/api/logout":
            token = self._extract_token(qs)
            if not token:
                self._send_json(401, {"detail": "Требуется вход по логину и паролю"})
                return
            if self._web_request() and not self._require_user():
                return
            self.server.store.logout(token)
            if self._web_request():
                self._send_json(200, {"ok": True}, session_cookie=self._session_cookie("", clear=True))
            else:
                self._send_json(200, {"ok": True})
            return

        user = self._require_user(qs)
        if not user:
            return

        if path == "/api/me/password":
            try:
                body = self._read_json()
            except (ValueError, json.JSONDecodeError) as exc:
                self._send_json(400, {"detail": str(exc)})
                return
            ip = self.client_address[0]
            if not self.server.allow_login(user["login"], ip):
                self._send_json(429, {"detail": "Слишком много попыток. Повторите через 5 минут"})
                return
            try:
                changed = self.server.store.change_own_password(
                    user["id"], str(body.get("old_password") or ""), str(body.get("new_password") or ""), self._extract_token(qs))
            except ValueError as exc:  # The new password is unsuitable; this was not a guess.
                self.server.login_succeeded(user["login"], ip)
                self._send_json(400, {"detail": str(exc)})
                return
            if not changed:
                self._send_json(403, {"detail": "Текущий пароль указан неверно"})
                return
            self.server.login_succeeded(user["login"], ip)
            self._send_json(200, {"ok": True})
            return

        if path == "/api/departments":
            if user["role"] not in ("admin", "unit_head"):
                self._send_json(403, {"detail": "Создание подразделений доступно администратору или руководителю подразделения"})
                return
            try:
                body = self._read_json()
                dept = self.server.store.create_department(
                    str(body.get("name", "")),
                    body.get("parent_id"),
                )
            except (ValueError, json.JSONDecodeError) as exc:
                self._send_json(400, {"detail": str(exc)})
                return
            self._send_json(201, dept)
            return

        if path == "/api/users":
            if user["role"] not in ("admin", "unit_head"):
                self._send_json(403, {"detail": "Управление пользователями доступно администратору или руководителю подразделения"})
                return
            try:
                body = self._read_json()
                created = self.server.store.create_user(
                    login=str(body.get("login", "")),
                    password=str(body.get("password", "")),
                    full_name=str(body.get("full_name", "")),
                    role=str(body.get("role", "employee")),
                    department_id=body.get("department_id"),
                    actor=user,
                )
            except PermissionError as exc:
                self._send_json(403, {"detail": str(exc)})
                return
            except (ValueError, json.JSONDecodeError) as exc:
                self._send_json(400, {"detail": str(exc)})
                return
            self._send_json(201, created)
            return

        if path == "/api/tasks":
            try:
                body = self._read_json()
                task, event_info = self.server.store.create_task(user, body)
            except PermissionError as exc:
                self._send_json(403, {"detail": str(exc)})
                return
            except (ValueError, json.JSONDecodeError) as exc:
                self._send_json(400, {"detail": str(exc)})
                return
            if task["is_personal"]:
                self.server.broker.broadcast(only_user_id=user["id"])
            else:
                self.server.broker.broadcast(event_info=event_info)
            self._send_json(200, task)
            return

        if path == "/api/admin/client-update":
            if user["role"] != "admin":
                self._send_json(403, {"detail": "Публикация обновлений доступна только администратору"})
                return
            arch = qs.get("arch", ["x64"])[0].strip().lower()
            version = qs.get("version", [""])[0].strip()
            notes = qs.get("notes", [""])[0].strip()
            try:
                raw = self._read_body()
            except ValueError as exc:
                self._send_json(413, {"detail": str(exc)})
                return
            try:
                info = self.server.store.save_client_update(user, arch, version, raw, notes=notes)
            except PermissionError as exc:
                self._send_json(403, {"detail": str(exc)})
                return
            except ValueError as exc:
                self._send_json(400, {"detail": str(exc)})
                return
            self.server.broker.broadcast(
                event_info={
                    "kind": "client_update_available",
                    "version": info["version"],
                    "arch": info["arch"],
                    "notes": info["notes"],
                    "author": user["full_name"],
                }
            )
            self._send_json(201, info)
            return

        if path == "/api/plans/bind-tasks":
            try:
                body = self._read_json()
                res = self.server.store.bind_legacy_tasks_to_plan(
                    user,
                    task_ids=body.get("task_ids") or [],
                    plan_id=body.get("plan_id"),
                    plan_name=str(body.get("plan_name") or ""),
                    period=str(body.get("period") or ""),
                    department_id=body.get("department_id"),
                )
            except PermissionError as exc:
                self._send_json(403, {"detail": str(exc)})
                return
            except (ValueError, json.JSONDecodeError) as exc:
                self._send_json(400, {"detail": str(exc)})
                return
            if res.get("bound_count"):
                self.server.broker.broadcast()
            self._send_json(200, res)
            return

        if path == "/api/import-docx":
            if user["role"] not in MANAGER_ROLES:
                self._send_json(403, {"detail": "Импорт Word доступен только руководителю или администратору"})
                return
            replace = qs.get("replace", ["false"])[0].lower() == "true"
            # Stage 1.2: Reject old destructive replace=true immediately BEFORE reading or parsing DOCX
            if replace:
                self._send_json(
                    409,
                    {
                        "detail": (
                            "Старый режим полной замены плана (replace=true) заблокирован для защиты данных. "
                            "Используйте предпросмотр безопасного обновления плана (/api/import-docx/preview)."
                        )
                    },
                )
                return
            period_override = qs.get("period", [""])[0].strip()
            raw_plan_id = qs.get("plan_id", [""])[0].strip()
            plan_id_val = int(raw_plan_id) if raw_plan_id.isdigit() else None
            try:
                raw_bytes = self._read_body()
            except ValueError as exc:
                self._send_json(413, {"detail": str(exc)})
                return
            if not raw_bytes:
                self._send_json(400, {"detail": "Файл пустой"})
                return
            try:
                doc = parse_docx_document(raw_bytes, period_override=period_override)
            except Exception as exc:
                self._send_json(400, {"detail": f"Не удалось прочитать Word: {exc}"})
                return
            if doc["errors"]:
                first_reason = doc["errors"][0]["reason"]
                suffix = f" (всего ошибок: {len(doc['errors'])})" if len(doc["errors"]) > 1 else ""
                self._send_json(
                    400,
                    {
                        "detail": first_reason + suffix,
                        "errors": doc["errors"],
                        "warnings": doc["warnings"],
                        "period_found": doc["period_found"],
                        "period": doc["period"],
                    },
                )
                return
            if not doc["tasks"]:
                self._send_json(400, {"detail": "В таблице документа не найдено задач"})
                return
            try:
                stats = self.server.store.merge_imported(user, doc["tasks"], replace=False, plan_id=plan_id_val)
            except PermissionError as exc:
                self._send_json(403, {"detail": str(exc)})
                return
            except ConflictError as exc:
                self._send_json(409, {"detail": str(exc)})
                return
            except ValueError as exc:
                self._send_json(400, {"detail": str(exc)})
                return
            stats["warnings"] = doc["warnings"]
            stats["period"] = doc["period"]
            stats["period_found"] = doc["period_found"]
            if stats.get("added", 0) > 0:
                self.server.broker.broadcast(event_info={"kind": "word_imported", "added": stats["added"]})
            self._send_json(200, stats)
            return

        if path == "/api/import-docx/preview":
            if user["role"] not in MANAGER_ROLES:
                self._send_json(403, {"detail": "Обновление плана доступно только руководителю или администратору"})
                return
            plan_name_qs = qs.get("plan_name", [""])[0].strip()
            period_qs = qs.get("period", [""])[0].strip()
            dept_qs = qs.get("department_id", [""])[0].strip()
            dept_val: Optional[int] = int(dept_qs) if dept_qs.isdigit() else None
            try:
                raw_bytes = self._read_body()
            except ValueError as exc:
                self._send_json(413, {"detail": str(exc)})
                return
            if not raw_bytes:
                self._send_json(400, {"detail": "Файл пустой"})
                return
            file_sha256 = hashlib.sha256(raw_bytes).hexdigest()
            try:
                doc = parse_docx_document(raw_bytes, period_override=period_qs)
            except Exception as exc:
                self._send_json(400, {"detail": f"Не удалось прочитать Word: {exc}"})
                return
            if doc["errors"]:
                first_reason = doc["errors"][0]["reason"]
                suffix = f" (всего ошибок: {len(doc['errors'])})" if len(doc["errors"]) > 1 else ""
                self._send_json(
                    400,
                    {
                        "detail": first_reason + suffix,
                        "errors": doc["errors"],
                        "warnings": doc["warnings"],
                        "period_found": doc["period_found"],
                        "period": doc["period"],
                    },
                )
                return
            if not doc["tasks"]:
                self._send_json(400, {"detail": "В таблице документа не найдено задач"})
                return
            eff_period = period_qs or doc["period"]
            if not eff_period:
                self._send_json(
                    400,
                    {
                        "detail": "В шапке документа не найден месяц и год плана. Укажите период (ГГГГ-ММ) перед предпросмотром.",
                        "period_required": True,
                        "warnings": doc["warnings"],
                    },
                )
                return
            eff_plan_name = plan_name_qs or doc["header_title"] or "План работы"
            try:
                preview = self.server.store.preview_plan_replacement(
                    user,
                    imported=doc["tasks"],
                    file_sha256=file_sha256,
                    plan_name=eff_plan_name,
                    period=eff_period,
                    department_id=dept_val,
                    warnings=[w["reason"] for w in doc["warnings"]],
                )
            except PermissionError as exc:
                self._send_json(403, {"detail": str(exc)})
                return
            except ValueError as exc:
                self._send_json(400, {"detail": str(exc)})
                return
            self._send_json(200, preview)
            return

        if path == "/api/import-docx/apply":
            if user["role"] not in MANAGER_ROLES:
                self._send_json(403, {"detail": "Обновление плана доступно только руководителю или администратору"})
                return
            try:
                body = self._read_json()
                res = self.server.store.apply_plan_replacement(
                    user,
                    op_id=str(body.get("op_id") or ""),
                    file_sha256=str(body.get("file_sha256") or ""),
                )
            except PermissionError as exc:
                self._send_json(403, {"detail": str(exc)})
                return
            except (ConflictError, FileNotFoundError) as exc:
                self._send_json(409, {"detail": str(exc)})
                return
            except (ValueError, json.JSONDecodeError) as exc:
                self._send_json(400, {"detail": str(exc)})
                return
            if not res.get("idempotent_replay"):
                self.server.broker.broadcast(
                    event_info={
                        "kind": "plan_replaced",
                        "plan_name": res["plan_name"],
                        "period": res["period"],
                        "added": res["added"],
                        "archived": res["archived"],
                    }
                )
            self._send_json(200, res)
            return

        m_att_up = re.fullmatch(r"/api/tasks/([^/]+)/attachments", path)
        if m_att_up:
            task_id = m_att_up.group(1)
            filename = unquote(self.headers.get("X-Filename", "") or (qs.get("filename", [""])[0])).strip()
            try:
                raw_bytes = self._read_body()
            except ValueError as exc:
                self._send_json(413, {"detail": str(exc)})
                return
            try:
                att = self.server.store.add_attachment(user, task_id, filename, raw_bytes)
            except PermissionError as exc:
                self._send_json(403, {"detail": str(exc)})
                return
            except ValueError as exc:
                self._send_json(400, {"detail": str(exc)})
                return
            if att is None:
                self._send_json(404, {"detail": "Задача не найдена"})
                return
            self.server.broker.broadcast()
            self._send_json(201, att)
            return

        m = re.fullmatch(r"/api/tasks/([^/]+)/questions", path)
        if m:
            task_id = m.group(1)
            try:
                body = self._read_json()
                msg = self.server.store.add_question(user, task_id, str(body.get("text", "")))
            except PermissionError as exc:
                self._send_json(403, {"detail": str(exc)})
                return
            except RateLimitError as exc:
                self._send_json(429, {"detail": str(exc)})
                return
            except (ValueError, json.JSONDecodeError) as exc:
                self._send_json(400, {"detail": str(exc)})
                return
            if not msg:
                self._send_json(404, {"detail": "Задача не найдена"})
                return
            notify_targets = self.server.store.get_task_notification_targets(user, task_id)
            ev_q = {
                "kind": "question_added",
                "task_id": task_id,
                "author": msg["author"],
                "text": msg["text"],
                "notify_user_ids": notify_targets,
            } if notify_targets else None
            self.server.broker.broadcast(event_info=ev_q)
            self._send_json(200, msg)
            return

        m_read = re.fullmatch(r"/api/tasks/([^/]+)/read", path)
        if m_read:
            task_id = m_read.group(1)
            try:
                seq = self.server.store.mark_task_read(user, task_id)
            except PermissionError as exc:
                self._send_json(403, {"detail": str(exc)})
                return
            if seq is None:
                self._send_json(404, {"detail": "Задача не найдена"})
                return
            self.server.broker.broadcast(only_user_id=user["id"])
            self._send_json(200, {"ok": True, "last_read_seq": seq})
            return

        self._send_json(404, {"detail": "Маршрут не найден"})

    @_json_on_crash
    def do_PATCH(self) -> None:
        parsed = urlparse(self.path)
        qs = parse_qs(parsed.query)
        user = self._require_user(qs)
        if not user:
            return

        m_dept = re.fullmatch(r"/api/departments/(\d+)", parsed.path)
        if m_dept:
            if user["role"] not in ("admin", "unit_head"):
                self._send_json(403, {"detail": "Изменение подразделений доступно администратору или руководителю подразделения"})
                return
            try:
                body = self._read_json()
                updated_d = self.server.store.update_department(int(m_dept.group(1)), body)
            except (ValueError, json.JSONDecodeError) as exc:
                self._send_json(400, {"detail": str(exc)})
                return
            if not updated_d:
                self._send_json(404, {"detail": "Подразделение не найдено"})
                return
            self.server.broker.broadcast()
            self._send_json(200, updated_d)
            return

        m_user = re.fullmatch(r"/api/users/(\d+)", parsed.path)
        if m_user:
            if user["role"] not in ("admin", "unit_head"):
                self._send_json(403, {"detail": "Изменение пользователей доступно администратору или руководителю подразделения"})
                return
            try:
                body = self._read_json()
                updated_u = self.server.store.update_user(int(m_user.group(1)), body, actor=user)
            except PermissionError as exc:
                self._send_json(403, {"detail": str(exc)})
                return
            except (ValueError, json.JSONDecodeError) as exc:
                self._send_json(400, {"detail": str(exc)})
                return
            if not updated_u:
                self._send_json(404, {"detail": "Пользователь не найден"})
                return
            self._send_json(200, updated_u)
            return

        m = re.fullmatch(r"/api/tasks/([^/]+)", parsed.path)
        if not m:
            self._send_json(404, {"detail": "Маршрут не найден"})
            return

        task_id = m.group(1)
        try:
            body = self._read_json()
        except (ValueError, json.JSONDecodeError) as exc:
            self._send_json(400, {"detail": str(exc)})
            return

        allowed = {"done", "in_progress", "title", "date", "assignee", "assignee_id", "shared_scope", "department_id", "coassignee_ids", "tag", "color", "project", "completion_ref"}
        updates = {k: v for k, v in body.items() if k in allowed}
        try:
            updated, event_info = self.server.store.update_task(
                user,
                task_id,
                updates,
                body.get("action"),
                body.get("reason") or "",
                body.get("new_date") or "",
                expected=body["expected"] if isinstance(body.get("expected"), dict) else None,
            )
        except PermissionError as exc:
            self._send_json(403, {"detail": str(exc)})
            return
        except ValueError as exc:
            self._send_json(409, {"detail": str(exc)})
            return
        except OSError:
            self._send_json(500, {"detail": "Не удалось сохранить состояние задачи"})
            return
        if not updated:
            self._send_json(404, {"detail": "Задача не найдена"})
            return

        if updated["is_personal"]:
            self.server.broker.broadcast(only_user_id=user["id"])
        else:
            self.server.broker.broadcast(event_info=event_info)
        self._send_json(200, updated)

    @_json_on_crash
    def do_DELETE(self) -> None:
        parsed = urlparse(self.path)
        qs = parse_qs(parsed.query)
        user = self._require_user(qs)
        if not user:
            return

        m_dept_del = re.fullmatch(r"/api/departments/(\d+)", parsed.path)
        if m_dept_del:
            if user["role"] not in ("admin", "unit_head"):
                self._send_json(403, {"detail": "Удаление подразделений доступно администратору или руководителю подразделения"})
                return
            ok = self.server.store.delete_department(int(m_dept_del.group(1)))
            if not ok:
                self._send_json(404, {"detail": "Подразделение не найдено"})
                return
            self.server.broker.broadcast()
            self._send_json(200, {"deleted": int(m_dept_del.group(1))})
            return

        m_user_del = re.fullmatch(r"/api/users/(\d+)", parsed.path)
        if m_user_del:
            if user["role"] not in ("admin", "unit_head"):
                self._send_json(403, {"detail": "Удаление пользователей доступно администратору или руководителю подразделения"})
                return
            try:
                ok = self.server.store.delete_user(user, int(m_user_del.group(1)))
            except PermissionError as exc:
                self._send_json(403, {"detail": str(exc)})
                return
            except ValueError as exc:
                self._send_json(400, {"detail": str(exc)})
                return
            if not ok:
                self._send_json(404, {"detail": "Пользователь не найдено"})
                return
            self.server.broker.broadcast()
            self._send_json(200, {"deleted": int(m_user_del.group(1))})
            return

        m_att_del = re.fullmatch(r"/api/attachments/([^/]+)", parsed.path)
        if m_att_del:
            try:
                tid = self.server.store.delete_attachment(user, m_att_del.group(1))
            except PermissionError as exc:
                self._send_json(403, {"detail": str(exc)})
                return
            if not tid:
                self._send_json(404, {"detail": "Вложение не найдено"})
                return
            self.server.broker.broadcast()
            self._send_json(200, {"deleted": m_att_del.group(1), "task_id": tid})
            return

        m = re.fullmatch(r"/api/tasks/([^/]+)", parsed.path)
        if not m:
            self._send_json(404, {"detail": "Маршрут не найден"})
            return

        task_id = m.group(1)
        permanent = qs.get("permanent", ["false"])[0].lower() == "true"
        try:
            outcome = self.server.store.delete_task(user, task_id, permanent=permanent)
        except PermissionError as exc:
            self._send_json(403, {"detail": str(exc)})
            return
        if not outcome:
            self._send_json(404, {"detail": "Задача не найдена"})
            return
        self.server.broker.broadcast()
        self._send_json(200, {outcome: task_id, "status": outcome})


def _is_loopback_host(host: str) -> bool:
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def create_server(
    host: str = "127.0.0.1",
    port: int = 8000,
    db_path: str = DB_FILE,
    legacy_json_path: Optional[str] = LEGACY_DATA_FILE,
    admin_password: Optional[str] = None,
    tls_certfile: str = "",
    tls_keyfile: str = "",
) -> Tuple[TaskHTTPServer, Optional[str], Dict[str, int]]:
    if bool(tls_certfile) != bool(tls_keyfile):
        raise ValueError("Укажите одновременно tls_certfile и tls_keyfile")
    tls_context = None
    if tls_certfile:
        tls_context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls_context.minimum_version = ssl.TLSVersion.TLSv1_2
        tls_context.load_cert_chain(tls_certfile, tls_keyfile)
    elif not _is_loopback_host(host):
        raise ValueError("Для доступа по сети настройте TLS (tls_certfile, tls_keyfile). HTTP разрешён только на 127.0.0.1.")
    store = SQLiteTaskStore(db_path, legacy_json_path=legacy_json_path)
    # Bind before creating the first admin, so a busy port cannot consume the
    # one-time generated password before it can be displayed.
    httpd = TaskHTTPServer((host, port), store, tls_context=tls_context)
    try:
        generated_pwd = store.ensure_bootstrap(admin_password=admin_password)
        migration = store.migrate_legacy_json()
    except Exception:
        httpd.server_close()
        raise
    return httpd, generated_pwd, migration


def run_server() -> None:
    cfg = load_server_config()
    host = str(cfg.get("host", "127.0.0.1"))
    port = int(cfg.get("port", 8000))
    env_pwd = os.environ.get("TASKWIDGET_ADMIN_PASSWORD") or None
    httpd, generated_pwd, migration = create_server(
        host=host,
        port=port,
        db_path=DB_FILE,
        legacy_json_path=LEGACY_DATA_FILE,
        admin_password=env_pwd,
        tls_certfile=os.path.join(BASE_DIR, str(cfg["tls_certfile"])) if cfg["tls_certfile"] else "",
        tls_keyfile=os.path.join(BASE_DIR, str(cfg["tls_keyfile"])) if cfg["tls_keyfile"] else "",
    )
    print("==============================================")
    print("  Сервер «Порядок» запущен (SQLite, офлайн)")
    if httpd.tls_context is not None:
        print(f"  Веб-панель: https://<имя_или_IP_из_сертификата>:{port}")
    else:
        print(f"  Только локально (тест): http://127.0.0.1:{port}")
    print(f"  База БД:    {DB_FILE}")
    print(f"  Настройки:  {CONFIG_FILE}")
    if migration.get("migrated"):
        print(
            f"  Миграция JSON: перенесено {migration['migrated']}, "
            f"привязано {migration['bound']}, требуют привязки {migration['needs_binding']}"
        )
    if generated_pwd:
        print(f"  [ПЕРВЫЙ ЗАПУСК] Логин: admin / одноразовый показ начального пароля: {generated_pwd}", flush=True)
        print("  Смените начальный пароль после входа. Не сохраняйте вывод консоли в общедоступный журнал.")
    print("==============================================")
    # Windows console process groups support Ctrl+Break for a graceful shutdown.
    # This leaves Ctrl+C's normal KeyboardInterrupt behaviour unchanged.
    import signal
    old_break_handler = None
    if sys.platform == "win32" and hasattr(signal, "SIGBREAK"):
        def on_break(_signum, _frame):
            raise KeyboardInterrupt
        old_break_handler = signal.signal(signal.SIGBREAK, on_break)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nСервер остановлен.")
    finally:
        httpd.server_close()
        if old_break_handler is not None:
            signal.signal(signal.SIGBREAK, old_break_handler)


def configure_console_output() -> None:
    """Keep interactive console encoding; write redirected logs as UTF-8.

    A frozen Windows EXE may ignore PYTHONIOENCODING and otherwise inherit
    a legacy ANSI code page for redirected streams. Configure them before
    startup diagnostics (including errors), without changing console input.
    """
    for stream in (sys.stdout, sys.stderr):
        if stream is None:
            continue
        try:
            if stream.isatty():
                stream.reconfigure(errors="backslashreplace")
            else:
                stream.reconfigure(encoding="utf-8", errors="backslashreplace")
        except (AttributeError, OSError, ValueError):
            # Embedded callers may supply a stream without reconfigure().
            pass


if __name__ == "__main__":
    configure_console_output()
    try:
        run_server()
    except Exception:
        print("\n[ОШИБКА ЗАПУСКА СЕРВЕРА]", file=sys.stderr)
        traceback.print_exc()
        if sys.stdin is not None and sys.stdin.isatty():
            try:
                input("\nНажмите Enter, чтобы закрыть окно...")
            except EOFError:
                pass
        sys.exit(1)
