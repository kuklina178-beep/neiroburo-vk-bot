"""Unit tests for the Neiroburo VK bot."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from unittest.mock import patch

from ai_advisor import AIAdvisor, HANDOFF_TOKEN, LEAD_TOKEN
from bot_logic import BotEngine, HANDOFF_USER_TEXT, WELCOME_TEXT
from config import load_settings
from http_client import HttpError
from storage import ConversationStore, UserSession
from vk_client import build_main_keyboard, split_message_chunks


class FakeVKClient:
    """In-memory stub for VKClient capturing sent messages."""

    def __init__(self) -> None:
        self.sent = []

    def send_message(self, peer_id: int, text: str, keyboard=None) -> int:
        self.sent.append({"peer_id": peer_id, "text": text, "keyboard": keyboard})
        return len(self.sent)

    def get_user_info(self, user_id: int) -> dict:
        return {"id": user_id, "first_name": "Анна", "last_name": "Иванова"}


class FakeAIAdvisor:
    """Deterministic stub returning scripted AI replies."""

    def __init__(self, reply: str) -> None:
        self.reply = reply
        self.calls = []

    def generate_reply(self, session, user_text: str, user_name: str = "") -> str:
        self.calls.append((session.selected_service, user_text, user_name))
        return self.reply


class BotTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmp_dir.name, "test_state.db")
        self.store = ConversationStore(db_path=self.db_path)
        self.vk = FakeVKClient()

    def tearDown(self) -> None:
        self.tmp_dir.cleanup()

    def test_keyboard_contains_all_services_and_actions(self) -> None:
        data = json.loads(build_main_keyboard())
        labels = [btn["action"]["label"] for row in data["buttons"] for btn in row]
        self.assertEqual(
            labels,
            [
                "Фото с Дедом Морозом",
                "Чат-боты",
                "Нейро-песня",
                "Дизайн соцсетей",
                "Обучение",
                "Позвать специалиста",
                "Начать заново",
            ],
        )

    def test_split_message_chunks(self) -> None:
        long_text = "word " * 1000
        chunks = split_message_chunks(long_text, limit=100)
        self.assertTrue(all(len(c) <= 100 for c in chunks))
        self.assertGreater(len(chunks), 10)

    def test_welcome_on_start_command(self) -> None:
        engine = BotEngine(self.vk, FakeAIAdvisor("unused"), self.store, admin_vk_id=999)
        engine.handle_message(
            {"message": {"from_id": 101, "peer_id": 101, "text": "Начать"}},
            event_id="evt-start-1",
        )
        self.assertEqual(len(self.vk.sent), 1)
        self.assertIn("НЕЙРОБЮРО", self.vk.sent[0]["text"])
        self.assertIn("Анна Иванова", self.vk.sent[0]["text"])
        self.assertIsNotNone(self.vk.sent[0]["keyboard"])

    def test_duplicate_event_id_is_ignored(self) -> None:
        engine = BotEngine(self.vk, FakeAIAdvisor("Привет!"), self.store, admin_vk_id=999)
        event = {"message": {"from_id": 101, "peer_id": 101, "text": "Сколько стоит бот?"}}
        engine.handle_message(event, event_id="dup-1")
        engine.handle_message(event, event_id="dup-1")
        self.assertEqual(len(self.vk.sent), 1)

    def test_lead_ready_strips_token_notifies_admin_and_pauses(self) -> None:
        ai = FakeAIAdvisor(f"Супер, заявку записала! {LEAD_TOKEN}")
        engine = BotEngine(self.vk, ai, self.store, admin_vk_id=777)

        payload = json.dumps({"cmd": "service", "name": "Нейро-песня"}, ensure_ascii=False)
        engine.handle_message(
            {"message": {"from_id": 202, "peer_id": 202, "text": "Нейро-песня", "payload": payload}},
            event_id="evt-lead-1",
        )

        self.assertEqual(len(self.vk.sent), 2)
        client_msg, admin_msg = self.vk.sent[0], self.vk.sent[1]
        self.assertEqual(client_msg["peer_id"], 202)
        self.assertNotIn(LEAD_TOKEN, client_msg["text"])
        self.assertEqual(admin_msg["peer_id"], 777)
        self.assertIn("https://vk.com/id202", admin_msg["text"])
        self.assertIn("Нейро-песня", admin_msg["text"])

        # Subsequent message should stay paused for human reply
        engine.handle_message(
            {"message": {"from_id": 202, "peer_id": 202, "text": "Ещё уточнение"}},
            event_id="evt-lead-2",
        )
        self.assertEqual(len(self.vk.sent), 2)

        # Reset command brings bot back
        engine.handle_message(
            {"message": {"from_id": 202, "peer_id": 202, "text": "Начать заново"}},
            event_id="evt-lead-3",
        )
        self.assertEqual(len(self.vk.sent), 3)
        self.assertIn("НЕЙРОБЮРО", self.vk.sent[2]["text"])

    def test_handoff_button_notifies_admin(self) -> None:
        engine = BotEngine(self.vk, FakeAIAdvisor("unused"), self.store, admin_vk_id=888)
        engine.handle_message(
            {"message": {"from_id": 303, "peer_id": 303, "text": "Позвать специалиста"}},
            event_id="evt-handoff-1",
        )
        self.assertEqual(len(self.vk.sent), 2)
        self.assertEqual(self.vk.sent[0]["text"], HANDOFF_USER_TEXT)
        self.assertEqual(self.vk.sent[1]["peer_id"], 888)
        self.assertIn("https://vk.com/id303", self.vk.sent[1]["text"])

    def test_fallback_advisor_collects_brief_without_api_key(self) -> None:
        advisor = AIAdvisor(api_key="")
        engine = BotEngine(self.vk, advisor, self.store, admin_vk_id=555)

        engine.handle_message({"message": {"from_id": 404, "peer_id": 404, "text": "Дизайн соцсетей"}}, "e1")
        engine.handle_message({"message": {"from_id": 404, "peer_id": 404, "text": "Салон красоты, под ключ"}}, "e2")
        engine.handle_message({"message": {"from_id": 404, "peer_id": 404, "text": "Бежевый минимализм"}}, "e3")

        # 3 client replies + 1 admin notification on step 3
        self.assertEqual(len(self.vk.sent), 4)
        self.assertEqual(self.vk.sent[-1]["peer_id"], 555)
        self.assertIn("Дизайн соцсетей", self.vk.sent[-1]["text"])

    def test_history_is_trimmed_to_max_messages(self) -> None:
        engine = BotEngine(self.vk, FakeAIAdvisor("Ответ"), self.store, admin_vk_id=555, max_history_messages=4)
        for idx in range(5):
            engine.handle_message(
                {"message": {"from_id": 505, "peer_id": 505, "text": f"Вопрос {idx}"}},
                event_id=f"trim-{idx}",
            )
        session = self.store.get_session(505)
        self.assertEqual(len(session.history), 4)

    def test_load_settings_validates_required_vars(self) -> None:
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(ValueError):
                load_settings()

        env = {
            "VK_TOKEN": "token123",
            "VK_GROUP_ID": "12345",
            "ADMIN_VK_ID": "67890",
            "OPENAI_API_KEY": "sk-test",
            "GIGACHAT_AUTH_KEY": "abc123==",
            "GIGACHAT_SCOPE": "GIGACHAT_API_PERS",
            "GIGACHAT_MODEL": "GigaChat",
        }
        with patch.dict(os.environ, env, clear=True):
            settings = load_settings()
            self.assertEqual(settings.vk_group_id, 12345)
            self.assertEqual(settings.admin_vk_id, 67890)
            self.assertEqual(settings.openai_model, "gpt-4o-mini")
            self.assertEqual(settings.gigachat_auth_key, "abc123==")
            self.assertEqual(settings.gigachat_scope, "GIGACHAT_API_PERS")
            self.assertEqual(settings.gigachat_model, "GigaChat")

    def test_gigachat_oauth_caching_and_chat_reply(self) -> None:
        advisor = AIAdvisor(
            gigachat_auth_key="Basic MY_BASE64_KEY",
            gigachat_scope="GIGACHAT_API_PERS",
            gigachat_model="GigaChat",
        )
        session = UserSession(
            user_id=707,
            history=[{"role": "assistant", "content": "Приветствие"}],
            paused_for_human=False,
            selected_service="Нейро-песня",
            fallback_step=0,
        )

        with patch("ai_advisor.post_form_json", return_value={"access_token": "tok-1", "expires_at": 9999999999000}) as mock_oauth, \
             patch("ai_advisor.post_json", return_value={"choices": [{"message": {"content": "Расскажите о поводе!"}}]}) as mock_chat:
            reply1 = advisor.generate_reply(session, "Хочу песню", user_name="Ольга")
            reply2 = advisor.generate_reply(session, "На день рождения", user_name="Ольга")

        self.assertEqual(reply1, "Расскажите о поводе!")
        self.assertEqual(reply2, "Расскажите о поводе!")
        # Token cached across both turns
        self.assertEqual(mock_oauth.call_count, 1)
        oauth_kwargs = mock_oauth.call_args.kwargs
        self.assertFalse(oauth_kwargs["verify_ssl"])
        self.assertEqual(oauth_kwargs["headers"]["Authorization"], "Basic MY_BASE64_KEY")

        self.assertEqual(mock_chat.call_count, 2)
        chat_kwargs = mock_chat.call_args.kwargs
        self.assertFalse(chat_kwargs["verify_ssl"])
        self.assertEqual(chat_kwargs["headers"]["Authorization"], "Bearer tok-1")
        # Leading assistant greeting stripped before sending to GigaChat
        sent_roles = [m["role"] for m in chat_kwargs["payload"]["messages"]]
        self.assertEqual(sent_roles, ["system", "user"])

    def test_gigachat_failure_falls_back_to_guided_brief(self) -> None:
        advisor = AIAdvisor(gigachat_auth_key="BAD_KEY")
        session = UserSession(
            user_id=808,
            history=[],
            paused_for_human=False,
            selected_service="",
            fallback_step=0,
        )
        with patch("ai_advisor.post_form_json", side_effect=HttpError("401 unauthorized")):
            reply = advisor.generate_reply(session, "Нейро-песня")
        self.assertIn("поводу", reply)

    def test_santa_photo_service_flow(self) -> None:
        advisor = AIAdvisor()
        engine = BotEngine(self.vk, advisor, self.store, admin_vk_id=555)
        engine.handle_message({"message": {"from_id": 909, "peer_id": 909, "text": "Фото с Дедом Морозом"}}, "s1")
        engine.handle_message({"message": {"from_id": 909, "peer_id": 909, "text": "Для дочки 5 лет"}}, "s2")
        engine.handle_message({"message": {"from_id": 909, "peer_id": 909, "text": "У камина и ёлки"}}, "s3")

        self.assertEqual(len(self.vk.sent), 4)
        self.assertIn("Ночное селфи Деда Мороза", self.vk.sent[0]["text"])
        self.assertEqual(self.vk.sent[-1]["peer_id"], 555)
        self.assertIn("Фото с Дедом Морозом", self.vk.sent[-1]["text"])

    def test_chudo_keyword_triggers_santa_selfie(self) -> None:
        advisor = AIAdvisor()
        engine = BotEngine(self.vk, advisor, self.store, admin_vk_id=555)
        engine.handle_message({"message": {"from_id": 910, "peer_id": 910, "text": "ЧУДО"}}, "ch1")

        self.assertEqual(len(self.vk.sent), 1)
        self.assertIn("Ночное селфи Деда Мороза", self.vk.sent[0]["text"])
        self.assertEqual(self.store.get_session(910).selected_service, "Фото с Дедом Морозом")


if __name__ == "__main__":
    unittest.main()
