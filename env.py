from dotenv import load_dotenv
import os

load_dotenv()  # загружает .env

API_KEY     = os.getenv("API_KEY")
API_SECRET  = os.getenv("API_SECRET")
TG_TOKEN    = os.getenv("TELEGRAM_TOKEN")
TG_CHAT_ID  = os.getenv("TELEGRAM_CHAT_ID")
IS_TESTNET  = os.getenv("IS_TESTNET", "False") == "True"
# Python
TG_BOT_TOKEN = "8558370534:AAHqHCg0jcpK3AHh2Vp_z5KUlB6RfQUpybQ"
TG_CHAT_ID = "813863740"
