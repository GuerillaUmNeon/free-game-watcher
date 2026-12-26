```python
"""Poll giveaway feeds and publish newly discovered PC games to ntfy."""

import hashlib
import json
import logging
import os
import re
import sqlite3
import time
import xml.etree.ElementTree as ET
from html import unescape
from urllib.parse import quote, urlparse
from urllib.request import Request, urlopen

# --------------------------------------------------
# Configuration
# --------------------------------------------------

DEFAULT_API_URL = "https://www.gamerpower.com/api/giveaways"

API_URL = os.getenv("API_URL", DEFAULT_API_URL)
NTFY_URL = os.getenv("NTFY_URL", "").rstrip("/")
NTFY_TOPIC = os.getenv("NTFY_TOPIC", "").strip()
NTFY_TOKEN = os.getenv("NTFY_TOKEN", "").strip()

DATABASE_PATH = os.getenv("DATABASE_PATH", "/app/data/games.db")

CHECK_INTERVAL = max(60, int(os.getenv("CHECK_INTERVAL", "900")))

INITIAL_NOTIFY = os.getenv("INITIAL_NOTIFY", "false").lower() in {
    "1", "true", "yes", "on"
}

ENABLE_PRIME_GAMING = os.getenv(
    "ENABLE_PRIME_GAMING", "false"
).lower() in {"1", "true", "yes", "on"}

PRIME_GAMING_FEED_URL = os.getenv(
    "PRIME_GAMING_FEED_URL",
    "https://feed.eikowagenknecht.com/lootscraper_amazon_game.xml",
)

PRIME_GAMING_CLAIM_URL = "https://luna.amazon.com/claims/home"

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s %(levelname)s %(message)s",
)


# --------------------------------------------------
# Configuration validation
# --------------------------------------------------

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

    if ENABLE_PRIME_GAMING:
        feed = urlparse(PRIME_GAMING_FEED_URL)

        if feed.scheme not in {"http", "https"} or not feed.netloc:
            raise ValueError("PRIME_GAMING_FEED_URL must be an absolute URL")


# --------------------------------------------------
# HTTP helpers
# --------------------------------------------------

def http_get_json(url):
    request = Request(
        url,
        headers={
            "User-Agent": "FreeGameWatcher/1.0 (+self-hosted)"
        },
    )

    with urlopen(request, timeout=30) as response:
        return json.loads(response.read().decode("utf-8"))


def http_get_xml(url):
    request = Request(
        url,
        headers={
            "User-Agent": "FreeGameWatcher/1.0 (+self-hosted)"
        },
    )

    with urlopen(request, timeout=30) as response:
        return ET.fromstring(response.read())


# --------------------------------------------------
# GamerPower
# --------------------------------------------------

def fetch_games():
    """Fetch active PC game giveaway records from GamerPower."""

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

        game = dict(item)

        game["_source"] = "gamerpower"
        game["_image"] = item.get("thumbnail", "")

        games.append(game)

    return games

def extract_image_url(entry):
    """Extract an image URL from common RSS image formats."""

    for element in entry.iter():
        tag = element.tag.rsplit("}", 1)[-1].lower()

        # Standard RSS enclosure and media RSS fields
        if tag in {"enclosure", "thumbnail", "content", "image"}:
            url = (
                element.attrib.get("url")
                or element.attrib.get("href")
                or (element.text or "").strip()
            )

            if url.startswith(("https://", "http://")):
                return url

        # Image embedded in an HTML description
        if tag in {"description", "encoded", "summary"}:
            content = "".join(element.itertext())
            match = re.search(
                r'<img[^>]+src=["\']([^"\']+)["\']',
                content,
                re.IGNORECASE,
            )

            if match:
                url = unescape(match.group(1))
                if url.startswith(("https://", "http://")):
                    return url

    return ""

# --------------------------------------------------
# Prime Gaming / Amazon Luna
# --------------------------------------------------

def fetch_prime_gaming_games():
    """Fetch downloadable PC games from the Prime Gaming RSS feed."""

    root = http_get_xml(PRIME_GAMING_FEED_URL)

    def child_text(element, name):

        for child in element:

            if child.tag.rsplit("}", 1)[-1] == name:
                return "".join(child.itertext()).strip()

        return ""

    def child_link(element):

        for child in element:

            if child.tag.rsplit("}", 1)[-1] == "link":

                return (
                    child.attrib.get("href")
                    or (child.text or "").strip()
                )

        return ""

    games = []

    for entry in root.iter():

        if entry.tag.rsplit("}", 1)[-1] not in {"item", "entry"}:
            continue

        title = child_text(entry, "title")

        if not title:
            continue

        # Only accept downloadable PC game entries.
        match = re.match(
            r"Amazon Prime\s*\(Game,\s*PC\)\s*-\s*(.+)",
            title,
            flags=re.IGNORECASE,
        )

        if not match:
            continue

        game_title = unescape(match.group(1)).strip()

        if not game_title:
            continue

        feed_id = (
            child_text(entry, "id")
            or child_text(entry, "guid")
            or child_link(entry)
            or game_title
        )

        source_id = hashlib.sha256(
            feed_id.encode("utf-8")
        ).hexdigest()

        image_url = extract_image_url(entry)

        if image_url:
            logging.info("Prime Gaming image found for %s: %s", game_title, image_url)
        else:
            logging.warning("No image found for Prime Gaming game: %s", game_title)

        games.append({
            "id": source_id,
            "title": game_title,
            "platforms": "PC (downloadable)",
            "end_date": "Check Amazon for claim deadline",
            "open_giveaway_url": PRIME_GAMING_CLAIM_URL,
            "_source": "prime",
            "_image": image_url,
        })

    return games


# --------------------------------------------------
# SQLite database
# --------------------------------------------------

def open_database():
    """Open database and create the tracking table."""

    os.makedirs(
        os.path.dirname(DATABASE_PATH) or ".",
        exist_ok=True,
    )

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


# --------------------------------------------------
# ntfy notifications
# --------------------------------------------------

def publish_ntfy(game):
    """Send a game notification to ntfy."""

    title = str(
        game.get("title") or "New PC game giveaway"
    )

    claim_url = str(
        game.get("open_giveaway_url") or ""
    )

    platforms = str(
        game.get("platforms") or "PC"
    )

    end_date = str(
        game.get("end_date") or "Not specified"
    )

    source = (
        "Amazon Prime Gaming"
        if game.get("_source") == "prime"
        else "GamerPower"
    )

    image_url = str(
        game.get("_image") or ""
    )

    message = (
        f"{title}\n"
        f"Platforms: {platforms}\n"
        f"Claim deadline: {end_date}\n"
        f"Claim: {claim_url}\n\n"
        f"Source: {source}"
    )

    headers = {
        "Title": f"New game giveaway: {source}",
        "Priority": "high",
        "Tags": "video_game,gift",
    }

    if NTFY_TOKEN:
        headers["Authorization"] = f"Bearer {NTFY_TOKEN}"

    if claim_url.startswith(("https://", "http://")):
        headers["Click"] = claim_url

    if image_url.startswith(("https://", "http://")):
        headers["Attach"] = image_url
        headers["Filename"] = "game-cover.jpg"

        logging.info("Attaching game image: %s", image_url)
    else:
        logging.warning("No valid image URL for: %s", title)

    topic_path = quote(NTFY_TOPIC, safe="")

    request = Request(
        f"{NTFY_URL}/{topic_path}",
        data=message.encode("utf-8"),
        headers=headers,
        method="POST",
    )

    with urlopen(request, timeout=30) as response:

        if response.status not in (200, 201):
            raise RuntimeError(
                f"ntfy returned HTTP {response.status}"
            )


# --------------------------------------------------
# Processing and duplicate detection
# --------------------------------------------------

def process_games(connection, games):
    """Record new games only after successful delivery or quiet baseline."""

    for game in games:

        source = game.get("_source", "gamerpower")

        source_id = str(game["id"])

        # Keep Prime Gaming IDs separate from GamerPower IDs.
        if source == "prime":
            source_id = f"prime:{source_id}"

            source_empty = connection.execute(
                """
                SELECT NOT EXISTS(
                    SELECT 1 FROM seen_games
                    WHERE source_id LIKE 'prime:%'
                )
                """
            ).fetchone()[0]

        else:

            source_empty = connection.execute(
                """
                SELECT NOT EXISTS(
                    SELECT 1 FROM seen_games
                    WHERE source_id NOT LIKE 'prime:%'
                )
                """
            ).fetchone()[0]

        already_seen = connection.execute(
            "SELECT 1 FROM seen_games WHERE source_id = ?",
            (source_id,),
        ).fetchone()

        if already_seen:
            continue

        # Quiet initial baseline for each source independently.
        if source_empty and not INITIAL_NOTIFY:

            connection.execute(
                """
                INSERT OR IGNORE INTO seen_games
                (source_id, title)
                VALUES (?, ?)
                """,
                (source_id, str(game["title"])),
            )

            connection.commit()

            logging.info(
                "Initial %s baseline recorded: %s",
                source,
                game["title"],
            )

            continue

        try:

            publish_ntfy(game)

        except Exception:

            logging.exception(
                "Notification failed for %s; will retry",
                game["title"],
            )

            continue

        connection.execute(
            """
            INSERT OR IGNORE INTO seen_games
            (source_id, title)
            VALUES (?, ?)
            """,
            (source_id, str(game["title"])),
        )

        connection.commit()

        logging.info(
            "%s notification sent: %s",
            source,
            game["title"],
        )


# --------------------------------------------------
# Main loop
# --------------------------------------------------

def main():

    validate_config()

    connection = open_database()

    logging.info(
        "Free Game Watcher started; interval=%ss; topic=%s",
        CHECK_INTERVAL,
        NTFY_TOPIC,
    )

    logging.info(
        "Prime Gaming integration: %s",
        "enabled" if ENABLE_PRIME_GAMING else "disabled",
    )

    while True:

        try:

            games = fetch_games()

            logging.info(
                "Fetched %d active PC game listings",
                len(games),
            )

            process_games(connection, games)

        except Exception:

            logging.exception(
                "GamerPower check failed"
            )

        if ENABLE_PRIME_GAMING:

            try:

                prime_games = fetch_prime_gaming_games()

                logging.info(
                    "Fetched %d Prime Gaming PC game listings",
                    len(prime_games),
                )

                process_games(connection, prime_games)

            except Exception:

                logging.exception(
                    "Prime Gaming check failed"
                )

        time.sleep(CHECK_INTERVAL)


if __name__ == "__main__":
    main()
```