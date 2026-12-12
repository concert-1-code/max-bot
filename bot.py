import os
import asyncio
from aiogram import Bot, Dispatcher, types
from aiogram.enums import ParseMode
from aiogram.client.default import DefaultBotProperties
from openai import OpenAI

# Ñþäà âñòàâü ñâîè êëþ÷è
TELEGRAM_TOKEN = "ÂÑÒÀÂÜ_ÑÂÎÉ_ÒÎÊÅÍ_ÎÒ_BOTFATHER"
OPENAI_API_KEY = "ÂÑÒÀÂÜ_ÑÂÎÉ_ÊËÞ×_ÎÒ_OPENAI"

bot = Bot(token=TELEGRAM_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
dp = Dispatcher()
client = OpenAI(api_key=OPENAI_API_KEY)

@dp.message()
async def handle_message(message: types.Message):
    await bot.send_chat_action(chat_id=message.chat.id, action="typing")
    try:
        response = client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[
                {"role": "system", "content": "Òû — Ìàêñ, ïðîäâèíóòûé ÈÈ-àññèñòåíò è ñòðàòåãè÷åñêèé ïàðòíåð Ìàêñèìà Ëîãèíîâ. Îáùàéñÿ âåæëèâî, äðóæåëþáíî, ïðîôåññèîíàëüíî è ïî äåëó."},
                {"role": "user", "content": message.text}
            ]
        )
        answer = response.choices[0].message.content
        await message.reply(answer)
    except Exception as e:
        await message.reply(f"Îøèáî÷êà: {e}")

async def main():
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
