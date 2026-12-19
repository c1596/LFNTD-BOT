"""Инвентарь по категориям, подробные статистики юнитов, массовая продажа (вкл. Myth/Sec), Энчанты + Авторолл и Подарки."""

from __future__ import annotations

from collections import Counter
from typing import Any, Dict, List, Optional, Tuple, Union

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

import config
from data_fntd import (
    ATK_TYPE_DETAILS,
    ATK_TYPE_LABELS,
    ENCHANT_AUTOROLL_TARGETS,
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
    autoroll_unit_enchant,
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

_INV_CAT_TITLES: Dict[str, str] = {
    "deck":      "⚔️ Колода",
    "all":       "📦 Все юниты",
    "shiny":     "✨ Shiny",
    "nightmare": "🖤 Nightmare",
    "secret":    "🔴 Secret",
    "mythical":  "🟡 Mythical",
    "epic":      "🟣 Epic",
    "rare":      "🔵 Rare",
    "uncommon":  "🟢 Uncommon",
}


# -------------------- 🐻 ИНВЕНТАРЬ ПО КАТЕГОРИЯМ --------------------

async def render_inventory(target: Union[Message, CallbackQuery], uid: int, cat: str = "deck", page: int = 0) -> None:
    if cat not in _INV_CAT_TITLES:
        cat = "all"
    u = await db.get_user(uid)
    bon = get_player_bonuses(u)
    all_u = await db.get_units(uid)
    deck = [x for x in all_u if int(x["equip_slot"]) > 0]
    d_sum = calc_deck_summary(deck)
    bp = float(d_sum["booster_pct"])

    rar_cnt = Counter(UNITS.get(x["unit_id"], {}).get("rar", "uncommon") for x in all_u)
    shiny_cnt = sum(1 for x in all_u if int(x.get("is_shiny") or 0) == 1)

    if cat == "deck":
        filtered = sorted(deck, key=lambda x: int(x["equip_slot"]))
    elif cat == "all":
        filtered = sorted(
            all_u,
            key=lambda x: (RARITIES.get(UNITS[x["unit_id"]]["rar"], RARITIES["uncommon"])["order"], calc_unit_stats(x, bp)["dps"]),
            reverse=True,
        )
    elif cat == "shiny":
        filtered = sorted([x for x in all_u if int(x.get("is_shiny") or 0) == 1], key=lambda x: calc_unit_stats(x, bp)["dps"], reverse=True)
    else:
        filtered = sorted(
            [x for x in all_u if UNITS.get(x["unit_id"], {}).get("rar") == cat],
            key=lambda x: (int(x["equip_slot"]) > 0, calc_unit_stats(x, bp)["dps"]),
            reverse=True,
        )

    per = 6
    tp = max(1, (len(filtered) + per - 1) // per)
    page = max(0, min(page, tp - 1))
    chunk = filtered[page * per : (page + 1) * per]

    t_rows, btn_rows, buf = [], [], []
    for row in chunk:
        st = calc_unit_stats(row, bp)
        sl = int(row["equip_slot"])
        sl_s = f"Слот {sl}" if sl > 0 else ("🔒" if row["is_locked"] else "-")
        stat_s = (
            f"+{st['boost_pct']:g}% DMG (Booster)"
            if st["atk_type"] == "Booster"
            else f"{fmt_num(st['dps'])} DPS · КД {st['cd']}с · R:{st['range']:g}м"
        )
        t_rows.append([rt_bold(fmt_unit_label(row)), stat_s, sl_s])
        buf.append(btn_cb(fmt_unit_label(row, short=True), f"inv:v:{row['id']}:{cat}:{page}", style="success" if sl > 0 else None))
        if len(buf) == 3:
            btn_rows.append(blk_buttons(buf))
            buf = []
    if buf:
        btn_rows.append(blk_buttons(buf))
    if not t_rows:
        t_rows.append(["В этой категории пока пусто", "-", "-"])

    nav: List[Dict[str, Any]] = []
    if page > 0:
        nav.append(btn_cb("⬅️", f"inv:f:{cat}:{page - 1}"))
    nav.append(btn_cb(f"{page + 1}/{tp} ({len(filtered)})", "noop"))
    if page < tp - 1:
        nav.append(btn_cb("➡️", f"inv:f:{cat}:{page + 1}"))

    summary_bar = (
        f"🖤 {rar_cnt['nightmare']} · 🔴 {rar_cnt['secret']} · 🟡 {rar_cnt['mythical']} · "
        f"🟣 {rar_cnt['epic']} · 🔵 {rar_cnt['rare']} · 🟢 {rar_cnt['uncommon']}"
    )

    await send_rich_screen(target, [
        blk_paragraph(rt_bold(f"🐻 Инвентарь ({len(all_u)}/{bon['inv_cap']}) • {_INV_CAT_TITLES[cat]}")),
        blk_paragraph(
            f"Колода: {d_sum['count']}/{config.DECK_SIZE} уник. | ⚡ {fmt_num(d_sum['total_dps'])} DPS"
            + (f" (Endo +{bp:g}%)" if bp > 0 else "")
            + f"\n{summary_bar}"
        ),
        blk_table(t_rows, headers=["Юнит", "Характеристики", "Слот"]),
        *btn_rows,
        blk_buttons(nav),
        blk_buttons([
            btn_cb(f"⚔️ Колода ({len(deck)})", "inv:f:deck:0", style="success" if cat == "deck" else None),
            btn_cb(f"📦 Все ({len(all_u)})", "inv:f:all:0", style="primary" if cat == "all" else None),
            btn_cb(f"✨ Shiny ({shiny_cnt})", "inv:f:shiny:0", style="primary" if cat == "shiny" else None),
        ]),
        blk_buttons([
            btn_cb(f"🖤 NM ({rar_cnt['nightmare']})", "inv:f:nightmare:0", style="danger" if cat == "nightmare" else None),
            btn_cb(f"🔴 Sec ({rar_cnt['secret']})", "inv:f:secret:0", style="danger" if cat == "secret" else None),
            btn_cb(f"🟡 Myth ({rar_cnt['mythical']})", "inv:f:mythical:0", style="primary" if cat == "mythical" else None),
        ]),
        blk_buttons([
            btn_cb(f"🟣 Epic ({rar_cnt['epic']})", "inv:f:epic:0", style="primary" if cat == "epic" else None),
            btn_cb(f"🔵 Rare ({rar_cnt['rare']})", "inv:f:rare:0", style="primary" if cat == "rare" else None),
            btn_cb(f"🟢 Unc ({rar_cnt['uncommon']})", "inv:f:uncommon:0", style="primary" if cat == "uncommon" else None),
        ]),
        blk_buttons([
            btn_cb("⚡ Equip Best", "inv:best", style="success"),
            btn_cb("💰 Массовая продажа", "inv:sellmenu", style="danger"),
        ]),
    ])


# -------------------- 💰 МЕНЮ МАССОВОЙ ПРОДАЖИ (UNCOMMON-EPIC / MYTHICAL / SECRET) --------------------

def _collect_sellables(all_u: List[Dict[str, Any]], rars: Tuple[str, ...]) -> Tuple[List[Dict[str, Any]], int]:
    items = [
        x for x in all_u
        if int(x["equip_slot"]) == 0
        and int(x["is_locked"]) == 0
        and int(x["is_shiny"]) == 0
        and not str(x.get("enchant") or "")
        and UNITS.get(x["unit_id"], {}).get("rar") in rars
    ]
    tot_tokens = sum(int(RARITIES[UNITS[x["unit_id"]]["rar"]]["sell"]) for x in items)
    return items, tot_tokens


async def render_mass_sell_menu(target: Union[Message, CallbackQuery], uid: int) -> None:
    all_u = await db.get_units(uid)
    low_u, low_t = _collect_sellables(all_u, ("uncommon", "rare", "epic"))
    myth_u, myth_t = _collect_sellables(all_u, ("mythical",))
    sec_u, sec_t = _collect_sellables(all_u, ("secret",))

    await send_rich_screen(target, [
        blk_paragraph(rt_bold("💰 Массовая продажа юнитов")),
        blk_paragraph(rt_italic("Юниты в колоде, под замком 🔒, ✨ Shiny и с энчантами защищены и НЕ продаются.")),
        blk_table([
            [rt_bold("🟢🔵🟣 Uncommon–Epic"), f"{len(low_u)} шт.", f"+{low_t:,} 🪙"],
            [rt_bold("🟡 Mythical"), f"{len(myth_u)} шт.", f"+{myth_t:,} 🪙"],
            [rt_bold("🔴 Secret"), f"{len(sec_u)} шт.", f"+{sec_t:,} 🪙"],
        ], headers=["Категория", "Свободно", "Выручка"]),
        blk_buttons([
            btn_cb(f"💰 Unc–Epic ({len(low_u)})", "inv:mass:low", style="success" if low_u else None),
            btn_cb(f"💰 Mythical ({len(myth_u)})", "inv:mass:myth", style="primary" if myth_u else None),
        ]),
        blk_buttons([
            btn_cb(f"💰 Secret ({len(sec_u)})", "inv:mass:sec", style="danger" if sec_u else None),
            btn_cb("🔙 В Инвентарь", "inv:f:all:0"),
        ]),
    ])


# -------------------- 📊 ПОНЯТНАЯ ПОДРОБНАЯ КАРТОЧКА СТАТИСТИК ЮНИТА --------------------

def _build_unit_stats_lines(row: Dict[str, Any], st: Dict[str, Any], bp: float) -> Tuple[List[str], List[str]]:
    """Возвращает (список строк характеристик, список особых эффектов)."""
    is_sh = int(row.get("is_shiny") or 0) == 1
    lines: List[str] = []

    if st["atk_type"] == "Booster":
        lines.append(f"📡 Аура: +{st['boost_pct']:g}% DMG всем союзникам в колоде (пассивно, не атакует)")
        lines.append(f"📏 Радиус: {st['range']:g}м — {st['range_tier']}")
        return lines, []

    dmg_notes: List[str] = []
    if is_sh:
        dmg_notes.append("Shiny +25%")
    if st["dmg_ench_pct"] > 0:
        dmg_notes.append(f"энчант +{st['dmg_ench_pct']}%")
    if bp > 0:
        dmg_notes.append(f"Endo +{bp:g}%")
    dmg_extra = f" (база {fmt_num(st['base_dmg'])} · {', '.join(dmg_notes)})" if dmg_notes else ""
    lines.append(f"💥 Урон за удар: {fmt_num(st['dmg'])} DMG{dmg_extra}")

    cd_extra = f" (база {st['base_cd']:.2f}с · энчант -{st['cd_ench_pct']}%)" if st["cd_ench_pct"] > 0 else ""
    lines.append(f"⏱ Перезарядка: {st['cd']:.2f}с{cd_extra}")

    dps_extra = f" (с Endo: {fmt_num(st['dps_with_endo'])} DPS)" if bp <= 0 else f" (без Endo: {fmt_num(st['solo_dps'])} DPS)"
    lines.append(f"⚡ Итоговый DPS: {fmt_num(st['dps'])} DPS{dps_extra}")

    rng_extra = f" (база {st['base_range']:g}м · +{st['rng_ench_pct']}%)" if st["rng_ench_pct"] > 0 else ""
    lines.append(f"📏 Радиус: {st['range']:g}м{rng_extra} — {st['range_tier']}")
    lines.append(f"🎯 Шанс крита: {int(round(st['crit_ch'] * 100))}% (до +15% за запас радиуса, пробивает броню)")

    fx_list: List[str] = []
    if st["boss_pct"] > 0:
        fx_list.append(f"👑 +{int(round(st['boss_pct']))}% урона по Боссам")
    if st["slow_pct"] > 0:
        fx_list.append(f"❄️ Замедление врагов -{st['slow_pct']}%")
    if st["burn"]:
        fx_list.append("🔥 Поджог (5% макс. HP/ход)")
    if st["stun_ch"] > 0:
        fx_list.append(f"⚡ Оглушение {int(round(st['stun_ch'] * 100))}%")
    return lines, fx_list


async def render_unit_detail(
    target: Union[Message, CallbackQuery],
    uid: int,
    inst_id: int,
    cat: str = "all",
    back_page: int = 0,
) -> None:
    row = await db.get_unit(uid, inst_id)
    if not row:
        await render_inventory(target, uid, cat, back_page)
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

    stat_lines, fx_list = _build_unit_stats_lines(row, st, bp)
    atk_lbl = ATK_TYPE_LABELS[m["atk_type"]]
    atk_det = ATK_TYPE_DETAILS.get(m["atk_type"], "")

    ex_line = ""
    if m["rar"] in ("secret", "nightmare") or int(row.get("is_shiny") or 0):
        ex = await db.get_exist_count(str(row["unit_id"]), int(row.get("is_shiny") or 0))
        ex_line = f"Exist: {ex:,} (#{int(row['serial_num']):04d})"

    slot_btns_rich = [
        btn_cb(f"{'• ' if sl == s else ''}Слот {s}", f"inv:slot:{inst_id}:{s}:{cat}:{back_page}", style="success" if sl == s else "primary")
        for s in range(1, config.DECK_SIZE + 1)
    ]
    act_rich: List[Dict[str, Any]] = []
    if sl > 0:
        act_rich.append(btn_cb("➖ Снять", f"inv:slot:{inst_id}:0:{cat}:{back_page}"))
    if st["atk_type"] != "Booster":
        act_rich.append(btn_cb("🔮 Энчант (1👻)", f"ench:v:{inst_id}", style="primary"))
    act_rich.append(btn_cb("🔓" if row["is_locked"] else "🔒 Замок", f"inv:lck:{inst_id}:{cat}:{back_page}"))

    blocks_fb: List[Dict[str, Any]] = [
        blk_paragraph(rt_bold(fmt_unit_label(row))),
        blk_paragraph(
            f"Редкость: {rm['ico']} {rm['name']} | {'✨ Shiny (+25% DMG)' if row['is_shiny'] else 'Обычный'}\n"
            f"Тип атаки: {atk_lbl} — {atk_det}"
        ),
        blk_paragraph(rt_bold("📊 Характеристики в бою:\n"), "\n".join(f"• {x}" for x in stat_lines)),
    ]
    if fx_list:
        blocks_fb.append(blk_paragraph(rt_bold("✨ Особые эффекты: "), " · ".join(fx_list)))
    blocks_fb.append(blk_paragraph(
        f"🔮 Энчант: {e_txt}\n"
        + (f"🏷 Тираж: {ex_line}\n" if ex_line else "")
        + f"📍 Источник: {m['source']}"
    ))
    blocks_fb.extend([
        blk_buttons(slot_btns_rich[:3]),
        blk_buttons(slot_btns_rich[3:]),
        blk_buttons(act_rich),
    ])
    if sl == 0 and not row["is_locked"]:
        blocks_fb.append(blk_buttons([btn_cb(f"💰 Продать (+{sell_v}🪙)", f"inv:sell:{inst_id}:{cat}:{back_page}", style="danger")]))
    blocks_fb.append(blk_buttons([btn_cb("Назад в Инвентарь", f"inv:f:{cat}:{back_page}")]))

    photo_id = db.get_photo_id(f"unit:{row['unit_id']}")
    if not photo_id:
        await send_rich_screen(target, blocks_fb)
        return

    cap = (
        f"<b>{esc(fmt_unit_label(row))}</b>\n"
        f"{rm['ico']} {rm['name']} | {esc(atk_lbl)}\n"
        f"<i>{esc(atk_det)}</i>\n\n"
        f"<b>📊 Характеристики:</b>\n"
        + "\n".join(f"• {esc(x)}" for x in stat_lines)
        + (f"\n• ✨ {esc(' · '.join(fx_list))}" if fx_list else "")
        + f"\n\n🔮 <b>Энчант:</b> {esc(e_txt)}"
        + (f"\n🏷 {esc(ex_line)}" if ex_line else "")
        + f"\n📍 <i>{esc(m['source'])}</i>"
    )
    kb_rows: List[List[InlineKeyboardButton]] = [
        [InlineKeyboardButton(text=f"{'• ' if sl == s else ''}Слот {s}", callback_data=f"inv:slot:{inst_id}:{s}:{cat}:{back_page}") for s in range(1, 4)],
        [InlineKeyboardButton(text=f"{'• ' if sl == s else ''}Слот {s}", callback_data=f"inv:slot:{inst_id}:{s}:{cat}:{back_page}") for s in range(4, 6)],
    ]
    r_act: List[InlineKeyboardButton] = []
    if sl > 0:
        r_act.append(InlineKeyboardButton(text="➖ Снять", callback_data=f"inv:slot:{inst_id}:0:{cat}:{back_page}"))
    if st["atk_type"] != "Booster":
        r_act.append(InlineKeyboardButton(text="🔮 Энчант (1👻)", callback_data=f"ench:v:{inst_id}"))
    r_act.append(InlineKeyboardButton(text="🔓 Снять 🔒" if row["is_locked"] else "🔒 Замок", callback_data=f"inv:lck:{inst_id}:{cat}:{back_page}"))
    kb_rows.append(r_act)
    if sl == 0 and not row["is_locked"]:
        kb_rows.append([InlineKeyboardButton(text=f"💰 Продать (+{sell_v}🪙)", callback_data=f"inv:sell:{inst_id}:{cat}:{back_page}")])
    kb_rows.append([InlineKeyboardButton(text="🔙 В Инвентарь", callback_data=f"inv:f:{cat}:{back_page}")])

    await send_photo_or_rich(target, photo_id, cap, blocks_fb, InlineKeyboardMarkup(inline_keyboard=kb_rows))


# -------------------- 🔮 ЭНЧАНТЫ + ⚡ АВТОРОЛЛ ДО ЦЕЛИ --------------------

async def render_enchant_picker(target: Union[Message, CallbackQuery], uid: int, page: int = 0) -> None:
    u = await db.get_user(uid)
    all_u = [x for x in await db.get_units(uid) if UNITS.get(x["unit_id"], {}).get("atk_type") != "Booster"]
    all_u.sort(key=lambda x: (int(x["equip_slot"]) > 0, calc_unit_stats(x)["dps"]), reverse=True)

    per = 7
    tp = max(1, (len(all_u) + per - 1) // per)
    page = max(0, min(page, tp - 1))
    chunk = all_u[page * per : (page + 1) * per]

    t_rows, btn_rows, buf = [], [], []
    for row in chunk:
        ek = str(row.get("enchant") or "")
        el = ENCHANTS[ek]["name"] if ek in ENCHANTS else "-"
        t_rows.append([rt_bold(fmt_unit_label(row, short=True)), el])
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
        blk_buttons([btn_cb("📋 Шансы (до Shadow)", "ench:list:0"), btn_cb("🐻 Инвентарь", "inv:f:deck:0")]),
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
        [rt_bold("Статы"), f"{fmt_num(st['dmg'])} DMG / {st['cd']:.2f}с = {fmt_num(st['dps'])} DPS | Range {st['range']:g}м"],
        [rt_bold("Текущий энчант"), e_s],
        [rt_bold("Баланс Souls"), f"👻 {int(u['souls']):,} (авторолл тратит до {config.ENCHANT_AUTOROLL_MAX}👻 до выпадения цели)"],
    ]))
    blocks.append(blk_buttons([
        btn_cb(f"🔮 Крутить 1 раз ({config.ENCHANT_COST_SOULS}👻)", f"ench:roll:{inst_id}", style="success"),
    ]))
    blocks.append(blk_buttons([
        btn_cb("⚡ Авто: Boss Killer+", f"ench:ar:{inst_id}:boss_killer", style="primary"),
        btn_cb("⚡ Авто: Withered+", f"ench:ar:{inst_id}:withered", style="primary"),
    ]))
    blocks.append(blk_buttons([
        btn_cb("⚡ Авто: Puppet's NM+", f"ench:ar:{inst_id}:puppets_nightmare", style="danger"),
        btn_cb("⚡ Авто: 🖤 Shadow", f"ench:ar:{inst_id}:shadow", style="danger"),
    ]))
    blocks.append(blk_buttons([
        btn_cb("📋 Таблица шансов", f"ench:list:{inst_id}"),
        btn_cb("К списку", "ench:p:0"),
    ]))
    await send_rich_screen(target, blocks)


