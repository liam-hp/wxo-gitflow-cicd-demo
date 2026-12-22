"""Stage checklist data and tool for the ADLC advisor.

The checklist text mirrors the exit gates in the knowledge base documents.
Keeping it in code makes the answers exact and repeatable.
"""

from ibm_watsonx_orchestrate.agent_builder.tools import tool

STAGES = {
    1: {
        "name": "Discover",
        "items": [
            ("1a", "Problem formulated"),
            ("1b-d", "Current process mapped"),
            ("1e", "Quantified baseline logged"),
            ("1f", "Success KPIs defined"),
            ("1g-h", "Budget and scale sized"),
            ("1i", "Stakeholders aligned"),
        ],
    },
    2: {
        "name": "Scope",
        "items": [
            ("2a", "One use case at a time"),
            ("2b-c", "Permitted information and actions"),
            ("2d", "Systems and owners identified"),
            ("2e", "Accuracy and latency defined"),
            ("2f", "UX tone and language locked"),
            ("2g", "Prohibitions documented"),
            ("2h", "HITL and risk triggers set"),
            ("2i", "Target channels specified"),
        ],
    },
    3: {
        "name": "Evals",
        "items": [
            ("3a", "Real examples curated"),
            ("3b", "Core happy paths covered"),
            ("3c", "Edge cases defined"),
            ("3d", "Red-teaming suites set"),
            ("3e", "Multi-turn simulator ready"),
            ("3f", "Runs and Traces APIs integrated"),
            ("3g", "Pass/fail thresholds locked"),
        ],
    },
    4: {
        "name": "Architecture",
        "items": [
            ("4a", "Auth and identity defined"),
            ("4b", "Vector knowledge ready"),
            ("4d", "Deterministic vs LLM split"),
            ("4i", "Collaborator agents set"),
            ("4j", "Controls established"),
        ],
    },
    5: {
        "name": "Security",
        "items": [
            ("5a", "Zero secrets in Git"),
            ("5a", "CVE scanning passed"),
            ("5a", "Red-teaming passed"),
            ("5b", "Runtime controls bound"),
            ("5e", "Governance review logged"),
        ],
    },
    6: {
        "name": "CI/CD",
        "items": [
            ("6a-b", "Environments and backends mapped"),
            ("6c", "Models per environment recorded"),
            ("6d", "Versioning scheme agreed"),
            ("6e", "Metric gates defined"),
            ("6e", "Smoke-test step defined"),
        ],
    },
    7: {
        "name": "Deploy",
        "items": [
            ("7", "Two versions coexist in prod"),
            ("7", "Rollback path tested"),
            ("7", "Switchover thresholds defined"),
        ],
    },
    8: {
        "name": "Observe",
        "items": [
            ("8a", "Regression schedule and alerts defined"),
            ("8b", "Control-plane views reviewed"),
            ("8c", "Trace export and failure mining defined"),
            ("8d", "Business impact tracked against Stage 01"),
        ],
    },
}


def lookup_stage(stage: int) -> dict:
    """Return the checklist for one stage, or an error dict. Plain function so tests need no ADK."""
    if isinstance(stage, bool) or not isinstance(stage, int) or stage not in STAGES:
        return {"error": "stage must be a whole number from 1 to 8"}
    data = STAGES[stage]
    return {
        "stage": stage,
        "name": data["name"],
        "checklist": [{"id": i, "item": t} for i, t in data["items"]],
    }


@tool(
    name="get_stage_checklist",
    description=(
        "Return the exit checklist for one ADLC stage (1 to 8). "
        "Use it when the user asks what a stage requires or wants its checklist."
    ),
)
def get_stage_checklist(stage: int) -> dict:
    """Get the exit checklist for an ADLC stage.

    Args:
        stage (int): Stage number from 1 (Discover) to 8 (Observe).

    Returns:
        dict: Stage number, name and checklist items, or an error message.
    """
    return lookup_stage(stage)
