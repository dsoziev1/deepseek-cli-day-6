# День 6 — stateful LLM-агент с веб-интерфейсом

Простой агент: запрос пользователя → LLM (DeepSeek, HTTP API) → ответ → веб-UI.
Агент — **отдельная сущность с инкапсулированной логикой и памятью диалога**,
а не одиночный вызов API.

## Архитектура (3 слоя, держатся раздельно)

| Слой | Файл | Ответственность |
|------|------|------------------|
| 1. Транспорт | `llm_client.py` | `LLMClient.chat(messages)` — один httpx-запрос к DeepSeek, возвращает текст. Ничего не знает про сессии. |
| 2. Агент | `agent.py` | `Agent` — **stateful**: хранит system prompt, конфиг модели и историю `messages`. `ask(text)` дописывает реплику, зовёт клиента со всей историей, дописывает ответ. **`LLMClient` инъектируется через конструктор (DI).** |
| 3. Веб | `web.py` | FastAPI: связывает stateless-HTTP со stateful-агентом через хранилище сессий. |

**Один экземпляр `Agent` = один живой диалог.**

## Сессии (ядро задачи)

- Хранилище — `dict {session_id: Agent}` в памяти процесса.
- `POST /chat` принимает `{"session_id": str|null, "message": str}`:
  - нет `session_id` → генерируется UUID, создаётся новый `Agent`, кладётся в хранилище;
  - есть → достаётся существующий `Agent`;
  - ответ: `{"session_id": str, "reply": str}`.
- Клиент (JS на странице) запоминает `session_id` в переменной и шлёт его дальше.
- Задел под TTL/очистку старых сессий обозначен комментарием в `web.py`.
  В проде историю выносят наружу (Redis/БД), а сервис делают stateless.

## Эндпоинты

- `POST /chat` — основной (см. выше).
- `GET /` — HTML-страница: поле ввода, кнопки, область вывода;
  `session_id` хранится в JS-переменной (без localStorage).
- `DELETE /session/{session_id}` — сброс диалога.

## DeepSeek API (сверено с докой)

- base_url: `https://api.deepseek.com`
- endpoint: `/chat/completions`
- модель: `deepseek-chat` (актуально до 24.07.2026; настраивается через `DEEPSEEK_MODEL`)
- авторизация: `Bearer` из env `DEEPSEEK_API_KEY` (через `.env`, не хардкод)

## Обработка ошибок

Нет ключа / ошибка сети / не-2xx от DeepSeek → понятный JSON с полем `error`
(коды 400/502), сервер не падает. См. `LLMError` в `llm_client.py`.

## Запуск

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env          # впишите DEEPSEEK_API_KEY
uvicorn web:app --reload      # → http://127.0.0.1:8000
```

Откройте страницу и ведите многоходовый диалог — агент помнит контекст
в рамках `session_id`.

### Проверка через curl

```bash
# первый запрос — без session_id, получаем сгенерированный id
curl -s localhost:8000/chat -H 'Content-Type: application/json' \
  -d '{"message":"Меня зовут Денис"}'
# второй — с тем же session_id, агент помнит имя
curl -s localhost:8000/chat -H 'Content-Type: application/json' \
  -d '{"session_id":"<id из ответа>","message":"Как меня зовут?"}'
```
