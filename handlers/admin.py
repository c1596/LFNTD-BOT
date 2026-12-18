"""Админ-панель Legacy FNTD v1.0: Фото юнитов/подарков, Admin Abuse, Игроки, Промо, Логи, Загрузка БД."""

from __future__ import annotations

import asyncio
import json
import os
import random
import shutil
import sqlite3
import string
import tempfile
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

from aiogram import Bot, F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, FSInputFile, Message

import config
from data_fntd import GAMEPASSES, MAP_ORDER, PRESENTS, RARITIES, UNITS, fmt_left, fmt_num
from database import db
from engine import (
    get_online_uids,
    get_playing_count,
    get_server_boosts,
    has_gp,
    parse_json_list,
    reset_runtime_caches,
)
from rich_ui import blk_buttons, blk_paragraph, blk_table, btn_cb, rt_bold, rt_italic, send_rich_screen

router = Router()


class AdminFSM(StatesGroup):
    find_user = State()
    custom_cur = State()
    custom_unit = State()
    upload_photo = State()
    new_promo = State()
    new_ulog = State()
    broadcast_all = State()
    upload_db = State()


async def render_admin_home(target: Union[Message, CallbackQuery], uid: int) -> None:
    st = await db.get_global_stats()
    srv = get_server_boosts()
    maint = db.cfg_int("maintenance") == 1
    role = "Владелец" if uid == config.OWNER_ID else "Админ"

    await send_rich_screen(target, [
        blk_paragraph(rt_bold(f"⚙️ Админка Legacy FNTD {config.BOT_VERSION} ({role})")),
        blk_table([
            [rt_bold("Онлайн / Визиты"), f"{get_playing_count()} (10м) | {db.cfg_int('visits'):,}"],
            [rt_bold("Игроки / Юниты / NM"), f"{st['users']} | {st['units']:,} | 🖤 {st['nightmares']}"],
            [rt_bold("Кланы / Загружено фото"), f"{st['clans']} | 🖼 {st['photos']}/{len(UNITS) + len(PRESENTS)}"],
            [rt_bold("Бусты сервера"), f"🍀x{srv['luck']:g} | 🪙x{srv['tokens']:g} | 👻x{srv['souls']:g} | 📘x{srv['xp']:g}"],
            [rt_bold("Техработы"), "🔴 ВКЛ" if maint else "🟢 ВЫКЛ"],
        ]),
        blk_buttons([
            btn_cb("🖼 Фото карточек", "adm:ph:u:0", style="success"),
            btn_cb("⚡ Admin Abuse", "adm:abuse", style="danger"),
        ]),
        blk_buttons([
            btn_cb("👥 Игроки", "adm:users:0", style="primary"),
            btn_cb("🔍 Поиск игрока", "adm:ufind"),
            btn_cb("📊 Логи", "adm:plogs:all"),
        ]),
        blk_buttons([
            btn_cb("🎟 Промокоды", "adm:promos"),
            btn_cb("⚙️ Система / БД", "adm:sys", style="primary"),
        ]),
    ])


# -------------------- 🖼 ЗАГРУЗКА ФОТО ДЛЯ 26 ЮНИТОВ И 11 ПОДАРКОВ --------------------

