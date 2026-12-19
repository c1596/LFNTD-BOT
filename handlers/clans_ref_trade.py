"""Кланы (Crowns + Clan Season 1 Present), Топ-10, Рефералка (/ref) и P2P-трейд (/trade)."""

from __future__ import annotations

import time
import uuid
from typing import Any, Dict, List, Union

from aiogram import Bot, F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message

import config
from data_fntd import CLAN_MILESTONES, PRESENTS, REF_MILESTONES, UNITS, fmt_num
from database import db
from engine import calc_unit_stats, fmt_unit_label, parse_json_list, touch_player
from rich_ui import blk_buttons, blk_paragraph, blk_table, btn_cb, rt_bold, rt_italic, send_rich_screen

router = Router()
ACTIVE_TRADES: Dict[str, Dict[str, Any]] = {}


class ClanFSM(StatesGroup):
    create_input = State()
    join_input = State()


class TradeFSM(StatesGroup):
    enter_target = State()
    enter_souls = State()


# -------------------- 🏰 КЛАНЫ И ТОП-10 --------------------

async def render_clans_hub(target: Union[Message, CallbackQuery], uid: int) -> None:
    u = await db.get_user(uid)
    cid = int(u.get("clan_id") or 0)
    clan = await db.get_clan(cid) if cid > 0 else None

    if not clan:
        top_c = await db.list_top_clans(6)
        t_rows = [
            [rt_bold(f"[{c['tag']}] {c['name'][:14]}"), f"👑 {int(c['crowns']):,}", f"{int(c['m_cnt'])}/{int(c['max_members'])}"]
            for c in top_c
        ] or [["Кланов пока нет", "-", "-"]]
        await send_rich_screen(target, [
            blk_paragraph(rt_bold("🏰 Кланы — Season 1")),
            blk_paragraph(
                f"Создать клан: {config.CLAN_CREATE_TOKENS:,}🪙 или {config.CLAN_CREATE_SOULS}👻 | "
                "Зарабатывайте 👑 Crowns в катках ради Clan Season 1 Present (🖤 Blighted Endo Freddy)!"
            ),
            blk_table(t_rows, headers=["Клан", "Crowns", "Люди"]),
            blk_buttons([
                btn_cb("➕ Создать (5K🪙)", "cln:new:t", style="success"),
                btn_cb("➕ Создать (25👻)", "cln:new:s", style="primary"),
                btn_cb("🔎 Вступить", "cln:join"),
            ]),
            blk_buttons([btn_cb("🏆 Топ игроков", "lb:wins", style="primary"), btn_cb("⚔️ Играть", "play:tab:g1")]),
        ])
        return

    members = await db.get_clan_members(cid)
    my_crowns = int(u.get("clan_crowns") or 0)
    claimed = set(parse_json_list(u.get("clan_milestones_json")))

    m_rows = [
        [rt_bold(str(m["full_name"])[:15]), str(m["clan_role"]), f"👑 {int(m['clan_crowns']):,}"]
        for m in members[:7]
    ]
    ms_rows = []
    ms_btns: List[Dict[str, Any]] = []
    for mk, need, title, rew in CLAN_MILESTONES:
        st = "✅" if mk in claimed else ("🎁 Готово!" if my_crowns >= need else f"{my_crowns}/{need}")
        r_s = (f"+{rew.get('souls', 0)}👻" if rew.get("souls") else "") + (" +🏰Present" if rew.get("present") else "")
        ms_rows.append([rt_bold(title), st, r_s.strip()])
        if mk not in claimed and my_crowns >= need:
            ms_btns.append(btn_cb(f"🎁 Забрать {title}", f"cln:ms:{mk}", style="success"))

    u_dw, c_dw = await db.get_clan_daily_wins(uid, cid)
    blocks: List[Dict[str, Any]] = [
        blk_paragraph(rt_bold(f"🏰 [{clan['tag']}] {clan['name']} | 👑 {int(clan['crowns']):,} Crowns")),
        blk_paragraph(
            f"Участников: {len(members)}/{clan['max_members']} | Ваш вклад: 👑 {my_crowns:,}\n"
            f"Лимит побед сегодня: вы {u_dw}/{config.CLAN_DAILY_USER_WINS} | клан {c_dw}/{config.CLAN_DAILY_TOTAL_WINS}"
        ),
        blk_table(m_rows, headers=["Участник", "Роль", "Вклад"]),
        blk_table(ms_rows, headers=["Личная веха", "Статус", "Награда"]),
    ]
    if ms_btns:
        blocks.append(blk_buttons(ms_btns[:2]))
    blocks.append(blk_buttons([
        btn_cb("🏆 Топ Кланов", "cln:top", style="primary"),
        btn_cb("🏆 Топ Игроков", "lb:wins"),
        btn_cb("🚪 Выйти", "cln:leave", style="danger"),
    ]))
    await send_rich_screen(target, blocks)


