"""Summon (x1/x10/x50, фоновый Auto Summon, полный Auto Delete всех редкостей + Shiny) и Магазин."""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional, Union

from aiogram import Bot, F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, LabeledPrice, Message, PreCheckoutQuery

import config
from data_fntd import GAMEPASSES, PACKS, PRESENTS, RARITIES, UNITS, fmt_left
from database import db
from engine import (
    get_auto_summon_info,
    get_player_bonuses,
    has_gp,
    parse_json_list,
    roll_summon,
    start_auto_summon,
    stop_auto_summon,
    touch_player,
)
from rich_ui import blk_buttons, blk_paragraph, blk_table, btn_cb, rt_bold, rt_italic, send_rich_screen

router = Router()


# -------------------- 🎲 SUMMON-БАННЕР (+ x50 И ФОНОВЫЙ AUTO SUMMON) --------------------

async def render_summon_home(
    target: Union[Message, CallbackQuery],
    uid: int,
    last_summary: Optional[Dict[str, Any]] = None,
) -> None:
    u = await db.get_user(uid)
    bon = get_player_bonuses(u)
    banner, sec_left = await db.get_or_rotate_banner(force=False)
    cur_units = await db.get_units(uid)
    auto_del = parse_json_list(u.get("auto_delete_json"))
    as_info = get_auto_summon_info(uid)

    b_rows = []
    for rk, rm in RARITIES.items():
        uid_k = banner.get(rk, "")
        unm = UNITS.get(uid_k, {"name": "-"})["name"]
        eff_w = rm["summon_w"] * (bon["luck_mult"] if rk in ("mythical", "secret", "nightmare") else 1.0)
        b_rows.append([rt_bold(f"{rm['ico']} {rm['name']}"), unm, (f"{eff_w:g}%", "right")])

    blocks: List[Dict[str, Any]] = [
        blk_paragraph(rt_bold(f"🎲 SUMMON — Boosted Rotation ({fmt_left(sec_left)})")),
        blk_paragraph(
            f"🪙 {int(u['tokens']):,} Tokens | Места: {len(cur_units)}/{bon['inv_cap']} | "
            f"Pity: {int(u['pity_secret'])}/{config.SECRET_PITY_MAX} | 🍀 x{bon['luck_mult']:g} | ✨ Shiny {config.SHINY_CHANCE_PCT:g}%"
        ),
    ]
    if as_info:
        blocks.append(blk_paragraph(
            rt_bold("🤖 Auto Summon активен: "),
            f"круток {as_info['rolls']} | сохранено {as_info['kept']} | удалено {as_info['deleted']} (КД {as_info['cd']:g}с)",
        ))
    blocks.append(blk_table(b_rows, headers=["Редкость", "В бусте (x3 шанс)", "Шанс"]))

    if last_summary:
        counts: Dict[str, int] = {}
        for item in last_summary["results"]:
            m = UNITS[item["unit_id"]]
            r_ico = RARITIES[m["rar"]]["ico"]
            lbl = f"{r_ico}{'✨' if item['shiny'] else ''} {m['name']}{' (🗑)' if item['deleted'] else ''}"
            counts[lbl] = counts.get(lbl, 0) + 1
        top_items = sorted(counts.items(), key=lambda kv: kv[1], reverse=True)[:8]
        more_s = f" (+{len(counts) - 8} видов)" if len(counts) > 8 else ""
        blocks.append(blk_paragraph(rt_bold("Выпало: "), ", ".join(f"{k} x{v}" for k, v in top_items) + more_s))
        if last_summary.get("rare_hits"):
            blocks.append(blk_paragraph(rt_bold("🚨 РЕДКИЙ ДРОП: "), ", ".join(last_summary["rare_hits"])))

    blocks.append(blk_buttons([
        btn_cb(f"🎲 x1 ({config.SUMMON_COST_1}🪙)", "sum:roll:1", style="success"),
        btn_cb(f"🎲 x10 ({config.SUMMON_COST_10}🪙)", "sum:roll:10", style="primary"),
        btn_cb(f"🔥 x50 ({config.SUMMON_COST_50:,}🪙)", "sum:roll:50", style="danger"),
    ]))

    if as_info:
        blocks.append(blk_buttons([
            btn_cb(f"⏹ Стоп Auto Summon ({as_info['rolls']})", "sum:autostop", style="danger"),
            btn_cb("🔄 Обновить", "sum:home"),
        ]))
    else:
        cd_s = f"{config.AUTO_SUMMON_CD_QUICK if bon['has_quick_open'] else config.AUTO_SUMMON_CD_NORMAL:g}с"
        blocks.append(blk_buttons([
            btn_cb(f"🤖 Auto Summon x10 ({cd_s})", "sum:autostart", style="primary"),
            btn_cb(f"🗑 Auto Delete ({len(auto_del)})", "sum:ad"),
        ]))

    blocks.append(blk_buttons([
        btn_cb("🐻 Инвентарь", "inv:f:deck:0"),
        btn_cb("⚔️ Карты", "play:tab:g1"),
    ]))
    await send_rich_screen(target, blocks)


