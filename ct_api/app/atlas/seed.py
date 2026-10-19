"""Source of truth for Atlas Ops seed data, ported from the design prototype's
data.jsx. Card payloads, the library, alerts, and initial boards live here so
both the library-add path and the assistant produce identical cards."""
from __future__ import annotations

import copy
import math

MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
          "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def series_from(seed: int, n: int, base: float, amp: float, trend: float) -> list[int]:
    """Deterministic pseudo-random series. JS Math.round == floor(x + 0.5)."""
    s = seed
    out: list[int] = []
    for i in range(n):
        s = (s * 9301 + 49297) % 233280
        r = s / 233280
        out.append(max(0, math.floor(base + trend * i + (r - 0.5) * amp + 0.5)))
    return out


# yfmt format tokens (the frontend maps these to formatter fns):
#   "usdK"   -> f"${v}K"
#   "divK1"  -> f"{v/1000:.1f}K"
#   "plainK" -> f"{v}K"

CARD_BUILDERS = {
    "otd": lambda: {
        "type": "kpi", "span": 1, "title": "On-time delivery", "icon": "truck",
        "data": {"value": "94.2", "unit": "%", "delta": 1.8, "deltaLabel": "vs last wk",
                 "spark": series_from(7, 16, 90, 8, 0.25), "good": "up", "foot": "12,840 shipments"}},
    "fillrate": lambda: {
        "type": "kpi", "span": 1, "title": "Order fill rate", "icon": "box",
        "data": {"value": "97.6", "unit": "%", "delta": -0.4, "deltaLabel": "vs last wk",
                 "spark": series_from(13, 16, 97, 4, 0), "good": "up", "foot": "target 98.0%"}},
    "revenue": lambda: {
        "type": "kpi", "span": 1, "title": "Revenue (MTD)", "icon": "kpi",
        "data": {"value": "$4.82", "unit": "M", "delta": 6.1, "deltaLabel": "vs last mo",
                 "spark": series_from(21, 16, 120, 50, 4), "good": "up", "foot": "68% to target"}},
    "backorders": lambda: {
        "type": "kpi", "span": 1, "title": "Open backorders", "icon": "alert",
        "data": {"value": "312", "unit": "", "delta": 14, "deltaLabel": "vs yesterday",
                 "spark": series_from(31, 16, 240, 90, 5), "good": "down", "foot": "$1.2M value"}},
    "cycletime": lambda: {
        "type": "kpi", "span": 1, "title": "Avg cycle time", "icon": "clock",
        "data": {"value": "2.4", "unit": "d", "delta": -0.3, "deltaLabel": "vs last wk",
                 "spark": series_from(44, 16, 70, 20, -0.4), "good": "down", "foot": "dock-to-stock"}},
    "revtrend": lambda: {
        "type": "line", "span": 2, "title": "Revenue trend", "subtitle": "Last 12 months · USD",
        "data": {"labels": MONTHS, "series": [
            {"name": "Actual", "values": series_from(3, 12, 280, 60, 11), "accent": True},
            {"name": "Plan", "values": series_from(3, 12, 300, 10, 12), "dashed": True}],
            "yfmt": "usdK"}},
    "throughput": lambda: {
        "type": "line", "span": 2, "title": "Warehouse throughput", "subtitle": "Units/day · last 30 days",
        "data": {"labels": list(range(1, 31)), "series": [
            {"name": "Outbound", "values": series_from(9, 30, 4200, 1400, 22), "accent": True}],
            "yfmt": "divK1", "sparse": True}},
    "invregion": lambda: {
        "type": "bar", "span": 2, "title": "Inventory by region", "subtitle": "On-hand units · thousands",
        "data": {"labels": ["West", "Midwest", "South", "NE", "Intl"],
                 "values": [428, 386, 512, 274, 198], "accent": 2, "yfmt": "plainK"}},
    "fulfilchan": lambda: {
        "type": "bar", "span": 2, "title": "Fulfillment by channel", "subtitle": "Orders this week",
        "data": {"labels": ["Retail", "Wholesale", "D2C", "Marketplace", "B2B"],
                 "values": [3200, 5400, 8800, 6100, 2400], "accent": 2, "yfmt": "divK1"}},
    "carriermix": lambda: {
        "type": "donut", "span": 1, "title": "Carrier mix", "subtitle": "Outbound volume",
        "data": {"segments": [
            {"name": "Regional", "value": 42}, {"name": "National", "value": 31},
            {"name": "LTL freight", "value": 18}, {"name": "Parcel", "value": 9}]}},
    "topskus": lambda: {
        "type": "table", "span": 2, "title": "Top SKUs by velocity", "subtitle": "Last 7 days",
        "data": {
            "cols": [
                {"k": "sku", "label": "SKU", "mono": True},
                {"k": "name", "label": "Product"},
                {"k": "units", "label": "Units", "align": "right", "mono": True},
                {"k": "trend", "label": "7d", "align": "right", "type": "spark"},
                {"k": "status", "label": "Stock", "type": "pill"}],
            "rows": [
                {"sku": "SKU-4821", "name": "Cordless Drill 18V", "units": "4,120", "trend": series_from(2, 8, 40, 20, 2), "status": ["ok", "In stock"]},
                {"sku": "SKU-1190", "name": "Work Gloves L", "units": "3,880", "trend": series_from(5, 8, 40, 16, 1), "status": ["low", "Low"]},
                {"sku": "SKU-7733", "name": "LED Shop Light", "units": "3,240", "trend": series_from(8, 8, 40, 24, -1), "status": ["ok", "In stock"]},
                {"sku": "SKU-2056", "name": "Safety Goggles", "units": "2,910", "trend": series_from(11, 8, 40, 12, 0), "status": ["ok", "In stock"]},
                {"sku": "SKU-9402", "name": "Tarp 12x16", "units": "2,440", "trend": series_from(14, 8, 40, 30, -2), "status": ["out", "Backorder"]},
                {"sku": "SKU-3318", "name": "Ratchet Set 40pc", "units": "2,180", "trend": series_from(17, 8, 40, 18, 1), "status": ["ok", "In stock"]}]}},
    "latelanes": lambda: {
        "type": "table", "span": 2, "title": "Lanes at risk", "subtitle": "Predicted late · next 48h",
        "data": {
            "cols": [
                {"k": "lane", "label": "Lane"},
                {"k": "carrier", "label": "Carrier"},
                {"k": "eta", "label": "ETA slip", "align": "right", "mono": True},
                {"k": "status", "label": "Risk", "type": "pill"}],
            "rows": [
                {"lane": "DAL → PHX", "carrier": "Regional", "eta": "+6h", "status": ["out", "High"]},
                {"lane": "ATL → MIA", "carrier": "National", "eta": "+3h", "status": ["low", "Med"]},
                {"lane": "CHI → DEN", "carrier": "LTL freight", "eta": "+9h", "status": ["out", "High"]},
                {"lane": "SEA → SLC", "carrier": "Parcel", "eta": "+1h", "status": ["ok", "Low"]},
                {"lane": "NWK → BOS", "carrier": "Regional", "eta": "+2h", "status": ["low", "Med"]}]}},
    "blank_kpi": lambda: {
        "type": "kpi", "span": 1, "title": "New KPI", "icon": "kpi",
        "data": {"value": "—", "unit": "", "delta": 0, "deltaLabel": "",
                 "spark": [0, 0, 0, 0, 0, 0, 0, 0], "good": "up", "foot": "Connect a metric"}},
    # Added from the library as "Report": Beacon opens the report picker on it straight
    # away. Full width, because a report is a table.
    "blank_report": lambda: {
        "type": "table", "span": 4, "title": "New report", "icon": "table",
        "data": {"cols": [], "rows": []}},
    # Added from the library as "AI question": Beacon opens the question dialog on it
    # straight away, and the planning run fills the binding's plan.
    "blank_insight": lambda: {
        "type": "insight", "span": 2, "title": "New question", "icon": "sparkles",
        "data": {}},
}

