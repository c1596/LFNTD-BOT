"""Игровые данные Legacy Five Nights TD (v1.0 — Season 1, точный канон)."""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

# -------------------- РЕДКОСТИ И ШАНСЫ SUMMON (РОВНО 100.00%) --------------------

RARITIES: Dict[str, Dict[str, Any]] = {
    "uncommon":  {"name": "Uncommon",  "ico": "🟢", "order": 1, "summon_w": 50.00, "sell": 15},
    "rare":      {"name": "Rare",      "ico": "🔵", "order": 2, "summon_w": 30.00, "sell": 35},
    "epic":      {"name": "Epic",      "ico": "🟣", "order": 3, "summon_w": 17.74, "sell": 80},
    "mythical":  {"name": "Mythical",  "ico": "🟡", "order": 4, "summon_w":  2.00, "sell": 250},
    "secret":    {"name": "Secret",    "ico": "🔴", "order": 5, "summon_w":  0.25, "sell": 750},
    "nightmare": {"name": "Nightmare", "ico": "🖤", "order": 6, "summon_w":  0.01, "sell": 2500},
}

ATK_TYPE_LABELS: Dict[str, str] = {
    "Single":     "Single (1 цель)",
    "Dual":       "Dual (2 одиночных выстрела)",
    "Continuous": "Continuous (очередь без оверкилла)",
    "Splash":     "Splash (сплеш 2 цели)",
    "AOE":        "AOE (вся волна)",
    "Booster":    "Booster (+24% урона команде)",
}

# -------------------- ВСЕ 26 ЮНИТОВ v1.0 --------------------
# max_dps — финальный DPS на 25 ур. (100% по канону Legacy FNTD);
# range — радиус (влияет на крит/перехват); base_hp — прочность на 1 ур.;
# in_summon — падает ли в основном Summon-баннере.