# -------------------- 🗑 РАСШИРЕННЫЙ AUTO DELETE (ВСЕ 6 РЕДКОСТЕЙ + SHINY) --------------------

async def render_autodel_screen(target: Union[Message, CallbackQuery], uid: int) -> None:
    u = await db.get_user(uid)
    cur = set(parse_json_list(u.get("auto_delete_json")))
    del_sh = "shiny" in cur

    t_rows = []
    btns: List[Dict[str, Any]] = []
    for rk in ("uncommon", "rare", "epic", "mythical", "secret", "nightmare"):
        rm = RARITIES[rk]
        on = rk in cur
        t_rows.append([rt_bold(f"{rm['ico']} {rm['name']}"), "🗑 Удаляется" if on else "✅ Остаётся"])
        btns.append(btn_cb(f"{rm['ico']} {rm['name'][:7]}: {'🗑' if on else '✅'}", f"sum:adt:{rk}", style="danger" if on else "success"))

    t_rows.append([rt_bold("✨ Shiny-версии"), "🗑 Удалять тоже" if del_sh else "🛡 Всегда сохранять"])

    await send_rich_screen(target, [
        blk_paragraph(rt_bold("🗑 Auto Delete — все редкости и Shiny")),
        blk_paragraph(rt_italic("Если «✨ Shiny» выключено — любые Shiny-юниты всегда сохраняются.")),
        blk_table(t_rows, headers=["Редкость", "Статус"]),
        blk_buttons(btns[:3]),
        blk_buttons(btns[3:6]),
        blk_buttons([
            btn_cb(
                f"✨ Автоудалять Shiny: {'ВКЛ 🗑' if del_sh else 'ВЫКЛ 🛡'}",
                "sum:adt:shiny",
                style="danger" if del_sh else "success",
            ),
        ]),
        blk_buttons([btn_cb("Назад в Summon", "sum:home", style="primary")]),
    ])


@router.message(F.text == "🎲 Summon")
@router.message(Command("summon"))
async def msg_summon(m: Message, state: FSMContext) -> None:
    await state.clear()
    touch_player(m.from_user.id)
    await db.ensure_user(m.from_user.id, m.from_user.username or "", m.from_user.full_name or "")
    await render_summon_home(m, m.from_user.id)


@router.callback_query(F.data == "sum:home")
async def cb_sum_home(cb: CallbackQuery) -> None:
    touch_player(cb.from_user.id)
    await render_summon_home(cb, cb.from_user.id)
    await cb.answer()


