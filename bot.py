import os
import io
import re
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

# Память для диалогов
user_conversations = {}

# Пользователи, по которым уже отправляли уведомление о старте диалога
notified_new_users = set()

# Ключевые слова-подстраховка, если ИИ забудет метку этапа
HANDOFF_KEYWORDS = [
    "руководител", "менеджер", "позвони", "перезвон", "связь", "связаться",
    "заказ", "оформить", "купить", "цена", "стоимость", "сколько стоит",
    "консультац", "договор", "счет", "оплата", "встреч", "созвон"
]
PHONE_REGEX = re.compile(r"(\+?\d[\d\s\-\(\)]{7,}\d)")
EMAIL_REGEX = re.compile(r"[\w\.-]+@[\w\.-]+\.\w+")


# Безопасная отправка ответа клиенту (если HTML сломается — отправит простым текстом)
async def safe_reply(message: types.Message, text: str):
    try:
        await message.reply(text, parse_mode=ParseMode.HTML)
    except Exception:
        await message.reply(text, parse_mode=None)


# 2. Вспомогательная функция для чтения ответа Dify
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


# 3. Получение последнего conversation_id из Dify (чтобы сессия не сбрасывалась после сна Render)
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


# 4. Конвертация OGG (Telegram voice) -> MP3 для Dify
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


# 5. Загрузка файла в Dify (/v1/files/upload)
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


# 6. Уведомление админа в Telegram
async def notify_admin(text: str):
    if not ADMIN_ID:
        print("ADMIN_ID не задан! Уведомление не отправлено.")
        return
    try:
        chunks = [text[i:i + 3800] for i in range(0, len(text), 3800)]
        for chunk in chunks:
            await bot.send_message(chat_id=ADMIN_ID, text=chunk, parse_mode=ParseMode.HTML)
    except Exception as e:
        print(f"Ошибка отправки уведомления админу: {e}")


# 7. Формирование уведомления по этапу переписки
async def send_stage_notification(
    user_obj: types.User,
    user_msg_text: str,
    clean_bot_answer: str,
    stage_info: str,
    is_first_contact: bool,
    fallback_reason: str = ""
):
    username = f"@{user_obj.username}" if user_obj.username else "без username"
    client_label = f"{html.escape(user_obj.full_name)} ({html.escape(username)}, ID: <code>{user_obj.id}</code>)"
    client_msg_safe = html.escape(user_msg_text[:1000])
    bot_answer_safe = html.escape(clean_bot_answer[:2000])

    if stage_info:
        info_lower = stage_info.lower()
        info_safe = html.escape(stage_info)

        if (
            info_lower.startswith("3")
            or "руководител" in info_lower
            or "время:" in info_lower
            or "контакт:" in info_lower
        ):
            header = "🔥 <b>ЭТАП 3 — КЛИЕНТ ХОЧЕТ СВЯЗАТЬСЯ С РУКОВОДИТЕЛЕМ</b>"
        elif (
            info_lower.startswith("2")
            or "предложение" in info_lower
            or "тема:" in info_lower
        ):
            header = "📌 <b>ЭТАП 2 — ПРЕДЛОЖЕНИЕ / КОНСУЛЬТАЦИЯ</b>"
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
        return

    if is_first_contact:
        text = (
            f"🟢 <b>ЭТАП 1 — НОВАЯ ПЕРЕПИСКА (Начало диалога)</b>\n\n"
            f"👤 <b>Клиент:</b> {client_label}\n"
            f"📝 <b>Первое сообщение:</b> {client_msg_safe}\n\n"
            f"🤖 <b>Ответ Макса:</b>\n{bot_answer_safe}"
        )
        await notify_admin(text)
        return

    if fallback_reason:
        text = (
            f"⚠️ <b>ВАЖНОЕ СООБЩЕНИЕ ({html.escape(fallback_reason)})</b>\n\n"
            f"👤 <b>Клиент:</b> {client_label}\n"
            f"📝 <b>Написал:</b> {client_msg_safe}\n\n"
            f"🤖 <b>Ответ Макса:</b>\n{bot_answer_safe}"
        )
        await notify_admin(text)


# 8. Обработчик сообщений (текст + голосовые)
@dp.message()
async def handle_message(message: types.Message):
    user_id = str(message.from_user.id)
    is_admin = (ADMIN_ID is not None and message.from_user.id == ADMIN_ID)

    conversation_id = user_conversations.get(user_id, "")
    is_first_contact = False

    # Восстановление диалога после сна Render
    if not conversation_id:
        conversation_id = await get_last_conversation_id(user_id)
        if conversation_id:
            user_conversations[user_id] = conversation_id
        else:
            if user_id not in notified_new_users:
                is_first_contact = True

    if user_id not in notified_new_users:
        notified_new_users.add(user_id)

    await bot.send_chat_action(chat_id=message.chat.id, action="typing")

    payload = None
    client_msg_for_admin = ""

    # --- ВЕТКА 1: ГОЛОСОВОЕ СООБЩЕНИЕ ---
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
                "query": "Пользователь отправил голосовое сообщение. Послушай его и ответь на его содержание.",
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

    # --- ВЕТКА 2: ТЕКСТОВОЕ СООБЩЕНИЕ ---
    elif message.text:
        client_msg_for_admin = message.text
        payload = {
            "inputs": {},
            "query": message.text,
            "response_mode": "streaming",
            "conversation_id": conversation_id,
            "user": user_id,
        }

    # --- ВЕТКА 3: ВСЁ ОСТАЛЬНОЕ ---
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

        # Извлекаем служебную метку этапа [[STAGE:...]]
        stage_match = re.search(r"\[\[STAGE:(.*?)\]\]", raw_answer, flags=re.DOTALL | re.IGNORECASE)
        stage_info = stage_match.group(1).strip() if stage_match else ""

        # Убираем метку из ответа клиенту
        clean_answer = re.sub(r"\[\[STAGE:.*?\]\]", "", raw_answer, flags=re.DOTALL | re.IGNORECASE).strip()

        # Отправляем клиенту чистый ответ
        if clean_answer:
            await safe_reply(message, clean_answer)
        else:
            await safe_reply(message, "Макс задумался и не смог ответить. Попробуйте еще раз.")

        # --- УВЕДОМЛЕНИЯ АДМИНУ (только по чужим диалогам) ---
        if not is_admin:
            fallback_reason = ""
            lower_msg = client_msg_for_admin.lower()

            if PHONE_REGEX.search(client_msg_for_admin) or EMAIL_REGEX.search(client_msg_for_admin):
                fallback_reason = "Клиент оставил контакт"
            elif any(k in lower_msg for k in HANDOFF_KEYWORDS):
                fallback_reason = "Ключевые слова заявки/связи с руководителем"

            if is_first_contact or stage_info or fallback_reason:
                await send_stage_notification(
                    user_obj=message.from_user,
                    user_msg_text=client_msg_for_admin,
                    clean_bot_answer=clean_answer,
                    stage_info=stage_info,
                    is_first_contact=is_first_contact,
                    fallback_reason=fallback_reason
                )

    except Exception as e:
        await safe_reply(message, f"Ошибочка: {e}")


# Фейковый сайт для Render (health-check)
async def web_server():
    app = web.Application()
    app.router.add_get("/", lambda r: web.Response(text="Bot is alive!"))
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", int(os.getenv("PORT", 8080)))
    await site.start()


# 9. Запуск
async def main():
    if not ADMIN_ID:
        print("ВНИМАНИЕ: переменная ADMIN_ID не задана!")
    await bot.delete_webhook(drop_pending_updates=True)
    asyncio.create_task(web_server())
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
