"""
Патчер интерфейса Legacy FNTD — чинит `rich_ui.py` в 1 клик.

Положи этот файл в папку `LFNTD/` и запусти:
    python patch_lfntd_ui_tables.py

Что делает патчер:
  1. Удаляет лишние/битые копии `rich_ui (1).py`, `rich_ui (2).py`, `rich_ui_py_telegram.py` (если есть).
  2. Записывает чистый, проверенный `rich_ui.py`:
     • Все inline-кнопки всегда располагаются строго ПОД сообщениями (`reply_markup`).
     • Обычные экраны (/start, Профиль, Бой, Карты, Инвентарь, Магазин, Кланы, Трейд, Админка)
       выводятся чистым читаемым HTML-текстом без лишних рамок и таблиц.
     • Справочные экраны (Summon, Энчанты, Топ-10, Season 1 Pass, Playtime Gifts, Daily Streak,
       дропы подарков) рендерятся красивыми нативными таблицами Telegram Bot API 10.3+
       (`type: "table"`) с эмодзи и без обрезки названий.
  3. Проверяет синтаксис (`ast.parse` + `py_compile`), наличие всех обязательных функций
     (`rt_bold`, `close_http_session`, `send_rich_screen`, `send_photo_or_rich` и др.)
     и очищает `__pycache__` перед заливкой на GitHub.
"""

import ast
import py_compile
import shutil
import sys
import traceback
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

