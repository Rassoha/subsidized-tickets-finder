# Contributing

## Как добавить нового парсера авиакомпании

Система спроектирована так, что новый парсер подключается **только** тремя
файлами — сервисы, воркеры и бот подхватят его автоматически.

### 1. Создайте модуль парсера

Выберите транспорт:

- **обычный сайт** (HTML отдаётся напрямую) — наследуйте `AirlineParser`
  и используйте `HttpClient` (retry + rate-limit уже встроены):

  ```python
  # app/parsers/RedWings.py
  from datetime import date
  from app.core.http import HttpClient
  from app.models.domain import AirlineInfo, SubsidizedRoute
  from app.parsers.base import AirlineParser, ParserError

  class RedWingsParser(AirlineParser):
      airline_id = "red_wings"
      parser_version = "0.1.0"

      def airline_info(self) -> AirlineInfo:
          return AirlineInfo(
              id=self.airline_id,
              name="Red Wings",
              iata="WZ",
              icao="RWZ",
              subsidies_page_url="https://flyredwings.com/ru/subsidy",
          )

      async def fetch_routes(self) -> list[SubsidizedRoute]:
          html = await self._http.get_text(self._source_url())
          return self._extract_routes(html, year=date.today().year)

      def _extract_routes(self, html: str, *, year: int) -> list[SubsidizedRoute]:
          ...
          if not routes:
              raise ParserError("Parsed 0 routes — page structure changed")
          return routes
  ```

- **защищённый сайт / SPA** — наследуйте `PlaywrightAirlineParser`
  (транспорт — headless Chromium; для SPA передавайте `wait_for_text=`:

  ```python
  class SomeParser(PlaywrightAirlineParser):
      airline_id = "some_air"
      async def fetch_routes(self):
          html = await self.client().get_html(URL, wait_for_text="субсид", settle_sec=3)
          return self._extract_routes(html)
  ```

Правила, которые экономят время при первом живом прогоне:

- **фикстура обязательна**: сохраните страницу в `tests/fixtures/<airline>_subsidies.html`
  (`curl -o …` или через `PlaywrightClient.get_html`) и добавьте unit-тесты
  на неё по образцу `tests/unit/test_s7_parser.py`. Page structure is a
  contract — the fixture locks it.
- карта городов: завишите `CITY_TO_IATA` в модуле парсера (см. соседние
  парсеры) — бот объединит её в общий поиск городов автоматически.
- не публикуемая цена → `max_price_rub=None` (модель и БД это поддерживают).

### 2. Зарегистрируйте парсер

```python
# app/parsers/registry.py
from app.parsers.red_wings import RedWingsParser

_PARSER_REGISTRY = {
    ...,
    RedWingsParser.airline_id: RedWingsParser,
}
```

и добавьте класс в `app/parsers/__init__.py`.

### 3. Обновите тесты и справочники

- unit-тесты на фикстуру в `tests/unit/test_<airline>_parser.py`;
- при желании — live-тест в `tests/integration/test_live_parsers.py`
  (метка `network` уже стоит на модуле);
- если программа субсидирования новая — добавьте её в `Program` (домен),
  каталог `PROGRAM_CATALOG` в `app/repositories/reference_repo.py` и
  (`опционально`) маппинг категорий. Миграция БД не требуется: справочник
  программ досоздаётся при первом синке.

### 4. Проверьте

```bash
pytest tests/unit -q                       # фикстурные тесты
pytest tests/integration -m network -q     # живой прогон
docker compose up -d --build worker        # после деплоя задача подхватится
```

Воркер начнёт парсить новую авиакомпанию в ближайшем цикле beat'а —
`parse_all_airlines` берёт список авиакомпаний из реестра.

## Стиль кода

- `ruff check app tests` обязан быть чистым (конфиг в `pyproject.toml`);
- docstring для каждого класса/задачи: где страница, какая структура, что
  было проверено живьём (см. `app/parsers/aeroflot.py` — образец фиксации
  «verification status»);
- тесты: pytest-asyncio в режиме `auto`, async-фикстуры через
  `pytest_asyncio.fixture`, БД — in-memory SQLite из `tests/conftest.py`.

## Коммиты

История проекта — короткие сообщения в формате
`feat(scope): … / fix(scope): … / docs: … / build: …`.