async def render_leaderboard(target: Union[Message, CallbackQuery], mode: str = "wins") -> None:
    titles = {
        "wins":     ("Топ-10 по победам", "🏆"),
        "endless1": ("Топ-10 Endless 1", "W"),
        "endless2": ("Топ-10 Endless 2", "W"),
        "tokens":   ("Топ-10 по Tokens", "🪙"),
        "souls":    ("Топ-10 по Souls", "👻"),
    }
    title, unit = titles.get(mode, titles["wins"])
    rows_db = await db.get_top_users(mode, 10)
    meds = ["🥇", "🥈", "🥉"]
    t_rows = []
    for i, r in enumerate(rows_db, 1):
        m = meds[i - 1] if i <= 3 else f"#{i}"
        tags = ("[VIP] " if "vip" in parse_json_list(r.get("gamepasses_json")) else "") + (
            f"{r['active_title']} " if r.get("active_title") else ""
        )
        nm = f"{tags}{str(r.get('full_name') or r['user_id'])}"[:21]
        val_s = f"W{int(r['val'])}" if unit == "W" else f"{fmt_num(r['val'])} {unit}"
        t_rows.append([rt_bold(m), nm, (val_s, "right")])
    if not t_rows:
        t_rows.append(["-", "Пусто", "0"])

    await send_rich_screen(target, [
        blk_paragraph(rt_bold(f"🏆 {title}")),
        blk_table(t_rows, headers=["#", "Игрок", "Результат"]),
        blk_buttons([
            btn_cb("🏆 Победы", "lb:wins", style="primary" if mode == "wins" else None),
            btn_cb("♾ End 1", "lb:endless1", style="danger" if mode == "endless1" else None),
            btn_cb("♾ End 2", "lb:endless2", style="danger" if mode == "endless2" else None),
        ]),
        blk_buttons([
            btn_cb("🪙 Tokens", "lb:tokens", style="success" if mode == "tokens" else None),
            btn_cb("👻 Souls", "lb:souls", style="primary" if mode == "souls" else None),
            btn_cb("🏰 Кланы", "cln:home"),
        ]),
    ])


# -------------------- 🤝 РЕФЕРАЛКА (/ref) --------------------

async def render_ref_screen(target: Union[Message, CallbackQuery], uid: int, bot: Bot) -> None:
    s = await db.get_ref_summary(uid)
    me = await bot.get_me()
    link = f"https://t.me/{me.username}?start=ref_{uid}"

    t_rows = []
    btns: List[Dict[str, Any]] = []
    for mk, need, title, rew in REF_MILESTONES:
        st = "✅" if mk in s["claimed"] else ("🎁 Готово!" if s["active"] >= need else f"{s['active']}/{need}")
        r_s = f"+{rew.get('tokens', 0)}🪙 +{rew.get('souls', 0)}👻" + (" +🎁" if rew.get("present") else "")
        t_rows.append([rt_bold(title), st, r_s])
        if mk not in s["claimed"] and s["active"] >= need:
            btns.append(btn_cb(f"🎁 Забрать ({need})", f"ref:cl:{mk}", style="success"))

    blocks: List[Dict[str, Any]] = [
        blk_paragraph(rt_bold("🤝 Рефералы и Friends Boost")),
        blk_paragraph(f"Приглашено: {s['total']} | Активных ({config.REF_ACTIVATE_WINS} побед): {s['active']} | Friends Boost: +{s['boost_pct']}% Tokens!"),
        blk_paragraph(rt_bold("Ссылка: "), link),
        blk_table(t_rows, headers=["Веха", "Статус", "Награда"]),
    ]
    if btns:
        blocks.append(blk_buttons(btns[:2]))
    blocks.append(blk_buttons([btn_cb("Профиль", "prof:home"), btn_cb("⚔️ Играть", "play:tab:g1")]))
    await send_rich_screen(target, blocks)