BLANK_DATA: dict[str, dict] = {
    "kpi":   CARD_BUILDERS["blank_kpi"]()["data"],
    "line":  {"labels": [], "series": []},
    "bar":   {"labels": [], "values": []},
    "donut": {"segments": []},
    # A table card is bindable to a stored query (query_binding), so switching a card
    # to this type must land on a valid empty shape rather than raising a KeyError.
    "table": {"cols": [], "rows": []},
    "bullet": {"rows": [], "unit": ""},
    "heatmap": {"rows": [], "cols": [], "values": [], "unit": ""},
    "stacked_bar": {"labels": [], "series": [], "unit": ""},
    "waterfall": {"steps": [], "unit": ""},
    # An insight card's data is its latest InsightResult; {} until the first answer.
    "insight": {},
}

FORM_TEMPLATES = {
    "supplier": {
        "type": "form", "span": 2, "title": "New supplier record", "subtitle": "Auto-generated form",
        "data": {"submitLabel": "Create supplier", "fields": [
            {"k": "name", "label": "Supplier name", "type": "text", "placeholder": "e.g. Northwind Components", "req": True},
            {"k": "category", "label": "Category", "type": "select", "options": ["Raw materials", "Packaging", "Components", "Logistics", "Services"]},
            {"k": "lead", "label": "Lead time (days)", "type": "number", "placeholder": "14"},
            {"k": "terms", "label": "Payment terms", "type": "select", "options": ["Net 15", "Net 30", "Net 45", "Net 60"]},
            {"k": "contact", "label": "Primary contact", "type": "text", "placeholder": "name@supplier.com"},
            {"k": "notes", "label": "Notes", "type": "textarea", "placeholder": "Optional context…"}]}},
    "maintenance": {
        "type": "form", "span": 2, "title": "Log maintenance request", "subtitle": "Auto-generated form",
        "data": {"submitLabel": "Submit request", "fields": [
            {"k": "asset", "label": "Asset / equipment", "type": "select", "options": ["Forklift #4", "Conveyor B", "Dock leveler 3", "Wrapper #2", "HVAC — Zone 1"], "req": True},
            {"k": "issue", "label": "Issue summary", "type": "text", "placeholder": "Describe the problem", "req": True},
            {"k": "priority", "label": "Priority", "type": "segment", "options": ["Low", "Medium", "High", "Critical"]},
            {"k": "due", "label": "Needed by", "type": "date"},
            {"k": "notes", "label": "Details", "type": "textarea", "placeholder": "Optional details…"}]}},
    "inventory": {
        "type": "form", "span": 2, "title": "Inventory adjustment", "subtitle": "Auto-generated form",
        "data": {"submitLabel": "Post adjustment", "fields": [
            {"k": "sku", "label": "SKU", "type": "text", "placeholder": "SKU-0000", "req": True},
            {"k": "location", "label": "Location", "type": "select", "options": ["DC-West", "DC-Central", "DC-South", "DC-NE"]},
            {"k": "type", "label": "Adjustment", "type": "segment", "options": ["Count", "Damage", "Return", "Transfer"]},
            {"k": "qty", "label": "Quantity", "type": "number", "placeholder": "0", "req": True},
            {"k": "reason", "label": "Reason", "type": "textarea", "placeholder": "Why is this adjustment needed?"}]}},
}

