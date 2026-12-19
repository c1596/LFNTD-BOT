"""Season 1 Pass (30 ур.), 12 Playtime Gifts, Дневные/Недельные квесты и 7-дневный Daily Streak."""

from __future__ import annotations

import time
from typing import Any, Dict, List, Union

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from data_fntd import (
    BP_SKIP_SOULS,
    BP_XP_PER_LEVEL,
    DAILY_QUESTS,
    DAILY_STREAK_REWARDS,
    PLAYTIME_GIFTS,
    PRESENTS,
    SEASON1_PASS,
    WEEKLY_QUESTS,
    fmt_left,
)
from database import db
from engine import claim_quest, has_gp, parse_json_list, touch_player
from rich_ui import blk_buttons, blk_paragraph, blk_table, btn_cb, rt_bold, rt_italic, send_rich_screen

router = Router()


# -------------------- 🎟 SEASON 1 PASS (30 УРОВНЕЙ) --------------------

async def render_bp_screen(target: Union[Message, CallbackQuery], uid: int, page: int = 0) -> None:
    u = await db.get_user(uid)
    xp = int(u.get("bp_xp") or 0)
    cur_lvl = min(30, xp // BP_XP_PER_LEVEL)
    xp_in_lvl = xp % BP_XP_PER_LEVEL if cur_lvl < 30 else BP_XP_PER_LEVEL
    has_prem = has_gp(u, "premium_pass")
    cl_f = {int(x) for x in parse_json_list(u.get("bp_claimed_free_json"))}
    cl_p = {int(x) for x in parse_json_list(u.get("bp_claimed_prem_json"))}

    per = 6
    tp = 5  # 30 уровней / 6 = 5 страниц
    page = max(0, min(page, tp - 1))
    chunk = SEASON1_PASS[page * per : (page + 1) * per]

    t_rows = []
    for row in chunk:
        lv = int(row["lvl"])
        f_st = "✅" if lv in cl_f else ("🎁" if lv <= cur_lvl else "🔒")
        p_st = ("✅" if lv in cl_p else ("🎁" if lv <= cur_lvl else "🔒")) if has_prem else "🔒"
        t_rows.append([
            rt_bold(f"Ур. {lv}"),
            f"{f_st} {row['free'][3]}",
            f"{p_st} {row['prem'][3]}",
        ])

    nav: List[Dict[str, Any]] = []
    if page > 0:
        nav.append(btn_cb("⬅️", f"bp:p:{page - 1}"))
    nav.append(btn_cb(f"{page + 1}/{tp}", "noop"))
    if page < tp - 1:
        nav.append(btn_cb("➡️", f"bp:p:{page + 1}"))

    blocks = [
        blk_paragraph(rt_bold(f"🎟 Season 1 Pass | Уровень {cur_lvl}/30 ({xp_in_lvl}/{BP_XP_PER_LEVEL} XP)")),
        blk_paragraph(
            f"Статус: {'🌟 Premium активен (+20% XP)' if has_prem else 'Free ветка (Premium: Rockin Bonnie + Plane Boy)'}"
        ),
        blk_table(t_rows, headers=["Ур.", "Free", "Premium"]),
        blk_buttons(nav),
        blk_buttons([
            btn_cb("🎁 Забрать всё", f"bp:claim:{page}", style="success"),
            btn_cb(f"⏭ Skip Level ({BP_SKIP_SOULS}👻)", f"bp:skip:{page}", style="primary"),
        ]),
    ]
    if not has_prem:
        blocks.append(blk_buttons([btn_cb("🎟 Купить Premium Pass", "shop:gp:premium_pass", style="danger")]))
    blocks.append(blk_buttons([btn_cb("⚔️ Играть", "play:tab:g1"), btn_cb("👤 Профиль", "prof:home")]))
    await send_rich_screen(target, blocks)


# -------------------- 🎁 12 PLAYTIME GIFTS (ТОЧНО ПО СКРИНУ) --------------------

async def render_playtime_screen(target: Union[Message, CallbackQuery], uid: int) -> None:
    started, claimed = await db.get_playtime_state(uid)
    elapsed = max(0, int(time.time()) - started)

    t_rows = []
    ready_btns: List[Dict[str, Any]] = []
    for idx, wait_s, _, _, _, lbl in PLAYTIME_GIFTS:
        if idx in claimed:
            st = "✅ Собран"
        elif elapsed >= wait_s:
            st = "🎁 Готов!"
            ready_btns.append(btn_cb(f"🎁 #{idx}", f"ptg:cl:{idx}", style="success"))
        else:
            st = f"⏳ {fmt_left(wait_s - elapsed)}"
        t_rows.append([rt_bold(f"#{idx}"), lbl, st])

    blocks: List[Dict[str, Any]] = [
        blk_paragraph(rt_bold(f"🎁 Playtime Gifts ({len(claimed)}/12 сегодня)")),
        blk_paragraph(rt_italic("Таймер идёт с первого входа за день (сброс в 00:00 UTC). На 120м — Exclusive Present 1!")),
        blk_table(t_rows, headers=["#", "Награда", "Статус"]),
    ]
    for i in range(0, len(ready_btns), 3):
        blocks.append(blk_buttons(ready_btns[i : i + 3]))
    blocks.append(blk_buttons([btn_cb("🔄 Обновить", "ptg:home", style="primary"), btn_cb("⚔️ Играть", "play:tab:g1")]))
    await send_rich_screen(target, blocks)


# -------------------- 📋 КВЕСТЫ И 🔥 DAILY STREAK --------------------

async def render_quests_screen(target: Union[Message, CallbackQuery], uid: int, tab: str = "daily") -> None:
    is_w = tab == "weekly"
    pool = WEEKLY_QUESTS if is_w else DAILY_QUESTS
    qst = await db.get_quests_state(uid, weekly=is_w)

    t_rows = []
    c_btns: List[Dict[str, Any]] = []
    for qk, sk, tgt, title, rt, rs, pkey in pool:
        val, cl = qst.get(sk, (0, False))
        st = "✅ Сдан" if cl else ("🎁 Готов!" if val >= tgt else f"{min(val, tgt)}/{tgt}")
        rew = f"+{rt}🪙 +{rs}👻" + (f" +🎁" if pkey else "")
        t_rows.append([rt_bold(title), st, rew])
        if (not cl) and val >= tgt:
            c_btns.append(btn_cb(f"🎁 {title[:16]}", f"qst:cl:{'w' if is_w else 'd'}:{qk}", style="success"))

    blocks: List[Dict[str, Any]] = [
        blk_paragraph(rt_bold("📋 Квесты | " + ("Недельные" if is_w else "Дневные"))),
        blk_buttons([
            btn_cb("☀️ Дневные", "qst:tab:daily", style="primary" if not is_w else None),
            btn_cb("📅 Недельные", "qst:tab:weekly", style="danger" if is_w else None),
            btn_cb("🔥 Daily Streak", "strk:home", style="success"),
        ]),
        blk_table(t_rows, headers=["Задание", "Прогресс", "Награда"]),
    ]
    if c_btns:
        blocks.append(blk_buttons(c_btns[:2]))
        if len(c_btns) > 2:
            blocks.append(blk_buttons(c_btns[2:]))
    blocks.append(blk_buttons([btn_cb("🎁 Playtime Gifts", "ptg:home"), btn_cb("⚔️ Играть", "play:tab:g1")]))
    await send_rich_screen(target, blocks)


async def render_streak_screen(target: Union[Message, CallbackQuery], uid: int) -> None:
    info = await db.get_daily_streak_info(uid)
    cur_d, can_cl, nxt_d = int(info["day"]), bool(info["can_claim"]), int(info["next_day"])
    t_rows = []
    for item in DAILY_STREAK_REWARDS:
        d = int(item["day"])
        st = "✅" if (d <= cur_d and not (can_cl and nxt_d == 1)) else ("🎁 Доступно!" if (can_cl and d == nxt_d) else "🔒")
        t_rows.append([rt_bold(f"День {d}"), item["lbl"], st])
    blocks: List[Dict[str, Any]] = [
        blk_paragraph(rt_bold(f"🔥 Ежедневный вход ({cur_d}/7)")),
        blk_paragraph(rt_italic("На 7-й день подряд выдаётся Exclusive Present 1 и +5 Souls!")),
        blk_table(t_rows, headers=["День", "Награда", "Статус"]),
    ]
    if can_cl:
        blocks.append(blk_buttons([btn_cb(f"🎁 Забрать День {nxt_d}", "strk:cl", style="success")]))
    else:
        blocks.append(blk_buttons([btn_cb("✅ За сегодня получено", "noop")]))
    blocks.append(blk_buttons([btn_cb("📋 Квесты", "qst:tab:daily"), btn_cb("⚔️ Играть", "play:tab:g1")]))
    await send_rich_screen(target, blocks)


# -------------------- ОБРАБОТЧИКИ --------------------

@router.message(F.text == "🎟 Season Pass")
@router.message(Command("pass", "bp"))
async def msg_bp(m: Message, state: FSMContext) -> None:
    await state.clear()
    touch_player(m.from_user.id)
    await db.ensure_user(m.from_user.id, m.from_user.username or "", m.from_user.full_name or "")
    await render_bp_screen(m, m.from_user.id, 0)


@router.callback_query(F.data == "bp:home")
async def cb_bp_home(cb: CallbackQuery) -> None:
    touch_player(cb.from_user.id)
    await render_bp_screen(cb, cb.from_user.id, 0)
    await cb.answer()


@router.callback_query(F.data.startswith("bp:p:"))
async def cb_bp_p(cb: CallbackQuery) -> None:
    touch_player(cb.from_user.id)
    await render_bp_screen(cb, cb.from_user.id, int(cb.data.split(":")[2]))
    await cb.answer()


@router.callback_query(F.data.startswith("bp:claim:"))
async def cb_bp_claim(cb: CallbackQuery) -> None:
    touch_player(cb.from_user.id)
    _, msg = await db.claim_bp_all(cb.from_user.id)
    await cb.answer(msg, show_alert=True)
    await render_bp_screen(cb, cb.from_user.id, int(cb.data.split(":")[2]))


@router.callback_query(F.data.startswith("bp:skip:"))
async def cb_bp_skip(cb: CallbackQuery) -> None:
    touch_player(cb.from_user.id)
    _, msg = await db.skip_bp_level(cb.from_user.id)
    await cb.answer(msg, show_alert=True)
    await render_bp_screen(cb, cb.from_user.id, int(cb.data.split(":")[2]))


@router.message(F.text == "🎉 Playtime")
@router.message(Command("gifts", "playtime"))
async def cmd_gifts(m: Message, state: FSMContext) -> None:
    await state.clear()
    touch_player(m.from_user.id)
    await db.ensure_user(m.from_user.id, m.from_user.username or "", m.from_user.full_name or "")
    await render_playtime_screen(m, m.from_user.id)


@router.callback_query(F.data == "ptg:home")
async def cb_ptg_home(cb: CallbackQuery) -> None:
    touch_player(cb.from_user.id)
    await render_playtime_screen(cb, cb.from_user.id)
    await cb.answer()


@router.callback_query(F.data.startswith("ptg:cl:"))
async def cb_ptg_cl(cb: CallbackQuery) -> None:
    touch_player(cb.from_user.id)
    _, msg = await db.claim_playtime_gift(cb.from_user.id, int(cb.data.split(":")[2]))
    await cb.answer(msg, show_alert=True)
    await render_playtime_screen(cb, cb.from_user.id)


@router.message(F.text == "📋 Квесты")
@router.message(Command("quests"))
async def msg_quests(m: Message, state: FSMContext) -> None:
    await state.clear()
    touch_player(m.from_user.id)
    await db.ensure_user(m.from_user.id, m.from_user.username or "", m.from_user.full_name or "")
    await render_quests_screen(m, m.from_user.id, "daily")


@router.callback_query(F.data.startswith("qst:tab:"))
async def cb_qst_tab(cb: CallbackQuery) -> None:
    touch_player(cb.from_user.id)
    await render_quests_screen(cb, cb.from_user.id, cb.data.split(":")[2])
    await cb.answer()


@router.callback_query(F.data.startswith("qst:cl:"))
async def cb_qst_cl(cb: CallbackQuery) -> None:
    touch_player(cb.from_user.id)
    _, _, kind, qk = cb.data.split(":")
    is_w = kind == "w"
    _, msg = await claim_quest(cb.from_user.id, qk, weekly=is_w)
    await cb.answer(msg, show_alert=True)
    await render_quests_screen(cb, cb.from_user.id, "weekly" if is_w else "daily")


@router.message(F.text == "🔥 Daily")
@router.message(Command("daily", "streak"))
async def cmd_daily(m: Message, state: FSMContext) -> None:
    await state.clear()
    touch_player(m.from_user.id)
    await db.ensure_user(m.from_user.id, m.from_user.username or "", m.from_user.full_name or "")
    await render_streak_screen(m, m.from_user.id)


@router.callback_query(F.data == "strk:home")
async def cb_strk_home(cb: CallbackQuery) -> None:
    touch_player(cb.from_user.id)
    await render_streak_screen(cb, cb.from_user.id)
    await cb.answer()


@router.callback_query(F.data == "strk:cl")
async def cb_strk_cl(cb: CallbackQuery) -> None:
    touch_player(cb.from_user.id)
    _, msg = await db.claim_daily_streak(cb.from_user.id)
    await cb.answer(msg, show_alert=True)
    await render_streak_screen(cb, cb.from_user.id)
