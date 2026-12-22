"""HITL risk classifier tool for the ADLC advisor.

Rule-based on purpose: the same input must always give the same answer.
The three categories mirror the illustrative risk template in ADLC stage 2 (item 2h).
"""

import re

from ibm_watsonx_orchestrate.agent_builder.tools import tool

# Checked in order, highest risk first, so a mixed description gets the stricter result.
RULES = [
    {
        "category": "Financial / Destructive",
        "keywords": [
            "pay", "payment", "payout", "refund", "transfer", "approve",
            "delete", "remove", "terminate", "cancel", "purge", "drop",
            "wire", "charge", "deploy to production",
        ],
        "execution_mode": "Mandatory HITL",
        "risk_level": "High / Critical",
        "control": "Supervisor approval queue before execution",
    },
    {
        "category": "Status Update",
        "keywords": [
            "update", "comment", "create", "write", "edit", "change",
            "set", "assign", "send", "post", "submit", "log a",
        ],
        "execution_mode": "Autonomous + Log",
        "risk_level": "Medium",
        "control": "Audit log, caller identity bound",
    },
    {
        "category": "Read-Only Query",
        "keywords": [
            "read", "look up", "lookup", "search", "list", "get", "view",
            "fetch", "show", "find", "check", "explain",
        ],
        "execution_mode": "Autonomous",
        "risk_level": "Low",
        "control": "Groundedness check, token budget",
    },
]

UNKNOWN = {
    "category": "Unclassified",
    "execution_mode": "Mandatory HITL",
    "risk_level": "Unknown",
    "control": "Treat as high risk until a person classifies it",
}


def _matches(keywords, text):
    """True if a keyword starts a word in text ("set" matches "set" and "settings", not "reset")."""
    return any(re.search(r"\b" + re.escape(k), text) for k in keywords)


def classify_action(action: str) -> dict:
    """Classify an action description. Plain function so tests need no ADK."""
    if not isinstance(action, str) or not action.strip():
        return {"error": "action must be a non-empty description"}
    text = action.lower()
    for rule in RULES:
        if _matches(rule["keywords"], text):
            return {
                "action": action,
                "category": rule["category"],
                "execution_mode": rule["execution_mode"],
                "risk_level": rule["risk_level"],
                "control": rule["control"],
                "note": "Advice only. A person must confirm the final classification.",
            }
    return {
        "action": action,
        "category": UNKNOWN["category"],
        "execution_mode": UNKNOWN["execution_mode"],
        "risk_level": UNKNOWN["risk_level"],
        "control": UNKNOWN["control"],
        "note": "No rule matched. Defaulting to the safest option.",
    }


@tool(
    name="classify_hitl_risk",
    description=(
        "Classify an action by risk and say whether it needs human-in-the-loop approval. "
        "Use it when the user describes an action an agent would take and asks if it needs approval."
    ),
)
def classify_hitl_risk(action: str) -> dict:
    """Classify an action for human-in-the-loop risk.

    Args:
        action (str): Plain description of the action, for example "approve a payout".

    Returns:
        dict: Category, execution mode, risk level and control, or an error message.
    """
    return classify_action(action)
