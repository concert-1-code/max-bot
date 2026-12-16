import os
import io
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

# 1. СНАЧАЛА создаем бота и диспетчер
bot = Bot(token=TELEGRAM_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
dp = Dispatcher()

# Память для диалогов
user_conversations = {}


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
                else:
                    print(f"Не удалось получить историю диалогов: {resp.status}")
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


# 6. Обработчик сообщений (текст + голосовые)
@dp.message()
async def handle_message(message: types.Message):
    user_id = str(message.from_user.id)
    conversation_id = user_conversations.get(user_id, "")

    # Если после перезапуска Render память очистилась — восстанавливаем диалог из Dify
    if not conversation_id:
        conversation_id = await get_last_conversation_id(user_id)
        if conversation_id:
            user_conversations[user_id] = conversation_id

    await bot.send_chat_action(chat_id=message.chat.id, action="typing")

    payload = None

    # --- ВЕТКА 1: ГОЛОСОВОЕ СООБЩЕНИЕ ---
    if message.voice:
        try:
            # Скачиваем OGG из Telegram
            file = await bot.get_file(message.voice.file_id)
            ogg_io = io.BytesIO()
            await bot.download_file(file.file_path, destination=ogg_io)
            ogg_bytes = ogg_io.getvalue()

            # Конвертируем в MP3
            mp3_bytes = await convert_ogg_to_mp3(ogg_bytes)

            # Загружаем в Dify и получаем upload_file_id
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
            await message.reply(f"Не смог обработать голосовое: {e}")
            return

    # --- ВЕТКА 2: ТЕКСТОВОЕ СООБЩЕНИЕ ---
    elif message.text:
        payload = {
            "inputs": {},
            "query": message.text,
            "response_mode": "streaming",
            "conversation_id": conversation_id,
            "user": user_id,
        }

    # --- ВЕТКА 3: ВСЁ ОСТАЛЬНОЕ ---
    else:
        await message.reply("Я пока умею понимать только текстовые и голосовые сообщения. Напиши мне текстом или отправь голосовое! ✍️🎤")
        return

    headers = {
        "Authorization": f"Bearer {DIFY_API_KEY}",
        "Content-Type": "application/json",
    }

    try:
        answer, new_conv_id = await stream_dify_response(payload, headers)

        if new_conv_id:
            user_conversations[user_id] = new_conv_id

        if answer:
            await message.reply(answer)
        else:
            await message.reply("Макс задумался и не смог ответить. Попробуйте еще раз.")

    except Exception as e:
        await message.reply(f"Ошибочка: {e}")


# Фейковый сайт для Render (health-check)
async def web_server():
    app = web.Application()
    app.router.add_get("/", lambda r: web.Response(text="Bot is alive!"))
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", int(os.getenv("PORT", 8080)))
    await site.start()


# 7. Запуск
async def main():
    await bot.delete_webhook(drop_pending_updates=True)
    asyncio.create_task(web_server())
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
