"""Игровой и боевой движок Legacy FNTD: без уровней юнитов, без Overclock, с анти-автокликером."""

from __future__ import annotations

import json
import random
import time
from typing import Any, Dict, List, Optional, Tuple

import config
from data_fntd import (
    DAILY_QUESTS,
    DIFFICULTIES,
    ENCHANTS,
    EXCLUSIVE_1_REQUIRED,
    MAP_BY_ID,
    MAP_ORDER,
    PRESENTS,
    RARITIES,
    REMNANTS,
    UNITS,
    WEEKLY_QUESTS,
    fmt_num,
)
from database import db

TURN_DURATION_SEC = 3.0

UNIT_BASE_CD: Dict[str, float] = {
    "freddy":                 2.0,
    "chica":                  2.5,
    "foxy":                   1.5,
    "toy_freddy":             2.5,
    "withered_chica":         2.5,
    "toy_bonnie":             2.0,
    "toy_chica":              2.5,
    "withered_foxy":          3.0,
    "baker_toy_chica":        2.5,
    "bonnie":                 1.0,
    "golden_freddy":          4.0,
    "balloon_boy":            3.0,
    "withered_freddy":        1.0,
    "endo":                   0.0,
    "endo_02":                3.0,
    "puppet":                 4.0,
    "mangle":                 3.5,
    "rockin_bonnie":          3.5,
    "plane_boy":              1.0,
    "withered_bonnie":        1.0,
    "pirate_withered_foxy":   3.5,
    "shadow_freddy":          4.0,
    "withered_golden_freddy": 5.0,
    "marionettes_puppeteer":  5.0,
    "blighted_endo_freddy":   4.0,
    "shadow_bonnie":          4.0,
}

LAST_ACTIVE_TS: Dict[int, float] = {}
LAST_BATTLE_END: Dict[int, float] = {}
ACTIVE_BATTLES: Dict[int, Dict[str, Any]] = {}

# Анти-автокликер (мягкая проверка без ложных банов)
MACRO_LAST_TAP: Dict[int, float] = {}
MACRO_STREAK: Dict[int, int] = {}
MACRO_PENDING: Dict[int, Dict[str, Any]] = {}

_MACRO_CHOICES: Tuple[Tuple[str, str], ...] = (
    ("freddy", "🐻 Freddy"),
    ("chica",  "🐥 Chica"),
    ("foxy",   "🦊 Foxy"),
    ("bonnie", "🐰 Bonnie"),
    ("puppet", "🎭 Puppet"),
)


def reset_runtime_caches() -> None:
    LAST_BATTLE_END.clear()
    ACTIVE_BATTLES.clear()
    MACRO_LAST_TAP.clear()
    MACRO_STREAK.clear()
    MACRO_PENDING.clear()


def touch_player(uid: int) -> None:
    LAST_ACTIVE_TS[int(uid)] = time.monotonic()


def get_playing_count() -> int:
    now = time.monotonic()
    stale = [u for u, ts in LAST_ACTIVE_TS.items() if (now - ts) > 600.0]
    for u in stale:
        LAST_ACTIVE_TS.pop(u, None)
    return len(LAST_ACTIVE_TS)


def get_online_uids() -> List[int]:
    now = time.monotonic()
    return [u for u, ts in list(LAST_ACTIVE_TS.items()) if (now - ts) <= 600.0]


def get_battle_cd_left(uid: int) -> float:
    return max(0.0, float(config.BATTLE_CD_SEC) - (time.monotonic() - LAST_BATTLE_END.get(uid, 0.0)))


def parse_json_list(raw: Any) -> List[str]:
    try:
        arr = json.loads(raw or "[]") if isinstance(raw, str) else (raw or [])
        return [str(x) for x in arr] if isinstance(arr, list) else []
    except Exception:
        return []


def has_gp(u: Optional[Dict[str, Any]], gp_key: str) -> bool:
    if not u:
        return False
    return gp_key in parse_json_list(u.get("gamepasses_json"))


# -------------------- 🛡 АНТИ-АВТОКЛИКЕР --------------------

def get_macro_challenge(uid: int) -> Optional[Dict[str, Any]]:
    ch = MACRO_PENDING.get(uid)
    if not ch:
        return None
    if (time.monotonic() - float(ch.get("ts", 0.0))) > 600.0:
        MACRO_PENDING.pop(uid, None)
        return None
    return ch


def _spawn_macro_challenge(uid: int) -> Dict[str, Any]:
    picked = random.sample(_MACRO_CHOICES, 3)
    ans_k, ans_lbl = random.choice(picked)
    ch = {"answer": ans_k, "answer_lbl": ans_lbl, "choices": picked, "ts": time.monotonic()}
    MACRO_PENDING[uid] = ch
    return ch


def solve_macro_challenge(uid: int, chosen: str) -> Tuple[bool, str]:
    ch = MACRO_PENDING.get(uid)
    if not ch:
        return True, "Проверка уже пройдена."
    if chosen == ch["answer"]:
        MACRO_PENDING.pop(uid, None)
        MACRO_STREAK[uid] = 0
        MACRO_LAST_TAP[uid] = time.monotonic()
        return True, "✅ Проверка пройдена! Можно продолжать играть."
    _spawn_macro_challenge(uid)
    return False, "Неверно! Выберите указанного аниматроника."


async def check_anti_macro(uid: int, context: str = "action") -> Tuple[bool, str, bool]:
    """
    Возвращает `(ok, error_msg, show_challenge)`:
      • Блокирует спам быстрее `0.35с` (анти-кликер).
      • После `35` быстрых действий подряд без 12с паузы ставит проверку 1 из 3 аниматроников.
    """
    if get_macro_challenge(uid):
        return False, "Пройдите проверку анти-автокликера на экране.", True

    now_m = time.monotonic()
    prev = MACRO_LAST_TAP.get(uid, 0.0)
    delta = now_m - prev
    if prev > 0 and delta < float(config.MACRO_MIN_INTERVAL_SEC):
        return False, "⏳ Слишком быстро! Подождите долю секунды.", False

    MACRO_LAST_TAP[uid] = now_m
    if delta > 12.0:
        MACRO_STREAK[uid] = 1
    else:
        MACRO_STREAK[uid] = MACRO_STREAK.get(uid, 0) + 1

    if MACRO_STREAK[uid] >= int(config.MACRO_CHECK_ACTIONS):
        MACRO_STREAK[uid] = 0
        _spawn_macro_challenge(uid)
        await db.log_player(uid, "macro", f"Проверка анти-автокликера ({context}, {config.MACRO_CHECK_ACTIONS} кликов)")
        return False, "🛡 Проверка активности: выберите нужного аниматроника.", True

    return True, "", False