@router.callback_query(F.data.startswith("sum:roll:"))
async def cb_sum_roll(cb: CallbackQuery) -> None:
    uid = cb.from_user.id
    touch_player(uid)
    qty = int(cb.data.split(":")[2])
    ok, msg, res = await roll_summon(uid, qty)
    if not ok:
        if res.get("macro"):
            from handlers.menu_battle import render_macro_screen
            await render_macro_screen(cb, uid)
        await cb.answer(msg, show_alert=not res.get("macro"))
        return
    await render_summon_home(cb, uid, last_summary=res)
    await cb.answer("🚨 РЕДКИЙ ДРОП!" if res.get("rare_hits") else msg, show_alert=bool(res.get("rare_hits")))


@router.callback_query(F.data == "sum:autostart")
async def cb_sum_autostart(cb: CallbackQuery, bot: Bot) -> None:
    uid = cb.from_user.id
    touch_player(uid)
    ok, msg = await start_auto_summon(uid, bot, cb.message.chat.id)
    await cb.answer(msg, show_alert=not ok)
    await render_summon_home(cb, uid)


@router.callback_query(F.data == "sum:autostop")
async def cb_sum_autostop(cb: CallbackQuery) -> None:
    uid = cb.from_user.id
    touch_player(uid)
    _, msg = stop_auto_summon(uid)
    await cb.answer(msg, show_alert=True)
    await render_summon_home(cb, uid)


@router.callback_query(F.data == "sum:ad")
async def cb_sum_ad(cb: CallbackQuery) -> None:
    touch_player(cb.from_user.id)
    await render_autodel_screen(cb, cb.from_user.id)
    await cb.answer()


@router.callback_query(F.data.startswith("sum:adt:"))
async def cb_sum_adt(cb: CallbackQuery) -> None:
    touch_player(cb.from_user.id)
    rk = cb.data.split(":")[2]
    if rk not in ("uncommon", "rare", "epic", "mythical", "secret", "nightmare", "shiny"):
        await cb.answer()
        return
    u = await db.get_user(cb.from_user.id)
    cur = set(parse_json_list(u.get("auto_delete_json")))
    if rk in cur:
        cur.remove(rk)
    else:
        cur.add(rk)
    await db.update_user(cb.from_user.id, auto_delete_json=json.dumps(sorted(cur)))
    await render_autodel_screen(cb, cb.from_user.id)
    await cb.answer("Сохранено")


# -------------------- 🛒 МАГАЗИН (5 ГЕЙМПАССОВ + СТРОГО 2 ПАКА) --------------------

async def render_shop_home(target: Union[Message, CallbackQuery], uid: int) -> None:
    u = await db.get_user(uid)
    owned = set(parse_json_list(u.get("gamepasses_json")))

    gp_rows, gp_btn_rows, buf = [], [], []
    for gk, m in GAMEPASSES.items():
        is_o = gk in owned
        gp_rows.append([rt_bold(f"{m['ico']} {m['name']}"), "✅ Куплен" if is_o else f"⭐ {m['stars']} / 👻 {m['souls']}"])
        buf.append(btn_cb(f"{'✅ ' if is_o else m['ico'] + ' '}{m['name'][:13]}", f"shop:gp:{gk}", style="success" if is_o else "primary"))
        if len(buf) == 2:
            gp_btn_rows.append(blk_buttons(buf))
            buf = []
    if buf:
        gp_btn_rows.append(blk_buttons(buf))

    pk_rows, pk_btns = [], []
    for pk, pm in PACKS.items():
        is_b = await db.has_bought_pack(u, pk)
        pk_rows.append([
            rt_bold(f"{pm['ico']} {pm['name']}"),
            "✅ Куплен" if (pm.get("one_time") and is_b) else f"⭐ {pm['stars']} / 👻 {pm['souls']:,}",
        ])
        pk_btns.append(btn_cb(
            f"{'✅ ' if is_b else pm['ico'] + ' '}{pm['name'][:15]}",
            f"shop:pack:{pk}",
            style="success" if is_b else "danger",
        ))

    await send_rich_screen(target, [
        blk_paragraph(rt_bold(f"🛒 Магазин | Баланс: 👻 {int(u['souls']):,} Souls")),
        blk_paragraph("Геймпассы и лимитные паки — оплата за ⭐ Telegram Stars ИЛИ 👻 Souls."),
        blk_table(gp_rows, headers=["Геймпасс", "Цена (⭐ / 👻)"]),
        *gp_btn_rows,
        blk_table(pk_rows, headers=["Пак", "Цена (⭐ / 👻)"]),
        blk_buttons(pk_btns),
        blk_buttons([btn_cb("⚔️ Карты", "play:tab:g1"), btn_cb("👤 Профиль", "prof:home")]),
    ])


