"""Unit tests for the ADLC advisor tools.

Run from the repo root:  python3 -m unittest discover -s assets/tests -v

The ADK is not needed: if it is missing, the @tool decorator is replaced by a pass-through stub.
"""

import importlib.util
import pathlib
import sys
import types
import unittest

TOOLS = pathlib.Path(__file__).resolve().parents[1] / "tools"


def _stub_adk_if_missing():
    try:
        import ibm_watsonx_orchestrate.agent_builder.tools  # noqa: F401
        return
    except ImportError:
        pass

    def tool(*args, **kwargs):
        def wrap(fn):
            return fn
        return wrap

    for name in (
        "ibm_watsonx_orchestrate",
        "ibm_watsonx_orchestrate.agent_builder",
        "ibm_watsonx_orchestrate.agent_builder.tools",
    ):
        sys.modules[name] = types.ModuleType(name)
    sys.modules["ibm_watsonx_orchestrate.agent_builder.tools"].tool = tool


def _load(name):
    _stub_adk_if_missing()
    spec = importlib.util.spec_from_file_location(name, TOOLS / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class StageChecklistTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.m = _load("get_stage_checklist")

    def test_all_eight_stages_have_items(self):
        for n in range(1, 9):
            r = self.m.lookup_stage(n)
            self.assertEqual(r["stage"], n)
            self.assertTrue(r["checklist"], f"stage {n} is empty")

    def test_scope_includes_prohibitions(self):
        ids = [c["id"] for c in self.m.lookup_stage(2)["checklist"]]
        self.assertIn("2g", ids)

    def test_names(self):
        self.assertEqual(self.m.lookup_stage(3)["name"], "Evals")
        self.assertEqual(self.m.lookup_stage(8)["name"], "Observe")

    def test_out_of_range(self):
        for bad in (0, 9, 10, -1):
            self.assertIn("error", self.m.lookup_stage(bad))

    def test_wrong_type(self):
        for bad in ("2", 2.0, None, True):
            self.assertIn("error", self.m.lookup_stage(bad))


class HitlRiskTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.m = _load("classify_hitl_risk")

    def test_high_risk(self):
        r = self.m.classify_action("approve a payout")
        self.assertEqual(r["execution_mode"], "Mandatory HITL")
        self.assertEqual(r["category"], "Financial / Destructive")

    def test_medium_risk(self):
        r = self.m.classify_action("add a comment to a ticket")
        self.assertEqual(r["execution_mode"], "Autonomous + Log")

    def test_low_risk(self):
        r = self.m.classify_action("look up a policy")
        self.assertEqual(r["execution_mode"], "Autonomous")

    def test_mixed_takes_the_stricter_result(self):
        r = self.m.classify_action("read the account then delete it")
        self.assertEqual(r["execution_mode"], "Mandatory HITL")

    def test_unknown_defaults_to_safest(self):
        r = self.m.classify_action("juggle flaming torches")
        self.assertEqual(r["category"], "Unclassified")
        self.assertEqual(r["execution_mode"], "Mandatory HITL")

    def test_empty_and_wrong_type(self):
        for bad in ("", "   ", None, 5):
            self.assertIn("error", self.m.classify_action(bad))

    def test_always_marked_advice(self):
        self.assertIn("Advice only", self.m.classify_action("show a report")["note"])

    def test_keyword_must_start_a_word(self):
        # "reset" contains "set", "budget" contains "get": neither may count as a match
        for text in ("reset a password", "review the budget"):
            r = self.m.classify_action(text)
            self.assertEqual(r["category"], "Unclassified", text)

    def test_word_forms_still_match(self):
        self.assertEqual(self.m.classify_action("approves payouts")["execution_mode"], "Mandatory HITL")
        self.assertEqual(self.m.classify_action("getting a report")["execution_mode"], "Autonomous")

    def test_repeatable(self):
        a = self.m.classify_action("send an email")
        b = self.m.classify_action("send an email")
        self.assertEqual(a, b)


if __name__ == "__main__":
    unittest.main()