# -------------------- СЕРВЕРНЫЕ БУСТЫ И СТАТЫ ЮНИТОВ (БЕЗ УРОВНЕЙ!) --------------------

def get_server_boosts() -> Dict[str, Any]:
    now = int(time.time())
    lu = db.cfg_int("srv_luck_until")
    tu = db.cfg_int("srv_tokens_until")
    su = db.cfg_int("srv_souls_until")
    xu = db.cfg_int("srv_xp_until")
    return {
        "luck":        max(1.0, db.cfg_float("srv_luck_mult")) if lu > now else 1.0,
        "luck_left":   max(0, lu - now),
        "tokens":      max(1.0, db.cfg_float("srv_tokens_mult")) if tu > now else 1.0,
        "tokens_left": max(0, tu - now),
        "souls":       max(1.0, db.cfg_float("srv_souls_mult")) if su > now else 1.0,
        "souls_left":  max(0, su - now),
        "xp":          max(1.0, db.cfg_float("srv_xp_mult")) if xu > now else 1.0,
        "xp_left":     max(0, xu - now),
    }


def get_player_bonuses(u: Dict[str, Any], ref_active: int = 0) -> Dict[str, Any]:
    gps = set(parse_json_list(u.get("gamepasses_json")))
    srv = get_server_boosts()
    friends_mult = 1.0 + min(0.25, max(0, int(ref_active)) * 0.05)

    inv_cap = config.BASE_INV_CAP + (config.EXTRA_STORAGE_BONUS if "extra_storage" in gps else 0)
    tokens_mult = (1.25 if "vip" in gps else 1.0) * friends_mult * srv["tokens"]
    bp_xp_mult = (1.0 + (0.20 if "vip" in gps else 0.0) + (0.20 if "premium_pass" in gps else 0.0)) * srv["xp"]
    luck_mult = (2.0 if "double_luck" in gps else 1.0) * srv["luck"]
    souls_mult = srv["souls"]

    return {
        "inv_cap": inv_cap,
        "tokens_mult": tokens_mult,
        "xp_mult": bp_xp_mult,
        "luck_mult": luck_mult,
        "souls_mult": souls_mult,
        "friends_pct": int(round((friends_mult - 1.0) * 100)),
        "has_vip": "vip" in gps,
        "has_luck": "double_luck" in gps,
        "has_quick_open": "quick_open" in gps,
        "has_premium_pass": "premium_pass" in gps,
        "gamepasses": gps,
    }


def get_deck_booster_pct(deck: List[Dict[str, Any]]) -> float:
    best = 0.0
    for row in deck:
        m = UNITS.get(str(row["unit_id"]))
        if not m or m["atk_type"] != "Booster":
            continue
        pct = float(m.get("boost_dmg_pct", 24))
        if int(row.get("is_shiny") or 0) == 1:
            pct *= 1.25
        if pct > best:
            best = pct
    return best


def calc_unit_stats(unit_row: Dict[str, Any], booster_pct: float = 0.0) -> Dict[str, Any]:
    """Точные статы юнита (без уровней): сразу 100% реального DPS, КД и Range + Shiny/Энчант/Бустер."""
    uid_k = str(unit_row["unit_id"])
    m = UNITS.get(uid_k)
    if not m:
        return {"dmg": 0, "cd": 2.0, "dps": 0.0, "range": 15.0, "atk_type": "Single", "boss_pct": 0.0, "crit_ch": 0.05}

    shiny_m = 1.25 if int(unit_row.get("is_shiny") or 0) == 1 else 1.0
    ek = str(unit_row.get("enchant") or "")
    em = ENCHANTS.get(ek) or {}
    dmg_ench_m = 1.0 + float(em.get("dmg_pct", 0)) / 100.0
    cd_reduc = min(0.55, float(em.get("cd_pct", 0)) / 100.0)
    rng_m = 1.0 + float(em.get("rng_pct", 0)) / 100.0
    boss_pct = float(em.get("boss_pct", 0)) + float(m.get("boss_bonus", 0.0)) * 100.0

    atk_type = str(m["atk_type"])
    eff_range = round(float(m["range"]) * rng_m, 1)

    if atk_type == "Booster":
        b_pct = float(m.get("boost_dmg_pct", 24)) * (1.25 if shiny_m > 1.0 else 1.0)
        return {
            "dmg": 0, "cd": 0.0, "dps": 0.0, "range": eff_range,
            "atk_type": "Booster", "boost_pct": round(b_pct, 1),
            "boss_pct": 0.0, "crit_ch": 0.0, "slow_pct": 0, "burn": False, "stun_ch": 0.0,
        }

    base_cd = float(UNIT_BASE_CD.get(uid_k, 2.5))
    base_dmg = float(m["max_dps"]) * base_cd
    boost_m = 1.0 + max(0.0, float(booster_pct)) / 100.0
    eff_dmg = max(1, int(round(base_dmg * shiny_m * dmg_ench_m * boost_m)))
    eff_cd = round(max(0.35, base_cd * (1.0 - cd_reduc)), 2)
    eff_dps = round(eff_dmg / eff_cd, 1)

    return {
        "dmg": eff_dmg,
        "cd": eff_cd,
        "dps": eff_dps,
        "range": eff_range,
        "atk_type": atk_type,
        "boost_pct": 0.0,
        "boss_pct": boss_pct,
        "crit_ch": 0.07 + float(m.get("crit_bonus", 0.0)),
        "slow_pct": int(m.get("slow_pct", 0)),
        "burn": bool(m.get("burn", False)),
        "stun_ch": float(m.get("stun_ch", 0.0)),
    }