# Sample cards for the chart types of 2026-10-16: what each looks like before it is
# connected to a metric or a query. The "Chart examples" board (POST /boards/examples)
# has the same types bound to live metrics.
_HOURS = [f"{h:02d}:00" for h in range(6, 22)]
_DAYS = ["Mon 12", "Tue 13", "Wed 14", "Thu 15", "Fri 16", "Sat 17", "Sun 18"]


def _heat_values() -> list[list[int | None]]:
    rows = []
    for hi, _ in enumerate(_HOURS):
        vals = series_from(31 + hi, len(_DAYS), 40 + 30 * math.sin(hi / 3), 30, 0)
        rows.append([None if (di >= 5 and hi > 10) else v for di, v in enumerate(vals)])
    return rows


CARD_BUILDERS.update({
    "ex_bullet": lambda: {
        "type": "bullet", "title": "Picks vs budget by section", "subtitle": "Sample · this week", "icon": "feed",
        "span": 2, "data": {"unit": "shippers", "rows": [
            {"label": "01", "value": 11800, "target": 12500, "bands": [9000, 11500]},
            {"label": "03", "value": 9400, "target": 9000, "bands": [6500, 8500]},
            {"label": "05", "value": 12300, "target": 14000, "bands": [10000, 13000], "rag": "amber"},
            {"label": "07", "value": 10600, "target": 10000, "bands": [7500, 9500]},
            {"label": "13", "value": 6100, "target": 9500, "bands": [7000, 9000], "rag": "red"}]}},
    # The KPI value card (progress against a plan, spec 2026-10-18): 84% amber.
    "ex_kpi_value": lambda: {
        "type": "kpi", "title": "Picks released vs plan", "subtitle": "Sample · today", "icon": "kpi",
        "span": 1, "data": {"variant": "value", "show": "percent", "value": "1,260", "raw": 1260,
                            "unit": "shippers", "target": 1500, "targetLabel": "Planned picks",
                            "rag": "amber", "delta": 0, "deltaLabel": "", "spark": [], "good": "up",
                            "foot": "Picks released", "asOf": "15:42"}},
    "ex_hbar": lambda: {
        "type": "bar", "title": "Receipts by supplier", "subtitle": "Sample · 30 days", "icon": "bar", "span": 2,
        "data": {"horizontal": True, "sort": "desc", "target": 900,
                 "labels": ["Unilever SA", "Tiger Brands", "Clover Industries", "Pioneer Foods", "Nestlé", "Distell"],
                 "values": [1420, 980, 760, 1180, 640, 410]}},
    "ex_heatmap": lambda: {
        "type": "heatmap", "title": "Picks by hour", "subtitle": "Sample · last 7 days", "icon": "grid", "span": 2,
        "data": {"rows": _HOURS, "cols": _DAYS, "values": _heat_values(), "unit": "picks"}},
    "ex_stacked": lambda: {
        "type": "stacked_bar", "title": "Picks by section", "subtitle": "Sample · 7 days", "icon": "layers", "span": 2,
        "data": {"labels": _DAYS, "unit": "shippers", "series": [
            {"name": "05", "values": series_from(41, 7, 1200, 300, 0)},
            {"name": "01", "values": series_from(43, 7, 1000, 250, 0)},
            {"name": "07", "values": series_from(47, 7, 900, 250, 0)},
            {"name": "13", "values": series_from(53, 7, 700, 200, 0)},
            {"name": "03", "values": series_from(59, 7, 500, 200, 0)},
            {"name": "Other", "values": series_from(61, 7, 600, 150, 0), "other": True}]}},
    "ex_waterfall": lambda: {
        "type": "waterfall", "title": "Order cycle time", "subtitle": "Sample · hours, order to dispatch",
        "icon": "bar", "span": 2, "data": {"unit": "h", "steps": [
            {"name": "Order to release", "value": 3.5, "kind": "delta"},
            {"name": "Release to pick", "value": 6.0, "kind": "delta"},
            {"name": "Picking", "value": 4.25, "kind": "delta"},
            {"name": "Pack and check", "value": 1.5, "kind": "delta"},
            {"name": "Staging", "value": 2.75, "kind": "delta"},
            {"name": "Order to dispatch", "value": 18.0, "kind": "total"}]}},
    "ex_exceptions": lambda: {
        "type": "table", "title": "Late shipments", "subtitle": "Sample · breached only", "icon": "table", "span": 4,
        "data": {"only": "breached", "hiddenCount": 188,
                 "cols": [{"k": "shipment", "label": "Shipment", "mono": True}, {"k": "customer", "label": "Customer"},
                          {"k": "due", "label": "Due", "mono": True}, {"k": "late", "label": "Late by", "align": "right", "mono": True},
                          {"k": "status", "label": "Status", "type": "rag"}],
                 "rows": [{"shipment": "SH-204118", "customer": "Store 0412", "due": "16 Oct 14:00", "late": "6h 20m", "status": "red"},
                          {"shipment": "SH-204131", "customer": "Store 0388", "due": "16 Oct 16:00", "late": "4h 05m", "status": "red"},
                          {"shipment": "SH-204150", "customer": "Store 0219", "due": "16 Oct 18:00", "late": "1h 40m", "status": "amber"}]}},
})

