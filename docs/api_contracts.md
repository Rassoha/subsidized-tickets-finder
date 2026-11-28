# Контракты REST API

Версия: `v1`. База: `/api/v1`. Интерактивная документация — Swagger UI по
`/docs` (генерируется FastAPI автоматически из этого же кода:
`app/api/routes.py`).

## Сводка эндпоинтов

| Метод | Путь | Назначение | Код успеха | Ошибки |
|---|---|---|---|---|
| GET | `/health` | Живость сервиса | 200 | — |
| GET | `/api/v1/airlines` | Список авиакомпаний | 200 | — |
| GET | `/api/v1/programs` | Список субсидийных программ | 200 | — |
| GET | `/api/v1/routes` | Поиск маршрутов с фильтрами | 200 | 422 |
| GET | `/api/v1/routes/{route_id}` | Один маршрут | 200 | 404 |
| GET | `/api/v1/subscriptions` | Подписки пользователя | 200 | 404 |
| POST | `/api/v1/subscriptions` | Создать подписку | 201 | 409, 422 |
| DELETE | `/api/v1/subscriptions/{subscription_id}` | Деактивировать подписку | 204 | 404 |
| GET | `/api/v1/stats` | Статистика системы | 200 | — |

## Спецификация (OpenAPI 3.1, сокращённая)

```yaml
openapi: 3.1.0
info:
  title: Aviasubsidy Tracker API
  version: "1.0"
paths:
  /health:
    get:
      summary: Проверка живости
      responses:
        "200":
          description: OK
          content:
            application/json:
              schema:
                type: object
                properties:
                  status: { type: string, example: ok }
                  db: { type: boolean, example: true }
                  version: { type: string, example: 0.1.0 }
  /api/v1/airlines:
    get:
      summary: Список авиакомпаний
      responses:
        "200":
          description: OK
          content:
            application/json:
              schema:
                type: array
                items: { $ref: "#/components/schemas/Airline" }
  /api/v1/programs:
    get:
      summary: Список программ субсидирования
      responses:
        "200":
          description: OK
          content:
            application/json:
              schema:
                type: array
                items: { $ref: "#/components/schemas/Program" }
  /api/v1/routes:
    get:
      summary: Поиск субсидированных маршрутов
      parameters:
        - { name: origin, in: query, schema: { type: string, minLength: 3, maxLength: 3 }, description: "IATA города вылета" }
        - { name: destination, in: query, schema: { type: string, minLength: 3, maxLength: 3 }, description: "IATA города прибытия" }
        - { name: program, in: query, schema: { type: string }, description: "код программы" }
        - { name: airline, in: query, schema: { type: string }, description: "id авиакомпании" }
        - { name: max_price, in: query, schema: { type: integer, minimum: 1 }, description: "цена не выше" }
        - { name: active_only, in: query, schema: { type: boolean, default: true } }
        - { name: limit, in: query, schema: { type: integer, default: 50, maximum: 200 } }
        - { name: offset, in: query, schema: { type: integer, default: 0 } }
      responses:
        "200":
          description: OK
          content:
            application/json:
              schema:
                type: object
                properties:
                  total: { type: integer }
                  items:
                    type: array
                    items: { $ref: "#/components/schemas/Route" }
        "422": { description: Неверные параметры }
  /api/v1/routes/{route_id}:
    get:
      summary: Маршрут по id
      parameters:
        - { name: route_id, in: path, required: true, schema: { type: integer } }
      responses:
        "200":
          description: OK
          content:
            application/json:
              schema: { $ref: "#/components/schemas/Route" }
        "404": { description: Не найден }
  /api/v1/subscriptions:
    get:
      summary: Активные подписки пользователя
      parameters:
        - { name: telegram_id, in: query, required: true, schema: { type: integer } }
      responses:
        "200":
          description: OK
          content:
            application/json:
              schema:
                type: array
                items: { $ref: "#/components/schemas/Subscription" }
        "404": { description: Пользователь не найден }
    post:
      summary: Создать подписку
      requestBody:
        required: true
        content:
          application/json:
            schema: { $ref: "#/components/schemas/SubscriptionCreate" }
      responses:
        "201":
          description: Создана
          content:
            application/json:
              schema: { $ref: "#/components/schemas/Subscription" }
        "409": { description: Такая подписка уже существует }
        "422": { description: Ошибка валидации }
  /api/v1/subscriptions/{subscription_id}:
    delete:
      summary: Деактивировать подписку
      parameters:
        - { name: subscription_id, in: path, required: true, schema: { type: integer } }
      responses:
        "204": { description: Деактивирована }
        "404": { description: Не найдена }
  /api/v1/stats:
    get:
      summary: Статистика системы
      responses:
        "200":
          description: OK
          content:
            application/json:
              schema:
                type: object
                properties:
                  airlines: { type: integer }
                  active_routes: { type: integer }
                  programs: { type: integer }
                  users: { type: integer }
                  subscriptions: { type: integer }
                  notifications_sent: { type: integer }
                  last_parse_at: { type: string, format: date-time, nullable: true }
components:
  schemas:
    Airline:
      type: object
      properties:
        id: { type: string, example: nordwind }
        name: { type: string, example: "Nordwind Airlines" }
        iata: { type: string, example: N4 }
        icao: { type: string, example: NWS }
        subsidies_page_url: { type: string, format: uri }
    Program:
      type: object
      properties:
        code: { type: string, example: far_east }
        title: { type: string, example: "Дальневосточная субсидия" }
        description: { type: string }
        eligible_categories:
          type: array
          items: { type: string }
    Route:
      type: object
      properties:
        id: { type: integer }
        airline: { type: string, example: nordwind }
        program: { type: string, example: kaliningrad }
        origin_iata: { type: string, example: KGD }
        origin_name: { type: string, example: Калининград }
        destination_iata: { type: string, example: MOW }
        destination_name: { type: string, example: Москва }
        max_price_rub: { type: integer, example: 3800 }
        transfer: { type: boolean }
        season_periods:
          type: array
          items:
            type: object
            properties:
              start: { type: string, format: date }
              end: { type: string, format: date }
        eligibility:
          type: array
          items: { type: string }
        is_active: { type: boolean }
        first_seen_at: { type: string, format: date-time }
        last_seen_at: { type: string, format: date-time }
    Subscription:
      type: object
      properties:
        id: { type: integer }
        telegram_id: { type: integer, format: int64 }
        origin_iata: { type: string, example: LED }
        destination_iata: { type: string, example: KGD }
        program: { type: string, nullable: true }
        max_price_rub: { type: integer, nullable: true }
        is_active: { type: boolean }
        created_at: { type: string, format: date-time }
    SubscriptionCreate:
      type: object
      required: [telegram_id, origin_iata, destination_iata]
      properties:
        telegram_id: { type: integer, format: int64 }
        origin_iata: { type: string, minLength: 3, maxLength: 3 }
        destination_iata: { type: string, minLength: 3, maxLength: 3 }
        program: { type: string, nullable: true }
        max_price_rub: { type: integer, nullable: true }
```

## Соглашения

- Кодировка UTF-8, даты — ISO 8601 в UTC (`2026-11-28T18:00:00Z`).
- IATA-коды приводятся к верхнему регистру на входе.
- Ошибки возвращаются стандартным телом FastAPI:
  `{"detail": "<человекочитаемое описание>"}`.
- Пагинация — `limit`/`offset` + `total` в ответе выборок.
- Идемпотентность: повторный `POST /api/v1/subscriptions` с тем же телом
  возвращает `409 Conflict` (как и бот: дубликаты подписок не создаются).
