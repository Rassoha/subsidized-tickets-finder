"""Pure text-formatting helpers for bot messages (unit-tested directly)."""
from __future__ import annotations

import re
from collections import OrderedDict
from datetime import datetime

from app.models.db import SubscriptionModel
from app.models.domain import SubsidizedRoute
from app.repositories.reference_repo import PROGRAM_CATALOG
from app.services.notifications_service import NotificationsService

_fmt_price = NotificationsService._fmt_price

#: airline_id → display name (mirrors the parser registry's airline_info).
AIRLINE_NAMES: dict[str, str] = {
    "nordwind": "Nordwind",
    "yakutia": "«Якутия»",
    "ural_airlines": "Уральские авиалинии",
    "s7": "S7 Airlines",
    "aeroflot": "Аэрофлот",
}


def format_routes(routes: list[SubsidizedRoute], header: str) -> str:
    """Route list for /search results.

    Identical (direction, program, price) rows offered by several airlines
    are grouped into one line: the maximum subsidized fare is set by the
    government program, so participating airlines legitimately share the
    same price — the user does not need the same row repeated per airline.
    """
    if not routes:
        return f"{header}\n\nНичего не найдено. Попробуйте другой город."

    groups: OrderedDict[tuple, list[SubsidizedRoute]] = OrderedDict()
    for route in routes:
        key = (
            route.origin_name,
            route.destination_name,
            route.program.value,
            route.max_price_rub,
        )
        groups.setdefault(key, []).append(route)

    lines = [header, ""]
    shown = list(groups.items())[:12]
    for (origin, dest, program_code, price), group in shown:
        price_text = (
            f"до {_fmt_price(price)} ₽" if price else "цена не опубликована"
        )
        seasons = (
            "; ".join(
                f"{p.start:%d.%m}–{p.end:%d.%m}" for p in group[0].season_periods
            )
            or "круглый год"
        )
        program = PROGRAM_CATALOG.get(program_code, ("?",))[0]
        airlines = ", ".join(
            AIRLINE_NAMES.get(r.airline_id, r.airline_id)
            for r in group
        )
        transfers = sorted(
            {
                city
                for r in group
                for city in r.transfer_via
            }
        )
        transfer_note = f" (трансфер: {', '.join(transfers)})" if transfers else ""
        lines.append(
            f"• {origin} → {dest} — {price_text}{transfer_note}\n"
            f"  ✈️ {airlines}\n"
            f"  🏛 {program} · 🗓 {seasons}"
        )
    remaining = len(groups) - len(shown)
    if remaining > 0:
        lines.append(f"\n… и ещё {remaining} направлений. Уточните запрос.")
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


def parse_price_input(text: str | None) -> int | str | None:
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

def format_fresh(
    items: list[tuple[SubsidizedRoute, datetime | None]], header: str
) -> str:
    """The «born now» feed for /fresh: newest parser finds with timestamps."""
    if not items:
        return (
            f"{header}\n\nПока пусто. Запустите цикл парсинга — и новые "
            "маршруты появятся здесь."
        )
    lines = [header, ""]
    for route, seen in items[:15]:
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
        airline = AIRLINE_NAMES.get(route.airline_id, route.airline_id)
        seen_str = seen.strftime("%H:%M %d.%m") if seen else "?"
        lines.append(
            f"🆕 {route.origin_name} → {route.destination_name} — {price}\n"
            f"  ✈️ {airline} · {program}\n"
            f"  🗓 {seasons} · 👀 замечен {seen_str}"
        )
    if len(items) > 15:
        lines.append(f"\n… и ещё {len(items) - 15} свежих маршрутов.")
    return "\n".join(lines)
