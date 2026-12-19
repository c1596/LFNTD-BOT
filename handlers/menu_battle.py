"""Главное меню, быстрые понятные бои (без скипа, 1x / 1.5x за 1 победу), AFK Area, анти-кликер и Профиль."""

from __future__ import annotations

import asyncio
import time
from datetime import datetime
from typing import Any, Dict, List, Optional, Union

from aiogram import Bot, F, Router
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, KeyboardButton, Message, ReplyKeyboardMarkup

import config
from data_fntd import (
    BADGES,
    DIFFICULTIES,
    DIFF_ORDER,
    MAP_BY_ID,
    MAPS,
    PRESENTS,
    fmt_left,
    fmt_num,
)
from database import db
from engine import (
    ACTIVE_BATTLES,
    calc_deck_summary,
    check_anti_macro,
    claim_afk_area,
    continue_endless_after_checkpoint,
    create_endless_battle,
    create_story_battle,
    finalize_endless_battle,
    finalize_story_battle,
    get_battle_cd_left,
    get_macro_challenge,
    get_player_bonuses,
    get_server_boosts,
    parse_json_list,
    solve_macro_challenge,
    step_battle_turn,
    touch_player,
)
from rich_ui import (
    blk_buttons,
    blk_paragraph,
    blk_table,
    btn_cb,
    make_hp_bar,
    rt_bold,
    rt_italic,
    send_rich_screen,
)

router = Router()


class PromoFSM(StatesGroup):
    waiting_code = State()


def main_reply_kb(is_admin: bool = False) -> ReplyKeyboardMarkup:
    """Расширенная клавиатура (18 кнопок в 3 колонки)."""
    rows = [
        [KeyboardButton(text="⚔️ Карты"),      KeyboardButton(text="♾ Endless"),    KeyboardButton(text="🎲 Summon")],
        [KeyboardButton(text="🐻 Инвентарь"),  KeyboardButton(text="🔮 Энчанты"),   KeyboardButton(text="🎁 Подарки")],
        [KeyboardButton(text="🎟 Season Pass"),KeyboardButton(text="🎉 Playtime"),  KeyboardButton(text="📋 Квесты")],
        [KeyboardButton(text="🛒 Магазин"),    KeyboardButton(text="🏰 Кланы"),     KeyboardButton(text="🏆 Топы")],
        [KeyboardButton(text="🤝 Трейд"),      KeyboardButton(text="📖 Индекс"),    KeyboardButton(text="💤 AFK Area")],
        [KeyboardButton(text="🔥 Daily"),      KeyboardButton(text="👥 Рефералы"),  KeyboardButton(text="👤 Профиль")],
    ]
    if is_admin:
        rows.append([KeyboardButton(text="⚙️ Админка")])
    return ReplyKeyboardMarkup(keyboard=rows, resize_keyboard=True, input_field_placeholder="Legacy FNTD — Season 1")


def _server_banner_blocks() -> List[Dict[str, Any]]:
    srv = get_server_boosts()
    tags: List[str] = []
    if srv["luck"] > 1.0:
        tags.append(f"🍀 Luck x{srv['luck']:g} ({fmt_left(srv['luck_left'])})")
    if srv["tokens"] > 1.0:
        tags.append(f"🪙 Tokens x{srv['tokens']:g} ({fmt_left(srv['tokens_left'])})")
    if srv["souls"] > 1.0:
        tags.append(f"👻 Souls x{srv['souls']:g} ({fmt_left(srv['souls_left'])})")
    if srv["xp"] > 1.0:
        tags.append(f"📘 Pass XP x{srv['xp']:g} ({fmt_left(srv['xp_left'])})")
    if not tags:
        return []
    return [blk_paragraph(rt_bold("Активно: "), " | ".join(tags))]


def _display_name_with_tags(u: Dict[str, Any]) -> str:
    gps = set(parse_json_list(u.get("gamepasses_json")))
    parts: List[str] = []
    if "vip" in gps:
        parts.append("[VIP]")
    if u.get("active_title"):
        parts.append(str(u["active_title"]))
    parts.append(str(u.get("full_name") or u["user_id"]))
    return " ".join(parts)


def _cleanup_stale_battle(uid: int) -> None:
    """Сбрасывает зависшую сессию боя (если цикл не тикал >15с — фикс залипания кнопки Играть)."""
    st = ACTIVE_BATTLES.get(uid)
    if not st:
        return
    if st.get("status") not in ("active", "checkpoint"):
        ACTIVE_BATTLES.pop(uid, None)
        return
    if st.get("status") == "active" and (time.monotonic() - float(st.get("last_tick_at") or 0.0)) > 15.0:
        st["running"] = False


# -------------------- 🛡 АНТИ-АВТОКЛИКЕР --------------------

async def render_macro_screen(target: Union[Message, CallbackQuery], uid: int, note: str = "") -> None:
    ch = get_macro_challenge(uid)
    if not ch:
        await render_play_hub(target, uid, "g1")
        return
    btns = [btn_cb(lbl, f"macro:pick:{k}", style="primary") for k, lbl in ch["choices"]]
    blocks: List[Dict[str, Any]] = [
        blk_paragraph(rt_bold("🛡 Проверка анти-автокликера")),
        blk_paragraph(f"Нажмите кнопку: {ch['answer_lbl']}, чтобы продолжить."),
    ]
    if note:
        blocks.append(blk_paragraph(rt_italic(note)))
    blocks.append(blk_buttons(btns))
    await send_rich_screen(target, blocks)


