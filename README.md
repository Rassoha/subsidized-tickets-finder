# Aviasubsidy Tracker

Сервис отслеживания субсидированных авиаперевозок российских авиакомпаний:
собирает списки льготных маршрутов и цен с сайтов перевозчиков, хранит их в
PostgreSQL и уведомляет подписчиков Telegram о новых маршрутах и изменении цен.

## Участники

| Роль | Имя |
|---|---|
| Разработка, архитектура, тестирование | Дрибас Сергей Альбертович |

*(учебный проект — СПбПУ; состав команды фиксируется в отчёте по курсовику)*

## Проблема

Субсидированные билеты (Дальневосточная программа, Калининградская,
«Океан» и др.) публикуются авиакомпаниями на собственных сайтах, причём:

- **нет единого источника** — у каждой авиакомпании свой формат страницы,
  часть сайтов закрыта антибот-защитой (Cloudflare) и не отдаёт данные
  обычным HTTP-клиентом;
- **списки меняются** — новые маршруты, сезонные периоды, цены; следить
  вручную за 5+ сайтами непрактично;
- **уведомлений нет** — пассажир узнаёт о появлении льготного билета
  случайно.

Aviasubsidy Tracker решает это: раз в 30 минут парсит страницы пяти
авиакомпаний, различает новые/изменившиеся/исчезнувшие маршруты и отправляет
подписчикам персональные уведомления в Telegram.

## Требования

Функциональные:

- парсинг субсидированных маршрутов 5 авиакомпаний (Nordwind, «Якутия»,
  Уральские авиалинии, S7, Аэрофлот), в том числе через headless-браузер
  для защищённых сайтов;
- хранение маршрутов в PostgreSQL с дедупликацией по естественному ключу
  и мягким деактивированием исчезнувших маршрутов;
- Telegram-бот: регистрация, подписка на направление с фильтрами
  (программа, порог цены), список подписок, поиск маршрутов, справка;
- уведомления о новых маршрутах, изменении цены и исчезновении маршрута
  с дедупликацией (один маршрут — не чаще раза в месяц на подписку);
- REST API (только чтение) с OpenAPI-документацией;
- планировщик: автоматический цикл парсинга каждые 30 минут.

Нефункциональные требования и схема масштабирования ×10 — в
[docs/nfr.md](docs/nfr.md) и [docs/scaling.md](docs/scaling.md).

## Архитектура

### Контекст системы (C4, уровень 1)

```mermaid
C4Context
    title Aviasubsidy Tracker — контекст системы
    Person(passenger, "Пассажир-льготник", "Пользователь с правом на субсидированный билет")
    Person(admin, "Администратор", "Оператор: статистика через Swagger")
    System(aviasubsidy, "Aviasubsidy Tracker", "Сбор маршрутов, хранение, уведомления подписчиков")
    System_Ext(telegram, "Telegram Bot API", "Доставка уведомлений и приём команд")
    System_Ext(airlines, "Сайты авиакомпаний", "Nordwind, Якутия, Уральские, S7, Аэрофлот")
    Rel(passenger, aviasubsidy, "Команды /start /subscribe /search", "Telegram")
    Rel(aviasubsidy, passenger, "Уведомления", "Telegram push")
    Rel(admin, aviasubsidy, "REST-запросы", "HTTPS/JSON")
    Rel(aviasubsidy, telegram, "sendMessage, FSM", "HTTPS")
    Rel(aviasubsidy, airlines, "HTTP GET / headless Chrome", "HTTPS")
```

### Контейнеры (C4, уровень 2)

```mermaid
C4Container
    title Aviasubsidy Tracker — контейнеры
    Person(user, "Пассажир-льготник", "Пользователь Telegram")
    System_Ext(tgapi, "Telegram Bot API", "")
    System_Ext(airlines, "Сайты авиакомпаний", "")
    Container_Bot(bot, "Telegram Bot", "Python, aiogram 3.x", "Команды, FSM-подписка, поиск")
    Container(api, "REST API", "Python, FastAPI", "Чтение данных, Swagger UI")
    Container(worker, "Parser Worker", "Python, Celery + beat", "Цикл парсинга, дифф, уведомления")
    ContainerDb(db, "PostgreSQL", "PostgreSQL 16", "Маршруты, подписки, журнал")
    ContainerDb(cache, "Redis", "Redis 7", "Брокер Celery")
    Rel(user, bot, "Команды", "HTTPS")
    Rel(bot, tgapi, "sendMessage / FSM", "HTTPS")
    Rel(worker, airlines, "httpx / Playwright", "HTTPS")
    Rel(worker, db, "Чтение снимка, запись", "TCP")
    Rel(worker, cache, "Очереди задач", "TCP")
    Rel(bot, db, "CRUD подписок, поиск", "TCP")
    Rel(api, db, "Чтение маршрутов", "TCP")
```

