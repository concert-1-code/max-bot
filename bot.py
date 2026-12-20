import os
import io
import re
import time
import html
import asyncio
import aiohttp
import json
import subprocess
import tempfile
import imageio_ffmpeg
from aiogram import Bot, Dispatcher, types
from aiogram.enums import ParseMode
from aiogram.client.default import DefaultBotProperties
from aiogram.filters import CommandStart
from aiohttp import web

TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN")
DIFY_API_KEY = os.getenv("DIFY_API_KEY")
BRIDGE_WEBHOOK_SECRET = os.getenv("BRIDGE_WEBHOOK_SECRET")

ADMIN_ID_RAW = os.getenv("ADMIN_ID", "1162107284")
ADMIN_ID = int(ADMIN_ID_RAW) if ADMIN_ID_RAW and str(ADMIN_ID_RAW).isdigit() else 1162107284

DATA_FILE = os.getenv("DATA_FILE", "bot_data.json")

bot = Bot(token=TELEGRAM_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
dp = Dispatcher()

user_conversations = {}
active_guests = {}
last_guest_id = None
started_notified = set()
notified_new_users = set()

state = {
    "tg_users": {},
    "site_visitors": {},
}


def load_state():
    if not os.path.exists(DATA_FILE):
        return
    try:
        with open(DATA_FILE, "r", encoding="utf-8") as f:
            loaded = json.load(f)
            state["tg_users"] = loaded.get("tg_users", {})
            state["site_visitors"] = loaded.get("site_visitors", {})
    except Exception as e:
        print("Ошибка чтения state:", e)


def save_state():
    try:
        folder = os.path.dirname(DATA_FILE)
        if folder and not os.path.exists(folder):
            os.makedirs(folder, exist_ok=True)
        tmp = DATA_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False, indent=2)
        os.replace(tmp, DATA_FILE)
    except Exception as e:
        print("Ошибка сохранения state:", e)


def track_tg_user(user: types.User, stage: str = None, conversation_id: str = None):
    if not user or getattr(user, "is_bot", False):
        return
    uid = str(user.id)
    now = time.time()
    rec = state["tg_users"].get(uid, {})
    rec.update({
        "name": user.full_name or "",
        "username": user.username or "",
        "last_seen": now,
        "blocked": False,
    })
    rec.setdefault("first_seen", now)
    if stage:
        rec["stage"] = stage
    if conversation_id:
        rec["conversation_id"] = conversation_id
    state["tg_users"][uid] = rec
    save_state()


def track_site_visitor(visitor_id: str, visitor_name: str, query: str = "", conv_id: str = ""):
    if not visitor_id or visitor_id == "не указан":
        return
    now = time.time()
    rec = state["site_visitors"].get(visitor_id, {})
    rec.update({
        "name": visitor_name or "Посетитель сайта",
        "last_seen": now,
        "last_query": (query or rec.get("last_query", ""))[:300],
    })
    if conv_id:
        rec["conversation_id"] = conv_id
    rec.setdefault("first_seen", now)
    state["site_visitors"][visitor_id] = rec
    save_state()


def build_stats_text():
    now = time.time()
    users = state["tg_users"]
    sites = state["site_visitors"]

    total = len(users)
    active_24 = sum(1 for u in users.values() if now - u.get("last_seen", 0) <= 86400)
    active_7d = sum(1 for u in users.values() if now - u.get("last_seen", 0) <= 7 * 86400)
    new_24 = sum(1 for u in users.values() if now - u.get("first_seen", 0) <= 86400)
    blocked = sum(1 for u in users.values() if u.get("blocked"))

    stages = {"1": 0, "2": 0, "3": 0, "other": 0}
    for u in users.values():
        st = str(u.get("stage", ""))[:1]
        if st in stages:
            stages[st] += 1
        else:
            stages["other"] += 1

    site_total = len(sites)
    site_24 = sum(1 for v in sites.values() if now - v.get("last_seen", 0) <= 86400)

    return (
        "📊 <b>СТАТИСТИКА DIRECT.PRO</b>\n"
        "━━━━━━━━━━━━━━━\n"
        f"👥 <b>Всего в TG-боте:</b> {total}\n"
        f"🟢 <b>Активны за 24ч:</b> {active_24}\n"
        f"📅 <b>Активны за 7 дней:</b> {active_7d}\n"
        f"🆕 <b>Новых за 24ч:</b> {new_24}\n"
        f"🚫 <b>Заблокировали бота:</b> {blocked}\n\n"
        f"🏷 <b>По этапам (TG):</b>\n"
        f"• Этап 1 (начало): {stages['1']}\n"
        f"• Этап 2 (консультация): {stages['2']}\n"
        f"• Этап 3 (заявка/контакт): {stages['3']}\n"
        f"• Без этапа: {stages['other']}\n\n"
        f"🌐 <b>С сайта:</b> всего {site_total}, за 24ч: {site_24}\n\n"
        f"🕒 Обновлено: {time.strftime('%d.%m.%Y %H:%M')}"
    )


