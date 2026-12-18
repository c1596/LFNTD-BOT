"""Точка входа Legacy Five Nights TD Bot (v1.0 — Season 1)."""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Awaitable, Callable, Dict

from aiogram import BaseMiddleware, Bot, Dispatcher, F
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.types import BotCommand, CallbackQuery, Message, PreCheckoutQuery, TelegramObject

import config
from database import db
from engine import touch_player
from handlers import admin, clans_ref_trade, inventory_ench, menu_battle, pass_gifts, summon_shop
from rich_ui import close_http_session

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("lfntd.bot")


class AccessAndActivityMiddleware(BaseMiddleware):
    async def __call__(
        self,
        handler: Callable[[TelegramObject, Dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: Dict[str, Any],
    ) -> Any:
        if isinstance(event, PreCheckoutQuery) or (isinstance(event, Message) and event.successful_payment):
            return await handler(event, data)

        tg_user = data.get("event_from_user") or getattr(event, "from_user", None)
        if tg_user and not tg_user.is_bot:
            uid = tg_user.id
            touch_player(uid)
            if not await db.is_admin(uid):
                u = await db.get_user(uid)
                if u and int(u.get("is_banned") or 0) == 1:
                    if isinstance(event, Message):
                        await event.answer("Ваш аккаунт заблокирован.")
                    elif isinstance(event, CallbackQuery):
                        await event.answer("Аккаунт заблокирован.", show_alert=True)
                    return None
                if db.cfg_int("maintenance") == 1:
                    if isinstance(event, Message):
                        await event.answer("Техработы. Попробуйте чуть позже.")
                    elif isinstance(event, CallbackQuery):
                        await event.answer("Техработы, попробуйте чуть позже.", show_alert=True)
                    return None
        return await handler(event, data)


async def main() -> None:
    if not config.BOT_TOKEN or "ВСТАВЬ_СЮДА" in config.BOT_TOKEN:
        raise RuntimeError("Не задан BOT_TOKEN! Проверьте .env или переменные хостинга.")

    await db.init()

    bot = Bot(token=config.BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    dp = Dispatcher()
    dp.update.outer_middleware(AccessAndActivityMiddleware())

    dp.include_router(menu_battle.router)
    dp.include_router(summon_shop.router)
    dp.include_router(inventory_ench.router)
    dp.include_router(pass_gifts.router)
    dp.include_router(clans_ref_trade.router)
    dp.include_router(admin.router)

    @dp.callback_query(F.data == "noop")
    async def cb_noop(cb: CallbackQuery) -> None:
        await cb.answer()

    await bot.set_my_commands([
        BotCommand(command="start",     description="Главное меню Legacy FNTD"),
        BotCommand(command="play",      description="Game 1-2 (12 карт), Endless 1-2, AFK"),
        BotCommand(command="summon",    description="Summon-баннер (ротация 1ч, Pity 500)"),
        BotCommand(command="inv",       description="Инвентарь юнитов и колода (5 слотов)"),
        BotCommand(command="presents",  description="11 Подарков и Remnants"),
        BotCommand(command="enchant",   description="Энчанты за Souls (до Shadow)"),
        BotCommand(command="pass",      description="Season 1 Pass (30 уровней)"),
        BotCommand(command="gifts",     description="12 Playtime Gifts"),
        BotCommand(command="clan",      description="Кланы и Crowns"),
        BotCommand(command="top",       description="Топ игроков и кланов"),
        BotCommand(command="shop",      description="Геймпассы и Exclusive Pack"),
        BotCommand(command="trade",     description="P2P обмен юнитами и Souls"),
        BotCommand(command="quests",    description="Дневные и недельные квесты"),
        BotCommand(command="daily",     description="Ежедневный вход (7 дней)"),
        BotCommand(command="ref",       description="Рефералы и Friends Boost"),
        BotCommand(command="index",     description="Индекс и Shadow Bonnie"),
        BotCommand(command="promo",     description="Ввести промокод"),
        BotCommand(command="updatelog", description="История обновлений"),
        BotCommand(command="profile",   description="Профиль и значки"),
    ])

    me = await bot.get_me()
    logger.info("🐻 Legacy FNTD Bot @%s (%s — %s) запущен! Rich UI: %s", me.username, config.BOT_VERSION, config.SEASON_NAME, config.USE_RICH_MESSAGES)

    try:
        await dp.start_polling(bot)
    finally:
        await db.close()
        await close_http_session()
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
