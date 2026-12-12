import os
import asyncio
import aiohttp
from aiogram import Bot, Dispatcher, types
from aiogram.enums import ParseMode
from aiogram.client.default import DefaultBotProperties
from aiohttp import web

# Берем ключи из настроек Render (Environment Variables)
TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN")
DIFY_API_KEY = os.getenv("DIFY_API_KEY")

bot = Bot(token=TELEGRAM_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
dp = Dispatcher()

# Память для диалогов (чтобы Макс помнил контекст)
user_conversations = {}

@dp.message()
async def handle_message(message: types.Message):
    await bot.send_chat_action(chat_id=message.chat.id, action="typing")
    
    user_id = str(message.from_user.id)
    conversation_id = user_conversations.get(user_id, "")

    # Запрос к вашему агенту Максу в Dify
    payload = {
        "inputs": {},
        "query": message.text,
        "response_mode": "blocking",
        "conversation_id": conversation_id,
        "user": user_id
    }
    
    headers = {
        "Authorization": f"Bearer {DIFY_API_KEY}",
        "Content-Type": "application/json"
    }

    try:
        async with aiohttp.ClientSession() as session:
            async with session.post("https://api.dify.ai/v1/chat-messages", json=payload, headers=headers) as response:
                if response.status == 200:
                    data = await response.json()
                    answer = data.get("answer", "Не могу ответить.")
                    
                    # Сохраняем ID диалога для памяти
                    new_conv_id = data.get("conversation_id")
                    if new_conv_id:
                        user_conversations[user_id] = new_conv_id
                        
                    await message.reply(answer)
                else:
                    error_text = await response.text()
                    await message.reply(f"Ошибка Dify (Код {response.status}): {error_text}")
    except Exception as e:
        await message.reply(f"Ошибочка: {e}")

# Фейковый сайт, чтобы Render не выдавал ошибку
async def web_server():
    app = web.Application()
    app.router.add_get("/", lambda r: web.Response(text="Bot is alive!"))
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", int(os.getenv("PORT", 8080)))
    await site.start()

async def main():
    # ОЧИЩАЕМ СТАРЫЙ WEBHOOK, ЧТОБЫ БОТ ЗАРАБОТАЛ
    await bot.delete_webhook(drop_pending_updates=True)
    
    asyncio.create_task(web_server()) # Запускаем фейковый сайт
    await dp.start_polling(bot)       # Запускаем бота

if __name__ == "__main__":
    asyncio.run(main())
