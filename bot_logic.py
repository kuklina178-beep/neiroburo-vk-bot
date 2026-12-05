"""Core message routing, lead extraction, and human handoff logic."""

from __future__ import annotations

import json
import logging
from typing import Any, Dict, Optional, Tuple

from ai_advisor import AIAdvisor, HANDOFF_TOKEN, LEAD_TOKEN
from storage import ConversationStore, UserSession
from vk_client import SERVICE_BUTTONS, VKApiError, VKClient, build_main_keyboard

logger = logging.getLogger(__name__)

WELCOME_TEXT = (
    "Привет{name_part}! Я цифровой помощник студии «НЕЙРОБЮРО».\n\n"
    "Помогаю быстро подобрать решение и собрать заявку по 5 направлениям:\n"
    "• Ночное селфи Деда Мороза в вашей квартире (слово «ЧУДО»)\n"
    "• Чат-боты для бизнеса (ВК и Telegram)\n"
    "• Нейро-песня на заказ под любой повод\n"
    "• Дизайн и оформление соцсетей\n"
    "• Обучение работе с ИИ\n\n"
    "Выберите услугу кнопкой ниже или просто напишите своими словами, какая у вас задача."
)

HANDOFF_USER_TEXT = (
    "Хорошо, зову специалиста «Нейробюро»! Я уже передал ваш диалог в личные сообщения — "
    "скоро живой мастер подключится и ответит вам здесь."
)

_START_COMMANDS = {"начать", "старт", "start", "/start"}
_RESET_COMMANDS = {"начать заново", "сброс", "/reset"}
_HANDOFF_COMMANDS = {"позвать специалиста", "специалист", "оператор", "менеджер", "человек"}


