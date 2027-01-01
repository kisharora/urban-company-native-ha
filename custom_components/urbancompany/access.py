"""Guard every action that can open the door."""

import hmac
import time

from homeassistant.core import callback
from homeassistant.exceptions import ServiceValidationError

from .const import CONF_ALLOW_UNLOCK, CONF_UNLOCK_PIN

MAX_FAILURES = 5
LOCKOUT_SECONDS = 300
_failures: dict[str, tuple[int, float]] = {}


def unlock_allowed(entry) -> bool:
    """Return whether the owner enabled door access and set a PIN."""
    return bool(entry.options.get(CONF_ALLOW_UNLOCK) and entry.options.get(CONF_UNLOCK_PIN))


@callback
def async_check_pin(entry, pin) -> None:
    """Reject door access unless it is enabled and the PIN is right."""
    if not unlock_allowed(entry):
        raise ServiceValidationError("Allow unlocking in the Urban Company Native options first")
    count, last = _failures.get(entry.entry_id, (0, 0.0))
    now = time.monotonic()
    if count >= MAX_FAILURES:
        if now - last < LOCKOUT_SECONDS:
            raise ServiceValidationError("Too many wrong PINs. Try again in five minutes")
        count = 0
    if not hmac.compare_digest(str(pin or "").encode(), entry.options[CONF_UNLOCK_PIN].encode()):
        _failures[entry.entry_id] = (count + 1, now)
        raise ServiceValidationError("Wrong PIN")
    _failures.pop(entry.entry_id, None)
