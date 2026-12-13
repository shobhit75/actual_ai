"""Logistics domain logic: shipment hub reassignment with exactly-once reroute and compensation."""
from __future__ import annotations

from engine.tools import ToolError

TENANTS = ["acme", "globex"]
SEED = {"SHP-5001": {"status": "in_transit", "hub": "Indore"}, "SHP-5002": {"status": "delivered", "hub": "Mumbai"}}


def setup(store) -> None:
    store.entity_seed(TENANTS, "shipment", SEED)


def track_shipment(ctx, args: dict) -> dict:
    s = ctx.store.entity_get(ctx.tenant_id, "shipment", args["shipment_id"])
    if not s:
        raise ToolError("not_found", "shipment not found")
    return {"shipment_id": args["shipment_id"], "status": s["status"], "hub": s["hub"]}


def reroute_shipment(ctx, args: dict) -> dict:
    with ctx.store.tx():
        s = ctx.store.entity_get(ctx.tenant_id, "shipment", args["shipment_id"])
        if not s:
            raise ToolError("not_found", "shipment not found")
        if s["status"] != "in_transit":
            raise ToolError("not_reroutable", "only in-transit shipments can be rerouted")
        prev, s["hub"] = s["hub"], args["new_hub"]
        ctx.store.entity_put(ctx.tenant_id, "shipment", args["shipment_id"], s)
        aid = ctx.store.record_action(ctx.tenant_id, "reroute_shipment", args, {"previous_hub": prev}, ctx.user_id, action_id="act-RR-" + ctx.idempotency_key)
        return {"shipment_id": args["shipment_id"], "hub": args["new_hub"], "action_id": aid}


def restore_hub(ctx, args: dict, result: dict) -> dict:
    with ctx.store.tx():
        act = [a for a in ctx.store.list_actions(ctx.tenant_id, "reroute_shipment") if a["id"] == result["action_id"]]
        s = ctx.store.entity_get(ctx.tenant_id, "shipment", args["shipment_id"])
        if act and s and ctx.store.cancel_action(ctx.tenant_id, result["action_id"]):
            s["hub"] = act[0]["result"]["previous_hub"]
            ctx.store.entity_put(ctx.tenant_id, "shipment", args["shipment_id"], s)
            return {"restored_hub": s["hub"]}
        return {"restored_hub": None}


TOOLS = {"track_shipment": track_shipment, "reroute_shipment": reroute_shipment}
COMPENSATORS = {"reroute_shipment": restore_hub}


def ai_logic(question: str, evidence: list[dict]) -> dict:
    loads = [e["attrs"] for e in evidence if e.get("attrs", {}).get("metric") == "maximum payload"]
    verified = []
    if loads:
        lo = min(loads, key=lambda a: a["n"])
        verified.append(f"Most restrictive payload limit among matches: lane {lo['subject']} at {lo['n']} kg")
    return {"verified": verified}
