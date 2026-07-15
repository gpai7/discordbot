"""
Discord Message Aggregator — Local Web Dashboard
A Flask app that provides a unified view of all captured messages.

Run: python dashboard.py
View: http://localhost:5555
"""

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from flask import Flask, render_template_string, request, jsonify

DB_PATH = Path(__file__).parent / "messages.db"

app = Flask(__name__)

# ---------------------------------------------------------------------------
# Database helpers
# ---------------------------------------------------------------------------

def get_db():
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    return conn


def get_servers():
    """Get all unique servers."""
    conn = get_db()
    rows = conn.execute("""
        SELECT DISTINCT guild_id, guild_name
        FROM channels
        WHERE guild_id IS NOT NULL AND guild_id != ''
        ORDER BY guild_name
    """).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_channels(guild_id=None):
    """Get channels, optionally filtered by server."""
    conn = get_db()
    if guild_id:
        rows = conn.execute("""
            SELECT DISTINCT id, name, guild_id, guild_name
            FROM channels
            WHERE guild_id = ?
            ORDER BY name
        """, (guild_id,)).fetchall()
    else:
        rows = conn.execute("""
            SELECT DISTINCT id, name, guild_id, guild_name
            FROM channels
            ORDER BY guild_name, name
        """).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_messages(channel_id=None, guild_id=None, search=None, limit=100, offset=0, after_id=None):
    """Get messages with optional filters."""
    conn = get_db()
    query = "SELECT * FROM messages WHERE 1=1"
    params = []

    if after_id:
        query += " AND id > ?"
        params.append(after_id)

    if channel_id:
        query += " AND channel_id = ?"
        params.append(channel_id)

    if guild_id:
        query += " AND guild_id = ?"
        params.append(guild_id)

    if search:
        query += " AND content LIKE ?"
        params.append(f"%{search}%")

    query += " ORDER BY timestamp DESC LIMIT ? OFFSET ?"
    params.extend([limit, offset])

    rows = conn.execute(query, params).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_stats():
    """Get dashboard statistics."""
    conn = get_db()
    stats = {}
    stats["total_messages"] = conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0]
    stats["total_servers"] = conn.execute("SELECT COUNT(DISTINCT guild_id) FROM messages WHERE guild_id != ''").fetchone()[0]
    stats["total_channels"] = conn.execute("SELECT COUNT(DISTINCT channel_id) FROM messages").fetchone()[0]
    stats["total_authors"] = conn.execute("SELECT COUNT(DISTINCT author_id) FROM messages").fetchone()[0]

    recent = conn.execute("""
        SELECT guild_name, channel_name, COUNT(*) as count
        FROM messages
        GROUP BY guild_id, channel_id
        ORDER BY count DESC
        LIMIT 10
    """).fetchall()
    stats["top_channels"] = [dict(r) for r in recent]

    conn.close()
    return stats


# ---------------------------------------------------------------------------
# HTML Template (single-page app with dark theme)
# ---------------------------------------------------------------------------