def calc_deck_summary(deck: List[Dict[str, Any]]) -> Dict[str, Any]:
    bp = get_deck_booster_pct(deck)
    tot_dps = 0.0
    ranges: List[float] = []
    for row in deck:
        st = calc_unit_stats(row, booster_pct=bp)
        tot_dps += float(st["dps"])
        ranges.append(float(st["range"]))
    return {
        "total_dps": round(tot_dps, 1),
        "booster_pct": round(bp, 1),
        "avg_range": round(sum(ranges) / len(ranges), 1) if ranges else 0.0,
        "count": len(deck),
    }


def fmt_unit_label(u_row: Dict[str, Any], short: bool = False) -> str:
    m = UNITS.get(str(u_row["unit_id"]), {"name": str(u_row["unit_id"]), "rar": "uncommon"})
    r_ico = RARITIES.get(m["rar"], RARITIES["uncommon"])["ico"]
    sh = "✨" if int(u_row.get("is_shiny") or 0) else ""
    if short:
        return f"{r_ico}{sh}{m['name'][:13]}"
    ek = str(u_row.get("enchant") or "")
    e_tag = f" [{ENCHANTS[ek]['name']}]" if ek in ENCHANTS else ""
    sn = f" #{int(u_row['serial_num']):04d}" if int(u_row.get("serial_num") or 0) > 0 else ""
    lck = " 🔒" if int(u_row.get("is_locked") or 0) else ""
    return f"{r_ico}{sh} {m['name']}{sn}{e_tag}{lck}"


async def equip_best_deck(uid: int) -> Tuple[int, float]:
    all_u = await db.get_units(uid)
    if not all_u:
        return 0, 0.0
    boosters = [x for x in all_u if UNITS.get(x["unit_id"], {}).get("atk_type") == "Booster"]
    attackers = [x for x in all_u if UNITS.get(x["unit_id"], {}).get("atk_type") != "Booster"]
    attackers.sort(key=lambda x: calc_unit_stats(x)["dps"], reverse=True)

    chosen: List[Dict[str, Any]] = []
    if boosters and len(attackers) >= 2:
        boosters.sort(key=lambda x: int(x.get("is_shiny") or 0), reverse=True)
        chosen.append(boosters[0])
        chosen.extend(attackers[: config.DECK_SIZE - 1])
    else:
        chosen.extend(attackers[: config.DECK_SIZE])
        if len(chosen) < config.DECK_SIZE and boosters:
            chosen.extend(boosters[: config.DECK_SIZE - len(chosen)])

    await db.set_deck_ids(uid, [int(x["id"]) for x in chosen])
    summary = calc_deck_summary(chosen)
    return len(chosen), float(summary["total_dps"])


# -------------------- SUMMON, PRESENTS, REMNANTS И ЭНЧАНТЫ --------------------

async def roll_summon(uid: int, qty: int = 1) -> Tuple[bool, str, Dict[str, Any]]:
    ok_m, err_m, is_ch = await check_anti_macro(uid, "summon")
    if not ok_m:
        return False, err_m, {"macro": is_ch}

    qty = 10 if int(qty) >= 10 else 1
    cost = config.SUMMON_COST_10 if qty == 10 else config.SUMMON_COST_1
    u = await db.get_user(uid)
    if not u:
        return False, "Игрок не найден.", {}
    bon = get_player_bonuses(u, ref_active=await db.get_ref_active_count(uid))

    cur_units = await db.get_units(uid)
    if len(cur_units) >= bon["inv_cap"]:
        return False, f"Инвентарь полон ({len(cur_units)}/{bon['inv_cap']}). Удалите лишних или купите Extra Storage.", {}
    if int(u["tokens"]) < cost:
        return False, f"Нужно {cost:,} Tokens (у вас {int(u['tokens']):,}).", {}

    banner, _ = await db.get_or_rotate_banner(force=False)
    auto_del = set(parse_json_list(u.get("auto_delete_json")))
    pity = int(u.get("pity_secret") or 0)
    luck = float(bon["luck_mult"])

    r_keys = list(RARITIES.keys())
    r_weights = [
        float(RARITIES[rk]["summon_w"]) * (luck if rk in ("mythical", "secret", "nightmare") else 1.0)
        for rk in r_keys
    ]

    await db.add_currency(uid, tokens=-cost)

    results: List[Dict[str, Any]] = []
    rare_hits: List[str] = []
    del_cnt = 0

    for _ in range(qty):
        pity += 1
        if pity >= config.SECRET_PITY_MAX:
            rar_pick = "secret"
            pity = 0
        else:
            rar_pick = random.choices(r_keys, weights=r_weights, k=1)[0]
            if rar_pick in ("secret", "nightmare"):
                pity = 0

        pool = [k for k, m in UNITS.items() if m["rar"] == rar_pick and m.get("in_summon")] or ["freddy"]
        featured = banner.get(rar_pick)
        picked_uid = featured if (featured in pool and len(pool) > 1 and random.random() < 0.65) else random.choice(pool)

        sh = 1 if (random.random() * 100.0) < config.SHINY_CHANCE_PCT else 0
        should_del = (rar_pick in auto_del) and (rar_pick in ("uncommon", "rare", "epic")) and (sh == 0)
        if should_del:
            del_cnt += 1
            results.append({"unit_id": picked_uid, "shiny": 0, "serial": 0, "deleted": True})
        else:
            _, sn = await db.add_unit(uid, picked_uid, is_shiny=sh)
            results.append({"unit_id": picked_uid, "shiny": sh, "serial": sn, "deleted": False})
            if rar_pick in ("secret", "nightmare"):
                lbl = f"{RARITIES[rar_pick]['ico']}{'✨' if sh else ''} {UNITS[picked_uid]['name']} #{sn:04d}"
                rare_hits.append(lbl)
                await db.log_player(uid, rar_pick, f"Выбил {lbl} из Summon")

    await db.update_user(uid, pity_secret=pity)
    await db.inc_quest(uid, "summons", qty)
    return True, f"Summon x{qty} (-{cost:,} Tokens)", {
        "results": results, "rare_hits": rare_hits, "deleted": del_cnt, "pity": pity,
    }


