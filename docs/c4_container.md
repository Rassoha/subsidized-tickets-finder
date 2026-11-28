# C4 Container diagram (уровень 2)

Внутренние компоненты системы и их взаимодействие.

```mermaid
C4Container
    title Aviasubsidy Tracker — контейнеры

    Person(user, "Пассажир-льготник", "Пользователь Telegram")
    System_Ext(tgapi, "Telegram Bot API", "Внешний API Telegram")
    System_Ext(airlines, "Сайты авиакомпаний", "Nordwind, Якутия, Уральские, S7, Аэрофлот")

    Container_Bot(bot, "Telegram Bot", "Python, aiogram 3.x", "Диалоги с пользователем: регистрация, FSM-подписка, поиск, список подписок")
    Container(api, "REST API", "Python, FastAPI + Uvicorn", "Программный доступ к данным: маршруты, авиакомпании, программы, подписки. OpenAPI/Swagger из коробки")
    Container(worker, "Parser Worker", "Python, Celery worker + beat", "Цикл каждые 30 мин: парсинг всех авиакомпаний, дифф, матчинг подписок, постановка уведомлений")
    ContainerDb(db, "PostgreSQL", "PostgreSQL 16", "Маршруты, подписки, пользователи, журнал уведомлений")
    ContainerDb(cache, "Redis", "Redis 7", "Брокер Celery, кеш частых запросов /search, дедупликация")

    Rel(user, bot, "Команды Telegram", "HTTPS")
    Rel(bot, tgapi, "sendMessage / FSM", "HTTPS")
    Rel(user, api, "Чтение данных (опционально)", "HTTPS/JSON")

    Rel(worker, airlines, "HTTP GET (httpx) / headless Chrome (Playwright)", "HTTPS")
    Rel(worker, db, "Чтение прошлого снимка, запись маршрутов", "asyncpg/TCP")
    Rel(worker, cache, "Очереди задач", "RESP/TCP")
    Rel(bot, db, "CRUD подписок, поиск маршрутов", "asyncpg/TCP")
    Rel(api, db, "Чтение маршрутов", "asyncpg/TCP")
    Rel(api, cache, "Кеш горячих выборок", "RESP/TCP")
```

## Ответственности контейнеров

### Telegram Bot (`app/bot`)
- Команда `/start` — регистрация пользователя по `telegram_id`.
- Команда `/subscribe` — машина состояний (FSM): город вылета → направление →
  порог цены → сохранение подписки.
- Команда `/subscriptions` — список активных подписок, удаление.
- Команда `/search` — поиск субсидированных маршрутов из города.
- Команда `/help` — справка по категориям льгот и программам.
- Уведомления отправляются той же сценой по событию от воркера.

### REST API (`app/api`)
- `GET /api/v1/routes?origin=KGD&destination=MOW` — выборка маршрутов.
- `GET /api/v1/airlines`, `GET /api/v1/programs` — справочники.
- `GET /health`, `GET /api/v1/stats` — мониторинг.
- Авторизация для записи не предусмотрена (только чтение); запись идёт
  через воркер и бота.

### Parser Worker (`app/workers`)
- Celery beat ставит задачу `parse_all_airlines` каждые 30 минут.
- Задача последовательно (rate-limit) парсит каждую авиакомпанию.
- Дифф предыдущего снимка: новые / изменившиеся / исчезнувшие маршруты.
- Матчинг новых маршрутов с активными подписками → задача `send_notifications`.
- Отправка уведомлений ботом идемпотентна: журнал `notifications_log`
  с уникальным ключом дедупликации.

### PostgreSQL (`app/models/db.py`, `migrations/`)
- 6 таблиц: `airlines`, `programs`, `routes`, `users`, `subscriptions`,
  `notifications_log` (см. [er_diagram.md](er_diagram.md)).
- Миграции — Alembic.

### Redis
- Брокер и result backend Celery (db 0 и db 1).
- Кеш выборок `/search` (TTL 10 мин) и счётчики статистики.

## Почему такой разрез

- **Бот и воркер разделены**: парсинг не блокирует ответы пользователю,
  а падение воркера не ломает интерфейс.
- **Celery** выбран из-за готовых beat-расписаний, ретраев задач и
  горизонтального масштабирования воркеров.
- **httpx + Playwright** в одном воркере: обычные страницы качаются быстро,
  защищённые Cloudflare — через headless Chrome (см. [nfr.md](nfr.md)).
