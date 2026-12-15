"""Central configuration. Everything comes from the environment (.env); no keys in code."""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env", override=False)


def _bool(name: str, default: bool = False) -> bool:
    v = os.getenv(name)
    if v is None or v.strip() == "":
        return default
    return v.strip().lower() in {"1", "true", "yes", "on"}


def _str(name: str, default: str = "") -> str:
    v = os.getenv(name, default)
    # strip inline " # comment" that people paste into .env values (a '#' inside a value is kept)
    return re.sub(r"\s+#.*$", "", v).strip() if v else default


def _float(name: str, default: float) -> float:
    try:
        return float(_str(name, str(default)) or default)
    except ValueError:
        return default


@dataclass
class Settings:
    # partners
    gemini_api_key: str = field(default_factory=lambda: _str("GEMINI_API_KEY"))
    gemini_model: str = field(default_factory=lambda: _str("GEMINI_MODEL", "gemini-2.5-flash") or "gemini-2.5-flash")
    elevenlabs_api_key: str = field(default_factory=lambda: _str("ELEVENLABS_API_KEY"))
    elevenlabs_agent_id: str = field(default_factory=lambda: _str("ELEVENLABS_AGENT_ID"))
    elevenlabs_phone_number_id: str = field(default_factory=lambda: _str("ELEVENLABS_AGENT_PHONE_NUMBER_ID"))
    elevenlabs_voice_id: str = field(default_factory=lambda: _str("ELEVENLABS_VOICE_ID"))
    twilio_account_sid: str = field(default_factory=lambda: _str("TWILIO_ACCOUNT_SID"))
    twilio_auth_token: str = field(default_factory=lambda: _str("TWILIO_AUTH_TOKEN"))
    twilio_from: str = field(default_factory=lambda: _str("TWILIO_TRIAL_FROM") or _str("TWILIO_FROM"))
    nurse_1_phone: str = field(default_factory=lambda: _str("NURSE_1_PHONE"))
    nurse_2_phone: str = field(default_factory=lambda: _str("NURSE_2_PHONE"))
    guardian_phone: str = field(default_factory=lambda: _str("GUARDIAN_PHONE"))
    guardian_language: str = field(default_factory=lambda: _str("GUARDIAN_LANGUAGE", "ta") or "ta")
    telegram_bot_token: str = field(default_factory=lambda: _str("TELEGRAM_BOT_TOKEN"))
    telegram_chat_id: str = field(default_factory=lambda: _str("TELEGRAM_CHAT_ID"))
    guardian_telegram_chat_id: str = field(default_factory=lambda: _str("GUARDIAN_TELEGRAM_CHAT_ID"))
    webhook_secret: str = field(default_factory=lambda: _str("WEBHOOK_SECRET"))
    public_base_url: str = field(default_factory=lambda: _str("PUBLIC_BASE_URL").rstrip("/"))
    pi_host: str = field(default_factory=lambda: _str("PI_HOST"))

    # modes
    mock_apis: bool = field(default_factory=lambda: _bool("MOCK_APIS", True))
    simulate: bool = field(default_factory=lambda: _bool("SIMULATE", False))
    rppg: bool = field(default_factory=lambda: _bool("RPPG", False))   # experimental contactless heart rate

    # runtime
    live_bed: str = field(default_factory=lambda: _str("LIVE_BED", "04") or "04")
    server_host: str = field(default_factory=lambda: _str("SERVER_HOST", "127.0.0.1") or "127.0.0.1")
    server_port: int = field(default_factory=lambda: int(_float("SERVER_PORT", 8000)))
    camera_index: int = field(default_factory=lambda: int(_float("CAMERA_INDEX", 0)))

    # alert tuning
    alert_sustain_s: float = field(default_factory=lambda: _float("ALERT_SUSTAIN_S", 15))
    strong_pain_sustain_s: float = field(default_factory=lambda: _float("STRONG_PAIN_SUSTAIN_S", 5))
    public_demo_wanted: bool = field(default_factory=lambda: _bool("PUBLIC_DEMO", False))
    face_alert_min: float = field(default_factory=lambda: _float("FACE_ALERT_MIN", 0.7))
    central_alarm_s: float = field(default_factory=lambda: _float("CENTRAL_ALARM_S", 45))
    ack_cooldown_s: float = field(default_factory=lambda: _float("ACK_COOLDOWN_S", 300))
    escalate_nurse2_s: float = field(default_factory=lambda: _float("ESCALATE_NURSE2_S", 120))
    escalate_guardian_s: float = field(default_factory=lambda: _float("ESCALATE_GUARDIAN_S", 240))
    recovery_window_s: float = field(default_factory=lambda: _float("RECOVERY_WINDOW_S", 1800))
    pi_timeout_s: float = field(default_factory=lambda: _float("PI_TIMEOUT_S", 5))

    # paths
    data_dir: Path = ROOT / "data"
    sessions_dir: Path = ROOT / "data" / "sessions"
    models_dir: Path = ROOT / "data" / "models"
    assets_dir: Path = ROOT / "data" / "assets"
    audio_dir: Path = ROOT / "data" / "audio"
    db_path: Path = field(default_factory=lambda: Path(_str("SILENTSIGNAL_DB_PATH")) if _str("SILENTSIGNAL_DB_PATH")
                          else ROOT / "data" / "silentsignal.db")

    def ensure_dirs(self) -> None:
        for p in (self.sessions_dir, self.models_dir, self.assets_dir, self.audio_dir):
            p.mkdir(parents=True, exist_ok=True)


settings = Settings()
