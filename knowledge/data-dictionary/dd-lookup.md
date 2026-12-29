---
id: DD-LOOKUP
type: data-dictionary
title: Where to look up records
owner: Cold-Chain Exception Desk
updated: 2026-12-28
related: [DD-SHIPMENTS, DD-CARRIERS, DD-LANES]
---

# Where to look up records

The desk looks up shipments, carriers, and lanes in the Northfield warehouse, through the `northfield-warehouse` tools. It doesn't use the CSV files in `data/reference/` for lookups.

Source: the `shipment-lookup` skill.

- One shipment, by ID: `get_shipment`
- Shipments by carrier, lane, or date: `list_shipments`
- Carrier names and IDs: `list_carriers`
- Lane names and IDs: `list_lanes`

The columns are described in [DD-SHIPMENTS](dd-shipments.md), [DD-CARRIERS](dd-carriers.md), and [DD-LANES](dd-lanes.md).
