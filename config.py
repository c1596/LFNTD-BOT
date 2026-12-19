"""Конфигурация Legacy Five Nights TD Bot (v1.0 — Season 1)."""

from __future__ import annotations

import os
from pathlib import Path

try:
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).resolve().parent / ".env")
except Exception:
    pass

BASE_DIR = Path(__file__).resolve().parent

BOT_TOKEN: str = (os.getenv("BOT_TOKEN") or "").strip()

_raw_owner = (os.getenv("OWNER_ID") or "0").strip()
OWNER_ID: int = int(_raw_owner) if _raw_owner.isdigit() else 0

DB_PATH: str = (os.getenv("DB_PATH") or str(BASE_DIR / "lfntd_game.db")).strip()
USE_RICH_MESSAGES: bool = (os.getenv("USE_RICH_MESSAGES", "1").strip().lower() not in ("0", "false", "no"))

BOT_VERSION = "v1.0"
SEASON_NAME = "Season 1"

# Лимиты колоды и инвентаря (уровни юнитов удалены)
DECK_SIZE = 5
MAX_UNIT_LEVEL = 1
BASE_INV_CAP = 100
EXTRA_STORAGE_BONUS = 150

# Summon, Auto Summon и Энчанты
SUMMON_COST_1 = 100
SUMMON_COST_10 = 900
SUMMON_COST_50 = 4_500
SECRET_PITY_MAX = 500
SHINY_CHANCE_PCT = 2.0
ENCHANT_COST_SOULS = 1
ENCHANT_AUTOROLL_MAX = 100

AUTO_SUMMON_CD_NORMAL = 2.5
AUTO_SUMMON_CD_QUICK = 1.2
AUTO_SUMMON_MAX_MINUTES = 15

# Бои, AFK, Трейд, Рефералка
BATTLE_CD_SEC = 6.0
AFK_MAX_MINUTES = 120
TRADE_MIN_WINS = 5
REF_ACTIVATE_WINS = 3

# Кланы и дневные лимиты побед
CLAN_CREATE_TOKENS = 5_000
CLAN_CREATE_SOULS = 25
CLAN_BASE_MEMBERS = 20
CLAN_DAILY_USER_WINS = 10
CLAN_DAILY_TOTAL_WINS = 200

# Анти-автокликер
MACRO_MIN_INTERVAL_SEC = 0.35
MACRO_CHECK_ACTIONS = 35
