"""Инвентарь, Колода (5 слотов), Энчанты до Shadow, 11 Подарков + 4 Remnants, Индекс и фото-карточки."""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Union

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

import config
from data_fntd import (
    ATK_TYPE_LABELS,
    ENCHANTS,
    EXCLUSIVE_1_REQUIRED,
    PRESENTS,
    RARITIES,
    REMNANTS,
    UNITS,
    fmt_num,
)
from database import db
from engine import (
    calc_deck_summary,
    calc_unit_stats,
    equip_best_deck,
    fmt_unit_label,
    get_deck_booster_pct,
    get_player_bonuses,
    open_present_or_remnant,
    roll_unit_enchant,
    touch_player,
)
from rich_ui import (
    blk_buttons,
    blk_paragraph,
    blk_table,
    btn_cb,
    esc,
    rt_bold,
    rt_italic,
    send_photo_or_rich,
    send_rich_screen,
)

router = Router()


# -------------------- 🐻 ИНВЕНТАРЬ И КОЛОДА (5 СЛОТОВ) --------------------

async def render_inventory(target: Union[Message, CallbackQuery], uid: int, flt: str = "all", page: int = 0) -> None:
    if flt not in ("all", "deck", "rare", "shiny"):
        flt = "all"
    u = await db.get_user(uid)
    bon = get_player_bonuses(u)
    all_u = await db.get_units(uid)
    deck = [x for x in all_u if int(x["equip_slot"]) > 0]
    d_sum = calc_deck_summary(deck)
    bp = float(d_sum["booster_pct"])

    filtered = list(all_u)
    if flt == "deck":
        filtered = list(deck)
    elif flt == "rare":
        filtered = [x for x in all_u if UNITS.get(x["unit_id"], {}).get("rar") in ("secret", "nightmare")]
    elif flt == "shiny":
        filtered = [x for x in all_u if int(x.get("is_shiny") or 0) == 1]

    filtered.sort(key=lambda x: (int(x["equip_slot"]) > 0, calc_unit_stats(x, bp)["dps"], int(x["level"])), reverse=True)
    per = 7
    tp = max(1, (len(filtered) + per - 1) // per)
    page = max(0, min(page, tp - 1))
    chunk = filtered[page * per : (page + 1) * per]

    t_rows = []
    btn_rows: List[Dict[str, Any]] = []
    buf: List[Dict[str, Any]] = []
    for row in chunk:
        st = calc_unit_stats(row, bp)
        sl = int(row["equip_slot"])
        sl_s = f"Слот {sl}" if sl > 0 else ("🔒" if row["is_locked"] else "-")
        stat_s = f"+{st['boost_pct']:g}% DMG" if st["atk_type"] == "Booster" else f"{fmt_num(st['dps'])} DPS ({st['cd']}с)"
        t_rows.append([rt_bold(fmt_unit_label(row)), stat_s, sl_s])
        buf.append(btn_cb(fmt_unit_label(row, short=True), f"inv:v:{row['id']}:{flt}:{page}", style="success" if sl > 0 else None))
        if len(buf) == 3:
            btn_rows.append(blk_buttons(buf))
            buf = []
    if buf:
        btn_rows.append(blk_buttons(buf))
    if not t_rows:
        t_rows.append(["Пусто", "-", "-"])

    nav: List[Dict[str, Any]] = []
    if page > 0:
        nav.append(btn_cb("⬅️", f"inv:f:{flt}:{page - 1}"))
    nav.append(btn_cb(f"{page + 1}/{tp}", "noop"))
    if page < tp - 1:
        nav.append(btn_cb("➡️", f"inv:f:{flt}:{page + 1}"))

    await send_rich_screen(target, [
        blk_paragraph(rt_bold(f"🐻 Инвентарь ({len(all_u)}/{bon['inv_cap']})")),
        blk_paragraph(
            f"Колода: {d_sum['count']}/{config.DECK_SIZE} | ⚡ {fmt_num(d_sum['total_dps'])} DPS"
            + (f" (Endo +{bp:g}%)" if bp > 0 else "")
        ),
        blk_buttons([
            btn_cb("Все", "inv:f:all:0", style="primary" if flt == "all" else None),
            btn_cb("Колода", "inv:f:deck:0", style="success" if flt == "deck" else None),
            btn_cb("Secret/NM", "inv:f:rare:0", style="danger" if flt == "rare" else None),
            btn_cb("✨ Shiny", "inv:f:shiny:0", style="primary" if flt == "shiny" else None),
        ]),
        blk_table(t_rows, headers=["Юнит", "DPS / КД", "Слот"]),
        *btn_rows,
        blk_buttons(nav),
        blk_buttons([
            btn_cb("⚡ Equip Best", "inv:best", style="success"),
            btn_cb("💰 Продать слабых", "inv:sellweak", style="danger"),
        ]),
        blk_buttons([
            btn_cb("🔮 Энчанты", "ench:p:0", style="primary"),
            btn_cb("📖 Индекс", "idx:0"),
            btn_cb("🎁 Подарки", "pres:home"),
        ]),
    ])


async def render_unit_detail(
    target: Union[Message, CallbackQuery],
    uid: int,
    inst_id: int,
    flt: str = "all",
    back_page: int = 0,
) -> None:
    row = await db.get_unit(uid, inst_id)
    if not row:
        await render_inventory(target, uid, flt, back_page)
        return

    deck = await db.get_units(uid, only_deck=True)
    bp = get_deck_booster_pct(deck)
    st = calc_unit_stats(row, bp)
    m = UNITS[str(row["unit_id"])]
    rm = RARITIES[m["rar"]]
    ek = str(row.get("enchant") or "")
    em = ENCHANTS.get(ek)
    e_txt = f"{em['name']} ({em['desc']})" if em else "Нет"
    sl = int(row["equip_slot"])
    sell_v = int(rm["sell"]) * (3 if row["is_shiny"] else 1)

    stat_line = (
        f"+{st['boost_pct']:g}% DMG всей колоде (Booster)"
        if st["atk_type"] == "Booster"
        else f"{fmt_num(st['dmg'])} DMG / {st['cd']:.2f}с = {fmt_num(st['dps'])} DPS | Range {st['range']:g}"
    )

    ex_line = ""
    if m["rar"] in ("secret", "nightmare") or int(row.get("is_shiny") or 0):
        ex = await db.get_exist_count(str(row["unit_id"]), int(row.get("is_shiny") or 0))
        ex_line = f"Exist: {ex:,} (#{int(row['serial_num']):04d})"

    # Готовим Rich-фоллбэк + HTML-подпись и inline-кнопки для показа с фото!
    t_rows = [
        [rt_bold("Юнит"), fmt_unit_label(row)],
        [rt_bold("Редкость / Тип"), f"{rm['ico']} {rm['name']} | {ATK_TYPE_LABELS[m['atk_type']]}"],
        [rt_bold("Уровень"), f"Lvl {row['level']}/{config.MAX_UNIT_LEVEL} (XP: {row['xp']})"],
        [rt_bold("Статы"), stat_line],
        [rt_bold("Энчант"), e_txt],
        [rt_bold("Источник"), m["source"]],
    ]
    if ex_line:
        t_rows.append([rt_bold("Тираж"), ex_line])

    slot_btns_rich = [
        btn_cb(f"{'• ' if sl == s else ''}Слот {s}", f"inv:slot:{inst_id}:{s}:{flt}:{back_page}", style="success" if sl == s else "primary")
        for s in range(1, config.DECK_SIZE + 1)
    ]
    act_rich: List[Dict[str, Any]] = []
    if sl > 0:
        act_rich.append(btn_cb("➖ Снять", f"inv:slot:{inst_id}:0:{flt}:{back_page}"))
    if st["atk_type"] != "Booster":
        act_rich.append(btn_cb("🔮 Энчант (1👻)", f"ench:v:{inst_id}", style="primary"))
    act_rich.append(btn_cb("🔓" if row["is_locked"] else "🔒 Замок", f"inv:lck:{inst_id}:{flt}:{back_page}"))

    blocks_fb = [
        blk_paragraph(rt_bold(f"🐻 {m['name']}")),
        blk_table(t_rows),
        blk_buttons(slot_btns_rich[:3]),
        blk_buttons(slot_btns_rich[3:]),
        blk_buttons(act_rich),
    ]
    if sl == 0 and not row["is_locked"]:
        blocks_fb.append(blk_buttons([btn_cb(f"💰 Продать (+{sell_v}🪙)", f"inv:sell:{inst_id}:{flt}:{back_page}", style="danger")]))
    blocks_fb.append(blk_buttons([btn_cb("Назад в Инвентарь", f"inv:f:{flt}:{back_page}")]))

    photo_id = db.get_photo_id(f"unit:{row['unit_id']}")
    if not photo_id:
        await send_rich_screen(target, blocks_fb)
        return

    cap = (
        f"<b>{esc(fmt_unit_label(row))}</b>\n"
        f"• Редкость: {rm['ico']} {rm['name']} | {ATK_TYPE_LABELS[m['atk_type']]}\n"
        f"• Уровень: <b>{row['level']}/{config.MAX_UNIT_LEVEL}</b>\n"
        f"• Статы: <b>{esc(stat_line)}</b>\n"
        f"• Энчант: <b>{esc(e_txt)}</b>\n"
        + (f"• Тираж: {esc(ex_line)}\n" if ex_line else "")
        + f"• Источник: <i>{esc(m['source'])}</i>"
    )
    kb_rows: List[List[InlineKeyboardButton]] = [
        [InlineKeyboardButton(text=f"{'• ' if sl == s else ''}Слот {s}", callback_data=f"inv:slot:{inst_id}:{s}:{flt}:{back_page}") for s in range(1, 4)],
        [InlineKeyboardButton(text=f"{'• ' if sl == s else ''}Слот {s}", callback_data=f"inv:slot:{inst_id}:{s}:{flt}:{back_page}") for s in range(4, 6)],
    ]
    r_act: List[InlineKeyboardButton] = []
    if sl > 0:
        r_act.append(InlineKeyboardButton(text="➖ Снять", callback_data=f"inv:slot:{inst_id}:0:{flt}:{back_page}"))
    if st["atk_type"] != "Booster":
        r_act.append(InlineKeyboardButton(text="🔮 Энчант (1👻)", callback_data=f"ench:v:{inst_id}"))
    r_act.append(InlineKeyboardButton(text="🔓 Снять 🔒" if row["is_locked"] else "🔒 Замок", callback_data=f"inv:lck:{inst_id}:{flt}:{back_page}"))
    kb_rows.append(r_act)
    if sl == 0 and not row["is_locked"]:
        kb_rows.append([InlineKeyboardButton(text=f"💰 Продать (+{sell_v}🪙)", callback_data=f"inv:sell:{inst_id}:{flt}:{back_page}")])
    kb_rows.append([InlineKeyboardButton(text="🔙 В Инвентарь", callback_data=f"inv:f:{flt}:{back_page}")])

    await send_photo_or_rich(target, photo_id, cap, blocks_fb, InlineKeyboardMarkup(inline_keyboard=kb_rows))


# -------------------- 🔮 ЭНЧАНТЫ ЗА 👻 SOULS (ДО SHADOW 0.1%) --------------------

async def render_enchant_picker(target: Union[Message, CallbackQuery], uid: int, page: int = 0) -> None:
    u = await db.get_user(uid)
    all_u = [x for x in await db.get_units(uid) if UNITS.get(x["unit_id"], {}).get("atk_type") != "Booster"]
    all_u.sort(key=lambda x: (int(x["equip_slot"]) > 0, calc_unit_stats(x)["dps"]), reverse=True)

    per = 7
    tp = max(1, (len(all_u) + per - 1) // per)
    page = max(0, min(page, tp - 1))
    chunk = all_u[page * per : (page + 1) * per]

    t_rows = []
    btn_rows: List[Dict[str, Any]] = []
    buf: List[Dict[str, Any]] = []
    for row in chunk:
        ek = str(row.get("enchant") or "")
        el = ENCHANTS[ek]["name"] if ek in ENCHANTS else "-"
        t_rows.append([rt_bold(fmt_unit_label(row, short=True) + f" L.{row['level']}"), el])
        buf.append(btn_cb(fmt_unit_label(row, short=True), f"ench:v:{row['id']}", style="primary"))
        if len(buf) == 3:
            btn_rows.append(blk_buttons(buf))
            buf = []
    if buf:
        btn_rows.append(blk_buttons(buf))

    nav: List[Dict[str, Any]] = []
    if page > 0:
        nav.append(btn_cb("⬅️", f"ench:p:{page - 1}"))
    nav.append(btn_cb(f"{page + 1}/{tp}", "noop"))
    if page < tp - 1:
        nav.append(btn_cb("➡️", f"ench:p:{page + 1}"))

    await send_rich_screen(target, [
        blk_paragraph(rt_bold(f"🔮 Энчанты | Баланс: 👻 {int(u['souls']):,} Souls (1 Soul/крутка)")),
        blk_table(t_rows or [["Нет юнитов", "-"]], headers=["Юнит", "Энчант"]),
        *btn_rows,
        blk_buttons(nav),
        blk_buttons([btn_cb("📋 Шансы (до Shadow)", "ench:list:0"), btn_cb("🐻 Инвентарь", "inv:f:all:0")]),
    ])


async def render_enchant_unit(
    target: Union[Message, CallbackQuery],
    uid: int,
    inst_id: int,
    last_log: Optional[str] = None,
) -> None:
    u = await db.get_user(uid)
    row = await db.get_unit(uid, inst_id)
    if not row:
        await render_enchant_picker(target, uid, 0)
        return
    st = calc_unit_stats(row)
    ek = str(row.get("enchant") or "")
    em = ENCHANTS.get(ek)
    e_s = f"{em['name']} ({em['desc']})" if em else "Нет"

    blocks: List[Dict[str, Any]] = [blk_paragraph(rt_bold(f"🔮 Энчант | {fmt_unit_label(row)}"))]
    if last_log:
        blocks.append(blk_paragraph(rt_bold(last_log)))
    blocks.append(blk_table([
        [rt_bold("Статы"), f"{fmt_num(st['dmg'])} DMG / {st['cd']:.2f}с = {fmt_num(st['dps'])} DPS | Range {st['range']:g}"],
        [rt_bold("Текущий энчант"), e_s],
        [rt_bold("Баланс Souls"), f"👻 {int(u['souls']):,} (цена крутки: {config.ENCHANT_COST_SOULS} Soul)"],
    ]))
    blocks.append(blk_buttons([
        btn_cb(f"🔮 Крутить энчант ({config.ENCHANT_COST_SOULS}👻)", f"ench:roll:{inst_id}", style="danger"),
    ]))
    blocks.append(blk_buttons([
        btn_cb("📋 Таблица шансов", f"ench:list:{inst_id}"),
        btn_cb("К списку", "ench:p:0"),
    ]))
    await send_rich_screen(target, blocks)


# -------------------- 🎁 ПОДАРКИ (11 PRESENTS) И 4 REMNANTS --------------------

async def render_presents_hub(target: Union[Message, CallbackQuery], uid: int) -> None:
    bag = await db.get_presents(uid)
    have_ex1, sb_cl = await db.get_exclusive1_progress(uid)

    t_rows = []
    btn_rows: List[Dict[str, Any]] = []
    buf: List[Dict[str, Any]] = []
    for key, qty in bag.items():
        if key in PRESENTS:
            meta = PRESENTS[key]
        elif key in REMNANTS:
            meta = REMNANTS[key]
        else:
            continue
        t_rows.append([rt_bold(f"{meta['ico']} {meta['name']}"), f"{qty} шт."])
        buf.append(btn_cb(f"{meta['ico']} {meta['name'][:11]} ({qty})", f"pres:v:{key}", style="primary"))
        if len(buf) == 2:
            btn_rows.append(blk_buttons(buf))
            buf = []
    if buf:
        btn_rows.append(blk_buttons(buf))
    if not t_rows:
        t_rows.append(["Подарков пока нет", "Выбивайте в катках, Pass и Playtime Gifts!"])

    blocks: List[Dict[str, Any]] = [
        blk_paragraph(rt_bold("🎁 Подарки (Presents) и Remnants")),
        blk_paragraph(
            f"Exclusive Present 1: собрано {len(have_ex1)}/{len(EXCLUSIVE_1_REQUIRED)} -> "
            + ("✅ Shadow Bonnie получен" if sb_cl else ("🎁 МОЖНО ЗАБРАТЬ Shadow Bonnie!" if len(have_ex1) == 4 else "🖤 Shadow Bonnie"))
        ),
        blk_table(t_rows, headers=["Предмет", "Кол-во"]),
        *btn_rows,
    ]
    if len(have_ex1) == len(EXCLUSIVE_1_REQUIRED) and not sb_cl:
        blocks.append(blk_buttons([btn_cb("🖤 ЗАБРАТЬ SHADOW BONNIE!", "idx:claim_sb", style="danger")]))
    blocks.append(blk_buttons([
        btn_cb("🎁 Playtime Gifts", "ptg:home", style="success"),
        btn_cb("📖 Индекс", "idx:0"),
        btn_cb("⚔️ Играть", "play:tab:g1"),
    ]))
    await send_rich_screen(target, blocks)


async def render_present_detail(
    target: Union[Message, CallbackQuery],
    uid: int,
    item_key: str,
    last_res: Optional[Dict[str, Any]] = None,
) -> None:
    is_p = item_key in PRESENTS
    meta = PRESENTS.get(item_key) if is_p else REMNANTS.get(item_key)
    if not meta:
        await render_presents_hub(target, uid)
        return

    bag = await db.get_presents(uid)
    qty = bag.get(item_key, 0)
    u = await db.get_user(uid)
    bon = get_player_bonuses(u)

    d_rows = []
    drop_lines = []
    if is_p:
        for uid_k, ch in meta["drops"]:
            um = UNITS[uid_k]
            d_rows.append([rt_bold(f"{RARITIES[um['rar']]['ico']} {um['name']}"), (f"{ch:g}%", "right")])
            drop_lines.append(f"• {RARITIES[um['rar']]['ico']} {um['name']} — {ch:g}%")
    else:
        for uid_k in meta["pool"]:
            um = UNITS[uid_k]
            d_rows.append([rt_bold(f"{RARITIES[um['rar']]['ico']} {um['name']}"), ("равный", "right")])
            drop_lines.append(f"• {RARITIES[um['rar']]['ico']} {um['name']}")

    got_str = ""
    if last_res:
        counts: Dict[str, int] = {}
        for item in last_res["results"]:
            um = UNITS[item["unit_id"]]
            k = f"{RARITIES[um['rar']]['ico']}{'✨' if item['shiny'] else ''} {um['name']}"
            counts[k] = counts.get(k, 0) + 1
        got_str = ", ".join(f"{k} x{v}" for k, v in counts.items())

    blocks_fb: List[Dict[str, Any]] = [
        blk_paragraph(rt_bold(f"{meta['ico']} {meta['name']} (в наличии: {qty} шт.)")),
        blk_table(d_rows, headers=["Возможный юнит", "Шанс"]),
    ]
    if got_str:
        blocks_fb.append(blk_paragraph(rt_bold("Выпало: "), got_str))

    open_rich = []
    if qty >= 1:
        open_rich.append(btn_cb("🎁 Открыть x1", f"pres:open:{item_key}:1", style="success"))
    if qty >= 10 and bon["has_quick_open"]:
        open_rich.append(btn_cb("⚡ Открыть x10", f"pres:open:{item_key}:10", style="danger"))
    if open_rich:
        blocks_fb.append(blk_buttons(open_rich))
    blocks_fb.append(blk_buttons([btn_cb("Назад к подаркам", "pres:home")]))

    photo_id = db.get_photo_id(f"present:{item_key}")
    if not photo_id:
        await send_rich_screen(target, blocks_fb)
        return

    cap = (
        f"<b>{meta['ico']} {esc(meta['name'])}</b> (в наличии: <b>{qty}</b>)\n\n"
        + "\n".join(drop_lines)
        + (f"\n\n🎉 <b>Выпало:</b> {esc(got_str)}" if got_str else "")
    )
    kb_rows: List[List[InlineKeyboardButton]] = []
    if qty >= 1:
        r1 = [InlineKeyboardButton(text="🎁 Открыть x1", callback_data=f"pres:open:{item_key}:1")]
        if qty >= 10 and bon["has_quick_open"]:
            r1.append(InlineKeyboardButton(text="⚡ Открыть x10", callback_data=f"pres:open:{item_key}:10"))
        kb_rows.append(r1)
    kb_rows.append([InlineKeyboardButton(text="🔙 К подаркам", callback_data="pres:home")])
    await send_photo_or_rich(target, photo_id, cap, blocks_fb, InlineKeyboardMarkup(inline_keyboard=kb_rows))


# -------------------- 📖 ИНДЕКС И ЗАБОР 🖤 SHADOW BONNIE --------------------

async def render_index_screen(target: Union[Message, CallbackQuery], uid: int, page: int = 0) -> None:
    idx = await db.get_index_entries(uid)
    have_ex1, sb_cl = await db.get_exclusive1_progress(uid)
    pids = list(UNITS.keys())
    per = 9
    tp = max(1, (len(pids) + per - 1) // per)
    page = max(0, min(page, tp - 1))

    t_rows = []
    for k in pids[page * per : (page + 1) * per]:
        m = UNITS[k]
        marks = f"{'✅' if f'{k}:0' in idx else '⬜'} {'✨' if f'{k}:1' in idx else '⬜'}"
        t_rows.append([rt_bold(f"{RARITIES[m['rar']]['ico']} {m['name']}"), m["atk_type"], marks])

    nav: List[Dict[str, Any]] = []
    if page > 0:
        nav.append(btn_cb("⬅️", f"idx:{page - 1}"))
    nav.append(btn_cb(f"{page + 1}/{tp}", "noop"))
    if page < tp - 1:
        nav.append(btn_cb("➡️", f"idx:{page + 1}"))

    ex_line = f"Exclusive Present 1: {len(have_ex1)}/4 ({', '.join(UNITS[k]['name'] for k in have_ex1) or 'пока нет'})"
    blocks = [
        blk_paragraph(rt_bold(f"📖 Индекс юнитов ({len(idx)} записей)")),
        blk_paragraph(rt_italic(ex_line)),
        blk_table(t_rows, headers=["Юнит", "Класс", "Обыч / Shiny"]),
        blk_buttons(nav),
    ]
    if len(have_ex1) == len(EXCLUSIVE_1_REQUIRED) and not sb_cl:
        blocks.append(blk_buttons([btn_cb("🖤 ЗАБРАТЬ SHADOW BONNIE!", "idx:claim_sb", style="danger")]))
    blocks.append(blk_buttons([btn_cb("🐻 Инвентарь", "inv:f:all:0", style="primary")]))
    await send_rich_screen(target, blocks)


# -------------------- ОБРАБОТЧИКИ --------------------

@router.message(F.text == "🐻 Инвентарь")
@router.message(Command("inv", "units"))
async def msg_inv(m: Message, state: FSMContext) -> None:
    await state.clear()
    touch_player(m.from_user.id)
    await db.ensure_user(m.from_user.id, m.from_user.username or "", m.from_user.full_name or "")
    await render_inventory(m, m.from_user.id, "all", 0)


@router.message(F.text == "🎁 Подарки")
@router.message(Command("presents"))
async def msg_presents(m: Message, state: FSMContext) -> None:
    await state.clear()
    touch_player(m.from_user.id)
    await db.ensure_user(m.from_user.id, m.from_user.username or "", m.from_user.full_name or "")
    await render_presents_hub(m, m.from_user.id)


@router.message(Command("enchant"))
async def cmd_enchant(m: Message, state: FSMContext) -> None:
    await state.clear()
    touch_player(m.from_user.id)
    await db.ensure_user(m.from_user.id, m.from_user.username or "", m.from_user.full_name or "")
    await render_enchant_picker(m, m.from_user.id, 0)


@router.message(Command("index"))
async def cmd_index(m: Message, state: FSMContext) -> None:
    await state.clear()
    touch_player(m.from_user.id)
    await db.ensure_user(m.from_user.id, m.from_user.username or "", m.from_user.full_name or "")
    await render_index_screen(m, m.from_user.id, 0)


@router.callback_query(F.data.startswith("inv:f:"))
async def cb_inv_f(cb: CallbackQuery) -> None:
    touch_player(cb.from_user.id)
    _, _, flt, p_s = cb.data.split(":")
    await render_inventory(cb, cb.from_user.id, flt, int(p_s))
    await cb.answer()


@router.callback_query(F.data == "inv:best")
async def cb_inv_best(cb: CallbackQuery) -> None:
    touch_player(cb.from_user.id)
    cnt, dps = await equip_best_deck(cb.from_user.id)
    await cb.answer(f"Поставлены лучшие {cnt} юнитов ({fmt_num(dps)} DPS)")
    await render_inventory(cb, cb.from_user.id, "deck", 0)


@router.callback_query(F.data == "inv:sellweak")
async def cb_inv_sellweak(cb: CallbackQuery) -> None:
    uid = cb.from_user.id
    touch_player(uid)
    all_u = await db.get_units(uid)
    to_sell = [
        x for x in all_u
        if int(x["equip_slot"]) == 0
        and int(x["is_locked"]) == 0
        and int(x["is_shiny"]) == 0
        and not str(x.get("enchant") or "")
        and UNITS.get(x["unit_id"], {}).get("rar") in ("uncommon", "rare", "epic")
    ]
    if not to_sell:
        await cb.answer("Нет свободных Uncommon/Rare/Epic без чар и Shiny.", show_alert=True)
        return
    tot_t = sum(int(RARITIES[UNITS[x["unit_id"]]["rar"]]["sell"]) for x in to_sell)
    cnt = await db.delete_units(uid, [int(x["id"]) for x in to_sell])
    await db.add_currency(uid, tokens=tot_t)
    await cb.answer(f"Продано {cnt} юнитов: +{tot_t:,} Tokens", show_alert=True)
    await render_inventory(cb, uid, "all", 0)


@router.callback_query(F.data.startswith("inv:v:"))
async def cb_inv_v(cb: CallbackQuery) -> None:
    touch_player(cb.from_user.id)
    _, _, iid_s, flt, p_s = cb.data.split(":")
    await render_unit_detail(cb, cb.from_user.id, int(iid_s), flt, int(p_s))
    await cb.answer()


@router.callback_query(F.data.startswith("inv:slot:"))
async def cb_inv_slot(cb: CallbackQuery) -> None:
    touch_player(cb.from_user.id)
    _, _, iid_s, sl_s, flt, p_s = cb.data.split(":")
    _, msg = await db.set_unit_slot(cb.from_user.id, int(iid_s), int(sl_s))
    await cb.answer(msg)
    await render_unit_detail(cb, cb.from_user.id, int(iid_s), flt, int(p_s))


@router.callback_query(F.data.startswith("inv:lck:"))
async def cb_inv_lck(cb: CallbackQuery) -> None:
    touch_player(cb.from_user.id)
    _, _, iid_s, flt, p_s = cb.data.split(":")
    ok, val = await db.toggle_unit_lock(cb.from_user.id, int(iid_s))
    await cb.answer("Замок включён" if val else "Замок снят" if ok else "Не найден")
    await render_unit_detail(cb, cb.from_user.id, int(iid_s), flt, int(p_s))


@router.callback_query(F.data.startswith("inv:sell:"))
async def cb_inv_sell(cb: CallbackQuery) -> None:
    uid = cb.from_user.id
    touch_player(uid)
    _, _, iid_s, flt, p_s = cb.data.split(":")
    row = await db.get_unit(uid, int(iid_s))
    if not row or int(row["equip_slot"]) > 0 or int(row["is_locked"]) == 1:
        await cb.answer("Нельзя продать юнита из колоды или под замком.", show_alert=True)
        return
    val = int(RARITIES[UNITS[row["unit_id"]]["rar"]]["sell"]) * (3 if row["is_shiny"] else 1)
    if await db.delete_units(uid, [int(iid_s)]):
        await db.add_currency(uid, tokens=val)
        await cb.answer(f"Продано за +{val:,} Tokens")
    await render_inventory(cb, uid, flt, int(p_s))


@router.callback_query(F.data.startswith("ench:p:"))
async def cb_ench_p(cb: CallbackQuery) -> None:
    touch_player(cb.from_user.id)
    await render_enchant_picker(cb, cb.from_user.id, int(cb.data.split(":")[2]))
    await cb.answer()


@router.callback_query(F.data.startswith("ench:v:"))
async def cb_ench_v(cb: CallbackQuery) -> None:
    touch_player(cb.from_user.id)
    await render_enchant_unit(cb, cb.from_user.id, int(cb.data.split(":")[2]))
    await cb.answer()


@router.callback_query(F.data.startswith("ench:roll:"))
async def cb_ench_roll(cb: CallbackQuery) -> None:
    uid = cb.from_user.id
    touch_player(uid)
    iid = int(cb.data.split(":")[2])
    ok, msg, picked = await roll_unit_enchant(uid, iid)
    await cb.answer(msg, show_alert=not ok or picked in ("shadow", "puppets_nightmare"))
    await render_enchant_unit(cb, uid, iid, last_log=msg if ok else None)


@router.callback_query(F.data.startswith("ench:list:"))
async def cb_ench_list(cb: CallbackQuery) -> None:
    touch_player(cb.from_user.id)
    back_id = int(cb.data.split(":")[2])
    rows = [[rt_bold(m["name"]), m["desc"], (f"{m['w']:g}%", "right")] for m in ENCHANTS.values()]
    await send_rich_screen(cb, [
        blk_paragraph(rt_bold("📋 Все энчанты (сумма 100.00%, до Shadow)")),
        blk_table(rows, headers=["Энчант", "Эффект", "Шанс"]),
        blk_buttons([btn_cb("Назад", f"ench:v:{back_id}" if back_id > 0 else "ench:p:0", style="primary")]),
    ])
    await cb.answer()


@router.callback_query(F.data == "pres:home")
async def cb_pres_home(cb: CallbackQuery) -> None:
    touch_player(cb.from_user.id)
    await render_presents_hub(cb, cb.from_user.id)
    await cb.answer()


@router.callback_query(F.data.startswith("pres:v:"))
async def cb_pres_v(cb: CallbackQuery) -> None:
    touch_player(cb.from_user.id)
    await render_present_detail(cb, cb.from_user.id, cb.data.split(":")[2])
    await cb.answer()


@router.callback_query(F.data.startswith("pres:open:"))
async def cb_pres_open(cb: CallbackQuery) -> None:
    uid = cb.from_user.id
    touch_player(uid)
    _, _, key, q_s = cb.data.split(":")
    ok, msg, res = await open_present_or_remnant(uid, key, int(q_s))
    if not ok:
        await cb.answer(msg, show_alert=True)
        return
    alert_s = "🖤 Все 4 юнита Ex1 собраны! Заберите Shadow Bonnie в Индексе!" if res.get("sb_ready") else (
        "🚨 РЕДКИЙ ДРОП!" if res.get("rare_hits") else msg
    )
    await cb.answer(alert_s, show_alert=bool(res.get("rare_hits") or res.get("sb_ready")))
    await render_present_detail(cb, uid, key, last_res=res)


@router.callback_query(F.data == "idx:claim_sb")
async def cb_idx_claim_sb(cb: CallbackQuery) -> None:
    touch_player(cb.from_user.id)
    _, msg = await db.claim_shadow_bonnie(cb.from_user.id)
    await cb.answer(msg, show_alert=True)
    await render_index_screen(cb, cb.from_user.id, 0)


@router.callback_query(F.data.startswith("idx:"))
async def cb_idx(cb: CallbackQuery) -> None:
    touch_player(cb.from_user.id)
    await render_index_screen(cb, cb.from_user.id, int(cb.data.split(":")[1]))
    await cb.answer()