def build_active_text(hours: int = 24):
    now = time.time()
    rows = []
    for uid, u in state["tg_users"].items():
        if now - u.get("last_seen", 0) <= hours * 3600:
            uname = f"@{u['username']}" if u.get("username") else "без @"
            rows.append((u.get("last_seen", 0), uid, u.get("name", ""), uname, u.get("stage", "")))
    rows.sort(reverse=True)
    if not rows:
        return f"За последние {hours}ч активных нет."
    lines = [f"🟢 <b>НА СВЯЗИ ЗА {hours}Ч ({len(rows)}):</b>\n"]
    for _, uid, name, uname, stage in rows[:50]:
        lines.append(
            f"• <b>{html.escape(name)}</b> ({html.escape(uname)}) "
            f"ID: <code>{uid}</code> — {html.escape(str(stage or '—'))}"
        )
    if len(rows) > 50:
        lines.append(f"\n…и ещё {len(rows) - 50}")
    return "\n".join(lines)


async def broadcast_to_tg(text: str, only_active_hours: int = 0):
    users = state["tg_users"]
    now = time.time()
    sent = failed = blocked = 0
    for uid, u in list(users.items()):
        if str(uid) == str(ADMIN_ID):
            continue
        if only_active_hours and now - u.get("last_seen", 0) > only_active_hours * 3600:
            continue
        if u.get("blocked"):
            continue
        try:
            await bot.send_message(chat_id=int(uid), text=text, parse_mode=ParseMode.HTML)
            sent += 1
            await asyncio.sleep(0.08)
        except Exception:
            try:
                await bot.send_message(chat_id=int(uid), text=text)
                sent += 1
                await asyncio.sleep(0.08)
            except Exception as e2:
                err2 = str(e2).lower()
                if "blocked" in err2 or "forbidden" in err2 or "chat not found" in err2:
                    blocked += 1
                    u["blocked"] = True
                else:
                    failed += 1
    save_state()
    return sent, failed, blocked


def md_to_html(text: str) -> str:
    if not text:
        return text
    return re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", text, flags=re.DOTALL)


def detect_admin_natural(text: str):
    t = (text or "").lower().replace("ё", "е")
    t = re.sub(r"[^\w\s:—\-]", " ", t)
    t = re.sub(r"\s+", " ", t).strip()
    if not t:
        return None, ""

    promo_triggers = ("рассылк", "разошли", "отправь всем", "сообщение всем", "сделай промо", "запусти промо")
    if any(w in t for w in promo_triggers):
        m = re.search(r"[:—\-]\s*(.+)", text, flags=re.DOTALL)
        payload = m.group(1).strip() if m else ""
        if not payload:
            cleaned = re.sub(
                r"(сделай|запусти|отправь|разошли|рассылк\w*|всем|активным|теплым|промо|сообщение)",
                " ", text, flags=re.IGNORECASE
            )
            cleaned = re.sub(r"\s+", " ", cleaned).strip(" :—-")
            if len(cleaned) >= 3:
                payload = cleaned
        only_active = any(w in t for w in ("активн", "тепл", "на связи", "онлайн"))
        return ("promo_active" if only_active else "promo"), payload

    stats_triggers = (
        "статистик", "стата", "отчет", "показател",
        "сколько всего", "сколько людей в боте", "сколько человек в боте",
        "сколько пользователей", "сколько в боте", "по этапам",
    )
    if any(w in t for w in stats_triggers):
        return "stats", ""

    has_people = any(w in t for w in ("люд", "человек", "пользовател", "клиент", "гост", "онлайн"))
    has_online = any(w in t for w in ("на связи", "онлайн", "активн", "сейчас", "ща", "счас"))
    has_qty = any(w in t for w in ("сколько", "кто", "список", "покажи"))
    if (has_online and (has_qty or has_people)) or ("кто на связи" in t):
        return "active", ""

    if "сколько" in t and any(w in t for w in ("люд", "человек", "пользовател", "клиент", "гост")):
        return "active", ""

    return None, ""


HANDOFF_KEYWORDS = [
    "руководител", "менеджер", "позвони", "перезвон", "связь", "связаться",
    "заказ", "оформить", "купить", "цена", "стоимость", "сколько стоит",
    "консультац", "договор", "счет", "оплата", "встреч", "созвон"
]
PHONE_REGEX = re.compile(r"(\+?\d[\d\s\-\(\)]{7,}\d)")
EMAIL_REGEX = re.compile(r"[\w\.-]+@[\w\.-]+\.\w+")