class BotEngine:
    """Processes incoming VK message events and coordinates AI + admin alerts."""

    def __init__(
        self,
        vk_client: VKClient,
        ai_advisor: AIAdvisor,
        store: ConversationStore,
        admin_vk_id: int,
        max_history_messages: int = 14,
    ) -> None:
        self.vk = vk_client
        self.ai = ai_advisor
        self.store = store
        self.admin_vk_id = admin_vk_id
        self.max_history_messages = max_history_messages
        self.keyboard_json = build_main_keyboard()

    def handle_message(self, event_obj: Dict[str, Any], event_id: Optional[str] = None) -> None:
        """Handle a single VK `message_new` event object."""
        if self.store.is_duplicate_event(event_id):
            return

        message = event_obj.get("message", event_obj)
        if not isinstance(message, dict):
            return
        if message.get("out") == 1:
            return

        from_id = int(message.get("from_id") or 0)
        peer_id = int(message.get("peer_id") or from_id or 0)
        if from_id <= 0 or peer_id <= 0:
            return

        text = str(message.get("text") or "").strip()
        payload = self._parse_payload(message.get("payload"))
        cmd = str(payload.get("cmd") or "").lower()
        normalized = text.lower()

        if cmd == "reset" or normalized in _RESET_COMMANDS:
            self._handle_reset(from_id, peer_id)
            return

        session = self.store.get_session(from_id)

        if cmd == "handoff" or normalized in _HANDOFF_COMMANDS:
            self._handle_handoff(session, from_id, peer_id, trigger_text=text or "Кнопка «Позвать специалиста»")
            return

        if session.paused_for_human:
            logger.debug("User %s is paused for human specialist; skipping AI reply.", from_id)
            return

        if not session.history and not session.selected_service and normalized in _START_COMMANDS:
            self._send_welcome(from_id, peer_id, session)
            return

        if not text and not payload:
            return

        user_name = self._fetch_user_name(from_id)
        if cmd == "service" and payload.get("name"):
            session.selected_service = str(payload["name"])
            effective_text = f"Меня интересует услуга: {session.selected_service}"
        elif text in SERVICE_BUTTONS:
            session.selected_service = text
            effective_text = f"Меня интересует услуга: {session.selected_service}"
        elif "чудо" in normalized and not session.selected_service:
            session.selected_service = "Фото с Дедом Морозом"
            effective_text = f"Меня интересует ночное селфи Деда Мороза ({text})"
        else:
            effective_text = text

        raw_reply = self.ai.generate_reply(session, effective_text, user_name=user_name)
        clean_reply, lead_ready, handoff_requested = self._extract_tokens(raw_reply)

        session.history.append({"role": "user", "content": effective_text})
        session.history.append({"role": "assistant", "content": clean_reply})

        if lead_ready or handoff_requested:
            session.paused_for_human = True

        self.store.save_session(session, max_history=self.max_history_messages)
        if not self._safe_send_user(peer_id, clean_reply):
            return

        if lead_ready or handoff_requested:
            reason = "Новая заявка (бриф собран)" if lead_ready else "Запрос специалиста от ИИ"
            self._notify_admin(from_id, user_name, session, reason=reason)

    def _handle_reset(self, user_id: int, peer_id: int) -> None:
        session = self.store.reset_session(user_id)
        self._send_welcome(user_id, peer_id, session)

    def _send_welcome(self, user_id: int, peer_id: int, session: UserSession) -> None:
        user_name = self._fetch_user_name(user_id)
        name_part = f", {user_name}" if user_name else ""
        welcome = WELCOME_TEXT.format(name_part=name_part)
        session.history.append({"role": "assistant", "content": welcome})
        self.store.save_session(session, max_history=self.max_history_messages)
        self._safe_send_user(peer_id, welcome)

    def _handle_handoff(self, session: UserSession, user_id: int, peer_id: int, trigger_text: str) -> None:
        session.paused_for_human = True
        session.history.append({"role": "user", "content": trigger_text})
        session.history.append({"role": "assistant", "content": HANDOFF_USER_TEXT})
        self.store.save_session(session, max_history=self.max_history_messages)

        self._safe_send_user(peer_id, HANDOFF_USER_TEXT)
        user_name = self._fetch_user_name(user_id)
        self._notify_admin(user_id, user_name, session, reason="Клиент нажал «Позвать специалиста»")

    def _safe_send_user(self, peer_id: int, text: str) -> bool:
        try:
            self.vk.send_message(peer_id, text, keyboard=self.keyboard_json)
            return True
        except VKApiError as exc:
            logger.error("Failed to reply to peer_id=%s: %s", peer_id, exc)
            return False

    def _notify_admin(self, user_id: int, user_name: str, session: UserSession, reason: str) -> None:
        if not self.admin_vk_id:
            logger.warning("ADMIN_VK_ID is not configured; skipping admin notification.")
            return

        display_name = user_name or f"id{user_id}"
        service_line = session.selected_service or "Не уточнена"
        lines = [
            f"📩 {reason}",
            f"Клиент: {display_name} (https://vk.com/id{user_id})",
            f"Услуга: {service_line}",
            "",
            "Последние сообщения диалога:",
        ]
        for msg in session.history[-8:]:
            prefix = "Клиент" if msg.get("role") == "user" else "Бот"
            content = str(msg.get("content") or "").replace("\n", " ").strip()
            lines.append(f"— {prefix}: {content[:350]}")

        try:
            self.vk.send_message(self.admin_vk_id, "\n".join(lines))
        except VKApiError as exc:
            logger.error("Failed to notify admin %s: %s", self.admin_vk_id, exc)

    def _fetch_user_name(self, user_id: int) -> str:
        info = self.vk.get_user_info(user_id)
        first = str(info.get("first_name") or "").strip()
        last = str(info.get("last_name") or "").strip()
        return f"{first} {last}".strip()

    @staticmethod
    def _parse_payload(raw_payload: Any) -> Dict[str, Any]:
        if isinstance(raw_payload, dict):
            return raw_payload
        if isinstance(raw_payload, str) and raw_payload.strip():
            try:
                parsed = json.loads(raw_payload)
                if isinstance(parsed, dict):
                    return parsed
            except json.JSONDecodeError:
                return {}
        return {}

    @staticmethod
    def _extract_tokens(reply: str) -> Tuple[str, bool, bool]:
        lead_ready = LEAD_TOKEN in reply
        handoff_requested = HANDOFF_TOKEN in reply
        cleaned = reply.replace(LEAD_TOKEN, "").replace(HANDOFF_TOKEN, "").strip()
        if not cleaned:
            cleaned = "Спасибо! Передал информацию специалисту «Нейробюро»."
        return cleaned, lead_ready, handoff_requested
