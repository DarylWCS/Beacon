"""Deterministic intent resolver — a stand-in for a server-side LLM with tool
calling. Returns the exact envelope shape the LLM layer will return, so the
assistant endpoint and the frontend contract never change when this is replaced.

Replace resolve_intent() with an LLM + create_card/create_form tool calls
grounded in the data catalog (see design handoff 04-ai-assistant.md). DO NOT
ship this keyword matcher to production as the real assistant."""
from __future__ import annotations

FALLBACK = {
    "kind": "talk",
    "reply": (
        "I can turn that into a board card. Try asking for a metric "
        "(“on-time delivery”, “revenue trend”), a query "
        "(“top SKUs”, “lanes at risk”), or a data-entry form "
        "(“log a maintenance request”)."
    ),
    "chips": ["On-time delivery KPI", "Revenue trend chart", "Top SKUs table", "Log a maintenance request"],
}


def _card(key: str, title: str, steps: list[str]) -> dict:
    return {"kind": "card", "key": key, "title": title, "steps": steps,
            "reply": f"Done — I added a **{title}** card to this board. "
                     f"You can drag it anywhere or refine it from here."}


def _form(slug: str, title: str, steps: list[str]) -> dict:
    return {"kind": "form", "key": "form-" + slug, "title": title, "steps": steps,
            "reply": f"I generated a **{title}** form and placed it on the board. "
                     f"Fill it in and submit to write back to the system."}


def resolve_intent(raw: str) -> dict:
    t = raw.lower()

    def has(*ws: str) -> bool:
        return any(w in t for w in ws)

    if has("form", "log ", "record", "maintain", "enter ", "add a ", "create a record", "data entry", "submit"):
        if has("supplier", "vendor"):
            return _form("supplier", "supplier", ["Detected a data-entry request", "Schema: suppliers (6 fields)", "Generating form card"])
        if has("maintenance", "repair", "equipment", "asset", "work order"):
            return _form("maintenance", "maintenance request", ["Detected a data-entry request", "Schema: maintenance_orders", "Generating form card"])
        if has("inventory", "adjust", "count", "stock"):
            return _form("inventory", "inventory adjustment", ["Detected a data-entry request", "Schema: inventory_txn", "Generating form card"])
        return _form("maintenance", "maintenance request", ["Detected a data-entry request", "No exact schema — using closest", "Generating form card"])

    if has("on-time", "on time", "otd", "delivery perf", "delivery rate"):
        return _card("otd", "On-time delivery", ["Parsed metric: on-time delivery", "Source: shipments (last 14d)", "Building KPI card"])
    if has("fill rate", "fill-rate", "fillrate"):
        return _card("fillrate", "Order fill rate", ["Parsed metric: fill rate", "Source: order_lines", "Building KPI card"])
    if has("backorder", "back order", "oos", "out of stock"):
        return _card("backorders", "Open backorders", ["Parsed metric: backorders", "Source: open_orders", "Building KPI card"])
    if has("cycle time", "dock-to-stock", "cycletime", "lead time"):
        return _card("cycletime", "Avg cycle time", ["Parsed metric: cycle time", "Source: receipts", "Building KPI card"])

    if has("top sku", "top product", "best sell", "velocity", "fast mov"):
        return _card("topskus", "Top SKUs by velocity", ["Interpreted: ranked query", "Source: sku_movement (7d)", "Building table card"])
    if has("lane", "late", "at risk", "delay", "risk"):
        return _card("latelanes", "Lanes at risk", ["Interpreted: predictive query", "Model: ETA risk (48h)", "Building table card"])

    if has("throughput", "units per day", "units/day", "warehouse"):
        return _card("throughput", "Warehouse throughput", ["Interpreted: time series", "Source: outbound (30d)", "Building area chart"])
    if has("revenue trend", "sales trend", "sales over"):
        return _card("revtrend", "Revenue trend", ["Interpreted: time series", "Source: gl_revenue (12mo)", "Building line chart"])
    if has("inventory by", "by region", "on-hand", "on hand", "stock by"):
        return _card("invregion", "Inventory by region", ["Interpreted: grouped aggregate", "Group by: region", "Building bar chart"])
    if has("fulfillment by", "by channel", "orders by", "channel"):
        return _card("fulfilchan", "Fulfillment by channel", ["Interpreted: grouped aggregate", "Group by: channel", "Building bar chart"])
    if has("carrier", "carrier mix", "shipping mix"):
        return _card("carriermix", "Carrier mix", ["Interpreted: share-of-total", "Group by: carrier", "Building donut chart"])
    if has("revenue", "sales", "sell"):
        return _card("revenue", "Revenue (MTD)", ["Parsed metric: revenue MTD", "Source: gl_revenue", "Building KPI card"])

    # Fresh copy so a caller mutating the result can't corrupt the shared default.
    return {**FALLBACK, "chips": list(FALLBACK["chips"])}