GUIDES = {
    "1": {
        "title": "Гайд по созданию сайтов",
        "keywords": ["1", "сайт", "лендинг", "интернет-магазин", "магазин", "веб"],
        "text": (
            "🌐 <b>ГАЙД: С чего начать создание сайта</b>\n"
            "━━━━━━━━━━━━━━━\n"
            "Чтобы сайт приносил заявки, а не просто «существовал в интернете», важно пройти 4 ключевых шага 👇\n\n"
            "🎯 <b>1. Цель и тип сайта</b>\n"
            "<blockquote>От цели зависит всё: структура, дизайн и бюджет.</blockquote>\n"
            "▪️ <b>Лендинг</b> — быстрая заявка на одну услугу.\n"
            "▪️ <b>Многостраничник</b> — несколько услуг и солидный имидж.\n"
            "▪️ <b>Интернет-магазин</b> — продажа товаров онлайн.\n\n"
            "🧩 <b>2. Структура</b>\n"
            "Рабочая схема, которая ведёт к заявке:\n"
            "<code>Главная → Услуги → Цены → Кейсы → Отзывы → Контакты</code>\n"
            "Чем проще найти ответ и оставить заявку — тем выше конверсия 📈\n\n"
            "✍️ <b>3. Контент</b>\n"
            "Подготовьте заранее, чтобы ускорить запуск в 2–3 раза:\n"
            "▫️ описание услуг простыми словами;\n"
            "▫️ 5–10 примеров работ;\n"
            "▫️ ответы на частые вопросы;\n"
            "▫️ фото/логотип.\n\n"
            "⚡ <b>4. Техника и заявки</b>\n"
            "▫️ быстрая загрузка (особенно на мобильных);\n"
            "▫️ кнопки/форма связи на каждом экране;\n"
            "▫️ уведомления о заявках туда, где вы реально читаете (Telegram/почта).\n\n"
            "<blockquote>⚠️ <b>Частая ошибка:</b> красивый дизайн без понятной структуры и призыва к действию.</blockquote>\n\n"
            "👉 <b>Какой этап у вас сейчас?</b> Только идея или уже есть структура? Напишите мне — подскажу оптимальный вариант под вашу задачу!"
        )
    },
    "2": {
        "title": "Гайд по ИИ-ботам и автоматизации",
        "keywords": ["2", "бот", "ии", "нейросет", "автоматизац", "чатбот", "ассистент"],
        "text": (
            "🤖 <b>ГАЙД: ИИ-боты и автоматизация в бизнесе</b>\n"
            "━━━━━━━━━━━━━━━\n"
            "ИИ-ассистент в Telegram или на сайте закрывает рутину и не даёт терять клиентов 24/7, даже когда вы заняты 🕒\n\n"
            "💡 <b>Где бот реально экономит время:</b>\n"
            "▪️ <b>Консультация 24/7</b> — отвечает на вопросы, пока вы спите.\n"
            "▪️ <b>Сбор заявок</b> — сам узнаёт имя, телефон и удобное время.\n"
            "▪️ <b>Полезные материалы</b> — гайды, прайсы и условия в пару кликов.\n"
            "▪️ <b>Подогрев клиента</b> — ведёт диалог до связи с руководителем.\n\n"
            "🛠️ <b>Из чего состоит запуск:</b>\n"
            "<code>1. Сценарий + база знаний (что бот знает и умеет)</code>\n"
            "<code>2. Подключение ИИ-модели и логики диалога</code>\n"
            "<code>3. Интеграция с Telegram/сайтом + уведомления менеджеру</code>\n\n"
            "<blockquote>⚠️ <b>Главная ошибка:</b> делать «просто отвечалку». Сильный бот — это воронка: приветствие → польза/гайд → задача → контакт.</blockquote>\n\n"
            "🚀 <b>Хотите понять, что автоматизировать первым?</b> Напишите, чем занимаетесь — предложу простой и быстрый старт!"
        )
    },
    "3": {
        "title": "Гайд по продвижению и рекламе",
        "keywords": ["3", "реклам", "продвижен", "трафик", "маркетинг", "окупаем", "бюджет", "директ", "калькулятор"],
        "text": (
            "🚀 <b>ГАЙД: Как получать заявки с рекламы без слива бюджета</b>\n"
            "━━━━━━━━━━━━━━━\n"
            "Чтобы реклама окупалась, недостаточно «запустить объявление». Держите 3 опоры 📊\n\n"
            "🎯 <b>1. Оффер (предложение)</b>\n"
            "<blockquote>Люди кликают не на «услуги», а на решение своей проблемы.</blockquote>\n"
            "▪️ «Сайт под ключ за 7 дней»\n"
            "▪️ «Бесплатный разбор вашей идеи»\n"
            "▪️ «Гайд + консультация бесплатно»\n\n"
            "🌀 <b>2. Воронка</b>\n"
            "<code>Реклама → Понятный блок на сайте → Быстрый контакт (чат/кнопка)</code>\n"
            "Если после клика человек не понимает, что делать дальше — бюджет сгорает 🔥\n\n"
            "📈 <b>3. Метрики, за которыми следим</b>\n"
            "▪️ <b>CTR</b> — цепляет ли объявление.\n"
            "▪️ <b>CPL</b> — стоимость одного контакта/заявки.\n"
            "▪️ <b>Конверсия</b> — сколько заявок доходит до цели.\n\n"
            "<blockquote>⚠️ <b>Частая ошибка:</b> менять всё сразу. Тестируйте по одному элементу: заголовок → оффер → кнопку.</blockquote>\n\n"
            "👉 <b>Планируете рекламу с нуля или хотите перезапустить текущую?</b> Напишите, что уже пробовали — дам пару практических идей!"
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


async def safe_reply(message: types.Message, text: str):
    text = md_to_html(text)
    try:
        await message.reply(text, parse_mode=ParseMode.HTML)
    except Exception:
        await message.reply(text, parse_mode=None)


async def safe_send(chat_id, text: str):
    text = md_to_html(text)
    try:
        await bot.send_message(chat_id=chat_id, text=text, parse_mode=ParseMode.HTML)
    except Exception:
        await bot.send_message(chat_id=chat_id, text=text, parse_mode=None)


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


async def transcribe_audio_dify(file_bytes: bytes, user_id: str) -> str:
    url = "https://api.dify.ai/v1/audio-to-text"
    headers = {"Authorization": f"Bearer {DIFY_API_KEY}"}
    form = aiohttp.FormData()
    form.add_field("file", file_bytes, filename="voice.mp3", content_type="audio/mpeg")
    form.add_field("user", str(user_id))
    try:
        async with aiohttp.ClientSession() as session:
            async with session.post(url, headers=headers, data=form) as resp:
                if resp.status != 200:
                    return ""
                data = await resp.json()
                return str(data.get("text", "")).strip()
    except Exception as e:
        print("STT ошибка:", e)
        return ""


async def notify_admin(text: str):
    if not ADMIN_ID:
        print("ADMIN_ID не задан! Уведомление не отправлено.")
        return
    text = md_to_html(text)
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
    track_tg_user(user_obj, stage_info)

    username = f"@{user_obj.username}" if user_obj.username else "без username"
    client_label = f"{html.escape(user_obj.full_name)} ({html.escape(username)}, ID: <code>{user_obj.id}</code>)"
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

    text = (
        f"{header}\n\n"
        f"👤 <b>Клиент:</b> {client_label}\n"
        f"📝 <b>Написал:</b> {client_msg_safe}\n\n"
        f"🏷 <b>Этап:</b> {info_safe}\n\n"
        f"🤖 <b>Ответ Макса:</b>\n{bot_answer_safe}"
    )
    await notify_admin(text)


def build_start_text_for_client():
    return (
        "👋 <b>Здравствуйте! Меня зовут Макс, я ваш ИИ-ассистент.</b>\n"
        "━━━━━━━━━━━━━━━\n"
        "✨ Помогу подобрать услугу, подскажу стоимость и сроки, отвечу на любые вопросы.\n\n"
        "🎁 <b>В подарок у нас есть бесплатные гайды на выбор:</b>\n"
        "1️⃣ 🌐 Гайд по созданию сайтов\n"
        "2️⃣ 🤖 Гайд по ИИ-ботам и автоматизации\n"
        "3️⃣ 🚀 Гайд по продвижению и рекламе\n\n"
        "🔥 <b>Специальное предложение для новых клиентов:</b>\n"
        "<blockquote>📈 А еще помогу запустить <b>бесплатный трафик</b> на ваш сайт и подарю <b>бонус до 10 000 рублей</b> на первый рекламный кабинет! 💰</blockquote>\n\n"
        "👇 <b>С чего начнём?</b>\n"
        "Напишите цифру гайда (1, 2 или 3), чтобы я сразу его прислал, или просто опишите вашу задачу текстом / голосовым сообщением."
    )


@dp.message(CommandStart())
async def cmd_start(message: types.Message):
    global last_guest_id

    user_id = str(message.from_user.id)
    is_admin = (ADMIN_ID is not None and message.from_user.id == ADMIN_ID)

    if is_admin:
        await safe_reply(
            message,
            "👋 <b>Привет, Босс!</b> Я на связи.\n\n"
            "Команды или обычный текст:\n"
            "<code>/stats</code> или «какая статистика»\n"
            "<code>/active</code> или «кто на связи»\n"
            "<code>/broadcast текст</code> или «рассылка: текст»\n"
            "<code>/promo текст</code>\n"
            "<code>/guest текст</code> — передать последнему гостю"
        )
        return

    active_guests[user_id] = {
        "name": message.from_user.full_name,
        "username": message.from_user.username or "",
        "last_seen": time.time(),
    }
    last_guest_id = user_id
    track_tg_user(message.from_user, "1 | Этап: Начало переписки")

    await safe_reply(message, build_start_text_for_client())

    if user_id not in started_notified:
        started_notified.add(user_id)

        username = f"@{message.from_user.username}" if message.from_user.username else "без username"
        payload = ""
        parts = (message.text or "").split(maxsplit=1)
        if len(parts) > 1:
            payload = html.escape(parts[1].strip())

        source_note = f"\n🔗 <b>Источник/метка:</b> <code>{payload}</code>" if payload else ""

        await notify_admin(
            f"🟢 <b>ЭТАП 1 — НОВЫЙ ПОЛЬЗОВАТЕЛЬ ОТКРЫЛ БОТА (Начало переписки)</b>\n\n"
            f"👤 <b>Клиент:</b> {html.escape(message.from_user.full_name)} "
            f"({html.escape(username)}, ID: <code>{message.from_user.id}</code>){source_note}\n"
            f"💬 <b>Действие:</b> нажал(а) «Запустить» (/start)"
        )


def extract_guide_by_text(text: str):
    t = (text or "").lower()
    if any(k in t for k in ["окупаем", "бюджет", "реклам", "директ", "продвижен", "трафик", "маркетинг", "калькулятор"]):
        return GUIDES["3"]
    if any(k in t for k in ["сайт", "лендинг", "магазин", "веб"]):
        return GUIDES["1"]
    if any(k in t for k in ["бот", "ии", "нейросет", "автоматизац", "чатбот", "ассистент"]):
        return GUIDES["2"]
    return GUIDES["3"]


def detect_guide_choice(text: str):
    if not text:
        return None

    t = text.strip().lower()
    t_clean = re.sub(r"[^\w\s]", "", t).strip()

    if t_clean in GUIDES:
        return GUIDES[t_clean]

    guide_intent_words = ["гайд", "пособие", "инструкц", "руководств", "материал"]
    if not any(w in t_clean for w in guide_intent_words):
        return None

    for key, guide in GUIDES.items():
        if key in t_clean.split():
            return guide
        for kw in guide["keywords"]:
            if kw in ("1", "2", "3"):
                continue
            if kw in t_clean:
                return guide

    return extract_guide_by_text(t_clean)


async def handle_admin_to_guest(message: types.Message, admin_text: str):
    global last_guest_id

    if not last_guest_id or last_guest_id not in active_guests:
        await safe_reply(
            message,
            "⚠️ Сейчас нет активных гостей, кому можно передать предложение. "
            "Дождись, пока кто-нибудь напишет боту, и повтори."
        )
        return

    guest_id = last_guest_id
    guest_info = active_guests.get(guest_id, {})
    guest_name = guest_info.get("name", "Гость")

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

        clean_answer = re.sub(r"\[\[STAGE:.*?\]\]", "", raw_answer, flags=re.DOTALL | re.IGNORECASE).strip()

        if not clean_answer:
            await safe_reply(message, "⚠️ Dify не вернул текст для гостя. Попробуй ещё раз.")
            return

        try:
            await safe_send(chat_id=guest_id, text=clean_answer)
        except Exception as e:
            err = str(e).lower()
            if "blocked" in err or "forbidden" in err or "chat not found" in err:
                if guest_id in state["tg_users"]:
                    state["tg_users"][guest_id]["blocked"] = True
                    save_state()
            raise

        if guest_id in active_guests:
            active_guests[guest_id]["last_seen"] = time.time()

        await notify_admin(
            f"✅ <b>ПРЕДЛОЖЕНИЕ ОТПРАВЛЕНО ГОСТЮ</b>\n\n"
            f"👤 <b>Кому:</b> {html.escape(guest_name)} (ID: <code>{guest_id}</code>)\n"
            f"📝 <b>Твоё указание:</b> {html.escape(admin_text)}\n\n"
            f"🤖 <b>Отправлено гостю:</b>\n{html.escape(clean_answer)}"
        )

    except Exception as e:
        await safe_reply(message, f"Ошибка при отправке гостю: {e}")


@dp.message()
async def handle_message(message: types.Message):
    global last_guest_id

    if message.text and message.text.startswith("/"):
        if ADMIN_ID and message.from_user.id == ADMIN_ID:
            if message.text.startswith("/stats"):
                await safe_reply(message, build_stats_text())
                return
            if message.text.startswith("/active"):
                await safe_reply(message, build_active_text(24))
                return
            if message.text.startswith("/guest"):
                admin_text = message.text[len("/guest"):].strip()
                if admin_text:
                    await handle_admin_to_guest(message, admin_text)
                else:
                    await safe_reply(message, "Использование: <code>/guest Предложи гостю скидку 10 000 рублей</code>")
                return
            if message.text.startswith("/broadcast") or message.text.startswith("/promo"):
                cmd = "/broadcast" if message.text.startswith("/broadcast") else "/promo"
                promo_text = message.text[len(cmd):].strip()
                if not promo_text and message.reply_to_message:
                    promo_text = message.reply_to_message.text or ""
                if not promo_text:
                    await safe_reply(message, f"Напишите: <code>{cmd} Текст рассылки</code> или ответьте на сообщение командой.")
                    return
                sent, failed, blocked = await broadcast_to_tg(promo_text)
                await safe_reply(
                    message,
                    f"📣 <b>Рассылка завершена</b>\n"
                    f"Доставлено: {sent}\n"
                    f"Ошибок: {failed}\n"
                    f"Заблокировали: {blocked}"
                )
                return
        return

    user_id = str(message.from_user.id)
    is_admin = (ADMIN_ID is not None and message.from_user.id == ADMIN_ID)

    if is_admin and message.text:
        action, payload = detect_admin_natural(message.text)
        if action == "stats":
            await safe_reply(message, build_stats_text())
            return
        if action == "active":
            await safe_reply(message, build_active_text(24))
            return
        if action in ("promo", "promo_active"):
            if not payload:
                await safe_reply(message, "Услышал про рассылку, но не понял текст. Напишите: <code>Рассылка: ваш текст</code>")
                return
            sent, failed, blocked = await broadcast_to_tg(
                payload,
                only_active_hours=24 if action == "promo_active" else 0
            )
            await safe_reply(
                message,
                f"📣 <b>Рассылка завершена</b>\nДоставлено: {sent}\nОшибок: {failed}\nЗаблокировали: {blocked}"
            )
            return

        lower = message.text.lower()
        has_action = any(k in lower for k in ADMIN_TO_GUEST_ACTIONS)
        has_target = any(k in lower for k in ADMIN_TO_GUEST_TARGETS)

        if has_action and has_target:
            await handle_admin_to_guest(message, message.text)
            return

    if not is_admin:
        active_guests[user_id] = {
            "name": message.from_user.full_name,
            "username": message.from_user.username or "",
            "last_seen": time.time(),
        }
        last_guest_id = user_id
        track_tg_user(message.from_user)

    conversation_id = user_conversations.get(user_id, "")
    if not conversation_id:
        rec = state["tg_users"].get(user_id, {})
        if rec.get("conversation_id"):
            conversation_id = rec["conversation_id"]
            user_conversations[user_id] = conversation_id
    is_first_contact = False

    if not conversation_id:
        conversation_id = await get_last_conversation_id(user_id)
        if conversation_id:
            user_conversations[user_id] = conversation_id
            if user_id in state["tg_users"]:
                state["tg_users"][user_id]["conversation_id"] = conversation_id
                save_state()
        else:
            if user_id not in notified_new_users:
                is_first_contact = True

    if user_id not in notified_new_users:
        notified_new_users.add(user_id)

    if not is_admin and message.text:
        chosen_guide = detect_guide_choice(message.text)
        if chosen_guide:
            await safe_reply(message, chosen_guide["text"])
            await send_stage_notification(
                user_obj=message.from_user,
                user_msg_text=f"[Выбор бесплатного гайда] {message.text}",
                clean_bot_answer=f"Выдан: {chosen_guide['title']}",
                stage_info="2 | Этап: Консультация / предложение (выбран гайд)"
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

            if is_admin:
                transcript = await transcribe_audio_dify(mp3_bytes, user_id)
                if transcript:
                    action, promo_payload = detect_admin_natural(transcript)
                    if action == "stats":
                        await safe_reply(message, build_stats_text())
                        return
                    if action == "active":
                        await safe_reply(message, build_active_text(24))
                        return
                    if action in ("promo", "promo_active"):
                        if not promo_payload:
                            await safe_reply(message, "Услышал про рассылку, но не понял текст. Скажите: «Рассылка: ваш текст»")
                            return
                        sent, failed, blocked = await broadcast_to_tg(
                            promo_payload,
                            only_active_hours=24 if action == "promo_active" else 0
                        )
                        await safe_reply(
                            message,
                            f"📣 <b>Рассылка завершена</b>\nДоставлено: {sent}\nОшибок: {failed}\nЗаблокировали: {blocked}"
                        )
                        return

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
            if user_id in state["tg_users"]:
                state["tg_users"][user_id]["conversation_id"] = new_conv_id
                save_state()

        stage_match = re.search(r"\[\[STAGE:(.*?)\]\]", raw_answer, flags=re.DOTALL | re.IGNORECASE)
        stage_from_ai = stage_match.group(1).strip() if stage_match else ""

        clean_answer = re.sub(r"\[\[STAGE:.*?\]\]", "", raw_answer, flags=re.DOTALL | re.IGNORECASE).strip()

        if clean_answer and ("[ссылка на гайд]" in clean_answer.lower() or "ссылка на гайд" in clean_answer.lower()):
            g = extract_guide_by_text(client_msg_for_admin + " " + clean_answer)
            clean_answer = g["text"]

        if clean_answer:
            await safe_reply(message, clean_answer)
        else:
            await safe_reply(message, "Макс задумался и не смог ответить. Попробуйте еще раз.")

        if not is_admin:
            final_stage = classify_stage(is_first_contact, client_msg_for_admin, stage_from_ai)
            await send_stage_notification(
                user_obj=message.from_user,
                user_msg_text=client_msg_for_admin,
                clean_bot_answer=clean_answer,
                stage_info=final_stage
            )

    except Exception as e:
        await safe_reply(message, f"Ошибочка: {e}")


SITE_ALLOWED_ORIGINS = {
    "https://fest-vedu.ru",
    "https://www.fest-vedu.ru",
}


def _site_cors_headers(request):
    origin = request.headers.get("Origin", "")
    headers = {"Vary": "Origin"}
    if origin in SITE_ALLOWED_ORIGINS:
        headers["Access-Control-Allow-Origin"] = origin
        headers["Access-Control-Allow-Methods"] = "POST, OPTIONS"
        headers["Access-Control-Allow-Headers"] = "Content-Type"
    return headers


async def site_chat_options(request: web.Request):
    return web.Response(status=204, headers=_site_cors_headers(request))


async def site_chat(request: web.Request):
    headers_out = _site_cors_headers(request)
    origin = request.headers.get("Origin", "")
    if origin not in SITE_ALLOWED_ORIGINS:
        return web.json_response({"ok": False, "error": "Origin not allowed"}, status=403, headers=headers_out)
    if not DIFY_API_KEY:
        return web.json_response({"ok": False, "error": "DIFY_API_KEY is not configured"}, status=503, headers=headers_out)

    try:
        data = await request.json()
    except Exception:
        return web.json_response({"ok": False, "error": "Expected JSON"}, status=400, headers=headers_out)

    query = str(data.get("message", "")).strip()[:6000]
    visitor_id = re.sub(r"[^a-zA-Z0-9_\-]", "", str(data.get("visitor_id", "")))[:100]
    conversation_id = str(data.get("conversation_id", "")).strip()[:200]
    visitor_name = str(data.get("visitor_name", "Посетитель сайта")).strip()[:120]
    if not query or not visitor_id:
        return web.json_response({"ok": False, "error": "message and visitor_id are required"}, status=400, headers=headers_out)

    dify_payload = {
        "inputs": {},
        "query": query,
        "response_mode": "streaming",
        "user": "site_" + visitor_id,
    }
    if conversation_id:
        dify_payload["conversation_id"] = conversation_id
    dify_headers = {
        "Authorization": f"Bearer {DIFY_API_KEY}",
        "Content-Type": "application/json",
    }

    answer_parts = []
    new_conversation_id = conversation_id
    try:
        timeout = aiohttp.ClientTimeout(total=150)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.post(
                "https://api.dify.ai/v1/chat-messages",
                json=dify_payload,
                headers=dify_headers,
            ) as resp:
                if resp.status != 200:
                    detail = (await resp.text())[:1000]
                    return web.json_response({"ok": False, "error": f"Dify API {resp.status}: {detail}"}, status=502, headers=headers_out)
                async for raw_line in resp.content:
                    line = raw_line.decode("utf-8", errors="ignore").strip()
                    if not line.startswith("data:"):
                        continue
                    raw_event = line[5:].strip()
                    if raw_event == "[DONE]":
                        break
                    try:
                        event = json.loads(raw_event)
                    except json.JSONDecodeError:
                        continue
                    if event.get("conversation_id"):
                        new_conversation_id = event["conversation_id"]
                    if event.get("event") in ("agent_message", "message"):
                        piece = event.get("answer", "")
                        if piece:
                            answer_parts.append(piece)
                    if event.get("event") == "message_end" and event.get("conversation_id"):
                        new_conversation_id = event["conversation_id"]
    except asyncio.TimeoutError:
        return web.json_response({"ok": False, "error": "Dify response timed out"}, status=504, headers=headers_out)
    except Exception as exc:
        print("Ошибка чата сайта:", repr(exc))
        return web.json_response({"ok": False, "error": "Chat service temporarily unavailable"}, status=502, headers=headers_out)

    answer = "".join(answer_parts).strip()
    if not answer:
        answer = "Не удалось получить ответ. Попробуйте ещё раз."

    stage = classify_stage(not bool(conversation_id), query, "")
    track_site_visitor(visitor_id, visitor_name, query, str(new_conversation_id or ""))

    notification = (
        "🌐 <b>СООБЩЕНИЕ С САЙТА</b>\n\n"
        f"👤 <b>Посетитель:</b> {html.escape(visitor_name)}\n"
        f"🆔 <b>ID:</b> <code>{html.escape(visitor_id)}</code>\n"
        f"💬 <b>Диалог:</b> <code>{html.escape(str(new_conversation_id or '—'))}</code>\n\n"
        f"📝 <b>Сообщение:</b>\n{html.escape(query[:2500])}\n\n"
        f"🤖 <b>Макс:</b>\n{html.escape(answer[:3000])}\n\n"
        f"🏷 <b>Этап:</b> {html.escape(stage)}"
    )
    await notify_admin(notification)
    return web.json_response(
        {"ok": True, "answer": answer, "conversation_id": new_conversation_id},
        headers=headers_out,
    )


async def dify_notify(request: web.Request):
    if not BRIDGE_WEBHOOK_SECRET:
        return web.json_response({"ok": False, "error": "BRIDGE_WEBHOOK_SECRET is not configured"}, status=503)

    supplied_secret = request.headers.get("X-Bridge-Secret", "")
    if not supplied_secret or not __import__("hmac").compare_digest(supplied_secret, BRIDGE_WEBHOOK_SECRET):
        return web.json_response({"ok": False, "error": "Unauthorized"}, status=401)

    try:
        payload = await request.json()
    except Exception:
        return web.json_response({"ok": False, "error": "Expected JSON"}, status=400)

    visitor = str(payload.get("visitor_name") or payload.get("user") or "Посетитель сайта")[:200]
    visitor_id = str(payload.get("visitor_id") or payload.get("user_id") or "не указан")[:200]
    conversation_id = str(payload.get("conversation_id") or "не указан")[:200]
    user_message = str(payload.get("message") or payload.get("query") or "")[:3000]
    bot_answer = str(payload.get("answer") or payload.get("response") or "")[:4000]
    stage = str(payload.get("stage") or "2 | Этап: Консультация / предложение")[:300]

    if not user_message and not bot_answer:
        return web.json_response({"ok": False, "error": "message/query or answer/response is required"}, status=400)

    track_site_visitor(visitor_id, visitor, user_message, conversation_id if conversation_id != "не указан" else "")

    stage_lower = stage.lower()
    if stage_lower.startswith("3") or "заявк" in stage_lower or "контакт" in stage_lower:
        header = "🔥 <b>САЙТ — ЭТАП 3: ЗАЯВКА / КОНТАКТ</b>"
    elif stage_lower.startswith("1") or "начало" in stage_lower:
        header = "🟢 <b>САЙТ — НОВЫЙ ДИАЛОГ</b>"
    else:
        header = "📌 <b>САЙТ — КОНСУЛЬТАЦИЯ</b>"

    message_text = (
        f"{header}\n\n"
        f"🌐 <b>Источник:</b> сайт fest-vedu.ru\n"
        f"👤 <b>Посетитель:</b> {html.escape(visitor)}\n"
        f"🆔 <b>ID посетителя:</b> <code>{html.escape(visitor_id)}</code>\n"
        f"💬 <b>ID диалога:</b> <code>{html.escape(conversation_id)}</code>\n\n"
        f"📝 <b>Сообщение:</b>\n{html.escape(user_message or '—')}\n\n"
        f"🤖 <b>Ответ Макса:</b>\n{html.escape(bot_answer or '—')}\n\n"
        f"🏷 <b>Этап:</b> {html.escape(stage)}"
    )
    await notify_admin(message_text)
    return web.json_response({"ok": True})


async def web_server():
    app = web.Application()
    app.router.add_get("/", lambda r: web.Response(text="Bot is alive!"))
    app.router.add_post("/dify-notify", dify_notify)
    app.router.add_options("/site-chat", site_chat_options)
    app.router.add_post("/site-chat", site_chat)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", int(os.getenv("PORT", 8080)))
    await site.start()


async def main():
    if not ADMIN_ID:
        print("ВНИМАНИЕ: переменная ADMIN_ID не задана!")
    load_state()
    await bot.delete_webhook(drop_pending_updates=True)
    asyncio.create_task(web_server())
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
