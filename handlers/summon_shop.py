"""Summon-баннер (ротация 1ч, Pity 500, Auto Delete) и Магазин (Геймпассы + Exclusive Pack за ⭐/👻)."""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional, Union

from aiogram import Bot, F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, LabeledPrice, Message, PreCheckoutQuery

import config
from data_fntd import EXCLUSIVE_PACK_SPEC, GAMEPASSES, RARITIES, UNITS, fmt_left
from database import db
from engine import get_player_bonuses, has_gp, parse_json_list, roll_summon, touch_player
from rich_ui import blk_buttons, blk_paragraph, blk_table, btn_cb, rt_bold, rt_italic, send_rich_screen

router = Router()


# -------------------- 🎲 SUMMON-БАННЕР --------------------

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
        blk_table(b_rows, headers=["Редкость", "В бусте (x3 шанс)", "Шанс"]),
    ]

    if last_summary:
        counts: Dict[str, int] = {}
        for item in last_summary["results"]:
            m = UNITS[item["unit_id"]]
            r_ico = RARITIES[m["rar"]]["ico"]
            lbl = f"{r_ico}{'✨' if item['shiny'] else ''} {m['name']}{' (🗑)' if item['deleted'] else ''}"
            counts[lbl] = counts.get(lbl, 0) + 1
        blocks.append(blk_paragraph(rt_bold("Выпало: "), ", ".join(f"{k} x{v}" for k, v in counts.items())))
        if last_summary.get("rare_hits"):
            blocks.append(blk_paragraph(rt_bold("🚨 РЕДКИЙ ДРОП: "), ", ".join(last_summary["rare_hits"])))

    blocks.append(blk_buttons([
        btn_cb(f"🎲 Summon 1 ({config.SUMMON_COST_1}🪙)", "sum:roll:1", style="success"),
        btn_cb(f"🎲 Summon 10 ({config.SUMMON_COST_10}🪙)", "sum:roll:10", style="primary"),
    ]))
    blocks.append(blk_buttons([
        btn_cb(f"🗑 Auto Delete ({len(auto_del)})", "sum:ad"),
        btn_cb("🐻 Инвентарь", "inv:f:all:0"),
        btn_cb("⚔️ Играть", "play:tab:g1"),
    ]))
    await send_rich_screen(target, blocks)