# -------------------- 🤝 P2P ТРЕЙД (ОТ 5 ПОБЕД) --------------------

def _cleanup_trades() -> None:
    now = time.time()
    for tid, tr in list(ACTIVE_TRADES.items()):
        if (now - float(tr.get("ts", 0))) > 900.0:
            ACTIVE_TRADES.pop(tid, None)


def _side_of(tr: Dict[str, Any], uid: int) -> int:
    return 1 if uid == tr["u1"] else (2 if uid == tr["u2"] else 0)


async def _offer_str(owner_uid: int, ids: List[int], souls: int) -> str:
    parts: List[str] = []
    for iid in ids:
        row = await db.get_unit(owner_uid, iid)
        parts.append(fmt_unit_label(row, short=True) if row else f"#{iid}")
    if souls > 0:
        parts.append(f"👻 {souls:,}")
    return ", ".join(parts) if parts else "Пусто"


async def render_trade_hub(target: Union[Message, CallbackQuery], uid: int) -> None:
    u = await db.get_user(uid)
    wins = int(u.get("wins") or 0)
    if wins < config.TRADE_MIN_WINS:
        await send_rich_screen(target, [
            blk_paragraph(rt_bold("🤝 P2P Трейд")),
            blk_paragraph(f"🔒 Трейд открывается после {config.TRADE_MIN_WINS} побед (у вас: {wins}/{config.TRADE_MIN_WINS})."),
            blk_buttons([btn_cb("⚔️ Играть", "play:tab:g1", style="success")]),
        ])
        return

    _cleanup_trades()
    my_trs = [(tid, tr) for tid, tr in ACTIVE_TRADES.items() if uid in (tr["u1"], tr["u2"])]
    t_rows = []
    btn_rows: List[Dict[str, Any]] = []
    for tid, tr in my_trs[:5]:
        other = tr["n2"] if uid == tr["u1"] else tr["n1"]
        t_rows.append([rt_bold(f"#{tid}"), other[:16], "Открыт" if tr["accepted"] else "Ожидает"])
        btn_rows.append(blk_buttons([btn_cb(f"Открыть #{tid} ({other[:11]})", f"tr:room:{tid}", style="primary")]))
    if not t_rows:
        t_rows.append(["-", "Нет активных сделок", "-"])

    await send_rich_screen(target, [
        blk_paragraph(rt_bold("🤝 P2P Трейд (Юниты и Souls)")),
        blk_paragraph(rt_italic("Юниты в колоде и под замком 🔒 защищены и не отображаются.")),
        blk_table(t_rows, headers=["ID", "Партнёр", "Статус"]),
        *btn_rows,
        blk_buttons([btn_cb("➕ Новый трейд", "tr:new", style="success"), btn_cb("🔄 Обновить", "tr:home")]),
    ])


async def render_trade_room(target: Union[Message, CallbackQuery], uid: int, tid: str) -> None:
    tr = ACTIVE_TRADES.get(tid)
    if not tr or _side_of(tr, uid) == 0:
        await render_trade_hub(target, uid)
        return
    if not tr["accepted"]:
        is_inv = uid == tr["u1"]
        await send_rich_screen(target, [
            blk_paragraph(rt_bold(f"Трейд #{tid}")),
            blk_table([[rt_bold("От"), tr["n1"]], [rt_bold("Кому"), tr["n2"]], [rt_bold("Статус"), "Ожидает"]]),
            blk_buttons(
                [btn_cb("Отменить", f"tr:can:{tid}", style="danger"), btn_cb("Обновить", f"tr:room:{tid}")]
                if is_inv else
                [btn_cb("Принять", f"tr:acc:{tid}", style="success"), btn_cb("Отклонить", f"tr:can:{tid}", style="danger")]
            ),
        ])
        return

    s = _side_of(tr, uid)
    o1 = await _offer_str(tr["u1"], tr["p1"], tr["s1"])
    o2 = await _offer_str(tr["u2"], tr["p2"], tr["s2"])
    my_ok = tr["ok1"] if s == 1 else tr["ok2"]
    await send_rich_screen(target, [
        blk_paragraph(rt_bold(f"🤝 Комната обмена #{tid}")),
        blk_paragraph(rt_italic("Любое изменение сбрасывает готовность обеих сторон.")),
        blk_table([
            [rt_bold(tr["n1"][:14]), o1, "✅" if tr["ok1"] else "⏳"],
            [rt_bold(tr["n2"][:14]), o2, "✅" if tr["ok2"] else "⏳"],
        ], headers=["Игрок", "Предложение", "Статус"]),
        blk_buttons([btn_cb("🐻 Выбрать юнитов", f"tr:pick:{tid}:0", style="primary"), btn_cb("👻 Указать Souls", f"tr:souls:{tid}")]),
        blk_buttons([
            btn_cb("Снять готовность" if my_ok else "✅ Подтвердить", f"tr:ok:{tid}", style="success" if not my_ok else "primary"),
            btn_cb("🔄 Обновить", f"tr:room:{tid}"),
        ]),
        blk_buttons([btn_cb("❌ Отменить трейд", f"tr:can:{tid}", style="danger")]),
    ])