UNITS: Dict[str, Dict[str, Any]] = {
    # Uncommon (2)
    "freddy": {
        "name": "Freddy", "rar": "uncommon", "atk_type": "Single",
        "max_dps": 36, "range": 16, "base_hp": 110, "in_summon": True,
        "source": "Summon (50%), Uncommon Present",
    },
    "chica": {
        "name": "Chica", "rar": "uncommon", "atk_type": "Splash",
        "max_dps": 32, "range": 15, "base_hp": 100, "in_summon": True,
        "source": "Summon (50%), Uncommon Present",
    },
    # Rare (3)
    "foxy": {
        "name": "Foxy", "rar": "rare", "atk_type": "Single",
        "max_dps": 64, "range": 18, "base_hp": 125, "in_summon": True, "crit_bonus": 0.06,
        "source": "Summon (30%), Rare Present",
    },
    "toy_freddy": {
        "name": "Toy Freddy", "rar": "rare", "atk_type": "Single",
        "max_dps": 58, "range": 17, "base_hp": 170, "in_summon": True,
        "source": "Summon (30%), Rare Present",
    },
    "withered_chica": {
        "name": "Withered Chica", "rar": "rare", "atk_type": "Splash",
        "max_dps": 68, "range": 18, "base_hp": 150, "in_summon": False,
        "source": "Exclusive Present 1 (60%)",
    },
    # Epic (4)
    "toy_bonnie": {
        "name": "Toy Bonnie", "rar": "epic", "atk_type": "Single",
        "max_dps": 96, "range": 20, "base_hp": 175, "in_summon": True,
        "source": "Summon (17.74%), Epic Present",
    },
    "toy_chica": {
        "name": "Toy Chica", "rar": "epic", "atk_type": "Splash",
        "max_dps": 88, "range": 19, "base_hp": 165, "in_summon": True,
        "source": "Summon (17.74%), Epic Present",
    },
    "withered_foxy": {
        "name": "Withered Foxy", "rar": "epic", "atk_type": "Dual",
        "max_dps": 115, "range": 20, "base_hp": 180, "in_summon": False,
        "source": "Exclusive Present 1 (35%)",
    },
    "baker_toy_chica": {
        "name": "Baker Toy Chica", "rar": "epic", "atk_type": "Splash",
        "max_dps": 110, "range": 20, "base_hp": 190, "in_summon": False, "burn": True,
        "source": "Clan Season 1 Present (99.5%)",
    },
    # Mythical (4)
    "bonnie": {
        "name": "Bonnie", "rar": "mythical", "atk_type": "Continuous",
        "max_dps": 145, "range": 22, "base_hp": 220, "in_summon": True,
        "source": "Summon (2%), Mythic Present",
    },
    "golden_freddy": {
        "name": "Golden Freddy", "rar": "mythical", "atk_type": "Single",
        "max_dps": 175, "range": 24, "base_hp": 260, "in_summon": True, "stun_ch": 0.16,
        "source": "Summon (2%), Mythic / Golden Present",
    },
    "balloon_boy": {
        "name": "Balloon Boy", "rar": "mythical", "atk_type": "Splash",
        "max_dps": 125, "range": 23, "base_hp": 215, "in_summon": True, "slow_pct": 20,
        "source": "Summon (2%), Mythic Present",
    },
    "withered_freddy": {
        "name": "Withered Freddy", "rar": "mythical", "atk_type": "Continuous",
        "max_dps": 185, "range": 23, "base_hp": 250, "in_summon": False,
        "source": "Exclusive Present 1 (4.5%)",
    },
    # Secret (10)
    "endo": {
        "name": "Endo", "rar": "secret", "atk_type": "Booster",
        "max_dps": 0, "range": 20, "base_hp": 240, "in_summon": False, "boost_dmg_pct": 24,
        "source": "Endo Present (дроп с каток)",
    },
    "endo_02": {
        "name": "Endo 02", "rar": "secret", "atk_type": "Single",
        "max_dps": 200, "range": 25, "base_hp": 290, "in_summon": False,
        "source": "Season 1 Pass (Ур. 30 Free), Endo Present",
    },
    "puppet": {
        "name": "Puppet", "rar": "secret", "atk_type": "Single",
        "max_dps": 320, "range": 45, "base_hp": 310, "in_summon": False,
        "source": "Puppet Present (дроп Game 2 / Endless 2)",
    },
    "mangle": {
        "name": "Mangle", "rar": "secret", "atk_type": "AOE",
        "max_dps": 215, "range": 22, "base_hp": 280, "in_summon": True,
        "source": "Summon (0.25%), Secret Present",
    },
    "rockin_bonnie": {
        "name": "Rockin Bonnie", "rar": "secret", "atk_type": "AOE",
        "max_dps": 240, "range": 24, "base_hp": 300, "in_summon": False,
        "source": "Season 1 Pass (Ур. 1 Premium)",
    },
    "plane_boy": {
        "name": "Plane Boy", "rar": "secret", "atk_type": "Continuous",
        "max_dps": 290, "range": 30, "base_hp": 320, "in_summon": False,
        "source": "Season 1 Pass (Ур. 30 Premium)",
    },
    "withered_bonnie": {
        "name": "Withered Bonnie", "rar": "secret", "atk_type": "Continuous",
        "max_dps": 310, "range": 26, "base_hp": 340, "in_summon": False,
        "source": "Exclusive Present 1 (0.5%)",
    },
    "pirate_withered_foxy": {
        "name": "Pirate Withered Foxy", "rar": "secret", "atk_type": "Single",
        "max_dps": 345, "range": 26, "base_hp": 330, "in_summon": False, "crit_bonus": 0.12,
        "source": "Pirate Foxy Present (Endless 1-2)",
    },
    "shadow_freddy": {
        "name": "Shadow Freddy", "rar": "secret", "atk_type": "AOE",
        "max_dps": 265, "range": 25, "base_hp": 310, "in_summon": True,
        "source": "Summon (0.25%), Secret Present",
    },
    "withered_golden_freddy": {
        "name": "Withered Golden Freddy", "rar": "secret", "atk_type": "Single",
        "max_dps": 380, "range": 28, "base_hp": 360, "in_summon": False, "boss_bonus": 0.25,
        "source": "Exclusive Pack (Магазин), Golden Present",
    },
    # 3 Nightmare на релизе (в Summon ТОЛЬКО Marionette's Puppeteer!)
    "marionettes_puppeteer": {
        "name": "Marionette's Puppeteer", "rar": "nightmare", "atk_type": "AOE",
        "max_dps": 800, "range": 21, "base_hp": 520, "in_summon": True,
        "source": "Summon (0.01%)",
    },
    "blighted_endo_freddy": {
        "name": "Blighted Endo Freddy", "rar": "nightmare", "atk_type": "AOE",
        "max_dps": 160, "range": 25, "base_hp": 420, "in_summon": False,
        "source": "Clan Season 1 Present (0.5%)",
    },
    "shadow_bonnie": {
        "name": "Shadow Bonnie", "rar": "nightmare", "atk_type": "AOE",
        "max_dps": 540, "range": 28, "base_hp": 460, "in_summon": False,
        "source": "Сбор всех 4 юнитов из Exclusive Present 1",
    },
}

