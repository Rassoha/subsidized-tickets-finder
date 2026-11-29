"""Handler for /subscribe — FSM dialog creating a subscription.

Steps: origin city → destination city → program (inline keyboard) →
price threshold (or skip). The user types city names in Russian or IATA
codes; every step can be cancelled with the inline «Отмена» button.
"""
from __future__ import annotations

import logging

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message

from app.bot.cities import display_city, normalize_city_input
from app.bot.deps import get_session
from app.bot.formatters import parse_price_input
from app.bot.keyboards import CANCEL_CALLBACK, cancel_keyboard, program_keyboard
from app.services import SubscriptionError, SubscriptionsService

logger = logging.getLogger(__name__)
router = Router(name="subscribe")


class SubscribeStates(StatesGroup):
    origin = State()
    destination = State()
    program = State()
    price = State()


@router.message(Command("subscribe"))
async def cmd_subscribe(message: Message, state: FSMContext) -> None:
    await state.set_state(SubscribeStates.origin)
    await message.answer(
        "🗺 Шаг 1/4. Город <b>вылета</b>: отправьте название города "
        "(например, «Калининград») или IATA-код (KGD).",
        reply_markup=cancel_keyboard(),
    )


@router.callback_query(F.data == CANCEL_CALLBACK)
async def cancel_dialog(callback: CallbackQuery, state: FSMContext) -> None:
    logger.info("Subscribe dialog cancelled by telegram_id=%s", callback.from_user.id)
    await state.clear()
    await callback.message.edit_text("Диалог отменён. /subscribe — начать заново.")
    await callback.answer()


async def _ask_city_step(
    message: Message,
    state: FSMContext,
    *,
    saved_iata: str,
) -> None:
    await state.update_data(origin_iata=saved_iata)
    await state.set_state(SubscribeStates.destination)
    await message.answer(
        f"📍 Город вылета: <b>{display_city(saved_iata)}</b>.\n"
        "🗺 Шаг 2/4. Город <b>прибытия</b>: отправьте название или IATA-код.",
        reply_markup=cancel_keyboard(),
    )


@router.message(SubscribeStates.origin)
async def process_origin(message: Message, state: FSMContext) -> None:
    iata = normalize_city_input(message.text)
    if iata is None:
        await message.answer(
            "Не понял город. Отправьте название города из списка обслуживаемых "
            "или трёхбуквенный IATA-код (например, KGD)."
        )
        return
    await _ask_city_step(message, state, saved_iata=iata)


@router.message(SubscribeStates.destination)
async def process_destination(message: Message, state: FSMContext) -> None:
    iata = normalize_city_input(message.text)
    if iata is None:
        await message.answer(
            "Не понял город. Отправьте название города или IATA-код."
        )
        return
    data = await state.get_data()
    if iata == data.get("origin_iata"):
        await message.answer("Город прибытия должен отличаться от города вылета.")
        return
    await state.update_data(destination_iata=iata)
    await state.set_state(SubscribeStates.program)
    origin = display_city(data.get("origin_iata", ""))
    await message.answer(
        f"📍 Направление: <b>{origin} → {display_city(iata)}</b>.\n"
        "🏛 Шаг 3/4. Выберите программу субсидирования:",
        reply_markup=program_keyboard(),
    )


@router.callback_query(SubscribeStates.program, F.data.startswith("sub:prog:"))
async def process_program(callback: CallbackQuery, state: FSMContext) -> None:
    choice = callback.data.removeprefix("sub:prog:")
    logger.info(
        "Program chosen by telegram_id=%s: %s", callback.from_user.id, choice
    )
    program_code = None if choice == "any" else choice
    await state.update_data(program_code=program_code)
    await state.set_state(SubscribeStates.price)
    await callback.message.edit_text(
        "💰 Шаг 4/4. Максимальная цена билета в рублях (например, 5000) "
        "или «пропустить», если подходит любая цена."
    )
    await callback.answer()


@router.message(SubscribeStates.price)
async def process_price(message: Message, state: FSMContext) -> None:
    parsed = parse_price_input(message.text)
    if parsed == "invalid":
        await message.answer(
            "Не понял цену. Отправьте число в рублях (например, 5000) "
            "или слово «пропустить»."
        )
        return
    data = await state.get_data()
    async with get_session() as session:
        service = SubscriptionsService()
        try:
            sub = await service.create(
                session,
                telegram_id=message.from_user.id,  # type: ignore[union-attr]
                origin_iata=data["origin_iata"],
                destination_iata=data["destination_iata"],
                program_code=data.get("program_code"),
                max_price_rub=parsed,
            )
        except SubscriptionError as exc:
            await message.answer(f"⚠️ {exc}")
            await state.clear()
            return
    price_part = (
        f", цена до {parsed} ₽" if isinstance(parsed, int) else ", любая цена"
    )
    program_part = (
        display_city(data["origin_iata"])
        + " → "
        + display_city(data["destination_iata"])
    )
    await state.clear()
    await message.answer(
        f"✅ Подписка №{sub.id} создана: {program_part}{price_part}.\n"
        "Я сообщу, когда появятся новые маршруты или изменятся цены. "
        "/subscriptions — управление подписками."
    )
