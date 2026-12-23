---
id: DD-LANES
type: data-dictionary
title: The lanes table
owner: Cold-Chain Exception Desk
updated: 2026-12-23
related: [DD-SHIPMENTS]
---

# The lanes table

One row for each lane, 10 rows in all. The table is in the Northfield warehouse, `warehouse/northfield.db`.

| Column | Meaning |
|---|---|
| `lane_id` | The lane's ID, `LN-01` to `LN-10`. |
| `origin` | The plant the lane starts from. |
| `destination` | The distribution center (DC) the lane ends at. |
| `transit_hours` | The transit time, in hours. |