EXCLUSIVE_1_REQUIRED: Tuple[str, ...] = (
    "withered_chica",
    "withered_foxy",
    "withered_freddy",
    "withered_bonnie",
)

# -------------------- ЭНЧАНТЫ ЗА 👻 SOULS (СТРОГО ДО SHADOW, СУММА 100.00%) --------------------

ENCHANTS: Dict[str, Dict[str, Any]] = {
    # Damage I-III = 32.52%
    "dmg_1":  {"name": "Damage I",  "tier": 1, "w": 16.52, "dmg_pct": 10, "desc": "+10% DMG"},
    "dmg_2":  {"name": "Damage II", "tier": 2, "w": 10.50, "dmg_pct": 20, "desc": "+20% DMG"},
    "dmg_3":  {"name": "Damage III","tier": 3, "w":  5.50, "dmg_pct": 30, "desc": "+30% DMG"},
    # Range I-III = 32.52%
    "rng_1":  {"name": "Range I",   "tier": 1, "w": 16.52, "rng_pct": 10, "desc": "+10% Range"},
    "rng_2":  {"name": "Range II",  "tier": 2, "w": 10.50, "rng_pct": 20, "desc": "+20% Range"},
    "rng_3":  {"name": "Range III", "tier": 3, "w":  5.50, "rng_pct": 30, "desc": "+30% Range"},
    # Speed I-III = 32.43% (-10/-20/-30% Cooldown -> ускорение атаки)
    "spd_1":  {"name": "Speed I",   "tier": 1, "w": 16.43, "cd_pct": 10,  "desc": "-10% Cooldown"},
    "spd_2":  {"name": "Speed II",  "tier": 2, "w": 10.50, "cd_pct": 20,  "desc": "-20% Cooldown"},
    "spd_3":  {"name": "Speed III", "tier": 3, "w":  5.50, "cd_pct": 30,  "desc": "-30% Cooldown"},
    # Редкие и мифические (сумма = 2.53%)
    "boss_killer":       {"name": "Boss Killer",        "tier": 4, "w": 0.97, "dmg_pct": 20,  "boss_pct": 100, "desc": "+100% Boss DMG, +20% DMG"},
    "withered":          {"name": "Withered",           "tier": 4, "w": 0.97, "dmg_pct": 25,  "cd_pct": 25, "rng_pct": 25, "desc": "+25% DMG, -25% CD, +25% Range"},
    "puppets_nightmare": {"name": "Puppet's Nightmare", "tier": 5, "w": 0.49, "dmg_pct": 50,  "rng_pct": 50, "desc": "+50% DMG, +50% Range"},
    "shadow":            {"name": "Shadow",             "tier": 6, "w": 0.10, "dmg_pct": 100, "rng_pct": 25, "desc": "+100% DMG, +25% Range"},
}

# -------------------- 11 ПОДАРКОВ (PRESENTS) И 4 REMNANTS --------------------