async def render_gp_detail(target: Union[Message, CallbackQuery], uid: int, gk: str) -> None:
    m = GAMEPASSES.get(gk)
    if not m:
        await render_shop_home(target, uid)
        return
    u = await db.get_user(uid)
    is_o = has_gp(u, gk)
    blocks = [
        blk_paragraph(rt_bold(f"{m['ico']} {m['name']}")),
        blk_table([
            [rt_bold("Эффект"), m["desc"]],
            [rt_bold("Stars"), f"⭐ {m['stars']} Telegram Stars"],
            [rt_bold("Souls"), f"👻 {m['souls']:,} Souls (есть {int(u['souls']):,})"],
            [rt_bold("Статус"), "✅ Куплен" if is_o else "Не куплен"],
        ]),
    ]
    if not is_o:
        blocks.append(blk_buttons([
            btn_cb(f"⭐ Купить ({m['stars']})", f"shop:gps:{gk}", style="danger"),
            btn_cb(f"👻 Купить ({m['souls']:,})", f"shop:gpg:{gk}", style="success"),
        ]))
    blocks.append(blk_buttons([btn_cb("Назад в Магазин", "shop:home")]))
    await send_rich_screen(target, blocks)


async def render_pack_detail(target: Union[Message, CallbackQuery], uid: int, pack_key: str) -> None:
    pm = PACKS.get(pack_key)
    if not pm:
        await render_shop_home(target, uid)
        return
    u = await db.get_user(uid)
    bought = await db.has_bought_pack(u, pack_key)

    unit_s = UNITS[pm["unit"]]["name"] if pm.get("unit") in UNITS else "-"
    pres_s = ", ".join(f"{qty}x {PRESENTS[k]['name']}" for k, qty in (pm.get("presents") or []) if k in PRESENTS) or "-"
    cur_s = f"+{int(pm.get('tokens_bonus') or 0):,} Tokens, +{int(pm.get('souls_bonus') or 0)} Souls"

    blocks = [
        blk_paragraph(rt_bold(f"{pm['ico']} {pm['name']}")),
        blk_table([
            [rt_bold("Юнит"), unit_s],
            [rt_bold("Подарки"), pres_s],
            [rt_bold("Валюта"), cur_s],
            [rt_bold("Цена"), f"⭐ {pm['stars']} Stars / 👻 {pm['souls']:,} Souls (1 раз на аккаунт)"],
            [rt_bold("Статус"), "✅ Уже куплен" if bought else "Доступен"],
        ]),
    ]
    if not bought:
        blocks.append(blk_buttons([
            btn_cb(f"⭐ Купить ({pm['stars']})", f"shop:packs:{pack_key}", style="danger"),
            btn_cb(f"👻 Купить ({pm['souls']:,})", f"shop:packg:{pack_key}", style="success"),
        ]))
    blocks.append(blk_buttons([btn_cb("Назад в Магазин", "shop:home")]))
    await send_rich_screen(target, blocks)


@router.message(F.text == "🛒 Магазин")
@router.message(Command("shop"))
async def msg_shop(m: Message, state: FSMContext) -> None:
    await state.clear()
    touch_player(m.from_user.id)
    await db.ensure_user(m.from_user.id, m.from_user.username or "", m.from_user.full_name or "")
    await render_shop_home(m, m.from_user.id)


