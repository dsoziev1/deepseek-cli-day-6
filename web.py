#!/usr/bin/env python3
"""Слой 3 — веб (FastAPI): связывает stateless-HTTP со stateful-агентами.

Каждый HTTP-запрос сам по себе не имеет состояния. Чтобы агент «помнил»
диалог, мы держим хранилище сессий {session_id: Agent} в памяти процесса.
Клиент получает session_id в первом ответе и присылает его в каждом
следующем запросе — так мы достаём ИМЕННО его экземпляр Agent.

Эндпоинты:
  GET    /                      — HTML-страница чата;
  POST   /chat                  — {session_id?, message} -> {session_id, reply};
  DELETE /session/{session_id}  — сброс диалога.

Запуск:  uvicorn web:app --reload   →   http://127.0.0.1:8000
"""

from __future__ import annotations

import os
import uuid

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from agent import Agent
from llm_client import LLMClient, LLMError

load_dotenv()

app = FastAPI(title="DeepSeek stateful agent — День 6")

# Один транспорт на процесс; инъектируется в каждый Agent (DI).
# Создаём лениво в startup, чтобы при отсутствии ключа дать понятную ошибку.
_llm_client: LLMClient | None = None

# Хранилище сессий: один живой диалог на session_id.
# ВАЖНО (прод): это in-memory dict в одном процессе. При перезапуске
# история теряется, а при нескольких воркерах/репликах сессия «прилипает»
# к одному процессу. В проде историю выносят наружу — Redis / БД, —
# а сам сервис делают stateless. Здесь для демо хватает dict.
#
# TODO (задел под TTL/очистку): хранить рядом с Agent время последнего
# обращения и фоном (например, asyncio-таской или внешним планировщиком)
# удалять сессии, к которым не обращались дольше SESSION_TTL. Это защищает
# память процесса от безграничного роста при долго живущем сервере.
_sessions: dict[str, Agent] = {}


class ChatRequest(BaseModel):
    session_id: str | None = None
    message: str


@app.on_event("startup")
def _startup() -> None:
    global _llm_client
    api_key = os.environ.get("DEEPSEEK_API_KEY", "")
    model = os.environ.get("DEEPSEEK_MODEL", "deepseek-chat")
    # LLMError при пустом ключе всплывёт здесь — uvicorn не стартует молча.
    _llm_client = LLMClient(api_key)
    app.state.model = model
    print(f"[startup] модель: {model}; ключ задан: {bool(api_key)}", flush=True)


@app.post("/chat")
async def chat(req: ChatRequest):
    """Основной эндпоинт. Достаёт/создаёт Agent по session_id и зовёт ask()."""
    message = req.message.strip()
    if not message:
        return JSONResponse(
            status_code=400, content={"error": "Пустое сообщение."}
        )

    # Нет session_id → новая сессия: UUID + свежий Agent в хранилище.
    if req.session_id and req.session_id in _sessions:
        session_id = req.session_id
        agent = _sessions[session_id]
    else:
        session_id = str(uuid.uuid4())
        agent = Agent(_llm_client, model=app.state.model)
        _sessions[session_id] = agent
        print(f"[chat] новая сессия {session_id}", flush=True)

    try:
        # ask() — блокирующий httpx-вызов: уводим в threadpool,
        # чтобы не подвешивать event loop FastAPI.
        reply = await run_in_threadpool(agent.ask, message)
    except LLMError as e:
        # Ошибка LLM → понятный JSON, сервер продолжает жить.
        return JSONResponse(status_code=502, content={"error": str(e)})

    print(
        f"[chat] {session_id} ход #{agent.turn_count}: "
        f"{message[:50]!r} -> {reply[:50]!r}",
        flush=True,
    )
    return {"session_id": session_id, "reply": reply}


@app.delete("/session/{session_id}")
async def delete_session(session_id: str):
    """Сброс диалога: удаляет Agent из хранилища."""
    existed = _sessions.pop(session_id, None) is not None
    return {"deleted": existed, "session_id": session_id}


