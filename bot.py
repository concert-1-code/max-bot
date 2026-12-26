import os
import io
import re
import time
import math
import html
import json
import asyncio
import ftplib
import aiohttp
import subprocess
import tempfile
import imageio_ffmpeg
from PIL import Image, ImageDraw, ImageFont
from aiogram import Bot, Dispatcher, types
from aiogram.enums import ParseMode
from aiogram.client.default import DefaultBotProperties
from aiogram.filters import CommandStart
from aiohttp import web

TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN")
DIFY_API_KEY = os.getenv("DIFY_API_KEY")
SEO_DIFY_KEY = os.getenv("SEO_DIFY_KEY")

ADMIN_ID_RAW = os.getenv("ADMIN_ID", "1162107284")
ADMIN_ID = int(ADMIN_ID_RAW) if ADMIN_ID_RAW and str(ADMIN_ID_RAW).isdigit() else 1162107284

bot = Bot(token=TELEGRAM_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
dp = Dispatcher()

user_conversations = {}
user_last_bot_answer = {}

SUBSCRIBERS_FILE = "subscribers.json"
SUBSCRIBERS_DAYS = 25
SUBSCRIBERS_TTL = SUBSCRIBERS_DAYS * 24 * 60 * 60

subscribers = {}
started_notified = set()
notified_new_users = set()
card_cache = {}
SEO_ARTICLE_CACHE = {}

HANDOFF_KEYWORDS = [
    "руководител", "менеджер", "позвони", "перезвон", "связь", "связаться",
    "заказ", "оформить", "купить", "цена", "стоимость", "сколько стоит",
    "консультац", "договор", "счет", "оплата", "встреч", "созвон"
]
PHONE_REGEX = re.compile(r"(\+?\d[\d\s\-\(\)]{7,}\d)")
EMAIL_REGEX = re.compile(r"[\w\.-]+@[\w\.-]+\.\w+")

GUIDES = {
    "1": {
        "key": "1",
        "emoji": "🌐",
        "badge": "ГАЙД 01",
        "big_num": "01",
        "accent": (255, 138, 43),
        "subtitle": "Цель • Структура • Контент • Заявки",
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
        "key": "2",
        "emoji": "🤖",
        "badge": "ГАЙД 02",
        "big_num": "02",
        "accent": (255, 110, 64),
        "subtitle": "Консультация 24/7 • Заявки • Воронка",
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
        "key": "3",
        "emoji": "🚀",
        "badge": "ГАЙД 03",
        "big_num": "03",
        "accent": (255, 173, 51),
        "subtitle": "Оффер • Воронка • CTR / CPL / ROMI",
        "title": "Гайд по рекламе и окупаемости",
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


def find_font(size: int, bold: bool = True):
    paths = []
    if bold:
        paths += [
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
            "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf",
            "C:/Windows/Fonts/arialbd.ttf",
        ]
    else:
        paths += [
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
            "/usr/share/fonts/truetype/freefont/FreeSans.ttf",
            "C:/Windows/Fonts/arial.ttf",
        ]

    for p in paths:
        if os.path.exists(p):
            try:
                return ImageFont.truetype(p, size)
            except Exception:
                pass

    try:
        return ImageFont.load_default(size=size)
    except Exception:
        return ImageFont.load_default()


def wrap_text(draw, text: str, font, max_width: int):
    words = text.split()
    lines = []
    current = ""
    for w in words:
        test = f"{current} {w}".strip()
        bbox = draw.textbbox((0, 0), test, font=font)
        width = bbox[2] - bbox[0]
        if width <= max_width or not current:
            current = test
        else:
            lines.append(current)
            current = w
    if current:
        lines.append(current)
    return lines


def generate_warm_card(
    badge: str,
    title: str,
    subtitle: str,
    big_num: str,
    accent: tuple = (255, 140, 40),
    footer: str = "Макс • ИИ-ассистент"
) -> bytes:
    W, H = 1000, 500
    base = Image.new("RGB", (1, H))
    draw_base = ImageDraw.Draw(base)
    for y in range(H):
        t = y / (H - 1)
        r = int(26 + (58 - 26) * t)
        g = int(15 + (28 - 15) * t)
        b = int(10 + (16 - 10) * t)
        draw_base.point((0, y), fill=(r, g, b))
    img = base.resize((W, H), Image.BILINEAR).convert("RGBA")

    overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ov_draw = ImageDraw.Draw(overlay)
    ar, ag, ab = accent

    for rad, alpha in [(260, 26), (190, 36), (120, 48)]:
        ov_draw.ellipse(
            [W - 210 - rad, H // 2 - rad + 15, W - 210 + rad, H // 2 + rad + 15],
            fill=(ar, ag, ab, alpha)
        )

    for rad, alpha in [(160, 18), (100, 28)]:
        ov_draw.ellipse(
            [-60 - rad // 2, -60 - rad // 2, -60 + rad // 2, -60 + rad // 2],
            fill=(255, 190, 80, alpha)
        )

    img = Image.alpha_composite(img, overlay)
    draw = ImageDraw.Draw(img)

    draw.rounded_rectangle(
        [18, 18, W - 18, H - 18],
        radius=28,
        outline=(255, 165, 70, 110),
        width=2
    )

    big_font = find_font(230, bold=True)
    big_layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    big_draw = ImageDraw.Draw(big_layer)
    bbox = big_draw.textbbox((0, 0), big_num, font=big_font)
    bw = bbox[2] - bbox[0]
    bh = bbox[3] - bbox[1]
    big_x = W - 210 - bw // 2
    big_y = H // 2 - bh // 2 - 10
    big_draw.text((big_x, big_y), big_num, font=big_font, fill=(ar, ag, ab, 90))
    img = Image.alpha_composite(img, big_layer)
    draw = ImageDraw.Draw(img)

    badge_font = find_font(24, bold=True)
    b_bbox = draw.textbbox((0, 0), badge, font=badge_font)
    b_w = b_bbox[2] - b_bbox[0]
    b_h = b_bbox[3] - b_bbox[1]
    pad_x, pad_y = 20, 10
    badge_rect = [55, 55, 55 + b_w + pad_x * 2, 55 + b_h + pad_y * 2]
    draw.rounded_rectangle(badge_rect, radius=18, fill=(ar, ag, ab, 235))
    draw.text((55 + pad_x, 55 + pad_y - 2), badge, font=badge_font, fill=(24, 14, 8))

    title_font = find_font(50, bold=True)
    title_lines = wrap_text(draw, title, title_font, max_width=620)
    y_text = 135
    for line in title_lines[:3]:
        draw.text((55, y_text), line, font=title_font, fill=(255, 245, 230))
        y_text += 60

    sub_font = find_font(26, bold=False)
    y_text += 10
    sub_lines = wrap_text(draw, subtitle, sub_font, max_width=600)
    for line in sub_lines[:3]:
        draw.text((55, y_text), line, font=sub_font, fill=(255, 208, 145))
        y_text += 36

    draw.line([(55, H - 95), (320, H - 95)], fill=(ar, ag, ab, 180), width=3)

    footer_font = find_font(22, bold=False)
    draw.text((55, H - 78), footer, font=footer_font, fill=(210, 170, 125))

    out = io.BytesIO()
    img.convert("RGB").save(out, format="PNG", optimize=True)
    return out.getvalue()


def get_start_card_bytes() -> bytes:
    if "start" in card_cache:
        return card_cache["start"]
    data = generate_warm_card(
        badge="ОНЛАЙН • 24/7",
        title="Макс — ваш ИИ-ассистент",
        subtitle="Бесплатные гайды • Трафик на сайт • Бонус до 10 000 ₽",
        big_num="AI",
        accent=(255, 140, 40),
        footer="Услуги • Консультации • Подарки"
    )
    card_cache["start"] = data
    return data


def get_menu_card_bytes() -> bytes:
    if "menu" in card_cache:
        return card_cache["menu"]
    data = generate_warm_card(
        badge="ПОДАРКИ",
        title="Бесплатные гайды на выбор",
        subtitle="Сайты • ИИ-боты и автоматизация • Реклама и окупаемость",
        big_num="3",
        accent=(255, 160, 50),
        footer="Выберите цифру 1, 2 или 3"
    )
    card_cache["menu"] = data
    return data


def get_guide_card_bytes(guide_key: str) -> bytes:
    cache_key = f"guide_{guide_key}"
    if cache_key in card_cache:
        return card_cache[cache_key]

    guide = GUIDES.get(guide_key)
    if not guide:
        return get_menu_card_bytes()

    data = generate_warm_card(
        badge=guide["badge"],
        title=guide["title"],
        subtitle=guide["subtitle"],
        big_num=guide["big_num"],
        accent=guide["accent"],
        footer="Макс • Бесплатный гайд"
    )
    card_cache[cache_key] = data
    return data


async def safe_photo_reply(message: types.Message, photo_bytes: bytes, caption: str):
    try:
        buf = types.BufferedInputFile(photo_bytes, filename="card.png")
        if len(caption) > 1020:
            await message.reply_photo(
                photo=buf,
                caption=caption[:990],
                parse_mode=ParseMode.HTML
            )
            rest = caption[990:].strip()
            if rest:
                await safe_reply(message, rest)
        else:
            await message.reply_photo(
                photo=buf,
                caption=caption,
                parse_mode=ParseMode.HTML
            )
        return True
    except Exception as e:
        print("Ошибка отправки фото:", e)
        return False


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

    text = html.unescape(text)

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
        "✨ Помогу подобрать услугу, подскажу стоимость и сроки, отвечу на любые вопросы.\n\n"
        "🎁 <b>В подарок — бесплатные гайды (напишите 1, 2 или 3):</b>\n"
        "1️⃣ 🌐 Создание сайтов\n"
        "2️⃣ 🤖 ИИ-боты и автоматизация\n"
        "3️⃣ 🚀 Реклама и окупаемость\n\n"
        "🔥 <b>Бонус для новых клиентов:</b>\n"
        "☀️ Бесплатный трафик на сайт + <b>до 10 000 ₽</b> на первый рекламный кабинет! 💰\n\n"
        "👇 Напишите цифру гайда (1–3) или просто опишите задачу текстом / голосовым. 💛"
    )


def build_guides_menu_text():
    return (
        "🎁 <b>У нас есть 3 бесплатных гайда — пришлю прямо в чат, без ссылок:</b>\n\n"
        "1️⃣ 🌐 Гайд по созданию сайтов\n"
        "2️⃣ 🤖 Гайд по ИИ-ботам и автоматизации\n"
        "3️⃣ 🚀 Гайд по рекламе и расчёту окупаемости\n\n"
        "✨ Напишите цифру <b>1</b>, <b>2</b> или <b>3</b> — и я сразу отправлю полный гайд! 🧡"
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
            "🌟 /guest текст — передать предложение последнему гостю\n"
            "🌟 /article тема — сгенерировать статью\n"
            "🌟 или просто: <i>«напиши статью сайты»</i>\n\n"
            "Также можешь спросить: <i>«сколько подписано»</i>, <i>«какие имена»</i>."
        )
        return

    upsert_subscriber(message.from_user, "/start")

    start_text = build_start_text_for_client()
    sent_photo = await safe_photo_reply(message, get_start_card_bytes(), start_text)
    if not sent_photo:
        await safe_reply(message, start_text)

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


async def send_guide_with_card(message: types.Message, guide: dict, user_id: str):
    guide_key = guide.get("key") or "1"
    card_bytes = get_guide_card_bytes(guide_key)
    short_caption = f"{guide['emoji']} <b>{guide['title']}</b>\n🧡 Держите ваш бесплатный гайд!"

    sent_photo = await safe_photo_reply(message, card_bytes, short_caption)
    await safe_reply(message, guide["text"])

    user_last_bot_answer[user_id] = guide["text"]

    upsert_subscriber(
        message.from_user,
        f"[Выбор гайда] {guide['title']}",
        f"2 | Этап: Консультация / предложение (выдан гайд: {guide['title']})"
    )

    await send_stage_notification(
        user_obj=message.from_user,
        user_msg_text=f"[Выбор бесплатного гайда] {guide['title']}",
        clean_bot_answer=f"Выдан гайд: {guide['title']} (карточка + полный текст в Telegram)",
        stage_info="2 | Этап: Консультация / предложение (выдан гайд)"
    )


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


def build_article_html(title: str, description: str, html_body: str, slug: str) -> str:
    return f"""<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{html.escape(title)} | DIRECT.PRO & AI</title>
<meta name="description" content="{html.escape(description)}">
<link rel="stylesheet" href="../css/style.css">
<style>
.art-page{{padding:110px 0 60px;max-width:820px;margin:0 auto}}
.art-page h1{{font-size:40px;line-height:1.15;margin-bottom:18px;color:#fff}}
.art-page h2{{font-size:28px;margin:28px 0 12px;color:#fff}}
.art-page h3{{font-size:22px;margin:22px 0 10px;color:#fff}}
.art-page p,.art-page li{{color:#d4d4e2;font-size:17px;line-height:1.75;margin-bottom:14px}}
.art-page ul,.art-page ol{{padding-left:22px;margin-bottom:18px}}
.art-page blockquote{{border-left:3px solid #ff2e88;padding:12px 18px;background:rgba(255,255,255,.03);border-radius:12px;margin:18px 0}}
.art-page a{{color:#00d9ff;text-decoration:underline}}
.art-back{{display:inline-block;margin-bottom:24px;color:#8a8a9e;font-size:14px}}
</style>
</head>
<body>
<header><div class="wrap nav"><a href="../index.html" class="logo"><span class="dot"></span><b>DIRECT.PRO & AI</b></a></div></header>
<main class="wrap art-page">
  <a href="../index.html#articles" class="art-back">← Все статьи</a>
  {html_body}
</main>
<footer><div class="wrap foot"><div>© 2026 DIRECT.PRO & AI. Все права защищены.</div></div></footer>
</body>
</html>"""


def upload_article_and_update_site(art: dict, html_doc: str) -> str:
    host = os.getenv("FTP_HOST")
    user = os.getenv("FTP_USER")
    password = os.getenv("FTP_PASS")
    env_dir = (os.getenv("FTP_DIR") or "").strip()
    slug = art["slug"]

    ftp = ftplib.FTP(host, timeout=60)
    ftp.login(user, password)
    ftp.set_pasv(True)

    candidates = []
    if env_dir:
        candidates.append(env_dir)
        candidates.append("/" + env_dir.strip("/"))
    candidates += [
        "blog",
        "/blog",
        "/www.fest-vedu.ru/DIREKT/blog",
        "/www/fest-vedu.ru/DIREKT/blog",
        "/DIREKT/blog",
        "DIREKT/blog",
    ]
    seen = set()
    cand_clean = []
    for c in candidates:
        if c and c not in seen:
            seen.add(c)
            cand_clean.append(c)

    blog_dir = None
    for c in cand_clean:
        try:
            ftp.cwd(c)
            blog_dir = c
            break
        except Exception:
            continue

    if not blog_dir:
        root_candidates = [
            "/www.fest-vedu.ru/DIREKT",
            "/www.fest-vedu.ru/DIREKT",
            "/DIREKT",
            ".",
            "/",
        ]
        root_dir = None
        for r in root_candidates:
            try:
                ftp.cwd(r)
                if "index.html" in ftp.nlst():
                    root_dir = r
                    break
            except Exception:
                continue
        if not root_dir:
            ftp.quit()
            raise Exception("Не найдена папка blog и корень сайта на FTP. Проверьте FTP_DIR и домашнюю директорию FTP-пользователя.")
        try:
            ftp.mkd("blog")
        except Exception:
            pass
        ftp.cwd("blog")
        blog_dir = "blog"

    ftp.storbinary(f"STOR {slug}.html", io.BytesIO(html_doc.encode("utf-8")))

    try:
        ftp.cwd("..")
        buf = []
        ftp.retrbinary("RETR index.html", buf.append)
        index_html = b"".join(buf).decode("utf-8", errors="ignore")
        if f'href="blog/{slug}.html"' not in index_html:
            img_idx = (int(time.time()) % 3) + 1
            card = (
                f'\n      <article class="article-card article-img-{img_idx}">\n'
                f'        <div class="article-tag">Статья · DIRECT.PRO & AI</div>\n'
                f'        <h3>{html.escape(art.get("title", ""))}</h3>\n'
                f'        <p>{html.escape(art.get("description", ""))}</p>\n'
                f'        <a href="blog/{slug}.html" class="article-link">Читать статью →</a>\n'
                f'      </article>'
            )
            marker = '<div class="articles-grid reveal">'
            if marker in index_html:
                index_html = index_html.replace(marker, marker + card, 1)
                ftp.storbinary("STOR index.html", io.BytesIO(index_html.encode("utf-8")))
    except Exception as e:
        print("Не удалось обновить index.html:", e)

    try:
        ftp.cwd("..")
        buf = []
        ftp.retrbinary("RETR sitemap.xml", buf.append)
        sitemap = b"".join(buf).decode("utf-8", errors="ignore")
        loc = f"https://fest-vedu.ru/DIREKT/blog/{slug}.html"
        if loc not in sitemap and "</urlset>" in sitemap:
            today = time.strftime("%Y-%m-%d")
            entry = (
                f'\n  <url>\n'
                f'    <loc>{loc}</loc>\n'
                f'    <lastmod>{today}</lastmod>\n'
                f'    <changefreq>monthly</changefreq>\n'
                f'    <priority>0.7</priority>\n'
                f'  </url>'
            )
            sitemap = sitemap.replace("</urlset>", entry + "\n</urlset>", 1)
            ftp.storbinary("STOR sitemap.xml", io.BytesIO(sitemap.encode("utf-8")))
    except Exception as e:
        print("Не удалось обновить sitemap.xml:", e)

    ftp.quit()
    return f"https://fest-vedu.ru/DIREKT/blog/{slug}.html"


async def generate_seo_article(topic: str, keywords: str, city: str = ""):
    if not SEO_DIFY_KEY:
        raise Exception("SEO_DIFY_KEY не задан в Render")

    headers = {
        "Authorization": f"Bearer {SEO_DIFY_KEY}",
        "Content-Type": "application/json",
    }
    payload = {
        "inputs": {"topic": topic, "keywords": keywords, "city": city},
        "response_mode": "blocking",
        "user": str(ADMIN_ID),
    }
    timeout = aiohttp.ClientTimeout(total=180)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        async with session.post("https://api.dify.ai/v1/workflows/run", json=payload, headers=headers) as resp:
            data = await resp.json()
            if resp.status != 200:
                raise Exception(f"Dify {resp.status}: {data}")
            outputs = data.get("data", {}).get("outputs", {})
            raw = outputs.get("result") or outputs.get("text") or ""
            raw = re.sub(r"^```json\s*|\s*```$", "", str(raw).strip())
            m = re.search(r"\{.*\}", raw, flags=re.DOTALL)
            if not m:
                raise Exception("В ответе Dify нет JSON")
            return json.loads(m.group(0))


@dp.message(lambda m: m.from_user.id == ADMIN_ID and m.text and (
    m.text.startswith("/article")
    or re.search(r"(?:пришли|напиши|сделай|сгенерируй|создай|давай)\s+стать", m.text, re.I)
))
async def cmd_article(message: types.Message):
    if message.text.startswith("/article"):
        body = message.text[len("/article"):].strip()
    else:
        m = re.search(r"стать[а-яё]*\s*(?:на сайт|про|на тему|о|об|:|-)?\s*(.+)$", message.text, flags=re.I)
        body = m.group(1).strip(" ()") if m else ""

    if not body:
        await safe_reply(message, "Напиши: <code>напиши статью сайты</code> или <code>/article тема | ключи | город</code>")
        return

    parts = [p.strip() for p in body.split("|")]
    topic = parts[0] if parts else ""
    keywords = parts[1] if len(parts) > 1 else topic
    city = parts[2] if len(parts) > 2 else ""

    await safe_reply(message, "⏳ Генерирую статью в Dify...")
    try:
        art = await generate_seo_article(topic, keywords, city)
    except Exception as e:
        await safe_reply(message, f"Ошибка генерации: {e}")
        return

    slug = re.sub(r"[^a-z0-9\-]", "", str(art.get("slug", "article")).lower()) or f"article-{int(time.time())}"
    art["slug"] = slug
    key = str(message.message_id)
    SEO_ARTICLE_CACHE[key] = art

    kb = types.InlineKeyboardMarkup(inline_keyboard=[[
        types.InlineKeyboardButton(text="✅ Опубликовать", callback_data=f"pub_art:{key}"),
        types.InlineKeyboardButton(text="❌ Отмена", callback_data=f"cancel_art:{key}")
    ]])
    preview_body = str(art.get("html_body", ""))[:1500]
    preview = (
        f"📝 <b>Черновик статьи</b>\n\n"
        f"<b>Title:</b> {html.escape(str(art.get('title', '')))}\n"
        f"<b>Description:</b> {html.escape(str(art.get('description', '')))}\n"
        f"<b>Slug:</b> <code>{html.escape(slug)}</code>\n\n"
        f"<b>Фрагмент HTML:</b>\n{html.escape(preview_body)}..."
    )
    await message.reply(preview, parse_mode=ParseMode.HTML, reply_markup=kb)


@dp.callback_query(lambda c: c.data and (c.data.startswith("pub_art:") or c.data.startswith("cancel_art:")))
async def cb_article(call: types.CallbackQuery):
    action, key = call.data.split(":", 1)
    art = SEO_ARTICLE_CACHE.pop(key, None)

    try:
        await call.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass

    if not art:
        await call.answer("Черновик устарел")
        return

    if action == "cancel_art":
        await call.message.answer("❌ Публикация отменена.")
        await call.answer()
        return

    await call.answer("Публикую...")
    try:
        html_doc = build_article_html(
            art.get("title", "Статья"),
            art.get("description", ""),
            art.get("html_body", ""),
            art["slug"]
        )
        url = await asyncio.to_thread(upload_article_and_update_site, art, html_doc)
        await call.message.answer(
            f"✅ <b>Статья опубликована:</b>\n{url}\n\n"
            f"📌 Карточка добавлена на главную в «Статьи», ссылка добавлена в sitemap."
        )
    except Exception as e:
        await call.message.answer(f"⚠️ Ошибка загрузки на FTP: {html.escape(str(e))}")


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

    if message.text:
        guide_res = detect_guide_request(message.text, user_last_bot_answer.get(user_id, ""))

        if guide_res == "MENU":
            menu_text = build_guides_menu_text()
            sent_photo = await safe_photo_reply(message, get_menu_card_bytes(), menu_text)
            if not sent_photo:
                await safe_reply(message, menu_text)
            user_last_bot_answer[user_id] = menu_text
            return

        if isinstance(guide_res, dict):
            await send_guide_with_card(message, guide_res, user_id)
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
