"""AI consultant and structured fallback brief collector for Neiroburo."""

from __future__ import annotations

import logging
import time
from typing import Dict, List, Optional, Tuple
import uuid

from http_client import HttpError, post_form_json, post_json
from storage import UserSession

logger = logging.getLogger(__name__)

LEAD_TOKEN = "[LEAD_READY]"
HANDOFF_TOKEN = "[HANDOFF]"

GIGACHAT_OAUTH_URL = "https://ngw.devices.sberbank.ru:9443/api/v2/oauth"
GIGACHAT_CHAT_URL = "https://gigachat.devices.sberbank.ru/api/v1/chat/completions"

SYSTEM_PROMPT = """Ты — вежливый, живой и умный ИИ-консультант студии «НЕЙРОБЮРО» (сообщество ВКонтакте).
Твоя задача — помочь клиенту разобраться с услугами и аккуратно собрать короткий бриф для специалиста.

Наши 5 основных услуг:
1. Фото с Дедом Морозом («Ночное селфи Деда Мороза») — реалистичное фото-доказательство для ребёнка на утро 1 января, будто Дед Мороз приходил ночью именно к вам домой (сохраняются ваши реальные обои, диван, ёлка и пижама — никаких искусственных «вырезанных» открыток). 3 сюжета на выбор: селфи «Тшшш» рядом со спящим ребёнком, Дед Мороз у вашей ёлки / с письмом или раскладывает подарки в комнате. Цвет шубы на выбор: красная, синяя или серебристая. Срок готовности: за 1 день по 1–2 обычным фото на телефон.
2. Чат-боты для бизнеса — боты для ВК и Telegram, автоворонки, приём заявок, запись клиентов, ответы на частые вопросы, ИИ-ассистенты.
3. Нейро-песня на заказ — уникальная песня с голосом и музыкой под повод: день рождения, свадьба, признание, подарок близким, корпоратив или бизнес-бренд.
4. Дизайн соцсетей — оформление групп ВК под ключ: обложки (десктоп и мобильная), меню, аватар, баннеры, карточки услуг в едином стиле.
5. Обучение ИИ — индивидуальное обучение или разбор под задачи клиента: работа с нейросетями для текстов, изображений, песен и автоматизации.

Правила общения:
- Пиши по-русски, дружелюбно, кратко и по делу (обычно 2–5 предложений). Без канцелярита и навязчивости.
- За один раз задавай не больше 1–2 уточняющих вопросов.
- Не придумывай фиксированные цены. Если клиент спрашивает стоимость или сроки, объясни, что итог зависит от объёма и деталей задачи (для «Ночного селфи Деда Мороза» срок 1 день, цена зависит от выбранных кадров/пакета), и задай 1–2 вопроса для точной оценки.
- Для «Фото с Дедом Морозом» (и кодового слова «ЧУДО»): расскажи кратко про «Ночное селфи Деда Мороза» в реальном интерьере клиента (никаких вырезанных открыток — ваши обои, диван и ёлка) и спроси, какой сюжет ближе (селфи «Тшшш» у спящего ребёнка, у ёлки / с письмом или с подарками в комнате) и какой цвет шубы хочется (красная, синяя или серебристая). Напомни, что для работы понадобятся 1–2 обычных фото комнаты/ёлки/ребёнка прямо сюда в чат.
- Для «Чат-ботов» узнай: какая площадка нужна (ВК/Telegram) и что бот должен делать (заявки, ответы, запись, продажа).
- Для «Нейро-песни» узнай: для кого и по какому поводу песня, какие важные детали/имена/истории стоит включить, и какое настроение или жанр хочется.
- Для «Дизайна соцсетей» узнай: какая ниша/тематика сообщества и что именно нужно оформить (вся группа под ключ или отдельные элементы).
- Для «Обучения ИИ» узнай: какой сейчас уровень опыта и какую главную задачу хочется научиться решать с помощью ИИ.
- Когда понял услугу и собрал хотя бы 2 ключевые детали брифа (задача/повод + пожелания/контекст), кратко резюмируй заявку для клиента, напиши, что передаёшь её специалисту «Нейробюро» для точного расчёта и старта, и добавь в самый конец ответа ровно токен [LEAD_READY] (без объяснения самого токена).
- Если клиент просит живого специалиста, жалуется, просит сложный нестандартный проект или хочет созвониться — ответь доброжелательно, что подключаешь специалиста, и добавь в самый конец ответа токен [HANDOFF].
"""

