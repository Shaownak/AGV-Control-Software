# Live Mapping Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans. Steps use checkbox syntax.

**Goal:** show the SLAM map live on the PC and suggest routes from a saved map.
**Architecture:** agent pushes `live_map` PNGs -> backend registry -> `GET /agvs/{id}/live-map` polled by the UI -> one
shared hook feeds 2D and 3D. Route suggestion is a pure TypeScript function applied as a route-editor edit.
**Spec:** docs/superpowers/specs/2026-12-20-live-mapping-design.md

## Review Focus
- Mapping stopped or AGV restarted: the old live map must not stay on screen.
- User leaves Map Studio to drive and returns: "Stop and save" must still be there (state comes from `AgvStatus.mapping`).
- Map grows to the left/bottom: origin changes, walls stay in place, the user's zoom is kept.
- Square or tiny room, unknown speckles, map without free space: a usable graph or a clear message, never a crash.
- Doorway narrower than the clearance: no lane through it.

- [x] **1 Fleet API:** `LiveMapMsg`, `Topic.LIVE_MAP`, `AgvStatus.mapping`, `encode_gray_png(level=)`; tests, tsgen.
- [x] **2 Agent:** fast `occupancy_to_pixels`, live map encoded off the loop, published once per SLAM update, only while mapping.
- [x] **3 fake_agv:** live map that uncovers the hall around the driven path.
- [x] **4 Backend:** registry keeps the latest, drops it when mapping ends; `GET /agvs/{id}/live-map?after=<stamp>` (204 = nothing newer, 404 = not mapping).
- [x] **5 UI data:** trail in the telemetry reducer, `useLiveMap`, free-floor cells in `OccGrid`, measured/simulated rule.
- [x] **6 UI views:** FleetScene3D, ChaseView, FleetMap, Map Studio.
- [x] **7 Routes:** `ui/src/map/suggestRoutes.ts` + tests, "Suggest routes" in the route editor panel.
- [x] **8 Check:** all suites, container tests, `sim-testbot`, the app against a simulated LiDAR; docs, progress, commit.