TEMPLATE = """
<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Discord Aggregator</title>
<link href="https://fonts.googleapis.com/css2?family=JetBrains+Mono:wght@400;600&family=DM+Sans:wght@400;500;600;700&display=swap" rel="stylesheet">
<style>
:root {
    --bg-primary: #0a0a0c;
    --bg-secondary: #111116;
    --bg-tertiary: #1a1a22;
    --bg-hover: #22222e;
    --border: #2a2a38;
    --text-primary: #e4e4ec;
    --text-secondary: #8888a0;
    --text-muted: #55556a;
    --accent: #6c5ce7;
    --accent-glow: rgba(108, 92, 231, 0.25);
    --green: #2ed573;
    --orange: #ffa502;
    --red: #ff4757;
    --blue: #3742fa;
}

* { margin: 0; padding: 0; box-sizing: border-box; }

body {
    font-family: 'DM Sans', sans-serif;
    background: var(--bg-primary);
    color: var(--text-primary);
    height: 100vh;
    display: flex;
    overflow: hidden;
}

/* ── Sidebar ── */
.sidebar {
    width: 280px;
    min-width: 280px;
    background: var(--bg-secondary);
    border-right: 1px solid var(--border);
    display: flex;
    flex-direction: column;
    height: 100vh;
    transition: width 0.25s ease, min-width 0.25s ease;
    overflow: hidden;
    position: relative;
}

.sidebar.collapsed {
    width: 0;
    min-width: 0;
    border-right: none;
}

.sidebar.collapsed > *:not(.sidebar-toggle) {
    opacity: 0;
    pointer-events: none;
}

.sidebar-toggle {
    position: absolute;
    top: 12px;
    right: 12px;
    width: 28px;
    height: 28px;
    background: var(--bg-tertiary);
    border: 1px solid var(--border);
    border-radius: 6px;
    color: var(--text-muted);
    cursor: pointer;
    display: flex;
    align-items: center;
    justify-content: center;
    font-size: 14px;
    z-index: 10;
    transition: all 0.15s;
    padding: 0;
    line-height: 1;
}

.sidebar-toggle:hover {
    color: var(--text-primary);
    background: var(--bg-hover);
}

/* When collapsed, the toggle moves to the main area */
.expand-toggle {
    position: fixed;
    top: 12px;
    left: 12px;
    width: 32px;
    height: 32px;
    background: var(--bg-secondary);
    border: 1px solid var(--border);
    border-radius: 6px;
    color: var(--text-muted);
    cursor: pointer;
    display: none;
    align-items: center;
    justify-content: center;
    font-size: 16px;
    z-index: 100;
    transition: all 0.15s;
    padding: 0;
    line-height: 1;
}

.expand-toggle:hover {
    color: var(--text-primary);
    background: var(--bg-hover);
}

.expand-toggle.visible {
    display: flex;
}

.btn-clear {
    display: block;
    width: calc(100% - 16px);
    margin: 8px;
    padding: 8px;
    background: transparent;
    border: 1px solid var(--border);
    border-radius: 6px;
    color: var(--text-muted);
    font-family: 'DM Sans', sans-serif;
    font-size: 11px;
    cursor: pointer;
    text-align: center;
    transition: all 0.15s;
    margin-top: auto;
}

.btn-clear:hover {
    background: rgba(255, 71, 87, 0.1);
    border-color: var(--red);
    color: var(--red);
}

.sidebar-header {
    padding: 20px 44px 20px 20px;
    border-bottom: 1px solid var(--border);
}

.sidebar-header h1 {
    font-family: 'JetBrains Mono', monospace;
    font-size: 14px;
    font-weight: 600;
    color: var(--accent);
    letter-spacing: 1px;
    text-transform: uppercase;
    margin-bottom: 4px;
}

.sidebar-header .subtitle {
    font-size: 11px;
    color: var(--text-muted);
}

.stats-bar {
    display: flex;
    gap: 12px;
    padding: 14px 20px;
    border-bottom: 1px solid var(--border);
    flex-wrap: wrap;
}

.stat {
    display: flex;
    flex-direction: column;
    gap: 2px;
}

.stat-value {
    font-family: 'JetBrains Mono', monospace;
    font-size: 16px;
    font-weight: 600;
    color: var(--text-primary);
}

.stat-label {
    font-size: 10px;
    text-transform: uppercase;
    color: var(--text-muted);
    letter-spacing: 0.5px;
}

.filter-section {
    padding: 12px 16px;
    border-bottom: 1px solid var(--border);
}

.filter-section label {
    display: block;
    font-size: 10px;
    text-transform: uppercase;
    color: var(--text-muted);
    letter-spacing: 0.5px;
    margin-bottom: 6px;
}

.filter-section select, .search-box input {
    width: 100%;
    background: var(--bg-tertiary);
    border: 1px solid var(--border);
    border-radius: 6px;
    color: var(--text-primary);
    padding: 8px 10px;
    font-family: 'DM Sans', sans-serif;
    font-size: 13px;
    outline: none;
    transition: border-color 0.2s;
}

.filter-section select:focus, .search-box input:focus {
    border-color: var(--accent);
    box-shadow: 0 0 0 2px var(--accent-glow);
}

.search-box {
    padding: 12px 16px;
    border-bottom: 1px solid var(--border);
}

.search-box input::placeholder {
    color: var(--text-muted);
}

/* Channel list */
.channel-list {
    flex: 1;
    overflow-y: auto;
    padding: 8px;
}

.channel-list::-webkit-scrollbar { width: 4px; }
.channel-list::-webkit-scrollbar-track { background: transparent; }
.channel-list::-webkit-scrollbar-thumb { background: var(--border); border-radius: 4px; }

.channel-item {
    padding: 8px 12px;
    border-radius: 6px;
    cursor: pointer;
    transition: background 0.15s;
    margin-bottom: 2px;
}

.channel-item:hover { background: var(--bg-hover); }
.channel-item.active { background: var(--accent); color: white; }

.channel-item .ch-name {
    font-size: 13px;
    font-weight: 500;
}

.channel-item .ch-server {
    font-size: 10px;
    color: var(--text-muted);
    margin-top: 1px;
}

.channel-item.active .ch-server { color: rgba(255,255,255,0.6); }

.btn-all {
    display: block;
    width: calc(100% - 16px);
    margin: 8px;
    padding: 8px;
    background: var(--bg-tertiary);
    border: 1px solid var(--border);
    border-radius: 6px;
    color: var(--text-secondary);
    font-family: 'DM Sans', sans-serif;
    font-size: 12px;
    cursor: pointer;
    text-align: center;
    transition: all 0.15s;
}

.btn-all:hover { background: var(--bg-hover); color: var(--text-primary); }
.btn-all.active { background: var(--accent); color: white; border-color: var(--accent); }

/* ── Main Content ── */
.main {
    flex: 1;
    display: flex;
    flex-direction: column;
    height: 100vh;
    overflow: hidden;
}

.main-header {
    padding: 16px 24px;
    border-bottom: 1px solid var(--border);
    display: flex;
    align-items: center;
    justify-content: space-between;
    background: var(--bg-secondary);
}

.main-header h2 {
    font-size: 15px;
    font-weight: 600;
}

.main-header .msg-count {
    font-family: 'JetBrains Mono', monospace;
    font-size: 12px;
    color: var(--text-muted);
}

.message-feed {
    flex: 1;
    overflow-y: auto;
    padding: 16px 24px;
}

.message-feed::-webkit-scrollbar { width: 6px; }
.message-feed::-webkit-scrollbar-track { background: transparent; }
.message-feed::-webkit-scrollbar-thumb { background: var(--border); border-radius: 4px; }

/* ── Messages ── */
.message {
    display: flex;
    gap: 12px;
    padding: 10px 0;
    border-bottom: 1px solid rgba(42, 42, 56, 0.4);
    animation: fadeIn 0.2s ease;
}

@keyframes fadeIn {
    from { opacity: 0; transform: translateY(4px); }
    to { opacity: 1; transform: translateY(0); }
}

.message-new {
    animation: slideIn 0.3s ease;
    background: rgba(108, 92, 231, 0.06);
}

.message-new:hover { background: rgba(108, 92, 231, 0.03); }

@keyframes slideIn {
    from { opacity: 0; transform: translateY(-20px); max-height: 0; }
    to { opacity: 1; transform: translateY(0); max-height: 200px; }
}

.msg-avatar {
    width: 36px;
    height: 36px;
    border-radius: 50%;
    background: var(--bg-tertiary);
    display: flex;
    align-items: center;
    justify-content: center;
    font-size: 14px;
    font-weight: 600;
    color: var(--accent);
    flex-shrink: 0;
    border: 1px solid var(--border);
}

.msg-body { flex: 1; min-width: 0; }

.msg-header {
    display: flex;
    align-items: baseline;
    gap: 8px;
    margin-bottom: 3px;
    flex-wrap: wrap;
}

.msg-author {
    font-size: 13px;
    font-weight: 600;
    color: var(--text-primary);
}

.msg-source {
    font-family: 'JetBrains Mono', monospace;
    font-size: 10px;
    color: var(--text-muted);
    background: var(--bg-tertiary);
    padding: 2px 6px;
    border-radius: 3px;
}

.msg-time {
    font-size: 11px;
    color: var(--text-muted);
    margin-left: auto;
}

.msg-content {
    font-size: 14px;
    line-height: 1.5;
    color: var(--text-secondary);
    word-break: break-word;
}

.msg-attachments {
    margin-top: 6px;
    display: flex;
    gap: 6px;
    flex-wrap: wrap;
}

.attachment-badge {
    font-family: 'JetBrains Mono', monospace;
    font-size: 10px;
    color: var(--blue);
    background: rgba(55, 66, 250, 0.1);
    padding: 3px 8px;
    border-radius: 4px;
    border: 1px solid rgba(55, 66, 250, 0.2);
}

/* ── Load More ── */
.load-more {
    text-align: center;
    padding: 16px;
}

.load-more button {
    padding: 8px 24px;
    background: var(--bg-tertiary);
    border: 1px solid var(--border);
    border-radius: 6px;
    color: var(--text-secondary);
    font-family: 'DM Sans', sans-serif;
    font-size: 13px;
    cursor: pointer;
    transition: all 0.15s;
}

.load-more button:hover {
    background: var(--bg-hover);
    color: var(--text-primary);
}

/* ── Empty State ── */
.empty-state {
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    height: 100%;
    color: var(--text-muted);
    gap: 8px;
}

.empty-state .icon { font-size: 40px; opacity: 0.3; }
.empty-state p { font-size: 14px; }

/* ── Auto-refresh indicator ── */
.refresh-dot {
    width: 8px;
    height: 8px;
    border-radius: 50%;
    background: var(--green);
    display: inline-block;
    margin-right: 6px;
    animation: pulse 2s infinite;
}

@keyframes pulse {
    0%, 100% { opacity: 1; }
    50% { opacity: 0.3; }
}
</style>
</head>
<body>

<button class="expand-toggle" id="expand-toggle" onclick="toggleSidebar()" title="Expand sidebar">▶</button>

<div class="sidebar" id="sidebar">
    <button class="sidebar-toggle" onclick="toggleSidebar()" title="Collapse sidebar">◀</button>
    <div class="sidebar-header">
        <h1>⚡ Aggregator</h1>
        <div class="subtitle">Discord Message Feed</div>
    </div>

    <div class="stats-bar" id="stats-bar">
        <div class="stat">
            <div class="stat-value" id="stat-msgs">—</div>
            <div class="stat-label">Messages</div>
        </div>
        <div class="stat">
            <div class="stat-value" id="stat-servers">—</div>
            <div class="stat-label">Servers</div>
        </div>
        <div class="stat">
            <div class="stat-value" id="stat-channels">—</div>
            <div class="stat-label">Channels</div>
        </div>
    </div>

    <div class="filter-section">
        <label>Server</label>
        <select id="server-filter" onchange="onServerChange()">
            <option value="">All Servers</option>
        </select>
    </div>

    <div class="search-box">
        <input type="text" id="search-input" placeholder="Search messages..."
               onkeyup="debounceSearch()">
    </div>

    <button class="btn-all active" id="btn-all" onclick="selectAll()">
        All Channels
    </button>

    <div class="channel-list" id="channel-list"></div>

    <button class="btn-clear" onclick="clearHistory()">Clear History</button>
</div>

<div class="main">
    <div class="main-header">
        <h2 id="feed-title"><span class="refresh-dot"></span>All Messages</h2>
        <div class="msg-count" id="msg-count"></div>
    </div>

    <div class="message-feed" id="message-feed"></div>
</div>

<script>
let currentChannel = null;
let currentServer = null;
let currentSearch = "";
let currentOffset = 0;
let searchTimeout = null;
let latestMessageId = null;   // Track the newest message we've seen
let seenMessageIds = new Set(); // Prevent duplicates

// ── API calls ──
async function fetchJSON(url) {
    const res = await fetch(url);
    return res.json();
}

async function loadStats() {
    const stats = await fetchJSON("/api/stats");
    document.getElementById("stat-msgs").textContent = stats.total_messages.toLocaleString();
    document.getElementById("stat-servers").textContent = stats.total_servers;
    document.getElementById("stat-channels").textContent = stats.total_channels;
}

async function loadServers() {
    const servers = await fetchJSON("/api/servers");
    const sel = document.getElementById("server-filter");
    sel.innerHTML = '<option value="">All Servers</option>';
    servers.forEach(s => {
        const opt = document.createElement("option");
        opt.value = s.guild_id;
        opt.textContent = s.guild_name || s.guild_id;
        sel.appendChild(opt);
    });
}

async function loadChannels() {
    let url = "/api/channels";
    if (currentServer) url += `?guild_id=${currentServer}`;
    const channels = await fetchJSON(url);
    const list = document.getElementById("channel-list");
    list.innerHTML = "";
    channels.forEach(ch => {
        const div = document.createElement("div");
        div.className = "channel-item" + (currentChannel === ch.id ? " active" : "");
        div.innerHTML = `
            <div class="ch-name"># ${ch.name || ch.id}</div>
            <div class="ch-server">${ch.guild_name || "DM"}</div>
        `;
        div.onclick = () => selectChannel(ch.id, ch.name);
        list.appendChild(div);
    });
}

function createMessageEl(msg) {
    const initials = (msg.author_name || "?").charAt(0).toUpperCase();
    const ts = new Date(msg.timestamp);
    const timeStr = ts.toLocaleString();
    const attachments = JSON.parse(msg.attachments || "[]");

    const div = document.createElement("div");
    div.className = "message";
    div.dataset.id = msg.id;
    div.innerHTML = `
        <div class="msg-avatar">${initials}</div>
        <div class="msg-body">
            <div class="msg-header">
                <span class="msg-author">${escapeHtml(msg.author_name || "Unknown")}</span>
                <span class="msg-source">${escapeHtml(msg.guild_name || "DM")} / #${escapeHtml(msg.channel_name || "?")}</span>
                <span class="msg-time">${timeStr}</span>
            </div>
            <div class="msg-content">${escapeHtml(msg.content || "")}</div>
            ${attachments.length ? `
                <div class="msg-attachments">
                    ${attachments.map(a => `<span class="attachment-badge">📎 ${escapeHtml(a.filename || "file")}</span>`).join("")}
                </div>
            ` : ""}
        </div>
    `;
    return div;
}

// Full load — used on init, filter change, and search
async function loadMessages(append = false) {
    if (!append) currentOffset = 0;
    let url = `/api/messages?limit=50&offset=${currentOffset}`;
    if (currentChannel) url += `&channel_id=${currentChannel}`;
    if (currentServer) url += `&guild_id=${currentServer}`;
    if (currentSearch) url += `&search=${encodeURIComponent(currentSearch)}`;

    const messages = await fetchJSON(url);
    const feed = document.getElementById("message-feed");

    if (!append) {
        feed.innerHTML = "";
        seenMessageIds.clear();
        latestMessageId = null;
    }

    if (messages.length === 0 && !append) {
        feed.innerHTML = `
            <div class="empty-state">
                <div class="icon">📭</div>
                <p>No messages yet</p>
                <p style="font-size:12px">Make sure bot.py is running and capturing messages</p>
            </div>
        `;
        return;
    }

    messages.forEach(msg => {
        if (seenMessageIds.has(msg.id)) return;
        seenMessageIds.add(msg.id);
        feed.appendChild(createMessageEl(msg));
    });

    // Track the newest message ID (messages are sorted DESC, so first is newest)
    if (messages.length > 0 && !append) {
        latestMessageId = messages[0].id;
    }

    // Load more button
    const oldLoadMore = feed.querySelector(".load-more");
    if (oldLoadMore) oldLoadMore.remove();
    if (messages.length >= 50) {
        const loadMoreDiv = document.createElement("div");
        loadMoreDiv.className = "load-more";
        loadMoreDiv.innerHTML = `<button onclick="loadMore()">Load More</button>`;
        feed.appendChild(loadMoreDiv);
    }

    updateCount();
}

// Incremental poll — only fetch messages newer than what we have
async function pollNewMessages() {
    if (!latestMessageId) return;
    if (currentSearch) return; // Don't stream while searching

    let url = `/api/messages?limit=50&after_id=${latestMessageId}`;
    if (currentChannel) url += `&channel_id=${currentChannel}`;
    if (currentServer) url += `&guild_id=${currentServer}`;

    const messages = await fetchJSON(url);
    if (messages.length === 0) return;

    const feed = document.getElementById("message-feed");

    // Remove empty state if present
    const empty = feed.querySelector(".empty-state");
    if (empty) empty.remove();

    // Messages come back DESC (newest first), so reverse to insert in order
    const newMsgs = messages.filter(m => !seenMessageIds.has(m.id)).reverse();

    newMsgs.forEach(msg => {
        seenMessageIds.add(msg.id);
        const el = createMessageEl(msg);
        el.classList.add("message-new");
        feed.insertBefore(el, feed.firstChild);
    });

    // Update latest ID to the newest one
    if (messages.length > 0) {
        // messages[0] is the newest (DESC order)
        latestMessageId = messages[0].id;
    }

    updateCount();
}

function updateCount() {
    const feed = document.getElementById("message-feed");
    const count = feed.querySelectorAll(".message").length;
    document.getElementById("msg-count").textContent = `${count} shown`;
}

function loadMore() {
    currentOffset += 50;
    const loadMoreBtns = document.querySelectorAll(".load-more");
    loadMoreBtns.forEach(b => b.remove());
    loadMessages(true);
}

// ── Interactions ──
function selectAll() {
    currentChannel = null;
    document.getElementById("btn-all").classList.add("active");
    document.querySelectorAll(".channel-item").forEach(el => el.classList.remove("active"));
    document.getElementById("feed-title").innerHTML = '<span class="refresh-dot"></span>All Messages';
    loadMessages();
}

function selectChannel(id, name) {
    currentChannel = id;
    document.getElementById("btn-all").classList.remove("active");
    document.querySelectorAll(".channel-item").forEach(el => {
        el.classList.toggle("active", el.querySelector(".ch-name").textContent === `# ${name}`);
    });
    document.getElementById("feed-title").innerHTML = `<span class="refresh-dot"></span># ${escapeHtml(name || id)}`;
    loadMessages();
}

function onServerChange() {
    currentServer = document.getElementById("server-filter").value || null;
    currentChannel = null;
    document.getElementById("btn-all").classList.add("active");
    loadChannels();
    loadMessages();
}

function debounceSearch() {
    clearTimeout(searchTimeout);
    searchTimeout = setTimeout(() => {
        currentSearch = document.getElementById("search-input").value.trim();
        loadMessages();
    }, 300);
}

function escapeHtml(text) {
    const div = document.createElement("div");
    div.textContent = text;
    return div.innerHTML;
}

function toggleSidebar() {
    const sidebar = document.getElementById("sidebar");
    const expandBtn = document.getElementById("expand-toggle");
    sidebar.classList.toggle("collapsed");
    expandBtn.classList.toggle("visible");
}

async function clearHistory() {
    if (!confirm("Clear all message history? This cannot be undone.")) return;
    await fetch("/api/clear", { method: "POST" });
    seenMessageIds.clear();
    latestMessageId = null;
    await loadStats();
    await loadServers();
    await loadChannels();
    await loadMessages();
}

// ── Init & streaming poll ──
async function init() {
    await loadStats();
    await loadServers();
    await loadChannels();
    await loadMessages();
}

// Poll for new messages every 2 seconds — only fetches what's new
setInterval(async () => {
    await loadStats();
    await pollNewMessages();
    // Refresh sidebar channels periodically (new channels might appear)
}, 2000);

// Refresh server list less frequently
setInterval(async () => {
    await loadServers();
    await loadChannels();
}, 30000);

init();
</script>
</body>
</html>
"""


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@app.route("/")
def index():
    return render_template_string(TEMPLATE)