async def open_present_or_remnant(uid: int, item_key: str, qty: int = 1) -> Tuple[bool, str, Dict[str, Any]]:
    ok_m, err_m, is_ch = await check_anti_macro(uid, "present")
    if not ok_m:
        return False, err_m, {"macro": is_ch}

    u = await db.get_user(uid)
    if not u:
        return False, "Игрок не найден.", {}
    bon = get_player_bonuses(u)
    qty = 10 if (int(qty) >= 10 and bon["has_quick_open"]) else 1

    cur_units = await db.get_units(uid)
    if len(cur_units) + qty > bon["inv_cap"]:
        return False, f"Не хватает места в инвентаре ({len(cur_units)}/{bon['inv_cap']}).", {}

    is_present = item_key in PRESENTS
    is_remnant = item_key in REMNANTS
    if not is_present and not is_remnant:
        return False, "Предмет не найден.", {}
    if not await db.consume_present(uid, item_key, qty):
        return False, f"У вас недостаточно предметов для открытия x{qty}.", {}

    results, rare_hits = [], []
    for _ in range(qty):
        if is_present:
            drops = PRESENTS[item_key]["drops"]
            picked = random.choices([x[0] for x in drops], weights=[x[1] for x in drops], k=1)[0]
        else:
            picked = random.choice(REMNANTS[item_key]["pool"])
        sh = 1 if (random.random() * 100.0) < config.SHINY_CHANCE_PCT else 0
        _, sn = await db.add_unit(uid, picked, is_shiny=sh)
        results.append({"unit_id": picked, "shiny": sh, "serial": sn})
        rar = UNITS[picked]["rar"]
        if rar in ("secret", "nightmare"):
            lbl = f"{RARITIES[rar]['ico']}{'✨' if sh else ''} {UNITS[picked]['name']} #{sn:04d}"
            rare_hits.append(lbl)
            await db.log_player(uid, rar, f"Выбил {lbl} из {item_key}")

    have_ex1, sb_cl = await db.get_exclusive1_progress(uid)
    sb_ready = (len(have_ex1) == len(EXCLUSIVE_1_REQUIRED)) and (not sb_cl)
    item_name = PRESENTS[item_key]["name"] if is_present else REMNANTS[item_key]["name"]
    return True, f"Открыто {item_name} x{qty}", {"results": results, "rare_hits": rare_hits, "sb_ready": sb_ready}


async def roll_unit_enchant(uid: int, inst_id: int) -> Tuple[bool, str, str]:
    ok_m, err_m, is_ch = await check_anti_macro(uid, "enchant")
    if not ok_m:
        return False, err_m, "__MACRO__" if is_ch else ""

    u = await db.get_user(uid)
    if not u:
        return False, "Игрок не найден.", ""
    unit = await db.get_unit(uid, inst_id)
    if not unit:
        return False, "Юнит не найден.", ""
    if UNITS.get(str(unit["unit_id"]), {}).get("atk_type") == "Booster":
        return False, "Бустеру (Endo) энчанты не требуются.", ""
    if int(u["souls"]) < config.ENCHANT_COST_SOULS:
        return False, f"Нужно {config.ENCHANT_COST_SOULS} Soul (у вас {int(u['souls'])}).", ""

    keys = list(ENCHANTS.keys())
    weights = [float(ENCHANTS[k]["w"]) for k in keys]
    picked = random.choices(keys, weights=weights, k=1)[0]

    await db.add_currency(uid, souls=-config.ENCHANT_COST_SOULS)
    await db.set_unit_enchant(uid, inst_id, picked)
    await db.inc_quest(uid, "ench", 1)

    em = ENCHANTS[picked]
    if picked in ("shadow", "puppets_nightmare"):
        await db.log_player(uid, "enchant", f"Выбил {em['name']} на {UNITS[unit['unit_id']]['name']}")
    return True, f"Выпал энчант: {em['name']} ({em['desc']})", picked


# -------------------- ПЕРЕРАБОТАННЫЙ БОЕВОЙ ДВИЖОК (БЕЗ OVERCLOCK, АВТО-БОИ) --------------------

_WAVE_ENEMY_NAMES: Dict[int, Tuple[str, ...]] = {
    1: ("Zombie Freddy", "Zombie Bonnie", "Zombie Chica", "Pirate Foxy"),
    2: ("Broken Toy Freddy", "Withered Scout", "Shadow Walker", "Mangled Drone"),
}


