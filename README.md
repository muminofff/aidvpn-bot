# AID VPN — Telegram-бот + Mini App

Готовая кодовая база для продажи доступа к VPN через **Remnawave API**: aiogram 3, FastAPI, Telegram Mini App, Telegram Stars, SQLite, Docker и Amvera.

## Что внутри

- фирменный адаптивный сайт и Mini App;
- тарифы 30 / 90 / 365 дней, редактируются в `app/catalog.py`;
- оплата цифровой услуги через Telegram Stars (`XTR`), без эквайринга;
- создание пользователя и выдача `subscriptionUrl` через Remnawave;
- повторная покупка продлевает существующий ключ, а не создаёт второй;
- личный кабинет, копирование ключа, срок действия и история операций;
- проверка подписи `initData`, webhook secret и сверка суммы/валюты/покупателя;
- защита от повторной обработки платежа и двойного продления после сбоя;
- команды администратора: `/stats`, `/orders`, `/retry НОМЕР_ЗАКАЗА`;
- SQLite на постоянном диске Amvera `/data`;
- страницы-заготовки оферты и конфиденциальности.

## Важно: h1cloud и Remnawave

Токен h1cloud из **Settings → Remnawave Settings → API Tokens** относится к вашей панели **Remnawave**. В `REMNAWAVE_BASE_URL` укажите адрес **вашей панели Remnawave**, а не `https://h1cloud.cc` и не `panel-aidvpn.ru`.

В панели должен существовать настроенный **Internal Squad** с рабочими нодами/inbounds. UUID этого Squad укажите в `REMNAWAVE_SQUAD_UUIDS`, иначе новый пользователь может оказаться без доступных серверов. Бот создаёт подписку, но не настраивает VPN-ноды за вас.

## 1. Подготовьте доступы

1. В `@BotFather` создайте бота через `/newbot`, скопируйте токен и username.
2. Узнайте свой Telegram ID (например, через `@userinfobot`) для `ADMIN_IDS`.
3. В Remnawave создайте API Token с правами чтения/создания/изменения пользователей.
4. Скопируйте полный HTTPS-адрес панели и UUID Internal Squad.
5. Придумайте username поддержки без `@`.

**Не отправляйте токены в чат и не загружайте `.env` в GitHub.** Для Amvera секреты задаются в переменных окружения проекта.

## 2. Настройте `.env`

Скопируйте пример:

```bash
cp .env.example .env
```

Заполните как минимум:

```env
BOT_TOKEN=токен_BotFather
BASE_URL=https://panel-aidvpn.ru
BOT_USERNAME=username_вашего_бота_без_@
ADMIN_IDS=ваш_telegram_id
WEBHOOK_SECRET=длинная_случайная_строка
REMNAWAVE_BASE_URL=https://адрес-вашей-remnawave
REMNAWAVE_API_TOKEN=токен_remnawave
REMNAWAVE_SQUAD_UUIDS=uuid_internal_squad
SUPPORT_USERNAME=username_поддержки_без_@
DATABASE_URL=sqlite+aiosqlite:////data/aidvpn.db
DEV_MODE=false
```

Сгенерировать секрет можно так:

```bash
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

Если панель скрыта за Caddy Token Auth, дополнительно заполните `REMNAWAVE_CADDY_TOKEN`; клиент отправит его в `X-Api-Key`.

## 3. Публикация на Amvera

### Вариант через GitHub

1. Создайте **приватный** репозиторий и загрузите содержимое папки проекта (сам `.env` не загружайте).
2. В [Amvera](https://cloud.amvera.ru/projects) создайте приложение и подключите репозиторий.
3. Репозиторий уже содержит `Dockerfile` и `amvera.yml`: Docker, порт `8080`, `persistenceMount: /data`.
4. В разделе переменных окружения добавьте значения из заполненного `.env`. Значения переносите без кавычек.
5. Запустите сборку. Проверка приложения: `https://panel-aidvpn.ru/health` должен вернуть `{"status":"ok"}`.

### Вариант через Git Amvera

В проекте Amvera подключите выделенный Git-репозиторий, скопируйте туда файлы и выполните push в `master`. Актуальный адрес репозитория отображается в интерфейсе Amvera.

### Резервная копия

Периодически сохраняйте файл `/data/aidvpn.db` с постоянного диска. В нём заказы и ссылки-подписки клиентов. Доступ к резервным копиям должен быть только у владельца.

## 4. Подключите Reg.ru-домен

Сейчас домен может показывать заглушку Reg.ru — код туда не попадёт, пока вы не настроите DNS.

