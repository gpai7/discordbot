"""
Discord Self-Bot Message Aggregator
Connects to Discord with your user token, listens to specified channels,
and stores messages in a local SQLite database.

WARNING: Self-bots violate Discord's Terms of Service. Use at your own risk.
"""

import asyncio
import json
import os
import sqlite3
import signal
import sys
from datetime import datetime, timezone
from pathlib import Path

# We use raw websocket + HTTP instead of a library to reduce detection surface
# and avoid needing discord.py-self which can be finicky to install.
import aiohttp

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

CONFIG_PATH = Path(__file__).parent / "config.json"
DB_PATH = Path(__file__).parent / "messages.db"

DEFAULT_CONFIG = {
    "token": "YOUR_DISCORD_TOKEN_HERE",
    "watched_channels": [
        # Add channel IDs (as strings) you want to monitor:
        # "1234567890123456789",
        # "9876543210987654321",
    ],
    "watch_all": False,  # Set True to capture ALL channels you can see
}


def load_config():
    if not CONFIG_PATH.exists():
        with open(CONFIG_PATH, "w") as f:
            json.dump(DEFAULT_CONFIG, f, indent=2)
        print(f"[!] Created default config at {CONFIG_PATH}")
        print("    Edit it with your token and channel IDs, then re-run.")
        sys.exit(1)

    with open(CONFIG_PATH) as f:
        return json.load(f)


# ---------------------------------------------------------------------------
# Database
# ---------------------------------------------------------------------------

