"""Pure text-formatting helpers for bot messages (unit-tested directly)."""
from __future__ import annotations

import re
from collections import OrderedDict
from dataclasses import dataclass
from datetime import date, datetime

from app.models.db import SubscriptionModel
from app.models.domain import SeasonPeriod, SubsidizedRoute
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


@dataclass(frozen=True, slots=True)
class TicketEntry:
    """One concrete subsidized ticket: a direction × program × price bound
    to a single sale date range. A route with N season periods yields N
    tickets; routes without declared periods yield one «dates unknown»
    ticket (S7, Yakutia publish directions only)."""

    origin: str
    dest: str
    program_code: str
    price: int | None
    period: SeasonPeriod | None
    airlines: tuple[str, ...]
    transfer_via: tuple[str, ...]

    @property
    def period_text(self) -> str:
        if self.period is None:
            return "📅 даты не объявлены перевозчиком"
        today = date.today()
        mark = " ✅ идёт сейчас" if self.period.contains(today) else ""
        return f"📅 {self.period.start:%d.%m}–{self.period.end:%d.%m}{mark}"

    @property
    def price_text(self) -> str:
        return f"до {_fmt_price(self.price)} ₽" if self.price else "цена не опубликована"

    @property
    def airlines_text(self) -> str:
        return ", ".join(AIRLINE_NAMES.get(a, a) for a in self.airlines)


def _expand_tickets(routes: list[SubsidizedRoute]) -> list[TicketEntry]:
    """Expand routes into concrete ticket entries, merging airlines that
    offer the identical ticket (the fare cap is set by the program, so the
    same ticket legitimately appears under several airlines)."""
    merged: OrderedDict[tuple, dict] = OrderedDict()
    for route in routes:
        periods: list[SeasonPeriod | None] = list(route.season_periods) or [None]
        for period in periods:
            period_key = None if period is None else (period.start, period.end)
            key = (
                route.origin_name,
                route.destination_name,
                route.program.value,
                route.max_price_rub,
                period_key,
            )
            entry = merged.setdefault(
                key,
                {
                    "origin": route.origin_name,
                    "dest": route.destination_name,
                    "program_code": route.program.value,
                    "price": route.max_price_rub,
                    "period": period,
                    "airlines": [],
                    "transfer_via": set(),
                },
            )
            if route.airline_id not in entry["airlines"]:
                entry["airlines"].append(route.airline_id)
            entry["transfer_via"].update(route.transfer_via)

    return [
        TicketEntry(
            origin=entry["origin"],
            dest=entry["dest"],
            program_code=entry["program_code"],
            price=entry["price"],
            period=entry["period"],
            airlines=tuple(entry["airlines"]),
            transfer_via=tuple(sorted(entry["transfer_via"])),
        )
        for entry in merged.values()
    ]


def _render_ticket(entry: TicketEntry) -> str:
    transfer_note = (
        f" (трансфер: {', '.join(entry.transfer_via)})" if entry.transfer_via else ""
    )
    program = PROGRAM_CATALOG.get(entry.program_code, ("?",))[0]
    return (
        f"🎟 {entry.origin} → {entry.dest} — {entry.price_text}{transfer_note}\n"
        f"   {entry.period_text} · ✈️ {entry.airlines_text} · 🏛 {program}"
    )


def format_routes(routes: list[SubsidizedRoute], header: str) -> str:
    """Ticket list for /search: one concrete ticket per direction × period."""
    if not routes:
        return f"{header}\n\nНичего не найдено. Попробуйте другой город."

    tickets = _expand_tickets(routes)
    shown = tickets[:15]
    lines = [header, ""]
    lines.extend(_render_ticket(entry) for entry in shown)
    remaining = len(tickets) - len(shown)
    if remaining > 0:
        lines.append(f"\n… и ещё {remaining} билетов. Уточните запрос.")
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
    """The «born now» feed for /fresh: newest parser finds with timestamps.

    One ticket per sale period — each date range is its own product.
    """
    if not items:
        return (
            f"{header}\n\nПока пусто. Запустите цикл парсинга — и новые "
            "маршруты появятся здесь."
        )
    lines = [header, ""]
    shown = 0
    for route, seen in items:
        price = (
            f"до {_fmt_price(route.max_price_rub)} ₽"
            if route.max_price_rub
            else "цена не опубликована"
        )
        program = PROGRAM_CATALOG.get(route.program.value, ("?",))[0]
        airline = AIRLINE_NAMES.get(route.airline_id, route.airline_id)
        seen_str = seen.strftime("%H:%M %d.%m") if seen else "?"
        # One ticket per sale period — each range is its own product.
        periods: list[SeasonPeriod | None] = list(route.season_periods) or [None]
        for period in periods:
            if period is None:
                period_text = "📅 даты не объявлены перевозчиком"
            else:
                mark = (
                    " ✅ идёт сейчас"
                    if period.contains(date.today())
                    else ""
                )
                period_text = f"📅 {period.start:%d.%m}–{period.end:%d.%m}{mark}"
            lines.append(
                f"🎟 {route.origin_name} → {route.destination_name} — {price}\n"
                f"   {period_text} · ✈️ {airline} · 🏛 {program}\n"
                f"   👀 замечен {seen_str}"
            )
            shown += 1
            if shown >= 15:
                break
        if shown >= 15:
            break
    return "\n".join(lines)