# -------------------- 🎁 ПОДАРКИ И 📖 ИНДЕКС --------------------

async def render_presents_hub(target: Union[Message, CallbackQuery], uid: int) -> None:
    bag = await db.get_presents(uid)
    have_ex1, sb_cl = await db.get_exclusive1_progress(uid)

    t_rows, btn_rows, buf = [], [], []
    for key, qty in bag.items():
        meta = PRESENTS.get(key) if key in PRESENTS else REMNANTS.get(key)
        if not meta:
            continue
        t_rows.append([rt_bold(f"{meta['ico']} {meta['name']}"), f"{qty} шт."])
        buf.append(btn_cb(f"{meta['ico']} {meta['name'][:11]} ({qty})", f"pres:v:{key}", style="primary"))
        if len(buf) == 2:
            btn_rows.append(blk_buttons(buf))
            buf = []
    if buf:
        btn_rows.append(blk_buttons(buf))
    if not t_rows:
        t_rows.append(["Подарков пока нет", "Выбивайте в катках, AFK, Pass и Playtime Gifts!"])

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
        btn_cb("🎉 Playtime Gifts", "ptg:home", style="success"),
        btn_cb("📖 Индекс", "idx:0"),
        btn_cb("⚔️ Карты", "play:tab:g1"),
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

    d_rows, drop_lines = [], []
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
    blocks.append(blk_buttons([btn_cb("🐻 Инвентарь", "inv:f:deck:0", style="primary")]))
    await send_rich_screen(target, blocks)


