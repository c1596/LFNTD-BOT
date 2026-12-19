"""Быстрая асинхронная SQLite-база (3-5 мс, постоянное соединение) для Legacy FNTD."""

from __future__ import annotations

import asyncio
import json
import random
import sqlite3
import time
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

import aiosqlite

import config
from data_fntd import (
    BADGE_BY_ID,
    BP_SKIP_SOULS,
    BP_XP_PER_LEVEL,
    CLAN_MILESTONES,
    DAILY_STREAK_REWARDS,
    EXCLUSIVE_1_REQUIRED,
    INITIAL_PROMOS,
    INITIAL_UPDATE_LOGS,
    PACKS,
    PLAYTIME_GIFTS,
    PRESENTS,
    RARITIES,
    REF_MILESTONES,
    SEASON1_PASS,
    UNITS,
)

DEFAULT_SETTINGS: Dict[str, str] = {
    "visits": "0",
    "maintenance": "0",
    "abuse_dur_min": "15",
    "srv_luck_mult": "1",   "srv_luck_until": "0",
    "srv_tokens_mult": "1", "srv_tokens_until": "0",
    "srv_souls_mult": "1",  "srv_souls_until": "0",
    "srv_xp_mult": "1",     "srv_xp_until": "0",
    "banner_json": "{}",
    "banner_until": "0",
}


def today_key() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def yesterday_key() -> str:
    return (datetime.now(timezone.utc) - timedelta(days=1)).strftime("%Y-%m-%d")


def week_key() -> str:
    iso = datetime.now(timezone.utc).isocalendar()
    return f"{iso.year}-W{iso.week:02d}"


def _jlist(raw: Any) -> List[Any]:
    try:
        v = json.loads(raw or "[]") if isinstance(raw, str) else (raw or [])
        return v if isinstance(v, list) else []
    except Exception:
        return []


