@dp.message()
async def handle_message(message: types.Message):
    # Проверяем, пришел ли текст
    if not message.text:
        await message.reply("Я пока умею понимать только текстовые сообщения. Напиши мне текстом, и я с радостью помогу! ✍️")
        return

    await bot.send_chat_action(chat_id=message.chat.id, action="typing")
    
    user_id = str(message.from_user.id)
    conversation_id = user_conversations.get(user_id, "")

    payload = {
        "inputs": {},
        "query": message.text, # Теперь сюда точно попадет текст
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
