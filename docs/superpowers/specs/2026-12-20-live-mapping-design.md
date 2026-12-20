# Live mapping view and suggested routes - design

**Why:** while mapping, the user sees real LiDAR dots on an invented factory hall. They want to see the room the LiDAR
really measures, and routes made from that map. Approved in conversation on 2026-12-20 ("Auto-made routes").

## Goals
1. While an AGV maps, the PC shows its SLAM map growing (about every 2 s) in the 3D view, the 2D map and Map Studio:
   measured walls, scanned floor light, unexplored dark, the driven path as a line.
2. No invented hall when a real AGV is in the fleet. Without a map: an empty grid around the AGV. The synthetic hall
   stays for simulated fleets.
3. Map Studio suggests a route graph from the free space of a saved map. It opens in the route editor as an unsaved,
   undoable edit; the user checks, edits, saves and publishes it as before.

**Non-goals:** navigation on the test bot (still manual drive only), automatic publishing, stations/chargers/lock zones
guessed by the software, editing the map itself.
**Anti-goals:** a lane closer to an obstacle or to unexplored space than the clearance; live maps slowing the 20 Hz loop.

## Approaches
- Live map transport: (a) AGV pushes a small PNG when SLAM updates it, the UI polls the backend for a newer one
  **[chosen: no WebSocket change, meta and image always match]**; (b) UI asks the AGV on demand (blocks a command slot);
  (c) the PC builds the map from scans (a second, different map).
- Routes: (a) centre lines of the free space (distance transform + thinning) **[chosen: works for rooms and aisles,
  keeps the largest distance to obstacles]**; (b) along the driven path (only where it was driven, copies wobble);
  (c) a lattice of nodes (covers everything, unreadable graph).

## Decisions
- Fleet API: publication `live_map` (`LiveMapMsg`), `AgvStatus.mapping`. Additive; old peers ignore both.
- Route suggestion runs in the UI as a pure function. Clearance = max(0.30 m, vehicle width / 2 + 0.10 m), because the
  narrowest lane the format allows is 0.6 m. Unknown space counts as blocked.
- Start area: the part of the free space that contains the AGV or the map origin (where SLAM started), else the largest.