class Database:
    def __init__(self, path: str) -> None:
        self.path = path
        self.settings: Dict[str, str] = dict(DEFAULT_SETTINGS)
        self._conn: Optional[aiosqlite.Connection] = None
        self._lock: Optional[asyncio.Lock] = None
        self._top_cache: Dict[Tuple[str, int], Tuple[float, List[Dict[str, Any]]]] = {}
        self._photos_cache: Dict[str, str] = {}

    def _get_lock(self) -> asyncio.Lock:
        if self._lock is None:
            self._lock = asyncio.Lock()
        return self._lock

    def _clear_read_caches(self) -> None:
        self._top_cache.clear()

    async def _ensure_conn(self) -> aiosqlite.Connection:
        if self._conn is None:
            conn = await aiosqlite.connect(self.path)
            await conn.execute("PRAGMA journal_mode=WAL")
            await conn.execute("PRAGMA synchronous=NORMAL")
            await conn.execute("PRAGMA temp_store=MEMORY")
            await conn.execute("PRAGMA cache_size=-16000")
            await conn.execute("PRAGMA mmap_size=67108864")
            await conn.execute("PRAGMA busy_timeout=5000")
            self._conn = conn
        return self._conn

    @asynccontextmanager
    async def connect(self):
        async with self._get_lock():
            conn = await self._ensure_conn()
            conn.row_factory = None
            try:
                yield conn
            except Exception:
                try:
                    await conn.rollback()
                except Exception:
                    pass
                raise

    async def close(self) -> None:
        self._clear_read_caches()
        async with self._get_lock():
            if self._conn is not None:
                try:
                    await self._conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                except Exception:
                    pass
                try:
                    await self._conn.close()
                except Exception:
                    pass
                self._conn = None

    def _quarantine_corrupted_db(self) -> None:
        dbf = Path(self.path)
        dbf.parent.mkdir(parents=True, exist_ok=True)
        if not dbf.exists():
            return
        bad = False
        try:
            sz = dbf.stat().st_size
            if sz > 0:
                with dbf.open("rb") as fh:
                    if fh.read(16) != b"SQLite format 3\x00":
                        bad = True
            if not bad and sz > 0:
                tc = sqlite3.connect(str(dbf))
                try:
                    tc.execute("PRAGMA schema_version").fetchone()
                finally:
                    tc.close()
        except Exception:
            bad = True
        if bad:
            q = dbf.with_name(f"{dbf.name}.corrupted_{int(time.time())}")
            try:
                dbf.rename(q)
            except Exception:
                try:
                    dbf.unlink()
                except Exception:
                    pass
            for sfx in ("-wal", "-shm"):
                sf = Path(f"{self.path}{sfx}")
                if sf.exists():
                    try:
                        sf.unlink()
                    except Exception:
                        pass

    async def init(self) -> None:
        await self.close()
        self._quarantine_corrupted_db()

        async with self.connect() as conn:
            await conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS users (
                    user_id INTEGER PRIMARY KEY,
                    username TEXT DEFAULT '',
                    full_name TEXT DEFAULT '',
                    tokens INTEGER DEFAULT 300,
                    souls INTEGER DEFAULT 3,
                    wins INTEGER DEFAULT 0,
                    nm_wins INTEGER DEFAULT 0,
                    endless1_best INTEGER DEFAULT 0,
                    endless2_best INTEGER DEFAULT 0,
                    unlocked_maps_json TEXT DEFAULT '["1.1"]',
                    gamepasses_json TEXT DEFAULT '[]',
                    bought_packs_json TEXT DEFAULT '[]',
                    auto_delete_json TEXT DEFAULT '[]',
                    badges_json TEXT DEFAULT '[]',
                    titles_json TEXT DEFAULT '[]',
                    active_title TEXT DEFAULT '',
                    pity_secret INTEGER DEFAULT 0,
                    bp_xp INTEGER DEFAULT 0,
                    bp_claimed_free_json TEXT DEFAULT '[]',
                    bp_claimed_prem_json TEXT DEFAULT '[]',
                    excl_pack_bought INTEGER DEFAULT 0,
                    shadow_bonnie_claimed INTEGER DEFAULT 0,
                    afk_started_at INTEGER DEFAULT 0,
                    referred_by INTEGER DEFAULT 0,
                    ref_claimed_json TEXT DEFAULT '[]',
                    streak_day INTEGER DEFAULT 0,
                    streak_last_date TEXT DEFAULT '',
                    clan_id INTEGER DEFAULT 0,
                    clan_role TEXT DEFAULT '',
                    clan_crowns INTEGER DEFAULT 0,
                    clan_milestones_json TEXT DEFAULT '[]',
                    battle_speed INTEGER DEFAULT 2,
                    is_admin INTEGER DEFAULT 0,
                    is_banned INTEGER DEFAULT 0,
                    created_at INTEGER DEFAULT 0
                );

                CREATE TABLE IF NOT EXISTS user_units (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    unit_id TEXT NOT NULL,
                    level INTEGER DEFAULT 1,
                    xp INTEGER DEFAULT 0,
                    is_shiny INTEGER DEFAULT 0,
                    is_locked INTEGER DEFAULT 0,
                    equip_slot INTEGER DEFAULT 0,
                    enchant TEXT DEFAULT '',
                    serial_num INTEGER DEFAULT 0,
                    created_at INTEGER DEFAULT 0
                );
                CREATE INDEX IF NOT EXISTS idx_uunits_uid ON user_units(user_id);

                CREATE TABLE IF NOT EXISTS user_presents (
                    user_id INTEGER NOT NULL,
                    item_key TEXT NOT NULL,
                    qty INTEGER DEFAULT 0,
                    PRIMARY KEY (user_id, item_key)
                );

                CREATE TABLE IF NOT EXISTS unit_index (
                    user_id INTEGER NOT NULL,
                    entry_key TEXT NOT NULL,
                    PRIMARY KEY (user_id, entry_key)
                );

                CREATE TABLE IF NOT EXISTS unit_exists (
                    unit_key TEXT PRIMARY KEY,
                    total_count INTEGER DEFAULT 0
                );

                CREATE TABLE IF NOT EXISTS item_photos (
                    item_key TEXT PRIMARY KEY,
                    photo_id TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS playtime_gifts (
                    day_key TEXT NOT NULL,
                    user_id INTEGER NOT NULL,
                    started_at INTEGER NOT NULL,
                    claimed_json TEXT DEFAULT '[]',
                    PRIMARY KEY (day_key, user_id)
                );

                CREATE TABLE IF NOT EXISTS quests_progress (
                    period_key TEXT NOT NULL,
                    user_id INTEGER NOT NULL,
                    stat_key TEXT NOT NULL,
                    val INTEGER DEFAULT 0,
                    claimed INTEGER DEFAULT 0,
                    PRIMARY KEY (period_key, user_id, stat_key)
                );

                CREATE TABLE IF NOT EXISTS clans (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL UNIQUE,
                    tag TEXT NOT NULL UNIQUE,
                    leader_id INTEGER NOT NULL,
                    crowns INTEGER DEFAULT 0,
                    max_members INTEGER DEFAULT 20,
                    treasury_tokens INTEGER DEFAULT 0,
                    created_at INTEGER DEFAULT 0
                );

                CREATE TABLE IF NOT EXISTS clan_daily_user_wins (
                    day_key TEXT NOT NULL,
                    user_id INTEGER NOT NULL,
                    wins INTEGER DEFAULT 0,
                    PRIMARY KEY (day_key, user_id)
                );

                CREATE TABLE IF NOT EXISTS clan_daily_clan_wins (
                    day_key TEXT NOT NULL,
                    clan_id INTEGER NOT NULL,
                    wins INTEGER DEFAULT 0,
                    PRIMARY KEY (day_key, clan_id)
                );

                CREATE TABLE IF NOT EXISTS referrals (
                    referred_id INTEGER PRIMARY KEY,
                    referrer_id INTEGER NOT NULL,
                    activated INTEGER DEFAULT 0,
                    created_at INTEGER DEFAULT 0
                );
                CREATE INDEX IF NOT EXISTS idx_ref_parent ON referrals(referrer_id);

                CREATE TABLE IF NOT EXISTS promo_codes (
                    code TEXT PRIMARY KEY,
                    rew_kind TEXT NOT NULL,
                    rew_val INTEGER NOT NULL,
                    extra TEXT DEFAULT '',
                    max_uses INTEGER DEFAULT 0,
                    used_count INTEGER DEFAULT 0,
                    active INTEGER DEFAULT 1
                );

                CREATE TABLE IF NOT EXISTS promo_uses (
                    code TEXT NOT NULL,
                    user_id INTEGER NOT NULL,
                    PRIMARY KEY (code, user_id)
                );

                CREATE TABLE IF NOT EXISTS update_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    version TEXT NOT NULL UNIQUE,
                    title TEXT NOT NULL,
                    body TEXT NOT NULL,
                    created_at INTEGER DEFAULT 0
                );

                CREATE TABLE IF NOT EXISTS player_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    event_type TEXT NOT NULL,
                    details TEXT NOT NULL,
                    created_at INTEGER DEFAULT 0
                );
                CREATE INDEX IF NOT EXISTS idx_plogs_uid ON player_logs(user_id);

                CREATE TABLE IF NOT EXISTS admin_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    admin_id INTEGER NOT NULL,
                    action TEXT NOT NULL,
                    created_at INTEGER DEFAULT 0
                );

                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                """
            )
            # Автомиграция колонки bought_packs_json (для уже существующей БД)
            u_cols = {r[1] for r in await (await conn.execute("PRAGMA table_info(users)")).fetchall()}
            if "bought_packs_json" not in u_cols:
                await conn.execute("ALTER TABLE users ADD COLUMN bought_packs_json TEXT DEFAULT '[]'")
                await conn.execute(
                    "UPDATE users SET bought_packs_json = '[\"excl_pack\"]' WHERE excl_pack_bought = 1"
                )

            for k, v in DEFAULT_SETTINGS.items():
                await conn.execute("INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)", (k, v))

            for code, kind, val, extra in INITIAL_PROMOS:
                await conn.execute(
                    "INSERT OR IGNORE INTO promo_codes (code, rew_kind, rew_val, extra, max_uses, used_count, active) "
                    "VALUES (?, ?, ?, ?, 0, 0, 1)",
                    (code, kind, int(val), str(extra)),
                )

            # В /updatelog ничего нового не добавляем — только INSERT OR IGNORE базового v1.0
            now_ts = int(time.time())
            for ver, title, body in INITIAL_UPDATE_LOGS:
                await conn.execute(
                    "INSERT OR IGNORE INTO update_logs (version, title, body, created_at) VALUES (?, ?, ?, ?)",
                    (ver, title, body, now_ts),
                )
            await conn.commit()

        await self.reload_settings()
        await self.reload_photos()
        await self.get_or_rotate_banner(force=False)

    async def wipe_database(self) -> None:
        async with self.connect() as conn:
            for tbl in (
                "users", "user_units", "user_presents", "unit_index", "unit_exists",
                "playtime_gifts", "quests_progress", "clans",
                "clan_daily_user_wins", "clan_daily_clan_wins",
                "referrals", "promo_uses", "player_logs", "admin_logs", "settings",
            ):
                await conn.execute(f"DELETE FROM {tbl}")
            await conn.execute(
                "DELETE FROM sqlite_sequence WHERE name IN ('user_units', 'clans', 'player_logs', 'admin_logs')"
            )
            await conn.execute("UPDATE promo_codes SET used_count = 0")
            for k, v in DEFAULT_SETTINGS.items():
                await conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", (k, v))
            await conn.commit()
        self._clear_read_caches()
        await self.reload_settings()
        await self.get_or_rotate_banner(force=True)

    async def reload_settings(self) -> None:
        async with self.connect() as conn:
            rows = await (await conn.execute("SELECT key, value FROM settings")).fetchall()
        merged = dict(DEFAULT_SETTINGS)
        for k, v in rows:
            merged[str(k)] = str(v)
        self.settings = merged

    def cfg_str(self, key: str) -> str:
        return str(self.settings.get(key, DEFAULT_SETTINGS.get(key, "")))

    def cfg_int(self, key: str) -> int:
        try:
            return int(float(self.cfg_str(key) or 0))
        except ValueError:
            return 0

    def cfg_float(self, key: str) -> float:
        try:
            return float(self.cfg_str(key) or 0.0)
        except ValueError:
            return 0.0

    async def set_setting(self, key: str, value: Any) -> None:
        sval = str(value)
        self.settings[key] = sval
        async with self.connect() as conn:
            await conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", (key, sval))
            await conn.commit()

    async def inc_setting(self, key: str, delta: int = 1) -> int:
        nxt = self.cfg_int(key) + int(delta)
        await self.set_setting(key, nxt)
        return nxt

    # -------------------- ФОТО КАРТОЧЕК --------------------

    async def reload_photos(self) -> None:
        async with self.connect() as conn:
            rows = await (await conn.execute("SELECT item_key, photo_id FROM item_photos")).fetchall()
        self._photos_cache = {str(r[0]): str(r[1]) for r in rows}

    def get_photo_id(self, item_key: str) -> str:
        return self._photos_cache.get(str(item_key), "")

    async def set_photo_id(self, item_key: str, photo_id: str) -> None:
        key = str(item_key).strip()
        pid = str(photo_id).strip()
        if pid:
            self._photos_cache[key] = pid
            async with self.connect() as conn:
                await conn.execute("INSERT OR REPLACE INTO item_photos (item_key, photo_id) VALUES (?, ?)", (key, pid))
                await conn.commit()
        else:
            self._photos_cache.pop(key, None)
            async with self.connect() as conn:
                await conn.execute("DELETE FROM item_photos WHERE item_key = ?", (key,))
                await conn.commit()

    # -------------------- ПОЧАСОВОЙ SUMMON-БАННЕР --------------------

    async def get_or_rotate_banner(self, force: bool = False) -> Tuple[Dict[str, str], int]:
        now = int(time.time())
        until = self.cfg_int("banner_until")
        if not force and until > now:
            try:
                cur = json.loads(self.cfg_str("banner_json") or "{}")
                if isinstance(cur, dict) and cur:
                    return {str(k): str(v) for k, v in cur.items()}, max(0, until - now)
            except Exception:
                pass
        banner: Dict[str, str] = {}
        for rk in RARITIES:
            pool = [uid_k for uid_k, m in UNITS.items() if m["rar"] == rk and m.get("in_summon")]
            if pool:
                banner[rk] = random.choice(pool)
        nxt_until = now + 3600
        await self.set_setting("banner_json", json.dumps(banner))
        await self.set_setting("banner_until", nxt_until)
        return banner, 3600

    # -------------------- ПОЛЬЗОВАТЕЛИ --------------------

    async def ensure_user(self, uid: int, username: str = "", full_name: str = "") -> Tuple[Dict[str, Any], bool]:
        now = int(time.time())
        uname = (username or "").strip()
        fname = (full_name or "Player").strip()[:48]
        async with self.connect() as conn:
            conn.row_factory = aiosqlite.Row
            row = await (await conn.execute("SELECT * FROM users WHERE user_id = ?", (uid,))).fetchone()
            if row:
                if row["username"] != uname or row["full_name"] != fname:
                    await conn.execute("UPDATE users SET username = ?, full_name = ? WHERE user_id = ?", (uname, fname, uid))
                    await conn.commit()
                d = dict(row)
                d["username"] = uname
                d["full_name"] = fname
                return d, False

            is_adm = 1 if (config.OWNER_ID and uid == config.OWNER_ID) else 0
            await conn.execute(
                "INSERT INTO users (user_id, username, full_name, tokens, souls, badges_json, is_admin, created_at) "
                "VALUES (?, ?, ?, 300, 3, '[\"join_game\"]', ?, ?)",
                (uid, uname, fname, is_adm, now),
            )
            await conn.execute(
                "INSERT INTO user_units (user_id, unit_id, level, xp, is_shiny, is_locked, equip_slot, enchant, serial_num, created_at) "
                "VALUES (?, 'freddy', 1, 0, 0, 0, 1, '', 0, ?)",
                (uid, now),
            )
            await conn.execute(
                "INSERT INTO user_units (user_id, unit_id, level, xp, is_shiny, is_locked, equip_slot, enchant, serial_num, created_at) "
                "VALUES (?, 'chica', 1, 0, 0, 0, 2, '', 0, ?)",
                (uid, now),
            )
            await conn.execute("INSERT OR IGNORE INTO unit_index (user_id, entry_key) VALUES (?, 'freddy:0')", (uid,))
            await conn.execute("INSERT OR IGNORE INTO unit_index (user_id, entry_key) VALUES (?, 'chica:0')", (uid,))
            await conn.commit()
            fresh = await (await conn.execute("SELECT * FROM users WHERE user_id = ?", (uid,))).fetchone()
            return dict(fresh), True

    async def get_user(self, uid: int) -> Optional[Dict[str, Any]]:
        async with self.connect() as conn:
            conn.row_factory = aiosqlite.Row
            r = await (await conn.execute("SELECT * FROM users WHERE user_id = ?", (uid,))).fetchone()
            return dict(r) if r else None

    async def find_user(self, query: str) -> Optional[Dict[str, Any]]:
        q = (query or "").strip()
        if not q:
            return None
        async with self.connect() as conn:
            conn.row_factory = aiosqlite.Row
            if q.isdigit():
                r = await (await conn.execute("SELECT * FROM users WHERE user_id = ?", (int(q),))).fetchone()
                return dict(r) if r else None
            clean = q.lstrip("@")
            r = await (await conn.execute("SELECT * FROM users WHERE LOWER(username) = LOWER(?) LIMIT 1", (clean,))).fetchone()
            if r:
                return dict(r)
            r = await (await conn.execute("SELECT * FROM users WHERE LOWER(full_name) LIKE LOWER(?) LIMIT 1", (f"%{clean}%",))).fetchone()
            return dict(r) if r else None

    async def list_users_page(self, page: int = 0, per: int = 8) -> Tuple[List[Dict[str, Any]], int]:
        async with self.connect() as conn:
            conn.row_factory = aiosqlite.Row
            tot = int((await (await conn.execute("SELECT COUNT(*) FROM users")).fetchone())[0] or 0)
            rows = await (await conn.execute(
                "SELECT * FROM users ORDER BY wins DESC, tokens DESC LIMIT ? OFFSET ?",
                (per, max(0, page) * per),
            )).fetchall()
            return [dict(r) for r in rows], tot

    async def update_user(self, uid: int, **fields: Any) -> None:
        if not fields:
            return
        cols = ", ".join(f"{k} = ?" for k in fields)
        async with self.connect() as conn:
            await conn.execute(f"UPDATE users SET {cols} WHERE user_id = ?", [*fields.values(), uid])
            await conn.commit()

    async def add_currency(self, uid: int, tokens: int = 0, souls: int = 0) -> None:
        async with self.connect() as conn:
            await conn.execute(
                "UPDATE users SET tokens = MAX(0, tokens + ?), souls = MAX(0, souls + ?) WHERE user_id = ?",
                (int(tokens), int(souls), uid),
            )
            await conn.commit()

    async def is_admin(self, uid: int) -> bool:
        if config.OWNER_ID and uid == config.OWNER_ID:
            return True
        u = await self.get_user(uid)
        return bool(u and int(u.get("is_admin") or 0) == 1)

    async def grant_gamepass(self, uid: int, gp_key: str) -> Tuple[bool, str]:
        u = await self.get_user(uid)
        if not u:
            return False, "Игрок не найден."
        cur = [str(x) for x in _jlist(u.get("gamepasses_json"))]
        if gp_key in cur:
            return False, "Этот геймпасс уже куплен."
        cur.append(gp_key)
        await self.update_user(uid, gamepasses_json=json.dumps(sorted(set(cur))))
        return True, "Геймпасс активирован."

    async def revoke_gamepass(self, uid: int, gp_key: str) -> None:
        u = await self.get_user(uid)
        if not u:
            return
        cur = [str(x) for x in _jlist(u.get("gamepasses_json")) if str(x) != gp_key]
        await self.update_user(uid, gamepasses_json=json.dumps(cur))

    async def has_bought_pack(self, u: Optional[Dict[str, Any]], pack_key: str) -> bool:
        if not u:
            return False
        bought = set(_jlist(u.get("bought_packs_json")))
        if pack_key == "excl_pack" and int(u.get("excl_pack_bought") or 0) == 1:
            return True
        return pack_key in bought

    async def grant_pack(self, uid: int, pack_key: str) -> Tuple[bool, str]:
        p = PACKS.get(pack_key)
        if not p:
            return False, "Пак не найден."
        u = await self.get_user(uid)
        if not u:
            return False, "Игрок не найден."
        if p.get("one_time") and await self.has_bought_pack(u, pack_key):
            return False, "Этот пак уже куплен."

        bought = set(_jlist(u.get("bought_packs_json")))
        if p.get("one_time"):
            bought.add(pack_key)
            upd: Dict[str, Any] = {"bought_packs_json": json.dumps(sorted(bought))}
            if pack_key == "excl_pack":
                upd["excl_pack_bought"] = 1
            await self.update_user(uid, **upd)

        if p.get("unit"):
            await self.add_unit(uid, str(p["unit"]), is_shiny=0)
        for pkey, qty in (p.get("presents") or []):
            await self.add_present(uid, str(pkey), int(qty))
        t_b = int(p.get("tokens_bonus") or 0)
        s_b = int(p.get("souls_bonus") or 0)
        if t_b or s_b:
            await self.add_currency(uid, tokens=t_b, souls=s_b)
        return True, f"Пак «{p['name']}» получен!"

    # -------------------- ЮНИТЫ, КОЛОДА И ИНДЕКС --------------------

    async def get_units(self, uid: int, only_deck: bool = False) -> List[Dict[str, Any]]:
        q = "SELECT * FROM user_units WHERE user_id = ?"
        if only_deck:
            q += " AND equip_slot > 0 ORDER BY equip_slot ASC"
        else:
            q += " ORDER BY equip_slot DESC, id DESC"
        async with self.connect() as conn:
            conn.row_factory = aiosqlite.Row
            return [dict(r) for r in await (await conn.execute(q, (uid,))).fetchall()]

    async def get_unit(self, uid: int, inst_id: int) -> Optional[Dict[str, Any]]:
        async with self.connect() as conn:
            conn.row_factory = aiosqlite.Row
            r = await (await conn.execute("SELECT * FROM user_units WHERE id = ? AND user_id = ?", (inst_id, uid))).fetchone()
            return dict(r) if r else None

    async def add_unit(
        self, uid: int, unit_id: str, is_shiny: int = 0, enchant: str = "", equip_slot: int = 0
    ) -> Tuple[int, int]:
        meta = UNITS.get(unit_id)
        if not meta:
            return 0, 0
        now = int(time.time())
        rar = meta["rar"]
        sh = 1 if int(is_shiny) else 0
        serial = 0
        async with self.connect() as conn:
            if rar in ("secret", "nightmare") or sh == 1:
                ekey = f"{unit_id}:{sh}"
                await conn.execute(
                    "INSERT INTO unit_exists (unit_key, total_count) VALUES (?, 1) "
                    "ON CONFLICT(unit_key) DO UPDATE SET total_count = total_count + 1",
                    (ekey,),
                )
                r = await (await conn.execute("SELECT total_count FROM unit_exists WHERE unit_key = ?", (ekey,))).fetchone()
                serial = int(r[0]) if r else 1
            cur = await conn.execute(
                "INSERT INTO user_units (user_id, unit_id, level, xp, is_shiny, is_locked, equip_slot, enchant, serial_num, created_at) "
                "VALUES (?, ?, 1, 0, ?, ?, ?, ?, ?, ?)",
                (uid, unit_id, sh, 1 if rar in ("secret", "nightmare") else 0, int(equip_slot), enchant, serial, now),
            )
            iid = int(cur.lastrowid)
            await conn.execute("INSERT OR IGNORE INTO unit_index (user_id, entry_key) VALUES (?, ?)", (uid, f"{unit_id}:{sh}"))
            if sh == 1:
                await conn.execute("INSERT OR IGNORE INTO unit_index (user_id, entry_key) VALUES (?, ?)", (uid, f"{unit_id}:0"))
            await conn.commit()
            return iid, serial

    async def set_unit_slot(self, uid: int, inst_id: int, slot: int) -> Tuple[bool, str]:
        """Ставит юнита в слот 1..5 или снимает (0). Запрещает 2 одинаковых `unit_id` в колоде!"""
        slot = max(0, min(config.DECK_SIZE, int(slot)))
        async with self.connect() as conn:
            conn.row_factory = aiosqlite.Row
            r = await (await conn.execute(
                "SELECT id, unit_id, equip_slot FROM user_units WHERE id = ? AND user_id = ?", (inst_id, uid)
            )).fetchone()
            if not r:
                return False, "Юнит не найден."
            uk = str(r["unit_id"])
            if slot > 0:
                dup = await (await conn.execute(
                    "SELECT id, equip_slot FROM user_units "
                    "WHERE user_id = ? AND unit_id = ? AND equip_slot > 0 AND id != ? AND equip_slot != ?",
                    (uid, uk, inst_id, slot),
                )).fetchone()
                if dup:
                    uname = UNITS.get(uk, {"name": uk})["name"]
                    return False, f"Юнит {uname} уже стоит в слоте {dup['equip_slot']}! Двух одинаковых башен в колоде быть не может."
                await conn.execute("UPDATE user_units SET equip_slot = 0 WHERE user_id = ? AND equip_slot = ?", (uid, slot))
            await conn.execute("UPDATE user_units SET equip_slot = ? WHERE id = ? AND user_id = ?", (slot, inst_id, uid))
            await conn.commit()
        return True, (f"Поставлен в слот {slot}" if slot > 0 else "Снят с колоды")

    async def set_deck_ids(self, uid: int, inst_ids: List[int]) -> None:
        """Назначает слоты 1..5 с гарантированной проверкой уникальности `unit_id`."""
        clean = [int(x) for x in inst_ids if int(x) > 0]
        async with self.connect() as conn:
            conn.row_factory = aiosqlite.Row
            await conn.execute("UPDATE user_units SET equip_slot = 0 WHERE user_id = ?", (uid,))
            seen_u: Set[str] = set()
            slot = 1
            for iid in clean:
                if slot > config.DECK_SIZE:
                    break
                r = await (await conn.execute(
                    "SELECT unit_id FROM user_units WHERE id = ? AND user_id = ?", (iid, uid)
                )).fetchone()
                if not r:
                    continue
                uk = str(r["unit_id"])
                if uk in seen_u:
                    continue
                seen_u.add(uk)
                await conn.execute("UPDATE user_units SET equip_slot = ? WHERE id = ? AND user_id = ?", (slot, iid, uid))
                slot += 1
            await conn.commit()

    async def deduplicate_user_deck(self, uid: int) -> int:
        """Снимает дубликаты одного `unit_id`, если они остались в колоде со старой версии БД."""
        async with self.connect() as conn:
            conn.row_factory = aiosqlite.Row
            rows = await (await conn.execute(
                "SELECT id, unit_id FROM user_units WHERE user_id = ? AND equip_slot > 0 ORDER BY equip_slot ASC, id ASC",
                (uid,),
            )).fetchall()
            seen: Set[str] = set()
            to_unequip: List[int] = []
            for r in rows:
                uk = str(r["unit_id"])
                if uk in seen:
                    to_unequip.append(int(r["id"]))
                else:
                    seen.add(uk)
            if to_unequip:
                ph = ",".join("?" for _ in to_unequip)
                await conn.execute(f"UPDATE user_units SET equip_slot = 0 WHERE user_id = ? AND id IN ({ph})", [uid, *to_unequip])
                await conn.commit()
            return len(to_unequip)


    async def set_unit_enchant(self, uid: int, inst_id: int, ench_key: str) -> None:
        async with self.connect() as conn:
            await conn.execute("UPDATE user_units SET enchant = ? WHERE id = ? AND user_id = ?", (ench_key, inst_id, uid))
            await conn.commit()

    async def toggle_unit_lock(self, uid: int, inst_id: int) -> Tuple[bool, int]:
        async with self.connect() as conn:
            r = await (await conn.execute("SELECT is_locked FROM user_units WHERE id = ? AND user_id = ?", (inst_id, uid))).fetchone()
            if not r:
                return False, 0
            nxt = 0 if int(r[0] or 0) else 1
            await conn.execute("UPDATE user_units SET is_locked = ? WHERE id = ? AND user_id = ?", (nxt, inst_id, uid))
            await conn.commit()
            return True, nxt

    async def delete_units(self, uid: int, inst_ids: List[int], force: bool = False) -> int:
        ids = [int(x) for x in inst_ids if int(x) > 0]
        if not ids:
            return 0
        ph = ",".join("?" for _ in ids)
        cond = "" if force else " AND is_locked = 0 AND equip_slot = 0"
        async with self.connect() as conn:
            cur = await conn.execute(f"DELETE FROM user_units WHERE user_id = ? AND id IN ({ph}){cond}", [uid, *ids])
            await conn.commit()
            return int(cur.rowcount or 0)

    async def add_deck_xp(self, uid: int, xp_gain: int) -> int:
        """Уровни юнитов удалены — оставлено заглушкой для совместимости."""
        return 0

    async def get_index_entries(self, uid: int) -> Set[str]:
        async with self.connect() as conn:
            rows = await (await conn.execute("SELECT entry_key FROM unit_index WHERE user_id = ?", (uid,))).fetchall()
            return {str(r[0]) for r in rows}

    async def get_exist_count(self, unit_id: str, is_shiny: int = 0) -> int:
        async with self.connect() as conn:
            r = await (await conn.execute(
                "SELECT total_count FROM unit_exists WHERE unit_key = ?", (f"{unit_id}:{int(bool(is_shiny))}",)
            )).fetchone()
            return int(r[0]) if r else 0

    async def get_exclusive1_progress(self, uid: int) -> Tuple[List[str], bool]:
        idx = await self.get_index_entries(uid)
        u = await self.get_user(uid)
        have = [uid_k for uid_k in EXCLUSIVE_1_REQUIRED if (f"{uid_k}:0" in idx or f"{uid_k}:1" in idx)]
        claimed = bool(u and int(u.get("shadow_bonnie_claimed") or 0) == 1)
        return have, claimed

    async def claim_shadow_bonnie(self, uid: int) -> Tuple[bool, str]:
        have, claimed = await self.get_exclusive1_progress(uid)
        if claimed:
            return False, "Shadow Bonnie уже получен."
        if len(have) < len(EXCLUSIVE_1_REQUIRED):
            return False, f"Собрано {len(have)}/{len(EXCLUSIVE_1_REQUIRED)} юнитов из Exclusive Present 1."
        await self.update_user(uid, shadow_bonnie_claimed=1)
        sh = 1 if (random.random() * 100.0) < config.SHINY_CHANCE_PCT else 0
        _, sn = await self.add_unit(uid, "shadow_bonnie", is_shiny=sh)
        await self.log_player(uid, "nightmare", f"Забрал 🖤 Shadow Bonnie #{sn:04d} за коллекцию Exclusive Present 1")
        return True, f"🖤 Получен Nightmare Shadow Bonnie #{sn:04d}{' ✨ SHINY' if sh else ''}!"

    # -------------------- ПОДАРКИ И REMNANTS --------------------

    async def get_presents(self, uid: int) -> Dict[str, int]:
        async with self.connect() as conn:
            rows = await (await conn.execute(
                "SELECT item_key, qty FROM user_presents WHERE user_id = ? AND qty > 0", (uid,)
            )).fetchall()
        return {str(r[0]): int(r[1]) for r in rows}

    async def add_present(self, uid: int, item_key: str, delta: int = 1) -> None:
        if delta == 0:
            return
        async with self.connect() as conn:
            await conn.execute(
                "INSERT INTO user_presents (user_id, item_key, qty) VALUES (?, ?, MAX(0, ?)) "
                "ON CONFLICT(user_id, item_key) DO UPDATE SET qty = MAX(0, qty + ?)",
                (uid, str(item_key), int(delta), int(delta)),
            )
            await conn.commit()

    async def consume_present(self, uid: int, item_key: str, qty: int = 1) -> bool:
        qty = max(1, int(qty))
        async with self.connect() as conn:
            r = await (await conn.execute(
                "SELECT qty FROM user_presents WHERE user_id = ? AND item_key = ?", (uid, item_key)
            )).fetchone()
            if not r or int(r[0] or 0) < qty:
                return False
            await conn.execute(
                "UPDATE user_presents SET qty = qty - ? WHERE user_id = ? AND item_key = ?",
                (qty, uid, item_key),
            )
            await conn.commit()
            return True

    # -------------------- SEASON 1 PASS (VIP +20% XP ИДЁТ СЮДА!) --------------------

    async def add_bp_xp(self, uid: int, raw_xp: int) -> int:
        u = await self.get_user(uid)
        if not u or raw_xp <= 0:
            return 0
        gps = set(_jlist(u.get("gamepasses_json")))
        mult = 1.0
        if "vip" in gps:
            mult += 0.20
        if "premium_pass" in gps:
            mult += 0.20
        if self.cfg_int("srv_xp_until") > int(time.time()):
            mult *= max(1.0, self.cfg_float("srv_xp_mult"))
        gain = max(1, int(round(raw_xp * mult)))
        max_xp = 30 * BP_XP_PER_LEVEL
        async with self.connect() as conn:
            await conn.execute("UPDATE users SET bp_xp = MIN(?, bp_xp + ?) WHERE user_id = ?", (max_xp, gain, uid))
            await conn.commit()
        return gain

    async def _give_bp_reward(self, uid: int, rew: Tuple[str, str, int, str]) -> str:
        kind, key, qty, lbl = rew
        if kind == "tokens":
            await self.add_currency(uid, tokens=qty)
        elif kind == "souls":
            await self.add_currency(uid, souls=qty)
        elif kind in ("present", "remnant"):
            await self.add_present(uid, key, qty)
        elif kind == "unit":
            sh = 1 if (random.random() * 100.0) < config.SHINY_CHANCE_PCT else 0
            await self.add_unit(uid, key, is_shiny=sh)
            return f"{lbl}{' ✨' if sh else ''}"
        return lbl

    async def claim_bp_all(self, uid: int) -> Tuple[int, str]:
        u = await self.get_user(uid)
        if not u:
            return 0, "Игрок не найден."
        cur_lvl = min(30, int(u.get("bp_xp") or 0) // BP_XP_PER_LEVEL)
        if cur_lvl <= 0:
            return 0, "Пока нет открытых уровней Season 1 Pass (нужно 80 XP за уровень)."
        has_prem = "premium_pass" in set(_jlist(u.get("gamepasses_json")))
        cl_free = {int(x) for x in _jlist(u.get("bp_claimed_free_json"))}
        cl_prem = {int(x) for x in _jlist(u.get("bp_claimed_prem_json"))}

        got: List[str] = []
        for row in SEASON1_PASS:
            lv = int(row["lvl"])
            if lv > cur_lvl:
                break
            if lv not in cl_free:
                cl_free.add(lv)
                got.append(await self._give_bp_reward(uid, row["free"]))
            if has_prem and lv not in cl_prem:
                cl_prem.add(lv)
                got.append(await self._give_bp_reward(uid, row["prem"]))

        if not got:
            return 0, "Все доступные награды уже собраны."
        await self.update_user(
            uid,
            bp_claimed_free_json=json.dumps(sorted(cl_free)),
            bp_claimed_prem_json=json.dumps(sorted(cl_prem)),
        )
        preview = ", ".join(got[:6]) + (f" и ещё {len(got) - 6}" if len(got) > 6 else "")
        return len(got), f"Забрано наград ({len(got)}): {preview}"

    async def skip_bp_level(self, uid: int) -> Tuple[bool, str]:
        u = await self.get_user(uid)
        if not u:
            return False, "Игрок не найден."
        cur_xp = int(u.get("bp_xp") or 0)
        cur_lvl = cur_xp // BP_XP_PER_LEVEL
        if cur_lvl >= 30:
            return False, "Season 1 Pass уже на 30 уровне."
        if int(u.get("souls") or 0) < BP_SKIP_SOULS:
            return False, f"Для пропуска уровня нужно {BP_SKIP_SOULS} Souls."
        nxt_xp = min(30 * BP_XP_PER_LEVEL, (cur_lvl + 1) * BP_XP_PER_LEVEL)
        await self.add_currency(uid, souls=-BP_SKIP_SOULS)
        await self.update_user(uid, bp_xp=nxt_xp)
        return True, f"Уровень повышен до {cur_lvl + 1}/30 (-{BP_SKIP_SOULS} Souls)."

    # -------------------- PLAYTIME GIFTS, КВЕСТЫ, STREAK, ЗНАЧКИ --------------------

    async def get_playtime_state(self, uid: int) -> Tuple[int, Set[int]]:
        dkey = today_key()
        now = int(time.time())
        async with self.connect() as conn:
            r = await (await conn.execute(
                "SELECT started_at, claimed_json FROM playtime_gifts WHERE day_key = ? AND user_id = ?", (dkey, uid)
            )).fetchone()
            if r:
                return int(r[0]), {int(x) for x in _jlist(r[1])}
            await conn.execute(
                "INSERT INTO playtime_gifts (day_key, user_id, started_at, claimed_json) VALUES (?, ?, ?, '[]')",
                (dkey, uid, now),
            )
            await conn.commit()
            return now, set()

    async def claim_playtime_gift(self, uid: int, idx: int) -> Tuple[bool, str]:
        spec = next((g for g in PLAYTIME_GIFTS if g[0] == idx), None)
        if not spec:
            return False, "Подарок не найден."
        _, wait_s, kind, key, qty, lbl = spec
        started, claimed = await self.get_playtime_state(uid)
        if idx in claimed:
            return False, "Этот подарок уже собран сегодня."
        elapsed = int(time.time()) - started
        if elapsed < wait_s:
            return False, f"Откроется через {wait_s - elapsed}с."
        claimed.add(idx)
        async with self.connect() as conn:
            await conn.execute(
                "UPDATE playtime_gifts SET claimed_json = ? WHERE day_key = ? AND user_id = ?",
                (json.dumps(sorted(claimed)), today_key(), uid),
            )
            await conn.commit()
        if kind == "tokens":
            await self.add_currency(uid, tokens=qty)
        elif kind == "souls":
            await self.add_currency(uid, souls=qty)
        elif kind == "present":
            await self.add_present(uid, key, qty)
        return True, f"Подарок #{idx}: {lbl}"

    async def inc_quest(self, uid: int, stat_key: str, delta: int = 1) -> None:
        if delta <= 0:
            return
        dk, wk = f"D:{today_key()}", f"W:{week_key()}"
        async with self.connect() as conn:
            for pk in (dk, wk):
                await conn.execute(
                    "INSERT INTO quests_progress (period_key, user_id, stat_key, val, claimed) VALUES (?, ?, ?, ?, 0) "
                    "ON CONFLICT(period_key, user_id, stat_key) DO UPDATE SET val = val + excluded.val",
                    (pk, uid, stat_key, int(delta)),
                )
            await conn.commit()

    async def get_quests_state(self, uid: int, weekly: bool = False) -> Dict[str, Tuple[int, bool]]:
        pk = f"W:{week_key()}" if weekly else f"D:{today_key()}"
        async with self.connect() as conn:
            rows = await (await conn.execute(
                "SELECT stat_key, val, claimed FROM quests_progress WHERE period_key = ? AND user_id = ?",
                (pk, uid),
            )).fetchall()
        return {str(r[0]): (int(r[1] or 0), bool(r[2])) for r in rows}

    async def mark_quest_claimed(self, uid: int, stat_key: str, weekly: bool = False) -> None:
        pk = f"W:{week_key()}" if weekly else f"D:{today_key()}"
        async with self.connect() as conn:
            await conn.execute(
                "INSERT INTO quests_progress (period_key, user_id, stat_key, val, claimed) VALUES (?, ?, ?, 0, 1) "
                "ON CONFLICT(period_key, user_id, stat_key) DO UPDATE SET claimed = 1",
                (pk, uid, stat_key),
            )
            await conn.commit()

    async def get_daily_streak_info(self, uid: int) -> Dict[str, Any]:
        u = await self.get_user(uid)
        if not u:
            return {"day": 0, "can_claim": False, "next_day": 1}
        cur_d = int(u.get("streak_day") or 0)
        last_d = str(u.get("streak_last_date") or "")
        tk, yk = today_key(), yesterday_key()
        if last_d == tk:
            return {"day": cur_d, "can_claim": False, "next_day": (cur_d % 7) + 1}
        nxt = (cur_d % 7) + 1 if last_d == yk else 1
        return {"day": cur_d if last_d == yk else 0, "can_claim": True, "next_day": nxt}

    async def claim_daily_streak(self, uid: int) -> Tuple[bool, str]:
        info = await self.get_daily_streak_info(uid)
        if not info["can_claim"]:
            return False, "Награда за сегодня уже забрана."
        nxt = int(info["next_day"])
        spec = DAILY_STREAK_REWARDS[max(0, min(6, nxt - 1))]
        await self.update_user(uid, streak_day=nxt, streak_last_date=today_key())
        if spec.get("tokens") or spec.get("souls"):
            await self.add_currency(uid, tokens=int(spec.get("tokens", 0)), souls=int(spec.get("souls", 0)))
        if spec.get("present"):
            await self.add_present(uid, str(spec["present"]), 1)
        return True, f"День {nxt}/7: {spec['lbl']}"

    async def unlock_badge(self, uid: int, badge_id: str) -> Optional[str]:
        spec = BADGE_BY_ID.get(badge_id)
        if not spec:
            return None
        u = await self.get_user(uid)
        if not u:
            return None
        cur = [str(x) for x in _jlist(u.get("badges_json"))]
        if badge_id in cur:
            return None
        cur.append(badge_id)
        await self.update_user(uid, badges_json=json.dumps(cur))
        await self.add_currency(uid, tokens=int(spec["tokens"]), souls=int(spec["souls"]))
        p_note = ""
        if spec.get("present"):
            await self.add_present(uid, str(spec["present"]), 1)
            p_note = f" + 1x {PRESENTS[spec['present']]['name']}"
        return f"Значок «{spec['name']}»: +{spec['tokens']} Tokens, +{spec['souls']} Souls{p_note}"

    # -------------------- КЛАНЫ (ЛИМИТЫ: 10 ПОБЕД/ДЕНЬ ИГРОКУ, 200 ПОБЕД/ДЕНЬ КЛАНУ) --------------------

    async def create_clan(self, uid: int, name: str, tag: str, pay_souls: bool = False) -> Tuple[bool, str]:
        cname = name.strip()[:24]
        ctag = tag.strip().upper()[:4]
        if len(cname) < 3 or len(ctag) < 2 or not ctag.isalnum():
            return False, "Название от 3 симв., тег 2-4 лат. буквы/цифры."
        async with self.connect() as conn:
            conn.row_factory = aiosqlite.Row
            u = await (await conn.execute("SELECT tokens, souls, clan_id FROM users WHERE user_id = ?", (uid,))).fetchone()
            if not u:
                return False, "Игрок не найден."
            if int(u["clan_id"] or 0) > 0:
                return False, "Вы уже состоите в клане."
            if pay_souls:
                if int(u["souls"]) < config.CLAN_CREATE_SOULS:
                    return False, f"Нужно {config.CLAN_CREATE_SOULS} Souls."
            else:
                if int(u["tokens"]) < config.CLAN_CREATE_TOKENS:
                    return False, f"Нужно {config.CLAN_CREATE_TOKENS:,} Tokens."
            dup = await (await conn.execute(
                "SELECT 1 FROM clans WHERE LOWER(name) = LOWER(?) OR UPPER(tag) = UPPER(?)", (cname, ctag)
            )).fetchone()
            if dup:
                return False, "Клан с таким названием или тегом уже существует."

            if pay_souls:
                await conn.execute("UPDATE users SET souls = souls - ? WHERE user_id = ?", (config.CLAN_CREATE_SOULS, uid))
            else:
                await conn.execute("UPDATE users SET tokens = tokens - ? WHERE user_id = ?", (config.CLAN_CREATE_TOKENS, uid))
            cur = await conn.execute(
                "INSERT INTO clans (name, tag, leader_id, crowns, max_members, treasury_tokens, created_at) "
                "VALUES (?, ?, ?, 0, ?, 0, ?)",
                (cname, ctag, uid, config.CLAN_BASE_MEMBERS, int(time.time())),
            )
            cid = int(cur.lastrowid)
            await conn.execute(
                "UPDATE users SET clan_id = ?, clan_role = 'leader', clan_crowns = 0 WHERE user_id = ?",
                (cid, uid),
            )
            await conn.commit()
        return True, f"Клан [{ctag}] {cname} создан."

    async def get_clan(self, clan_id: int) -> Optional[Dict[str, Any]]:
        if int(clan_id or 0) <= 0:
            return None
        async with self.connect() as conn:
            conn.row_factory = aiosqlite.Row
            r = await (await conn.execute("SELECT * FROM clans WHERE id = ?", (int(clan_id),))).fetchone()
            return dict(r) if r else None

    async def find_clan(self, query: str) -> Optional[Dict[str, Any]]:
        q = (query or "").strip()
        if not q:
            return None
        async with self.connect() as conn:
            conn.row_factory = aiosqlite.Row
            r = await (await conn.execute(
                "SELECT * FROM clans WHERE UPPER(tag) = UPPER(?) OR LOWER(name) LIKE LOWER(?) LIMIT 1",
                (q.strip("[]"), f"%{q}%"),
            )).fetchone()
            return dict(r) if r else None

    async def get_clan_members(self, clan_id: int) -> List[Dict[str, Any]]:
        async with self.connect() as conn:
            conn.row_factory = aiosqlite.Row
            rows = await (await conn.execute(
                "SELECT user_id, full_name, clan_role, clan_crowns, wins FROM users WHERE clan_id = ? "
                "ORDER BY CASE clan_role WHEN 'leader' THEN 1 WHEN 'officer' THEN 2 ELSE 3 END, clan_crowns DESC",
                (int(clan_id),),
            )).fetchall()
            return [dict(r) for r in rows]

    async def list_top_clans(self, limit: int = 10) -> List[Dict[str, Any]]:
        async with self.connect() as conn:
            conn.row_factory = aiosqlite.Row
            rows = await (await conn.execute(
                "SELECT c.*, COUNT(u.user_id) AS m_cnt FROM clans c "
                "LEFT JOIN users u ON u.clan_id = c.id "
                "GROUP BY c.id ORDER BY c.crowns DESC, m_cnt DESC LIMIT ?",
                (limit,),
            )).fetchall()
            return [dict(r) for r in rows]

    async def join_clan(self, uid: int, clan_id: int) -> Tuple[bool, str]:
        async with self.connect() as conn:
            conn.row_factory = aiosqlite.Row
            u = await (await conn.execute("SELECT clan_id FROM users WHERE user_id = ?", (uid,))).fetchone()
            if not u or int(u["clan_id"] or 0) > 0:
                return False, "Вы уже в клане."
            c = await (await conn.execute("SELECT id, name, tag, max_members FROM clans WHERE id = ?", (clan_id,))).fetchone()
            if not c:
                return False, "Клан не найден."
            cnt = int((await (await conn.execute("SELECT COUNT(*) FROM users WHERE clan_id = ?", (clan_id,))).fetchone())[0] or 0)
            if cnt >= int(c["max_members"]):
                return False, f"Клан заполнен ({cnt}/{c['max_members']})."
            await conn.execute("UPDATE users SET clan_id = ?, clan_role = 'member' WHERE user_id = ?", (clan_id, uid))
            await conn.commit()
        return True, f"Вы вступили в [{c['tag']}] {c['name']}."

    async def leave_clan(self, uid: int) -> Tuple[bool, str]:
        async with self.connect() as conn:
            conn.row_factory = aiosqlite.Row
            u = await (await conn.execute("SELECT clan_id, clan_role FROM users WHERE user_id = ?", (uid,))).fetchone()
            cid = int(u["clan_id"] or 0) if u else 0
            if cid <= 0:
                return False, "Вы не в клане."
            await conn.execute("UPDATE users SET clan_id = 0, clan_role = '' WHERE user_id = ?", (uid,))
            if str(u["clan_role"]) == "leader":
                nxt = await (await conn.execute(
                    "SELECT user_id FROM users WHERE clan_id = ? ORDER BY clan_crowns DESC LIMIT 1", (cid,)
                )).fetchone()
                if nxt:
                    await conn.execute("UPDATE users SET clan_role = 'leader' WHERE user_id = ?", (int(nxt["user_id"]),))
                    await conn.execute("UPDATE clans SET leader_id = ? WHERE id = ?", (int(nxt["user_id"]), cid))
                else:
                    await conn.execute("DELETE FROM clans WHERE id = ?", (cid,))
            await conn.commit()
        return True, "Вы вышли из клана."

    async def get_clan_daily_wins(self, uid: int, clan_id: int) -> Tuple[int, int]:
        """Возвращает (побед_игрока_сегодня_в_клан, побед_клана_сегодня)."""
        dk = today_key()
        async with self.connect() as conn:
            ru = await (await conn.execute(
                "SELECT wins FROM clan_daily_user_wins WHERE day_key = ? AND user_id = ?", (dk, uid)
            )).fetchone()
            rc = await (await conn.execute(
                "SELECT wins FROM clan_daily_clan_wins WHERE day_key = ? AND clan_id = ?", (dk, clan_id)
            )).fetchone()
        return int(ru[0] or 0) if ru else 0, int(rc[0] or 0) if rc else 0

    async def add_clan_crowns(self, uid: int, crowns: int) -> Tuple[int, str]:
        """
        Начисляет клановые короны за победу с жёсткими дневными лимитами:
          • Максимум 10 побед в день от одного игрока (`CLAN_DAILY_USER_WINS`).
          • Максимум 200 побед в день суммарно на весь клан (`CLAN_DAILY_TOTAL_WINS`).
        Возвращает (начисленные_короны, пометка_о_лимите).
        """
        if crowns <= 0:
            return 0, ""
        dk = today_key()
        async with self.connect() as conn:
            r = await (await conn.execute("SELECT clan_id FROM users WHERE user_id = ?", (uid,))).fetchone()
            cid = int(r[0] or 0) if r else 0
            if cid <= 0:
                return 0, ""

            ru = await (await conn.execute(
                "SELECT wins FROM clan_daily_user_wins WHERE day_key = ? AND user_id = ?", (dk, uid)
            )).fetchone()
            u_wins = int(ru[0] or 0) if ru else 0
            if u_wins >= config.CLAN_DAILY_USER_WINS:
                return 0, f"Лимит вклада на сегодня ({u_wins}/{config.CLAN_DAILY_USER_WINS} побед)"

            rc = await (await conn.execute(
                "SELECT wins FROM clan_daily_clan_wins WHERE day_key = ? AND clan_id = ?", (dk, cid)
            )).fetchone()
            c_wins = int(rc[0] or 0) if rc else 0
            if c_wins >= config.CLAN_DAILY_TOTAL_WINS:
                return 0, f"Общий лимит клана на сегодня ({c_wins}/{config.CLAN_DAILY_TOTAL_WINS})"

            await conn.execute(
                "INSERT INTO clan_daily_user_wins (day_key, user_id, wins) VALUES (?, ?, 1) "
                "ON CONFLICT(day_key, user_id) DO UPDATE SET wins = wins + 1",
                (dk, uid),
            )
            await conn.execute(
                "INSERT INTO clan_daily_clan_wins (day_key, clan_id, wins) VALUES (?, ?, 1) "
                "ON CONFLICT(day_key, clan_id) DO UPDATE SET wins = wins + 1",
                (dk, cid),
            )
            await conn.execute("UPDATE users SET clan_crowns = clan_crowns + ? WHERE user_id = ?", (int(crowns), uid))
            await conn.execute("UPDATE clans SET crowns = crowns + ? WHERE id = ?", (int(crowns), cid))
            await conn.commit()
        return int(crowns), f"вклад {u_wins + 1}/{config.CLAN_DAILY_USER_WINS} • клан {c_wins + 1}/{config.CLAN_DAILY_TOTAL_WINS}"

    async def claim_clan_milestone(self, uid: int, mkey: str) -> Tuple[bool, str]:
        spec = next((x for x in CLAN_MILESTONES if x[0] == mkey), None)
        if not spec:
            return False, "Веха не найдена."
        _, need, title, rew = spec
        u = await self.get_user(uid)
        if not u or int(u.get("clan_id") or 0) <= 0:
            return False, "Вступите в клан."
        cl = set(_jlist(u.get("clan_milestones_json")))
        if mkey in cl:
            return False, "Уже забрано."
        have = int(u.get("clan_crowns") or 0)
        if have < need:
            return False, f"Нужно {need} Crowns (у вас {have})."
        cl.add(mkey)
        await self.update_user(uid, clan_milestones_json=json.dumps(sorted(cl)))
        parts: List[str] = []
        if rew.get("tokens") or rew.get("souls"):
            await self.add_currency(uid, tokens=int(rew.get("tokens", 0)), souls=int(rew.get("souls", 0)))
            if rew.get("tokens"):
                parts.append(f"+{rew['tokens']} Tokens")
            if rew.get("souls"):
                parts.append(f"+{rew['souls']} Souls")
        if rew.get("present"):
            q = int(rew.get("qty", 1))
            await self.add_present(uid, str(rew["present"]), q)
            parts.append(f"+{q}x {PRESENTS[rew['present']]['name']}")
        return True, f"Веха «{title}»: " + ", ".join(parts)

    # -------------------- РЕФЕРАЛЫ, ТРЕЙД, ПРОМО, ТОПЫ, ЛОГИ --------------------

    async def register_referral(self, uid: int, referrer_id: int) -> bool:
        uid, referrer_id = int(uid), int(referrer_id)
        if uid <= 0 or referrer_id <= 0 or uid == referrer_id:
            return False
        async with self.connect() as conn:
            if not await (await conn.execute("SELECT 1 FROM users WHERE user_id = ?", (referrer_id,))).fetchone():
                return False
            if await (await conn.execute("SELECT 1 FROM referrals WHERE referred_id = ?", (uid,))).fetchone():
                return False
            await conn.execute(
                "INSERT INTO referrals (referred_id, referrer_id, activated, created_at) VALUES (?, ?, 0, ?)",
                (uid, referrer_id, int(time.time())),
            )
            await conn.execute("UPDATE users SET referred_by = ? WHERE user_id = ?", (referrer_id, uid))
            await conn.commit()
        return True

    async def activate_referral_if_ready(self, uid: int) -> Optional[int]:
        async with self.connect() as conn:
            u = await (await conn.execute("SELECT wins FROM users WHERE user_id = ?", (uid,))).fetchone()
            if not u or int(u[0] or 0) < config.REF_ACTIVATE_WINS:
                return None
            r = await (await conn.execute("SELECT referrer_id, activated FROM referrals WHERE referred_id = ?", (uid,))).fetchone()
            if not r or int(r[1] or 0) == 1:
                return None
            rid = int(r[0])
            await conn.execute("UPDATE referrals SET activated = 1 WHERE referred_id = ?", (uid,))
            await conn.execute("UPDATE users SET tokens = tokens + 300, souls = souls + 2 WHERE user_id = ?", (uid,))
            await conn.execute("UPDATE users SET tokens = tokens + 500, souls = souls + 3 WHERE user_id = ?", (rid,))
            await conn.commit()
        return rid

    async def get_ref_active_count(self, uid: int) -> int:
        async with self.connect() as conn:
            r = await (await conn.execute("SELECT COUNT(*) FROM referrals WHERE referrer_id = ? AND activated = 1", (uid,))).fetchone()
            return int(r[0] or 0) if r else 0

    async def get_ref_summary(self, uid: int) -> Dict[str, Any]:
        async with self.connect() as conn:
            tot = int((await (await conn.execute("SELECT COUNT(*) FROM referrals WHERE referrer_id = ?", (uid,))).fetchone())[0] or 0)
            act = int((await (await conn.execute("SELECT COUNT(*) FROM referrals WHERE referrer_id = ? AND activated = 1", (uid,))).fetchone())[0] or 0)
            ur = await (await conn.execute("SELECT ref_claimed_json FROM users WHERE user_id = ?", (uid,))).fetchone()
        cl = set(_jlist(ur[0] if ur else "[]"))
        return {"total": tot, "active": act, "claimed": cl, "boost_pct": min(25, act * 5)}

    async def claim_ref_milestone(self, uid: int, mkey: str) -> Tuple[bool, str]:
        spec = next((x for x in REF_MILESTONES if x[0] == mkey), None)
        if not spec:
            return False, "Веха не найдена."
        _, need, title, rew = spec
        s = await self.get_ref_summary(uid)
        if mkey in s["claimed"]:
            return False, "Уже забрано."
        if s["active"] < need:
            return False, f"Нужно {need} активных друзей (есть {s['active']})."
        await self.update_user(uid, ref_claimed_json=json.dumps(sorted(s["claimed"] | {mkey})))
        parts: List[str] = []
        if rew.get("tokens") or rew.get("souls"):
            await self.add_currency(uid, tokens=int(rew.get("tokens", 0)), souls=int(rew.get("souls", 0)))
            if rew.get("tokens"):
                parts.append(f"+{rew['tokens']:,} Tokens")
            if rew.get("souls"):
                parts.append(f"+{rew['souls']} Souls")
        if rew.get("present"):
            await self.add_present(uid, str(rew["present"]), 1)
            parts.append(f"1x {PRESENTS[rew['present']]['name']}")
        return True, f"Веха «{title}»: " + ", ".join(parts)

    async def execute_p2p_trade(
        self, u1: int, p1_ids: List[int], s1: int, u2: int, p2_ids: List[int], s2: int
    ) -> Tuple[bool, str]:
        s1, s2 = max(0, int(s1)), max(0, int(s2))
        async with self.connect() as conn:
            conn.row_factory = aiosqlite.Row
            r1 = await (await conn.execute("SELECT souls FROM users WHERE user_id = ?", (u1,))).fetchone()
            r2 = await (await conn.execute("SELECT souls FROM users WHERE user_id = ?", (u2,))).fetchone()
            if not r1 or not r2 or int(r1["souls"]) < s1 or int(r2["souls"]) < s2:
                return False, "У одного из игроков не хватает Souls."
            for owner, ids in ((u1, p1_ids), (u2, p2_ids)):
                for iid in ids:
                    ur = await (await conn.execute(
                        "SELECT id, user_id, equip_slot, is_locked FROM user_units WHERE id = ?", (iid,)
                    )).fetchone()
                    if not ur or int(ur["user_id"]) != owner or int(ur["equip_slot"]) > 0 or int(ur["is_locked"]) == 1:
                        return False, "Один из юнитов в колоде, под замком или уже передан."
            if s1 > 0:
                await conn.execute("UPDATE users SET souls = souls - ? WHERE user_id = ?", (s1, u1))
                await conn.execute("UPDATE users SET souls = souls + ? WHERE user_id = ?", (s1, u2))
            if s2 > 0:
                await conn.execute("UPDATE users SET souls = souls - ? WHERE user_id = ?", (s2, u2))
                await conn.execute("UPDATE users SET souls = souls + ? WHERE user_id = ?", (s2, u1))
            for iid in p1_ids:
                ur = await (await conn.execute("SELECT unit_id, is_shiny FROM user_units WHERE id = ?", (iid,))).fetchone()
                await conn.execute("UPDATE user_units SET user_id = ?, equip_slot = 0 WHERE id = ?", (u2, iid))
                if ur:
                    await conn.execute("INSERT OR IGNORE INTO unit_index (user_id, entry_key) VALUES (?, ?)", (u2, f"{ur['unit_id']}:{ur['is_shiny']}"))
                    await conn.execute("INSERT OR IGNORE INTO unit_index (user_id, entry_key) VALUES (?, ?)", (u2, f"{ur['unit_id']}:0"))
            for iid in p2_ids:
                ur = await (await conn.execute("SELECT unit_id, is_shiny FROM user_units WHERE id = ?", (iid,))).fetchone()
                await conn.execute("UPDATE user_units SET user_id = ?, equip_slot = 0 WHERE id = ?", (u1, iid))
                if ur:
                    await conn.execute("INSERT OR IGNORE INTO unit_index (user_id, entry_key) VALUES (?, ?)", (u1, f"{ur['unit_id']}:{ur['is_shiny']}"))
                    await conn.execute("INSERT OR IGNORE INTO unit_index (user_id, entry_key) VALUES (?, ?)", (u1, f"{ur['unit_id']}:0"))
            await conn.commit()
        await self.log_player(u1, "trade", f"Обмен с {u2}: отдал {len(p1_ids)}юн/{s1}👻, получил {len(p2_ids)}юн/{s2}👻")
        return True, "Обмен завершён."

    async def redeem_promo(self, uid: int, code: str) -> Tuple[bool, str]:
        clean = (code or "").strip().upper()
        if not clean:
            return False, "Введите промокод."
        async with self.connect() as conn:
            conn.row_factory = aiosqlite.Row
            p = await (await conn.execute("SELECT * FROM promo_codes WHERE UPPER(code) = ? AND active = 1", (clean,))).fetchone()
            if not p:
                return False, "Код не найден или отключён."
            if int(p["max_uses"] or 0) > 0 and int(p["used_count"] or 0) >= int(p["max_uses"]):
                return False, "Лимит активаций исчерпан."
            if await (await conn.execute("SELECT 1 FROM promo_uses WHERE code = ? AND user_id = ?", (p["code"], uid))).fetchone():
                return False, "Вы уже активировали этот код."
            kind, val, extra = str(p["rew_kind"]), int(p["rew_val"]), str(p["extra"] or "")
            await conn.execute("INSERT INTO promo_uses (code, user_id) VALUES (?, ?)", (p["code"], uid))
            await conn.execute("UPDATE promo_codes SET used_count = used_count + 1 WHERE code = ?", (p["code"],))
            lbl = ""
            if kind == "tokens":
                await conn.execute("UPDATE users SET tokens = tokens + ? WHERE user_id = ?", (val, uid))
                lbl = f"+{val:,} Tokens"
            elif kind == "souls":
                await conn.execute("UPDATE users SET souls = souls + ? WHERE user_id = ?", (val, uid))
                lbl = f"+{val:,} Souls"
            elif kind == "combo":
                await conn.execute("UPDATE users SET tokens = tokens + ? WHERE user_id = ?", (val, uid))
                lbl = f"+{val:,} Tokens"
                if extra.startswith("souls:"):
                    sv = int(extra.split(":", 1)[1])
                    await conn.execute("UPDATE users SET souls = souls + ? WHERE user_id = ?", (sv, uid))
                    lbl += f", +{sv} Souls"
            elif kind == "title":
                ur = await (await conn.execute("SELECT titles_json FROM users WHERE user_id = ?", (uid,))).fetchone()
                titles = [str(x) for x in _jlist(ur["titles_json"] if ur else "[]")]
                t_val = extra or "[OG]"
                if t_val not in titles:
                    titles.append(t_val)
                await conn.execute("UPDATE users SET titles_json = ?, active_title = ? WHERE user_id = ?", (json.dumps(titles), t_val, uid))
                lbl = f"титул {t_val}"
            await conn.commit()
            return True, f"Код {p['code']} активирован: {lbl}"

    async def create_promo(self, code: str, kind: str, val: int, extra: str = "", max_uses: int = 0) -> None:
        async with self.connect() as conn:
            await conn.execute(
                "INSERT OR REPLACE INTO promo_codes (code, rew_kind, rew_val, extra, max_uses, used_count, active) "
                "VALUES (?, ?, ?, ?, ?, 0, 1)",
                (code.strip().upper(), kind, int(val), str(extra), int(max_uses)),
            )
            await conn.commit()

    async def toggle_promo(self, code: str) -> None:
        async with self.connect() as conn:
            await conn.execute("UPDATE promo_codes SET active = CASE WHEN active = 1 THEN 0 ELSE 1 END WHERE code = ?", (code,))
            await conn.commit()

    async def delete_promo(self, code: str) -> None:
        async with self.connect() as conn:
            await conn.execute("DELETE FROM promo_codes WHERE code = ?", (code,))
            await conn.commit()

    async def list_promos(self) -> List[Dict[str, Any]]:
        async with self.connect() as conn:
            conn.row_factory = aiosqlite.Row
            return [dict(r) for r in await (await conn.execute("SELECT * FROM promo_codes ORDER BY code ASC")).fetchall()]

    async def get_top_users(self, mode: str = "wins", limit: int = 10) -> List[Dict[str, Any]]:
        ckey = (str(mode), int(limit))
        now_m = time.monotonic()
        cached = self._top_cache.get(ckey)
        if cached and (now_m - cached[0]) < 15.0:
            return cached[1]
        col_map = {"wins": "wins", "endless1": "endless1_best", "endless2": "endless2_best", "tokens": "tokens", "souls": "souls"}
        col = col_map.get(mode, "wins")
        async with self.connect() as conn:
            conn.row_factory = aiosqlite.Row
            rows = await (await conn.execute(
                f"SELECT user_id, full_name, gamepasses_json, active_title, {col} AS val "
                f"FROM users WHERE is_banned = 0 ORDER BY {col} DESC, wins DESC LIMIT ?",
                (limit,),
            )).fetchall()
            res = [dict(r) for r in rows]
        self._top_cache[ckey] = (now_m, res)
        return res

    async def list_update_logs(self) -> List[Dict[str, Any]]:
        async with self.connect() as conn:
            conn.row_factory = aiosqlite.Row
            return [dict(r) for r in await (await conn.execute("SELECT * FROM update_logs ORDER BY id DESC")).fetchall()]

    async def get_update_log(self, log_id: int) -> Optional[Dict[str, Any]]:
        async with self.connect() as conn:
            conn.row_factory = aiosqlite.Row
            r = await (await conn.execute("SELECT * FROM update_logs WHERE id = ?", (log_id,))).fetchone()
            return dict(r) if r else None

    async def add_update_log(self, version: str, title: str, body: str) -> None:
        async with self.connect() as conn:
            await conn.execute(
                "INSERT OR REPLACE INTO update_logs (version, title, body, created_at) VALUES (?, ?, ?, ?)",
                (version.strip()[:24], title.strip()[:80], body.strip()[:2000], int(time.time())),
            )
            await conn.commit()

    async def log_player(self, uid: int, event_type: str, details: str) -> None:
        async with self.connect() as conn:
            await conn.execute(
                "INSERT INTO player_logs (user_id, event_type, details, created_at) VALUES (?, ?, ?, ?)",
                (int(uid), str(event_type)[:24], str(details)[:220], int(time.time())),
            )
            if random.random() < 0.05:
                await conn.execute("DELETE FROM player_logs WHERE id NOT IN (SELECT id FROM player_logs ORDER BY id DESC LIMIT 3000)")
            await conn.commit()

    async def get_player_logs(self, uid: Optional[int] = None, event_type: Optional[str] = None, limit: int = 16) -> List[Dict[str, Any]]:
        conds, args = [], []
        if uid is not None:
            conds.append("l.user_id = ?"); args.append(int(uid))
        if event_type:
            conds.append("l.event_type = ?"); args.append(str(event_type))
        where_s = ("WHERE " + " AND ".join(conds)) if conds else ""
        args.append(max(1, min(50, int(limit))))
        async with self.connect() as conn:
            conn.row_factory = aiosqlite.Row
            rows = await (await conn.execute(
                f"SELECT l.*, u.full_name FROM player_logs l LEFT JOIN users u ON l.user_id = u.user_id "
                f"{where_s} ORDER BY l.id DESC LIMIT ?",
                args,
            )).fetchall()
            return [dict(r) for r in rows]

    async def log_admin(self, admin_id: int, action: str) -> None:
        async with self.connect() as conn:
            await conn.execute(
                "INSERT INTO admin_logs (admin_id, action, created_at) VALUES (?, ?, ?)",
                (int(admin_id), str(action)[:240], int(time.time())),
            )
            await conn.execute("DELETE FROM admin_logs WHERE id NOT IN (SELECT id FROM admin_logs ORDER BY id DESC LIMIT 100)")
            await conn.commit()

    async def get_admin_logs(self, limit: int = 15) -> List[Dict[str, Any]]:
        async with self.connect() as conn:
            conn.row_factory = aiosqlite.Row
            return [dict(r) for r in await (await conn.execute("SELECT * FROM admin_logs ORDER BY id DESC LIMIT ?", (limit,))).fetchall()]

    async def get_all_active_uids(self) -> List[int]:
        async with self.connect() as conn:
            rows = await (await conn.execute("SELECT user_id FROM users WHERE is_banned = 0")).fetchall()
            return [int(r[0]) for r in rows]

    async def get_global_stats(self) -> Dict[str, int]:
        async with self.connect() as conn:
            u_cnt = (await (await conn.execute("SELECT COUNT(*) FROM users")).fetchone())[0]
            un_cnt = (await (await conn.execute("SELECT COUNT(*) FROM user_units")).fetchone())[0]
            nm_cnt = (await (await conn.execute(
                "SELECT COUNT(*) FROM user_units WHERE unit_id IN ('marionettes_puppeteer', 'blighted_endo_freddy', 'shadow_bonnie')"
            )).fetchone())[0]
            c_cnt = (await (await conn.execute("SELECT COUNT(*) FROM clans")).fetchone())[0]
            ph_cnt = (await (await conn.execute("SELECT COUNT(*) FROM item_photos")).fetchone())[0]
        return {
            "users": int(u_cnt or 0),
            "units": int(un_cnt or 0),
            "nightmares": int(nm_cnt or 0),
            "clans": int(c_cnt or 0),
            "photos": int(ph_cnt or 0),
        }


db = Database(config.DB_PATH)