PRESENTS: Dict[str, Dict[str, Any]] = {
    "uncommon_present": {
        "name": "Uncommon Present", "rar": "uncommon", "ico": "🎁",
        "drops": [("freddy", 55.0), ("chica", 45.0)],
    },
    "rare_present": {
        "name": "Rare Present", "rar": "rare", "ico": "🎁",
        "drops": [("foxy", 50.0), ("toy_freddy", 50.0)],
    },
    "epic_present": {
        "name": "Epic Present", "rar": "epic", "ico": "🎁",
        "drops": [("toy_bonnie", 50.0), ("toy_chica", 50.0)],
    },
    "mythic_present": {
        "name": "Mythic Present", "rar": "mythical", "ico": "🎁",
        "drops": [("bonnie", 35.0), ("golden_freddy", 35.0), ("balloon_boy", 30.0)],
    },
    "golden_present": {
        "name": "Golden Present", "rar": "mythical", "ico": "💛",
        "drops": [("golden_freddy", 82.0), ("withered_golden_freddy", 18.0)],
    },
    "secret_present": {
        "name": "Secret Present", "rar": "secret", "ico": "❤️",
        "drops": [("mangle", 55.0), ("shadow_freddy", 45.0)],
    },
    "exclusive_present_1": {
        "name": "Exclusive Present 1", "rar": "secret", "ico": "🩵",
        "drops": [("withered_chica", 60.0), ("withered_foxy", 35.0), ("withered_freddy", 4.5), ("withered_bonnie", 0.5)],
    },
    "pirate_foxy_present": {
        "name": "Pirate Foxy Present", "rar": "secret", "ico": "🏴‍☠️",
        "drops": [("foxy", 65.0), ("toy_bonnie", 27.0), ("pirate_withered_foxy", 8.0)],
    },
    "endo_present": {
        "name": "Endo Present", "rar": "secret", "ico": "🤖",
        "drops": [("toy_freddy", 58.0), ("toy_chica", 27.0), ("endo", 11.0), ("endo_02", 4.0)],
    },
    "puppet_present": {
        "name": "Puppet Present", "rar": "secret", "ico": "🎭",
        "drops": [("toy_bonnie", 62.0), ("bonnie", 28.0), ("puppet", 10.0)],
    },
    "clan_s1_present": {
        "name": "Clan Season 1 Present", "rar": "secret", "ico": "🏰",
        "drops": [("baker_toy_chica", 99.5), ("blighted_endo_freddy", 0.5)],
    },
}

REMNANTS: Dict[str, Dict[str, Any]] = {
    "uncommon_remnant": {"name": "Uncommon Remnant", "rar": "uncommon", "ico": "🟢", "pool": ["freddy", "chica"]},
    "rare_remnant":     {"name": "Rare Remnant",     "rar": "rare",     "ico": "🔵", "pool": ["foxy", "toy_freddy"]},
    "epic_remnant":     {"name": "Epic Remnant",     "rar": "epic",     "ico": "🟣", "pool": ["toy_bonnie", "toy_chica"]},
    "mythic_remnant":   {"name": "Mythic Remnant",   "rar": "mythical", "ico": "🟡", "pool": ["bonnie", "golden_freddy", "balloon_boy"]},
}

# -------------------- 5 СЛОЖНОСТЕЙ И 12 КАНОНИЧНЫХ КАРТ (GAME 1 & GAME 2) --------------------

DIFFICULTIES: Dict[str, Dict[str, Any]] = {
    "easy":       {"name": "Easy",       "ico": "🟢", "hp_m": 0.65, "atk_m": 0.65, "rew_m": 0.60, "xp_m": 0.70, "crowns": 2},
    "normal":     {"name": "Normal",     "ico": "🔵", "hp_m": 1.00, "atk_m": 1.00, "rew_m": 1.00, "xp_m": 1.00, "crowns": 4},
    "hard":       {"name": "Hard",       "ico": "🟣", "hp_m": 1.55, "atk_m": 1.40, "rew_m": 1.40, "xp_m": 1.35, "crowns": 7},
    "impossible": {"name": "Impossible", "ico": "🟠", "hp_m": 2.35, "atk_m": 1.95, "rew_m": 1.90, "xp_m": 1.80, "crowns": 11},
    "nightmare":  {"name": "Nightmare",  "ico": "🔴", "hp_m": 3.50, "atk_m": 2.60, "rew_m": 2.50, "xp_m": 2.40, "crowns": 16},
}
DIFF_ORDER: Tuple[str, ...] = ("easy", "normal", "hard", "impossible", "nightmare")

