# Free Game Watcher

A small, self-hosted Docker service that checks PC game giveaway listings and sends new discoveries to your **self-hosted ntfy** server.

- Runs on Linux, including Alpine-based Docker hosts and Proxmox guests.
- Uses SQLite for persistent duplicate detection.
- Sends ntfy push notifications (no email integration).
- Checks every 15 minutes by default.
- Has no third-party Python dependencies.

> **Important limitation:** this project currently uses GamerPower as a *giveaway discovery feed*. Its API does not provide a reliable, universal field proving that every offer is permanently free-to-keep. A listing may need manual verification on the store's claim page. This version therefore does **not** guarantee that every notification is a permanent entitlement, and it cannot guarantee coverage of every PC store. Do not treat it as a verified “permanent free only” filter.

## How it works

1. Polls GamerPower's PC game giveaway endpoint.
2. Ignores records that are not marked as active games.
3. Stores each discovered giveaway ID in SQLite.
4. Sends a notification to your ntfy topic for each newly discovered listing.
5. Retries failed notifications on the next polling cycle.

On the first run, existing listings are recorded quietly by default. This avoids a large initial notification burst. Set `INITIAL_NOTIFY=true` if you explicitly want to receive notifications for every listing returned on the first scan.

## Requirements

- Docker Engine with the Compose plugin (`docker compose`).
- Outbound HTTPS access from the container.
- A reachable ntfy server and a topic.
- If ntfy requires authentication, an ntfy access token with publish permission.

## Quick start

```sh
git clone https://github.com/YOUR-USERNAME/free-game-watcher.git
cd free-game-watcher

cp .env.example .env
```

Edit `.env`:

```dotenv
NTFY_URL=https://ntfy.example.com
NTFY_TOPIC=free-pc-games
NTFY_TOKEN=
CHECK_INTERVAL=900
INITIAL_NOTIFY=false
```

Set `NTFY_URL` to the base URL of your own ntfy server, without a trailing slash. If your ntfy server is only reachable on your LAN, use its LAN URL, for example `http://192.168.1.20:2586`. Use HTTPS when traffic crosses an untrusted network.

Protect the environment file:

```sh
chmod 600 .env
```

Start the service:

```sh
docker compose up -d --build
```

Follow logs:

```sh
docker compose logs -f
```

Subscribe to the same topic in your ntfy app.

## Configuration

| Variable | Required | Default | Description |
|---|---:|---|---|
| `NTFY_URL` | Yes | — | Base URL of your self-hosted ntfy instance |
| `NTFY_TOPIC` | Yes | — | Topic to publish notifications to |
| `NTFY_TOKEN` | No | empty | ntfy Bearer token; leave empty for anonymous publishing |
| `API_URL` | No | GamerPower endpoint | Giveaway API URL |
| `CHECK_INTERVAL` | No | `900` | Poll interval in seconds; minimum 60 |
| `DATABASE_PATH` | No | `/data/games.db` | SQLite database path |
| `INITIAL_NOTIFY` | No | `false` | Notify for all listings on the first scan |

## Useful commands

```sh
# Start / rebuild
docker compose up -d --build

# View logs
docker compose logs -f

# Restart
docker compose restart

# Stop (keeps the database)
docker compose down

# Rebuild after changing code
docker compose up -d --build
```

The database is stored in `./data/games.db` on the host and survives container recreation.

## Test ntfy manually

```sh
curl -X POST \
  -H "Title: Free Game Watcher test" \
  https://ntfy.example.com/free-pc-games \
  -d "If you received this, ntfy publishing works."
```

For an authenticated ntfy server:

```sh
curl -X POST \
  -H "Authorization: Bearer YOUR_NTFY_TOKEN" \
  https://ntfy.example.com/free-pc-games \
  -d "Authenticated ntfy test."
```

## Proxmox / Alpine notes

Run this project wherever your Docker daemon is running. If Docker runs inside an Alpine LXC, make sure Docker itself is already working and that the container can reach both the internet and your ntfy server.

If ntfy runs on another LAN host, use an address reachable **from the Docker container**, not `localhost` unless ntfy is in the same network namespace.

## Current scope and known limitations

- One giveaway source is configured by default: GamerPower.
- “PC” is a platform filter, not a guarantee that every PC storefront is covered.
- A source listing is not proof of permanent ownership. Check the store's terms before claiming.
- This project does not currently classify free weekends, demos, or free-to-play promotions with certainty.
- It does not send email.
- It sends one notification per newly observed source ID. If the source changes an offer's ID, it may be treated as a new listing.

## Contributing

Issues and pull requests are welcome. Please include sample API responses (with any personal tokens removed) when reporting parsing problems.

## License

MIT. See [LICENSE](LICENSE).