def _build_wave_enemies(
    game_num: int,
    wave_idx: int,
    scale: float,
    is_boss_wave: bool,
    boss_name: str,
    diff_key: str = "normal",
    map_speed: str = "Normal",
) -> List[Dict[str, Any]]:
    names = _WAVE_ENEMY_NAMES.get(game_num, _WAVE_ENEMY_NAMES[1])
    hard_plus = diff_key in ("hard", "impossible", "nightmare")
    base_start = 24.0 if map_speed == "Fast" else (30.0 if map_speed in ("Slow", "Long") else 27.0)
    enemies: List[Dict[str, Any]] = []

    if is_boss_wave:
        guard_hp = max(70, int(round(145 * scale)))
        armor_hp = max(110, int(round(220 * scale)))
        boss_hp = max(310, int(round(640 * scale)))
        enemies.append({
            "name": f"💨 {names[0]}", "hp": int(guard_hp * 0.8), "max_hp": int(guard_hp * 0.8),
            "dist": base_start, "speed": 1.85, "is_boss": False, "armor": 0.0,
            "base_dmg": 22, "burn": 0, "slow": 0, "stun": 0,
        })
        enemies.append({
            "name": f"🛡 {names[1]}", "hp": armor_hp, "max_hp": armor_hp,
            "dist": base_start + 3.0, "speed": 0.95, "is_boss": False, "armor": 0.20,
            "base_dmg": 34, "burn": 0, "slow": 0, "stun": 0,
        })
        if hard_plus:
            enemies.append({
                "name": f"💨 {names[3]}", "hp": guard_hp, "max_hp": guard_hp,
                "dist": base_start + 5.5, "speed": 1.95, "is_boss": False, "armor": 0.0,
                "base_dmg": 24, "burn": 0, "slow": 0, "stun": 0,
            })
        enemies.append({
            "name": boss_name, "hp": boss_hp, "max_hp": boss_hp,
            "dist": base_start + 8.5, "speed": 0.92, "is_boss": True, "armor": 0.15 if hard_plus else 0.0,
            "base_dmg": 75, "burn": 0, "slow": 0, "stun": 0,
        })
        return enemies

    cnt = 4 if wave_idx == 1 else (5 if (hard_plus and wave_idx >= 2) else 4)
    wave_m = 0.90 if wave_idx == 1 else (1.25 if wave_idx == 2 else 1.65)
    for i in range(cnt):
        is_sprinter = (i == cnt - 1) or (hard_plus and i == cnt - 2 and wave_idx >= 3)
        is_armored = (i == 0 and wave_idx >= 2)
        if is_armored:
            ehp = max(60, int(round(165 * scale * wave_m)))
            nm, spd, arm, bd = f"🛡 {names[i % len(names)]}", 0.92, 0.20, 34
        elif is_sprinter:
            ehp = max(40, int(round(90 * scale * wave_m)))
            nm, spd, arm, bd = f"💨 {names[i % len(names)]}", 1.95, 0.0, 22
        else:
            ehp = max(45, int(round(115 * scale * wave_m)))
            nm, spd, arm, bd = names[i % len(names)], 1.25, 0.0, 24
        enemies.append({
            "name": nm, "hp": ehp, "max_hp": ehp,
            "dist": base_start + i * 2.4, "speed": spd,
            "is_boss": False, "armor": arm,
            "base_dmg": bd, "burn": 0, "slow": 0, "stun": 0,
        })
    return enemies


def _build_battle_towers(deck: List[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], float]:
    bp = get_deck_booster_pct(deck)
    towers: List[Dict[str, Any]] = []
    for row in deck:
        st = calc_unit_stats(row, booster_pct=bp)
        m = UNITS[str(row["unit_id"])]
        towers.append({
            "unit_id": str(row["unit_id"]),
            "name": m["name"],
            "rar": m["rar"],
            "atk_type": st["atk_type"],
            "dmg": int(st["dmg"]),
            "cd": float(st["cd"]),
            "cd_left": float(st["cd"]),
            "dps": float(st["dps"]),
            "range": float(st["range"]),
            "boss_pct": float(st["boss_pct"]),
            "crit_ch": float(st["crit_ch"]),
            "slow_pct": int(st["slow_pct"]),
            "burn": bool(st["burn"]),
            "stun_ch": float(st["stun_ch"]),
            "boost_pct": float(st.get("boost_pct", 0.0)),
            "is_shiny": int(row.get("is_shiny") or 0),
        })
    return towers, bp


def create_story_battle(uid: int, map_id: str, diff_key: str, deck: List[Dict[str, Any]], speed: int = 2) -> Dict[str, Any]:
    m = MAP_BY_ID[map_id]
    d = DIFFICULTIES[diff_key]
    # Сбалансированная хардкор-кривая под юнитов без уровней (100% реального DPS со старта)
    scale = 1.95 * (float(m["power"]) ** 1.55) * (float(d["hp_m"]) ** 1.42)
    towers, bp = _build_battle_towers(deck)

    session: Dict[str, Any] = {
        "mode": "story",
        "uid": uid,
        "map_id": map_id,
        "game_num": int(m["game"]),
        "diff": diff_key,
        "map_speed": str(m["speed"]),
        "title": f"{m['id']} {m['name']} ({d['ico']} {d['name']})",
        "boss_name": str(m["boss"]),
        "scale": scale,
        "wave": 1,
        "max_waves": 4,
        "turn": 0,
        "elapsed": 0.0,
        "base_hp": 100,
        "max_base_hp": 100,
        "speed": max(1, min(3, int(speed))),
        "skip_req": False,
        "quit_req": False,
        "running": False,
        "towers": towers,
        "booster_pct": bp,
        "enemies": _build_wave_enemies(int(m["game"]), 1, scale, False, str(m["boss"]), diff_key, str(m["speed"])),
        "logs": ["⚔️ Бой начался — Волна 1/4!"],
        "status": "active",
    }
    ACTIVE_BATTLES[uid] = session
    return session


def create_endless_battle(uid: int, game_num: int, deck: List[Dict[str, Any]], speed: int = 2) -> Dict[str, Any]:
    game_num = 2 if int(game_num) == 2 else 1
    base_scale = 2.40 if game_num == 1 else 7.20
    towers, bp = _build_battle_towers(deck)

    session: Dict[str, Any] = {
        "mode": "endless",
        "uid": uid,
        "map_id": f"endless{game_num}",
        "game_num": game_num,
        "diff": "hard" if game_num == 2 else "normal",
        "map_speed": "Normal",
        "title": f"♾ Endless {game_num}",
        "boss_name": "Endless Overlord",
        "base_scale": base_scale,
        "scale": base_scale,
        "wave": 1,
        "max_waves": 9999,
        "waves_cleared": 0,
        "turn": 0,
        "elapsed": 0.0,
        "base_hp": 100,
        "max_base_hp": 100,
        "speed": max(1, min(3, int(speed))),
        "skip_req": False,
        "quit_req": False,
        "running": False,
        "towers": towers,
        "booster_pct": bp,
        "enemies": _build_wave_enemies(game_num, 1, base_scale, False, "Endless Overlord", "hard" if game_num == 2 else "normal", "Normal"),
        "logs": [f"♾ Endless {game_num} — Волна 1 началась!"],
        "status": "active",
        "acc_tokens": 0,
        "acc_souls": 0,
        "acc_presents": [],
    }
    ACTIVE_BATTLES[uid] = session
    return session