# -------------------- ОБРАБОТЧИКИ --------------------

@router.message(F.text == "🐻 Инвентарь")
@router.message(Command("inv", "units"))
async def msg_inv(m: Message, state: FSMContext) -> None:
    await state.clear()
    touch_player(m.from_user.id)
    await db.ensure_user(m.from_user.id, m.from_user.username or "", m.from_user.full_name or "")
    await render_inventory(m, m.from_user.id, "deck", 0)


@router.message(F.text == "🎁 Подарки")
@router.message(Command("presents"))
async def msg_presents(m: Message, state: FSMContext) -> None:
    await state.clear()
    touch_player(m.from_user.id)
    await db.ensure_user(m.from_user.id, m.from_user.username or "", m.from_user.full_name or "")
    await render_presents_hub(m, m.from_user.id)


@router.message(F.text == "🔮 Энчанты")
@router.message(Command("enchant"))
async def cmd_enchant(m: Message, state: FSMContext) -> None:
    await state.clear()
    touch_player(m.from_user.id)
    await db.ensure_user(m.from_user.id, m.from_user.username or "", m.from_user.full_name or "")
    await render_enchant_picker(m, m.from_user.id, 0)


@router.message(F.text == "📖 Индекс")
@router.message(Command("index"))
async def cmd_index(m: Message, state: FSMContext) -> None:
    await state.clear()
    touch_player(m.from_user.id)
    await db.ensure_user(m.from_user.id, m.from_user.username or "", m.from_user.full_name or "")
    await render_index_screen(m, m.from_user.id, 0)


