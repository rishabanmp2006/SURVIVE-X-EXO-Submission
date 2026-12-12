"""Local 4-digit PIN authentication with salted PBKDF2 hash and attempt throttling."""
import hashlib
import hmac
import json
import os
import secrets
import tempfile
import time
from pathlib import Path
from typing import Callable, Optional, Tuple


DEFAULT_PIN = "1234"
MAX_PIN_LEN = 4
PBKDF2_ITERATIONS = 100_000


def _hash_pin(pin: str, salt_hex: str) -> str:
    dk = hashlib.pbkdf2_hmac(
        "sha256",
        pin.encode("utf-8"),
        bytes.fromhex(salt_hex),
        PBKDF2_ITERATIONS,
    )
    return dk.hex()


def valid_pin_format(pin: str) -> bool:
    return isinstance(pin, str) and len(pin) == MAX_PIN_LEN and pin.isdigit()


class PinManager:
    """Manages a single operator 4-digit PIN, salted hash storage, and attempt throttling."""

    def __init__(self, path: Optional[Path] = None, clock: Callable[[], float] = time.monotonic):
        self.path = Path(path) if path is not None else None
        self.clock = clock
        self.enabled: bool = True
        self.is_default_pin: bool = True
        self.salt_hex: str = ""
        self.pin_hash: str = ""
        self.failed_attempts: int = 0
        self.lockout_until_mono: float = 0.0
        self.load_or_init()

    def _init_default(self) -> None:
        self.enabled = True
        self.is_default_pin = True
        self.salt_hex = secrets.token_hex(16)
        self.pin_hash = _hash_pin(DEFAULT_PIN, self.salt_hex)
        self.failed_attempts = 0
        self.lockout_until_mono = 0.0

    def load_or_init(self) -> None:
        if self.path is None or not self.path.is_file():
            self._init_default()
            if self.path is not None:
                try:
                    self.save()
                except OSError:
                    pass
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            self.enabled = bool(data.get("enabled", True))
            self.is_default_pin = bool(data.get("is_default_pin", False))
            self.salt_hex = str(data.get("salt_hex", ""))
            self.pin_hash = str(data.get("pin_hash", ""))
            self.failed_attempts = max(0, int(data.get("failed_attempts", 0)))
            rem = max(0.0, min(60.0, float(data.get("lockout_remaining_s", 0.0))))
            self.lockout_until_mono = (self.clock() + rem) if rem > 0 else 0.0
            if not self.salt_hex or not self.pin_hash:
                self._init_default()
        except (OSError, ValueError, TypeError):
            self._init_default()

    def save(self) -> None:
        if self.path is None:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "version": 1,
            "enabled": self.enabled,
            "is_default_pin": self.is_default_pin,
            "salt_hex": self.salt_hex,
            "pin_hash": self.pin_hash,
            "failed_attempts": self.failed_attempts,
            "lockout_remaining_s": round(self.lockout_remaining_s(), 2),
        }
        fd, tmp = tempfile.mkstemp(prefix=".exo_pin_", suffix=".tmp", dir=str(self.path.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(payload, fh, indent=2)
                fh.flush()
                os.fsync(fh.fileno())
            os.chmod(tmp, 0o600)
            os.replace(tmp, self.path)
        finally:
            if os.path.exists(tmp):
                try:
                    os.unlink(tmp)
                except OSError:
                    pass

    def lockout_remaining_s(self) -> float:
        rem = self.lockout_until_mono - self.clock()
        return rem if rem > 0.0 else 0.0

    def verify_pin(self, pin: str) -> Tuple[bool, str]:
        if not self.enabled:
            return True, "PIN disabled"
        rem = self.lockout_remaining_s()
        if rem > 0.0:
            return False, f"Wait {int(rem + 0.99)}s before retry"
        if not valid_pin_format(pin):
            return False, "Enter 4 digits"
        candidate = _hash_pin(pin, self.salt_hex)
        if hmac.compare_digest(candidate, self.pin_hash):
            self.failed_attempts = 0
            self.lockout_until_mono = 0.0
            try:
                self.save()
            except OSError:
                pass
            return True, "Unlocked"
        self.failed_attempts += 1
        msg = "Incorrect PIN"
        if self.failed_attempts >= 5:
            cooldown = 60.0
            self.lockout_until_mono = self.clock() + cooldown
            msg = "Too many attempts: wait 60s"
        elif self.failed_attempts == 4:
            cooldown = 30.0
            self.lockout_until_mono = self.clock() + cooldown
            msg = "Too many attempts: wait 30s"
        elif self.failed_attempts == 3:
            cooldown = 10.0
            self.lockout_until_mono = self.clock() + cooldown
            msg = "Too many attempts: wait 10s"
        try:
            self.save()
        except OSError:
            pass
        return False, msg

    def set_pin(self, new_pin: str) -> Tuple[bool, str]:
        if not valid_pin_format(new_pin):
            return False, "PIN must be 4 digits"
        self.salt_hex = secrets.token_hex(16)
        self.pin_hash = _hash_pin(new_pin, self.salt_hex)
        self.enabled = True
        self.is_default_pin = False
        self.failed_attempts = 0
        self.lockout_until_mono = 0.0
        self.save()
        return True, "PIN updated"

    def set_enabled(self, enabled: bool) -> Tuple[bool, str]:
        self.enabled = bool(enabled)
        self.failed_attempts = 0
        self.lockout_until_mono = 0.0
        self.save()
        return True, ("PIN lock enabled" if self.enabled else "PIN lock disabled")
