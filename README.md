# Discord Message Aggregator

A self-bot that monitors Discord channels across multiple servers and aggregates all messages into a local web dashboard.


---

## Quick Start

### 1. Install dependencies

```bash
pip install -r requirements.txt
```

### 2. Get your Discord token

1. Open Discord in your **browser** (not the desktop app)
2. Press `F12` to open Developer Tools
3. Go to the **Network** tab
4. Send any message or click around in Discord
5. Click on any request to `discord.com/api`
6. Look in the **Request Headers** for `Authorization`
7. Copy that value — it's your token

**Alternative method:**
1. Open Discord in browser
2. Press `F12` → **Console** tab
3. Paste and run:
   ```js
   (webpackChunkdiscord_app.push([[''],{},e=>{m=[];for(let c in e.c)m.push(e.c[c])}]),m).find(m=>m?.exports?.default?.getToken!==void 0).exports.default.getToken()
   ```
4. Copy the token that appears

### 3. Configure

Run once to generate the config file:
```bash
python bot.py
```

Edit `config.json`:
```json
{
    "token": "YOUR_TOKEN_HERE",
    "watched_channels": [
        "1234567890123456789",
        "9876543210987654321"
    ],
    "watch_all": false,
    "poll_interval": 0.5
}
```

**Options:**
- `token` — Your Discord user token
- `watched_channels` — Array of channel ID strings to monitor
- `watch_all` — Set `true` to capture every channel you can see (generates a lot of data)
- `poll_interval` — Heartbeat interval in seconds (keep above 0.5)

### 4. Find Channel IDs

1. In Discord, go to **Settings → Advanced → Developer Mode** (enable it)
2. Right-click any channel → **Copy Channel ID**

### 5. Run

**Terminal 1 — Start the scraper:**
```bash
python bot.py
```

**Terminal 2 — Start the dashboard:**
```bash
python dashboard.py
```

Open **http://127.0.0.1:5555/** in your browser.

---

## Dashboard Features

- **Unified feed** — All messages from all watched channels in one stream
- **Filter by server** — Dropdown to isolate a specific server
- **Filter by channel** — Click any channel in the sidebar
- **Search** — Full-text search across all captured messages
- **Auto-refresh** — Dashboard updates every 5 seconds
- **Stats** — Total messages, servers, channels, and authors at a glance

---

## File Structure

```
discord-aggregator/
├── bot.py           # Self-bot that connects to Discord and stores messages
├── dashboard.py     # Flask web dashboard
├── config.json      # Your configuration (created on first run)
├── messages.db      # SQLite database (created automatically)
├── requirements.txt
└── README.md
```

## Troubleshooting

**"Invalid session" errors:**
Your token may have expired or been invalidated. Get a fresh token from the browser.

**Not seeing messages from a server:**
The bot only receives messages from servers you're a member of and channels you have read permission in.

**Dashboard shows empty:**
Make sure `bot.py` is running and has captured at least one message. Check the terminal output for connection status.
