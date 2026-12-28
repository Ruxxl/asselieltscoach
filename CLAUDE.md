# Assel IELTS: прод

## Адреса
- Публичный (постоянный): https://asselielts.ruslanisin00.workers.dev — Cloudflare Worker `asselielts`.
- Backend: Render, сервис `asselieltscoach`, https://asselieltscoach-nsum.onrender.com (может смениться).
- Бот: `@asselieltscoach_bot`, опрос идёт внутри веб-процесса на Render.

## Если сменился адрес Render
Поменять только `BACKEND_ORIGIN` в `cloudflare/wrangler.jsonc` и запушить в `main`.
`WEBAPP_URL`, cron и Telegram не трогать: они смотрят на адрес Cloudflare.

## Деплой
- Push в `main` выкладывает и Cloudflare (Workers Builds, папка `cloudflare/`), и Render.
- Передеплой Render стирает SQLite; данные восстанавливаются из Google Таблицы.

## Настройки вне репозитория
- @BotFather `/setmenubutton` (кнопка «Open app») = `https://asselielts.ruslanisin00.workers.dev/`. Меняется отдельно от `WEBAPP_URL`.
- Render env `WEBAPP_URL` = `https://asselielts.ruslanisin00.workers.dev/`.
- cron-job.org, задание `echo-english-bot keep-alive`: `/api/ping` на адресе Cloudflare, каждые 10 минут. Без него free-инстанс засыпает и бот молчит.

## Сеть владельца
Соединения с `*.onrender.com` из неё сбрасываются — проверять через адрес Cloudflare.