@router.callback_query(F.data.startswith("inv:f:"))
async def cb_inv_f(cb: CallbackQuery) -> None:
    touch_player(cb.from_user.id)
    _, _, cat, p_s = cb.data.split(":")
    await render_inventory(cb, cb.from_user.id, cat, int(p_s))
    await cb.answer()


@router.callback_query(F.data == "inv:best")
async def cb_inv_best(cb: CallbackQuery) -> None:
    touch_player(cb.from_user.id)
    cnt, dps = await equip_best_deck(cb.from_user.id)
    await cb.answer(f"Поставлены лучшие {cnt} уник. юнитов ({fmt_num(dps)} DPS)")
    await render_inventory(cb, cb.from_user.id, "deck", 0)


@router.callback_query(F.data == "inv:sellmenu")
async def cb_inv_sellmenu(cb: CallbackQuery) -> None:
    touch_player(cb.from_user.id)
    await render_mass_sell_menu(cb, cb.from_user.id)
    await cb.answer()


@router.callback_query(F.data.startswith("inv:mass:"))
async def cb_inv_mass_sell(cb: CallbackQuery) -> None:
    uid = cb.from_user.id
    touch_player(uid)
    kind = cb.data.split(":")[2]
    rars_map = {
        "low":  ("uncommon", "rare", "epic"),
        "myth": ("mythical",),
        "sec":  ("secret",),
    }
    rars = rars_map.get(kind)
    if not rars:
        await cb.answer("Категория не найдена.")
        return
    all_u = await db.get_units(uid)
    to_sell, tot_t = _collect_sellables(all_u, rars)
    if not to_sell:
        await cb.answer("Нет свободных юнитов без чар и Shiny в этой категории.", show_alert=True)
        return
    cnt = await db.delete_units(uid, [int(x["id"]) for x in to_sell])
    await db.add_currency(uid, tokens=tot_t)
    await cb.answer(f"💰 Продано {cnt} юнитов: +{tot_t:,} Tokens", show_alert=True)
    await render_mass_sell_menu(cb, uid)