async def render_adm_photos(target: Union[Message, CallbackQuery], kind: str = "u", page: int = 0) -> None:
    is_p = kind == "p"
    keys = list(PRESENTS.keys()) if is_p else list(UNITS.keys())
    per = 7
    tp = max(1, (len(keys) + per - 1) // per)
    page = max(0, min(page, tp - 1))
    chunk = keys[page * per : (page + 1) * per]

    t_rows, btn_rows, buf = [], [], []
    for k in chunk:
        full_k = f"present:{k}" if is_p else f"unit:{k}"
        has_ph = bool(db.get_photo_id(full_k))
        nm = PRESENTS[k]["name"] if is_p else UNITS[k]["name"]
        t_rows.append([rt_bold(nm), "🖼 Есть" if has_ph else "⬜ Нет"])
        buf.append(btn_cb(f"{'🖼' if has_ph else '➕'}{nm[:11]}", f"adm:phset:{kind}:{k}:{page}", style="success" if has_ph else "primary"))
        if len(buf) == 2:
            btn_rows.append(blk_buttons(buf)); buf = []
    if buf:
        btn_rows.append(blk_buttons(buf))

    nav = []
    if page > 0: nav.append(btn_cb("⬅️", f"adm:ph:{kind}:{page - 1}"))
    nav.append(btn_cb(f"{page + 1}/{tp}", "noop"))
    if page < tp - 1: nav.append(btn_cb("➡️", f"adm:ph:{kind}:{page + 1}"))

    await send_rich_screen(target, [
        blk_paragraph(rt_bold("🖼 Фото карточек (" + ("11 Подарков" if is_p else "26 Юнитов") + ")")),
        blk_paragraph(rt_italic("Нажмите на нужного юнита или подарок и отправьте картинку прямо в чат.")),
        blk_buttons([
            btn_cb("🐻 Юниты (26)", "adm:ph:u:0", style="primary" if not is_p else None),
            btn_cb("🎁 Подарки (11)", "adm:ph:p:0", style="danger" if is_p else None),
        ]),
        blk_table(t_rows, headers=["Название", "Фото"]),
        *btn_rows,
        blk_buttons(nav),
        blk_buttons([btn_cb("🔙 В Админку", "adm:home")]),
    ])


# -------------------- ⚡ ADMIN ABUSE --------------------

async def render_adm_abuse(target: Union[Message, CallbackQuery]) -> None:
    srv = get_server_boosts()
    dur = max(5, db.cfg_int("abuse_dur_min"))
    onl = get_playing_count()
    await send_rich_screen(target, [
        blk_paragraph(rt_bold(f"⚡ Admin Abuse (Онлайн: {onl} | {dur}м)")),
        blk_table([
            [rt_bold("Luck / XP"), f"🍀x{srv['luck']:g} ({fmt_left(srv['luck_left'])}) | 📘x{srv['xp']:g} ({fmt_left(srv['xp_left'])})"],
            [rt_bold("Tokens / Souls"), f"🪙x{srv['tokens']:g} ({fmt_left(srv['tokens_left'])}) | 👻x{srv['souls']:g} ({fmt_left(srv['souls_left'])})"],
        ]),
        blk_buttons([btn_cb(f"{'• ' if dur == m else ''}{m}м", f"adm:adur:{m}", style="primary" if dur == m else None) for m in (15, 30, 60, 180)]),
        blk_buttons([
            btn_cb("🍀 Luck x2", "adm:sb:luck:2", style="success"),
            btn_cb("🍀 Luck x5", "adm:sb:luck:5", style="danger"),
            btn_cb("🪙 Tokens x2", "adm:sb:tokens:2", style="primary"),
        ]),
        blk_buttons([
            btn_cb("👻 Souls x2", "adm:sb:souls:2", style="primary"),
            btn_cb("📘 XP x2", "adm:sb:xp:2", style="success"),
            btn_cb("🔥 КОМБО ВСЁ", "adm:sb:all:2", style="danger"),
        ]),
        blk_buttons([
            btn_cb("🌧 +500🪙 онл.", "adm:drop:tokens:500", style="success"),
            btn_cb("🌧 +5👻 онл.", "adm:drop:souls:5", style="primary"),
            btn_cb("🌧 +1 Ex1 онл.", "adm:drop:ex1:1", style="danger"),
        ]),
        blk_buttons([
            btn_cb("🎲 Ротация баннера", "adm:rotban", style="primary"),
            btn_cb("🎟 Флеш-код", "adm:flash", style="danger"),
            btn_cb("⏹ Сброс бустов", "adm:sb:clear:0"),
        ]),
        blk_buttons([btn_cb("🔙 В Админку", "adm:home")]),
    ])


# -------------------- 👥 ИГРОКИ, ЛОГИ, ПРОМО И СИСТЕМА --------------------

async def render_adm_users(target: Union[Message, CallbackQuery], page: int = 0) -> None:
    per = 7
    rows_db, tot = await db.list_users_page(page, per)
    tp = max(1, (tot + per - 1) // per)
    page = max(0, min(page, tp - 1))
    t_rows, btn_rows, buf = [], [], []
    for u in rows_db:
        uid = int(u["user_id"])
        nm = str(u.get("full_name") or uid)[:14]
        fl = "🚫" if u["is_banned"] else ("⚙️" if u["is_admin"] else "")
        t_rows.append([rt_bold(f"{fl}{nm}"), f"🏆{int(u['wins'])}", f"🪙{fmt_num(u['tokens'])} / 👻{int(u['souls'])}"])
        buf.append(btn_cb(f"{fl}{nm[:10]}", f"adm:u:{uid}"))
        if len(buf) == 3:
            btn_rows.append(blk_buttons(buf)); buf = []
    if buf: btn_rows.append(blk_buttons(buf))
    nav = []
    if page > 0: nav.append(btn_cb("⬅️", f"adm:users:{page - 1}"))
    nav.append(btn_cb(f"{page + 1}/{tp} ({tot})", "noop"))
    if page < tp - 1: nav.append(btn_cb("➡️", f"adm:users:{page + 1}"))
    await send_rich_screen(target, [
        blk_paragraph(rt_bold(f"👥 Игроки ({tot})")),
        blk_table(t_rows, headers=["Игрок", "Победы", "Баланс"]),
        *btn_rows, blk_buttons(nav),
        blk_buttons([btn_cb("🔍 Поиск", "adm:ufind", style="primary"), btn_cb("🔙 В Админку", "adm:home")]),
    ])


async def render_adm_user_card(target: Union[Message, CallbackQuery], tuid: int, viewer_uid: int) -> None:
    u = await db.get_user(tuid)
    if not u:
        await send_rich_screen(target, [blk_paragraph("Игрок не найден."), blk_buttons([btn_cb("Назад", "adm:home")])]); return
    units = await db.get_units(tuid)
    gps = parse_json_list(u.get("gamepasses_json"))
    blocks = [
        blk_paragraph(rt_bold(f"👤 {u['full_name']} (@{u.get('username') or '-'}) | ID {tuid}")),
        blk_table([
            [rt_bold("Баланс"), f"🪙 {int(u['tokens']):,} | 👻 {int(u['souls']):,}"],
            [rt_bold("Прогресс"), f"🏆 {int(u['wins'])} побед | End1 W{int(u['endless1_best'])} | End2 W{int(u['endless2_best'])}"],
            [rt_bold("Юниты / GP"), f"{len(units)} шт. | {len(gps)}/{len(GAMEPASSES)} GP | Pity {int(u['pity_secret'])}"],
            [rt_bold("Статус"), f"{'Админ' if u['is_admin'] else 'Игрок'} | {'Бан' if u['is_banned'] else 'Активен'}"],
        ]),
        blk_buttons([
            btn_cb("+5K🪙", f"adm:ug:{tuid}:tokens:5000", style="success"),
            btn_cb("+50👻", f"adm:ug:{tuid}:souls:50", style="primary"),
            btn_cb("✏️ Своя сумма", f"adm:ucur:{tuid}"),
        ]),
        blk_buttons([
            btn_cb("🖤 Puppeteer", f"adm:uunit:{tuid}:marionettes_puppeteer", style="danger"),
            btn_cb("🖤 Shadow Bonnie", f"adm:uunit:{tuid}:shadow_bonnie", style="danger"),
            btn_cb("✏️ Любой юнит", f"adm:uunit_fsm:{tuid}", style="primary"),
        ]),
        blk_buttons([
            btn_cb("+5 Ex1 🎁", f"adm:upres:{tuid}:exclusive_present_1:5", style="primary"),
            btn_cb("+3 Clan S1 🎁", f"adm:upres:{tuid}:clan_s1_present:3", style="primary"),
            btn_cb("🗺 Все 12 карт", f"adm:umaps:{tuid}", style="success"),
        ]),
        blk_buttons([
            btn_cb("🎫 Все 5 GP", f"adm:ugpall:{tuid}", style="danger"),
            btn_cb("📊 Логи игрока", f"adm:plogu:{tuid}"),
        ]),
    ]
    ctrl = [btn_cb("Разбан" if u["is_banned"] else "🚫 Бан", f"adm:uban:{tuid}", style="danger")]
    if viewer_uid == config.OWNER_ID and tuid != config.OWNER_ID:
        ctrl.append(btn_cb("Снять адм." if u["is_admin"] else "Дать адм.", f"adm:uadm:{tuid}", style="primary"))
    ctrl.append(btn_cb("К списку", "adm:users:0"))
    blocks.append(blk_buttons(ctrl))
    await send_rich_screen(target, blocks)


async def render_adm_system(target: Union[Message, CallbackQuery], uid: int) -> None:
    maint = db.cfg_int("maintenance") == 1
    logs = await db.get_admin_logs(8)
    l_rows = [[datetime.fromtimestamp(int(l["created_at"])).strftime("%d.%m %H:%M"), str(l["action"])[:42]] for l in logs] or [["-", "Пусто"]]
    btns = [
        blk_buttons([
            btn_cb("Выкл техработы" if maint else "Вкл техработы", "adm:maint", style="success" if maint else "danger"),
            btn_cb("📢 Рассылка всем", "adm:bcall", style="primary"),
        ]),
        blk_buttons([btn_cb("📰 + Апдейт-лог", "adm:ulog_new", style="primary")]),
    ]
    if uid == config.OWNER_ID:
        btns.append(blk_buttons([
            btn_cb("💾 Скачать БД", "adm:backup", style="success"),
            btn_cb("📤 Загрузить БД", "adm:upload_db", style="primary"),
        ]))
        btns.append(blk_buttons([btn_cb("🗑 Сбросить БД (бета)", "adm:wipe_ask", style="danger")]))
    btns.append(blk_buttons([btn_cb("🔙 В Админку", "adm:home")]))
    await send_rich_screen(target, [blk_paragraph(rt_bold("⚙️ Система и БД")), blk_table(l_rows, headers=["Время", "Лог"]), *btns])


# -------------------- ОБРАБОТЧИКИ --------------------

@router.message(F.text == "⚙️ Админка")
@router.message(Command("admin"))
async def msg_admin(m: Message, state: FSMContext) -> None:
    if not await db.is_admin(m.from_user.id): return
    await state.clear()
    await render_admin_home(m, m.from_user.id)


@router.callback_query(F.data == "adm:home")
async def cb_adm_home(cb: CallbackQuery) -> None:
    if not await db.is_admin(cb.from_user.id): return
    await render_admin_home(cb, cb.from_user.id); await cb.answer()


@router.callback_query(F.data.startswith("adm:ph:"))
async def cb_adm_ph(cb: CallbackQuery) -> None:
    if not await db.is_admin(cb.from_user.id): return
    _, _, kind, p_s = cb.data.split(":")
    await render_adm_photos(cb, kind, int(p_s)); await cb.answer()


@router.callback_query(F.data.startswith("adm:phset:"))
async def cb_adm_phset(cb: CallbackQuery, state: FSMContext) -> None:
    if not await db.is_admin(cb.from_user.id): return
    _, _, kind, key, p_s = cb.data.split(":")
    full_k = f"present:{key}" if kind == "p" else f"unit:{key}"
    nm = PRESENTS[key]["name"] if kind == "p" else UNITS[key]["name"]
    await state.set_state(AdminFSM.upload_photo)
    await state.update_data(full_k=full_k, kind=kind, page=int(p_s), nm=nm)
    await cb.message.answer(
        f"🖼 Отправьте <b>фото</b> для <b>{nm}</b> (как картинку, не файлом).\n"
        f"Чтобы удалить фото — напишите <code>clear</code>, для отмены — <code>/cancel</code>.",
        parse_mode="HTML",
    )
    await cb.answer()


@router.message(AdminFSM.upload_photo)
async def fsm_adm_ph(m: Message, state: FSMContext) -> None:
    if not await db.is_admin(m.from_user.id): await state.clear(); return
    data = await state.get_data()
    full_k, kind, page, nm = str(data["full_k"]), str(data["kind"]), int(data["page"]), str(data["nm"])
    if m.text and m.text.strip().lower() in ("/cancel", "отмена"):
        await state.clear(); await m.answer("Отменено."); return
    if m.text and m.text.strip().lower() == "clear":
        await state.clear()
        await db.set_photo_id(full_k, "")
        await m.answer(f"Фото для {nm} удалено.")
        await render_adm_photos(m, kind, page)
        return
    if not m.photo:
        await m.answer("Пришлите именно фото-картинку (или /cancel)."); return
    await state.clear()
    fid = m.photo[-1].file_id
    await db.set_photo_id(full_k, fid)
    await db.log_admin(m.from_user.id, f"Загрузил фото для {full_k}")
    await m.answer(f"✅ Фото для <b>{nm}</b> сохранено!", parse_mode="HTML")
    await render_adm_photos(m, kind, page)


@router.callback_query(F.data == "adm:abuse")
async def cb_adm_abuse(cb: CallbackQuery) -> None:
    if not await db.is_admin(cb.from_user.id): return
    await render_adm_abuse(cb); await cb.answer()


@router.callback_query(F.data.startswith("adm:adur:"))
async def cb_adm_adur(cb: CallbackQuery) -> None:
    if not await db.is_admin(cb.from_user.id): return
    await db.set_setting("abuse_dur_min", cb.data.split(":")[2])
    await render_adm_abuse(cb); await cb.answer()


@router.callback_query(F.data.startswith("adm:sb:"))
async def cb_adm_sb(cb: CallbackQuery) -> None:
    if not await db.is_admin(cb.from_user.id): return
    _, _, kind, val = cb.data.split(":")
    dur = max(5, db.cfg_int("abuse_dur_min"))
    until = int(time.time()) + dur * 60
    if kind == "clear":
        for k in ("srv_luck_until", "srv_tokens_until", "srv_souls_until", "srv_xp_until"):
            await db.set_setting(k, 0)
    elif kind == "all":
        for k in ("luck", "tokens", "souls", "xp"):
            await db.set_setting(f"srv_{k}_mult", val); await db.set_setting(f"srv_{k}_until", until)
    else:
        await db.set_setting(f"srv_{kind}_mult", val); await db.set_setting(f"srv_{kind}_until", until)
    await db.log_admin(cb.from_user.id, f"Бусты: {kind} x{val} ({dur}м)")
    await cb.answer("Бусты обновлены!"); await render_adm_abuse(cb)


@router.callback_query(F.data.startswith("adm:drop:"))
async def cb_adm_drop(cb: CallbackQuery, bot: Bot) -> None:
    if not await db.is_admin(cb.from_user.id): return
    _, _, kind, val_s = cb.data.split(":")
    val = int(val_s)
    uids = get_online_uids()
    if cb.from_user.id not in uids: uids.append(cb.from_user.id)
    for puid in uids:
        if kind == "tokens":
            await db.add_currency(puid, tokens=val); txt = f"+{val:,} Tokens"
        elif kind == "souls":
            await db.add_currency(puid, souls=val); txt = f"+{val} Souls"
        else:
            await db.add_present(puid, "exclusive_present_1", val); txt = f"+{val}x Exclusive Present 1"
        try:
            await bot.send_message(puid, f"⚡🌧 <b>Раздача онлайну:</b> {txt}", parse_mode="HTML")
        except Exception:
            pass
    await db.log_admin(cb.from_user.id, f"Раздача ({len(uids)}): {kind} x{val}")
    await cb.answer(f"Выдано {len(uids)} игрокам!", show_alert=True)
    await render_adm_abuse(cb)


@router.callback_query(F.data == "adm:rotban")
async def cb_adm_rotban(cb: CallbackQuery) -> None:
    if not await db.is_admin(cb.from_user.id): return
    await db.get_or_rotate_banner(force=True)
    await cb.answer("🎲 Summon-баннер обновлён!", show_alert=True)
    await render_adm_abuse(cb)


@router.callback_query(F.data == "adm:flash")
async def cb_adm_flash(cb: CallbackQuery, bot: Bot) -> None:
    if not await db.is_admin(cb.from_user.id): return
    code = "FNTD" + "".join(random.choices(string.ascii_uppercase + string.digits, k=4))
    await db.create_promo(code, "combo", 300, "souls:5", 10)
    for puid in get_online_uids():
        try:
            await bot.send_message(puid, f"⚡🎟 <b>Флеш-код (10 исп.):</b> <code>/promo {code}</code> (+300 Tokens, +5 Souls)!", parse_mode="HTML")
        except Exception:
            pass
    await cb.answer(f"Создан код: {code}", show_alert=True)
    await render_adm_abuse(cb)


@router.callback_query(F.data.startswith("adm:users:"))
async def cb_adm_users(cb: CallbackQuery) -> None:
    if not await db.is_admin(cb.from_user.id): return
    await render_adm_users(cb, int(cb.data.split(":")[2])); await cb.answer()


@router.callback_query(F.data == "adm:ufind")
async def cb_adm_ufind(cb: CallbackQuery, state: FSMContext) -> None:
    if not await db.is_admin(cb.from_user.id): return
    await state.set_state(AdminFSM.find_user)
    await cb.message.answer("Введите user_id, @username или имя игрока:"); await cb.answer()


@router.message(AdminFSM.find_user)
async def fsm_adm_ufind(m: Message, state: FSMContext) -> None:
    if not await db.is_admin(m.from_user.id): return
    await state.clear()
    u = await db.find_user(m.text or "")
    if not u: await m.answer("Игрок не найден."); return
    await render_adm_user_card(m, int(u["user_id"]), m.from_user.id)


@router.callback_query(F.data.startswith("adm:u:"))
async def cb_adm_u(cb: CallbackQuery) -> None:
    if not await db.is_admin(cb.from_user.id): return
    await render_adm_user_card(cb, int(cb.data.split(":")[2]), cb.from_user.id); await cb.answer()


@router.callback_query(F.data.startswith("adm:ug:"))
async def cb_adm_ug(cb: CallbackQuery) -> None:
    if not await db.is_admin(cb.from_user.id): return
    _, _, uid_s, cur, val_s = cb.data.split(":")
    tuid, val = int(uid_s), int(val_s)
    if cur == "tokens": await db.add_currency(tuid, tokens=val)
    else: await db.add_currency(tuid, souls=val)
    await cb.answer("Выдано"); await render_adm_user_card(cb, tuid, cb.from_user.id)


@router.callback_query(F.data.startswith("adm:ucur:"))
async def cb_adm_ucur(cb: CallbackQuery, state: FSMContext) -> None:
    if not await db.is_admin(cb.from_user.id): return
    tuid = int(cb.data.split(":")[2])
    await state.set_state(AdminFSM.custom_cur); await state.update_data(tuid=tuid)
    await cb.message.answer("Введите: <code>tokens 10000</code> или <code>souls 100</code>:", parse_mode="HTML"); await cb.answer()


@router.message(AdminFSM.custom_cur)
async def fsm_adm_ucur(m: Message, state: FSMContext) -> None:
    if not await db.is_admin(m.from_user.id): return
    tuid = int((await state.get_data()).get("tuid", 0)); await state.clear()
    parts = (m.text or "").split()
    try:
        cur, val = parts[0].lower(), int(parts[1])
    except Exception:
        await m.answer("Формат: <code>souls 50</code>", parse_mode="HTML"); return
    if cur == "tokens": await db.add_currency(tuid, tokens=val)
    else: await db.add_currency(tuid, souls=val)
    await render_adm_user_card(m, tuid, m.from_user.id)


@router.callback_query(F.data.startswith("adm:uunit:"))
async def cb_adm_uunit(cb: CallbackQuery) -> None:
    if not await db.is_admin(cb.from_user.id): return
    _, _, uid_s, uk = cb.data.split(":")
    tuid = int(uid_s)
    _, sn = await db.add_unit(tuid, uk, is_shiny=0)
    await cb.answer(f"Выдан {UNITS[uk]['name']}{' #' + str(sn) if sn else ''}", show_alert=True)
    await render_adm_user_card(cb, tuid, cb.from_user.id)


@router.callback_query(F.data.startswith("adm:uunit_fsm:"))
async def cb_adm_uunit_fsm(cb: CallbackQuery, state: FSMContext) -> None:
    if not await db.is_admin(cb.from_user.id): return
    tuid = int(cb.data.split(":")[2])
    await state.set_state(AdminFSM.custom_unit); await state.update_data(tuid=tuid)
    await cb.message.answer("Введите: <code>unit_id [shiny 0/1]</code>\nПример: <code>puppet 1</code> или <code>blighted_endo_freddy 0</code>", parse_mode="HTML")
    await cb.answer()


@router.message(AdminFSM.custom_unit)
async def fsm_adm_uunit(m: Message, state: FSMContext) -> None:
    if not await db.is_admin(m.from_user.id): return
    tuid = int((await state.get_data()).get("tuid", 0)); await state.clear()
    parts = (m.text or "").split()
    uk = parts[0].strip() if parts else ""
    sh = 1 if (len(parts) > 1 and parts[1] == "1") else 0
    if uk not in UNITS:
        await m.answer("Неверный unit_id."); return
    _, sn = await db.add_unit(tuid, uk, is_shiny=sh)
    await m.answer(f"Выдан {UNITS[uk]['name']}{' ✨' if sh else ''}{' #' + str(sn) if sn else ''}.")
    await render_adm_user_card(m, tuid, m.from_user.id)


@router.callback_query(F.data.startswith("adm:upres:"))
async def cb_adm_upres(cb: CallbackQuery) -> None:
    if not await db.is_admin(cb.from_user.id): return
    _, _, uid_s, pk, q_s = cb.data.split(":")
    await db.add_present(int(uid_s), pk, int(q_s))
    await cb.answer(f"Выдано +{q_s}x {PRESENTS[pk]['name']}", show_alert=True)
    await render_adm_user_card(cb, int(uid_s), cb.from_user.id)


@router.callback_query(F.data.startswith("adm:umaps:"))
async def cb_adm_umaps(cb: CallbackQuery) -> None:
    if not await db.is_admin(cb.from_user.id): return
    tuid = int(cb.data.split(":")[2])
    await db.update_user(tuid, unlocked_maps_json=json.dumps(MAP_ORDER))
    await cb.answer("Открыты все 12 карт (1.1-2.6)!", show_alert=True)
    await render_adm_user_card(cb, tuid, cb.from_user.id)


@router.callback_query(F.data.startswith("adm:ugpall:"))
async def cb_adm_ugpall(cb: CallbackQuery) -> None:
    if not await db.is_admin(cb.from_user.id): return
    tuid = int(cb.data.split(":")[2])
    await db.update_user(tuid, gamepasses_json=json.dumps(sorted(GAMEPASSES.keys())))
    await cb.answer("Выданы все 5 геймпассов!", show_alert=True)
    await render_adm_user_card(cb, tuid, cb.from_user.id)


@router.callback_query(F.data.startswith("adm:uban:"))
async def cb_adm_uban(cb: CallbackQuery) -> None:
    if not await db.is_admin(cb.from_user.id): return
    tuid = int(cb.data.split(":")[2])
    if tuid == config.OWNER_ID: await cb.answer("Нельзя забанить владельца.", show_alert=True); return
    u = await db.get_user(tuid)
    if u: await db.update_user(tuid, is_banned=0 if u["is_banned"] else 1)
    await render_adm_user_card(cb, tuid, cb.from_user.id); await cb.answer("Обновлено")


@router.callback_query(F.data.startswith("adm:uadm:"))
async def cb_adm_uadm(cb: CallbackQuery) -> None:
    if cb.from_user.id != config.OWNER_ID: await cb.answer("Только владелец.", show_alert=True); return
    tuid = int(cb.data.split(":")[2])
    u = await db.get_user(tuid)
    if u: await db.update_user(tuid, is_admin=0 if u["is_admin"] else 1)
    await render_adm_user_card(cb, tuid, cb.from_user.id); await cb.answer("Обновлено")


@router.callback_query(F.data.startswith("adm:plogs:"))
async def cb_adm_plogs(cb: CallbackQuery) -> None:
    if not await db.is_admin(cb.from_user.id): return
    rows = await db.get_player_logs(limit=15)
    t_rows = [[datetime.fromtimestamp(int(r["created_at"])).strftime("%d.%m %H:%M"), str(r.get("full_name") or r["user_id"])[:12], str(r["details"])[:42]] for r in rows] or [["-", "-", "Пусто"]]
    await send_rich_screen(cb, [blk_paragraph(rt_bold("📊 Логи игроков")), blk_table(t_rows, headers=["Время", "Игрок", "Событие"]), blk_buttons([btn_cb("Назад", "adm:home")])])
    await cb.answer()


@router.callback_query(F.data.startswith("adm:plogu:"))
async def cb_adm_plogu(cb: CallbackQuery) -> None:
    if not await db.is_admin(cb.from_user.id): return
    tuid = int(cb.data.split(":")[2])
    rows = await db.get_player_logs(uid=tuid, limit=15)
    t_rows = [[datetime.fromtimestamp(int(r["created_at"])).strftime("%d.%m %H:%M"), str(r["event_type"]), str(r["details"])[:42]] for r in rows] or [["-", "-", "Пусто"]]
    await send_rich_screen(cb, [blk_paragraph(rt_bold(f"📊 Логи игрока {tuid}")), blk_table(t_rows, headers=["Время", "Тип", "Событие"]), blk_buttons([btn_cb("Назад", f"adm:u:{tuid}")])])
    await cb.answer()


@router.callback_query(F.data == "adm:promos")
async def cb_adm_promos(cb: CallbackQuery) -> None:
    if not await db.is_admin(cb.from_user.id): return
    promos = await db.list_promos()
    t_rows = [[rt_bold(f"{'🟢' if p['active'] else '🔴'} {p['code']}"), f"{p['rew_val']} {p['rew_kind']}", f"{p['used_count']}/{p['max_uses'] or '∞'}"] for p in promos[:10]] or [["Пусто", "-", "-"]]
    btns = [blk_buttons([btn_cb(f"{'Выкл' if p['active'] else 'Вкл'} {p['code']}", f"adm:ptgl:{p['code']}"), btn_cb(f"Удалить {p['code']}", f"adm:pdel:{p['code']}", style="danger")]) for p in promos[:5]]
    await send_rich_screen(cb, [blk_paragraph(rt_bold("🎟 Промокоды")), blk_table(t_rows, headers=["Код", "Награда", "Исп."]), *btns, blk_buttons([btn_cb("➕ Создать", "adm:pnew", style="success"), btn_cb("Назад", "adm:home")])])
    await cb.answer()


@router.callback_query(F.data.startswith("adm:ptgl:"))
async def cb_adm_ptgl(cb: CallbackQuery) -> None:
    if not await db.is_admin(cb.from_user.id): return
    await db.toggle_promo(cb.data.split(":")[2]); await cb_adm_promos(cb)


@router.callback_query(F.data.startswith("adm:pdel:"))
async def cb_adm_pdel(cb: CallbackQuery) -> None:
    if not await db.is_admin(cb.from_user.id): return
    await db.delete_promo(cb.data.split(":")[2]); await cb_adm_promos(cb)


@router.callback_query(F.data == "adm:pnew")
async def cb_adm_pnew(cb: CallbackQuery, state: FSMContext) -> None:
    if not await db.is_admin(cb.from_user.id): return
    await state.set_state(AdminFSM.new_promo)
    await cb.message.answer("Введите: <code>КОД ВАЛЮТА СУММА ЛИМИТ</code> (валюта: <code>tokens</code> или <code>souls</code>):", parse_mode="HTML"); await cb.answer()


@router.message(AdminFSM.new_promo)
async def fsm_adm_pnew(m: Message, state: FSMContext) -> None:
    if not await db.is_admin(m.from_user.id): return
    await state.clear()
    parts = (m.text or "").split()
    try:
        code, kind, val = parts[0].upper(), ("souls" if parts[1].lower() == "souls" else "tokens"), int(parts[2])
        lim = int(parts[3]) if len(parts) > 3 else 0
    except Exception:
        await m.answer("Формат: <code>FNTD100 tokens 500 0</code>", parse_mode="HTML"); return
    await db.create_promo(code, kind, val, "", lim)
    await m.answer(f"Создан код {code}."); await render_admin_home(m, m.from_user.id)


@router.callback_query(F.data == "adm:sys")
async def cb_adm_sys(cb: CallbackQuery) -> None:
    if not await db.is_admin(cb.from_user.id): return
    await render_adm_system(cb, cb.from_user.id); await cb.answer()


@router.callback_query(F.data == "adm:maint")
async def cb_adm_maint(cb: CallbackQuery) -> None:
    if not await db.is_admin(cb.from_user.id): return
    nxt = 0 if db.cfg_int("maintenance") == 1 else 1
    await db.set_setting("maintenance", nxt)
    await cb.answer("Техработы ВКЛ" if nxt else "Техработы ВЫКЛ", show_alert=True)
    await render_adm_system(cb, cb.from_user.id)


@router.callback_query(F.data == "adm:ulog_new")
async def cb_adm_ulog_new(cb: CallbackQuery, state: FSMContext) -> None:
    if not await db.is_admin(cb.from_user.id): return
    await state.set_state(AdminFSM.new_ulog)
    await cb.message.answer("Формат: <code>v1.1 | Заголовок | Текст изменений</code>", parse_mode="HTML"); await cb.answer()


@router.message(AdminFSM.new_ulog)
async def fsm_adm_ulog_new(m: Message, state: FSMContext) -> None:
    if not await db.is_admin(m.from_user.id): return
    await state.clear()
    parts = [x.strip() for x in (m.text or "").split("|", 2)]
    if len(parts) < 3: await m.answer("Нужно 3 поля через `|`."); return
    await db.add_update_log(parts[0], parts[1], parts[2])
    await m.answer(f"Добавлено в /updatelog: {parts[0]}"); await render_adm_system(m, m.from_user.id)


def _backup_sync(src: str, dst: str) -> None:
    s, d = sqlite3.connect(src), sqlite3.connect(dst)
    try: s.backup(d)
    finally: d.close(); s.close()


@router.callback_query(F.data == "adm:backup")
async def cb_adm_backup(cb: CallbackQuery) -> None:
    if cb.from_user.id != config.OWNER_ID: await cb.answer("Только владелец.", show_alert=True); return
    await cb.answer("Готовлю бэкап...")
    ts = datetime.now().strftime("%Y%m%d_%H%M")
    tmp = Path(tempfile.gettempdir()) / f"lfntd_backup_{ts}.db"
    try:
        await asyncio.to_thread(_backup_sync, config.DB_PATH, str(tmp))
        await cb.message.answer_document(FSInputFile(str(tmp)), caption=f"Бэкап БД Legacy FNTD {config.BOT_VERSION} ({ts})")
    finally:
        if tmp.exists(): tmp.unlink(missing_ok=True)


def _replace_db_sync(src_tmp: str, dst_db: str) -> tuple:
    sp, dp = Path(src_tmp), Path(dst_db)
    with sp.open("rb") as f:
        if f.read(16) != b"SQLite format 3\x00":
            raise ValueError("Невалидный файл SQLite.")
    c = sqlite3.connect(str(sp))
    try:
        if c.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ValueError("База повреждена.")
        tbls = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        if not {"users", "user_units", "settings"}.issubset(tbls):
            raise ValueError("В БД нет таблиц Legacy FNTD.")
        u_c = int(c.execute("SELECT COUNT(*) FROM users").fetchone()[0] or 0)
        un_c = int(c.execute("SELECT COUNT(*) FROM user_units").fetchone()[0] or 0)
    finally:
        c.close()
    dp.parent.mkdir(parents=True, exist_ok=True)
    stg = dp.with_name(f".{dp.name}.stg_{int(time.time())}")
    _backup_sync(str(sp), str(stg))
    for sfx in ("-wal", "-shm"):
        Path(f"{dst_db}{sfx}").unlink(missing_ok=True)
    os.replace(str(stg), str(dp))
    for sfx in ("-wal", "-shm"):
        Path(f"{dst_db}{sfx}").unlink(missing_ok=True)
    return u_c, un_c


@router.callback_query(F.data == "adm:upload_db")
async def cb_adm_upload_db(cb: CallbackQuery, state: FSMContext) -> None:
    if cb.from_user.id != config.OWNER_ID: await cb.answer("Только владелец.", show_alert=True); return
    await state.set_state(AdminFSM.upload_db)
    await cb.message.answer("📤 Пришлите файл `.db` документом (для отмены: /cancel):"); await cb.answer()


@router.message(AdminFSM.upload_db)
async def fsm_adm_upload_db(m: Message, bot: Bot, state: FSMContext) -> None:
    if m.from_user.id != config.OWNER_ID: await state.clear(); return
    if m.text and m.text.strip().lower() in ("/cancel", "отмена"):
        await state.clear(); await m.answer("Отменено."); return
    if not m.document or not (m.document.file_name or "").lower().endswith((".db", ".sqlite", ".sqlite3")):
        await m.answer("Пришлите `.db` файл."); return
    await state.clear()
    tmp = Path(tempfile.gettempdir()) / f"lfntd_up_{int(time.time())}.db"
    try:
        await bot.download(m.document, destination=str(tmp))
        await db.close()
        uc, unc = await asyncio.to_thread(_replace_db_sync, str(tmp), config.DB_PATH)
        reset_runtime_caches()
        await db.init()
        await db.ensure_user(m.from_user.id, m.from_user.username or "", m.from_user.full_name or "")
        await m.answer(f"✅ БД загружена: {uc} игроков, {unc} юнитов.")
        await render_admin_home(m, m.from_user.id)
    except Exception as exc:
        await db.init()
        await m.answer(f"❌ Ошибка: {exc}")
    finally:
        tmp.unlink(missing_ok=True)


@router.callback_query(F.data == "adm:wipe_ask")
async def cb_adm_wipe_ask(cb: CallbackQuery) -> None:
    if cb.from_user.id != config.OWNER_ID: await cb.answer("Только владелец.", show_alert=True); return
    await send_rich_screen(cb, [
        blk_paragraph(rt_bold("Подтверждение сброса БД")),
        blk_paragraph("Удалит игроков, юнитов, кланы и логи. Фото карточек, промокоды и /updatelog сохранятся."),
        blk_buttons([btn_cb("Подтвердить сброс", "adm:wipe_confirm", style="danger"), btn_cb("Отмена", "adm:sys", style="primary")]),
    ]); await cb.answer()


@router.callback_query(F.data == "adm:wipe_confirm")
async def cb_adm_wipe_confirm(cb: CallbackQuery) -> None:
    if cb.from_user.id != config.OWNER_ID: return
    from handlers.clans_ref_trade import ACTIVE_TRADES
    ACTIVE_TRADES.clear()
    reset_runtime_caches()
    await db.wipe_database()
    await db.ensure_user(cb.from_user.id, cb.from_user.username or "", cb.from_user.full_name or "")
    await cb.answer("БД сброшена.", show_alert=True)
    await render_admin_home(cb, cb.from_user.id)


@router.callback_query(F.data == "adm:bcall")
async def cb_adm_bcall(cb: CallbackQuery, state: FSMContext) -> None:
    if not await db.is_admin(cb.from_user.id): return
    await state.set_state(AdminFSM.broadcast_all)
    await cb.message.answer("Введите текст рассылки всем игрокам:"); await cb.answer()


@router.message(AdminFSM.broadcast_all)
async def fsm_adm_bcall(m: Message, bot: Bot, state: FSMContext) -> None:
    if not await db.is_admin(m.from_user.id): return
    await state.clear()
    txt = (m.text or "").strip()
    if not txt: return
    uids = await db.get_all_active_uids()
    ok = 0
    for puid in uids:
        try:
            await bot.send_message(puid, txt, parse_mode="HTML"); ok += 1; await asyncio.sleep(0.03)
        except Exception:
            pass
    await m.answer(f"Доставлено: {ok}/{len(uids)}")
