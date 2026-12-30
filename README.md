# 🎬 Yt Optimizer — Multi-Clip AI YouTube Shorts Generator, Publisher & Scheduler

An end-to-end **FastAPI + Modern Web UI + FFmpeg + Google Gemini Veo / Imagen 3 + YouTube Data API v3** studio that bypasses Gemini's 10-second per-clip limit by generating **multiple visually-locked clips** and stitching them into **one seamless, rhythmic 9:16 YouTube Short** (10s–60s), complete with:

- **Locked Style Bible & Frame-Chaining**: Shared palette, lighting, camera lens, motion rhythm, and BPM across every clip—plus optional **last-frame → next-clip visual chaining** so every cut feels like one continuous shoot.
- **Seamless FFmpeg Stitcher**: Normalizes all clips to `1080×1920 @ 30fps`, applies consistent color grading, and combines them with rhythmic `xfade` transitions and `acrossfade` audio continuity.
- **Market Research & Viral SEO**: Analyzes niche retention triggers, best posting windows, and produces editable Title (≤60 chars), Description, YouTube Tags, **strictly lowercase hashtags**, and a pinned comment.
- **Eye-Catchy 9:16 Thumbnail Generator**: Uses **Gemini Nano Banana 3 (`gemini-nano-banana-3`)** (with Nano Banana 2.1, legacy Imagen 3, and video-frame extraction fallbacks) plus bold high-CTR **Pillow** typography overlays.
- **Direct YouTube Channel Publishing & Scheduling**: OAuth 2.0 channel connection to post immediately **or** schedule for any date/time (native YouTube `publishAt` scheduling or persistent local `APScheduler` backed by SQLite).

---

## 🏗️ Why FastAPI + Zero-Build Web UI (Optimal Choice)

Instead of Reflex, this studio uses **FastAPI + SQLite + APScheduler + FFmpeg + Static Tailwind/JS SPA** because:
1. **Native async background pipelines & persistent scheduling** without WebSocket state drops.
2. **One-command startup** (`python run.py`) — zero Node.js/npm build step required.
3. **Direct streaming & file serving** for stitched MP4 clips, thumbnails, and OAuth callbacks on the same origin.
4. **Full control over FFmpeg subprocesses** for true multi-clip color normalization and `xfade` rhythm assembly.

---

## 🧭 System Architecture

```mermaid
flowchart TD
    subgraph UI["🖥️ Creator Studio Web UI (frontend/)"]
        Builder["Create Studio\n(Channel, Duration 10-60s, Style, Transition)"]
        Tracker["Live 5-Stage Pipeline Tracker"]
        Review["Review & Edit Workspace\n(9:16 Video, Thumbnail, Metadata, Storyboard)"]
        PublishUI["Post Now / Schedule Picker"]
        QueueUI["Schedule Queue & Library"]
    end

    subgraph API["⚙️ FastAPI Backend (backend/main.py)"]
        Router["REST API & OAuth Callback"]
        DB[("SQLite (storage/db/studio.db)\nJobs, Settings, Schedules")]
        Sched["APScheduler\n(Persistent Local Jobs)"]
    end

    subgraph Pipeline["🤖 5-Stage Multi-Clip Pipeline"]
        S1["1. StoryboardAgent\n(Style Bible + <=10s Beat Split)"]
        S2["2. VeoEngine\n(Render Clips + Last-Frame Chaining)"]
        S3["3. VideoStitcher (FFmpeg)\n(1080x1920, Color Grade, xfade + acrossfade)"]
        S4["4. MarketResearchSeoAgent\n(Viral Score, Title, Tags, lowercase #hashtags)"]
        S5["5. ThumbnailAgent\n(Nano Banana 3 / Frame + Pillow)"]
    end

    subgraph Google["☁️ Google AI & YouTube APIs"]
        Gemini["Gemini 2.5 Flash"]
        Veo["Gemini Omni 1.2 Flash\n(Video + Frame Interpolation)"]
        Imagen["Nano Banana 3\n(9:16 Thumbnail Art)"]
        YT["YouTube Data API v3\n(Upload, Thumbnail, publishAt, Comments)"]
    end

    Builder -->|POST /api/generate| Router
    Router --> DB
    Router --> S1
    S1 <--> Gemini
    S1 --> S2
    S2 <--> Veo
    S2 -->|Extracted last frame -> next clip| S2
    S2 --> S3
    S3 --> S4
    S4 <--> Gemini
    S4 --> S5
    S5 <--> Imagen
    S5 --> DB
    DB -.->|Poll /api/jobs/:id| Tracker
    DB -.-> Review
    PublishUI -->|POST /api/jobs/:id/publish| Router
    Router -->|Mode: Now or Native Schedule| YT
    Router -->|Mode: Local Schedule| Sched
    Sched -->|At scheduled timestamp| YT
    QueueUI <--> DB
```

---

## 🔁 Multi-Clip Continuity Sequence