def format_price_calendar(
    entries: list,
    origin_iata: str,
    destination_iata: str,
    days: int,
) -> str:
    """Concrete tickets on concrete dates — the Nemo price calendar.

    Shows every on-sale date with its minimum fare, marks the cheapest one,
    and summarizes dates where nothing is on sale yet.
    """
    if not entries:
        return (
            "Не удалось получить цены — авиакомпания не отдала календарь. "
            "Попробуйте позже."
        )
    on_sale = [e for e in entries if e.price_rub is not None]
    lines = [
        f"🎟 Билеты {origin_iata} → {destination_iata} на {days} дней:",
        "",
    ]
    if not on_sale:
        lines.append("На ближайшие даты билетов в продаже нет — окно продаж "
                     "ещё не открыто.")
        return "\n".join(lines)

    cheapest = min(on_sale, key=lambda e: e.price_rub)
    for entry in on_sale[:15]:
        price = f"{_fmt_price(entry.price_rub)} ₽"
        mark = " 🏆 самый дешёвый" if entry is cheapest else ""
        lines.append(f"🟢 {entry.depart_date:%d.%m} — {price}{mark}")
    no_sale = len(entries) - len(on_sale)
    if no_sale:
        lines.append(f"⚪️ Ещё {no_sale} дат без билетов в продаже.")

    tail = (
        f"\n💡 Билетов в продаже: {len(on_sale)}. Самая дешёвая цена — "
        f"{_fmt_price(cheapest.price_rub)} ₽ на {cheapest.depart_date:%d.%m}. "
        f"Цены минимальные за 1 взрослого, фактический тариф виден при "
        f"бронировании."
    )
    lines.append(tail)
    return "\n".join(lines)


def _plural_dates(n: int) -> str:
    """«1 дата», «2 даты», «5 дат» — for user-facing summaries."""
    if n % 10 == 1 and n % 100 != 11:
        return "дата"
    if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14):
        return "даты"
    return "дат"


def format_multi_calendar(
    results: list[tuple],
    origin_iata: str,
    destination_iata: str,
    days: int,
) -> str:
    """Multi-airline ticket calendar: one section per booking engine.

    ``results`` = (airline_name, entries | None, subsidy_programs);
    ``entries is None`` means the engine failed or is not integrated —
    rendered as a note, not an exception. ``subsidy_programs`` lists the
    government subsidy programs tracked for this direction (from the
    parsed routes DB) — shown with every ticket section.
    """
    lines = [f"🎟 Билеты {origin_iata} → {destination_iata} на {days} дней:", ""]
    all_on_sale = []

    for airline_name, entries, programs in results:
        lines.append(f"✈️ {airline_name}")
        if programs:
            lines.append(f"   🏛 Вид субсидии: {', '.join(programs)}")
        else:
            lines.append("   🏛 вид субсидии не заявлен в отслеживаемых маршрутах")
        if entries is None:
            lines.append("   ⚠️ движок недоступен — попробуйте позже")
            lines.append("")
            continue
        on_sale = [e for e in entries if getattr(e, "on_sale", True)]
        priced = [e for e in on_sale if e.price_rub is not None]
        if not on_sale:
            lines.append("   ⚪️ билетов в продаже нет (маршрут не у этой "
                         "авиакомпании или окно продаж не открыто)")
            lines.append("")
            continue
        all_on_sale.extend((airline_name, e) for e in priced)
        if priced:
            cheapest = min(priced, key=lambda e: e.price_rub)
            for entry in priced[:8]:
                price = f"{_fmt_price(entry.price_rub)} ₽"
                mark = " 🏆" if entry is cheapest else ""
                lines.append(f"   🟢 {entry.depart_date:%d.%m} — {price}{mark}")
        # Dates on sale without a published fare (Уральские): the engine
        # confirms sales but the fare appears only in the booking flow.
        no_fare = [e for e in on_sale if e.price_rub is None]
        if no_fare:
            shown = ", ".join(f"{e.depart_date:%d.%m}" for e in no_fare[:10])
            lines.append(
                f"   🟡 {len(no_fare)} {_plural_dates(len(no_fare))} в продаже "
                f"без опубликованной цены: {shown} — цена видна при бронировании"
            )
        no_sale = len(entries) - len(on_sale)
        if no_sale:
            lines.append(f"   ⚪️ ещё {no_sale} {_plural_dates(no_sale)} без продаж")
        lines.append("")

    if all_on_sale:
        best_airline, best = min(all_on_sale, key=lambda pair: pair[1].price_rub)
        lines.append(
            f"🏆 Самая дешёвая цена на весь маршрут — {_fmt_price(best.price_rub)} ₽ "
            f"на {best.depart_date:%d.%m} у {best_airline}."
        )
        lines.append(
            "💡 Цены минимальные за 1 взрослого; фактический тариф виден при "
            "бронировании на сайте авиакомпании."
        )
    else:
        lines.append(
            "ℹ️ Ни один подключённый движок (Nordwind, «Якутия», Уральские "
            "авиалинии) не отдал билетов в продажу на эти даты. Направления "
            "S7 и Аэрофлота пока без подключённых календарей."
        )
    return "\n".join(lines)
