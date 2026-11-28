"""Repository for reference data: subsidy programs and airline directory.

Programs are a small static catalog derived from the ``Program`` enum; the
parse cycle seeds it (``ensure_programs``) before inserting routes, so the
``routes.program_code`` foreign key always resolves.
"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.db import AirlineModel, ProgramModel
from app.models.domain import AirlineInfo, Program

#: Static program catalog: code → (title, description, eligible categories).
PROGRAM_CATALOG: dict[str, tuple[str, str, list[str]]] = {
    Program.FAR_EAST.value: (
        "Субсидируемые перевозки с Дальнего Востока",
        "Федеральная субсидия на перелёты между Дальним Востоком и европейской "
        "частью России для молодёжи, пенсионеров, инвалидов и многодетных семей.",
        [
            "youth_under_23",
            "female_55_plus",
            "male_60_plus",
            "disabled_group_1",
            "disabled_children",
            "disabled_from_childhood_2_3",
            "large_family",
            "military_cadet",
        ],
    ),
    Program.FAR_EAST_DFO_RESIDENTS.value: (
        "Перевозки жителей ДФО",
        "Субсидированные перелёты для жителей Дальневосточного федерального округа.",
        ["dfo_residents", "svo_veterans_dfo"],
    ),
    Program.KALININGRAD.value: (
        "Перевозки жителей Калининградской области",
        "Субсидированные перелёты из Калининграда для жителей и студентов "
        "региона.",
        ["kaliningrad_residents", "kaliningrad_students"],
    ),
    Program.SIMFEROPOL.value: (
        "Перевозки в Симферополь",
        "Субсидированные перелёты в Крым для граждан РФ.",
        ["all_rf_citizens"],
    ),
    Program.REGIONAL.value: (
        "Региональная программа",
        "Субсидированные перевозки по региональным маршрутам, открытые всем "
        "гражданам РФ.",
        ["all_rf_citizens"],
    ),
    Program.DFO_SOCIAL.value: (
        "Социальные перевозки ДФО",
        "Дополнительные социальные маршруты для жителей ДФО.",
        ["dfo_residents"],
    ),
    Program.ARCTIC.value: (
        "Перевозки в Арктическую зону",
        "Субсидированные перелёты в города Арктической зоны РФ.",
        ["arctic_residents", "all_rf_citizens"],
    ),
    Program.NORTH_CAUCASUS.value: (
        "Перевозки на Северный Кавказ",
        "Субсидированные перелёты в города Северо-Кавказского федерального "
        "округа.",
        ["all_rf_citizens"],
    ),
    Program.OCEAN_CAMP.value: (
        "Перевозки во ВДЦ «Океан»",
        "Субсидированные перевозки детей во Всероссийский детский центр "
        "«Океан» (Владивосток).",
        ["ocean_camp_voucher"],
    ),
}


class ReferenceRepository:
    """Upsert-style access to the small reference catalogs."""

    async def ensure_programs(self, session: AsyncSession) -> None:
        """Insert any program codes from the catalog missing in the DB."""
        existing = set(
            await session.scalars(select(ProgramModel.code))
        )
        for code, (title, description, categories) in PROGRAM_CATALOG.items():
            if code not in existing:
                session.add(
                    ProgramModel(
                        code=code,
                        title=title,
                        description=description,
                        eligible_categories=categories,
                    )
                )
        await session.flush()

    async def ensure_airline(
        self, session: AsyncSession, info: AirlineInfo
    ) -> AirlineModel:
        """Insert or refresh one airline's directory row."""
        model = await session.get(AirlineModel, info.id)
        if model is None:
            model = AirlineModel(
                id=info.id,
                name=info.name,
                iata=info.iata,
                icao=info.icao,
                subsidies_page_url=str(info.subsidies_page_url),
                booking_url_pattern=info.booking_url_pattern,
            )
            session.add(model)
        else:
            model.name = info.name
            model.iata = info.iata
            model.icao = info.icao
            model.subsidies_page_url = str(info.subsidies_page_url)
            model.booking_url_pattern = info.booking_url_pattern
        await session.flush()
        return model

    async def get_airline(
        self, session: AsyncSession, airline_id: str
    ) -> AirlineModel | None:
        return await session.get(AirlineModel, airline_id)