```mermaid
sequenceDiagram
    autonumber
    actor Creator
    participant UI as Studio UI
    participant Pipe as Pipeline Orchestrator
    participant SB as StoryboardAgent
    participant Veo as Gemini Veo (<=10s)
    participant FF as FFmpeg Stitcher
    participant SEO as Market/SEO + Thumbnail
    participant YT as YouTube Data API v3

    Creator->>UI: Choose 30s Short, Channel, Aesthetic & Transition
    UI->>Pipe: Start job (30s -> 3 x 10s clips)
    Pipe->>SB: Plan 3 beats + locked Style Bible (palette, lens, BPM)
    SB-->>Pipe: Storyboard (Clip 1..3 + Start/End anchors)

    loop For each clip (1 to N)
        Pipe->>Veo: Render clip i (<=10s) with Style Bible + prev last frame
        Veo-->>Pipe: Clip i MP4
        Pipe->>FF: Extract final frame of clip i (for clip i+1 chaining)
    end

    Pipe->>FF: Normalize 1080x1920@30fps + color grade + xfade + acrossfade
    FF-->>Pipe: Single cohesive final MP4
    Pipe->>SEO: Market research, title, description, tags, lowercase #hashtags + 9:16 thumbnail
    SEO-->>UI: Ready for review

    Creator->>UI: Edit metadata & choose Post Now OR Schedule (date/time)
    UI->>YT: Upload Short + custom thumbnail (+ publishAt if scheduled)
    YT-->>Creator: Published / Scheduled confirmation
```

---

## 📁 Project Structure

```text
youtube-gen/
├── backend/
│   ├── __init__.py
│   ├── config.py                    # Env config, aesthetics, transitions, hooks
│   ├── db.py                        # SQLite persistence (jobs, schedules, settings)
│   ├── main.py                      # FastAPI server, REST API & OAuth routes
│   ├── models/
│   │   ├── __init__.py
│   │   ├── channel.py               # Channel presets & best posting hours
│   │   └── schemas.py               # Pydantic schemas (StyleBible, ClipSpec, etc.)
│   └── services/
│       ├── __init__.py
│       ├── storyboard_agent.py      # Multi-clip <=10s splitter & locked Style Bible
│       ├── veo_engine.py            # Gemini Veo clip generator + frame-chaining
│       ├── video_stitcher.py        # FFmpeg normalization, color grade & xfade stitch
│       ├── market_research_seo.py   # Viral research, tags, lowercase hashtags
│       ├── thumbnail_agent.py       # Imagen 3 / frame extractor + Pillow viral overlay
│       ├── youtube_publisher.py     # YouTube Data API v3 OAuth, upload & publishAt
│       ├── scheduler.py             # APScheduler persistent local scheduling
│       └── pipeline.py              # 5-stage async background orchestrator
├── frontend/
│   ├── index.html                   # Creator Studio SPA (Create, Schedule, Library)
│   ├── styles.css                   # Dark glassmorphism creator theme
│   └── app.js                       # Reactive UI logic, polling & scheduling
├── storage/
│   ├── clips/                       # Individual <=10s Veo clips & chain frames
│   ├── videos/                      # Final stitched 9:16 MP4 Shorts
│   ├── thumbnails/                  # Generated 1080x1920 PNG thumbnails
│   ├── audio/                       # Optional audio assets
│   └── db/                          # SQLite DB, client_secret.json, OAuth token
├── run.py                           # One-command launcher
├── requirements.txt
├── .env.example
├── .gitignore
└── README.md
```

---

## 🚀 Quick Start

### 1. Install Dependencies
```bash
pip install -r requirements.txt
```
Also install **FFmpeg** on your system PATH (used for seamless `xfade` stitching, frame-chaining, and color normalization). If FFmpeg is not installed yet, the app still runs with a graceful fallback.

### 2. Configure Keys (Optional — or enter directly in UI Settings)
```bash
cp .env.example .env
```
Add your `GEMINI_API_KEY` inside `.env` or click **Settings** in the top-right corner of the app.

### 3. Connect Your YouTube Channel (for live posting & native scheduling)
1. In [Google Cloud Console](https://console.cloud.google.com/), enable **YouTube Data API v3**.
2. Create an **OAuth 2.0 Client ID (Web application)** with redirect URI:
   `http://localhost:8000/api/youtube/callback`
3. Download `client_secret.json` and upload it inside the app's **Settings** modal (or place it at `storage/db/client_secret.json`).
4. Click **Connect YouTube Channel**.

### 4. Launch the Studio
```bash
python run.py
```
Open **`http://localhost:8000`**.

---

## 🔒 Notes
- **Gemini 10s Limit**: Videos longer than 10s (15s–60s) are automatically split into balanced `<=10s` clips (e.g., `30s = 3 × 10s`), chained with frame conditioning, color-normalized, and stitched with rhythmic transitions into one cohesive Short.
- **Strictly Lowercase Hashtags**: Enforced in both the AI prompt, backend API, and UI metadata editor.
- **Scheduling**: Choose **Native YouTube Schedule** (uses `publishAt` so YouTube publishes even when your computer is off) or **Local Auto-Publish** (persisted via SQLite + APScheduler).