@app.route("/api/stats")
def api_stats():
    try:
        return jsonify(get_stats())
    except Exception:
        return jsonify({"total_messages": 0, "total_servers": 0, "total_channels": 0, "total_authors": 0, "top_channels": []})


@app.route("/api/servers")
def api_servers():
    return jsonify(get_servers())


@app.route("/api/channels")
def api_channels():
    guild_id = request.args.get("guild_id")
    return jsonify(get_channels(guild_id))


@app.route("/api/messages")
def api_messages():
    channel_id = request.args.get("channel_id")
    guild_id = request.args.get("guild_id")
    search = request.args.get("search")
    after_id = request.args.get("after_id")
    limit = min(int(request.args.get("limit", 100)), 500)
    offset = int(request.args.get("offset", 0))
    return jsonify(get_messages(channel_id, guild_id, search, limit, offset, after_id))


@app.route("/api/clear", methods=["POST"])
def api_clear():
    try:
        conn = get_db()
        conn.execute("DELETE FROM messages")
        conn.execute("DELETE FROM channels")
        conn.commit()
        conn.execute("VACUUM")
        conn.close()
        return jsonify({"status": "ok"})
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    if not DB_PATH.exists():
        print("[!] No database found. Run bot.py first to start capturing messages.")
        print("    Starting dashboard anyway (it will show empty state)...")
        init_db_conn = sqlite3.connect(str(DB_PATH))
        init_db_conn.execute("PRAGMA journal_mode=WAL")
        init_db_conn.execute("""
            CREATE TABLE IF NOT EXISTS messages (
                id TEXT PRIMARY KEY, channel_id TEXT, channel_name TEXT,
                guild_id TEXT, guild_name TEXT, author_id TEXT,
                author_name TEXT, author_avatar TEXT, content TEXT,
                timestamp TEXT, attachments TEXT, embeds TEXT,
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP
            )
        """)
        init_db_conn.execute("""
            CREATE TABLE IF NOT EXISTS channels (
                id TEXT PRIMARY KEY, name TEXT, guild_id TEXT,
                guild_name TEXT, last_seen DATETIME
            )
        """)
        init_db_conn.commit()
        init_db_conn.close()

    print("=" * 50)
    print("  Discord Aggregator Dashboard")
    print("  http://localhost:5555")
    print("=" * 50)
    app.run(host="127.0.0.1", port=5555, debug=False)