async def render_trade_picker(target: Union[Message, CallbackQuery], uid: int, tid: str, page: int = 0) -> None:
    tr = ACTIVE_TRADES.get(tid)
    s = _side_of(tr, uid) if tr else 0
    if not tr or s == 0:
        await render_trade_hub(target, uid)
        return
    chosen: List[int] = tr["p1"] if s == 1 else tr["p2"]
    avail = [x for x in await db.get_units(uid) if int(x["equip_slot"]) == 0 and int(x["is_locked"]) == 0]
    avail.sort(key=lambda x: calc_unit_stats(x)["dps"], reverse=True)

    per = 7
    tp = max(1, (len(avail) + per - 1) // per)
    page = max(0, min(page, tp - 1))
    chunk = avail[page * per : (page + 1) * per]

    t_rows, btn_rows, buf = [], [], []
    for row in chunk:
        iid = int(row["id"])
        on = iid in chosen
        t_rows.append([rt_bold(f"{'☑️ ' if on else '⬜ '}{fmt_unit_label(row)}"), f"{fmt_num(calc_unit_stats(row)['dps'])} DPS"])
        buf.append(btn_cb(f"{'☑️' if on else '+'}{UNITS[row['unit_id']]['name'][:9]}", f"tr:tp:{tid}:{iid}:{page}", style="success" if on else None))
        if len(buf) == 3:
            btn_rows.append(blk_buttons(buf)); buf = []
    if buf:
        btn_rows.append(blk_buttons(buf))
    if not t_rows:
        t_rows.append(["Нет свободных юнитов", "-"])

    nav = []
    if page > 0:
        nav.append(btn_cb("⬅️", f"tr:pick:{tid}:{page - 1}"))
    nav.append(btn_cb(f"{page + 1}/{tp}", "noop"))
    if page < tp - 1:
        nav.append(btn_cb("➡️", f"tr:pick:{tid}:{page + 1}"))

    await send_rich_screen(target, [
        blk_paragraph(rt_bold(f"Юниты в трейд #{tid} ({len(chosen)}/6)")),
        blk_table(t_rows, headers=["Юнит", "DPS"]),
        *btn_rows,
        blk_buttons(nav),
        blk_buttons([btn_cb("Назад в комнату", f"tr:room:{tid}", style="primary")]),
    ])


# -------------------- ОБРАБОТЧИКИ КЛАНОВ, ТОПОВ, РЕФ И ТРЕЙДА --------------------

@router.message(F.text.in_({"🏰 Кланы", "🏰 Кланы и Топ"}))
@router.message(Command("clan", "clans"))
async def msg_clans(m: Message, state: FSMContext) -> None:
    await state.clear()
    touch_player(m.from_user.id)
    await db.ensure_user(m.from_user.id, m.from_user.username or "", m.from_user.full_name or "")
    await render_clans_hub(m, m.from_user.id)


@router.message(F.text == "🏆 Топы")
@router.message(Command("top"))
async def cmd_top(m: Message, state: FSMContext) -> None:
    await state.clear()
    touch_player(m.from_user.id)
    await db.ensure_user(m.from_user.id, m.from_user.username or "", m.from_user.full_name or "")
    await render_leaderboard(m, "wins")


@router.callback_query(F.data == "cln:home")
async def cb_cln_home(cb: CallbackQuery) -> None:
    touch_player(cb.from_user.id)
    await render_clans_hub(cb, cb.from_user.id)
    await cb.answer()


@router.callback_query(F.data == "cln:top")
async def cb_cln_top(cb: CallbackQuery) -> None:
    touch_player(cb.from_user.id)
    top_c = await db.list_top_clans(10)
    rows = [
        [rt_bold(f"#{i}"), f"[{c['tag']}] {c['name'][:15]}", f"👑 {int(c['crowns']):,} ({int(c['m_cnt'])})"]
        for i, c in enumerate(top_c, 1)
    ] or [["-", "Пусто", "0"]]
    await send_rich_screen(cb, [
        blk_paragraph(rt_bold("🏆 Топ-10 Кланов (Season 1)")),
        blk_table(rows, headers=["#", "Клан", "Crowns"]),
        blk_buttons([btn_cb("Назад в Клан", "cln:home", style="primary"), btn_cb("Топ Игроков", "lb:wins")]),
    ])
    await cb.answer()


@router.callback_query(F.data.startswith("cln:new:"))
async def cb_cln_new(cb: CallbackQuery, state: FSMContext) -> None:
    touch_player(cb.from_user.id)
    pay = cb.data.split(":")[2]
    await state.set_state(ClanFSM.create_input)
    await state.update_data(pay_souls=(pay == "s"))
    await cb.message.answer("🏰 Введите через <code>|</code>: <code>Название клана | ТЕГ</code>\nПример: <code>Fazbear Team | FAZ</code>", parse_mode="HTML")
    await cb.answer()


@router.message(ClanFSM.create_input)
async def fsm_cln_create(m: Message, state: FSMContext) -> None:
    pay_souls = bool((await state.get_data()).get("pay_souls"))
    await state.clear()
    parts = [x.strip() for x in (m.text or "").split("|", 1)]
    if len(parts) < 2:
        await m.answer("Формат: <code>Название | ТЕГ</code>", parse_mode="HTML")
        return
    _, msg = await db.create_clan(m.from_user.id, parts[0], parts[1], pay_souls=pay_souls)
    await m.answer(msg)
    await render_clans_hub(m, m.from_user.id)


@router.callback_query(F.data == "cln:join")
async def cb_cln_join(cb: CallbackQuery, state: FSMContext) -> None:
    touch_player(cb.from_user.id)
    await state.set_state(ClanFSM.join_input)
    await cb.message.answer("🔎 Введите тег или название клана (например: <code>FAZ</code>):", parse_mode="HTML")
    await cb.answer()


@router.message(ClanFSM.join_input)
async def fsm_cln_join(m: Message, state: FSMContext) -> None:
    await state.clear()
    c = await db.find_clan(m.text or "")
    if not c:
        await m.answer("Клан не найден.")
        return
    _, msg = await db.join_clan(m.from_user.id, int(c["id"]))
    await m.answer(msg)
    await render_clans_hub(m, m.from_user.id)


@router.callback_query(F.data == "cln:leave")
async def cb_cln_leave(cb: CallbackQuery) -> None:
    touch_player(cb.from_user.id)
    _, msg = await db.leave_clan(cb.from_user.id)
    await cb.answer(msg, show_alert=True)
    await render_clans_hub(cb, cb.from_user.id)


@router.callback_query(F.data.startswith("cln:ms:"))
async def cb_cln_ms(cb: CallbackQuery) -> None:
    touch_player(cb.from_user.id)
    _, msg = await db.claim_clan_milestone(cb.from_user.id, cb.data.split(":")[2])
    await cb.answer(msg, show_alert=True)
    await render_clans_hub(cb, cb.from_user.id)


@router.callback_query(F.data.startswith("lb:"))
async def cb_lb(cb: CallbackQuery) -> None:
    touch_player(cb.from_user.id)
    await render_leaderboard(cb, cb.data.split(":")[1])
    await cb.answer()


@router.message(F.text == "👥 Рефералы")
@router.message(Command("ref", "invite"))
async def cmd_ref(m: Message, bot: Bot, state: FSMContext) -> None:
    await state.clear()
    touch_player(m.from_user.id)
    await db.ensure_user(m.from_user.id, m.from_user.username or "", m.from_user.full_name or "")
    await render_ref_screen(m, m.from_user.id, bot)


@router.callback_query(F.data == "ref:home")
async def cb_ref_home(cb: CallbackQuery, bot: Bot) -> None:
    touch_player(cb.from_user.id)
    await render_ref_screen(cb, cb.from_user.id, bot)
    await cb.answer()


@router.callback_query(F.data.startswith("ref:cl:"))
async def cb_ref_cl(cb: CallbackQuery, bot: Bot) -> None:
    touch_player(cb.from_user.id)
    _, msg = await db.claim_ref_milestone(cb.from_user.id, cb.data.split(":")[2])
    await cb.answer(msg, show_alert=True)
    await render_ref_screen(cb, cb.from_user.id, bot)


@router.message(F.text == "🤝 Трейд")
@router.message(Command("trade"))
async def msg_trade(m: Message, state: FSMContext) -> None:
    await state.clear()
    touch_player(m.from_user.id)
    await db.ensure_user(m.from_user.id, m.from_user.username or "", m.from_user.full_name or "")
    await render_trade_hub(m, m.from_user.id)


@router.callback_query(F.data == "tr:home")
async def cb_tr_home(cb: CallbackQuery) -> None:
    touch_player(cb.from_user.id)
    await render_trade_hub(cb, cb.from_user.id)
    await cb.answer()


@router.callback_query(F.data == "tr:new")
async def cb_tr_new(cb: CallbackQuery, state: FSMContext) -> None:
    touch_player(cb.from_user.id)
    await state.set_state(TradeFSM.enter_target)
    await cb.message.answer("Введите user_id или @username игрока:")
    await cb.answer()


@router.message(TradeFSM.enter_target)
async def fsm_tr_target(m: Message, bot: Bot, state: FSMContext) -> None:
    await state.clear()
    uid = m.from_user.id
    opp = await db.find_user(m.text or "")
    if not opp or int(opp["user_id"]) == uid:
        await m.answer("Игрок не найден или это вы сами.")
        return
    if int(opp.get("wins") or 0) < config.TRADE_MIN_WINS:
        await m.answer(f"У партнёра ещё нет {config.TRADE_MIN_WINS} побед для трейда.")
        return
    me = await db.get_user(uid)
    _cleanup_trades()
    tid = uuid.uuid4().hex[:6]
    ACTIVE_TRADES[tid] = {
        "u1": uid, "n1": str(me["full_name"] or uid),
        "u2": int(opp["user_id"]), "n2": str(opp["full_name"] or opp["user_id"]),
        "p1": [], "p2": [], "s1": 0, "s2": 0,
        "ok1": False, "ok2": False, "accepted": False, "ts": time.time(),
    }
    try:
        await bot.send_message(int(opp["user_id"]), f"🤝 Трейд #{tid} от <b>{me['full_name']}</b>. Откройте /trade!", parse_mode="HTML")
    except Exception:
        pass
    await render_trade_room(m, uid, tid)


@router.callback_query(F.data.startswith("tr:room:"))
async def cb_tr_room(cb: CallbackQuery) -> None:
    touch_player(cb.from_user.id)
    await render_trade_room(cb, cb.from_user.id, cb.data.split(":")[2])
    await cb.answer()


@router.callback_query(F.data.startswith("tr:acc:"))
async def cb_tr_acc(cb: CallbackQuery, bot: Bot) -> None:
    touch_player(cb.from_user.id)
    tid = cb.data.split(":")[2]
    tr = ACTIVE_TRADES.get(tid)
    if not tr or cb.from_user.id != tr["u2"]:
        await cb.answer("Приглашение устарело.", show_alert=True)
        return
    tr["accepted"] = True; tr["ts"] = time.time()
    try:
        await bot.send_message(tr["u1"], f"<b>{tr['n2']}</b> принял трейд #{tid}. Нажмите «Обновить».", parse_mode="HTML")
    except Exception:
        pass
    await render_trade_room(cb, cb.from_user.id, tid)
    await cb.answer("Открыто")


@router.callback_query(F.data.startswith("tr:pick:"))
async def cb_tr_pick(cb: CallbackQuery) -> None:
    touch_player(cb.from_user.id)
    _, _, tid, p_s = cb.data.split(":")
    await render_trade_picker(cb, cb.from_user.id, tid, int(p_s))
    await cb.answer()


@router.callback_query(F.data.startswith("tr:tp:"))
async def cb_tr_tp(cb: CallbackQuery) -> None:
    touch_player(cb.from_user.id)
    _, _, tid, iid_s, p_s = cb.data.split(":")
    tr = ACTIVE_TRADES.get(tid)
    s = _side_of(tr, cb.from_user.id) if tr else 0
    if not tr or s == 0:
        await cb.answer("Трейд закрыт."); return
    lst: List[int] = tr["p1"] if s == 1 else tr["p2"]
    iid = int(iid_s)
    if iid in lst:
        lst.remove(iid)
    else:
        if len(lst) >= 6:
            await cb.answer("Максимум 6 юнитов.", show_alert=True); return
        lst.append(iid)
    tr["ok1"] = tr["ok2"] = False; tr["ts"] = time.time()
    await render_trade_picker(cb, cb.from_user.id, tid, int(p_s))
    await cb.answer("Обновлено")


@router.callback_query(F.data.startswith("tr:souls:"))
async def cb_tr_souls(cb: CallbackQuery, state: FSMContext) -> None:
    touch_player(cb.from_user.id)
    tid = cb.data.split(":")[2]
    tr = ACTIVE_TRADES.get(tid)
    if not tr or _side_of(tr, cb.from_user.id) == 0:
        await cb.answer("Трейд закрыт."); return
    u = await db.get_user(cb.from_user.id)
    await state.set_state(TradeFSM.enter_souls)
    await state.update_data(tid=tid)
    await cb.message.answer(f"👻 Сколько Souls добавить в трейд #{tid}? (у вас {int(u['souls']):,}, 0 чтобы убрать):")
    await cb.answer()


@router.message(TradeFSM.enter_souls)
async def fsm_tr_souls(m: Message, state: FSMContext) -> None:
    tid = str((await state.get_data()).get("tid") or "")
    await state.clear()
    tr = ACTIVE_TRADES.get(tid)
    uid = m.from_user.id
    s = _side_of(tr, uid) if tr else 0
    if not tr or s == 0:
        await m.answer("Трейд закрыт."); return
    try:
        amt = max(0, int((m.text or "").replace(" ", "").strip()))
    except ValueError:
        await m.answer("Введите целое число."); return
    u = await db.get_user(uid)
    if amt > int(u["souls"]):
        await m.answer(f"У вас только {int(u['souls']):,} Souls."); return
    if s == 1: tr["s1"] = amt
    else: tr["s2"] = amt
    tr["ok1"] = tr["ok2"] = False; tr["ts"] = time.time()
    await render_trade_room(m, uid, tid)


@router.callback_query(F.data.startswith("tr:ok:"))
async def cb_tr_ok(cb: CallbackQuery, bot: Bot) -> None:
    touch_player(cb.from_user.id)
    tid = cb.data.split(":")[2]
    tr = ACTIVE_TRADES.get(tid)
    uid = cb.from_user.id
    s = _side_of(tr, uid) if tr else 0
    if not tr or s == 0:
        await cb.answer("Трейд закрыт."); return
    if s == 1: tr["ok1"] = not tr["ok1"]
    else: tr["ok2"] = not tr["ok2"]
    if tr["ok1"] and tr["ok2"]:
        ACTIVE_TRADES.pop(tid, None)
        _, msg = await db.execute_p2p_trade(tr["u1"], tr["p1"], tr["s1"], tr["u2"], tr["p2"], tr["s2"])
        other = tr["u2"] if s == 1 else tr["u1"]
        try:
            await bot.send_message(other, f"🤝 Трейд #{tid}: {msg}", parse_mode="HTML")
        except Exception:
            pass
        await cb.answer(msg, show_alert=True)
        await render_trade_hub(cb, uid)
        return
    await render_trade_room(cb, uid, tid)
    await cb.answer("Обновлено")


@router.callback_query(F.data.startswith("tr:can:"))
async def cb_tr_can(cb: CallbackQuery, bot: Bot) -> None:
    touch_player(cb.from_user.id)
    tid = cb.data.split(":")[2]
    tr = ACTIVE_TRADES.pop(tid, None)
    if tr:
        other = tr["u2"] if cb.from_user.id == tr["u1"] else tr["u1"]
        try:
            await bot.send_message(other, f"Трейд #{tid} отменён.", parse_mode="HTML")
        except Exception:
            pass
    await cb.answer("Отменено")
    await render_trade_hub(cb, cb.from_user.id)