def _apply_tower_hit(tw: Dict[str, Any], enemies: List[Dict[str, Any]]) -> Tuple[int, int, bool]:
    """Возвращает (нанесённый_урон, убийства, был_ли_крит) для чистой сводки хода."""
    in_range = [e for e in enemies if e["hp"] > 0 and float(e["dist"]) <= float(tw["range"]) + 0.01]
    if not in_range:
        return 0, 0, False
    in_range.sort(key=lambda e: float(e["dist"]))

    atk_type = str(tw["atk_type"])
    lead = in_range[0]
    excess_rng = max(0.0, float(tw["range"]) - float(lead["dist"]))
    crit_ch = min(0.45, float(tw["crit_ch"]) + min(0.15, excess_rng * 0.004))

    def _roll_dmg(tgt: Dict[str, Any], mult: float = 1.0) -> Tuple[int, bool]:
        is_crit = random.random() < crit_ch
        boss_m = (1.0 + float(tw["boss_pct"]) / 100.0) if tgt.get("is_boss") else 1.0
        arm_m = 1.0 if is_crit else (1.0 - float(tgt.get("armor") or 0.0))
        val = float(tw["dmg"]) * mult * boss_m * arm_m * (1.45 if is_crit else 1.0) * random.uniform(0.95, 1.05)
        return max(1, int(round(val))), is_crit

    def _apply_fx(tgt: Dict[str, Any]) -> None:
        if tw.get("burn") and random.random() < 0.35:
            tgt["burn"] = 2
        if int(tw.get("slow_pct") or 0) > 0:
            tgt["slow"] = 2
        if float(tw.get("stun_ch") or 0.0) > 0:
            if random.random() < float(tw["stun_ch"]) * (0.5 if tgt.get("is_boss") else 1.0):
                tgt["stun"] = 1

    kills = 0
    tot_dealt = 0
    had_crit = False

    if atk_type == "Single":
        d, cr = _roll_dmg(lead, 1.0); had_crit = cr
        dealt = min(lead["hp"], d); lead["hp"] -= dealt; tot_dealt += dealt; _apply_fx(lead)
        if lead["hp"] <= 0: kills += 1
    elif atk_type == "Dual":
        for _ in range(2):
            alive_r = [e for e in in_range if e["hp"] > 0]
            if not alive_r: break
            tgt = alive_r[0]
            d, cr = _roll_dmg(tgt, 0.50); had_crit = had_crit or cr
            dealt = min(tgt["hp"], d); tgt["hp"] -= dealt; tot_dealt += dealt; _apply_fx(tgt)
            if tgt["hp"] <= 0: kills += 1
    elif atk_type == "Continuous":
        d_pool, cr = _roll_dmg(lead, 1.0); had_crit = cr; rem_d = d_pool
        for tgt in in_range:
            if rem_d <= 0: break
            if tgt["hp"] <= 0: continue
            dealt = min(tgt["hp"], rem_d); tgt["hp"] -= dealt; rem_d -= dealt; tot_dealt += dealt; _apply_fx(tgt)
            if tgt["hp"] <= 0: kills += 1
    elif atk_type == "Splash":
        for idx_s, tgt in enumerate(in_range[:2]):
            d, cr = _roll_dmg(tgt, 1.0 if idx_s == 0 else 0.70); had_crit = had_crit or cr
            dealt = min(tgt["hp"], d); tgt["hp"] -= dealt; tot_dealt += dealt; _apply_fx(tgt)
            if tgt["hp"] <= 0: kills += 1
    elif atk_type == "AOE":
        for tgt in in_range:
            d, cr = _roll_dmg(tgt, 1.0); had_crit = had_crit or cr
            dealt = min(tgt["hp"], d); tgt["hp"] -= dealt; tot_dealt += dealt; _apply_fx(tgt)
            if tgt["hp"] <= 0: kills += 1

    return tot_dealt, kills, had_crit