@router.callback_query(F.data == "inv:sellweak")
async def cb_inv_sellweak_compat(cb: CallbackQuery) -> None:
    touch_player(cb.from_user.id)
    await render_mass_sell_menu(cb, cb.from_user.id)
    await cb.answer()


@router.callback_query(F.data.startswith("inv:v:"))
async def cb_inv_v(cb: CallbackQuery) -> None:
    touch_player(cb.from_user.id)
    _, _, iid_s, cat, p_s = cb.data.split(":")
    await render_unit_detail(cb, cb.from_user.id, int(iid_s), cat, int(p_s))
    await cb.answer()


@router.callback_query(F.data.startswith("inv:slot:"))
async def cb_inv_slot(cb: CallbackQuery) -> None:
    touch_player(cb.from_user.id)
    _, _, iid_s, sl_s, cat, p_s = cb.data.split(":")
    ok, msg = await db.set_unit_slot(cb.from_user.id, int(iid_s), int(sl_s))
    await cb.answer(msg, show_alert=not ok)
    await render_unit_detail(cb, cb.from_user.id, int(iid_s), cat, int(p_s))


@router.callback_query(F.data.startswith("inv:lck:"))
async def cb_inv_lck(cb: CallbackQuery) -> None:
    touch_player(cb.from_user.id)
    _, _, iid_s, cat, p_s = cb.data.split(":")
    ok, val = await db.toggle_unit_lock(cb.from_user.id, int(iid_s))
    await cb.answer("Замок включён" if val else "Замок снят" if ok else "Не найден")
    await render_unit_detail(cb, cb.from_user.id, int(iid_s), cat, int(p_s))