LIBRARY = [
    {"group": "Summary stats", "items": [
        {"key": "blank_kpi", "label": "Blank card", "icon": "kpi", "desc": "Any chart · connect a metric"},
        {"key": "otd", "label": "On-time delivery", "icon": "truck", "desc": "KPI · delivery performance"},
        {"key": "fillrate", "label": "Order fill rate", "icon": "box", "desc": "KPI · fulfillment"},
        {"key": "revenue", "label": "Revenue (MTD)", "icon": "kpi", "desc": "KPI · sales"},
        {"key": "backorders", "label": "Open backorders", "icon": "alert", "desc": "KPI · exceptions"},
        {"key": "cycletime", "label": "Avg cycle time", "icon": "clock", "desc": "KPI · throughput"}]},
    {"group": "Charts", "items": [
        {"key": "revtrend", "label": "Revenue trend", "icon": "line", "desc": "Line · 12 months"},
        {"key": "throughput", "label": "Warehouse throughput", "icon": "line", "desc": "Area · 30 days"},
        {"key": "invregion", "label": "Inventory by region", "icon": "bar", "desc": "Bar · on-hand"},
        {"key": "fulfilchan", "label": "Fulfillment by channel", "icon": "bar", "desc": "Bar · orders"},
        {"key": "ex_kpi_value", "label": "Progress against plan", "icon": "kpi", "desc": "KPI · % of the plan so far"},
        {"key": "ex_bullet", "label": "Actual vs target", "icon": "feed", "desc": "Bullet · rows on one scale"},
        {"key": "ex_hbar", "label": "Compare categories", "icon": "bar", "desc": "Bar · across, sorted"},
        {"key": "ex_heatmap", "label": "Hour of day × day", "icon": "grid", "desc": "Heatmap · when work happens"},
        {"key": "ex_stacked", "label": "Composition", "icon": "layers", "desc": "Stacked bar · 5 parts + Other"},
        {"key": "ex_waterfall", "label": "Cycle time", "icon": "bar", "desc": "Waterfall · query cards"},
        ]},
    {"group": "AI", "items": [
        {"key": "blank_insight", "label": "AI question", "icon": "sparkles",
         "desc": "Ask a question · answered from the data on a schedule"}]},
    {"group": "Query results", "items": [
        {"key": "blank_report", "label": "Report", "icon": "table", "desc": "Table · pick a stored report"},
        {"key": "topskus", "label": "Top SKUs by velocity", "icon": "table", "desc": "Table · 7 days"},
        {"key": "latelanes", "label": "Lanes at risk", "icon": "table", "desc": "Table · predictive"},
        {"key": "ex_exceptions", "label": "Exceptions", "icon": "alert", "desc": "Table · breached rows only"}]},
    {"group": "Data entry", "items": [
        {"key": "form-supplier", "label": "New supplier", "icon": "form", "desc": "Form · create record"},
        {"key": "form-maintenance", "label": "Maintenance request", "icon": "form", "desc": "Form · log issue"},
        {"key": "form-inventory", "label": "Inventory adjustment", "icon": "form", "desc": "Form · post change"}]},
]