MAPS: List[Dict[str, Any]] = [
    # Game 1 (1.1 - 1.6)
    {"id": "1.1", "game": 1, "name": "Game 1 - Night 1", "boss": "Mangled Bonnie",        "tokens": 180, "power": 1.00, "speed": "Fast"},
    {"id": "1.2", "game": 1, "name": "Game 1 - Night 2", "boss": "Inflated Cupcake",      "tokens": 190, "power": 1.18, "speed": "Normal"},
    {"id": "1.3", "game": 1, "name": "Game 1 - Night 3", "boss": "Endo Freddy",           "tokens": 200, "power": 1.38, "speed": "Normal"},
    {"id": "1.4", "game": 1, "name": "Game 1 - Night 4", "boss": "Boatswain Foxy",        "tokens": 210, "power": 1.62, "speed": "Normal"},
    {"id": "1.5", "game": 1, "name": "Game 1 - Night 5", "boss": "Abandoned Chica",       "tokens": 220, "power": 1.90, "speed": "Normal"},
    {"id": "1.6", "game": 1, "name": "Game 1 - Night 6", "boss": "Vengeful Gold Freddy",  "tokens": 230, "power": 2.25, "speed": "Long"},
    # Game 2 (2.1 - 2.6)
    {"id": "2.1", "game": 2, "name": "Game 2 - Night 1", "boss": "Salvaged Balloon Boy",  "tokens": 240, "power": 2.70, "speed": "Fast"},
    {"id": "2.2", "game": 2, "name": "Game 2 - Night 2", "boss": "Lobotomized Bonnie",    "tokens": 250, "power": 3.25, "speed": "Long"},
    {"id": "2.3", "game": 2, "name": "Game 2 - Night 3", "boss": "Dreadful Chica",        "tokens": 250, "power": 3.85, "speed": "Slow"},
    {"id": "2.4", "game": 2, "name": "Game 2 - Night 4", "boss": "Psycho Mangle",         "tokens": 260, "power": 4.55, "speed": "Fast"},
    {"id": "2.5", "game": 2, "name": "Game 2 - Night 5", "boss": "Corrupted Soul Freddy", "tokens": 270, "power": 5.35, "speed": "Long"},
    {"id": "2.6", "game": 2, "name": "Game 2 - Night 6", "boss": "Enraged Marionette",    "tokens": 280, "power": 6.30, "speed": "Boss"},
]
MAP_BY_ID: Dict[str, Dict[str, Any]] = {m["id"]: m for m in MAPS}
MAP_ORDER: List[str] = [m["id"] for m in MAPS]

# -------------------- SEASON 1 PASS (30 УРОВНЕЙ, FREE + PREMIUM — ПО СКРИНАМ) --------------------
# Каждая награда: (kind, key_or_qty, qty_or_0, label)

