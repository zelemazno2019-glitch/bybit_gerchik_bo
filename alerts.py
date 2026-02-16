import requests
from env import TG_TOKEN, TG_CHAT_ID

def send_alert(text):
    """
    Отправляет сообщение в Telegram
    """
    url = f"https://api.telegram.org/bot{TG_TOKEN}/sendMessage"
    try:
        r = requests.post(url, json={
            "chat_id": TG_CHAT_ID,
            "text": text
        })
        if r.status_code != 200:
            print(f"Telegram alert failed: {r.status_code} {r.text}")
    except Exception as e:
        print(f"Telegram alert exception: {e}")
