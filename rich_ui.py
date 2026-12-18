"""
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

# Заголовки экранов, где рендерится красивая нативная таблица Telegram (`type: "table"`)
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


# -------------------- ВСПОМОГАТЕЛЬНЫЙ РЕНДЕР HTML И КОМПАКТНЫХ <pre>-ТАБЛИЦ --------------------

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
    """Преобразует не-табличный блок данных в аккуратный rich-параграф (без рамок)."""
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



def _strip_wide_emojis(text: str) -> str:
    """Убирает эмодзи внутри <pre>-таблиц, чтобы колонки не разъезжались на мобильном экране."""
    cleaned = _INVISIBLE_RE.sub("", text)
    out: List[str] = []
    for ch in cleaned:
        cat = unicodedata.category(ch)
        if ord(ch) > 0x2600 and cat in ("So", "Sk"):
            continue
        out.append(ch)
    return " ".join("".join(out).split())


def _truncate(text: str, max_len: int) -> str:
    if len(text) <= max_len:
        return text
    if max_len <= 1:
        return text[:max_len]
    return text[: max_len - 1] + "…"


def _render_compact_pre_table(cells: List[List[Dict[str, Any]]]) -> str:
    """Рендерит компактную выровненную моноширинную таблицу (ширина <= 36 симв. под мобильный Telegram)."""
    if not cells:
        return ""

    plain_rows: List[Tuple[bool, List[Tuple[str, str]]]] = []
    ncols = 0
    for row in cells:
        is_hdr = bool(row and row[0].get("is_header"))
        parsed = [(_strip_wide_emojis(_rt_to_plain(c.get("text", ""))), str(c.get("align", "left"))) for c in row]
        ncols = max(ncols, len(parsed))
        plain_rows.append((is_hdr, parsed))

    if ncols == 0:
        return ""

    # Подбираем разумные лимиты ширины колонок, чтобы таблица помещалась на экран телефона без переносов
    if ncols == 2:
        max_caps = [18, 16]
    elif ncols == 3:
        max_caps = [11, 14, 9]
    else:
        per_c = max(6, 34 // ncols)
        max_caps = [per_c] * ncols

    widths = [1] * ncols
    for _, prow in plain_rows:
        for i in range(min(ncols, len(prow))):
            txt = _truncate(prow[i][0], max_caps[i])
            if len(txt) > widths[i]:
                widths[i] = len(txt)

    out_lines: List[str] = []
    for r_idx, (is_hdr, prow) in enumerate(plain_rows):
        formatted_cols: List[str] = []
        for i in range(ncols):
            txt, align = prow[i] if i < len(prow) else ("", "left")
            txt = _truncate(txt, widths[i])
            if align == "right":
                formatted_cols.append(txt.rjust(widths[i]))
            else:
                formatted_cols.append(txt.ljust(widths[i]))
        out_lines.append("  ".join(formatted_cols).rstrip())
        if is_hdr and r_idx == 0:
            out_lines.append("-" * min(36, sum(widths) + 2 * (ncols - 1)))

    return f"<pre>{html.escape(chr(10).join(out_lines))}</pre>"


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
            # Формат ключ-значение: без лишних маркеров и рамок
            lines.append(f"{parts[0]}: {parts[1]}")
        elif len(parts) == 2:
            lines.append(f"• {parts[0]} — {parts[1]}")
        elif len(parts) == 3:
            # Убираем пустой прочерк в последней колонке
            if parts[2] in ("-", "—", ""):
                lines.append(f"• {parts[0]} — {parts[1]}")
            else:
                lines.append(f"• {parts[0]} — {parts[1]} · {parts[2]}")
        else:
            lines.append("• " + " · ".join(non_empty))

    return "\n".join(lines)


def blocks_to_message(blocks: Sequence[Dict[str, Any]]) -> Tuple[str, Optional[InlineKeyboardMarkup]]:
    """
    Преобразует блоки экрана в:
      1) чистый HTML-текст сообщения (без лишних таблиц; <pre>-таблицы только для избранных экранов);
      2) стандартную клавиатуру `InlineKeyboardMarkup` ПОД сообщением.
    """
    sections: List[str] = []
    kb_rows: List[List[InlineKeyboardButton]] = []

    for blk in blocks:
        btype = blk.get("type")
        if btype == "paragraph":
            txt = _rt_to_html(blk.get("text", "")).strip()
            if txt:
                sections.append(txt)
        elif btype == "table":
            if blk.get("use_table"):
                tbl_html = _render_compact_pre_table(blk.get("cells") or [])
            else:
                tbl_html = _render_table_as_clean_lines(blk)
            if tbl_html:
                sections.append(tbl_html)
        elif btype == "buttons":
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

    text = "\n\n".join(sections).strip() or "🐻 Legacy FNTD"
    markup = InlineKeyboardMarkup(inline_keyboard=kb_rows) if kb_rows else None
    return text[:4096], markup


# Алиас обратной совместимости
blocks_to_fallback = blocks_to_message


# -------------------- ОТПРАВКА И РЕДАКТИРОВАНИЕ ЭКРАНОВ --------------------

async def send_rich_screen(
    target: Union[Message, CallbackQuery],
    blocks: Sequence[Dict[str, Any]],
    *,
    reply_kb: Optional[ReplyKeyboardMarkup] = None,
    force_new: bool = False,
) -> None:
    """
    Отправляет или редактирует экран стандартным HTML-сообщением,
    всегда размещая все inline-кнопки строго ПОД сообщением.
    """
    text, inline_kb = blocks_to_message(blocks)

    if isinstance(target, CallbackQuery) and target.message and not force_new:
        is_media = bool(target.message.photo or target.message.document)
        if is_media:
            await target.message.answer(text, parse_mode="HTML", reply_markup=inline_kb)
            try:
                await target.message.delete()
            except Exception:
                pass
            return

        try:
            await target.message.edit_text(text, parse_mode="HTML", reply_markup=inline_kb)
        except TelegramBadRequest as exc:
            if "message is not modified" not in str(exc).lower():
                await target.message.answer(text, parse_mode="HTML", reply_markup=inline_kb)
        return

    msg_obj = target.message if isinstance(target, CallbackQuery) else target
    if not msg_obj:
        return

    if reply_kb is not None:
        if inline_kb is not None:
            # Активируем нижнее Reply-меню коротким заголовком, а основной экран шлём сразу с inline-кнопками под ним
            await msg_obj.answer("🐻 <b>Legacy Five Nights TD</b>", parse_mode="HTML", reply_markup=reply_kb)
            await msg_obj.answer(text, parse_mode="HTML", reply_markup=inline_kb)
        else:
            await msg_obj.answer(text, parse_mode="HTML", reply_markup=reply_kb)
    else:
        await msg_obj.answer(text, parse_mode="HTML", reply_markup=inline_kb)


async def send_photo_or_rich(
    target: Union[Message, CallbackQuery],
    photo_id: str,
    caption_html: str,
    blocks_fallback: Sequence[Dict[str, Any]],
    inline_kb: Optional[InlineKeyboardMarkup] = None,
) -> None:
    """
    Показывает фото-карточку юнита/подарка с inline-кнопками под ней.
    Если фото ещё не загружено — выводит чистый текстовый экран через `send_rich_screen`.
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