def step_battle_turn(st: Dict[str, Any]) -> Dict[str, Any]:
    """Один 3-секундный шаг боя с точным дробным КД и чистым понятным логом."""
    if st["status"] != "active":
        return st

    st["turn"] = int(st["turn"]) + 1
    st["elapsed"] = round(float(st["elapsed"]) + TURN_DURATION_SEC, 1)

    enemies: List[Dict[str, Any]] = st["enemies"]
    towers: List[Dict[str, Any]] = st["towers"]
    turn_logs: List[str] = []

    for e in enemies:
        if e["hp"] > 0 and int(e.get("burn") or 0) > 0:
            bd = max(6, int(e["max_hp"] * 0.05))
            e["hp"] = max(0, e["hp"] - bd)
            e["burn"] -= 1

    dt = 0.1
    steps = int(round(TURN_DURATION_SEC / dt))
    # Агрегируем статистику за 3с ход по имени башни, чтобы лог был чистым и понятным
    dmg_by_tower: Dict[str, List[Any]] = {}  # name -> [tot_dmg, shots, kills, crit]

    for _ in range(steps):
        alive = [e for e in enemies if e["hp"] > 0]
        if not alive:
            break
        for e in alive:
            if int(e.get("stun") or 0) > 0:
                continue
            spd = float(e["speed"]) * (0.75 if int(e.get("slow") or 0) > 0 else 1.0)
            e["dist"] = max(0.0, float(e["dist"]) - spd * dt)

        for tw in towers:
            if tw["atk_type"] == "Booster":
                continue
            tw["cd_left"] = max(0.0, float(tw["cd_left"]) - dt)
            if tw["cd_left"] <= 1e-6:
                dealt, kills, crit = _apply_tower_hit(tw, enemies)
                if dealt > 0:
                    tw["cd_left"] = float(tw["cd"])
                    rec = dmg_by_tower.setdefault(tw["name"], [0, 0, 0, False])
                    rec[0] += dealt
                    rec[1] += 1
                    rec[2] += kills
                    rec[3] = rec[3] or crit

        for e in enemies:
            if e["hp"] > 0 and float(e["dist"]) <= 0.001:
                bdmg = int(e["base_dmg"])
                st["base_hp"] = max(0, int(st["base_hp"]) - bdmg)
                e["hp"] = 0
                turn_logs.append(f"⚠️ {e['name']} прорвался к Базе (-{bdmg} HP)")
                if st["base_hp"] <= 0:
                    st["status"] = "lost"
                    break
        if st["status"] == "lost":
            break

    for e in enemies:
        if int(e.get("slow") or 0) > 0: e["slow"] -= 1
        if int(e.get("stun") or 0) > 0: e["stun"] -= 1

    # Формируем чистые строки событий хода
    for t_name, (tdmg, shots, kills, crit) in sorted(dmg_by_tower.items(), key=lambda kv: kv[1][0], reverse=True)[:3]:
        sh_s = f" ×{shots}" if shots > 1 else ""
        cr_s = " 💥" if crit else ""
        kl_s = f" (💀{kills})" if kills else ""
        turn_logs.append(f"⚔️ {t_name}{sh_s}: -{fmt_num(tdmg)}{cr_s}{kl_s}")

    if not turn_logs:
        nearest = min((float(e["dist"]) for e in enemies if e["hp"] > 0), default=0.0)
        turn_logs.append(f"🏃 Враги приближаются (до Базы {nearest:.1f}м), башни ждут вход в Range")

    st["logs"] = turn_logs[-4:]

    if st["status"] == "lost":
        st["logs"].append("💀 База разрушена!")
        return st

    if not any(e["hp"] > 0 for e in enemies):
        if st["mode"] == "story":
            if int(st["wave"]) >= int(st["max_waves"]):
                st["status"] = "won"
                st["logs"].append(f"🏆 Босс {st['boss_name']} повержен!")
            else:
                st["wave"] = int(st["wave"]) + 1
                is_boss = int(st["wave"]) == int(st["max_waves"])
                st["enemies"] = _build_wave_enemies(
                    int(st["game_num"]), int(st["wave"]), float(st["scale"]),
                    is_boss, str(st["boss_name"]), str(st.get("diff") or "normal"), str(st.get("map_speed") or "Normal"),
                )
                st["logs"].append(f"🚨 БОСС-ВОЛНА {st['wave']}/4: {st['boss_name']}!" if is_boss else f"➡️ Волна {st['wave']}/4!")
        else:
            w_done = int(st["wave"])
            st["waves_cleared"] = w_done
            g_num = int(st["game_num"])
            st["acc_tokens"] += int(round((24 + w_done * 5) * (1.35 if g_num == 2 else 1.0)))
            if w_done % 5 == 0:
                st["acc_souls"] += 1 + (1 if w_done >= 25 else 0)
            if w_done >= 20 and w_done % 10 == 0 and random.random() < 0.40:
                st["acc_presents"].append("pirate_foxy_present")
            elif w_done % 10 == 0:
                st["acc_presents"].append("puppet_present" if (g_num == 2 and random.random() < 0.30) else "rare_present")

            if w_done % 10 == 0:
                st["status"] = "checkpoint"
                st["skip_req"] = False
                st["logs"].append(f"🏁 Чекпоинт Endless: {w_done} волн пройдено!")
            else:
                _spawn_next_endless_wave(st)

    return st


def _spawn_next_endless_wave(st: Dict[str, Any]) -> None:
    st["wave"] = int(st["wave"]) + 1
    w = int(st["wave"])
    st["scale"] = float(st["base_scale"]) * (1.0 + (w - 1) * 0.28 + ((w - 1) ** 1.50) * 0.07)
    is_boss = (w % 5 == 0)
    st["enemies"] = _build_wave_enemies(
        int(st["game_num"]), ((w - 1) % 3) + 1, float(st["scale"]), is_boss,
        f"Endless {'Mega ' if w % 10 == 0 else ''}Boss W{w}",
        "nightmare" if w >= 20 else ("hard" if w >= 10 else "normal"),
        "Fast" if w >= 15 else "Normal",
    )
    st["status"] = "active"
    st["logs"].append(f"➡️ Endless Волна {w}!")


def continue_endless_after_checkpoint(uid: int) -> bool:
    st = ACTIVE_BATTLES.get(uid)
    if not st or st["mode"] != "endless" or st["status"] != "checkpoint":
        return False
    _spawn_next_endless_wave(st)
    return True


