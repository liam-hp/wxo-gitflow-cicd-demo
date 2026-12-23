"""Tests for the versioning and snapshot-deploy logic in .github/scripts/deploy.py.

Run from the repository root:  python -m unittest discover -s assets/tests -q
Needs pyyaml (deploy.py imports it). No tenant is contacted: the platform client is a fake.
"""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / ".github" / "scripts"))
import deploy  # noqa: E402


def title(text):
    return deploy.parse_title(text)


class Fail(Exception):
    pass


def raise_on_die(msg):
    raise Fail(msg)


class FakeClient:
    """Stands in for the ADK AgentClient: one agent per name, with its snapshots."""
    v2_base_endpoint = "/v2/agents"
    base_endpoint = "/agents"

    def __init__(self, agents=None):
        self.agents = agents or {}   # name -> {"id": ..., "snapshots": [{"semantic_version", "deployment_statuses"}]}
        self.posts = []

    def get_draft_by_name(self, name):
        return [{"id": self.agents[name]["id"]}] if name in self.agents else []

    def _agent(self, agent_id):
        return next(a for a in self.agents.values() if a["id"] == agent_id)

    def _get(self, path):
        agent_id = path.split("/")[-2]
        return {"agent_version_limit": 10, "agent_versions": self._agent(agent_id)["snapshots"]}

    def get_environments_for_agent(self, agent_id):
        return [{"name": "draft", "id": "e-draft"}, {"name": "live", "id": "e-live"}]

    def _post(self, path, data=None):
        self.posts.append((path, data))
        agent_id, version = path.split("/")[-4], path.split("/")[-2]
        for s in self._agent(agent_id)["snapshots"]:
            if s["semantic_version"] == version:
                s["deployment_statuses"] = {data["environment_id"]: "success"}


def snaps(*versions):
    return [{"semantic_version": v, "deployment_statuses": {}} for v in versions]


@mock.patch.object(deploy, "die", raise_on_die)
class TitleTests(unittest.TestCase):
    def test_valid_titles(self):
        p = title("(feat)[2.8.0:withskills] Add a skill")
        self.assertEqual((p["version"], p["label"], p["type"]), ("2.8.0", "withskills", "feat"))
        self.assertIsNone(title("(fix)[1.0.1] Patch")["label"])

    def test_bad_titles(self):
        for bad in ("[BUMP:x] old", "(feat)[1.0] short", "(feat)[01.0.0] zero", "(oops)[1.0.0] type",
                    "(feat)[1.0.0:Bad] caps", "(feat)[1.0.0]", "", None):
            with self.assertRaises(Fail, msg=bad):
                title(bad)

    def test_label_rules(self):
        with self.assertRaises(Fail):
            deploy.check_title("dev", title("(feat)[1.0.0] no label"))
        with self.assertRaises(Fail):
            deploy.check_title("test", title("(feat)[1.0.0:foo] label"))
        deploy.check_title("prod", title("(feat)[1.0.0:reimport] retry"))
        deploy.check_title("dev", title("(feat)[1.0.0:x] ok"))


@mock.patch.object(deploy, "die", raise_on_die)
class PlanTests(unittest.TestCase):
    def test_dev_is_a_draft_with_a_versioned_name(self):
        p = deploy.plan_agent("dev", "adlc_advisor", None, title("(feat)[2.8.0:withskills] x"))
        self.assertEqual(p["name"], "adlc_advisor_v2_8_0_withskills")
        self.assertFalse(p["snapshot"])

    def test_test_and_prod_snapshot_under_the_clean_name(self):
        for env in ("test", "prod"):
            p = deploy.plan_agent(env, "adlc_advisor", "1.0.0", title("(feat)[1.1.0] x"))
            self.assertEqual((p["name"], p["version"], p["snapshot"], p["reimport"]),
                             ("adlc_advisor", "1.1.0", True, False))

    def test_first_version_needs_no_previous(self):
        self.assertTrue(deploy.plan_agent("test", "a", None, title("(feat)[0.1.0] x"))["snapshot"])

    def test_version_must_be_higher(self):
        for same_or_lower in ("1.0.0", "0.9.9"):
            with self.assertRaises(Fail):
                deploy.plan_agent("test", "a", "1.0.0", title(f"(feat)[{same_or_lower}] x"))

    def test_reimport_needs_the_same_version(self):
        p = deploy.plan_agent("prod", "a", "1.0.0", title("(fix)[1.0.0:reimport] retry"))
        self.assertTrue(p["reimport"])
        with self.assertRaises(Fail):
            deploy.plan_agent("prod", "a", "1.0.0", title("(fix)[1.0.1:reimport] retry"))
        with self.assertRaises(Fail):
            deploy.plan_agent("prod", "a", None, title("(fix)[1.0.0:reimport] retry"))

    def test_dry_run_cannot_read_the_platform_so_reimport_passes(self):
        p = deploy.plan_agent("prod", "a", None, title("(fix)[1.0.0:reimport] x"), tenant_known=False)
        self.assertTrue(p["reimport"])