@router.callback_query(F.data == "shop:home")
async def cb_shop_home(cb: CallbackQuery) -> None:
    touch_player(cb.from_user.id)
    await render_shop_home(cb, cb.from_user.id)
    await cb.answer()


@router.callback_query(F.data.startswith("shop:gp:"))
async def cb_shop_gp(cb: CallbackQuery) -> None:
    touch_player(cb.from_user.id)
    await render_gp_detail(cb, cb.from_user.id, cb.data.split(":")[2])
    await cb.answer()


@router.callback_query(F.data.startswith("shop:pack:"))
async def cb_shop_pack(cb: CallbackQuery) -> None:
    touch_player(cb.from_user.id)
    await render_pack_detail(cb, cb.from_user.id, cb.data.split(":")[2])
    await cb.answer()


@router.callback_query(F.data == "shop:pack")
async def cb_shop_pack_compat(cb: CallbackQuery) -> None:
    touch_player(cb.from_user.id)
    await render_pack_detail(cb, cb.from_user.id, "excl_pack")
    await cb.answer()


@router.callback_query(F.data.startswith("shop:gpg:"))
async def cb_shop_gpg(cb: CallbackQuery) -> None:
    uid = cb.from_user.id
    touch_player(uid)
    gk = cb.data.split(":")[2]
    m = GAMEPASSES.get(gk)
    u = await db.get_user(uid)
    if not m or not u:
        return
    if has_gp(u, gk):
        await cb.answer("Уже куплен.", show_alert=True)
        return
    if int(u["souls"]) < int(m["souls"]):
        await cb.answer(f"Нужно {m['souls']:,} Souls.", show_alert=True)
        return
    await db.add_currency(uid, souls=-int(m["souls"]))
    await db.grant_gamepass(uid, gk)
    await db.log_player(uid, "shop", f"Купил GP {m['name']} за {m['souls']} Souls")
    await cb.answer(f"Куплен {m['name']}!", show_alert=True)
    await render_gp_detail(cb, uid, gk)


@router.callback_query(F.data.startswith("shop:packg:"))
async def cb_shop_packg(cb: CallbackQuery) -> None:
    uid = cb.from_user.id
    touch_player(uid)
    pk = cb.data.split(":")[2]
    pm = PACKS.get(pk)
    u = await db.get_user(uid)
    if not pm or not u:
        return
    if pm.get("one_time") and await db.has_bought_pack(u, pk):
        await cb.answer("Этот пак уже куплен.", show_alert=True)
        return
    cost = int(pm["souls"])
    if int(u["souls"]) < cost:
        await cb.answer(f"Нужно {cost:,} Souls.", show_alert=True)
        return
    await db.add_currency(uid, souls=-cost)
    _, msg = await db.grant_pack(uid, pk)
    await db.log_player(uid, "shop", f"Купил {pm['name']} за {cost} Souls")
    await cb.answer(msg, show_alert=True)
    await render_pack_detail(cb, uid, pk)


@router.callback_query(F.data.startswith("shop:gps:"))
async def cb_shop_gps(cb: CallbackQuery, bot: Bot) -> None:
    uid = cb.from_user.id
    touch_player(uid)
    gk = cb.data.split(":")[2]
    m = GAMEPASSES.get(gk)
    if not m or has_gp(await db.get_user(uid), gk):
        await cb.answer("Недоступно или уже куплен.", show_alert=True)
        return
    try:
        await bot.send_invoice(
            chat_id=cb.message.chat.id,
            title=f"{m['ico']} {m['name']} (Legacy FNTD)",
            description=m["desc"],
            payload=f"gp:{gk}:{uid}",
            provider_token="",
            currency="XTR",
            prices=[LabeledPrice(label=m["name"], amount=int(m["stars"]))],
        )
        await cb.answer("Счёт Stars отправлен")
    except Exception as exc:
        await cb.answer(f"Ошибка оплаты: {str(exc)[:140]}", show_alert=True)


