---
id: DD-RAW-READINGS
type: data-dictionary
title: The raw_readings table
owner: Cold-Chain Exception Desk
updated: 2026-12-23
related: [DD-SHIPMENTS, SOP-03, GL-LOGGER]
---

# The raw_readings table

One row for each logger reading, 19300 rows in all. The table is in the Northfield warehouse, `warehouse/northfield.db`. To read one shipment's rows, use the warehouse tool `get_readings`.

The logger files under `data/raw/loggers/` are the evidence. [SOP-03](../sop/sop-03.md) has the rules.

| Column | Meaning |
|---|---|
| `shipment_id` | The shipment. See [DD-SHIPMENTS](dd-shipments.md). |
| `timestamp` | The time of the reading, in UTC. |
| `temp_c` | The temperature, in degrees Celsius. |
