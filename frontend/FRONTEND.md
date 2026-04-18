# RegIntel Frontend — CLAUDE.md

## What this is

Vue 3 SPA for the RegIntel regulatory intelligence platform. Displays FDA warning letters pulled from a AWS Lambda + DynamoDB backend. Deployed on Vercel.

---

## Tech Stack

| Layer | Choice |
|-------|--------|
| Framework | Vue 3 (Composition API, `<script setup>`) |
| State | Pinia |
| Routing | Vue Router 4 (web history) |
| HTTP | axios (single instance in `useApi.js`) |
| Markdown | marked |
| Styling | Tailwind CSS utility classes (no config file — classes inline) |
| Build | Vite 5 |
| Analytics | `@vercel/analytics` (injected in `main.js`) + custom GDPR-safe beacon (`useAnalytics.js`) |
| Deployment | Vercel (static SPA) |

---

## Project Structure

```
frontend/
├── src/
│   ├── main.js                    # App entry — Pinia + Router + Vercel analytics
│   ├── App.vue                    # Root component
│   ├── router/index.js            # Route definitions + page tracking
│   ├── layouts/
│   │   └── AppLayout.vue          # Shell: left nav rail + top header
│   ├── views/
│   │   ├── LandingView.vue        # Public landing page (/)
│   │   ├── DashboardView.vue      # Intelligence feed (/app)
│   │   ├── LetterDetailView.vue   # Letter deep-dive (/letters/:id)
│   │   ├── AnalyticsView.vue      # Charts + aggregates (/analytics)
│   │   └── ChatBotView.vue        # Standalone chatbot (/chat)
│   ├── components/
│   │   ├── chat/
│   │   │   └── ChatPanel.vue      # Reusable chat UI (used standalone + embedded)
│   │   └── letters/
│   │       └── LetterSelector.vue # Paginated letter picker (used in ChatBotView)
│   ├── composables/
│   │   ├── useApi.js              # All HTTP calls (axios)
│   │   ├── useChat.js             # Chat send/mode/letter selection helpers
│   │   └── useAnalytics.js        # GDPR-safe pageview beacon
│   └── stores/
│       └── chatStore.js           # Pinia: messages, letters, pagination, per-letter conversations
├── vite.config.js                 # Dev proxy + build config
└── package.json
```

---

## Routes

| Path | View | Notes |
|------|------|-------|
| `/` | `LandingView` | Public, no layout shell |
| `/app` | `DashboardView` | Intelligence feed (KPIs + letter list) |
| `/letters/:id` | `LetterDetailView` | Letter detail with tabs |
| `/analytics` | `AnalyticsView` | Charts + aggregates |
| `/chat` | `ChatBotView` | Standalone "Ask RegIna" chatbot |

All `/app`, `/letters/*`, `/analytics`, `/chat` routes render inside `AppLayout.vue`.

---

## API Layer

**Single axios instance** in `useApi.js`:
- Base URL: `VITE_API_BASE_URL` env var (defaults to `/api` for dev, set to API Gateway URL in production)
- Timeout: `VITE_API_TIMEOUT_MS` (defaults to 120s — needed because full-letter context stuffing is slow)

**Dev proxy** (vite.config.js): `/api/*` → `http://127.0.0.1:5001` (local Python server)

```
# Local dev: start the backend
.venv/bin/python src/fda_dashboard_api/run_local_server.py
```

**Calls made:**

| Function | Method | Path | Used by |
|----------|--------|------|---------|
| `fetchLetters` | GET | `/letters` | ChatBotView — letter picker |
| `fetchLettersList` | GET | `/api/letters` | DashboardView |
| `fetchLetterDetail` | GET | `/api/letters/:id` | LetterDetailView |
| `fetchAnalyticsSummary` | GET | `/api/analytics/summary` | DashboardView KPIs |
| `fetchAnalyticsExtended` | GET | `/api/analytics/extended` | AnalyticsView charts |
| `sendChatQuery` | POST | `/chat` | ChatPanel |

**Note:** `fetchLetters` (chatbot letter list) hits `/letters` while dashboard calls use `/api/letters`. These are two different Lambda endpoints behind the same API Gateway base URL.

---

## Chatbot Architecture

**No RAG. No vector search. No Docling.**

