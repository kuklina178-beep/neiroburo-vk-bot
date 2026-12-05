"""AI consultant and structured fallback brief collector for Neiroburo."""

from __future__ import annotations

import logging
from typing import Dict, List, Tuple

from http_client import HttpError, post_json
from storage import UserSession

logger = logging.getLogger(__name__)

LEAD_TOKEN = "[LEAD_READY]"
HANDOFF_TOKEN = "[HANDOFF]"

SYSTEM_PROMPT = """Ты — вежливый, живой и умный ИИ-консультант студии «НЕЙРОБЮРО» (сообщество ВКонтакте).
Твоя задача — помочь клиенту разобраться с услугами и аккуратно собрать короткий бриф для специалиста.

Наши 4 основные услуги:
1. Чат-боты для бизнеса — боты для ВК и Telegram, автоворонки, приём заявок, запись клиентов, ответы на частые вопросы, ИИ-ассистенты.
2. Нейро-песня на заказ — уникальная песня с голосом и музыкой под повод: день рождения, свадьба, признание, подарок близким, корпоратив или бизнес-бренд.
3. Дизайн соцсетей — оформление групп ВК под ключ: обложки (десктоп и мобильная), меню, аватар, баннеры, карточки услуг в едином стиле.
4. Обучение ИИ — индивидуальное обучение или разбор под задачи клиента: работа с нейросетями для текстов, изображений, песен и автоматизации.

Правила общения:
- Пиши по-русски, дружелюбно, кратко и по делу (обычно 2–5 предложений). Без канцелярита и навязчивости.
- За один раз задавай не больше 1–2 уточняющих вопросов.
- Не придумывай фиксированные цены. Если клиент спрашивает стоимость или сроки, объясни, что итог зависит от объёма и деталей задачи, и задай 1–2 вопроса для точной оценки.
- Для «Чат-ботов» узнай: какая площадка нужна (ВК/Telegram) и что бот должен делать (заявки, ответы, запись, продажа).
- Для «Нейро-песни» узнай: для кого и по какому поводу песня, какие важные детали/имена/истории стоит включить, и какое настроение или жанр хочется.
- Для «Дизайна соцсетей» узнай: какая ниша/тематика сообщества и что именно нужно оформить (вся группа под ключ или отдельные элементы).
- Для «Обучения ИИ» узнай: какой сейчас уровень опыта и какую главную задачу хочется научиться решать с помощью ИИ.
- Когда понял услугу и собрал хотя бы 2 ключевые детали брифа (задача/повод + пожелания/контекст), кратко резюмируй заявку для клиента, напиши, что передаёшь её специалисту «Нейробюро» для точного расчёта и старта, и добавь в самый конец ответа ровно токен [LEAD_READY] (без объяснения самого токена).
- Если клиент просит живого специалиста, жалуется, просит сложный нестандартный проект или хочет созвониться — ответь доброжелательно, что подключаешь специалиста, и добавь в самый конец ответа токен [HANDOFF].
"""

_SERVICE_QUESTIONS: Dict[str, Tuple[str, str, str]] = {
    "Чат-боты": (
        "Отличный выбор! Подскажите, для какой площадки нужен бот (ВКонтакте, Telegram или обе) и какую главную задачу он должен решать (заявки, запись клиентов, ответы на вопросы, продажи)?",
        "Понял задачу! Есть ли пожелания по срокам запуска или интеграциям (например, уведомления в личку, CRM, рассылки)?",
        "Спасибо, бриф по чат-боту собран! Я уже передаю заявку специалисту «Нейробюро» — он изучит детали и скоро напишет вам с оценкой и вариантами запуска.",
    ),
    "Нейро-песня": (
        "Здорово, с радостью поможем сделать песню! Для кого она и к какому поводу (день рождения, свадьба, подарок, бренд)?",
        "Какие имена, важные факты или эмоции хочется обязательно упомянуть в тексте, и какой жанр/настроение ближе (поп, рок, лирика, шансон, рэп)?",
        "Прекрасные детали! Я зафиксировал всё для вашей песни и передаю заявку специалисту «Нейробюро» — он скоро вернётся с деталями по созданию трека.",
    ),
    "Дизайн соцсетей": (
        "Поможем оформить группу так, чтобы она сразу цепляла! Расскажите, какая у вас ниша/тематика сообщества и нужно ли полное оформление под ключ или отдельные элементы (обложка, меню, карточки)?",
        "Есть ли уже логотип, фирменные цвета или примеры стиля, которые вам нравятся?",
        "Отлично, всю вводную информацию по дизайну записал! Передаю заявку специалисту «Нейробюро» — он скоро свяжется с вами для расчёта и обсуждения макета.",
    ),
    "Обучение": (
        "Обучение ИИ — отличное вложение! Подскажите, какой у вас сейчас опыт с нейросетями и чему в первую очередь хочется научиться (тексты, картинки, музыка, боты или всё комплексно)?",
        "В каком формате вам комфортнее: разовая консультация под вашу задачу или пошаговое сопровождение?",
        "Спасибо! Я сохранил ваш запрос на обучение и передаю его специалисту «Нейробюро» — он скоро напишет вам и предложит удобный формат.",
    ),
}

