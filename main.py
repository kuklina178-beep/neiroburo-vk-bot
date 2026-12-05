"""Entry point for the Neiroburo VKontakte AI consultant bot."""

from __future__ import annotations

import logging
import time

from ai_advisor import AIAdvisor
from bot_logic import BotEngine
from config import load_settings
from storage import ConversationStore
from vk_client import VKApiError, VKClient

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("neiroburo_vk_bot")


def run_bot() -> None:
    """Initialize components and run the VK Bots Long Poll loop."""
    settings = load_settings()
    store = ConversationStore(db_path=settings.state_db_path)
    vk = VKClient(
        token=settings.vk_token,
        group_id=settings.vk_group_id,
        api_version=settings.vk_api_version,
    )
    ai = AIAdvisor(
        api_key=settings.openai_api_key,
        base_url=settings.openai_base_url,
        model=settings.openai_model,
        gigachat_auth_key=settings.gigachat_auth_key,
        gigachat_scope=settings.gigachat_scope,
        gigachat_model=settings.gigachat_model,
    )
    engine = BotEngine(
        vk_client=vk,
        ai_advisor=ai,
        store=store,
        admin_vk_id=settings.admin_vk_id,
        max_history_messages=settings.max_history_messages,
    )

    if settings.gigachat_auth_key:
        logger.info("Using GigaChat API (model=%s, scope=%s)", settings.gigachat_model, settings.gigachat_scope)
    elif settings.openai_api_key:
        logger.info("Using OpenAI-compatible API (model=%s, base_url=%s)", settings.openai_model, settings.openai_base_url)
    else:
        logger.warning("No AI credentials set; running in guided fallback brief mode.")

    logger.info("Starting Neiroburo VK bot for group_id=%s", settings.vk_group_id)

    server_data = vk.get_long_poll_server()
    server = str(server_data["server"])
    key = str(server_data["key"])
    ts = str(server_data["ts"])

    while True:
        try:
            response = vk.poll_long_poll(server=server, key=key, ts=ts, wait=25)
            failed = response.get("failed")
            if failed == 1:
                ts = str(response["ts"])
                continue
            if failed in (2, 3):
                logger.info("Long Poll session expired (failed=%s); refreshing credentials.", failed)
                server_data = vk.get_long_poll_server()
                server = str(server_data["server"])
                key = str(server_data["key"])
                ts = str(server_data["ts"])
                continue

            ts = str(response.get("ts", ts))
            for update in response.get("updates", []):
                if update.get("type") == "message_new":
                    engine.handle_message(
                        event_obj=update.get("object", {}),
                        event_id=update.get("event_id"),
                    )
        except VKApiError as exc:
            logger.error("VK Long Poll error: %s", exc)
            time.sleep(5)
            try:
                server_data = vk.get_long_poll_server()
                server = str(server_data["server"])
                key = str(server_data["key"])
                ts = str(server_data["ts"])
            except VKApiError as refresh_exc:
                logger.error("Failed to refresh Long Poll server: %s", refresh_exc)
                time.sleep(10)
        except Exception:  # pragma: no cover - top-level safety net
            logger.exception("Unexpected error in Long Poll loop")
            time.sleep(5)


if __name__ == "__main__":
    run_bot()