Full-text context stuffing via OpenAI:
```
User question + selected letter ID
    → POST /chat (fda_rag_chatbot Lambda)
    → Fetch full letter text from S3
    → Send full text + question to OpenAI GPT-4o-mini
    → Return { answer, sources: [] }
```

**ChatPanel.vue** is the reusable chat component. It is used in two contexts:
1. **Standalone** at `/chat` — user picks a letter from the LetterSelector, then asks questions
2. **Embedded** inside `LetterDetailView.vue` at the "Ask RegIna" tab — `letterId` is passed as a prop, per-letter conversation history stored separately in `chatStore.letterConversations`

**Source citations** (`msg.sources`) are rendered if present but the backend always returns `[]`. The UI is ready for future citations if the backend is updated.

**Conversation history** is passed on each request as `[{ question, answer }, ...]` so the model has context across turns.

---

## State (Pinia — chatStore.js)

```
chatStore
├── messages[]               # Active conversation (global mode)
├── mode                     # 'single_letter' (only mode currently used)
├── selectedLetter           # Currently selected letter object
├── letterConversations{}    # Per-letter conversations (embedded ChatPanel)
├── letters[]                # Paginated letter list for picker
├── nextToken                # DynamoDB pagination cursor
├── hasMoreLetters           # Whether more pages exist
├── lettersLoading/Error     # Loading/error state for letter list
└── searchQuery              # Current letter search string
```

Messages clear when letter or mode changes.
Letter list supports paginated load-more + search (debounced 300ms).

---

## LetterDetailView Tabs

| Tab | Content |
|-----|---------|
| Overview | Executive summary + Key Facts grid |
| Violations | Numbered violation list (title + FDA observation) |
| Actions | Consolidated corrective actions |
| Citations | CFR citations + FD&C Act sections (deduplicated chips) |
| Ask RegIna | Embedded ChatPanel with per-letter history |
| Source | Link to full letter on FDA.gov |

---

## Design System

- **Primary color:** `#007aff` (iOS blue) — buttons, active states, links
- **Navy:** `#1A2B49` — left nav rail, RegIna avatar background
- **Surface:** `#f6f7f8` — page background
- **Serif font:** Merriweather — headings
- **Sans font:** Display font (Tailwind `font-display`) — body/UI
- **Dark mode:** Supported via Tailwind `dark:` variants throughout
- Material Symbols Outlined icons (loaded via CDN in index.html)

---

## Environment Variables

| Variable | Purpose | Default |
|----------|---------|---------|
| `VITE_API_BASE_URL` | Backend API base (API Gateway URL in prod) | `/api` |
| `VITE_API_TIMEOUT_MS` | Axios timeout in ms | `120000` |
| `VITE_API_PROXY_TARGET` | Dev proxy target | `http://127.0.0.1:5001` |
| `VITE_TRACK_API_URL` | Custom analytics beacon endpoint | (unset = disabled) |
| `VITE_SITE_ID` | Site identifier for analytics | `""` |

---

## Local Development

```bash
cd frontend
npm install
npm run dev        # Vite dev server on :3000, proxies /api → :5001
npm run build      # Production build to dist/
npm run preview    # Preview production build
```

Backend must be running on port 5001:
```bash
# From repo root
.venv/bin/python src/fda_dashboard_api/run_local_server.py
```

For chatbot `/chat` endpoint locally: the local server in `run_local_server.py` should also handle the chatbot Lambda — check whether it wires up both.

---

## Key Patterns

- **Composables over mixins:** All logic in `useApi.js`, `useChat.js`, `useAnalytics.js`
- **Pinia stores for shared state:** Only `chatStore` currently; dashboard data is local component state
- **No global loading state for dashboard:** Each view manages its own loading/error
- **ChatPanel is truly reusable:** Props (`letterId`, `embedded`) control behavior; store handles multi-context history
- **Pagination:** DynamoDB `next_token` cursor pattern, deduplicated on append
- **Search debounce:** 300ms debounce on letter search input

---

## What's NOT in the frontend (no-RAG architecture)

- No vector/embedding search
- No Docling parsing output displayed
- No chunk sources shown (sources array is always empty from backend)
- No "all letters" mode fully wired (mode toggle exists in store but chatbot only handles `single_letter`)
- No product normalization UI (future Enhancement #0)
