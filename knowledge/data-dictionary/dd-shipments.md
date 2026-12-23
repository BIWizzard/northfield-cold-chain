---
id: DD-SHIPMENTS
type: data-dictionary
title: The shipments table
owner: Cold-Chain Exception Desk
updated: 2026-12-23
related: [DD-CARRIERS, DD-LANES, DD-RAW-READINGS]
---

# The shipments table

One row for each shipment, 200 rows in all. The table is in the Northfield warehouse, `warehouse/northfield.db`.

| Column | Meaning |
|---|---|
| `shipment_id` | The shipment's ID, such as `SHP-0001`. SHP-0059 and SHP-0191 are each on two rows. |
| `ship_date` | The date the shipment left, in UTC-5. `data/reference/shipments.csv` has the UTC date, so 16 rows differ. |
| `departed_at` | The time of the first logger reading, in UTC-5. It is empty for SHP-0042, SHP-0128, and SHP-0189, which have no logger file. |
| `week` | The week label, from `week-01` to `week-13`. |
| `carrier_id` | The carrier. See [DD-CARRIERS](dd-carriers.md). |
| `lane_id` | The lane. See [DD-LANES](dd-lanes.md). |
| `product_category` | `fresh`, `frozen`, or `marinated`. |
| `logger_file` | The path of the shipment's logger file. |