def _build_season1_pass() -> List[Dict[str, Any]]:
    free_map: Dict[int, Tuple[str, str, int, str]] = {
        1:  ("souls",   "", 1, "1 Soul"),
        2:  ("tokens",  "", 200, "200 Tokens"),
        3:  ("present", "rare_present", 1, "1x Rare Present"),
        4:  ("tokens",  "", 200, "200 Tokens"),
        5:  ("souls",   "", 1, "1 Soul"),
        6:  ("remnant", "uncommon_remnant", 1, "1x Uncommon Remnant"),
        7:  ("present", "rare_present", 1, "1x Rare Present"),
        8:  ("souls",   "", 1, "1 Soul"),
        9:  ("tokens",  "", 300, "300 Tokens"),
        10: ("souls",   "", 1, "1 Soul"),
        11: ("tokens",  "", 300, "300 Tokens"),
        12: ("tokens",  "", 400, "400 Tokens"),
        13: ("souls",   "", 1, "1 Soul"),
        14: ("tokens",  "", 400, "400 Tokens"),
        15: ("remnant", "rare_remnant", 1, "1x Rare Remnant"),
        16: ("souls",   "", 1, "1 Soul"),
        17: ("tokens",  "", 200, "200 Tokens"),
        18: ("present", "rare_present", 3, "3x Rare Present"),
        19: ("remnant", "rare_remnant", 1, "1x Rare Remnant"),
        20: ("tokens",  "", 400, "400 Tokens"),
        21: ("present", "epic_present", 1, "1x Epic Present"),
        22: ("souls",   "", 1, "1 Soul"),
        23: ("present", "mythic_present", 1, "1x Mythic Present"),
        24: ("souls",   "", 1, "1 Soul"),
        25: ("remnant", "mythic_remnant", 1, "1x Mythic Remnant"),
        26: ("tokens",  "", 400, "400 Tokens"),
        27: ("tokens",  "", 400, "400 Tokens"),
        28: ("present", "exclusive_present_1", 1, "1x Exclusive Present"),
        29: ("tokens",  "", 400, "400 Tokens"),
        30: ("unit",    "endo_02", 1, "Endo 02"),
    }
    prem_map: Dict[int, Tuple[str, str, int, str]] = {
        1:  ("unit",    "rockin_bonnie", 1, "Rockin Bonnie"),
        2:  ("souls",   "", 3, "3 Souls"),
        3:  ("tokens",  "", 400, "400 Tokens"),
        4:  ("present", "epic_present", 1, "1x Epic Present"),
        5:  ("remnant", "rare_remnant", 1, "1x Rare Remnant"),
        6:  ("souls",   "", 3, "3 Souls"),
        7:  ("present", "epic_present", 1, "1x Epic Present"),
        8:  ("remnant", "epic_remnant", 1, "1x Epic Remnant"),
        9:  ("tokens",  "", 500, "500 Tokens"),
        10: ("tokens",  "", 600, "600 Tokens"),
        11: ("souls",   "", 3, "3 Souls"),
        12: ("present", "mythic_present", 1, "1x Mythic Present"),
        13: ("remnant", "epic_remnant", 1, "1x Epic Remnant"),
        14: ("tokens",  "", 700, "700 Tokens"),
        15: ("souls",   "", 3, "3 Souls"),
        16: ("tokens",  "", 700, "700 Tokens"),
        17: ("remnant", "mythic_remnant", 1, "1x Mythic Remnant"),
        18: ("present", "epic_present", 2, "2x Epic Present"),
        19: ("souls",   "", 3, "3 Souls"),
        20: ("tokens",  "", 700, "700 Tokens"),
        21: ("souls",   "", 3, "3 Souls"),
        22: ("present", "exclusive_present_1", 1, "1x Exclusive Present"),
        23: ("tokens",  "", 700, "700 Tokens"),
        24: ("souls",   "", 3, "3 Souls"),
        25: ("present", "exclusive_present_1", 1, "1x Exclusive Present"),
        26: ("tokens",  "", 700, "700 Tokens"),
        27: ("remnant", "mythic_remnant", 1, "1x Mythic Remnant"),
        28: ("souls",   "", 3, "3 Souls"),
        29: ("souls",   "", 5, "5 Souls"),
        30: ("unit",    "plane_boy", 1, "Plane Boy"),
    }
    return [{"lvl": i, "free": free_map[i], "prem": prem_map[i]} for i in range(1, 31)]


SEASON1_PASS: List[Dict[str, Any]] = _build_season1_pass()
BP_XP_PER_LEVEL = 80
BP_SKIP_SOULS = 6

# -------------------- 12 PLAYTIME GIFTS (ТОЧНО ПО СКРИНУ) --------------------
# (idx, wait_sec, kind, key, qty, label)

PLAYTIME_GIFTS: List[Tuple[int, int, str, str, int, str]] = [
    (1,     0, "present", "uncommon_present",    1, "1x Uncommon Present"),
    (2,   300, "tokens",  "",                   25, "25 Tokens"),
    (3,   600, "souls",   "",                    1, "1 Soul"),
    (4,   900, "tokens",  "",                   25, "25 Tokens"),
    (5,  1200, "tokens",  "",                   50, "50 Tokens"),
    (6,  1800, "souls",   "",                    2, "2 Souls"),
    (7,  2700, "tokens",  "",                   50, "50 Tokens"),
    (8,  3600, "souls",   "",                    2, "2 Souls"),
    (9,  4500, "tokens",  "",                   50, "50 Tokens"),
    (10, 5400, "souls",   "",                    3, "3 Souls"),
    (11, 6300, "tokens",  "",                  100, "100 Tokens"),
    (12, 7200, "present", "exclusive_present_1", 1, "1x Exclusive Present"),
]

