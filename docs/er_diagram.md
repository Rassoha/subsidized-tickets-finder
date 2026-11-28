# Схема БД (ER-диаграмма)

PostgreSQL 16. Миграции — Alembic, DDL-эталон: [`migrations/001_initial.sql`](../migrations/001_initial.sql).

```mermaid
erDiagram
    AIRLINES ||--o{ ROUTES : "предлагает"
    PROGRAMS ||--o{ ROUTES : "финансирует"
    PROGRAMS ||--o{ SUBSCRIPTIONS : "фильтрует"
    USERS ||--o{ SUBSCRIPTIONS : "создаёт"
    SUBSCRIPTIONS ||--o{ NOTIFICATIONS_LOG : "получает"
    ROUTES ||--o{ NOTIFICATIONS_LOG : "совпал с"

    AIRLINES {
        varchar id PK "стабильный id, напр. nordwind"
        varchar name "отображаемое имя"
        char iata "2 символа"
        char icao "3 символа"
        text subsidies_page_url "страница субсидированных рейсов"
        text booking_url_pattern "шаблон ссылки на бронирование"
        boolean is_active "парсить ли сейчас"
        timestamptz created_at
        timestamptz updated_at
    }

    PROGRAMS {
        varchar code PK "far_east, kaliningrad, ..."
        varchar title "человекочитаемое название"
        text description "условия программы"
        jsonb eligible_categories "список категорий льгот"
    }

    ROUTES {
        serial id PK
        varchar airline_id FK
        varchar program_code FK
        char origin_iata "3 символа"
        varchar origin_name
        char destination_iata "3 символа"
        varchar destination_name
        integer max_price_rub "верхняя граница цены; NULL — цена не опубликована (S7)"
        boolean transfer "есть ли пересадки"
        jsonb transfer_via "города пересадок"
        jsonb season_periods "периоды действия"
        jsonb eligibility "категории льгот"
        text source_url
        timestamptz first_seen_at "когда маршрут впервые замечен"
        timestamptz last_seen_at "когда последний раз подтверждён парсером"
        boolean is_active "есть в текущем снимке"
    }

    USERS {
        serial id PK
        bigint telegram_id UK "уникальный Telegram ID"
        varchar username "nullable"
        varchar first_name "nullable"
        varchar language_code "по умолчанию ru"
        boolean is_blocked "заблокировал ли бота"
        timestamptz created_at
    }

    SUBSCRIPTIONS {
        serial id PK
        integer user_id FK
        char origin_iata
        char destination_iata
        varchar program_code FK "nullable — любая программа"
        integer max_price_rub "nullable — без порога"
        boolean is_active
        timestamptz created_at
        timestamptz deactivated_at
    }

    NOTIFICATIONS_LOG {
        serial id PK
        integer subscription_id FK
        integer route_id FK
        varchar dedup_key UK "подавление повторов"
        varchar status "sent, failed, dedup_skipped"
        text error_detail "nullable"
        timestamptz sent_at
    }
```

## Ключевые решения

1. **Естественный ключ маршрута.** Уникальность: `(airline_id, program_code,
   origin_iata, destination_iata)`. Повторный парсинг обновляет цену и
   `last_seen_at`, а не создаёт дубликат. Смена цены фиксируется в
   `notifications_log` через `dedup_key` вида
   `<route_id>:<max_price_rub>:<year_month>` — один маршрут с одной ценой
   уведомляет подписчика не чаще раза в месяц, а новая цена порождает новое
   уведомление.
2. **JSONB для изменчивых структур.** `season_periods`, `eligibility`,
   `transfer_via` — списки переменной длины, приходят из HTML. JSONB
   позволяет хранить их без 3 дополнительных таблиц и легко эволюционировать
   вместе с доменными моделями Pydantic.
3. **Мягкое удаление маршрутов.** Исчезнувший из снимка маршрут не удаляется,
   а помечается `is_active = false` — история сохраняется, подписчики
   уведомляются об исчезновении.
4. **Индексы под основные запросы** (см. DDL):
   - `routes(origin_iata, destination_iata, is_active)` — поиск `/search`;
   - `routes(airline_id, program_code)` — дифф по авиакомпании;
   - `subscriptions(user_id, is_active)` — список подписок пользователя;
   - `subscriptions(origin_iata, destination_iata, is_active)` — матчинг
     новых маршрутов с подписками;
   - `notifications_log(dedup_key)` UNIQUE — атомарная дедупликация
     (`INSERT ... ON CONFLICT DO NOTHING`).
5. **Telegram ID как `bigint`.** Идентификаторы Telegram не помещаются в
   `int32` и требуют 64 бит.
