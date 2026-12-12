import os
import asyncio
import aiohttp
import json
from aiogram import Bot, Dispatcher, types
from aiogram.enums import ParseMode
from aiogram.client.default import DefaultBotProperties
from aiohttp import web

# Берем ключи из настроек Render (Environment Variables)
TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN")
DIFY_API_KEY = os.getenv("DIFY_API_KEY")

bot = Bot(token=TELEGRAM_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
dp = Dispatcher()

# Память для диалогов
user_conversations = {}

async def stream_dify_response(payload, headers):
    """Функция для чтения потокового ответа от Dify (SSE)"""
    answer_text = ""
    conversation_id = ""
    
    async with aiohttp.ClientSession() as session:
        async with session.post("https://api.dify.ai/v1/chat-messages", json=payload, headers=headers) as response:
            if response.status != 200:
                error_text = await response.text()
                return f"Ошибка Dify (Код {response.status}): {error_text}", ""
            
            # Читаем поток данных
            async for line in response.content:
                line_str = line.decode('utf-8').strip()
                if line_str.startswith("data:"):
                    data_str = line_str[5:].strip()
                    if data_str == "[DONE]":
                        break
                    try:
                        data = json.loads(data_str)
                        # Ловим финальный ответ или промежуточные мысли агента
                        if data.get("event") in ["message", "agent_message"]:
                            answer_text += data.get("answer", "")
                        
                        # Сохраняем ID диалога
                        if data.get("conversation_id"):
                            conversation_id = data.get("conversation_id")
                    except json.JSONDecodeError:
                        continue
    return answer_text, conversation_id

@dp.message()
async def handle_message(message: types.Message):
    await bot.send_chat_action(chat_id=message.chat.id, action="typing")
    
    user_id = str(message.from_user.id)
    conversation_id = user_conversations.get(user_id, "")

    payload = {
        "inputs": {},
        "query": message.text,
        "response_mode": "streaming",
        "conversation_id": conversation_id,
        "user": user_id
    }
    
    headers = {
        "Authorization": f"Bearer {DIFY_API_KEY}",
        "Content-Type": "application/json"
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

# Фейковый сайт для Render
async def web_server():
    app = web.Application()
    app.router.add_get("/", lambda r: web.Response(text="Bot is alive!"))
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", int(os.getenv("PORT", 8080)))
    await site.start()

async def main():
    await bot.delete_webhook(drop_pending_updates=True)
    asyncio.create_task(web_server())
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
