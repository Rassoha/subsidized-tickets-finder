# C4 Context diagram (уровень 1)

Система в окружении: кто ею пользуется и с какими внешними системами она взаимодействует.

```mermaid
C4Context
    title Aviasubsidy Tracker — контекст системы

    Person(passenger, "Пассажир-льготник", "Пользователь с правом на субсидированный билет (молодёжь до 23, пенсионеры 55+/60+, инвалиды, многодетные и др.)")
    Person(admin, "Администратор", "Разработчик/оператор: смотрит статистику и данные через Swagger UI")

    System(aviasubsidy, "Aviasubsidy Tracker", "Собирает список субсидированных маршрутов с сайтов авиакомпаний, хранит их в БД и уведомляет подписчиков о новых маршрутах и ценах")

    System_Ext(telegram, "Telegram Bot API", "Доставка уведомлений и приём команд пользователей")
    System_Ext(nordwind, "Nordwind Airlines", "nordwindairlines.ru — страница «Субсидированные перевозки»")
    System_Ext(yakutia, "Авиакомпания «Якутия»", "yakutia-airlines.com — страница субсидированных тарифов")
    System_Ext(ural, "Уральские авиалинии", "uralairlines.ru — защищён Cloudflare, нужен headless-браузер")
    System_Ext(s7, "S7 Airlines", "s7.ru — защищён Cloudflare, нужен headless-браузер")
    System_Ext(aeroflot, "Аэрофлот", "aeroflot.ru — защищён Cloudflare, нужен headless-браузер")

    Rel(passenger, aviasubsidy, "Команды /start, /subscribe, /search, /subscriptions", "Telegram")
    Rel(aviasubsidy, passenger, "Уведомления о новых маршрутах и ценах", "Telegram push")
    Rel(admin, aviasubsidy, "REST-запросы, просмотр OpenAPI", "HTTPS/JSON")

    Rel(aviasubsidy, telegram, "sendMessage, FSM-диалоги", "HTTPS / Telegram Bot API")
    Rel(aviasubsidy, nordwind, "Парсинг страницы предложений (HTTP GET)", "HTTPS")
    Rel(aviasubsidy, yakutia, "Парсинг страницы предложений (HTTP GET)", "HTTPS")
    Rel(aviasubsidy, ural, "Парсинг через headless Chrome (Playwright)", "HTTPS")
    Rel(aviasubsidy, s7, "Парсинг через headless Chrome (Playwright)", "HTTPS")
    Rel(aviasubsidy, aeroflot, "Парсинг через headless Chrome (Playwright)", "HTTPS")
```

## Границы системы

| Внутри системы | Вне системы (интеграции) |
|---|---|
| Парсеры 5 авиакомпаний | Сайты авиакомпаний (меняются без предупреждения) |
| Сервис диффа маршрутов | Telegram Bot API |
| Хранилище маршрутов и подписок | — |
| Планировщик (30 мин цикл) | — |
| Telegram-бот и REST API | — |

## Ключевые сценарии уровня контекста

1. **Подписка.** Пользователь пишет боту `/subscribe`, выбирает город вылета,
   направление, категорию льготы и порог цены. Система сохраняет подписку.
2. **Сбор данных.** Раз в 30 минут система обходит страницы 5 авиакомпаний
   (обычный HTTP или headless-браузер для защищённых сайтов) и сравнивает
   результат с предыдущим снимком.
3. **Уведомление.** Если появился новый субсидированный маршрут, совпадающий
   с подпиской (город вылета/прибытия, категория, цена ≤ порога), пользователь
   получает сообщение в Telegram. Повторные уведомления об одном и том же
   маршруте подавляются (дедупликация).
4. **Поиск.** `/search <город>` возвращает текущие субсидированные маршруты
   из этого города с ценами и программами.
