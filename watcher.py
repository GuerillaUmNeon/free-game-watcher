"""Poll a giveaway feed and publish newly discovered PC game listings to ntfy."""

import json
import logging
import os
import sqlite3
import time
from urllib.parse import quote, urlparse
from urllib.request import Request, urlopen

DEFAULT_API_URL = "https://www.gamerpower.com/api/giveaways"
API_URL = os.getenv("API_URL", DEFAULT_API_URL)
NTFY_URL = os.getenv("NTFY_URL", "").rstrip("/")
NTFY_TOPIC = os.getenv("NTFY_TOPIC", "").strip()
NTFY_TOKEN = os.getenv("NTFY_TOKEN", "").strip()
DATABASE_PATH = os.getenv("DATABASE_PATH", "/data/games.db")
CHECK_INTERVAL = max(60, int(os.getenv("CHECK_INTERVAL", "900")))
INITIAL_NOTIFY = os.getenv("INITIAL_NOTIFY", "false").lower() in {
    "1", "true", "yes", "on"
}

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s %(levelname)s %(message)s",
)


def validate_config():
    """Fail early for missing or malformed required settings."""
    if not NTFY_URL:
        raise ValueError("NTFY_URL is required")
    parsed = urlparse(NTFY_URL)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("NTFY_URL must be an absolute http:// or https:// URL")
    if not NTFY_TOPIC:
        raise ValueError("NTFY_TOPIC is required")
    if "/" in NTFY_TOPIC:
        raise ValueError("NTFY_TOPIC must be a topic name, not a URL path")
    api = urlparse(API_URL)
    if api.scheme not in {"http", "https"} or not api.netloc:
        raise ValueError("API_URL must be an absolute http:// or https:// URL")


def http_get_json(url):
    request = Request(
        url,
        headers={"User-Agent": "FreeGameWatcher/1.0 (+self-hosted)"},
    )
    with urlopen(request, timeout=30) as response:
        return json.loads(response.read().decode("utf-8"))


def fetch_games():
    """Fetch active PC game giveaway records from the configured API."""
    url = f"{API_URL}?platform=pc&type=game&sort-by=date"
    payload = http_get_json(url)

    if isinstance(payload, dict):
        payload = payload.get("giveaways", [])

    if not isinstance(payload, list):
        raise ValueError("Unexpected API response: expected a list of giveaways")

    games = []
    for item in payload:
        if not isinstance(item, dict):
            continue
        if str(item.get("type", "")).strip().lower() != "game":
            continue
        if str(item.get("status", "active")).strip().lower() != "active":
            continue
        if item.get("id") is None or not item.get("title"):
            continue
        games.append(item)
    return games


def open_database():
    os.makedirs(os.path.dirname(DATABASE_PATH) or ".", exist_ok=True)
    connection = sqlite3.connect(DATABASE_PATH)
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS seen_games (
            source_id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            first_seen_utc TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    connection.commit()
    return connection


def publish_ntfy(game):
    title = str(game.get("title") or "New PC game giveaway")
    claim_url = str(game.get("open_giveaway_url") or "")
    platforms = str(game.get("platforms") or "PC")
    end_date = str(game.get("end_date") or "Not specified")

    message = (
        f"{title}\n"
        f"Platforms: {platforms}\n"
        f"Ends: {end_date}\n"
        f"Claim: {claim_url}\n\n"
        "Source: GamerPower. Verify the offer terms before claiming."
    )

    headers = {
        "Title": "New PC game giveaway",
        "Priority": "high",
        "Tags": "video_game,gift",
    }
    if NTFY_TOKEN:
        headers["Authorization"] = f"Bearer {NTFY_TOKEN}"
    if claim_url.startswith(("https://", "http://")):
        headers["Click"] = claim_url

    topic_path = quote(NTFY_TOPIC, safe="")
    request = Request(
        f"{NTFY_URL}/{topic_path}",
        data=message.encode("utf-8"),
        headers=headers,
        method="POST",
    )
    with urlopen(request, timeout=30) as response:
        if response.status not in (200, 201):
            raise RuntimeError(f"ntfy returned HTTP {response.status}")


def process_games(connection, games):
    """Record new source IDs only after successful delivery (or quiet baseline)."""
    is_empty = connection.execute(
        "SELECT NOT EXISTS(SELECT 1 FROM seen_games)"
    ).fetchone()[0]

    for game in games:
        source_id = str(game["id"])
        already_seen = connection.execute(
            "SELECT 1 FROM seen_games WHERE source_id = ?",
            (source_id,),
        ).fetchone()
        if already_seen:
            continue

        if is_empty and not INITIAL_NOTIFY:
            connection.execute(
                "INSERT OR IGNORE INTO seen_games (source_id, title) VALUES (?, ?)",
                (source_id, str(game["title"])),
            )
            connection.commit()
            logging.info("Initial baseline recorded: %s", game["title"])
            continue

        try:
            publish_ntfy(game)
        except Exception:
            logging.exception("Notification failed for %s; will retry", game["title"])
            continue

        connection.execute(
            "INSERT OR IGNORE INTO seen_games (source_id, title) VALUES (?, ?)",
            (source_id, str(game["title"])),
        )
        connection.commit()
        logging.info("Notification sent: %s", game["title"])
        is_empty = False


def main():
    validate_config()
    connection = open_database()
    logging.info("Free Game Watcher started; interval=%ss; topic=%s",
                 CHECK_INTERVAL, NTFY_TOPIC)

    while True:
        try:
            games = fetch_games()
            logging.info("Fetched %d active PC game listings", len(games))
            process_games(connection, games)
        except Exception:
            logging.exception("Giveaway check failed")
        time.sleep(CHECK_INTERVAL)


if __name__ == "__main__":
    main()
