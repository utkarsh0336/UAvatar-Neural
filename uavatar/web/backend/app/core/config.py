"""Settings come from the environment (or an env file outside git, e.g. C:/NancyData/uavatar/db.env)."""
import sys
from functools import lru_cache
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="UAVATAR_", env_file=None, extra="ignore")

    env: str = "development"                 # development | production
    runtime_mode: Literal["local", "accounts"] = "local"
    live_runtime_url: str = ""               # accounts mode: the GPU PC's public Nancy runtime (UAV-011)
    live_ws_base: str = ""                   # wss://... the browser opens voice WebSockets to (empty = same origin)
    video_enabled: bool = True               # public PC runtime: false until a TURN relay exists
    daily_live_minutes: int = 0              # per user per UTC day; 0 = unlimited
    database_url: str = ""                   # app role (DML only)
    migration_database_url: str = ""         # owner role (Alembic only)
    secret_key: str = ""                     # HMAC key for CSRF tokens; required
    public_base_url: str = "http://127.0.0.1:5173"
    allowed_origins: list[str] = ["http://127.0.0.1:5173", "http://localhost:5173"]
    session_hours: int = 12                  # without "keep me signed in"
    session_remember_days: int = 30          # with it (matches the login screen)
    require_verified_email: bool = True
    mail_outbox_dir: str = "C:/NancyData/uavatar/outbox"   # dev mail: .eml files, until SMTP is configured
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_from: str = ""
    google_client_id: str = ""
    google_client_secret: str = ""
    microsoft_client_id: str = ""
    microsoft_client_secret: str = ""
    microsoft_tenant: str = "common"
    # UAV-005 voice sessions (one real Nancy bridge process each)
    max_voice_sessions: int = 3              # owner: at most ~3 users for now; RAM/VRAM measured per worker
    warm_workers: int = 1                    # started ahead so a session does not wait for model loading
    worker_start_timeout: float = 120
    bridge_python: str = sys._base_executable  # the system Python the desktop bridge uses (not this venv)
    worker_log_dir: str = "C:/NancyData/uavatar/worker_logs"
    max_video_sessions: int = 1              # measured: 2 Unreal instances hang the RTX 3050 (UAV-002)
    video_start_timeout: float = 180
    unreal_editor: str = "C:/Program Files/Epic Games/UE_5.8/Engine/Binaries/Win64/UnrealEditor.exe"
    unreal_project: str = "C:/Users/USER/Documents/Unreal Projects/MyProject/MyProject.uproject"
    ps_infra_dir: str = "C:/NancyData/uavatar/ps-infra"
    unreal_audio_device: str = "Realtek Digital Output"   # silent output, never the headset
    session_idle_seconds: int = 900          # no browser connection for this long -> session ended, worker freed
    # UAV-NEURAL-001: which engine renders Nancy in video calls. "metahuman" = Unreal + Pixel Streaming (unchanged
    # default); "neural" = the voice pipeline + OpenTalking/QuickTalk (UAvatar-Neural, 127.0.0.1 only). Never both.
    video_engine: str = "metahuman"
    opentalking_url: str = "http://127.0.0.1:8210"
    neural_avatar_id: str = "nurse-nancy"
    neural_model: str = "quicktalk"
    max_neural_sessions: int = 1             # measured: one QuickTalk session uses ~2.6 GB of the RTX 3050's 8 GB
    # Said once by Nancy (her own voice + lip-sync) when a neural video call is connected; "" = no greeting
    # Not "(Hello) I am / I'm Nancy": the bridge's strip_intro (RAG-008c) removes that from messages the person did not
    # greet (a notice never counts as greeted), so the greeting names her with "This is Nancy".
    neural_greeting: str = "Hi there! This is Nancy, your health and company assistant. How can I help you today?"

    @property
    def secure_cookies(self) -> bool:
        return self.env == "production"

    @property
    def smtp_configured(self) -> bool:
        return all((self.smtp_host, self.smtp_username, self.smtp_password, self.smtp_from))


@lru_cache
def get_settings() -> Settings:
    return Settings()