ALERTS = [
    {"id": "al-1", "sev": "high", "icon": "alert", "title": "Stockout risk — SKU-9402 (Tarp 12x16)",
     "meta": "Inventory · DC-South", "time": "8m ago", "unread": True,
     "detail": {"summary": "Projected to stock out in 1.4 days at current velocity. 3 open orders (1,240 units) will miss SLA.",
                "stats": [["Days of cover", "1.4 d"], ["Open demand", "1,240 u"], ["On hand", "420 u"], ["Next inbound", "4 days"]],
                "series": series_from(9, 14, 900, 200, -55), "seriesLabel": "On-hand units · 14-day projection",
                "actions": ["Expedite PO #44120", "Reallocate from DC-Central", "Notify planner"]}},
    {"id": "al-2", "sev": "high", "icon": "truck", "title": "Lane delay — CHI → DEN running +9h",
     "meta": "Transportation · LTL freight", "time": "22m ago", "unread": True,
     "detail": {"summary": "Carrier reported weather delay. 6 shipments affected, 2 are priority. Predicted SLA breach on 4 orders.",
                "stats": [["Shipments", "6"], ["Priority", "2"], ["ETA slip", "+9h"], ["SLA risk", "High"]],
                "series": series_from(15, 12, 40, 30, 3), "seriesLabel": "Cumulative delay (hrs)",
                "actions": ["Re-route via National", "Notify customers", "Escalate to carrier"]}},
    {"id": "al-3", "sev": "med", "icon": "kpi", "title": "Fill rate dipped below 98% target",
     "meta": "Performance · West region", "time": "1h ago", "unread": True,
     "detail": {"summary": "Order fill rate fell to 97.6% (target 98.0%) driven by short-picks in DC-West aisle 12.",
                "stats": [["Current", "97.6%"], ["Target", "98.0%"], ["Gap", "-0.4pp"], ["Root cause", "Short-pick"]],
                "series": series_from(19, 14, 98, 3, -0.1), "seriesLabel": "Fill rate % · 14 days",
                "actions": ["View short-pick report", "Assign cycle count", "Acknowledge"]}},
    {"id": "al-4", "sev": "low", "icon": "box", "title": "Cycle count variance flagged — Aisle 12",
     "meta": "Inventory · DC-West", "time": "3h ago", "unread": False,
     "detail": {"summary": "Counted vs system variance of 2.1% in aisle 12. Above 1.5% review threshold.",
                "stats": [["Variance", "2.1%"], ["Threshold", "1.5%"], ["SKUs", "18"], ["Value", "$8.4K"]],
                "series": series_from(23, 14, 15, 10, 0), "seriesLabel": "Daily variance flags",
                "actions": ["Open count task", "Assign auditor", "Dismiss"]}},
    {"id": "al-5", "sev": "low", "icon": "info", "title": "Weekly ops digest is ready",
     "meta": "Reports · Scheduled", "time": "5h ago", "unread": False,
     "detail": {"summary": "Your Monday operations digest compiled 8 metrics across 3 boards. 2 metrics need attention.",
                "stats": [["Metrics", "8"], ["On track", "6"], ["At risk", "2"], ["Period", "Last week"]],
                "series": series_from(27, 12, 50, 20, 1), "seriesLabel": "Composite ops score",
                "actions": ["Open digest", "Pin to board", "Schedule settings"]}},
]

INITIAL_BOARD_SPECS = [
    {"name": "Daily operations", "icon": "home", "keys": ["otd", "fillrate", "backorders", "revtrend", "topskus", "invregion"]},
    {"name": "Fulfillment", "icon": "truck", "keys": ["cycletime", "fillrate", "throughput", "latelanes", "fulfilchan"]},
    {"name": "Sales & revenue", "icon": "kpi", "keys": ["revenue", "revtrend", "fulfilchan"]},
]


def instantiate(key: str) -> dict:
    """Return a card spec (no id/position) for a library key. Raises KeyError if unknown."""
    if key.startswith("form-"):
        tpl = FORM_TEMPLATES[key[5:]]            # KeyError on unknown form
        spec = copy.deepcopy(tpl)
        return {"key": key, **spec}
    spec = CARD_BUILDERS[key]()                  # KeyError on unknown card
    return {"key": key, **spec}