1. В проекте Amvera откройте **Домены → Добавить доменное имя → Свой домен**.
2. Введите строчными буквами `panel-aidvpn.ru`.
3. Amvera покажет значения DNS-записей. По актуальной инструкции для домена второго уровня нужны **A-запись на `@`** и **TXT на `_amvera`**.
4. В DNS Reg.ru удалите/отключите конфликтующие парковочные записи для этого домена и добавьте значения, выданные именно вашим проектом Amvera.
5. Дождитесь DNS и выпуска SSL (иногда до 24 часов), затем проверьте HTTPS и `/health`.

Не копируйте чужие IP/TXT из инструкций: используйте значения из своего кабинета Amvera.

## 5. Telegram Mini App и webhook

Приложение при старте само устанавливает команды, Menu Button и webhook:

```text
https://panel-aidvpn.ru/telegram/webhook
```

Дополнительно в `@BotFather` через `/newapp` или редактирование Mini App укажите:

```text
https://panel-aidvpn.ru/
```

Webhook регистрируется только когда `DEV_MODE=false`. При смене `BASE_URL` перезапустите приложение. Проверить webhook вручную можно скриптом `python -m scripts.set_webhook`.

## 6. Первый боевой тест

1. Нажмите `/start` в своём боте.
2. Откройте Mini App, выберите самый дешёвый тариф.
3. Оплатите Stars и убедитесь, что пришёл `successful_payment`, затем ключ.
4. Проверьте, что пользователь появился в Remnawave и подписка открывается в Hiddify/Happ.
5. Купите продление и проверьте, что сохранился тот же `subscriptionUrl`, а срок увеличился.
6. Выполните `/stats` и `/orders` с аккаунта администратора.

До боевой проверки с вашей панелью не запускайте продажи клиентам. Реальные Telegram-платёж и ответ вашей Remnawave невозможно проверить без ваших секретов.

## Цены

Откройте `app/catalog.py`:

```python
Plan("month", 30, 150, "Старт", "30 дней защищённого интернета")
#                  ^^^ цена в Stars, только целое число
```

После изменения пересоберите приложение. Цены указаны как стартовый пример, а не рассчитанная экономика вашего бизнеса.

## Локальный запуск

### Только сайт (без бота)

```bash
python -m venv .venv
source .venv/bin/activate       # Windows: .venv\Scripts\activate
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8080
```

Откройте `http://localhost:8080`. Без реального `BOT_TOKEN` бот и оплата намеренно отключены.

### Полный проект через Docker

```bash
docker compose up --build
```

Для локального Compose база хранится в `./data`. Локально сайт не является настоящим Telegram Mini App: защищённый кабинет и покупка доступны только после публикации и валидной `initData` от Telegram.

## Тесты

```bash
pip install pytest pytest-asyncio
pytest -q
```

Проверяются подпись Mini App, тарифы, создание/продление через имитацию панели, повтор платежа и восстановление после сбоя. В исходной сборке: **5 тестов пройдено**, HTTP smoke tests пройдены, desktop/mobile browser checks пройдены.

## Если что-то не работает

- **401 / не открывается кабинет:** открывайте именно через Telegram Mini App, не обычный браузер.
- **403 webhook:** обновите `WEBHOOK_SECRET` и перезапустите приложение.
- **Remnawave 401/403:** неверный токен, права токена или Caddy Token Auth.
- **Remnawave 404 при создании:** проверьте адрес панели и Squad UUID.
- **Нет `subscriptionUrl`:** проверьте subscription page/домен подписки в Remnawave.
- **Оплачено, но нет ключа:** `/orders`, затем `/retry НОМЕР_ЗАКАЗА` от администратора. Не создавайте второй платёж.
- **База пропала после сборки:** проверьте `persistenceMount: /data` и `DATABASE_URL=sqlite+aiosqlite:////data/aidvpn.db`.

## Перед коммерческим запуском

- заполните реквизиты и условия возврата в `app/static/offer.html` и `app/static/privacy.html`;
- проверьте требования Telegram Stars к цифровым товарам и правила возврата;
- настройте рабочую поддержку и мониторинг;
- протестируйте мобильные клиенты и реальную VPN-ноду;
- рублёвые карты/СБП в этой базе не подключены: для них нужен отдельный платёжный провайдер, webhook и реквизиты.

## Источники

- Telegram Stars: https://core.telegram.org/bots/payments-stars
- Telegram Mini Apps: https://core.telegram.org/bots/webapps
- Remnawave SDK/API: https://docs.rw/sdk/python-sdk
- Amvera Docker: https://docs.amvera.ru/applications/configuration/docker.html
- Amvera домены: https://docs.amvera.ru/applications/configuration/network.html