Подробные диаграммы и объяснения: [docs/c4_context.md](docs/c4_context.md),
[docs/c4_container.md](docs/c4_container.md).

### Транспорты парсинга

| Авиакомпания | Транспорт | Почему |
|---|---|---|
| Nordwind, «Якутия» | `httpx` | обычные HTML-страницы |
| Уральские авиалинии | Playwright | Cloudflare 403 для plain-HTTP |
| S7 | Playwright + ожидание контента | SPA: данные грузятся XHR-ом |
| Аэрофлот | Playwright | JS-челлендж (HTTP 503 + пустой title) |

## Схема БД

Шесть таблиц; миграции — Alembic; эталонный DDL —
[migrations/001_initial.sql](migrations/001_initial.sql).

```mermaid
erDiagram
    AIRLINES ||--o{ ROUTES : "предлагает"
    PROGRAMS ||--o{ ROUTES : "финансирует"
    USERS ||--o{ SUBSCRIPTIONS : "создаёт"
    PROGRAMS ||--o{ SUBSCRIPTIONS : "фильтрует"
    SUBSCRIPTIONS ||--o{ NOTIFICATIONS_LOG : "получает"
    ROUTES ||--o{ NOTIFICATIONS_LOG : "совпал с"

    AIRLINES {
        varchar id PK
        varchar name
        char iata
        char icao
        text subsidies_page_url
    }
    PROGRAMS {
        varchar code PK
        varchar title
        text description
        jsonb eligible_categories
    }
    ROUTES {
        serial id PK
        varchar airline_id FK
        varchar program_code FK
        char origin_iata
        char destination_iata
        integer max_price_rub "NULL: цена не опубликована"
        jsonb season_periods
        jsonb eligibility
        boolean is_active
        timestamptz first_seen_at
        timestamptz last_seen_at
    }
    USERS {
        serial id PK
        bigint telegram_id UK
        varchar username
        boolean is_blocked
    }
    SUBSCRIPTIONS {
        serial id PK
        integer user_id FK
        char origin_iata
        char destination_iata
        varchar program_code FK "NULL: любая"
        integer max_price_rub "NULL: без порога"
        boolean is_active
    }
    NOTIFICATIONS_LOG {
        serial id PK
        integer subscription_id FK
        integer route_id FK
        varchar dedup_key UK
        varchar status
        timestamptz sent_at
    }
```

Ключевые решения (JSONB для изменчивых структур, естественный ключ маршрута,
мягкое удаление, дедупликация уведомлений) описаны в
[docs/er_diagram.md](docs/er_diagram.md).

## Технологии

- **Python 3.12**, FastAPI + Uvicorn, SQLAlchemy 2.0 (async) + Alembic,
  Celery 5 + Redis, aiogram 3.x, httpx + tenacity, Playwright (Chromium),
  selectolax, Pydantic v2 / pydantic-settings.
- **PostgreSQL 16**, **Redis 7**.
- Тесты: pytest + pytest-asyncio + respx; контейнеры — Docker Compose.

## Структура проекта

```
app/
  core/        конфигурация, HTTP-клиент с retry, Playwright-клиент, БД-движок
  models/      доменные модели (Pydantic) + ORM-модели (SQLAlchemy)
  parsers/     AirlineParser, PlaywrightAirlineParser, 5 парсеров, реестр
  repositories/ CRUD и upsert-логика над сессиями SQLAlchemy
  services/    бизнес-логика: синк снимков, подписки, уведомления
  api/         FastAPI: /health, /api/v1/{airlines,programs,routes,subscriptions,stats}
  workers/     Celery: очереди, beat-расписание, задачи parse/notify
  bot/         aiogram: команды, FSM-диалог подписки, клавиатуры, форматтеры
alembic/       миграции (001_initial)
migrations/    эталонный SQL DDL
tests/
  unit/        200 тестов: домен, парсеры (фикстуры), репозитории, сервисы, API, бот
  integration/ live-тесты парсеров (метка network) + E2E-пайплайн без брокера
  fixtures/    HTML-страницы авиакомпаний (в т.ч. снятые с живых сайтов)
docs/          C4, ER, API-контракты, НФТ, масштабирование
```

## Быстрый старт