@mock.patch.object(deploy, "die", raise_on_die)
class PlatformReadTests(unittest.TestCase):
    def test_latest_semver_compares_numbers_not_text(self):
        self.assertEqual(deploy.latest_semver(snaps("0.0.3", "0.0.2", "0.0.10")), "0.0.10")
        self.assertIsNone(deploy.latest_semver([]))

    def test_latest_semver_ignores_snapshots_without_a_semver(self):
        self.assertEqual(deploy.latest_semver([{"semantic_version": None}, *snaps("1.2.0")]), "1.2.0")

    def test_unexpected_response_fails_instead_of_passing_the_guard(self):
        client = FakeClient({"a": {"id": "1", "snapshots": []}})
        client._get = lambda path: {"versions": []}  # the key the ADK's own list_versions wrongly expects
        with self.assertRaises(Fail):
            deploy.agent_versions(client, "1")

    def test_agent_not_on_tenant(self):
        self.assertEqual(deploy.platform_agent(FakeClient(), "a"), (None, []))

    def test_dry_run_reads_nothing(self):
        self.assertEqual(deploy.platform_agent(None, "a"), (None, []))


@mock.patch.object(deploy, "die", raise_on_die)
@mock.patch.object(deploy.time, "sleep", lambda s: None)
class DeployTests(unittest.TestCase):
    def plan(self, version="1.1.0"):
        return [{"name": "a", "version": version, "snapshot": True, "reimport": False}]

    def run_deploy(self, client, plans):
        with mock.patch.object(deploy, "get_client", return_value=client):
            return deploy.deploy_snapshots(plans, "live", dry_run=False)

    def test_deploys_the_snapshot_to_live(self):
        client = FakeClient({"a": {"id": "1", "snapshots": snaps("1.0.0", "1.1.0")}})
        self.assertEqual(self.run_deploy(client, self.plan()), [("a", "1.1.0", "deployed to live")])
        self.assertEqual(client.posts, [("/v2/agents/1/versions/1.1.0/deploy", {"environment_id": "e-live"})])

    def test_already_deployed_is_not_deployed_twice(self):
        client = FakeClient({"a": {"id": "1", "snapshots": [
            {"semantic_version": "1.1.0", "deployment_statuses": {"e-live": "success"}}]}})
        self.assertEqual(self.run_deploy(client, self.plan())[0][2], "already deployed to live")
        self.assertEqual(client.posts, [])

    def test_failed_status_fails_the_run(self):
        client = FakeClient({"a": {"id": "1", "snapshots": snaps("1.1.0")}})
        client._post = lambda path, data=None: client.agents["a"]["snapshots"][0].update(
            deployment_statuses={"e-live": "failed"})
        with self.assertRaises(Fail):
            self.run_deploy(client, self.plan())

    def test_a_deploy_that_never_finishes_fails_the_run(self):
        client = FakeClient({"a": {"id": "1", "snapshots": snaps("1.1.0")}})
        client._post = lambda path, data=None: None
        with self.assertRaises(Fail):
            self.run_deploy(client, self.plan())

    def test_missing_snapshot_agent_fails(self):
        with self.assertRaises(Fail):
            self.run_deploy(FakeClient(), self.plan())

    def test_dev_plans_cannot_be_deployed(self):
        with self.assertRaises(Fail):
            deploy.deploy_snapshots([{"name": "a", "version": "1.0.0", "snapshot": False}], "live", True)

    def test_dry_run_deploys_nothing(self):
        self.assertEqual(deploy.deploy_snapshots(self.plan(), "live", True), [("a", "1.1.0", "dry-run")])


if __name__ == "__main__":
    unittest.main()
