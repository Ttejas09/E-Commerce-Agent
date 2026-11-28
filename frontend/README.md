# Anticipatory Commerce — Storefront UI

A calm, editorial React 19 interface for the Anticipatory Commerce Agent. As a shopper types or speaks a request word by word, the UI displays live slot extraction, confidence tracking across the 94% commit gate, search budget usage, superseded ghost chips, and a step-by-step Decision Journey trace.

---

## Stack

- **React 19** + **TypeScript** + **Vite**
- **Tailwind CSS v4** design tokens mapped to light/dark themes
- **Motion (`framer-motion`)** & **Lucide React**
- **Web Speech API** (`en-IN`) for live browser speech streaming

---

## Running Locally

```bash
npm install
npm run dev
```

Vite serves the app on `http://localhost:5173` and proxies `/agent`, `/products`, and `/health` to the FastAPI backend (`http://127.0.0.1:8000`). On load, the UI checks `/health` and switches automatically to **`Agent Live`**, falling back to **`Offline Mock`** (`src/lib/mock.ts`) if the backend is offline.

To build and check linting cleanly:

```bash
npm run lint
npm run build
```

---

## 3-Zone Layout

- **The Request:** Live transcript tokens with strikethrough + `"changed"` markers on self-corrections, voice input toggle, pace control (`150–700 ms`), sample chips, and live input.
- **What I Understood:** Pop-in slot chips (`category`, `brand`, `colour`, `size`, `max_price`, `min_price`) with replaced ghost values, confidence meter (`94%` gate), search budget pips, and `CommitTimeline` separating true early locks from end-of-request selections.
- **The Pick:** Product recommendation cards across all 16 catalogue categories, early `"COMMITTED"` stamp, and `"How It Picked & Finalized"` Decision Journey trace.