```bash
cp .env.example .env
# отредактируйте .env: укажите TELEGRAM_BOT_TOKEN (получить у @BotFather)

docker compose up -d --build     # postgres, redis, миграции, api, worker, beat, bot
docker compose ps                # все сервисы healthy
```

- **Swagger UI**: http://localhost:8000/docs — интерактивная OpenAPI-документация.
- **Бот**: напишите вашему боту `/start` в Telegram.
- Миграции применяются автоматически сервисом `migrate` до старта api/bot.

### Локальный запуск без Docker и PostgreSQL

Полноценная работа возможна и без Docker: укажите в `.env`
`DATABASE_URL=sqlite+aiosqlite:///./aviasubsidy.db` (миграции применимы к
SQLite как есть), задайте токен бота — и используйте скрипт разового цикла
парсинга вместо Celery/beat:

```bash
py -3.12 -m venv .venv
.venv/Scripts/pip install -e ".[dev]" playwright   # Windows; на Linux: pip install ...
.venv/Scripts/playwright install chromium

alembic upgrade head                                # создаёт таблицы (SQLite или PostgreSQL)
.venv/Scripts/python scripts/parse_once.py          # парсинг всех 5 авиакомпаний → БД
python -m app.bot.main                              # Telegram-бот (long polling)

# REST API на :8000:
uvicorn app.api.main:app --reload
```

`scripts/parse_once.py` исполняет тот же пайплайн, что и Celery-воркер
(парсинг → синк БД → матчинг подписок → уведомления), и безопасен для
повторного запуска — повторные снимки не создают дубликатов. Для фоновой
работы по расписанию используется Celery (Docker) или планировщик ОС,
вызывающий `parse_once.py` раз в 30 минут.

### Локальный запуск с PostgreSQL

```bash
alembic upgrade head                                # нужен запущенный PostgreSQL
uvicorn app.api.main:app --reload                   # REST API на :8000
celery -A app.workers.celery_app.celery_app worker --pool=solo -Q parse.http,parse.browser,notify -l INFO   # Windows
celery -A app.workers.celery_app.celery_app beat -l INFO
```

### Разовый цикл парсинга

```bash
docker compose exec worker celery -A app.workers.celery_app.celery_app call \
    app.workers.tasks.parse_routes.parse_all_airlines
```

## Тестирование

```bash
pytest tests/unit -q                        # 200 быстрых тестов (без сети)
pytest tests/integration -q -m network      # живые сайты всех 5 авиакомпаний
pytest tests/integration/test_celery_pipeline.py -q   # E2E пайплайн без брокера
pytest --cov=app tests/unit                 # с измерением покрытия
```

- Unit-тесты парсеров работают на HTML-фикстурах, снятых с реальных страниц
  (`tests/fixtures/`), — структура страниц зафиксирована.
- Live-тесты помечены `network` и легко отфильтровываются: `-m "not network"`.
- E2E-пайплайн (парсинг → синк БД → матчинг подписок → доставка) исполняет
  тот же код, что и Celery-воркер, с фейковым парсером и отправителем.

## API (v1)

| Метод | Путь | Описание |
|---|---|---|
| GET | `/health` | живость + соединение с БД |
| GET | `/api/v1/airlines` | список авиакомпаний |
| GET | `/api/v1/programs` | список программ субсидирования |
| GET | `/api/v1/routes?origin=KGD&destination=MOW&max_price=5000` | поиск маршрутов |
| GET | `/api/v1/routes/{id}` | один маршрут |
| GET | `/api/v1/subscriptions?telegram_id=…` | подписки пользователя |
| POST | `/api/v1/subscriptions` | создать подписку (201/409/422) |
| DELETE | `/api/v1/subscriptions/{id}?telegram_id=…` | деактивировать |
| GET | `/api/v1/stats` | счётчики системы |

Полная спецификация: [docs/api_contracts.md](docs/api_contracts.md).

## Известные ограничения

- **S7 не публикует цены** на странице «Льготные тарифы» — маршруты
  хранятся с `max_price_rub = NULL`; цены видны только в процессе
  бронирования.
- **aeroflot.ru** блокирует некоторые сети по IP («Доступ ограничен»);
  парсер распознаёт блок-страницу, live-тест в этом случае пропускается.
- Категории льгот сопоставляются с текстами страниц эвристически; при
  изменении формулировок на сайте парсер требует обновления
  (см. [CONTRIBUTING.md](CONTRIBUTING.md)).

## Лицензия

MIT — см. [LICENSE](LICENSE).
