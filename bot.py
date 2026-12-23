import os
import io
import re
import time
import html
import json
import asyncio
import aiohttp
import subprocess
import tempfile
import imageio_ffmpeg
from aiogram import Bot, Dispatcher, types
from aiogram.enums import ParseMode
from aiogram.client.default import DefaultBotProperties
from aiogram.filters import CommandStart
from aiohttp import web

# Берем ключи из настроек Render (Environment Variables)
TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN")
DIFY_API_KEY = os.getenv("DIFY_API_KEY")

# ID администратора (из Render или запасной вариант)
ADMIN_ID_RAW = os.getenv("ADMIN_ID", "1162107284")
ADMIN_ID = int(ADMIN_ID_RAW) if ADMIN_ID_RAW and str(ADMIN_ID_RAW).isdigit() else 1162107284

# 1. Создаем бота и диспетчер
bot = Bot(token=TELEGRAM_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
dp = Dispatcher()

# Память для диалогов и последнего ответа (для контекста гайдов)
user_conversations = {}
user_last_bot_answer = {}

# Файл для сохранения базы подписчиков
SUBSCRIBERS_FILE = "subscribers.json"
SUBSCRIBERS_DAYS = 25
SUBSCRIBERS_TTL = SUBSCRIBERS_DAYS * 24 * 60 * 60  # 25 дней в секундах

# База подписчиков: user_id (str) -> dict
subscribers = {}

# Кого уже уведомляли
started_notified = set()
notified_new_users = set()

# Ключевые слова для этапа 3
HANDOFF_KEYWORDS = [
    "руководител", "менеджер", "позвони", "перезвон", "связь", "связаться",
    "заказ", "оформить", "купить", "цена", "стоимость", "сколько стоит",
    "консультац", "договор", "счет", "оплата", "встреч", "созвон"
]
PHONE_REGEX = re.compile(r"(\+?\d[\d\s\-\(\)]{7,}\d)")
EMAIL_REGEX = re.compile(r"[\w\.-]+@[\w\.-]+\.\w+")

# Бесплатные гайды (тёплое оформление, без blockquote и без ссылок)
GUIDES = {
    "1": {
        "title": "Гайд по созданию сайтов",
        "keywords": ["1", "сайт", "лендинг", "интернет-магазин", "магазин", "свадеб"],
        "text": (
            "🌐 <b>ГАЙД: С чего начать создание сайта</b>\n"
            "🧡━━━━━━━━━━━━━━━🧡\n"
            "✨ Чтобы сайт приносил заявки, а не просто «существовал в интернете», важно пройти 4 ключевых шага 👇\n\n"
            "🎯 <b>1. Цель и тип сайта</b>\n"
            "🔥 <i>От цели зависит всё: структура, дизайн и бюджет.</i>\n"
            "🌟 <b>Лендинг</b> — быстрая заявка на одну услугу.\n"
            "🌟 <b>Многостраничник</b> — несколько услуг и солидный имидж.\n"
            "🌟 <b>Интернет-магазин</b> — продажа товаров онлайн.\n\n"
            "🧩 <b>2. Структура</b>\n"
            "Рабочая схема, которая ведёт к заявке:\n"
            "<code>Главная → Услуги → Цены → Кейсы → Отзывы → Контакты</code>\n"
            "📈 Чем проще найти ответ и оставить заявку — тем выше конверсия\n\n"
            "✍️ <b>3. Контент</b>\n"
            "Подготовьте заранее, чтобы ускорить запуск в 2–3 раза:\n"
            "🧡 описание услуг простыми словами;\n"
            "🧡 5–10 примеров работ;\n"
            "🧡 ответы на частые вопросы;\n"
            "🧡 фото/логотип.\n\n"
            "⚡ <b>4. Техника и заявки</b>\n"
            "☀️ быстрая загрузка (особенно на мобильных);\n"
            "☀️ кнопки/форма связи на каждом экране;\n"
            "☀️ уведомления о заявках туда, где вы реально читаете (Telegram/почта).\n\n"
            "🔥 <b>Частая ошибка:</b> <i>красивый дизайн без понятной структуры и призыва к действию.</i>\n\n"
            "👉 <b>Какой этап у вас сейчас?</b> Только идея или уже есть структура? Напишите мне — подскажу оптимальный вариант под вашу задачу! 💛"
        )
    },
    "2": {
        "title": "Гайд по ИИ-ботам и автоматизации",
        "keywords": ["2", "бот", "ии", "нейросет", "автоматизац"],
        "text": (
            "🤖 <b>ГАЙД: ИИ-боты и автоматизация в бизнесе</b>\n"
            "🧡━━━━━━━━━━━━━━━🧡\n"
            "✨ ИИ-ассистент в Telegram или на сайте закрывает рутину и не даёт терять клиентов 24/7, даже когда вы заняты 🕒\n\n"
            "💡 <b>Где бот реально экономит время:</b>\n"
            "🌟 <b>Консультация 24/7</b> — отвечает на вопросы, пока вы спите.\n"
            "🌟 <b>Сбор заявок</b> — сам узнаёт имя, телефон и удобное время.\n"
            "🌟 <b>Полезные материалы</b> — гайды, прайсы и условия в пару кликов.\n"
            "🌟 <b>Подогрев клиента</b> — ведёт диалог до связи с руководителем.\n\n"
            "🛠️ <b>Из чего состоит запуск:</b>\n"
            "☀️ <code>1. Сценарий + база знаний (что бот знает и умеет)</code>\n"
            "☀️ <code>2. Подключение ИИ-модели и логики диалога</code>\n"
            "☀️ <code>3. Интеграция с Telegram/сайтом + уведомления менеджеру</code>\n\n"
            "🔥 <b>Главная ошибка:</b> <i>делать «просто отвечалку». Сильный бот — это воронка: приветствие → польза/гайд → задача → контакт.</i>\n\n"
            "🚀 <b>Хотите понять, что автоматизировать первым?</b> Напишите, чем занимаетесь — предложу простой и быстрый старт! 💛"
        )
    },
    "3": {
        "title": "Гайд по рекламе и расчёту окупаемости",
        "keywords": [
            "3", "реклам", "продвижен", "трафик", "маркетинг",
            "окупаем", "расчет", "расчёт", "бюджет", "cpl", "ctr"
        ],
        "text": (
            "🚀 <b>ГАЙД: Реклама и расчёт окупаемости без слива бюджета</b>\n"
            "🧡━━━━━━━━━━━━━━━🧡\n"
            "✨ Чтобы реклама окупалась, недостаточно «запустить объявление». Держите 3 тёплые опоры 📊\n\n"
            "🎯 <b>1. Оффер (предложение)</b>\n"
            "🔥 <i>Люди кликают не на «услуги», а на решение своей проблемы.</i>\n"
            "🌟 «Сайт под ключ за 7 дней»\n"
            "🌟 «Бесплатный разбор вашей идеи»\n"
            "🌟 «Гайд + консультация бесплатно»\n\n"
            "🌀 <b>2. Воронка</b>\n"
            "☀️ <code>Реклама → Понятный блок на сайте → Быстрый контакт (чат/кнопка)</code>\n"
            "Если после клика человек не понимает, что делать дальше — бюджет сгорает 🔥\n\n"
            "📈 <b>3. Метрики и окупаемость</b>\n"
            "🌟 <b>CTR</b> — цепляет ли объявление.\n"
            "🌟 <b>CPL</b> — стоимость одного контакта/заявки.\n"
            "🌟 <b>Конверсия</b> — сколько заявок доходит до цели.\n"
            "🌟 <b>Окупаемость (ROMI)</b> — сколько дохода приносит каждый вложенный рубль.\n\n"
            "🔥 <b>Частая ошибка:</b> <i>менять всё сразу. Тестируйте по одному элементу: заголовок → оффер → кнопку.</i>\n\n"
            "👉 <b>Планируете рекламу с нуля или хотите перезапустить текущую?</b> Напишите, что уже пробовали — дам пару практических идей! 💛"
        )
    },
}

ADMIN_TO_GUEST_ACTIONS = [
    "предложи", "напиши", "скажи", "передай", "отправь", "ответь", "сообщи",
    "дай", "сделай предложение", "скидк", "предложить"
]
ADMIN_TO_GUEST_TARGETS = [
    "гост", "клиент", "пользовател", "собеседник", "ему"
]


def load_subscribers():
    global subscribers
    try:
        if os.path.exists(SUBSCRIBERS_FILE):
            with open(SUBSCRIBERS_FILE, "r", encoding="utf-8") as f:
                subscribers = json.load(f)
    except Exception as e:
        print("Ошибка загрузки subscribers.json:", e)
        subscribers = {}


def save_subscribers():
    try:
        with open(SUBSCRIBERS_FILE, "w", encoding="utf-8") as f:
            json.dump(subscribers, f, ensure_ascii=False, indent=2)
    except Exception as e:
        print("Ошибка сохранения subscribers.json:", e)


def extract_name_and_contact(text: str):
    if not text:
        return "", ""

    contact = ""
    name = ""

    phone_match = PHONE_REGEX.search(text)
    email_match = EMAIL_REGEX.search(text)

    if phone_match:
        contact = phone_match.group(1).strip()
    elif email_match:
        contact = email_match.group(1).strip()

    rest = text
    if phone_match:
        rest = rest.replace(phone_match.group(0), " ")
    if email_match:
        rest = rest.replace(email_match.group(0), " ")

    rest = re.sub(r"[^\w\s\-]", " ", rest, flags=re.UNICODE)
    words = [w.strip() for w in rest.split() if w.strip()]

    stop_words = {
        "да", "нет", "хорошо", "вот", "мой", "номер", "телефон", "зовут",
        "меня", "это", "пожалуйста", "спасибо", "хочу", "сайт", "нужен", "нужно"
    }

    for w in words:
        if w.lower() not in stop_words and len(w) >= 2:
            if w[0].isupper() or w.isalpha():
                name = w.capitalize()
                break

    return name, contact


def upsert_subscriber(user_obj: types.User, text: str = "", stage_info: str = ""):
    uid = str(user_obj.id)
    now = time.time()

    record = subscribers.get(uid, {
        "id": uid,
        "first_seen": now,
        "full_name": user_obj.full_name,
        "username": user_obj.username or "",
        "lead_name": "",
        "contact": "",
        "stage": "",
        "last_msg": ""
    })

    record["full_name"] = user_obj.full_name
    record["username"] = user_obj.username or ""
    record["last_seen"] = now

    if text:
        record["last_msg"] = text[:500]
        name, contact = extract_name_and_contact(text)
        if name:
            record["lead_name"] = name
        if contact:
            record["contact"] = contact

    if stage_info:
        record["stage"] = stage_info

    subscribers[uid] = record
    save_subscribers()
    return record


def get_active_subscribers(days: int = SUBSCRIBERS_DAYS):
    now = time.time()
    ttl = days * 24 * 60 * 60
    result = []
    for uid, rec in subscribers.items():
        if now - rec.get("last_seen", 0) <= ttl:
            result.append(rec)
    result.sort(key=lambda x: x.get("last_seen", 0), reverse=True)
    return result


def format_subscribers_report(days: int = SUBSCRIBERS_DAYS):
    active = get_active_subscribers(days)
    if not active:
        return f"📭 За последние {days} дней подписчиков пока нет."

    lines = [f"🧡 <b>Подписчики за {days} дней ({len(active)})</b> 🧡\n"]
    now = time.time()

    for rec in active:
        display_name = rec.get("lead_name") or rec.get("full_name") or "Без имени"
        username = f"@{rec['username']}" if rec.get("username") else "без username"
        uid = rec.get("id", "?")
        last_seen = int(now - rec.get("last_seen", now))
        if last_seen < 3600:
            ago = f"{max(1, last_seen // 60)} мин назад"
        elif last_seen < 86400:
            ago = f"{last_seen // 3600} ч назад"
        else:
            ago = f"{last_seen // 86400} дн назад"

        stage = rec.get("stage") or "—"
        contact = rec.get("contact") or "—"

        lines.append(
            f"🌟 <b>{html.escape(str(display_name))}</b> ({html.escape(username)}, ID: <code>{uid}</code>)\n"
            f"   ⏱ {ago} | 🏷 {html.escape(str(stage))} | 📞 {html.escape(str(contact))}"
        )

    return "\n\n".join(lines)


def is_admin_stats_query(text: str) -> bool:
    if not text:
        return False
    t = text.lower()

    direct_triggers = [
        "статистик", "покажи базу", "покажи польз", "покажи подпис",
        "покажи людей", "покажи народ", "как его зовут", "как зовут",
        "имя подпис", "какие имена", "список подпис", "список польз",
        "лиды", "клиенты в базе"
    ]
    if any(tr in t for tr in direct_triggers):
        return True

    has_count = any(w in t for w in [
        "сколько", "скок", "скока", "число", "количеств", "колво", "кол-во", "кто"
    ])
    has_people = any(w in t for w in [
        "подпис", "народу", "народ", "людей", "человек", "польз",
        "базе", "база", "базу", "лид", "клиент", "юзер", "аудитор"
    ])
    return has_count and has_people


# === АВТО-УКРАШЕНИЕ (ТЁПЛОЕ, БЕЗ КРАСНЫХ ЛИНИЙ BLOCKQUOTE) ===

EMOJI_HAS = re.compile(
    r"[\U0001F300-\U0001FAFF\u2600-\u27BF\u2300-\u23FF\u2B00-\u2BFF\uFE0F]"
)

WARM_EMOJIS = ["🧡", "🔥", "☀️", "✨", "🌟", "💫", "🌅", "🤝", "💛", "🟠"]

TOPIC_EMOJIS = [
    (("сайт", "лендинг", "страниц", "дизайн", "верстк"), "🌐"),
    (("бот", "ии", "нейросет", "автоматизац", "ассистент"), "🤖"),
    (("реклам", "трафик", "продвижен", "маркетинг", "окупаем", "лид"), "📈"),
    (("бонус", "скидк", "цена", "стоимост", "бюджет", "руб", "тариф"), "💰"),
    (("гайд", "пособие", "материал", "подарок"), "🎁"),
    (("телефон", "почт", "связ", "менеджер", "руководител", "позвон", "email"), "📞"),
    (("время", "срок", "быстро", "день", "недел"), "⏱"),
    (("ошибк", "важно", "внимание", "риск"), "🔥"),
    (("вопрос", "ответ", "подскаж", "уточн"), "💡"),
    (("привет", "здравств", "добр"), "👋"),
]

ALLOWED_HTML_TAGS = re.compile(
    r"</?(?:b|strong|i|em|u|ins|s|strike|del|code|pre|a)(?:\s[^>]*)?>",
    re.IGNORECASE
)

PLACEHOLDER_LINK_REGEX = re.compile(
    r"\[[^\]]*(?:ссылк|ссылка|guide_link|link)[^\]]*\]",
    re.IGNORECASE
)


def escape_unsafe_html(text: str) -> str:
    placeholders = {}

    def _repl(match):
        key = f"@@TAG{len(placeholders)}@@"
        placeholders[key] = match.group(0)
        return key

    temp = ALLOWED_HTML_TAGS.sub(_repl, text)
    temp = temp.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    for key, val in placeholders.items():
        temp = temp.replace(key, val)
    return temp


def pick_topic_emoji(text: str, default: str = "✨") -> str:
    lower = text.lower()
    for keys, emoji in TOPIC_EMOJIS:
        if any(k in lower for k in keys):
            return emoji
    return default


def markdown_to_tg_html(text: str) -> str:
    text = re.sub(r"```(.*?)```", lambda m: f"<pre>{m.group(1).strip()}</pre>", text, flags=re.DOTALL)
    text = re.sub(r"`([^`]+)`", r"<code>\1</code>", text)
    text = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", text, flags=re.DOTALL)
    text = re.sub(r"__(.+?)__", r"<b>\1</b>", text, flags=re.DOTALL)
    text = re.sub(r"(?<!\w)\*(?!\s)(.+?)(?<!\s)\*(?!\w)", r"<i>\1</i>", text, flags=re.DOTALL)
    return text


def beautify_ai_response(raw_text: str) -> str:
    if not raw_text:
        return ""

    text = re.sub(r"\[\[STAGE:.*?\]\]", "", raw_text, flags=re.DOTALL | re.IGNORECASE).strip()
    text = PLACEHOLDER_LINK_REGEX.sub("", text)

    # Возвращаем нормальные теги, если Dify прислал &lt;b&gt;
    text = html.unescape(text)

    # Убираем blockquote / цитаты, чтобы не было красных линий
    text = re.sub(r"</?blockquote[^>]*>", "", text, flags=re.IGNORECASE)
    text = re.sub(r"(?m)^\s*>\s?", "", text)

    if not text:
        return ""

    text = escape_unsafe_html(text)
    text = markdown_to_tg_html(text)

    lines = text.split("\n")
    out_lines = []
    num_map = {1: "1️⃣", 2: "2️⃣", 3: "3️⃣", 4: "4️⃣", 5: "5️⃣", 6: "6️⃣", 7: "7️⃣", 8: "8️⃣", 9: "9️⃣"}

    for line in lines:
        stripped = line.strip()
        if not stripped:
            out_lines.append("")
            continue

        if stripped in ("---", "***", "___", "==="):
            out_lines.append("🧡━━━━━━━━━━━━━━━🧡")
            continue

        m_num = re.match(r"^(\d+)[\.\)]\s+(.*)$", stripped)
        if m_num:
            n = int(m_num.group(1))
            body = m_num.group(2)
            icon = num_map.get(n, "🔹")
            if not EMOJI_HAS.search(body):
                body = f"{pick_topic_emoji(body, '✨')} {body}"
            out_lines.append(f"{icon} {body}")
            continue

        m_bul = re.match(r"^[-*•▪▫]\s+(.*)$", stripped)
        if m_bul:
            body = m_bul.group(1)
            if not EMOJI_HAS.search(body):
                warm = WARM_EMOJIS[len(out_lines) % len(WARM_EMOJIS)]
                body = f"{warm} {body}"
            out_lines.append(body)
            continue

        if len(stripped) < 90 and (
            stripped.endswith(":")
            or re.match(r"^<b>.+</b>$", stripped)
            or stripped.isupper()
        ):
            if not EMOJI_HAS.search(stripped):
                stripped = f"🌟 {stripped}"
            if not re.match(r"^<b>", stripped):
                stripped = f"<b>{stripped}</b>"
            out_lines.append(stripped)
            continue

        if not EMOJI_HAS.search(stripped):
            warm = pick_topic_emoji(stripped, WARM_EMOJIS[len(out_lines) % len(WARM_EMOJIS)])
            stripped = f"{warm} {stripped}"

        lower_s = stripped.lower()
        if any(k in lower_s for k in ("бонус", "бесплатн", "скидк", "важно", "ошибк", "предлаг", "подар")):
            if not stripped.startswith("<b>") and not stripped.startswith("🧡") and not stripped.startswith("🔥"):
                stripped = f"🔥 <b>{stripped}</b>"

        out_lines.append(stripped)

    result = "\n".join(out_lines)
    result = re.sub(r"\n{3,}", "\n\n", result).strip()

    if not EMOJI_HAS.search(result):
        result = f"🧡 {result}"

    if len(result) > 220 and "🧡━━━━━━━━━━━━━━━🧡" not in result:
        parts = result.split("\n\n", 1)
        if len(parts) == 2:
            result = f"{parts[0]}\n🧡━━━━━━━━━━━━━━━🧡\n{parts[1]}"

    return result


def split_long_text(text: str, limit: int = 3800):
    if len(text) <= limit:
        return [text]
    chunks = []
    while len(text) > limit:
        cut = text.rfind("\n\n", 0, limit)
        if cut == -1:
            cut = text.rfind("\n", 0, limit)
        if cut == -1:
            cut = limit
        chunks.append(text[:cut].strip())
        text = text[cut:].strip()
    if text:
        chunks.append(text)
    return chunks


async def safe_reply(message: types.Message, text: str):
    for chunk in split_long_text(text):
        try:
            await message.reply(chunk, parse_mode=ParseMode.HTML)
        except Exception:
            plain = re.sub(r"<[^>]+>", "", chunk)
            await message.reply(plain, parse_mode=None)


async def safe_send(chat_id, text: str):
    for chunk in split_long_text(text):
        try:
            await bot.send_message(chat_id=chat_id, text=chunk, parse_mode=ParseMode.HTML)
        except Exception:
            plain = re.sub(r"<[^>]+>", "", chunk)
            await bot.send_message(chat_id=chat_id, text=plain, parse_mode=None)


async def get_weather_text(text: str) -> str:
    lower = text.lower()
    location = "Limassol,Cyprus"

    if "кипр" in lower:
        location = "Limassol,Cyprus"
    elif "москв" in lower:
        location = "Moscow"
    elif "питер" in lower or "санкт-петербург" in lower:
        location = "Saint Petersburg"
    else:
        m = re.search(r"(?:в|во)\s+([А-Яа-яA-Za-z\-]+)", text)
        if m:
            location = m.group(1)

    url = f"https://wttr.in/{location}?format=3&lang=ru"
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(url, timeout=aiohttp.ClientTimeout(total=8)) as resp:
                if resp.status == 200:
                    data = await resp.text()
                    return data.strip()
    except Exception as e:
        print("Ошибка получения погоды:", e)
    return ""


async def stream_dify_response(payload, headers):
    answer_text = ""
    conversation_id = ""

    async with aiohttp.ClientSession() as session:
        async with session.post("https://api.dify.ai/v1/chat-messages", json=payload, headers=headers) as response:
            if response.status != 200:
                error_text = await response.text()
                return f"Ошибка Dify (Код {response.status}): {error_text}", ""

            async for line in response.content:
                line_str = line.decode('utf-8').strip()
                if line_str.startswith("data:"):
                    data_str = line_str[5:].strip()
                    if data_str == "[DONE]":
                        break
                    try:
                        data = json.loads(data_str)
                        if data.get("event") in ["message", "agent_message"]:
                            answer_text += data.get("answer", "")
                        if data.get("conversation_id"):
                            conversation_id = data.get("conversation_id")
                    except json.JSONDecodeError:
                        continue
    return answer_text, conversation_id


async def get_last_conversation_id(user_id: str) -> str:
    url = f"https://api.dify.ai/v1/conversations?user={user_id}&limit=1"
    headers = {"Authorization": f"Bearer {DIFY_API_KEY}"}

    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(url, headers=headers) as resp:
                if resp.status == 200:
                    data = await resp.json()
                    items = data.get("data", [])
                    if items:
                        return items[0].get("id", "")
    except Exception as e:
        print("Ошибка восстановления conversation_id:", e)

    return ""


def convert_ogg_to_mp3_sync(ogg_bytes: bytes) -> bytes:
    ffmpeg_exe = imageio_ffmpeg.get_ffmpeg_exe()
    in_path = None
    out_path = None

    try:
        with tempfile.NamedTemporaryFile(suffix=".ogg", delete=False) as in_f:
            in_f.write(ogg_bytes)
            in_path = in_f.name

        out_path = in_path.replace(".ogg", ".mp3")

        subprocess.run(
            [ffmpeg_exe, "-y", "-i", in_path, "-vn", "-ar", "16000", "-ac", "1", out_path],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

        with open(out_path, "rb") as f:
            return f.read()
    finally:
        if in_path and os.path.exists(in_path):
            os.remove(in_path)
        if out_path and os.path.exists(out_path):
            os.remove(out_path)


async def convert_ogg_to_mp3(ogg_bytes: bytes) -> bytes:
    return await asyncio.to_thread(convert_ogg_to_mp3_sync, ogg_bytes)


async def upload_to_dify(file_bytes: bytes, filename: str, mime_type: str, user_id: str) -> str:
    url = "https://api.dify.ai/v1/files/upload"
    headers = {"Authorization": f"Bearer {DIFY_API_KEY}"}

    form = aiohttp.FormData()
    form.add_field("file", file_bytes, filename=filename, content_type=mime_type)
    form.add_field("user", str(user_id))

    async with aiohttp.ClientSession() as session:
        async with session.post(url, headers=headers, data=form) as resp:
            text = await resp.text()
            if resp.status not in (200, 201):
                raise Exception(f"Ошибка загрузки в Dify ({resp.status}): {text}")
            data = json.loads(text)
            return data["id"]


async def notify_admin(text: str):
    if not ADMIN_ID:
        print("ADMIN_ID не задан! Уведомление не отправлено.")
        return
    try:
        chunks = [text[i:i + 3800] for i in range(0, len(text), 3800)]
        for chunk in chunks:
            try:
                await bot.send_message(chat_id=ADMIN_ID, text=chunk, parse_mode=ParseMode.HTML)
            except Exception:
                await bot.send_message(chat_id=ADMIN_ID, text=chunk, parse_mode=None)
    except Exception as e:
        print(f"Ошибка отправки уведомления админу: {e}")


def classify_stage(is_first_contact: bool, msg_text: str, stage_info: str) -> str:
    if stage_info:
        return stage_info

    lower_msg = msg_text.lower()
    if PHONE_REGEX.search(msg_text) or EMAIL_REGEX.search(msg_text):
        return "3 | Этап: Связь с руководителем | Контакт: оставлен клиентом"

    if any(k in lower_msg for k in HANDOFF_KEYWORDS):
        return "3 | Этап: Связь с руководителем / заявка"

    if is_first_contact:
        return "1 | Этап: Начало переписки"

    return "2 | Этап: Консультация / предложение"


async def send_stage_notification(
    user_obj: types.User,
    user_msg_text: str,
    clean_bot_answer: str,
    stage_info: str
):
    rec = upsert_subscriber(user_obj, user_msg_text, stage_info)

    username = f"@{user_obj.username}" if user_obj.username else "без username"
    lead_name = rec.get("lead_name") or user_obj.full_name
    client_label = f"{html.escape(str(lead_name))} ({html.escape(username)}, ID: <code>{user_obj.id}</code>)"
    client_msg_safe = html.escape(user_msg_text[:1000])
    bot_answer_safe = html.escape(clean_bot_answer[:2000])
    info_lower = stage_info.lower()
    info_safe = html.escape(stage_info)

    if info_lower.startswith("3") or "руководител" in info_lower or "контакт" in info_lower:
        header = "🔥 <b>ЭТАП 3 — ЗАЯВКА / СВЯЗЬ С РУКОВОДИТЕЛЕМ</b>"
    elif info_lower.startswith("2") or "предложение" in info_lower or "консультац" in info_lower:
        header = "📌 <b>ЭТАП 2 — КОНСУЛЬТАЦИЯ / ПРЕДЛОЖЕНИЕ</b>"
    else:
        header = "🟢 <b>ЭТАП 1 — НАЧАЛО ПЕРЕПИСКИ</b>"

    contact_note = f"\n📞 <b>Контакт в базе:</b> {html.escape(rec.get('contact', '—'))}" if rec.get("contact") else ""

    text = (
        f"{header}\n\n"
        f"👤 <b>Клиент:</b> {client_label}{contact_note}\n"
        f"📝 <b>Написал:</b> {client_msg_safe}\n\n"
        f"🏷 <b>Этап:</b> {info_safe}\n\n"
        f"🤖 <b>Ответ Макса:</b>\n{bot_answer_safe}"
    )
    await notify_admin(text)


def build_start_text_for_client():
    return (
        "👋 <b>Здравствуйте! Меня зовут Макс, я ваш ИИ-ассистент.</b>\n"
        "🧡━━━━━━━━━━━━━━━🧡\n"
        "✨ Помогу подобрать услугу, подскажу стоимость и сроки, отвечу на любые вопросы.\n\n"
        "🎁 <b>В подарок у нас есть бесплатные гайды на выбор:</b>\n"
        "1️⃣ 🌐 Гайд по созданию сайтов\n"
        "2️⃣ 🤖 Гайд по ИИ-ботам и автоматизации\n"
        "3️⃣ 🚀 Гайд по рекламе и расчёту окупаемости\n\n"
        "🔥 <b>Специальное предложение для новых клиентов:</b>\n"
        "☀️ <i>А еще помогу запустить <b>бесплатный трафик</b> на ваш сайт и подарю <b>бонус до 10 000 рублей</b> на первый рекламный кабинет! 💰</i>\n\n"
        "👇 <b>С чего начнём?</b>\n"
        "Напишите цифру гайда (1, 2 или 3) — пришлю полный текст прямо сюда, без всяких ссылок! Или просто опишите задачу текстом / голосовым. 💛"
    )


def build_guides_menu_text():
    return (
        "🎁 <b>У нас есть 3 бесплатных гайда — пришлю прямо в чат, без ссылок:</b>\n\n"
        "1️⃣ 🌐 Гайд по созданию сайтов\n"
        "2️⃣ 🤖 Гайд по ИИ-ботам и автоматизации\n"
        "3️⃣ 🚀 Гайд по рекламе и расчёту окупаемости\n\n"
        "✨ Напишите цифру <b>1</b>, <b>2</b> или <b>3</b> — и я сразу отправлю полный текст! 🧡"
    )


@dp.message(CommandStart())
async def cmd_start(message: types.Message):
    user_id = str(message.from_user.id)
    is_admin = (ADMIN_ID is not None and message.from_user.id == ADMIN_ID)

    if is_admin:
        await safe_reply(
            message,
            "👋 <b>Привет, Босс!</b> Я на связи. 🧡\n\n"
            "Команды для тебя:\n"
            "🌟 /stats или /subs — все подписчики за 25 дней\n"
            "🌟 /guest текст — передать предложение последнему гостю\n\n"
            "Также можешь просто спросить: <i>«сколько подписано»</i>, <i>«как его зовут»</i>, <i>«покажи базу»</i>."
        )
        return

    upsert_subscriber(message.from_user, "/start")

    await safe_reply(message, build_start_text_for_client())

    if user_id not in started_notified:
        started_notified.add(user_id)

        username = f"@{message.from_user.username}" if message.from_user.username else "без username"
        payload = ""
        parts = (message.text or "").split(maxsplit=1)
        if len(parts) > 1:
            payload = html.escape(parts[1].strip())

        source_note = f"\n🔗 <b>Источник/метка:</b> <code>{payload}</code>" if payload else ""

        active_count = len(get_active_subscribers(SUBSCRIBERS_DAYS))

        await notify_admin(
            f"🟢 <b>ЭТАП 1 — НОВЫЙ ПОЛЬЗОВАТЕЛЬ ОТКРЫЛ БОТА (Начало переписки)</b>\n\n"
            f"👤 <b>Клиент:</b> {html.escape(message.from_user.full_name)} "
            f"({html.escape(username)}, ID: <code>{message.from_user.id}</code>){source_note}\n"
            f"💬 <b>Действие:</b> нажал(а) «Запустить» (/start)\n"
            f"📊 <b>Всего в базе за {SUBSCRIBERS_DAYS} дней:</b> {active_count}"
        )


@dp.message(lambda m: m.text in ("/stats", "/subs"))
async def cmd_stats(message: types.Message):
    if ADMIN_ID and message.from_user.id == ADMIN_ID:
        await safe_reply(message, format_subscribers_report(SUBSCRIBERS_DAYS))
    else:
        await safe_reply(message, "Команда доступна только руководителю.")


def find_guide_in_text(text: str):
    if not text:
        return None
    t = text.lower()
    for key, guide in GUIDES.items():
        for kw in guide["keywords"]:
            if kw in ("1", "2", "3"):
                continue
            if kw in t:
                return guide
    return None


def is_guide_refusal(text: str) -> bool:
    t = text.lower()
    refusal_triggers = [
        "не просил", "не просила", "не надо", "не нужен", "не нужна", "не нужно",
        "не хочу", "зачем ты", "зачем мне", "зачем вы", "почему ты", "почему вы",
        "хватит", "отстань", "отмени", "без гайда", "не отправляй", "не присылай",
        "не скидывай", "не давай"
    ]
    return any(tr in t for tr in refusal_triggers)


def detect_guide_request(text: str, last_bot_answer: str = ""):
    if not text:
        return None

    if is_guide_refusal(text):
        return None

    t = text.strip().lower()
    t_clean = re.sub(r"[^\w\s]", "", t).strip()
    words = t_clean.split()

    if t_clean in GUIDES:
        return GUIDES[t_clean]

    short_confirmations = {
        "покажи", "давай", "скинь", "отправь", "хочу", "можно", "да", "ок",
        "покажи пожалуйста", "давай покажи", "скинь пожалуйста", "давай скинь",
        "покажи гайд", "скинь гайд", "дай гайд"
    }
    if t_clean in short_confirmations and last_bot_answer:
        last_lower = last_bot_answer.lower()
        if "гайд" in last_lower or "окупаемост" in last_lower or "пособие" in last_lower:
            guide = find_guide_in_text(last_bot_answer)
            if guide:
                return guide
            return "MENU"

    guide_words = ("гайд", "пособие", "инструкц", "руководств", "материал")
    request_words = ("скинь", "дай", "покажи", "пришли", "отправь", "хочу", "можно", "давай", "получить")

    has_guide_word = any(gw in t_clean for gw in guide_words)
    has_request_word = any(rw in words or rw in t_clean for rw in request_words)

    if has_guide_word and (has_request_word or len(words) <= 4):
        for key in GUIDES:
            if key in words:
                return GUIDES[key]

        for key, guide in GUIDES.items():
            for kw in guide["keywords"]:
                if kw in ("1", "2", "3"):
                    continue
                if kw in t_clean:
                    return guide

        if last_bot_answer:
            guide = find_guide_in_text(last_bot_answer)
            if guide:
                return guide

        return "MENU"

    return None


def replace_broken_link_with_guide(clean_answer: str, last_bot_answer: str = ""):
    lower = clean_answer.lower()
    if "ссылк" in lower and ("гайд" in lower or "материал" in lower):
        guide = find_guide_in_text(clean_answer) or find_guide_in_text(last_bot_answer)
        if guide:
            cleaned = re.sub(r"[^\n]*ссылк[^\n]*", "", clean_answer, flags=re.IGNORECASE).strip()
            cleaned = re.sub(r"^\s*[:\-\.]+\s*$", "", cleaned, flags=re.MULTILINE).strip()
            if cleaned:
                return f"{guide['text']}\n\n🧡━━━━━━━━━━━━━━━🧡\n{cleaned}"
            return guide["text"]
    return clean_answer


async def handle_admin_to_guest(message: types.Message, admin_text: str):
    active = get_active_subscribers(SUBSCRIBERS_DAYS)
    if not active:
        await safe_reply(
            message,
            f"⚠️ Сейчас нет активных гостей за последние {SUBSCRIBERS_DAYS} дней, кому можно передать предложение."
        )
        return

    guest_rec = active[0]
    guest_id = str(guest_rec["id"])
    guest_name = guest_rec.get("lead_name") or guest_rec.get("full_name", "Гость")

    guest_conv_id = user_conversations.get(guest_id, "")
    if not guest_conv_id:
        guest_conv_id = await get_last_conversation_id(guest_id)
        if guest_conv_id:
            user_conversations[guest_id] = guest_conv_id

    payload = {
        "inputs": {},
        "query": (
            f"[УКАЗАНИЕ РУКОВОДИТЕЛЯ ДЛЯ КЛИЕНТА]: {admin_text}. "
            "Сформулируй одно короткое вежливое сообщение для этого клиента, "
            "чтобы передать ему это предложение от лица компании. "
            "Не упоминай, что это указание руководителя, просто сделай красивое предложение."
        ),
        "response_mode": "streaming",
        "conversation_id": guest_conv_id,
        "user": guest_id,
    }
    headers = {
        "Authorization": f"Bearer {DIFY_API_KEY}",
        "Content-Type": "application/json",
    }

    try:
        raw_answer, new_conv_id = await stream_dify_response(payload, headers)
        if new_conv_id:
            user_conversations[guest_id] = new_conv_id

        clean_answer = beautify_ai_response(raw_answer)
        clean_answer = replace_broken_link_with_guide(clean_answer, user_last_bot_answer.get(guest_id, ""))

        if not clean_answer:
            await safe_reply(message, "⚠️ Dify не вернул текст для гостя. Попробуй ещё раз.")
            return

        await safe_send(chat_id=guest_id, text=clean_answer)
        user_last_bot_answer[guest_id] = clean_answer

        subscribers[guest_id]["last_seen"] = time.time()
        save_subscribers()

        await notify_admin(
            f"✅ <b>ПРЕДЛОЖЕНИЕ ОТПРАВЛЕНО ГОСТЮ</b>\n\n"
            f"👤 <b>Кому:</b> {html.escape(str(guest_name))} (ID: <code>{guest_id}</code>)\n"
            f"📝 <b>Твоё указание:</b> {html.escape(admin_text)}\n\n"
            f"🤖 <b>Отправлено гостю:</b>\n{html.escape(clean_answer)}"
        )

    except Exception as e:
        await safe_reply(message, f"Ошибка при отправке гостю: {e}")


@dp.message()
async def handle_message(message: types.Message):
    if message.text and message.text.startswith("/"):
        if message.text.startswith("/guest") and ADMIN_ID and message.from_user.id == ADMIN_ID:
            admin_text = message.text[len("/guest"):].strip()
            if admin_text:
                await handle_admin_to_guest(message, admin_text)
            else:
                await safe_reply(message, "Использование: <code>/guest Предложи гостю скидку 10 000 рублей</code>")
        return

    user_id = str(message.from_user.id)
    is_admin = (ADMIN_ID is not None and message.from_user.id == ADMIN_ID)

    if is_admin and message.text:
        lower = message.text.lower()

        if is_admin_stats_query(message.text):
            if "за 24" in lower:
                await safe_reply(message, format_subscribers_report(1))
            else:
                await safe_reply(message, format_subscribers_report(SUBSCRIBERS_DAYS))
            return

        has_action = any(k in lower for k in ADMIN_TO_GUEST_ACTIONS)
        has_target = any(k in lower for k in ADMIN_TO_GUEST_TARGETS)
        if has_action and has_target:
            await handle_admin_to_guest(message, message.text)
            return

    if not is_admin:
        upsert_subscriber(message.from_user, message.text or "[голосовое]")

    conversation_id = user_conversations.get(user_id, "")
    is_first_contact = False

    if not conversation_id:
        conversation_id = await get_last_conversation_id(user_id)
        if conversation_id:
            user_conversations[user_id] = conversation_id
        else:
            if user_id not in notified_new_users:
                is_first_contact = True

    if user_id not in notified_new_users:
        notified_new_users.add(user_id)

    # Обработка запросов про погоду (через wttr.in, без Dify)
    if message.text and "погод" in message.text.lower():
        weather_text = await get_weather_text(message.text)
        if weather_text:
            reply_text = (
                f"☀️ <b>Погода сейчас:</b>\n"
                f"<code>{html.escape(weather_text)}</code>\n\n"
                f"🧡 Если нужно, могу подсказать, как одеться или что-то ещё!"
            )
            await safe_reply(message, reply_text)
            user_last_bot_answer[user_id] = reply_text
            return

    # Перехват запроса гайда (цифра, точное «покажи», явная просьба; отказы игнорируются)
    if message.text:
        guide_res = detect_guide_request(message.text, user_last_bot_answer.get(user_id, ""))

        if guide_res == "MENU":
            menu_text = build_guides_menu_text()
            await safe_reply(message, menu_text)
            user_last_bot_answer[user_id] = menu_text
            return

        if isinstance(guide_res, dict):
            guide_text = guide_res["text"]
            await safe_reply(message, guide_text)
            user_last_bot_answer[user_id] = guide_text
            upsert_subscriber(
                message.from_user,
                f"[Выбор гайда] {message.text}",
                f"2 | Этап: Консультация / предложение (выдан гайд: {guide_res['title']})"
            )
            await send_stage_notification(
                user_obj=message.from_user,
                user_msg_text=f"[Выбор бесплатного гайда] {message.text}",
                clean_bot_answer=f"Выдан гайд: {guide_res['title']} (полным текстом в Telegram)",
                stage_info="2 | Этап: Консультация / предложение (выдан гайд)"
            )
            return

    await bot.send_chat_action(chat_id=message.chat.id, action="typing")

    payload = None
    client_msg_for_admin = ""
    role_prefix = "[БОСС] " if is_admin else "[КЛИЕНТ] "

    if message.voice:
        client_msg_for_admin = "[🎤 Голосовое сообщение]"
        try:
            file = await bot.get_file(message.voice.file_id)
            ogg_io = io.BytesIO()
            await bot.download_file(file.file_path, destination=ogg_io)
            ogg_bytes = ogg_io.getvalue()

            mp3_bytes = await convert_ogg_to_mp3(ogg_bytes)

            upload_file_id = await upload_to_dify(
                mp3_bytes,
                filename="voice.mp3",
                mime_type="audio/mpeg",
                user_id=user_id,
            )

            payload = {
                "inputs": {},
                "query": f"{role_prefix}Пользователь отправил голосовое сообщение. Послушай его и ответь на его содержание.",
                "response_mode": "streaming",
                "conversation_id": conversation_id,
                "user": user_id,
                "files": [
                    {
                        "type": "audio",
                        "transfer_method": "local_file",
                        "upload_file_id": upload_file_id,
                    }
                ],
            }
        except Exception as e:
            await safe_reply(message, f"Не смог обработать голосовое: {e}")
            return

    elif message.text:
        client_msg_for_admin = message.text
        payload = {
            "inputs": {},
            "query": f"{role_prefix}{message.text}",
            "response_mode": "streaming",
            "conversation_id": conversation_id,
            "user": user_id,
        }

    else:
        await safe_reply(
            message,
            "Я пока умею понимать только текстовые и голосовые сообщения. Напиши мне текстом или отправь голосовое! ✍️🎤"
        )
        return

    headers = {
        "Authorization": f"Bearer {DIFY_API_KEY}",
        "Content-Type": "application/json",
    }

    try:
        raw_answer, new_conv_id = await stream_dify_response(payload, headers)

        if new_conv_id:
            user_conversations[user_id] = new_conv_id

        stage_match = re.search(r"\[\[STAGE:(.*?)\]\]", raw_answer, flags=re.DOTALL | re.IGNORECASE)
        stage_from_ai = stage_match.group(1).strip() if stage_match else ""

        clean_answer = beautify_ai_response(raw_answer)
        clean_answer = replace_broken_link_with_guide(clean_answer, user_last_bot_answer.get(user_id, ""))

        if clean_answer:
            await safe_reply(message, clean_answer)
            user_last_bot_answer[user_id] = clean_answer
        else:
            fallback = "🧡 Макс задумался и не смог ответить. Попробуйте еще раз."
            await safe_reply(message, fallback)
            user_last_bot_answer[user_id] = fallback

        if not is_admin:
            final_stage = classify_stage(is_first_contact, client_msg_for_admin, stage_from_ai)
            await send_stage_notification(
                user_obj=message.from_user,
                user_msg_text=client_msg_for_admin,
                clean_bot_answer=clean_answer,
                stage_info=final_stage
            )

    except Exception as e:
        await safe_reply(message, f"⚠️ Ошибочка: {e}")


async def web_server():
    app = web.Application()
    app.router.add_get("/", lambda r: web.Response(text="Bot is alive!"))
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", int(os.getenv("PORT", 8080)))
    await site.start()


async def main():
    load_subscribers()
    if not ADMIN_ID:
        print("ВНИМАНИЕ: переменная ADMIN_ID не задана!")
    await bot.delete_webhook(drop_pending_updates=True)
    asyncio.create_task(web_server())
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