@router.callback_query(F.data.startswith("shop:packs:"))
async def cb_shop_packs(cb: CallbackQuery, bot: Bot) -> None:
    uid = cb.from_user.id
    touch_player(uid)
    pk = cb.data.split(":")[2]
    pm = PACKS.get(pk)
    u = await db.get_user(uid)
    if not pm or (pm.get("one_time") and await db.has_bought_pack(u, pk)):
        await cb.answer("Этот пак уже куплен.", show_alert=True)
        return
    try:
        await bot.send_invoice(
            chat_id=cb.message.chat.id,
            title=f"{pm['ico']} {pm['name']}",
            description=pm["desc"],
            payload=f"pack:{pk}:{uid}",
            provider_token="",
            currency="XTR",
            prices=[LabeledPrice(label=pm["name"], amount=int(pm["stars"]))],
        )
        await cb.answer("Счёт Stars отправлен")
    except Exception as exc:
        await cb.answer(f"Ошибка оплаты: {str(exc)[:140]}", show_alert=True)


@router.pre_checkout_query(F.invoice_payload.startswith("gp:") | F.invoice_payload.startswith("pack:"))
async def on_pre_checkout(pcq: PreCheckoutQuery) -> None:
    parts = pcq.invoice_payload.split(":")
    if len(parts) < 3:
        await pcq.answer(ok=False, error_message="Товар не найден.")
        return
    kind, key = parts[0], parts[1]
    u = await db.get_user(pcq.from_user.id)
    if kind == "gp":
        if key not in GAMEPASSES or has_gp(u, key):
            await pcq.answer(ok=False, error_message="Недоступно или уже куплен.")
            return
        await pcq.answer(ok=True)
        return
    if kind == "pack":
        pk = "excl_pack" if key == "excl1" else key
        pm = PACKS.get(pk)
        if not pm or (pm.get("one_time") and await db.has_bought_pack(u, pk)):
            await pcq.answer(ok=False, error_message="Пак недоступен или уже куплен.")
            return
        await pcq.answer(ok=True)
        return
    await pcq.answer(ok=False, error_message="Неизвестный товар.")


@router.message(F.successful_payment)
async def on_successful_payment(m: Message) -> None:
    sp = m.successful_payment
    if not sp:
        return
    parts = sp.invoice_payload.split(":")
    if len(parts) < 2:
        return
    kind, key = parts[0], parts[1]
    uid = m.from_user.id
    await db.ensure_user(uid, m.from_user.username or "", m.from_user.full_name or "")

    if kind == "gp" and key in GAMEPASSES:
        meta = GAMEPASSES[key]
        await db.grant_gamepass(uid, key)
        await db.log_admin(uid, f"Купил GP {meta['name']} за {sp.total_amount} Stars")
        await send_rich_screen(m, [
            blk_paragraph(rt_bold(f"✅ {meta['ico']} {meta['name']} активирован!")),
            blk_table([[rt_bold("Эффект"), meta["desc"]], [rt_bold("Оплачено"), f"⭐ {sp.total_amount}"]]),
            blk_buttons([btn_cb("В магазин", "shop:home", style="primary")]),
        ], force_new=True)
    elif kind == "pack":
        pk = "excl_pack" if key == "excl1" else key
        pm = PACKS.get(pk)
        if not pm:
            return
        await db.grant_pack(uid, pk)
        await db.log_admin(uid, f"Купил {pm['name']} за {sp.total_amount} Stars")
        await send_rich_screen(m, [
            blk_paragraph(rt_bold(f"{pm['ico']} {pm['name']} получен!")),
            blk_paragraph(pm["desc"]),
            blk_buttons([btn_cb("🎁 Открыть подарки", "pres:home", style="success"), btn_cb("🐻 Инвентарь", "inv:f:deck:0")]),
        ], force_new=True)
