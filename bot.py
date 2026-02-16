import requests

TOKEN = "8558370534:AAHqHCg0jcpK3AHh2Vp_z5KUlB6RfQUpybQ"
CHAT_ID = "813863740"

url = f"https://api.telegram.org/bot{TOKEN}/sendMessage"

response = requests.post(url, json={
    "chat_id": CHAT_ID,
    "text": "✅ Тестовое сообщение. Бот работает!"
})

print(response.status_code)
print(response.text)