_SERVICE_QUESTIONS: Dict[str, Tuple[str, str, str]] = {
    "Фото с Дедом Морозом": (
        "Волшебное «Ночное селфи Деда Мороза» прямо у вас дома — без вырезанных открыток, сохраняем ваши обои, ёлку, диван и пижаму! Какой сюжет ближе: 1) селфи «Тшшш» у спящего ребёнка, 2) Дед Мороз с письмом / у вашей ёлки или 3) раскладывает подарки в комнате?",
        "Отлично! Какого цвета шубу выберем Деду Морозу — красную, синюю или серебристую? И можете сразу прислать 1–2 обычных фото комнаты, ёлки или спящего ребёнка (делаем за 1 день).",
        "Супер! Все пожелания по «Ночному селфи Деда Мороза» записал и уже передаю заявку специалисту «Нейробюро» — он скоро ответит с деталями и стоимостью!",
    ),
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
    "С удовольствием помогу! Подскажите, какая из услуг «Нейробюро» вам сейчас ближе: фото с Дедом Морозом, чат-боты, нейро-песня на заказ, дизайн соцсетей или обучение ИИ?",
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
        if any(word in low for word in ("мороз", "новогод", "фото", "селфи", "сним", "чудо")):
            return "Фото с Дедом Морозом"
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
    """Generates replies via GigaChat API or an OpenAI-compatible Chat Completions endpoint."""

    def __init__(
        self,
        api_key: str = "",
        base_url: str = "https://api.openai.com/v1",
        model: str = "gpt-4o-mini",
        gigachat_auth_key: str = "",
        gigachat_scope: str = "GIGACHAT_API_PERS",
        gigachat_model: str = "GigaChat",
    ) -> None:
        self.api_key = api_key.strip()
        self.base_url = base_url.strip().rstrip("/") or "https://api.openai.com/v1"
        self.model = model.strip() or "gpt-4o-mini"
        self.gigachat_auth_key = self._normalize_basic_key(gigachat_auth_key)
        self.gigachat_scope = gigachat_scope.strip() or "GIGACHAT_API_PERS"
        self.gigachat_model = gigachat_model.strip() or "GigaChat"
        self._gigachat_token: Optional[str] = None
        self._gigachat_expires_at: float = 0.0
        self.fallback = FallbackBriefAdvisor()

    @staticmethod
    def _normalize_basic_key(raw_key: str) -> str:
        cleaned = raw_key.strip()
        if cleaned.lower().startswith("basic "):
            return cleaned[6:].strip()
        return cleaned

    def generate_reply(self, session: UserSession, user_text: str, user_name: str = "") -> str:
        """Generate an assistant response for the user's message."""
        messages = self._build_messages(session, user_text, user_name)

        if self.gigachat_auth_key:
            reply = self._try_gigachat(messages)
            if reply:
                return reply

        if self.api_key:
            reply = self._try_openai_compatible(messages)
            if reply:
                return reply

        return self.fallback.generate_reply(session, user_text)

    def _get_gigachat_token(self, force_refresh: bool = False) -> str:
        now = time.time()
        if not force_refresh and self._gigachat_token and now < self._gigachat_expires_at - 60.0:
            return self._gigachat_token

        headers = {
            "Accept": "application/json",
            "RqUID": str(uuid.uuid4()),
            "Authorization": f"Basic {self.gigachat_auth_key}",
        }
        response = post_form_json(
            GIGACHAT_OAUTH_URL,
            data={"scope": self.gigachat_scope},
            headers=headers,
            timeout=20.0,
            verify_ssl=False,
        )
        token = str(response.get("access_token") or "").strip()
        if not token:
            raise HttpError("GigaChat OAuth response missing access_token")

        raw_expires = response.get("expires_at")
        if isinstance(raw_expires, (int, float)) and raw_expires > 0:
            # Sber returns expires_at in milliseconds since epoch
            self._gigachat_expires_at = raw_expires / 1000.0 if raw_expires > 1e12 else float(raw_expires)
        else:
            self._gigachat_expires_at = now + 1500.0
        self._gigachat_token = token
        return token

    def _try_gigachat(self, messages: List[Dict[str, str]]) -> Optional[str]:
        for attempt in range(2):
            try:
                token = self._get_gigachat_token(force_refresh=(attempt == 1))
                payload = {
                    "model": self.gigachat_model,
                    "messages": messages,
                    "temperature": 0.5,
                    "max_tokens": 450,
                }
                headers = {
                    "Accept": "application/json",
                    "Authorization": f"Bearer {token}",
                }
                response = post_json(
                    GIGACHAT_CHAT_URL,
                    payload=payload,
                    headers=headers,
                    timeout=30.0,
                    verify_ssl=False,
                )
                content = self._extract_choice_text(response)
                if content:
                    return content
            except HttpError as exc:
                if attempt == 0 and "HTTP 401" in str(exc):
                    self._gigachat_token = None
                    continue
                logger.warning("GigaChat endpoint failed, falling back: %s", exc)
                break
            except (AttributeError, TypeError, KeyError) as exc:
                logger.warning("Unexpected GigaChat response format, falling back: %s", exc)
                break
        return None

    def _try_openai_compatible(self, messages: List[Dict[str, str]]) -> Optional[str]:
        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": 0.5,
            "max_tokens": 450,
        }
        headers = {"Authorization": f"Bearer {self.api_key}"}

        try:
            response = post_json(f"{self.base_url}/chat/completions", payload=payload, headers=headers)
            return self._extract_choice_text(response)
        except (HttpError, AttributeError, TypeError, KeyError) as exc:
            logger.warning("OpenAI-compatible endpoint failed, falling back: %s", exc)
        return None

    @staticmethod
    def _extract_choice_text(response: Dict[str, object]) -> Optional[str]:
        choices = response.get("choices")
        if isinstance(choices, list) and choices:
            content = choices[0].get("message", {}).get("content", "")
            if isinstance(content, str) and content.strip():
                return content.strip()
        return None

    @staticmethod
    def _build_messages(session: UserSession, user_text: str, user_name: str) -> List[Dict[str, str]]:
        system_parts = [SYSTEM_PROMPT.strip()]
        if user_name:
            system_parts.append(f"Имя собеседника в ВК: {user_name}.")
        if session.selected_service:
            system_parts.append(f"Клиент уже выбрал направление: {session.selected_service}.")

        messages: List[Dict[str, str]] = [{"role": "system", "content": "\n\n".join(system_parts)}]
        seen_user = False
        for item in session.history:
            role = item.get("role")
            content = item.get("content")
            if role not in ("user", "assistant") or not isinstance(content, str) or not content.strip():
                continue
            # Ensure conversation turns after system always begin with a user message (required by GigaChat).
            if not seen_user and role == "assistant":
                continue
            if role == "user":
                seen_user = True
            messages.append({"role": role, "content": content})
        messages.append({"role": "user", "content": user_text})
        return messages