@router.callback_query(F.data.startswith("inv:sell:"))
async def cb_inv_sell(cb: CallbackQuery) -> None:
    uid = cb.from_user.id
    touch_player(uid)
    _, _, iid_s, cat, p_s = cb.data.split(":")
    row = await db.get_unit(uid, int(iid_s))
    if not row or int(row["equip_slot"]) > 0 or int(row["is_locked"]) == 1:
        await cb.answer("Нельзя продать юнита из колоды или под замком.", show_alert=True)
        return
    val = int(RARITIES[UNITS[row["unit_id"]]["rar"]]["sell"]) * (3 if row["is_shiny"] else 1)
    if await db.delete_units(uid, [int(iid_s)]):
        await db.add_currency(uid, tokens=val)
        await cb.answer(f"Продано за +{val:,} Tokens")
    await render_inventory(cb, uid, cat, int(p_s))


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
    if picked == "__MACRO__":
        from handlers.menu_battle import render_macro_screen
        await render_macro_screen(cb, uid)
        await cb.answer(msg, show_alert=False)
        return
    await cb.answer(msg, show_alert=not ok or picked in ("shadow", "puppets_nightmare"))
    await render_enchant_unit(cb, uid, iid, last_log=msg if ok else None)


@router.callback_query(F.data.startswith("ench:ar:"))
async def cb_ench_autoroll(cb: CallbackQuery) -> None:
    uid = cb.from_user.id
    touch_player(uid)
    _, _, iid_s, tgt = cb.data.split(":")
    iid = int(iid_s)
    ok, msg, _ = await autoroll_unit_enchant(uid, iid, tgt)
    await cb.answer(msg, show_alert=True)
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
        if res.get("macro"):
            from handlers.menu_battle import render_macro_screen
            await render_macro_screen(cb, uid)
        await cb.answer(msg, show_alert=not res.get("macro"))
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