async def finalize_story_battle(uid: int, st: Dict[str, Any]) -> Dict[str, Any]:
    ACTIVE_BATTLES.pop(uid, None)
    LAST_BATTLE_END[uid] = time.monotonic()

    u = await db.get_user(uid)
    bon = get_player_bonuses(u, ref_active=await db.get_ref_active_count(uid))
    m = MAP_BY_ID[str(st["map_id"])]
    d = DIFFICULTIES[str(st["diff"])]
    won = st["status"] == "won"

    if not won:
        cons_t = max(15, int(round(int(m["tokens"]) * 0.10 * bon["tokens_mult"])))
        await db.add_currency(uid, tokens=cons_t)
        return {
            "won": False, "tokens": cons_t, "souls": 0, "presents": [],
            "bp_xp": 0, "crowns": 0, "clan_note": "", "badges": [], "unlocked_next": None,
        }

    tokens_won = max(50, int(round(int(m["tokens"]) * float(d["rew_m"]) * bon["tokens_mult"])))
    souls_won = 0
    if st["diff"] == "nightmare" and random.random() < 0.30:
        souls_won = random.randint(1, 3) if int(m["game"]) == 1 else random.randint(2, 5)
    elif st["diff"] == "impossible" and random.random() < 0.18:
        souls_won = random.randint(1, 2)
    elif st["diff"] == "hard" and random.random() < 0.08:
        souls_won = 1
    souls_won = int(round(souls_won * bon["souls_mult"]))

    presents_got: List[str] = []
    if st["diff"] == "easy" and random.random() < 0.12:
        presents_got.append("uncommon_present")
    elif st["diff"] == "normal" and random.random() < 0.16:
        presents_got.append("rare_present")
    elif st["diff"] == "hard" and random.random() < 0.20:
        presents_got.append("epic_present" if random.random() < 0.7 else "endo_present")
    elif st["diff"] == "impossible" and random.random() < 0.24:
        presents_got.append("puppet_present" if int(m["game"]) == 2 else "endo_present")
    elif st["diff"] == "nightmare" and random.random() < 0.32:
        if int(m["game"]) == 2:
            presents_got.append(random.choices(["puppet_present", "mythic_present", "secret_present", "golden_present"], weights=[45, 30, 15, 10], k=1)[0])
        else:
            presents_got.append(random.choices(["endo_present", "mythic_present", "golden_present", "secret_present"], weights=[45, 30, 15, 10], k=1)[0])

    await db.add_currency(uid, tokens=tokens_won, souls=souls_won)
    for pk in presents_got:
        await db.add_present(uid, pk, 1)

    bp_gain = await db.add_bp_xp(uid, int(round(18 * float(d["xp_m"]))))
    crowns_got, clan_note = await db.add_clan_crowns(uid, int(d["crowns"]))

    unlocked = parse_json_list(u.get("unlocked_maps_json"))
    unlocked_next: Optional[str] = None
    cur_idx = MAP_ORDER.index(str(st["map_id"]))
    if cur_idx + 1 < len(MAP_ORDER):
        nxt_id = MAP_ORDER[cur_idx + 1]
        if nxt_id not in unlocked:
            unlocked.append(nxt_id)
            unlocked_next = nxt_id

    await db.update_user(
        uid,
        wins=int(u.get("wins") or 0) + 1,
        nm_wins=int(u.get("nm_wins") or 0) + (1 if st["diff"] == "nightmare" else 0),
        unlocked_maps_json=json.dumps(unlocked),
    )
    await db.inc_quest(uid, "wins", 1)
    if st["diff"] == "nightmare":
        await db.inc_quest(uid, "nm_win", 1)

    badges_got: List[str] = []
    for bid, cond in (("win_game", True), ("comp_game1", str(st["map_id"]) == "1.6"), ("comp_game2", str(st["map_id"]) == "2.6")):
        if cond:
            b = await db.unlock_badge(uid, bid)
            if b:
                badges_got.append(b)

    ref_activated = await db.activate_referral_if_ready(uid)
    return {
        "won": True,
        "tokens": tokens_won,
        "souls": souls_won,
        "presents": presents_got,
        "bp_xp": bp_gain,
        "crowns": crowns_got,
        "clan_note": clan_note,
        "badges": badges_got,
        "unlocked_next": unlocked_next,
        "ref_activated": ref_activated,
    }


async def finalize_endless_battle(uid: int, st: Dict[str, Any], cashout: bool = False) -> Dict[str, Any]:
    ACTIVE_BATTLES.pop(uid, None)
    LAST_BATTLE_END[uid] = time.monotonic()

    u = await db.get_user(uid)
    bon = get_player_bonuses(u, ref_active=await db.get_ref_active_count(uid))

    waves = int(st.get("waves_cleared") or 0)
    keep_ratio = 1.0 if cashout else 0.45
    tokens_won = int(round(int(st.get("acc_tokens") or 0) * keep_ratio * bon["tokens_mult"]))
    souls_won = int(round(int(st.get("acc_souls") or 0) * keep_ratio * bon["souls_mult"]))
    presents_got = list(st.get("acc_presents") or []) if cashout else list(st.get("acc_presents") or [])[:1]

    if tokens_won or souls_won:
        await db.add_currency(uid, tokens=tokens_won, souls=souls_won)
    for pk in presents_got:
        await db.add_present(uid, pk, 1)

    bp_gain = await db.add_bp_xp(uid, waves * 4) if waves > 0 else 0
    crowns_got, clan_note = (0, "")
    if waves >= 10:
        crowns_got, clan_note = await db.add_clan_crowns(uid, max(2, waves // 2))
    if waves > 0:
        await db.inc_quest(uid, "end_w", waves)

    col = "endless2_best" if int(st["game_num"]) == 2 else "endless1_best"
    old_best = int(u.get(col) or 0)
    new_record = waves > old_best
    if new_record:
        await db.update_user(uid, **{col: waves})

    return {
        "waves": waves,
        "cashout": cashout,
        "new_record": new_record,
        "tokens": tokens_won,
        "souls": souls_won,
        "presents": presents_got,
        "bp_xp": bp_gain,
        "crowns": crowns_got,
        "clan_note": clan_note,
    }


async def claim_afk_area(uid: int) -> Tuple[bool, str]:
    u = await db.get_user(uid)
    started = int((u or {}).get("afk_started_at") or 0)
    if not u or started <= 0:
        return False, "AFK Area не запущена."
    elapsed = max(0, int(time.time()) - started)
    if elapsed < 60:
        return False, f"Подождите хотя бы 1 минуту (прошло {elapsed}с)."
    mins = min(config.AFK_MAX_MINUTES, elapsed // 60)
    bon = get_player_bonuses(u, ref_active=await db.get_ref_active_count(uid))
    tokens = int(round(mins * 5 * bon["tokens_mult"]))
    souls = (1 if (mins >= 30 and random.random() < 0.40) else 0) + (1 if mins >= 60 else 0)
    await db.update_user(uid, afk_started_at=0)
    await db.add_currency(uid, tokens=tokens, souls=souls)
    s_txt = f", +{souls} Souls" if souls else ""
    return True, f"AFK Area ({mins}м): +{tokens:,} Tokens{s_txt}"


async def claim_quest(uid: int, q_key: str, weekly: bool = False) -> Tuple[bool, str]:
    pool = WEEKLY_QUESTS if weekly else DAILY_QUESTS
    spec = next((q for q in pool if q[0] == q_key), None)
    if not spec:
        return False, "Квест не найден."
    _, sk, tgt, title, rt, rs, pkey = spec
    qst = await db.get_quests_state(uid, weekly=weekly)
    val, claimed = qst.get(sk, (0, False))
    if claimed:
        return False, "Квест уже сдан."
    if val < tgt:
        return False, f"Не выполнено ({val}/{tgt})."
    await db.mark_quest_claimed(uid, sk, weekly=weekly)
    await db.add_currency(uid, tokens=rt, souls=rs)
    p_note = ""
    if pkey and pkey in PRESENTS:
        await db.add_present(uid, pkey, 1)
        p_note = f", +1x {PRESENTS[pkey]['name']}"
    return True, f"Квест «{title}»: +{rt:,} Tokens, +{rs} Souls{p_note}"
