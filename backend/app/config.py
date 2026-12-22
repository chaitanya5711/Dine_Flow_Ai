"""Settings. Every threshold a restaurant may want to tune lives here."""
import os
from dataclasses import dataclass, field


def _int(name: str, default: int) -> int:
    return int(os.getenv(name, default))


@dataclass
class Settings:
    database_url: str = os.getenv("DATABASE_URL", "sqlite:///dineflow.db")
    vision_key: str = os.getenv("VISION_KEY", "dev-vision-key")

    # Typical minutes a table spends in each stage. Starting guesses, not
    # measurements: replace them with real averages once sessions are recorded.
    stage_minutes: dict[str, float] = field(
        default_factory=lambda: {
            "ordering": 10,
            "dining": 25,
            "finishing": 5,
            "billing": 5,
            "cleaning": 4,
        }
    )

    # Service alerts
    escalate_backup_s: int = _int("ESCALATE_BACKUP_S", 60)
    escalate_manager_s: int = _int("ESCALATE_MANAGER_S", 180)
    gesture_cooldown_s: int = _int("GESTURE_COOLDOWN_S", 30)
    gesture_min_confidence: float = float(os.getenv("GESTURE_MIN_CONFIDENCE", "0.5"))

    # Dishes. Deadlines are per dish (menu "target_min"); these are the steps around them.
    due_soon_min: float = 2  # kitchen reminder this long before the deadline
    delay_repeat_min: float = 2  # waiter is reminded this long after it
    delay_manager_min: float = 5  # and the manager is told
    # Seconds in a dish "minute". Lower it to show delays quickly in a demo.
    minute_s: float = float(os.getenv("MINUTE_S", "60"))

    # Billing. Check the rate that applies to your restaurant.
    tax_percent: float = float(os.getenv("TAX_PERCENT", "5"))

    # Queue: how long a called party's table is held before staff are told
    hold_minutes: int = _int("HOLD_MINUTES", 5)
    # A camera with no heartbeat for this long is shown as offline
    camera_timeout_s: int = _int("CAMERA_TIMEOUT_S", 15)


settings = Settings()
