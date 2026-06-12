#!/usr/bin/env python3
"""Слой 2 — Agent: STATEFUL сущность одного диалога (День 6).

Один экземпляр Agent = один живой диалог. Внутри себя держит:
  • system prompt;
  • конфиг модели (имя модели, temperature);
  • messages — историю диалога (включая system-реплику).

Метод ask(text):
  1. дописывает реплику пользователя в историю;
  2. зовёт LLMClient со ВСЕЙ историей (отсюда «память» о контексте);
  3. дописывает ответ ассистента в историю;
  4. возвращает текст ответа.

LLMClient передаётся в конструктор (Dependency Injection): Agent не создаёт
транспорт сам и не знает его внутренностей — только вызывает .chat().
Это разделение позволяет подменить клиента в тестах на заглушку.
"""

from __future__ import annotations

from llm_client import LLMClient

DEFAULT_SYSTEM_PROMPT = (
    "Ты дружелюбный ассистент. Отвечай кратко и по делу, "
    "помни контекст предыдущих сообщений в диалоге."
)


class Agent:
    """Stateful-агент: инкапсулирует историю и конфиг одного диалога."""

    def __init__(
        self,
        client: LLMClient,
        system_prompt: str = DEFAULT_SYSTEM_PROMPT,
        model: str = "deepseek-chat",
        temperature: float = 0.7,
    ) -> None:
        self._client = client
        self.model = model
        self.temperature = temperature
        # История диалога. system-реплика идёт первой и далее не меняется.
        self.messages: list[dict] = [
            {"role": "system", "content": system_prompt}
        ]

    def ask(self, text: str) -> str:
        """Обрабатывает реплику пользователя с учётом всей истории диалога."""
        self.messages.append({"role": "user", "content": text})
        reply = self._client.chat(
            self.messages,
            model=self.model,
            temperature=self.temperature,
        )
        self.messages.append({"role": "assistant", "content": reply})
        return reply

    def reset(self) -> None:
        """Очищает диалог, оставляя только системный промпт."""
        self.messages = self.messages[:1]

    @property
    def turn_count(self) -> int:
        """Сколько реплик пользователя было в диалоге (для логов/отладки)."""
        return sum(1 for m in self.messages if m["role"] == "user")
