"""Load configuration from environment. Keys never in code."""
import os
from pathlib import Path

from dotenv import load_dotenv

# Load .env from bot directory or project root
env_path = Path(__file__).resolve().parent / ".env"
if not env_path.exists():
    env_path = Path(__file__).resolve().parent.parent / ".env"
load_dotenv(env_path)


def get(key: str, default: str = "") -> str:
    return os.environ.get(key, default).strip()


# Required for bot
TELEGRAM_BOT_TOKEN = get("TELEGRAM_BOT_TOKEN")
ANTHROPIC_API_KEY = get("ANTHROPIC_API_KEY")
SUPABASE_URL = get("SUPABASE_URL")
SUPABASE_SERVICE_KEY = get("SUPABASE_SERVICE_KEY")

# Optional (alarm backup SMS)
TWILIO_ACCOUNT_SID = get("TWILIO_ACCOUNT_SID")
TWILIO_AUTH_TOKEN = get("TWILIO_AUTH_TOKEN")
TWILIO_PHONE_NUMBER = get("TWILIO_PHONE_NUMBER")

# Optional (commute)
GOOGLE_MAPS_API_KEY = get("GOOGLE_MAPS_API_KEY")

# Optional webhook
WEBHOOK_URL = get("WEBHOOK_URL")

# Message policy (from scope)
MAX_UNSOLICITED_MESSAGES_PER_DAY = 5
DEFAULT_QUIET_HOURS_START = 23  # 11pm
DEFAULT_QUIET_HOURS_END = 6     # 6am
TELEGRAM_MESSAGE_MAX_LENGTH = 4096