@router.callback_query(F.data.startswith("macro:pick:"))
async def cb_macro_pick(cb: CallbackQuery) -> None:
    uid = cb.from_user.id
    touch_player(uid)
    ok, msg = solve_macro_challenge(uid, cb.data.split(":")[2])
    await cb.answer(msg, show_alert=not ok)
    if ok:
        await render_play_hub(cb, uid, "g1")
    else:
        await render_macro_screen(cb, uid, note=msg)


# -------------------- /start --------------------

@router.message(CommandStart())
async def cmd_start(m: Message, state: FSMContext) -> None:
    await state.clear()
    uid = m.from_user.id
    touch_player(uid)
    u, is_new = await db.ensure_user(uid, m.from_user.username or "", m.from_user.full_name or "")
    await db.inc_setting("visits", 1)
    await db.get_playtime_state(uid)
    await db.deduplicate_user_deck(uid)

    ref_note = ""
    parts = (m.text or "").split(maxsplit=1)
    if is_new and len(parts) == 2 and parts[1].strip().startswith("ref_"):
        raw_rid = parts[1].strip()[4:]
        if raw_rid.isdigit() and await db.register_referral(uid, int(raw_rid)):
            ref_note = "\n🤝 Вы пришли по приглашению! Выиграйте 3 катки и получите +300 Tokens и +2 Souls."

    is_adm = await db.is_admin(uid)
    deck = await db.get_units(uid, only_deck=True)
    d_sum = calc_deck_summary(deck)
    strk = await db.get_daily_streak_info(uid)
    bp_lvl = min(30, int(u.get("bp_xp") or 0) // 80)

    blocks = [
        *_server_banner_blocks(),
        blk_paragraph(rt_bold(f"🐻 Legacy Five Nights TD ({config.BOT_VERSION} — {config.SEASON_NAME})")),
        blk_paragraph(
            _display_name_with_tags(u)
            + ("\nВыданы стартовые Freddy и Chica, 300 Tokens, 3 Souls и значок Join The Game." if is_new else "")
            + ref_note
        ),
        blk_table([
            [rt_bold("Баланс"), f"🪙 {int(u['tokens']):,} Tokens | 👻 {int(u['souls']):,} Souls"],
            [rt_bold("Колода"), f"{d_sum['count']}/{config.DECK_SIZE} уник. юнитов | ⚡ {fmt_num(d_sum['total_dps'])} DPS"],
            [rt_bold("Прогресс"), f"🏆 {int(u['wins'])} побед | 🎟 Pass: Ур. {bp_lvl}/30"],
            [rt_bold("Endless"), f"Endless 1: W{int(u['endless1_best'])} | Endless 2: W{int(u['endless2_best'])}"],
        ]),
        blk_buttons([
            btn_cb("⚔️ Карты (1-2)", "play:tab:g1", style="success"),
            btn_cb("♾ Endless", "play:tab:endless", style="danger"),
            btn_cb("🎲 Summon", "sum:home", style="primary"),
        ]),
        blk_buttons([
            btn_cb("🎉 Playtime", "ptg:home", style="success"),
            btn_cb(f"🔥 Вход{' ●' if strk['can_claim'] else ''}", "strk:home", style="danger" if strk["can_claim"] else None),
            btn_cb("📰 Обновления", "ulog:list"),
        ]),
    ]
    await send_rich_screen(m, blocks, reply_kb=main_reply_kb(is_adm), force_new=True)


# -------------------- ⚔️ ХАБ ИГРЫ (GAME 1, GAME 2, ENDLESS 1-2, AFK AREA) --------------------

async def render_play_hub(target: Union[Message, CallbackQuery], uid: int, tab: str = "g1") -> None:
    if get_macro_challenge(uid):
        await render_macro_screen(target, uid)
        return
    _cleanup_stale_battle(uid)
    if uid in ACTIVE_BATTLES and ACTIVE_BATTLES[uid]["status"] in ("active", "checkpoint"):
        await _render_live_battle_frame(target, uid)
        return
    if tab not in ("g1", "g2", "endless", "afk"):
        tab = "g1"

    u = await db.get_user(uid)
    unlocked = set(parse_json_list(u.get("unlocked_maps_json")))
    deck = await db.get_units(uid, only_deck=True)
    d_sum = calc_deck_summary(deck)
    cd_left = get_battle_cd_left(uid)

    blocks: List[Dict[str, Any]] = [
        *_server_banner_blocks(),
        blk_paragraph(rt_bold("⚔️ Выбор режима | Legacy FNTD")),
        blk_paragraph(
            f"Колода: {d_sum['count']}/{config.DECK_SIZE} (⚡ {fmt_num(d_sum['total_dps'])} DPS"
            + (f", Бустер +{d_sum['booster_pct']:g}%" if d_sum["booster_pct"] > 0 else "")
            + ")"
            + (f" | КД: {cd_left:.1f}с" if cd_left > 0.1 else "")
        ),
        blk_buttons([
            btn_cb("Game 1 (1.1-1.6)", "play:tab:g1", style="primary" if tab == "g1" else None),
            btn_cb("Game 2 (2.1-2.6)", "play:tab:g2", style="primary" if tab == "g2" else None),
        ]),
        blk_buttons([
            btn_cb("♾ Endless 1-2", "play:tab:endless", style="danger" if tab == "endless" else None),
            btn_cb("💤 AFK Area", "play:tab:afk", style="success" if tab == "afk" else None),
        ]),
    ]

    if tab in ("g1", "g2"):
        g_num = 1 if tab == "g1" else 2
        g_maps = [m for m in MAPS if int(m["game"]) == g_num]
        t_rows = []
        btn_rows: List[Dict[str, Any]] = []
        buf: List[Dict[str, Any]] = []
        for mp in g_maps:
            mid = mp["id"]
            ok = mid in unlocked
            t_rows.append([
                rt_bold(f"{mid} ({mp['speed']})"),
                mp["boss"],
                f"{mp['tokens']}🪙" if ok else "🔒 Закрыта",
            ])
            buf.append(btn_cb(f"{'' if ok else '🔒 '}{mid}", f"play:map:{mid}", style="success" if ok else "danger"))
            if len(buf) == 3:
                btn_rows.append(blk_buttons(buf))
                buf = []
        if buf:
            btn_rows.append(blk_buttons(buf))
        blocks.append(blk_table(t_rows, headers=["Карта", "Босс", "База"]))
        blocks.extend(btn_rows)

    elif tab == "endless":
        has_g2 = "2.1" in unlocked
        blocks.append(blk_table([
            [rt_bold("♾ Endless 1"), f"Рекорд: W{int(u['endless1_best'])}", "Чекпоинт каждые 10 волн"],
            [rt_bold("♾ Endless 2"), f"Рекорд: W{int(u['endless2_best'])}", "+25% Tokens, шанс Puppet Present" if has_g2 else "🔒 Откройте 2.1"],
        ], headers=["Режим", "Рекорд", "Особенности"]))
        blocks.append(blk_buttons([
            btn_cb("▶️ Старт Endless 1", "play:end:1", style="success"),
            btn_cb("▶️ Старт Endless 2" if has_g2 else "🔒 Endless 2", "play:end:2", style="danger" if has_g2 else None),
        ]))

    else:
        afk_ts = int(u.get("afk_started_at") or 0)
        if afk_ts > 0:
            el = max(0, int(time.time()) - afk_ts)
            capped = min(el, int(config.AFK_MAX_MINUTES) * 60)
            blocks.append(blk_table([
                [rt_bold("Статус AFK Area"), f"🟢 Активен ({fmt_left(capped)} / {config.AFK_MAX_MINUTES}м)"],
                [rt_bold("Доход"), "22 Tokens/мин | 1 Soul каждые 20м"],
                [rt_bold("Бонусы времени"), "60м -> 1x Rare Present | 120м -> Epic / Exclusive Present"],
            ]))
            blocks.append(blk_buttons([
                btn_cb("🎁 Забрать AFK лут", "afk:claim", style="success"),
                btn_cb("🔄 Обновить", "play:tab:afk"),
            ]))
        else:
            blocks.append(blk_table([
                [rt_bold("Статус AFK Area"), "⚪️ Не запущен"],
                [rt_bold("Доход (до 120 мин)"), "22 Tokens/мин (2 640🪙 за 2ч) + 1 Soul / 20м (6👻 за 2ч)"],
                [rt_bold("Подарки"), "60м: Rare Present | 120м: Epic Present (15% Ex1 Present)"],
            ]))
            blocks.append(blk_buttons([btn_cb("💤 Войти в AFK Area", "afk:start", style="success")]))

    blocks.append(blk_buttons([btn_cb("🐻 Колода", "inv:f:deck:0"), btn_cb("🎲 Summon", "sum:home")]))
    await send_rich_screen(target, blocks)


async def render_map_difficulty(target: Union[Message, CallbackQuery], uid: int, map_id: str) -> None:
    mp = MAP_BY_ID.get(map_id)
    if not mp:
        await render_play_hub(target, uid, "g1")
        return
    u = await db.get_user(uid)
    unlocked = set(parse_json_list(u.get("unlocked_maps_json")))
    if map_id not in unlocked:
        await send_rich_screen(target, [
            blk_paragraph(rt_bold(f"🔒 Карта {map_id} закрыта")),
            blk_paragraph("Пройдите предыдущую карту на любой сложности, чтобы открыть эту."),
            blk_buttons([btn_cb("Назад", f"play:tab:g{mp['game']}", style="primary")]),
        ])
        return

    t_rows = []
    btns: List[Dict[str, Any]] = []
    for dk in DIFF_ORDER:
        d = DIFFICULTIES[dk]
        t_rew = int(round(mp["tokens"] * d["rew_m"]))
        extra_s = "Souls + Presents" if dk in ("impossible", "nightmare") else f"+{d['crowns']}👑"
        t_rows.append([rt_bold(f"{d['ico']} {d['name']}"), f"~{t_rew}🪙", extra_s])
        btns.append(btn_cb(f"{d['ico']} {d['name']}", f"play:go:{map_id}:{dk}", style="danger" if dk == "nightmare" else "primary"))

    has_fast = int(u.get("wins") or 0) >= 1
    spd_hint = "Скорость 1.5x разблокирована." if has_fast else "Скорость 1.5x откроется после 1 победы."
    await send_rich_screen(target, [
        blk_paragraph(rt_bold(f"🗺 {mp['id']} {mp['name']} | Босс: {mp['boss']}")),
        blk_paragraph(rt_italic(f"3 динамичные волны (Волна 1 -> Волна 2 -> Босс). {spd_hint}")),
        blk_table(t_rows, headers=["Сложность", "Награда", "Бонусы"]),
        blk_buttons(btns[:3]),
        blk_buttons(btns[3:]),
        blk_buttons([btn_cb("Назад", f"play:tab:g{mp['game']}")]),
    ])


# -------------------- ПОНЯТНЫЙ ЖИВОЙ АВТО-БОЙ (БЕЗ СКИПА, ТОЛЬКО 1x / 1.5x) --------------------

def _build_live_battle_blocks(st: Dict[str, Any], can_fast: bool) -> List[Dict[str, Any]]:
    mode = st["mode"]
    w_lbl = f"Волна {st['wave']}/{st['max_waves']}" if mode == "story" else f"Endless Волна {st['wave']}"
    fast = bool(st.get("fast_mode")) and can_fast
    spd_lbl = "1.5x" if fast else "1x"

    alive_e = [e for e in st["enemies"] if e["hp"] > 0]
    alive_e.sort(key=lambda e: float(e["dist"]))
    nearest_dist = float(alive_e[0]["dist"]) if alive_e else 999.0

    e_lines: List[str] = []
    for e in alive_e[:5]:
        fx = ("🔥" if e.get("burn") else "") + ("❄️" if e.get("slow") else "") + ("⚡" if e.get("stun") else "")
        b_tag = "👑 " if e.get("is_boss") else ""
        e_lines.append(
            f"• {b_tag}{e['name'][:17]}{fx}  {make_hp_bar(e['hp'], e['max_hp'], 5)}  {fmt_num(e['hp'])} HP · {e['dist']:.1f}м"
        )
    if not e_lines:
        e_lines.append("• Волна зачищена!")

    tot_dps = 0.0
    tw_lines: List[str] = []
    for tw in st["towers"]:
        tot_dps += float(tw["dps"])
        if tw["atk_type"] == "Booster":
            tw_lines.append(f"• 📡 {tw['name']} — +{tw['boost_pct']:g}% DMG отряду")
            continue
        in_rng = nearest_dist <= float(tw["range"]) + 0.01
        if not in_rng:
            state_s = f"👁 ждёт (R:{tw['range']:g}м)"
        elif float(tw["cd_left"]) <= 0.15:
            state_s = "🟢 бьёт"
        else:
            state_s = f"⏳ {tw['cd_left']:.1f}с"
        tw_lines.append(f"• {tw['name']} ({tw['atk_type']}, {fmt_num(tw['dps'])} DPS) — {state_s}")

    blocks: List[Dict[str, Any]] = [
        blk_paragraph(rt_bold(f"⚔️ {st['title']} • {w_lbl}")),
        blk_paragraph(
            f"🛡 База: {make_hp_bar(st['base_hp'], st['max_base_hp'], 6)} {st['base_hp']}/{st['max_base_hp']} HP  |  ⏱ {st['elapsed']:.0f}с  |  ⚡ {spd_lbl}"
        ),
        blk_paragraph(rt_bold("👾 Враги (дист. до Базы):\n"), "\n".join(e_lines)),
        blk_paragraph(rt_bold(f"🐻 Отряд (⚡ {fmt_num(tot_dps)} DPS):\n"), "\n".join(tw_lines)),
        blk_paragraph(rt_italic(str(st.get("last_summary") or ""))),
    ]

    if st["status"] == "checkpoint":
        blocks.append(blk_paragraph(
            rt_bold("🏁 Чекпоинт Endless: "),
            f"накоплено {st['acc_tokens']:,} Tokens, {st['acc_souls']} Souls, {len(st['acc_presents'])} подарков.",
        ))
        blocks.append(blk_buttons([
            btn_cb("💰 Забрать 100% лута", "btl:cashout", style="success"),
            btn_cb(f"🔥 На Волну {st['wave'] + 1}", "btl:cont", style="danger"),
        ]))
    else:
        spd_btn = (
            btn_cb(f"⚡ Скорость: {spd_lbl}", "btl:spd", style="success" if fast else "primary")
            if can_fast else
            btn_cb("🔒 1.5x (1 победа)", "btl:spd")
        )
        row_ctrl = [spd_btn, btn_cb("🏳️ Выйти", "btl:quit")]
        if not st.get("running"):
            row_ctrl.insert(0, btn_cb("▶️ Продолжить", "btl:resume", style="success"))
        blocks.append(blk_buttons(row_ctrl))
    return blocks


async def _render_live_battle_frame(target: Union[Message, CallbackQuery], uid: int) -> None:
    st = ACTIVE_BATTLES.get(uid)
    if not st:
        return
    u = await db.get_user(uid)
    can_fast = bool(u and int(u.get("wins") or 0) >= 1)
    await send_rich_screen(target, _build_live_battle_blocks(st, can_fast))


async def _render_battle_finish(
    target: Union[Message, CallbackQuery],
    uid: int,
    st: Dict[str, Any],
    res: Dict[str, Any],
    bot: Optional[Bot] = None,
) -> None:
    if st["mode"] == "story":
        won = bool(res["won"])
        title = f"🏆 ПОБЕДА — {st['title']}" if won else f"💀 ПОРАЖЕНИЕ — {st['title']}"
        p_names = ", ".join(PRESENTS[k]["name"] for k in res["presents"] if k in PRESENTS) or "нет"
        rows = [
            [rt_bold("🪙 Tokens / 👻 Souls"), f"+{res['tokens']:,} Tokens | +{res['souls']} Souls"],
            [rt_bold("🎁 Подарки"), p_names],
            [rt_bold("🎟 Season Pass"), f"+{res['bp_xp']} Pass XP"],
        ]
        if res.get("crowns") or res.get("clan_note"):
            c_txt = f"+{res['crowns']} Crowns ({res['clan_note']})" if res.get("crowns") else str(res.get("clan_note"))
            rows.append([rt_bold("👑 Клан"), c_txt])
        if res.get("unlocked_next"):
            rows.append([rt_bold("🗺 Открыта карта"), f"{res['unlocked_next']} {MAP_BY_ID[res['unlocked_next']]['name']}"])
        if res.get("badges"):
            rows.append([rt_bold("🏅 Новое"), "; ".join(res["badges"])])

        if res.get("ref_activated") and bot:
            try:
                await bot.send_message(
                    int(res["ref_activated"]),
                    "🤝 <b>Ваш друг одержал 3 победы!</b> Вам начислено +500 Tokens, +3 Souls и +5% Friends Boost.",
                    parse_mode="HTML",
                )
            except Exception:
                pass

        await send_rich_screen(target, [
            blk_paragraph(rt_bold(title)),
            blk_table(rows),
            blk_buttons([
                btn_cb("🔄 Ещё раз", f"play:go:{st['map_id']}:{st['diff']}", style="success"),
                btn_cb("🗺 К картам", f"play:tab:g{st['game_num']}", style="primary"),
            ]),
        ])
        return

    p_names = ", ".join(PRESENTS[k]["name"] for k in res["presents"] if k in PRESENTS) or "нет"
    status_s = "💰 Выход на чекпоинте (100% лута)" if res["cashout"] else "💀 База разрушена (сохранено 45% лута)"
    rows = [
        [rt_bold("Итог"), status_s],
        [rt_bold("Пройдено волн"), f"{res['waves']}" + (" 🏆 НОВЫЙ РЕКОРД!" if res["new_record"] else "")],
        [rt_bold("🪙 Tokens / 👻 Souls"), f"+{res['tokens']:,} Tokens | +{res['souls']} Souls"],
        [rt_bold("🎁 Подарки"), p_names],
        [rt_bold("🎟 Season Pass"), f"+{res['bp_xp']} Pass XP"],
    ]
    if res.get("crowns") or res.get("clan_note"):
        c_txt = f"+{res['crowns']} Crowns ({res['clan_note']})" if res.get("crowns") else str(res.get("clan_note"))
        rows.append([rt_bold("👑 Клан"), c_txt])

    await send_rich_screen(target, [
        blk_paragraph(rt_bold(f"♾ Завершение {st['title']}")),
        blk_table(rows),
        blk_buttons([
            btn_cb(f"🔄 Снова Endless {st['game_num']}", f"play:end:{st['game_num']}", style="success"),
            btn_cb("⚔️ К режимам", "play:tab:endless", style="primary"),
        ]),
    ])


async def _run_live_battle_task(cb: CallbackQuery, uid: int, bot: Bot) -> None:
    """Плавный быстрый авто-бой (1x = 0.90с/шаг, 1.5x = 0.58с/шаг, без скипа)."""
    st = ACTIVE_BATTLES.get(uid)
    if not st or st.get("running"):
        return
    st["running"] = True
    st["last_tick_at"] = time.monotonic()

    try:
        u = await db.get_user(uid)
        can_fast = bool(u and int(u.get("wins") or 0) >= 1)
        await _render_live_battle_frame(cb, uid)

        while ACTIVE_BATTLES.get(uid) is st and st["status"] == "active":
            if st.get("quit_req"):
                break
            delay = 0.58 if (st.get("fast_mode") and can_fast) else 0.90
            await asyncio.sleep(delay)

            if ACTIVE_BATTLES.get(uid) is not st or st.get("quit_req"):
                break

            step_battle_turn(st)
            if st["status"] == "active":
                await _render_live_battle_frame(cb, uid)

        if ACTIVE_BATTLES.get(uid) is not st:
            return

        if st.get("quit_req"):
            if st["mode"] == "endless" and int(st.get("waves_cleared") or 0) > 0:
                res = await finalize_endless_battle(uid, st, cashout=False)
                await _render_battle_finish(cb, uid, st, res, bot=bot)
            else:
                ACTIVE_BATTLES.pop(uid, None)
                await render_play_hub(cb, uid, "g1")
            return

        if st["status"] == "checkpoint":
            await _render_live_battle_frame(cb, uid)
            return

        if st["status"] in ("won", "lost"):
            if st["mode"] == "story":
                res = await finalize_story_battle(uid, st)
            else:
                res = await finalize_endless_battle(uid, st, cashout=False)
            await _render_battle_finish(cb, uid, st, res, bot=bot)
    finally:
        st["running"] = False


# -------------------- ОБРАБОТЧИКИ ИГРЫ, БОЯ И AFK --------------------

@router.message(F.text.in_({"⚔️ Карты", "⚔️ Играть"}))
@router.message(Command("play", "battle"))
async def msg_play(m: Message, state: FSMContext) -> None:
    await state.clear()
    touch_player(m.from_user.id)
    await db.ensure_user(m.from_user.id, m.from_user.username or "", m.from_user.full_name or "")
    await render_play_hub(m, m.from_user.id, "g1")


@router.message(F.text == "♾ Endless")
@router.message(Command("endless"))
async def msg_endless(m: Message, state: FSMContext) -> None:
    await state.clear()
    touch_player(m.from_user.id)
    await db.ensure_user(m.from_user.id, m.from_user.username or "", m.from_user.full_name or "")
    await render_play_hub(m, m.from_user.id, "endless")


@router.message(F.text == "💤 AFK Area")
@router.message(Command("afk"))
async def cmd_afk(m: Message, state: FSMContext) -> None:
    await state.clear()
    touch_player(m.from_user.id)
    await db.ensure_user(m.from_user.id, m.from_user.username or "", m.from_user.full_name or "")
    await render_play_hub(m, m.from_user.id, "afk")


@router.callback_query(F.data.startswith("play:tab:"))
async def cb_play_tab(cb: CallbackQuery) -> None:
    touch_player(cb.from_user.id)
    await render_play_hub(cb, cb.from_user.id, cb.data.split(":")[2])
    await cb.answer()


@router.callback_query(F.data.startswith("play:map:"))
async def cb_play_map(cb: CallbackQuery) -> None:
    touch_player(cb.from_user.id)
    await render_map_difficulty(cb, cb.from_user.id, cb.data.split(":")[2])
    await cb.answer()


@router.callback_query(F.data.startswith("play:go:"))
async def cb_play_go(cb: CallbackQuery, bot: Bot) -> None:
    uid = cb.from_user.id
    touch_player(uid)
    ok_m, err_m, is_ch = await check_anti_macro(uid, "battle")
    if not ok_m:
        if is_ch:
            await render_macro_screen(cb, uid)
        await cb.answer(err_m, show_alert=False)
        return

    _cleanup_stale_battle(uid)
    if uid in ACTIVE_BATTLES and ACTIVE_BATTLES[uid]["status"] == "active" and ACTIVE_BATTLES[uid].get("running"):
        await cb.answer("Бой уже идёт!", show_alert=False)
        return
    cd = get_battle_cd_left(uid)
    if cd > 0.1:
        await cb.answer(f"Перезарядка между катками: {cd:.1f}с", show_alert=False)
        return

    _, _, map_id, diff = cb.data.split(":")
    u = await db.get_user(uid)
    if map_id not in set(parse_json_list(u.get("unlocked_maps_json"))):
        await cb.answer("Карта ещё закрыта.", show_alert=True)
        return

    await db.deduplicate_user_deck(uid)
    deck = await db.get_units(uid, only_deck=True)
    if not deck:
        await cb.answer("Колода пуста! Поставьте юнитов в Инвентаре.", show_alert=True)
        return

    can_fast = int(u.get("wins") or 0) >= 1
    fast_on = can_fast and (int(u.get("battle_speed") or 1) >= 2)
    create_story_battle(uid, map_id, diff, deck, fast_mode=fast_on)
    await cb.answer("⚔️ Бой начался!")
    asyncio.create_task(_run_live_battle_task(cb, uid, bot))


@router.callback_query(F.data.startswith("play:end:"))
async def cb_play_end(cb: CallbackQuery, bot: Bot) -> None:
    uid = cb.from_user.id
    touch_player(uid)
    ok_m, err_m, is_ch = await check_anti_macro(uid, "endless")
    if not ok_m:
        if is_ch:
            await render_macro_screen(cb, uid)
        await cb.answer(err_m, show_alert=False)
        return

    _cleanup_stale_battle(uid)
    if uid in ACTIVE_BATTLES and ACTIVE_BATTLES[uid]["status"] == "active" and ACTIVE_BATTLES[uid].get("running"):
        await cb.answer("Бой уже идёт!", show_alert=False)
        return
    cd = get_battle_cd_left(uid)
    if cd > 0.1:
        await cb.answer(f"Перезарядка: {cd:.1f}с", show_alert=False)
        return

    g_num = int(cb.data.split(":")[2])
    u = await db.get_user(uid)
    if g_num == 2 and "2.1" not in set(parse_json_list(u.get("unlocked_maps_json"))):
        await cb.answer("Откройте карту 2.1 (пройдите Game 1), чтобы играть в Endless 2.", show_alert=True)
        return

    await db.deduplicate_user_deck(uid)
    deck = await db.get_units(uid, only_deck=True)
    if not deck:
        await cb.answer("Колода пуста!", show_alert=True)
        return

    can_fast = int(u.get("wins") or 0) >= 1
    fast_on = can_fast and (int(u.get("battle_speed") or 1) >= 2)
    create_endless_battle(uid, g_num, deck, fast_mode=fast_on)
    await cb.answer(f"♾ Endless {g_num} начался!")
    asyncio.create_task(_run_live_battle_task(cb, uid, bot))


@router.callback_query(F.data == "btl:spd")
async def cb_btl_spd(cb: CallbackQuery) -> None:
    uid = cb.from_user.id
    touch_player(uid)
    st = ACTIVE_BATTLES.get(uid)
    if not st:
        await cb.answer("Бой не активен.")
        return
    u = await db.get_user(uid)
    if int((u or {}).get("wins") or 0) < 1:
        await cb.answer("🔒 Скорость 1.5x откроется после вашей 1-й победы!", show_alert=True)
        return
    nxt_fast = not bool(st.get("fast_mode"))
    st["fast_mode"] = nxt_fast
    await db.update_user(uid, battle_speed=2 if nxt_fast else 1)
    await cb.answer("⚡ Скорость: 1.5x" if nxt_fast else "⚡ Скорость: 1x")


@router.callback_query(F.data == "btl:resume")
async def cb_btl_resume(cb: CallbackQuery, bot: Bot) -> None:
    uid = cb.from_user.id
    touch_player(uid)
    st = ACTIVE_BATTLES.get(uid)
    if not st or st["status"] != "active":
        await render_play_hub(cb, uid, "g1")
        await cb.answer()
        return
    await cb.answer("▶️ Продолжаем бой!")
    asyncio.create_task(_run_live_battle_task(cb, uid, bot))


@router.callback_query(F.data == "btl:cont")
async def cb_btl_cont(cb: CallbackQuery, bot: Bot) -> None:
    uid = cb.from_user.id
    touch_player(uid)
    if continue_endless_after_checkpoint(uid):
        await cb.answer("🔥 Продолжаем Endless!")
        asyncio.create_task(_run_live_battle_task(cb, uid, bot))
    else:
        await cb.answer("Чекпоинт не найден.")


@router.callback_query(F.data == "btl:cashout")
async def cb_btl_cashout(cb: CallbackQuery) -> None:
    uid = cb.from_user.id
    touch_player(uid)
    st = ACTIVE_BATTLES.get(uid)
    if not st or st["mode"] != "endless":
        await cb.answer("Endless не активен.")
        return
    res = await finalize_endless_battle(uid, st, cashout=True)
    await _render_battle_finish(cb, uid, st, res)
    await cb.answer("💰 100% лута собрано!")


@router.callback_query(F.data == "btl:quit")
async def cb_btl_quit(cb: CallbackQuery) -> None:
    uid = cb.from_user.id
    touch_player(uid)
    st = ACTIVE_BATTLES.get(uid)
    if not st:
        await render_play_hub(cb, uid, "g1")
        await cb.answer()
        return
    st["quit_req"] = True
    if not st.get("running"):
        if st["mode"] == "endless" and int(st.get("waves_cleared") or 0) > 0:
            res = await finalize_endless_battle(uid, st, cashout=False)
            await _render_battle_finish(cb, uid, st, res)
        else:
            ACTIVE_BATTLES.pop(uid, None)
            await render_play_hub(cb, uid, "g1")
    await cb.answer("Выход из боя...")


@router.callback_query(F.data == "afk:start")
async def cb_afk_start(cb: CallbackQuery) -> None:
    uid = cb.from_user.id
    touch_player(uid)
    await db.update_user(uid, afk_started_at=int(time.time()))
    await render_play_hub(cb, uid, "afk")
    await cb.answer("AFK Area запущена (до 120м)!")


@router.callback_query(F.data == "afk:claim")
async def cb_afk_claim(cb: CallbackQuery) -> None:
    uid = cb.from_user.id
    touch_player(uid)
    _, msg = await claim_afk_area(uid)
    await cb.answer(msg, show_alert=True)
    await render_play_hub(cb, uid, "afk")


# -------------------- 👤 ПРОФИЛЬ, 🏅 ЗНАЧКИ, /promo И /updatelog --------------------

async def render_profile_screen(target: Union[Message, CallbackQuery], uid: int) -> None:
    u = await db.get_user(uid)
    all_u = await db.get_units(uid)
    deck = [x for x in all_u if int(x["equip_slot"]) > 0]
    d_sum = calc_deck_summary(deck)
    ref_act = await db.get_ref_active_count(uid)
    bon = get_player_bonuses(u, ref_active=ref_act)
    idx_cnt = len(await db.get_index_entries(uid))
    badges = parse_json_list(u.get("badges_json"))
    clan = await db.get_clan(int(u.get("clan_id") or 0))
    clan_s = f"[{clan['tag']}] {clan['name']}" if clan else "Нет"

    blocks = [
        blk_paragraph(rt_bold(f"👤 {_display_name_with_tags(u)}")),
        blk_table([
            [rt_bold("Баланс"), f"🪙 {int(u['tokens']):,} Tokens | 👻 {int(u['souls']):,} Souls"],
            [rt_bold("Колода / Инвентарь"), f"⚡ {fmt_num(d_sum['total_dps'])} DPS | {len(all_u)}/{bon['inv_cap']} юнитов"],
            [rt_bold("Победы / Nightmare"), f"🏆 {int(u['wins'])} | 🔴 {int(u['nm_wins'])}"],
            [rt_bold("Endless 1 / 2"), f"W{int(u['endless1_best'])} | W{int(u['endless2_best'])}"],
            [rt_bold("Клан / Значки / Индекс"), f"{clan_s} | 🏅 {len(badges)}/{len(BADGES)} | 📖 {idx_cnt}"],
            [rt_bold("Pity / Друзья"), f"Secret Pity: {int(u['pity_secret'])}/{config.SECRET_PITY_MAX} | Friends +{bon['friends_pct']}%"],
        ]),
        blk_buttons([
            btn_cb("🏅 Значки", "prof:badges", style="primary"),
            btn_cb("🎟 Промокод", "promo:ask", style="success"),
            btn_cb("📰 Обновления", "ulog:list"),
        ]),
    ]
    await send_rich_screen(target, blocks)


async def render_badges_screen(target: Union[Message, CallbackQuery], uid: int) -> None:
    u = await db.get_user(uid)
    have = set(parse_json_list(u.get("badges_json")))
    rows = []
    for b in BADGES:
        st = "✅ Получен" if b["id"] in have else "🔒 Закрыт"
        rew = f"+{b['tokens']}🪙 +{b['souls']}👻" + (f" +🎁" if b.get("present") else "")
        rows.append([rt_bold(b["name"]), b["desc"], f"{st} ({rew})"])
    await send_rich_screen(target, [
        blk_paragraph(rt_bold(f"🏅 Значки Legacy FNTD ({len(have)}/{len(BADGES)})")),
        blk_table(rows, headers=["Значок", "Условие", "Статус"]),
        blk_buttons([btn_cb("Назад в Профиль", "prof:home", style="primary")]),
    ])


async def render_update_logs_list(target: Union[Message, CallbackQuery]) -> None:
    logs = await db.list_update_logs()
    t_rows, btn_rows, buf = [], [], []
    for row in logs[:12]:
        t_rows.append([rt_bold(str(row["version"])), str(row["title"])[:38]])
        buf.append(btn_cb(str(row["version"]), f"ulog:v:{row['id']}", style="primary"))
        if len(buf) == 3:
            btn_rows.append(blk_buttons(buf))
            buf = []
    if buf:
        btn_rows.append(blk_buttons(buf))
    await send_rich_screen(target, [
        blk_paragraph(rt_bold(f"📰 История обновлений ({config.BOT_VERSION})")),
        blk_table(t_rows or [["-", "Пусто"]], headers=["Версия", "Описание"]),
        *btn_rows,
        blk_buttons([btn_cb("Профиль", "prof:home"), btn_cb("⚔️ Карты", "play:tab:g1")]),
    ])


@router.message(F.text == "👤 Профиль")
@router.message(Command("profile"))
async def msg_profile(m: Message, state: FSMContext) -> None:
    await state.clear()
    touch_player(m.from_user.id)
    await db.ensure_user(m.from_user.id, m.from_user.username or "", m.from_user.full_name or "")
    await render_profile_screen(m, m.from_user.id)


@router.callback_query(F.data == "prof:home")
async def cb_prof_home(cb: CallbackQuery) -> None:
    touch_player(cb.from_user.id)
    await render_profile_screen(cb, cb.from_user.id)
    await cb.answer()


@router.callback_query(F.data == "prof:badges")
async def cb_prof_badges(cb: CallbackQuery) -> None:
    touch_player(cb.from_user.id)
    await render_badges_screen(cb, cb.from_user.id)
    await cb.answer()


@router.message(Command("updatelog", "updates"))
async def cmd_updatelog(m: Message, state: FSMContext) -> None:
    await state.clear()
    touch_player(m.from_user.id)
    await db.ensure_user(m.from_user.id, m.from_user.username or "", m.from_user.full_name or "")
    await render_update_logs_list(m)


@router.callback_query(F.data == "ulog:list")
async def cb_ulog_list(cb: CallbackQuery) -> None:
    touch_player(cb.from_user.id)
    await render_update_logs_list(cb)
    await cb.answer()


@router.callback_query(F.data.startswith("ulog:v:"))
async def cb_ulog_v(cb: CallbackQuery) -> None:
    touch_player(cb.from_user.id)
    row = await db.get_update_log(int(cb.data.split(":")[2]))
    if not row:
        await render_update_logs_list(cb)
        await cb.answer()
        return
    dt = datetime.fromtimestamp(int(row["created_at"])).strftime("%d.%m.%Y") if row.get("created_at") else ""
    await send_rich_screen(cb, [
        blk_paragraph(rt_bold(f"📰 {row['version']} — {row['title']}")),
        blk_paragraph(rt_italic(dt)) if dt else blk_paragraph(""),
        blk_paragraph(str(row["body"])),
        blk_buttons([btn_cb("Все версии", "ulog:list", style="primary"), btn_cb("⚔️ Карты", "play:tab:g1")]),
    ])
    await cb.answer()


@router.callback_query(F.data == "promo:ask")
async def cb_promo_ask(cb: CallbackQuery, state: FSMContext) -> None:
    touch_player(cb.from_user.id)
    await state.set_state(PromoFSM.waiting_code)
    await cb.message.answer("🎟 Введите промокод (например: <code>RELEASE</code>, <code>TAKEDOWN</code>, <code>5KCCU</code>, <code>OG</code>):", parse_mode="HTML")
    await cb.answer()


@router.message(Command("promo", "code"))
async def cmd_promo(m: Message, state: FSMContext) -> None:
    await state.clear()
    touch_player(m.from_user.id)
    await db.ensure_user(m.from_user.id, m.from_user.username or "", m.from_user.full_name or "")
    parts = (m.text or "").split(maxsplit=1)
    if len(parts) < 2:
        await state.set_state(PromoFSM.waiting_code)
        await m.answer("🎟 Введите промокод (например: <code>RELEASE</code>):", parse_mode="HTML")
        return
    _, msg = await db.redeem_promo(m.from_user.id, parts[1])
    await m.answer(msg)


@router.message(PromoFSM.waiting_code)
async def fsm_promo_code(m: Message, state: FSMContext) -> None:
    await state.clear()
    _, msg = await db.redeem_promo(m.from_user.id, m.text or "")
    await m.answer(msg)