_DEFAULT_QUESTIONS = (
    "С удовольствием помогу! Подскажите, какая из услуг «Нейробюро» вам сейчас ближе: чат-боты, нейро-песня на заказ, дизайн соцсетей или обучение ИИ?",
    "Расскажите в двух словах о вашей задаче или поводе, чтобы я передал специалисту точный запрос.",
    "Спасибо за детали! Я передаю ваш запрос специалисту «Нейробюро», и он скоро ответит вам лично.",
)


class FallbackBriefAdvisor:
    """Deterministic multi-step brief collector used when LLM API is unavailable."""

    def generate_reply(self, session: UserSession, user_text: str) -> str:
        """Return the next brief question or finalize the lead with [LEAD_READY]."""
        service = session.selected_service or self._detect_service(user_text)
        if service:
            session.selected_service = service

        prompts = _SERVICE_QUESTIONS.get(service, _DEFAULT_QUESTIONS)
        step = session.fallback_step
        if step <= 0:
            session.fallback_step = 1
            return prompts[0]
        if step == 1:
            session.fallback_step = 2
            return prompts[1]

        session.fallback_step = 3
        return f"{prompts[2]} {LEAD_TOKEN}"

    @staticmethod
    def _detect_service(text: str) -> str:
        low = text.lower()
        if any(word in low for word in ("бот", "автоворон", "vk", "tg", "телеграм")):
            return "Чат-боты"
        if any(word in low for word in ("песн", "трек", "музык", "поздравлен")):
            return "Нейро-песня"
        if any(word in low for word in ("дизайн", "облож", "оформлен", "аватар", "меню")):
            return "Дизайн соцсетей"
        if any(word in low for word in ("обуч", "курс", "науч", "урок", "консультац")):
            return "Обучение"
        return ""


class AIAdvisor:
    """Generates replies via an OpenAI-compatible Chat Completions endpoint."""

    def __init__(
        self,
        api_key: str = "",
        base_url: str = "https://api.openai.com/v1",
        model: str = "gpt-4o-mini",
    ) -> None:
        self.api_key = api_key.strip()
        self.base_url = base_url.strip().rstrip("/") or "https://api.openai.com/v1"
        self.model = model.strip() or "gpt-4o-mini"
        self.fallback = FallbackBriefAdvisor()

    def generate_reply(self, session: UserSession, user_text: str, user_name: str = "") -> str:
        """Generate an assistant response for the user's message."""
        if not self.api_key:
            return self.fallback.generate_reply(session, user_text)

        messages = self._build_messages(session, user_text, user_name)
        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": 0.5,
            "max_tokens": 450,
        }
        headers = {"Authorization": f"Bearer {self.api_key}"}

        try:
            response = post_json(f"{self.base_url}/chat/completions", payload=payload, headers=headers)
            choices = response.get("choices")
            if isinstance(choices, list) and choices:
                content = choices[0].get("message", {}).get("content", "")
                if isinstance(content, str) and content.strip():
                    return content.strip()
        except (HttpError, AttributeError, TypeError, KeyError) as exc:
            logger.warning("AI endpoint failed, falling back to guided brief: %s", exc)

        return self.fallback.generate_reply(session, user_text)

    @staticmethod
    def _build_messages(session: UserSession, user_text: str, user_name: str) -> List[Dict[str, str]]:
        system_parts = [SYSTEM_PROMPT.strip()]
        if user_name:
            system_parts.append(f"Имя собеседника в ВК: {user_name}.")
        if session.selected_service:
            system_parts.append(f"Клиент уже выбрал направление: {session.selected_service}.")

        messages: List[Dict[str, str]] = [{"role": "system", "content": "\n\n".join(system_parts)}]
        for item in session.history:
            role = item.get("role")
            content = item.get("content")
            if role in ("user", "assistant") and isinstance(content, str) and content.strip():
                messages.append({"role": role, "content": content})
        messages.append({"role": "user", "content": user_text})
        return messages
