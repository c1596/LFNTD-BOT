"""
Модуль интерфейса Legacy FNTD:
  • Нативные таблицы (`type: "table"`) и цветные кнопки (`type: "buttons"`) Bot API 10.3+
  • Автоматический фоллбэк на HTML + InlineKeyboardMarkup
  • Отправка и редактирование фото-карточек юнитов и подарков (`send_photo_card`)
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


async def get_http_session() -> aiohttp.ClientSession:
    global _SESSION
    if _SESSION is None or _SESSION.closed:
        _SESSION = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15))
    return _SESSION


async def close_http_session() -> None:
    global _SESSION
    if _SESSION is not None and not _SESSION.closed:
        await _SESSION.close()
    _SESSION = None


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
    return {"type": "paragraph", "text": nodes or [" "]}


def blk_table(
    rows: Sequence[Sequence[Any]],
    headers: Optional[Sequence[str]] = None,
    *,
    bordered: bool = True,
    compact: bool = True,
    striped: bool = False,
) -> Dict[str, Any]:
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
    }


def btn_cb(text: str, callback_data: str, style: Optional[str] = None) -> Dict[str, Any]:
    d: Dict[str, Any] = {"text": text, "callback_data": callback_data}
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


def blocks_to_fallback(blocks: Sequence[Dict[str, Any]]) -> Tuple[str, Optional[InlineKeyboardMarkup]]:
    lines: List[str] = []
    kb_rows: List[List[InlineKeyboardButton]] = []
    for blk in blocks:
        btype = blk.get("type")
        if btype == "paragraph":
            lines.append(_rt_to_html(blk.get("text", "")))
        elif btype == "table":
            cells = blk.get("cells") or []
            if lines:
                lines.append("──────────")
            for r_idx, row in enumerate(cells):
                parts = [_rt_to_html(c.get("text", "")) for c in row]
                if len(parts) == 2 and not row[0].get("is_header"):
                    lines.append(f"• {parts[0]}: {parts[1]}")
                else:
                    lines.append(" | ".join(parts))
                if r_idx == 0 and row and row[0].get("is_header"):
                    lines.append("----------")
            lines.append("──────────")
        elif btype == "buttons":
            row_btns: List[InlineKeyboardButton] = []
            for b in blk.get("buttons") or []:
                if b.get("url"):
                    row_btns.append(InlineKeyboardButton(text=str(b["text"]), url=str(b["url"])))
                elif b.get("callback_data"):
                    row_btns.append(InlineKeyboardButton(text=str(b["text"]), callback_data=str(b["callback_data"])))
            if row_btns:
                kb_rows.append(row_btns)
    text = "\n".join(lines).strip() or "Legacy FNTD"
    markup = InlineKeyboardMarkup(inline_keyboard=kb_rows) if kb_rows else None
    return text[:4096], markup


async def _api_post(method: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    url = f"https://api.telegram.org/bot{config.BOT_TOKEN}/{method}"
    session = await get_http_session()
    try:
        async with session.post(url, json=payload) as resp:
            return await resp.json()
    except Exception as exc:
        return {"ok": False, "description": str(exc)}


async def send_rich_screen(
    target: Union[Message, CallbackQuery],
    blocks: Sequence[Dict[str, Any]],
    *,
    reply_kb: Optional[ReplyKeyboardMarkup] = None,
    force_new: bool = False,
) -> None:
    """Универсальная отрисовка текстового/табличного экрана (Bot API 10.3+ + HTML-фоллбэк)."""
    blocks_list = list(blocks)
    use_rich = config.USE_RICH_MESSAGES and bool(config.BOT_TOKEN)

    if isinstance(target, CallbackQuery) and target.message and not force_new:
        chat_id = target.message.chat.id
        msg_id = target.message.message_id
        is_media_msg = bool(target.message.photo or target.message.document)

        # Если предыдущее сообщение было с фото — переотправляем чистый экран и удаляем фото
        if is_media_msg:
            if use_rich:
                res = await _api_post("sendRichMessage", {"chat_id": chat_id, "rich_message": {"blocks": blocks_list}})
                if res.get("ok"):
                    try:
                        await target.message.delete()
                    except Exception:
                        pass
                    return
            fb_text, fb_kb = blocks_to_fallback(blocks_list)
            await target.message.answer(fb_text, parse_mode="HTML", reply_markup=fb_kb)
            try:
                await target.message.delete()
            except Exception:
                pass
            return

        if use_rich:
            res = await _api_post(
                "editMessageText",
                {"chat_id": chat_id, "message_id": msg_id, "rich_message": {"blocks": blocks_list}},
            )
            if res.get("ok"):
                return
            desc = str(res.get("description") or "").lower()
            if "message is not modified" in desc:
                return
            res2 = await _api_post("sendRichMessage", {"chat_id": chat_id, "rich_message": {"blocks": blocks_list}})
            if res2.get("ok"):
                try:
                    await target.message.delete()
                except Exception:
                    pass
                return

        fb_text, fb_kb = blocks_to_fallback(blocks_list)
        try:
            await target.message.edit_text(fb_text, parse_mode="HTML", reply_markup=fb_kb)
        except TelegramBadRequest as exc:
            if "message is not modified" not in str(exc).lower():
                await target.message.answer(fb_text, parse_mode="HTML", reply_markup=fb_kb)
        return

    msg_obj = target.message if isinstance(target, CallbackQuery) else target
    if not msg_obj:
        return
    chat_id = msg_obj.chat.id
    if use_rich:
        payload: Dict[str, Any] = {"chat_id": chat_id, "rich_message": {"blocks": blocks_list}}
        if reply_kb is not None:
            payload["reply_markup"] = reply_kb.model_dump(exclude_none=True)
        res = await _api_post("sendRichMessage", payload)
        if res.get("ok"):
            return
        logger.debug("sendRichMessage fallback: %s", res.get("description"))

    fb_text, fb_kb = blocks_to_fallback(blocks_list)
    if reply_kb is not None:
        await msg_obj.answer(fb_text, parse_mode="HTML", reply_markup=reply_kb)
        if fb_kb:
            await msg_obj.answer("Быстрые действия:", reply_markup=fb_kb)
    else:
        await msg_obj.answer(fb_text, parse_mode="HTML", reply_markup=fb_kb)


async def send_photo_or_rich(
    target: Union[Message, CallbackQuery],
    photo_id: str,
    caption_html: str,
    blocks_fallback: Sequence[Dict[str, Any]],
    inline_kb: Optional[InlineKeyboardMarkup] = None,
) -> None:
    """
    Если к юниту/подарку загружено фото в БД (`photo_id`), показывает карточку с фото.
    Если фото ещё нет — рендерит аккуратный Rich-экран без ошибок.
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
