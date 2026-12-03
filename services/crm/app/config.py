"""Settings read from environment variables."""

import os
from pathlib import Path
from zoneinfo import ZoneInfo

DATABASE_URL = os.environ["DATABASE_URL"]

# Where property photos are stored on disk (mounted from ./data/photos).
PHOTO_DIR = Path(os.environ.get("PHOTO_DIR", "/data/photos"))
MAX_PHOTO_BYTES = int(float(os.environ.get("MAX_PHOTO_MB", "25")) * 1024 * 1024)

# How long a login token stays valid.
TOKEN_TTL_HOURS = int(os.environ.get("TOKEN_TTL_HOURS", "168"))

# Business time zone. Used to read photo dates from camera metadata
# (cameras record local time without a zone) and to decide what "today" is.
LOCAL_TIMEZONE = ZoneInfo(os.environ.get("LOCAL_TIMEZONE", "America/New_York"))