# -------------------- ГЕЙМПАССЫ И EXCLUSIVE PACK (⭐ STARS / 👻 SOULS) --------------------

GAMEPASSES: Dict[str, Dict[str, Any]] = {
    "vip": {
        "name": "VIP", "ico": "👑", "stars": 150, "souls": 90,
        "desc": "Тег [VIP], +25% Tokens с каток, +20% XP",
    },
    "double_luck": {
        "name": "2x Luck", "ico": "🍀", "stars": 180, "souls": 120,
        "desc": "x2 шанс на Mythical, Secret и Nightmare в Summon",
    },
    "quick_open": {
        "name": "Quick Open", "ico": "⚡", "stars": 75, "souls": 45,
        "desc": "Мгновенное открытие Summon и подарков x10",
    },
    "extra_storage": {
        "name": "Extra Storage", "ico": "🎒", "stars": 90, "souls": 55,
        "desc": "+150 слотов инвентаря юнитов",
    },
    "premium_pass": {
        "name": "Premium Pass S1", "ico": "🎟", "stars": 220, "souls": 140,
        "desc": "Верхняя ветка Season 1 (Rockin Bonnie, Plane Boy, +20% BP XP)",
    },
}

EXCLUSIVE_PACK_SPEC: Dict[str, Any] = {
    "name": "Exclusive Pack (Limited)",
    "stars": 450,
    "souls": 280,
    "unit": "withered_golden_freddy",
    "exclusive_presents": 5,
    "souls_bonus": 10,
    "tokens_bonus": 2_500,
    "golden_presents": 1,
}

# -------------------- КВЕСТЫ, DAILY STREAK, ЗНАЧКИ, РЕФЕРАЛКА, КЛАНЫ --------------------

DAILY_QUESTS: List[Tuple[str, str, int, str, int, int, Optional[str]]] = [
    ("dq_win",  "wins",    3, "Победить в 3 катках",     250, 1, None),
    ("dq_sum",  "summons", 5, "Сделать 5 Summon",        200, 1, None),
    ("dq_end",  "end_w",  10, "Пройти 10 волн Endless",  350, 2, None),
    ("dq_ench", "ench",    2, "Зачаровать юнита 2 раза", 300, 2, "rare_present"),
]

WEEKLY_QUESTS: List[Tuple[str, str, int, str, int, int, Optional[str]]] = [
    ("wq_win", "wins",   20, "Победить в 20 катках",     1_200, 5, "epic_present"),
    ("wq_nm",  "nm_win",  5, "5 побед на Nightmare",     1_500, 8, "mythic_present"),
    ("wq_end", "end_w",  60, "Пройти 60 волн Endless",   1_800, 10, "exclusive_present_1"),
]

DAILY_STREAK_REWARDS: List[Dict[str, Any]] = [
    {"day": 1, "tokens": 150, "souls": 0, "present": None,                  "lbl": "+150 Tokens"},
    {"day": 2, "tokens": 250, "souls": 1, "present": None,                  "lbl": "+250 Tokens, +1 Soul"},
    {"day": 3, "tokens": 0,   "souls": 0, "present": "rare_present",        "lbl": "1x Rare Present"},
    {"day": 4, "tokens": 400, "souls": 2, "present": None,                  "lbl": "+400 Tokens, +2 Souls"},
    {"day": 5, "tokens": 0,   "souls": 0, "present": "epic_present",        "lbl": "1x Epic Present"},
    {"day": 6, "tokens": 500, "souls": 3, "present": None,                  "lbl": "+500 Tokens, +3 Souls"},
    {"day": 7, "tokens": 0,   "souls": 5, "present": "exclusive_present_1", "lbl": "1x Exclusive Present, +5 Souls"},
]

