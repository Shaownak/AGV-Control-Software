# ui — FCS desktop app (Tauri 2 + React + TypeScript)

**Purpose:** operator / engineer / admin desktop app: Fleet Overview with live map, AGV detail, Manual Drive
(joystick + gamepad), Map Studio, Missions, Tuning & Calibration, Diagnostics, Settings. Tray icon,
native alarm notifications, kiosk mode. Talks to the backend on `localhost` (REST + WebSocket).

**Stack:** Vite, Tailwind + shadcn/ui, Zustand, TanStack Query, PixiJS, Recharts, Gamepad API.

**Run / test:** set up in P1.6 (`npm install; npm run tauri dev`; `npm test`).
Requires Rust + MSVC Build Tools + WebView2 on Windows.
