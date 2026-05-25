"""notifier.py — Discord trade alerts."""

import logging
import requests
from config import DISCORD_WEBHOOK

log = logging.getLogger("Notifier")


def notify(message: str):
    if not DISCORD_WEBHOOK:
        return
    try:
        requests.post(DISCORD_WEBHOOK, json={"content": message}, timeout=5)
    except Exception as e:
        log.debug("Discord notify failed: %s", e)