REF_MILESTONES: List[Tuple[str, int, str, Dict[str, Any]]] = [
    ("ref_1",  1,  "1 друг (3 победы)",  {"tokens": 500,   "souls": 3}),
    ("ref_3",  3,  "3 активных друга",   {"tokens": 1_200, "souls": 5, "present": "epic_present"}),
    ("ref_5",  5,  "5 активных друзей",  {"tokens": 2_000, "souls": 8, "present": "exclusive_present_1"}),
    ("ref_10", 10, "10 активных друзей", {"tokens": 4_000, "souls": 15, "present": "secret_present"}),
]

CLAN_MILESTONES: List[Tuple[str, int, str, Dict[str, Any]]] = [
    ("cm_50",   50,   "50 Crowns",    {"souls": 3, "tokens": 400}),
    ("cm_150",  150,  "150 Crowns",   {"souls": 5, "present": "clan_s1_present"}),
    ("cm_400",  400,  "400 Crowns",   {"souls": 8, "present": "clan_s1_present"}),
    ("cm_1000", 1000, "1 000 Crowns", {"souls": 15, "present": "clan_s1_present", "qty": 2}),
]

BADGES: List[Dict[str, Any]] = [
    {"id": "join_game",  "name": "Join The Game",   "desc": "Первый вход в игру",       "tokens": 100, "souls": 1, "present": None},
    {"id": "win_game",   "name": "Win a Game",      "desc": "Первая победа в катке",    "tokens": 200, "souls": 1, "present": "uncommon_present"},
    {"id": "comp_game1", "name": "Complete Game 1", "desc": "Пройти карту 1.6",         "tokens": 500, "souls": 3, "present": "endo_present"},
    {"id": "comp_game2", "name": "Complete Game 2", "desc": "Пройти карту 2.6",         "tokens": 800, "souls": 5, "present": "puppet_present"},
]
BADGE_BY_ID: Dict[str, Dict[str, Any]] = {b["id"]: b for b in BADGES}

# Каноничные стартовые промокоды Legacy FNTD
INITIAL_PROMOS: List[Tuple[str, str, int, str]] = [
    ("RELEASE",  "tokens", 250, ""),
    ("TAKEDOWN", "tokens", 250, ""),
    ("5KCCU",    "combo",  200, "souls:10"),
    ("OG",       "title",    1, "[OG]"),
]

INITIAL_UPDATE_LOGS: List[Tuple[str, str, str]] = [
    (
        "v1.0",
        "Релиз: Legacy FNTD — Season 1",
        "• 26 юнитов от Uncommon до Nightmare (в Summon 1 Найтмар — Marionette's Puppeteer 0.01%, Secret Pity 500, 2% Shiny).\n"
        "• 12 сюжетных карт Game 1 (1.1-1.6) и Game 2 (2.1-2.6) с 5 сложностями (Easy — Nightmare) + Endless 1 и 2.\n"
        "• 6 классов атак: Single, Dual, Continuous, Splash, AOE и Booster (+24% DMG).\n"
        "• Энчанты за Souls до Shadow (0.1%), 11 подарков, Exclusive Present 1 -> Shadow Bonnie.\n"
        "• Season 1 Pass (30 ур.), 12 Playtime Gifts, Кланы (Clan Season 1 Present -> Blighted Endo Freddy), Рефералка и P2P-трейд.",
    ),
]


def fmt_num(n: float) -> str:
    val = float(n or 0)
    sign = "-" if val < 0 else ""
    a = abs(val)
    if a >= 1_000_000_000:
        return f"{sign}{a / 1_000_000_000:.2f}B"
    if a >= 1_000_000:
        return f"{sign}{a / 1_000_000:.2f}M"
    if a >= 10_000:
        return f"{sign}{a / 1_000:.1f}K"
    return f"{sign}{int(round(a)):,}".replace(",", " ")


def fmt_left(sec: int) -> str:
    s = max(0, int(sec))
    h, r = divmod(s, 3600)
    m, sc = divmod(r, 60)
    if h > 0:
        return f"{h}ч {m}м"
    if m > 0:
        return f"{m}м {sc}с"
    return f"{sc}с"