def init_db():
    conn = sqlite3.connect(str(DB_PATH))
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS messages (
            id TEXT PRIMARY KEY,
            channel_id TEXT NOT NULL,
            channel_name TEXT,
            guild_id TEXT,
            guild_name TEXT,
            author_id TEXT NOT NULL,
            author_name TEXT,
            author_avatar TEXT,
            content TEXT,
            timestamp TEXT NOT NULL,
            attachments TEXT,
            embeds TEXT,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS channels (
            id TEXT PRIMARY KEY,
            name TEXT,
            guild_id TEXT,
            guild_name TEXT,
            last_seen DATETIME
        )
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_messages_channel ON messages(channel_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_messages_timestamp ON messages(timestamp)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_messages_guild ON messages(guild_id)")
    conn.commit()
    return conn


def store_message(conn, msg, guild_cache, channel_cache):
    """Store a single message in the database."""
    channel_id = msg.get("channel_id", "")
    guild_id = msg.get("guild_id", "")
    author = msg.get("author", {})

    guild_name = guild_cache.get(guild_id, "DM / Unknown")
    channel_name = channel_cache.get(channel_id, "unknown")

    attachments = json.dumps(msg.get("attachments", []))
    embeds = json.dumps(msg.get("embeds", []))

    try:
        conn.execute("""
            INSERT OR IGNORE INTO messages
            (id, channel_id, channel_name, guild_id, guild_name,
             author_id, author_name, author_avatar, content, timestamp,
             attachments, embeds)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            msg["id"],
            channel_id,
            channel_name,
            guild_id,
            guild_name,
            author.get("id", ""),
            f"{author.get('username', 'unknown')}#{author.get('discriminator', '0')}",
            author.get("avatar", ""),
            msg.get("content", ""),
            msg.get("timestamp", datetime.now(timezone.utc).isoformat()),
            attachments,
            embeds,
        ))
        conn.execute("""
            INSERT OR REPLACE INTO channels (id, name, guild_id, guild_name, last_seen)
            VALUES (?, ?, ?, ?, ?)
        """, (
            channel_id, channel_name, guild_id, guild_name,
            datetime.now(timezone.utc).isoformat()
        ))
        conn.commit()
        return True
    except Exception as e:
        print(f"[DB ERROR] {e}")
        return False


# ---------------------------------------------------------------------------
# Discord Gateway (raw websocket approach)
# ---------------------------------------------------------------------------

GATEWAY_URL = "wss://gateway.discord.gg/?v=9&encoding=json"
API_BASE = "https://discord.com/api/v9"


class DiscordSelfBot:
    def __init__(self, config):
        self.token = config["token"]
        self.watched_channels = set(str(ch) for ch in config.get("watched_channels", []))
        self.watch_all = config.get("watch_all", False)

        # Channel filters: channel_id -> set of allowed user IDs
        # Channels with a filter only store messages from those users
        raw_filters = config.get("channel_filters", {})
        self.channel_filters = {}
        for ch_id, rule in raw_filters.items():
            users = rule.get("users_only", [])
            if users:
                self.channel_filters[str(ch_id)] = set(str(u) for u in users)

        self.conn = init_db()
        self.guild_cache = {}    # guild_id -> name
        self.channel_cache = {}  # channel_id -> name
        self.session_id = None
        self.sequence = None
        self.heartbeat_interval = 41250  # ms, updated on HELLO
        self.ws = None
        self.running = True
        self.message_count = 0
        self._heartbeat_task = None

    async def start(self):
        """Main entry point — connects and listens."""
        print("[*] Starting Discord Aggregator...")
        print(f"[*] Watch all channels: {self.watch_all}")
        if not self.watch_all:
            print(f"[*] Watching {len(self.watched_channels)} specific channels")
        if self.channel_filters:
            print(f"[*] User filters active on {len(self.channel_filters)} channel(s)")

        async with aiohttp.ClientSession() as session:
            self.session = session
            while self.running:
                try:
                    await self._connect()
                except Exception as e:
                    print(f"[!] Connection error: {e}")
                if self.running:
                    wait = 5
                    print(f"[*] Reconnecting in {wait} seconds...")
                    await asyncio.sleep(wait)

    async def _connect(self):
        """Establish websocket connection to Discord Gateway."""
        # Cancel any leftover heartbeat task
        if self._heartbeat_task and not self._heartbeat_task.done():
            self._heartbeat_task.cancel()

        async with self.session.ws_connect(GATEWAY_URL) as ws:
            self.ws = ws
            async for msg in ws:
                if msg.type == aiohttp.WSMsgType.TEXT:
                    await self._handle_message(json.loads(msg.data))
                elif msg.type in (aiohttp.WSMsgType.CLOSED, aiohttp.WSMsgType.ERROR):
                    print("[!] WebSocket closed or errored")
                    break

        # Clean up heartbeat on disconnect
        if self._heartbeat_task and not self._heartbeat_task.done():
            self._heartbeat_task.cancel()

    async def _handle_message(self, data):
        """Handle a gateway event."""
        op = data.get("op")
        t = data.get("t")
        d = data.get("d")
        s = data.get("s")

        if s is not None:
            self.sequence = s

        # HELLO — start heartbeating, then identify
        if op == 10:
            self.heartbeat_interval = d["heartbeat_interval"]

            # Cancel old heartbeat if any
            if self._heartbeat_task and not self._heartbeat_task.done():
                self._heartbeat_task.cancel()
            self._heartbeat_task = asyncio.create_task(self._heartbeat_loop())

            await self._identify()

        # HEARTBEAT ACK
        elif op == 11:
            pass

        # HEARTBEAT REQUEST
        elif op == 1:
            await self._send_heartbeat()

        # RECONNECT
        elif op == 7:
            print("[*] Server requested reconnect")
            if self.ws and not self.ws.closed:
                await self.ws.close()

        # INVALID SESSION — check if resumable
        elif op == 9:
            resumable = d if isinstance(d, bool) else False
            if resumable and self.session_id:
                print("[!] Invalid session (resumable), resuming in 3s...")
                await asyncio.sleep(3)
                await self._resume()
            else:
                print("[!] Invalid session (not resumable), reconnecting...")
                self.session_id = None
                self.sequence = None
                if self.ws and not self.ws.closed:
                    await self.ws.close()

        # DISPATCH events
        elif op == 0:
            if t == "READY":
                self.session_id = d.get("session_id")
                user = d.get("user", {})
                print(f"[+] Logged in as {user.get('username')}#{user.get('discriminator')}")

                guilds = d.get("guilds", [])
                print(f"[+] Connected to {len(guilds)} servers")

                for guild in guilds:
                    gid = guild.get("id")
                    props = guild.get("properties", {})
                    gname = props.get("name") or guild.get("name", "Unknown")
                    self.guild_cache[gid] = gname

                    channels = guild.get("channels", [])
                    for ch in channels:
                        self.channel_cache[ch["id"]] = ch.get("name", "unknown")

                    # Count how many watched channels are in this guild
                    guild_ch_ids = set(ch["id"] for ch in channels)
                    matched = self.watched_channels & guild_ch_ids if not self.watch_all else guild_ch_ids
                    suffix = f" (watching {len(matched)})" if matched else ""
                    print(f"[+] Loaded server: {gname} ({len(channels)} channels){suffix}")

                print(f"[*] Ready. Listening for messages...")

            elif t == "GUILD_CREATE":
                gid = d.get("id")
                if gid not in self.guild_cache:
                    props = d.get("properties", {})
                    gname = props.get("name") or d.get("name", "Unknown")
                    self.guild_cache[gid] = gname
                    for ch in d.get("channels", []):
                        self.channel_cache[ch["id"]] = ch.get("name", "unknown")
                    print(f"[+] New server loaded: {gname}")

            elif t == "MESSAGE_CREATE":
                await self._on_message(d)

    async def _on_message(self, msg):
        """Handle an incoming message."""
        channel_id = msg.get("channel_id", "")

        # Filter channels
        if not self.watch_all and channel_id not in self.watched_channels:
            return

        # Filter by user if this channel has a users_only rule
        if channel_id in self.channel_filters:
            author_id = msg.get("author", {}).get("id", "")
            if author_id not in self.channel_filters[channel_id]:
                return

        # Store it
        stored = store_message(self.conn, msg, self.guild_cache, self.channel_cache)
        if stored:
            self.message_count += 1
            author = msg.get("author", {})
            guild_name = self.guild_cache.get(msg.get("guild_id", ""), "DM")
            channel_name = self.channel_cache.get(channel_id, channel_id)
            content_preview = (msg.get("content", "")[:80] + "...") if len(msg.get("content", "")) > 80 else msg.get("content", "")
            print(f"[#{self.message_count}] [{guild_name} / #{channel_name}] "
                  f"{author.get('username', '?')}: {content_preview}")

    async def _identify(self):
        """Send IDENTIFY payload mimicking a browser client."""
        payload = {
            "op": 2,
            "d": {
                "token": self.token,
                "capabilities": 30717,
                "properties": {
                    "os": "Windows",
                    "browser": "Chrome",
                    "device": "",
                    "system_locale": "en-US",
                    "browser_user_agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
                    "browser_version": "120.0.0.0",
                    "os_version": "10",
                    "referrer": "",
                    "referring_domain": "",
                    "referrer_current": "",
                    "referring_domain_current": "",
                    "release_channel": "stable",
                    "client_build_number": 259498,
                },
                "presence": {
                    "status": "online",
                    "since": 0,
                    "activities": [],
                    "afk": False,
                },
                "compress": False,
                "client_state": {
                    "guild_versions": {},
                    "highest_last_message_id": "0",
                    "read_state_version": 0,
                    "user_guild_settings_version": -1,
                    "user_settings_version": -1,
                    "private_channels_version": "0",
                    "api_code_version": 0,
                },
            },
        }
        await self.ws.send_json(payload)

    async def _resume(self):
        """Send RESUME to restore a dropped session."""
        payload = {
            "op": 6,
            "d": {
                "token": self.token,
                "session_id": self.session_id,
                "seq": self.sequence,
            },
        }
        await self.ws.send_json(payload)

    async def _send_heartbeat(self):
        """Send a heartbeat."""
        if self.ws and not self.ws.closed:
            await self.ws.send_json({"op": 1, "d": self.sequence})

    async def _heartbeat_loop(self):
        """Periodically send heartbeats with initial jitter."""
        import random
        try:
            # First heartbeat: random jitter as per Discord docs
            jitter = random.random() * self.heartbeat_interval / 1000
            await asyncio.sleep(jitter)
            await self._send_heartbeat()

            # Subsequent heartbeats at regular interval
            while self.running and self.ws and not self.ws.closed:
                await asyncio.sleep(self.heartbeat_interval / 1000)
                await self._send_heartbeat()
        except asyncio.CancelledError:
            pass

    def stop(self):
        self.running = False
        if self._heartbeat_task and not self._heartbeat_task.done():
            self._heartbeat_task.cancel()
        self.conn.close()
        print(f"\n[*] Stopped. Total messages captured: {self.message_count}")


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def main():
    config = load_config()

    if config["token"] == "YOUR_DISCORD_TOKEN_HERE":
        print("[!] You need to set your Discord token in config.json")
        print("    See README.md for instructions on finding your token.")
        sys.exit(1)

    bot = DiscordSelfBot(config)

    def shutdown(sig, frame):
        print("\n[*] Shutting down...")
        bot.stop()
        sys.exit(0)

    signal.signal(signal.SIGINT, shutdown)
    signal.signal(signal.SIGTERM, shutdown)

    asyncio.run(bot.start())


if __name__ == "__main__":
    main()
