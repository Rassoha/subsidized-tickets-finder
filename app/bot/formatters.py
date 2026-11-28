"""Pure text-formatting helpers for bot messages (unit-tested directly)."""
from __future__ import annotations

import re

from app.models.db import SubscriptionModel
from app.models.domain import SubsidizedRoute
from app.repositories.reference_repo import PROGRAM_CATALOG
from app.services.notifications_service import NotificationsService

_fmt_price = NotificationsService._fmt_price


def format_routes(routes: list[tuple[SubsidizedRoute, int]], header: str) -> str:
    """Route list for /search results. ``routes`` = (domain route, db_id)."""
    if not routes:
        return f"{header}\n\nНичего не найдено. Попробуйте другой город."
    lines = [header, ""]
    for route, db_id in routes[:15]:
        price = (
            f"до {_fmt_price(route.max_price_rub)} ₽"
            if route.max_price_rub
            else "цена не опубликована"
        )
        seasons = (
            "; ".join(f"{p.start:%d.%m}–{p.end:%d.%m}" for p in route.season_periods)
            or "круглый год"
        )
        program = PROGRAM_CATALOG.get(route.program.value, ("?",))[0]
        lines.append(
            f"• [{db_id}] {route.origin_name} → {route.destination_name} "
            f"— {price}\n"
            f"  ✈️ {route.airline_id} · {program}\n"
            f"  🗓 {seasons}"
        )
    if len(routes) > 15:
        lines.append(f"\n… и ещё {len(routes) - 15} маршрутов. Уточните запрос.")
    return "\n".join(lines)


def format_subscriptions(subs: list[SubscriptionModel]) -> str:
    """Active subscription list for /subscriptions."""
    if not subs:
        return (
            "У вас нет активных подписок.\n\n"
            "Создать: /subscribe — бот спросит города и порог цены."
        )
    lines = ["📋 Ваши подписки:", ""]
    for sub in subs:
        price = (
            f", до {_fmt_price(sub.max_price_rub)} ₽" if sub.max_price_rub else ""
        )
        program = (
            PROGRAM_CATALOG.get(sub.program_code, ("?",))[0]
            if sub.program_code
            else "любая программа"
        )
        lines.append(
            f"• №{sub.id}: {sub.origin_iata} → {sub.destination_iata}{price}\n"
            f"  🏛 {program}"
        )
    lines.append("\nЧтобы удалить — нажмите кнопку под списком.")
    return "\n".join(lines)


def parse_price_input(text: str | None) -> int | None | str:
    """Parse the user's price input.

    Returns:
        ``int`` — parsed threshold;
        ``None`` — user chose to skip («пропустить», empty);
        ``"invalid"`` — malformed input the user should fix.
    """
    if text is None or not text.strip():
        return None
    cleaned = " ".join(text.strip().lower().replace("\u00a0", " ").split())
    if cleaned in {"пропустить", "skip", "-", "нет"}:
        return None
    # Only digits and spaces are acceptable; "-100" etc. is invalid.
    if re.search(r"[^\d\s]", cleaned):
        return "invalid"
    digits = cleaned.replace(" ", "")
    if not digits:
        return "invalid"
    value = int(digits)
    if value <= 0 or value > 10_000_000:
        return "invalid"
    return value