CLEAN_RICH_UI_CODE = r'''"""
Модуль интерфейса Legacy FNTD:
  • Все кнопки всегда рендерятся ПОД сообщениями (стандартный InlineKeyboardMarkup в reply_markup).
  • Обычные экраны (Профиль, /start, Бой, Инвентарь, Карты, Магазин, Админка)
    выводятся чистым HTML-текстом без таблиц и рамок.
  • На экранах, где таблица реально нужна (Summon, Энчанты, Топ-10, Season 1 Pass,
    Playtime Gifts, Daily Streak, дропы подарков), используются нативные таблицы
    Telegram Bot API 10.3+ (`sendRichMessage` / `type: "table"`) — с эмодзи и без обрезки текста.
  • Поддержка фото-карточек юнитов и подарков (`send_photo_or_rich`).
"""

from __future__ import annotations

import html
import logging
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

import aiohttp
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    InputMediaPhoto,
    Message,
    ReplyKeyboardMarkup,
)

import config

logger = logging.getLogger("lfntd.ui")
_SESSION: Optional[aiohttp.ClientSession] = None

# Заголовки экранов, где рендерится нативная таблица Telegram (`type: "table"`)
_TABLE_WHITELIST_HEADERS = {
    ("Редкость", "В бусте (x3 шанс)", "Шанс"),
    ("Энчант", "Эффект", "Шанс"),
    ("#", "Игрок", "Результат"),
    ("#", "Клан", "Crowns"),
    ("Ур.", "Free", "Premium"),
    ("#", "Награда", "Статус"),
    ("День", "Награда", "Статус"),
    ("Возможный юнит", "Шанс"),
}


# -------------------- HTTP-СЕССИЯ ДЛЯ BOT API --------------------

async def get_http_session() -> aiohttp.ClientSession:
    """Возвращает переиспользуемую aiohttp-сессию."""
    global _SESSION
    if _SESSION is None or _SESSION.closed:
        _SESSION = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15))
    return _SESSION


async def close_http_session() -> None:
    """Корректно закрывает HTTP-сессию при остановке бота."""
    global _SESSION
    if _SESSION is not None and not _SESSION.closed:
        await _SESSION.close()
    _SESSION = None


# -------------------- КОНСТРУКТОРЫ ТЕКСТА, БЛОКОВ И КНОПОК --------------------

def rt_bold(text: Any) -> Dict[str, str]:
    return {"type": "bold", "text": str(text)}


def rt_italic(text: Any) -> Dict[str, str]:
    return {"type": "italic", "text": str(text)}


def rt_code(text: Any) -> Dict[str, str]:
    return {"type": "code", "text": str(text)}


def blk_paragraph(*parts: Any) -> Dict[str, Any]:
    nodes: List[Any] = []
    for p in parts:
        if p is None or p == "":
            continue
        nodes.append(p if isinstance(p, dict) else str(p))
    return {"type": "paragraph", "text": nodes or [""]}


def blk_table(
    rows: Sequence[Sequence[Any]],
    headers: Optional[Sequence[str]] = None,
    *,
    bordered: bool = True,
    compact: bool = True,
    striped: bool = False,
    as_table: Optional[bool] = None,
) -> Dict[str, Any]:
    """
    Собирает блок данных. По умолчанию рендерится как чистый список без таблицы;
    нативная таблица Telegram включается при `as_table=True` или для экранов из `_TABLE_WHITELIST_HEADERS`.
    """
    hdr_tuple = tuple(str(h) for h in headers) if headers else ()
    use_table = as_table if as_table is not None else (hdr_tuple in _TABLE_WHITELIST_HEADERS)

    cells: List[List[Dict[str, Any]]] = []
    if headers:
        cells.append([
            {"text": rt_bold(h), "align": "left", "valign": "middle", "is_header": True}
            for h in headers
        ])
    for row in rows:
        c_row: List[Dict[str, Any]] = []
        for cell in row:
            if isinstance(cell, tuple) and len(cell) == 2 and cell[1] in ("left", "center", "right"):
                val, align = cell
            else:
                val, align = cell, "left"
            c_row.append({
                "text": val if isinstance(val, dict) else str(val),
                "align": align,
                "valign": "middle",
            })
        cells.append(c_row)

    return {
        "type": "table",
        "is_bordered": bordered,
        "is_compact": compact,
        "is_striped": striped,
        "cells": cells,
        "_use_table": bool(use_table),
    }


def btn_cb(text: str, callback_data: str, style: Optional[str] = None) -> Dict[str, Any]:
    """Кнопка для нижнего InlineKeyboardMarkup (под сообщением)."""
    d: Dict[str, Any] = {"text": str(text), "callback_data": str(callback_data)}
    if style:
        d["style"] = style
    return d


def btn_url(text: str, url: str, style: Optional[str] = None) -> Dict[str, Any]:
    d: Dict[str, Any] = {"text": str(text), "url": str(url)}
    if style:
        d["style"] = style
    return d


def blk_buttons(buttons: Sequence[Dict[str, Any]], align: str = "center") -> Dict[str, Any]:
    return {"type": "buttons", "align": align, "buttons": list(buttons)[:8]}


def make_hp_bar(cur: int, mx: int, width: int = 8) -> str:
    ratio = max(0.0, min(1.0, float(cur) / max(1.0, float(mx))))
    filled = int(round(ratio * width))
    fill_ch = "🟩" if ratio > 0.5 else ("🟨" if ratio > 0.25 else "🟥")
    return (fill_ch * filled) + ("⬛" * (width - filled))


def esc(text: Any) -> str:
    return html.escape(str(text or ""))


# -------------------- РЕНДЕР HTML, НАТИВНЫХ ТАБЛИЦ И НИЖНИХ КНОПОК --------------------

def _rt_to_html(node: Any) -> str:
    if isinstance(node, list):
        return "".join(_rt_to_html(x) for x in node)
    if isinstance(node, dict):
        t = node.get("type", "")
        txt = html.escape(str(node.get("text", "")))
        if t == "bold":
            return f"<b>{txt}</b>"
        if t == "italic":
            return f"<i>{txt}</i>"
        if t == "code":
            return f"<code>{txt}</code>"
        return txt
    return html.escape(str(node))


def _render_table_as_clean_lines(blk: Dict[str, Any]) -> str:
    """Рендерит блок данных как чистый читаемый HTML-список без таблиц и рамок."""
    cells: List[List[Dict[str, Any]]] = blk.get("cells") or []
    if not cells:
        return ""

    has_header = bool(cells and cells[0] and cells[0][0].get("is_header"))
    data_rows = cells[1:] if has_header else cells
    if not data_rows:
        return ""

    lines: List[str] = []
    for row in data_rows:
        parts = [_rt_to_html(c.get("text", "")).strip() for c in row]
        non_empty = [p for p in parts if p]
        if not non_empty:
            continue
        if len(parts) == 2 and not has_header:
            lines.append(f"{parts[0]}: {parts[1]}")
        elif len(parts) == 2:
            lines.append(f"• {parts[0]} — {parts[1]}")
        elif len(parts) == 3:
            if parts[2] in ("-", "—", ""):
                lines.append(f"• {parts[0]} — {parts[1]}")
            else:
                lines.append(f"• {parts[0]} — {parts[1]} · {parts[2]}")
        else:
            lines.append("• " + " · ".join(non_empty))

    return "\n".join(lines)


def _table_to_rich_paragraph(blk: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Преобразует не-табличный блок данных в аккуратный rich-параграф без рамок."""
    cells: List[List[Dict[str, Any]]] = blk.get("cells") or []
    if not cells:
        return None
    has_header = bool(cells and cells[0] and cells[0][0].get("is_header"))
    data_rows = cells[1:] if has_header else cells
    if not data_rows:
        return None

    nodes: List[Any] = []
    for r_idx, row in enumerate(data_rows):
        if r_idx > 0:
            nodes.append("\n")
        vals = [c.get("text", "") for c in row]
        if len(vals) == 2 and not has_header:
            nodes.extend([vals[0], ": ", vals[1]])
        elif len(vals) == 2:
            nodes.extend(["• ", vals[0], " — ", vals[1]])
        else:
            nodes.append("• ")
            first = True
            for i, val in enumerate(vals):
                if isinstance(val, str) and val.strip() in ("", "-", "—"):
                    continue
                if not first:
                    nodes.append(" — " if i == 1 else " · ")
                nodes.append(val)
                first = False
    return {"type": "paragraph", "text": nodes} if nodes else None


def _extract_inline_kb(blocks: Sequence[Dict[str, Any]]) -> Optional[InlineKeyboardMarkup]:
    """Собирает все кнопки из блоков в стандартный InlineKeyboardMarkup ПОД сообщением."""
    kb_rows: List[List[InlineKeyboardButton]] = []
    for blk in blocks:
        if blk.get("type") != "buttons":
            continue
        row_btns: List[InlineKeyboardButton] = []
        for b in blk.get("buttons") or []:
            label = str(b.get("text") or "").strip()
            if not label:
                continue
            if b.get("url"):
                row_btns.append(InlineKeyboardButton(text=label, url=str(b["url"])))
            elif b.get("callback_data"):
                row_btns.append(InlineKeyboardButton(text=label, callback_data=str(b["callback_data"])))
        if row_btns:
            kb_rows.append(row_btns)
    return InlineKeyboardMarkup(inline_keyboard=kb_rows) if kb_rows else None


def blocks_to_rich_and_kb(
    blocks: Sequence[Dict[str, Any]],
) -> Tuple[List[Dict[str, Any]], Optional[InlineKeyboardMarkup], bool]:
    """
    Готовит блоки для `sendRichMessage`:
      • Кнопки убираются из текста и выносятся в `InlineKeyboardMarkup` под сообщением.
      • Таблицы из белого списка остаются нативными `type: "table"`.
      • Остальные таблицы превращаются в чистые `paragraph`-списки без рамок.
    """
    rich_blocks: List[Dict[str, Any]] = []
    has_native_table = False

    for blk in blocks:
        btype = blk.get("type")
        if btype == "paragraph":
            rich_blocks.append(blk)
        elif btype == "table":
            if blk.get("_use_table"):
                has_native_table = True
                rich_blocks.append({
                    "type": "table",
                    "is_bordered": blk.get("is_bordered", True),
                    "is_compact": blk.get("is_compact", True),
                    "is_striped": blk.get("is_striped", False),
                    "cells": blk.get("cells") or [],
                })
            else:
                p_blk = _table_to_rich_paragraph(blk)
                if p_blk:
                    rich_blocks.append(p_blk)

    return rich_blocks, _extract_inline_kb(blocks), has_native_table


def blocks_to_message(blocks: Sequence[Dict[str, Any]]) -> Tuple[str, Optional[InlineKeyboardMarkup]]:
    """Рендерит экран в чистый HTML-текст + InlineKeyboardMarkup под сообщением."""
    sections: List[str] = []
    for blk in blocks:
        btype = blk.get("type")
        if btype == "paragraph":
            txt = _rt_to_html(blk.get("text", "")).strip()
            if txt:
                sections.append(txt)
        elif btype == "table":
            tbl_html = _render_table_as_clean_lines(blk)
            if tbl_html:
                sections.append(tbl_html)

    text = "\n\n".join(sections).strip() or "🐻 Legacy FNTD"
    return text[:4096], _extract_inline_kb(blocks)


# Алиас обратной совместимости
blocks_to_fallback = blocks_to_message


async def _api_post(method: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    url = f"https://api.telegram.org/bot{config.BOT_TOKEN}/{method}"
    session = await get_http_session()
    try:
        async with session.post(url, json=payload) as resp:
            return await resp.json()
    except Exception as exc:
        return {"ok": False, "description": str(exc)}


# -------------------- ОТПРАВКА И РЕДАКТИРОВАНИЕ ЭКРАНОВ --------------------

async def send_rich_screen(
    target: Union[Message, CallbackQuery],
    blocks: Sequence[Dict[str, Any]],
    *,
    reply_kb: Optional[ReplyKeyboardMarkup] = None,
    force_new: bool = False,
) -> None:
    """
    Отправляет или редактирует экран:
      • Если экран содержит таблицу из белого списка и включён `USE_RICH_MESSAGES` —
        отправляет нативную таблицу Telegram (`sendRichMessage`) с inline-кнопками ПОД сообщением.
      • Все остальные экраны отправляет чистым HTML-текстом без таблиц с inline-кнопками ПОД сообщением.
    """
    rich_blocks, inline_kb, has_native_table = blocks_to_rich_and_kb(blocks)
    fb_text, _ = blocks_to_message(blocks)
    use_rich_table = has_native_table and config.USE_RICH_MESSAGES and bool(config.BOT_TOKEN)
    inline_kb_dict = inline_kb.model_dump(exclude_none=True) if inline_kb else None

    if isinstance(target, CallbackQuery) and target.message and not force_new:
        chat_id = target.message.chat.id
        msg_id = target.message.message_id
        is_media = bool(target.message.photo or target.message.document)

        if use_rich_table:
            send_payload: Dict[str, Any] = {"chat_id": chat_id, "rich_message": {"blocks": rich_blocks}}
            if inline_kb_dict:
                send_payload["reply_markup"] = inline_kb_dict

            if not is_media:
                edit_payload: Dict[str, Any] = {
                    "chat_id": chat_id,
                    "message_id": msg_id,
                    "rich_message": {"blocks": rich_blocks},
                }
                if inline_kb_dict:
                    edit_payload["reply_markup"] = inline_kb_dict
                res = await _api_post("editMessageText", edit_payload)
                if res.get("ok"):
                    return
                if "message is not modified" in str(res.get("description") or "").lower():
                    return

            res2 = await _api_post("sendRichMessage", send_payload)
            if res2.get("ok"):
                try:
                    await target.message.delete()
                except Exception:
                    pass
                return
            logger.warning("sendRichMessage fallback: %s", res2.get("description"))

        if is_media:
            await target.message.answer(fb_text, parse_mode="HTML", reply_markup=inline_kb)
            try:
                await target.message.delete()
            except Exception:
                pass
            return

        try:
            await target.message.edit_text(fb_text, parse_mode="HTML", reply_markup=inline_kb)
        except TelegramBadRequest as exc:
            if "message is not modified" not in str(exc).lower():
                await target.message.answer(fb_text, parse_mode="HTML", reply_markup=inline_kb)
                try:
                    await target.message.delete()
                except Exception:
                    pass
        return

    msg_obj = target.message if isinstance(target, CallbackQuery) else target
    if not msg_obj:
        return
    chat_id = msg_obj.chat.id

    if reply_kb is not None and inline_kb is not None:
        await msg_obj.answer("🐻 <b>Legacy Five Nights TD</b>", parse_mode="HTML", reply_markup=reply_kb)
        reply_kb = None

    if use_rich_table:
        payload: Dict[str, Any] = {"chat_id": chat_id, "rich_message": {"blocks": rich_blocks}}
        if inline_kb_dict:
            payload["reply_markup"] = inline_kb_dict
        elif reply_kb is not None:
            payload["reply_markup"] = reply_kb.model_dump(exclude_none=True)
        res = await _api_post("sendRichMessage", payload)
        if res.get("ok"):
            return
        logger.warning("sendRichMessage fallback: %s", res.get("description"))

    await msg_obj.answer(fb_text, parse_mode="HTML", reply_markup=reply_kb if reply_kb is not None else inline_kb)


async def send_photo_or_rich(
    target: Union[Message, CallbackQuery],
    photo_id: str,
    caption_html: str,
    blocks_fallback: Sequence[Dict[str, Any]],
    inline_kb: Optional[InlineKeyboardMarkup] = None,
) -> None:
    """
    Показывает фото-карточку юнита/подарка с inline-кнопками под ней.
    Если фото ещё не загружено — выводит текстовый экран через `send_rich_screen`.
    """
    pid = (photo_id or "").strip()
    if not pid:
        await send_rich_screen(target, blocks_fallback)
        return

    cap = caption_html[:1024]
    if isinstance(target, CallbackQuery) and target.message:
        if target.message.photo:
            try:
                await target.message.edit_media(
                    media=InputMediaPhoto(media=pid, caption=cap, parse_mode="HTML"),
                    reply_markup=inline_kb,
                )
                return
            except TelegramBadRequest as exc:
                if "message is not modified" in str(exc).lower():
                    return
            except Exception:
                pass
        try:
            await target.message.answer_photo(photo=pid, caption=cap, parse_mode="HTML", reply_markup=inline_kb)
            try:
                await target.message.delete()
            except Exception:
                pass
            return
        except Exception:
            await send_rich_screen(target, blocks_fallback)
            return

    msg_obj = target if isinstance(target, Message) else None
    if not msg_obj:
        return
    try:
        await msg_obj.answer_photo(photo=pid, caption=cap, parse_mode="HTML", reply_markup=inline_kb)
    except Exception:
        await send_rich_screen(target, blocks_fallback)
'''

