<div align="center">

# pppixiv

*A modern, lightweight, self-hosted **Pixiv** gallery & concurrent batch downloader.*

[![build](https://img.shields.io/github/actions/workflow/status/MGMCN/pppixiv/pr.yml?logo=github)](https://github.com/MGMCN/pppixiv/actions)
[![image](https://img.shields.io/docker/pulls/godmountain/pppixiv?logo=docker&logoColor=white)](https://hub.docker.com/r/godmountain/pppixiv)
[![issue](https://img.shields.io/github/issues/MGMCN/pppixiv?logo=github)](https://github.com/MGMCN/pppixiv/issues)
[![license](https://img.shields.io/github/license/MGMCN/pppixiv)](LICENSE)
![last_commit](https://img.shields.io/github/last-commit/MGMCN/pppixiv?color=blue&logo=github)

[Features](#features) &middot;
[Quick Start](#quick-start) &middot;
[Authentication](#authentication-oauth-pkce) &middot;
[Configuration](#configuration) &middot;
[API Reference](#api-reference) &middot;
[Contributing](#contributing)

</div>

---

## Features

- **Zero-Driver OAuth 2.0 PKCE Auth** — No Chrome, no Chromedriver, no Selenium. Slim `python:3.12-slim` image supporting both `linux/amd64` and `linux/arm64` (fixes `#78`).
- **Studio-Grade Responsive Gallery UI** — Glassmorphic Obsidian Dark & Porcelain Light themes, instant masonry preview via SSRF-hardened image proxy, keyboard-driven Lightbox viewer, trending tags cloud, filters (bookmarks, shape, media type, R-18 blur, AI toggle), and density controls (fixes `#33`).
- **Powerful Search & Discovery** — Browse Rankings, search by **Keyword / Tag** (`#59`), lookup Artist UID or Artwork ID, explore your Bookmarks and Following feed.
- **High-Fidelity Concurrent Downloader** — Original-resolution single images, multi-page manga (`meta_pages`), **Ugoira animated GIF / WebP** conversion, SQLite metadata & deduplication, customizable `FILENAME_TEMPLATE`, and real-time **SSE progress streaming**.
- **Production-Ready Deployment** — Built-in Gunicorn server, `docker-compose.yml` with **Nginx reverse proxy** (`proxy_buffering off` for SSE, fixes `#7`), and native `HTTP_PROXY` / `HTTPS_PROXY` support.
- **Offline Local Vault** — Browse, filter, and manage previously downloaded works directly from disk with SQLite metadata.

## Quick Start

### Option 1: Docker Compose + Nginx (Recommended)

```bash
cp .env.example .env
# Optional: set PIXIV_REFRESH_TOKEN and HTTP_PROXY/HTTPS_PROXY in .env
docker compose up -d --build
```

Open `http://localhost:3333` in your browser. If `PIXIV_REFRESH_TOKEN` is not set yet, the **Connect Pixiv Account** setup modal guides you through obtaining one in seconds.

### Option 2: Docker Run

```bash
docker build -t pppixiv:latest .
docker run -d --name pppixiv \
  -p 3333:5000 \
  -e PIXIV_REFRESH_TOKEN="your_refresh_token" \
  -e HTTP_PROXY="http://host.docker.internal:7890" \
  -v /path/to/Illusts:/APP/Illusts \
  -v /path/to/data:/APP/data \
  pppixiv:latest
```

### Option 3: Local Python

```bash
python3 -m pip install -r requirements.txt
cp .env.example .env
python3 main.py
```

## Authentication (OAuth PKCE)

Pixiv deprecated username/password logins in favor of OAuth 2.0 refresh tokens. You can connect in either of two ways:

1. **Web UI Onboarding (Easiest):** Start `pppixiv`, open `http://localhost:3333`, click **Connect → Guided PKCE Login**, generate the login link, sign in, and paste the redirected callback `code` or URL. The token is persisted to `data/token.json` (`0600`).
2. **CLI Helper:**

   ```bash
   python3 auth_helper.py
   # Or with a proxy:
   python3 auth_helper.py --proxy http://127.0.0.1:7890
   ```

   Copy the printed `PIXIV_REFRESH_TOKEN` into your `.env` file.

## Configuration

| Variable | Default | Description |
| :--- | :--- | :--- |
| `PIXIV_REFRESH_TOKEN` | *(empty)* | Pixiv OAuth refresh token (optional if configured via Web UI). |
| `PORT` | `5000` | Server listen port inside the container. |
| `HTTP_PROXY` / `HTTPS_PROXY` | *(empty)* | Optional proxy URL for Pixiv API and CDN image downloads. |
| `DOWNLOAD_DIR` | `./Illusts` | Root directory for downloaded artworks. |
| `DATA_DIR` | `./data` | Directory for SQLite database (`pppixiv.db`) and `token.json`. |
| `FILENAME_TEMPLATE` | `{author_name}/{title}_{id}` | Supports `{author_name}`, `{author_id}`, `{title}`, `{id}`, `{page}`. |
| `MAX_WORKERS` | `4` | Concurrent download workers (`1`–`8`). |
| `UGOIRA_FORMAT` | `gif` | Output animation format for Ugoira works (`gif` or `webp`). |
| `LOG_LEVEL` | `INFO` | Logging verbosity (`DEBUG`, `INFO`, `WARNING`, `ERROR`). |

## API Reference

All endpoints accept JSON or form-encoded payloads. Legacy endpoints remain backward-compatible.

| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `GET` | `/health` | Container healthcheck & auth status. |
| `GET` | `/api/status` | Auth state, user profile, config summary, and Vault stats. |
| `POST` | `/api/auth/pkce/start` | Generate one-time OAuth PKCE login URL. |
| `POST` | `/api/auth/pkce/exchange` | Exchange callback code for refresh token and persist it. |
| `POST` | `/api/auth/token` | Verify and persist a raw `refresh_token`. |
| `GET` | `/getTrendingTags` | Fetch Pixiv trending tags with preview thumbnails. |
| `POST` | `/getIllustRanking` | Fetch ranking feed (`mode`, `offset`). |
| `POST` | `/searchIllust` | Search by tag/keyword (`word`, `search_target`, `sort`, `duration`, `offset`). |
| `POST` | `/getIllustListByUid` | Fetch illustrations by artist UID (`uid`, `offset`, `fetch_all`). |
| `POST` | `/getIllustDownloadUrl` | Lookup single artwork metadata (`illust_id`). |
| `POST` | `/getUserBookmarks` | Fetch user bookmarks (`uid`, `restrict`, `tag`, `max_bookmark_id`). |
| `POST` | `/getUserFollowing` | Fetch following feed (`restrict`, `offset`). |
| `GET` | `/api/proxyImage?url=...` | SSRF-hardened proxy for `i.pximg.net` / `s.pximg.net` / `i-cf.pximg.net`. |
| `POST` | `/api/downloadBatch` | Enqueue concurrent batch download task (returns `task.id`). |
| `GET` | `/api/tasks/<id>/stream` | Real-time Server-Sent Events (SSE) progress stream. |
| `POST` | `/api/tasks/<id>/cancel` | Request cancellation of a running download task. |
| `GET` | `/api/history` | Query downloaded artwork history in SQLite (`q`, `author_id`, `limit`, `offset`). |
| `DELETE` | `/api/history/<illust_id>` | Remove a history record (optionally `?delete_files=true`). |

## Preview

<p align="center">
  <img src="image/preview.png" alt="pppixiv gallery preview" width="88%">
</p>

## Testing

```bash
python3 -m compileall -q app router services auth_helper.py main.py tests
python3 -m unittest discover -s tests -v
```

## Contributing

Contributions are welcome on a separately named branch based on the latest version of `main`.