@app.get("/", response_class=HTMLResponse)
async def index() -> str:
    return PAGE


PAGE = """<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>DeepSeek — День 6: stateful-агент</title>
<style>
  body { font-family: system-ui, sans-serif; max-width: 760px; margin: 26px auto;
         padding: 0 16px; background: #0f1117; color: #e6e6e6; }
  h1 { font-size: 1.3rem; }
  .hint { color: #8a8f98; font-size: .82rem; }
  #log { border: 1px solid #2a2d38; border-radius: 8px; padding: 12px;
         min-height: 280px; margin: 14px 0; background: #1a1d27; }
  .msg { margin: 8px 0; padding: 8px 12px; border-radius: 8px; white-space: pre-wrap;
         word-wrap: break-word; line-height: 1.45; }
  .user { background: #20304d; }
  .bot  { background: #1f2630; }
  .err  { background: #3a1f24; color: #ff9b9b; }
  .role { font-size: .72rem; color: #8a8f98; display: block; margin-bottom: 2px; }
  .row { display: flex; gap: 8px; }
  #msg { flex: 1; padding: 10px; font-size: 1rem; border-radius: 8px;
         border: 1px solid #333; background: #1a1d27; color: #e6e6e6; }
  button { padding: 10px 18px; font-size: 1rem; border: 0; border-radius: 8px;
           background: #4f7cff; color: #fff; cursor: pointer; }
  button:disabled { opacity: .5; cursor: default; }
  #meta { margin-top: 10px; }
  #reset { background: #3a3f4b; }
</style>
</head>
<body>
  <h1>День 6 — stateful-агент (DeepSeek)</h1>
  <p class="hint">Агент помнит контекст в рамках сессии. session_id хранится
    в JS-переменной на странице (без localStorage): обновите вкладку — начнётся
    новый диалог.</p>

  <div id="log"></div>

  <div class="row">
    <input id="msg" placeholder="Напишите сообщение и нажмите Enter…"
           autocomplete="off">
    <button id="send" onclick="send()">Отправить</button>
    <button id="reset" onclick="reset()">Сброс</button>
  </div>
  <p class="hint" id="meta">session_id: (ещё не создан)</p>

<script>
// session_id живёт ТОЛЬКО в этой переменной — как требует задача.
let sessionId = null;

const logBox = document.getElementById('log');
const input  = document.getElementById('msg');
const btn    = document.getElementById('send');
const meta   = document.getElementById('meta');

function esc(s){ return (s ?? '').toString()
  .replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;'); }

function add(role, text, cls){
  const d = document.createElement('div');
  d.className = 'msg ' + cls;
  d.innerHTML = '<span class="role">' + esc(role) + '</span>' + esc(text);
  logBox.appendChild(d);
  logBox.scrollTop = logBox.scrollHeight;
}

async function send(){
  const text = input.value.trim();
  if(!text) return;
  add('вы', text, 'user');
  input.value = '';
  btn.disabled = true;
  try{
    const r = await fetch('/chat', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({ session_id: sessionId, message: text })
    });
    const data = await r.json();
    if(!r.ok){ add('ошибка', data.error || ('HTTP ' + r.status), 'err'); return; }
    sessionId = data.session_id;                 // запоминаем и шлём дальше
    meta.textContent = 'session_id: ' + sessionId;
    add('агент', data.reply, 'bot');
  }catch(e){
    add('ошибка', 'Сетевая ошибка: ' + e, 'err');
  }finally{
    btn.disabled = false;
    input.focus();
  }
}

async function reset(){
  if(sessionId){
    try{ await fetch('/session/' + sessionId, { method: 'DELETE' }); }catch(e){}
  }
  sessionId = null;
  logBox.innerHTML = '';
  meta.textContent = 'session_id: (сброшен)';
  input.focus();
}

input.addEventListener('keydown', e => { if(e.key === 'Enter') send(); });
input.focus();
</script>
</body>
</html>
"""