REQUIRED_EXPORTS = (
    "get_http_session",
    "close_http_session",
    "rt_bold",
    "rt_italic",
    "rt_code",
    "blk_paragraph",
    "blk_table",
    "btn_cb",
    "btn_url",
    "blk_buttons",
    "make_hp_bar",
    "esc",
    "blocks_to_message",
    "blocks_to_fallback",
    "send_rich_screen",
    "send_photo_or_rich",
)

GARBAGE_COPIES = (
    "rich_ui (1).py",
    "rich_ui (2).py",
    "rich_ui (3).py",
    "rich_ui_py_telegram.py",
)


def apply_ui_patch() -> None:
    root = Path(__file__).resolve().parent
    print(f"🛠 [LFNTD] Патчу таблицы и кнопки в папке:\n   {root}\n")

    # 1. Удаляем случайные битые дубли, если лежат в папке
    for junk in GARBAGE_COPIES:
        jp = root / junk
        if jp.is_file():
            jp.unlink()
            print(f"   🗑 Удалена лишняя копия: {junk}")

    # 2. Записываем чистый rich_ui.py
    ui_path = root / "rich_ui.py"
    code = CLEAN_RICH_UI_CODE.lstrip("\n")
    ui_path.write_text(code, encoding="utf-8")
    print(f"   ✅ Обновлён: rich_ui.py ({ui_path.stat().st_size / 1024:.1f} КБ)")

    # 3. Проверяем AST, наличие всех экспортируемых функций и компиляцию
    print("\n🔍 Проверяю синтаксис и все экспорты rich_ui.py...")
    tree = ast.parse(code)
    defined_names = {
        n.name for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
    }
    for n in tree.body:
        if isinstance(n, ast.Assign):
            for t in n.targets:
                if isinstance(t, ast.Name):
                    defined_names.add(t.id)

    missing = [name for name in REQUIRED_EXPORTS if name not in defined_names]
    if missing:
        raise RuntimeError(f"В rich_ui.py отсутствуют функции: {', '.join(missing)}")
    py_compile.compile(str(ui_path), doraise=True)
    print(f"   ✅ Все {len(REQUIRED_EXPORTS)} функций на месте (`rt_bold`, `close_http_session`, `send_rich_screen` и др.)!")

    # 4. Проверяем остальные .py файлы проекта, если патчер запущен прямо в LFNTD/
    checked = 0
    for pyf in list(root.glob("*.py")) + list((root / "handlers").glob("*.py")):
        if pyf.name == Path(__file__).name:
            continue
        ast.parse(pyf.read_text(encoding="utf-8"))
        py_compile.compile(str(pyf), doraise=True)
        checked += 1
    print(f"   ✅ Проверено файлов проекта: {checked} (0 синтаксических ошибок)")

    # 5. Чистим __pycache__, чтобы папка сразу была готова для GitHub
    for cache_dir in (root / "__pycache__", root / "handlers" / "__pycache__"):
        if cache_dir.is_dir():
            shutil.rmtree(cache_dir, ignore_errors=True)

    print("\n" + "=" * 54)
    print("🎉 ГОТОВО! `rich_ui.py` исправлен и проверен (0 ошибок).")
    print("👉 Дальше:")
    print("   1) Удали `patch_lfntd_ui_tables.py` из папки LFNTD.")
    print("   2) Залей обновлённый `rich_ui.py` на GitHub (удали там лишние rich_ui (2).py / rich_ui_py_telegram.py, если есть).")
    print("   3) На bothost.ru нажми «Сохранить и пересобрать»!")


def main() -> None:
    exit_code = 0
    try:
        apply_ui_patch()
    except Exception as exc:
        exit_code = 1
        print(f"\n❌ Ошибка патчера: {exc}")
        traceback.print_exc()
    finally:
        try:
            input("\nНажмите Enter, чтобы закрыть окно...")
        except EOFError:
            pass
    if exit_code:
        sys.exit(exit_code)


if __name__ == "__main__":
    main()