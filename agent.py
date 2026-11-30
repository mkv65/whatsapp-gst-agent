"""LangGraph flow: check invoice -> ask user for gaps (pause) -> parse reply -> re-check -> save.

The graph pauses with interrupt() while waiting for the WhatsApp reply. State is
checkpointed in SQLite (thread_id = sender), so it survives restarts and the
user can answer minutes or hours later.
Requires: pip install "langgraph>=0.4" langgraph-checkpoint-sqlite
"""
import sqlite3
from typing import TypedDict

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

REQUIRED = {
    "supplier": "Supplier name",
    "gstin": "Supplier GSTIN",
    "invoice_no": "Invoice number",
    "invoice_date": "Invoice date",
    "taxable_value": "Taxable value",
    "gst_rate_percent": "GST rate %",
}
MAX_ROUNDS = 3  # stop nagging after 3 questions and save what we have


class State(TypedDict):
    sender: str
    inv: dict
    issues: list
    rounds: int
    result: str


def build_graph(validate_fn, parse_fn, save_fn):
    """validate_fn(gstin)->bool, parse_fn(inv, issues, text)->dict, save_fn(sender, inv)->str"""

    def check(s: State):
        inv, issues = s["inv"], []
        for key, label in REQUIRED.items():
            if inv.get(key) in (None, ""):
                issues.append(f"{label} is missing")
        if inv.get("gstin") and not validate_fn(inv["gstin"]):
            issues.append(f"GSTIN {inv['gstin']} looks invalid, please re-check it")
        return {"issues": issues}

    def route(s: State):
        return "save" if not s["issues"] or s["rounds"] >= MAX_ROUNDS else "ask"

    def ask(s: State):
        question = ("I need a few details:\n- " + "\n- ".join(s["issues"]) +
                    "\n\nReply in one message, or send *skip* to save as-is.")
        answer = interrupt({"question": question})  # pauses here until resumed
        if answer.strip().lower() == "skip":
            return {"rounds": MAX_ROUNDS}
        updates = parse_fn(s["inv"], s["issues"], answer)
        merged = {**s["inv"], **{k: v for k, v in updates.items() if v is not None}}
        return {"inv": merged, "rounds": s["rounds"] + 1}

    def save(s: State):
        return {"result": save_fn(s["sender"], s["inv"])}

    g = StateGraph(State)
    g.add_node("check", check)
    g.add_node("ask", ask)
    g.add_node("save", save)
    g.add_edge(START, "check")
    g.add_conditional_edges("check", route, {"ask": "ask", "save": "save"})
    g.add_edge("ask", "check")
    g.add_edge("save", END)

    saver = SqliteSaver(sqlite3.connect("checkpoints.db", check_same_thread=False))
    return g.compile(checkpointer=saver)