async def render_autodel_screen(target: Union[Message, CallbackQuery], uid: int) -> None:
    u = await db.get_user(uid)
    cur = set(parse_json_list(u.get("auto_delete_json")))
    t_rows = []
    btns: List[Dict[str, Any]] = []
    for rk in ("uncommon", "rare", "epic"):
        rm = RARITIES[rk]
        on = rk in cur
        t_rows.append([rt_bold(f"{rm['ico']} {rm['name']}"), "🗑 Удаляется" if on else "✅ Остаётся"])
        btns.append(btn_cb(f"{rm['name']}: {'вкл' if on else 'выкл'}", f"sum:adt:{rk}", style="danger" if on else "success"))

    await send_rich_screen(target, [
        blk_paragraph(rt_bold("🗑 Auto Delete (сохраняется навсегда)")),
        blk_paragraph(rt_italic("Mythical, Secret, Nightmare и ✨ Shiny защищены от автоудаления.")),
        blk_table(t_rows, headers=["Редкость", "Статус"]),
        blk_buttons(btns),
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
    touch_player(cb.from_user.id)
    qty = int(cb.data.split(":")[2])
    ok, msg, res = await roll_summon(cb.from_user.id, qty)
    if not ok:
        await cb.answer(msg, show_alert=True)
        return
    await render_summon_home(cb, cb.from_user.id, last_summary=res)
    await cb.answer("🚨 РЕДКИЙ ДРОП!" if res.get("rare_hits") else msg, show_alert=bool(res.get("rare_hits")))


@router.callback_query(F.data == "sum:ad")
async def cb_sum_ad(cb: CallbackQuery) -> None:
    touch_player(cb.from_user.id)
    await render_autodel_screen(cb, cb.from_user.id)
    await cb.answer()


@router.callback_query(F.data.startswith("sum:adt:"))
async def cb_sum_adt(cb: CallbackQuery) -> None:
    touch_player(cb.from_user.id)
    rk = cb.data.split(":")[2]
    u = await db.get_user(cb.from_user.id)
    cur = set(parse_json_list(u.get("auto_delete_json")))
    if rk in cur:
        cur.remove(rk)
    else:
        cur.add(rk)
    await db.update_user(cb.from_user.id, auto_delete_json=json.dumps(sorted(cur)))
    await render_autodel_screen(cb, cb.from_user.id)
    await cb.answer("Сохранено")


# -------------------- 🛒 МАГАЗИН (5 ГЕЙМПАССОВ + EXCLUSIVE PACK) --------------------

async def render_shop_home(target: Union[Message, CallbackQuery], uid: int) -> None:
    u = await db.get_user(uid)
    owned = set(parse_json_list(u.get("gamepasses_json")))
    pack_bought = int(u.get("excl_pack_bought") or 0) == 1

    t_rows = []
    btn_rows: List[Dict[str, Any]] = []
    buf: List[Dict[str, Any]] = []
    for gk, m in GAMEPASSES.items():
        is_o = gk in owned
        t_rows.append([rt_bold(f"{m['ico']} {m['name']}"), "✅ Куплен" if is_o else f"⭐ {m['stars']} / 👻 {m['souls']}"])
        buf.append(btn_cb(f"{'✅ ' if is_o else m['ico'] + ' '}{m['name'][:12]}", f"shop:gp:{gk}", style="success" if is_o else "primary"))
        if len(buf) == 2:
            btn_rows.append(blk_buttons(buf))
            buf = []
    if buf:
        btn_rows.append(blk_buttons(buf))

    t_rows.append([
        rt_bold("🎁 Exclusive Pack"),
        "✅ Куплен" if pack_bought else f"⭐ {EXCLUSIVE_PACK_SPEC['stars']} / 👻 {EXCLUSIVE_PACK_SPEC['souls']}",
    ])

    await send_rich_screen(target, [
        blk_paragraph(rt_bold(f"🛒 Магазин | Баланс: 👻 {int(u['souls']):,} Souls")),
        blk_paragraph("Оплата доступна за ⭐ Telegram Stars ИЛИ 👻 Souls (навсегда)."),
        blk_table(t_rows, headers=["Товар", "Цена (⭐ / 👻)"]),
        *btn_rows,
        blk_buttons([btn_cb("🎁 EXCLUSIVE PACK (LIMITED)", "shop:pack", style="danger" if not pack_bought else "success")]),
        blk_buttons([btn_cb("⚔️ Играть", "play:tab:g1"), btn_cb("👤 Профиль", "prof:home")]),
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
            [rt_bold("Souls"), f"👻 {m['souls']} Souls (есть {int(u['souls']):,})"],
            [rt_bold("Статус"), "✅ Куплен" if is_o else "Не куплен"],
        ]),
    ]
    if not is_o:
        blocks.append(blk_buttons([
            btn_cb(f"⭐ Купить ({m['stars']})", f"shop:gps:{gk}", style="danger"),
            btn_cb(f"👻 Купить ({m['souls']})", f"shop:gpg:{gk}", style="success"),
        ]))
    blocks.append(blk_buttons([btn_cb("Назад в Магазин", "shop:home")]))
    await send_rich_screen(target, blocks)


async def render_pack_detail(target: Union[Message, CallbackQuery], uid: int) -> None:
    u = await db.get_user(uid)
    bought = int(u.get("excl_pack_bought") or 0) == 1
    p = EXCLUSIVE_PACK_SPEC
    blocks = [
        blk_paragraph(rt_bold(f"🎁 {p['name']}")),
        blk_table([
            [rt_bold("Юнит"), "🔴 Withered Golden Freddy (Secret, Single)"],
            [rt_bold("Подарки"), f"{p['exclusive_presents']}x Exclusive Present 1 + {p['golden_presents']}x Golden Present"],
            [rt_bold("Валюта"), f"+{p['tokens_bonus']:,} Tokens и +{p['souls_bonus']} Souls"],
            [rt_bold("Цена"), f"⭐ {p['stars']} Stars / 👻 {p['souls']} Souls (1 раз на аккаунт)"],
            [rt_bold("Статус"), "✅ Уже куплен" if bought else "Доступен"],
        ]),
    ]
    if not bought:
        blocks.append(blk_buttons([
            btn_cb(f"⭐ Купить ({p['stars']})", "shop:packs", style="danger"),
            btn_cb(f"👻 Купить ({p['souls']})", "shop:packg", style="success"),
        ]))
    blocks.append(blk_buttons([btn_cb("Назад в Магазин", "shop:home")]))
    await send_rich_screen(target, blocks)


async def _grant_exclusive_pack(uid: int) -> None:
    p = EXCLUSIVE_PACK_SPEC
    await db.update_user(uid, excl_pack_bought=1)
    await db.add_unit(uid, p["unit"], is_shiny=0)
    await db.add_present(uid, "exclusive_present_1", int(p["exclusive_presents"]))
    await db.add_present(uid, "golden_present", int(p["golden_presents"]))
    await db.add_currency(uid, tokens=int(p["tokens_bonus"]), souls=int(p["souls_bonus"]))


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


@router.callback_query(F.data == "shop:pack")
async def cb_shop_pack(cb: CallbackQuery) -> None:
    touch_player(cb.from_user.id)
    await render_pack_detail(cb, cb.from_user.id)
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
        await cb.answer(f"Нужно {m['souls']} Souls.", show_alert=True)
        return
    await db.add_currency(uid, souls=-int(m["souls"]))
    await db.grant_gamepass(uid, gk)
    await db.log_player(uid, "shop", f"Купил GP {m['name']} за {m['souls']} Souls")
    await cb.answer(f"Куплен {m['name']}!", show_alert=True)
    await render_gp_detail(cb, uid, gk)


@router.callback_query(F.data == "shop:packg")
async def cb_shop_packg(cb: CallbackQuery) -> None:
    uid = cb.from_user.id
    touch_player(uid)
    u = await db.get_user(uid)
    if int(u.get("excl_pack_bought") or 0) == 1:
        await cb.answer("Уже куплен.", show_alert=True)
        return
    cost = int(EXCLUSIVE_PACK_SPEC["souls"])
    if int(u["souls"]) < cost:
        await cb.answer(f"Нужно {cost} Souls.", show_alert=True)
        return
    await db.add_currency(uid, souls=-cost)
    await _grant_exclusive_pack(uid)
    await db.log_player(uid, "shop", f"Купил Exclusive Pack за {cost} Souls")
    await cb.answer("🎁 Exclusive Pack получен! Проверьте Инвентарь и Подарки.", show_alert=True)
    await render_pack_detail(cb, uid)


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


@router.callback_query(F.data == "shop:packs")
async def cb_shop_packs(cb: CallbackQuery, bot: Bot) -> None:
    uid = cb.from_user.id
    touch_player(uid)
    u = await db.get_user(uid)
    if int(u.get("excl_pack_bought") or 0) == 1:
        await cb.answer("Exclusive Pack уже куплен.", show_alert=True)
        return
    p = EXCLUSIVE_PACK_SPEC
    try:
        await bot.send_invoice(
            chat_id=cb.message.chat.id,
            title=f"🎁 {p['name']}",
            description="Withered Golden Freddy + 5x Exclusive Present + 1x Golden Present + 10 Souls + 2 500 Tokens",
            payload=f"pack:excl1:{uid}",
            provider_token="",
            currency="XTR",
            prices=[LabeledPrice(label=p["name"], amount=int(p["stars"]))],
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
        if u and int(u.get("excl_pack_bought") or 0) == 1:
            await pcq.answer(ok=False, error_message="Пак уже куплен.")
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
        await _grant_exclusive_pack(uid)
        await db.log_admin(uid, f"Купил Exclusive Pack за {sp.total_amount} Stars")
        await send_rich_screen(m, [
            blk_paragraph(rt_bold("🎁 Exclusive Pack получен!")),
            blk_paragraph("Выданы Withered Golden Freddy, 5x Exclusive Present 1, 1x Golden Present, +10 Souls и +2 500 Tokens."),
            blk_buttons([btn_cb("🎁 Открыть подарки", "pres:home", style="success"), btn_cb("🐻 Инвентарь", "inv:f:all:0")]),
        ], force_new=True)
