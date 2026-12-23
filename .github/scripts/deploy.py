#!/usr/bin/env python3
"""Deploy this repository to a watsonx Orchestrate tenant with the ADK CLI and
release (version) the agents.

    PR_TITLE='(feat)[2.8.0:withskills] Add a skill' deploy.py --env dev
    PR_TITLE='(feat)[2.8.0] Add a skill'            deploy.py --env prod --release-to live --dry-run

PR_TITLE (required) is the merged PR title: (type)[X.Y.Z:label] description.
The author chooses the version; nothing is computed and no version is stored in any file.
Per agent (git keeps the clean name, e.g. `adlc_advisor`):
    dev       name  <agent>_v<X_Y_Z>_<label>   (e.g. adlc_advisor_v2_8_0_withskills); label required.
              A mutable draft: a re-import overwrites it. No snapshot.
    test/prod name  <agent>                     no label. `orchestrate agents import --version X.Y.Z`
              creates an immutable snapshot, which is then deployed to `live`. X.Y.Z must be higher than
              the latest snapshot on the platform (the ADK itself only warns). [X.Y.Z:reimport] retries
              a run that failed after the snapshot was created: X.Y.Z must equal the latest, and the
              snapshot is not created again.
The platform's own version list is the only record of versions.

The tenant comes from the GitHub Environment the job runs in, as env vars:
    INSTANCE_URL   (required)  tenant URL
    API_KEY        (required)  tenant API key
    AUTH_TYPE      (optional)  ibmcloud | aws | cpd | k8s (or ibm_iam | mcsp ...);
                               inferred from the URL when unset (not possible for k8s)
    WXO_USERNAME   (cpd/k8s)   required together with API_KEY or WXO_PASSWORD
    WXO_PASSWORD   (cpd/k8s)   use instead of API_KEY

One repository holds one use case, in `assets/`. Steps:
    connections -> models -> tools -> toolkits -> knowledge -> agents -> deploy snapshot

Deploy: the ADK CLI cannot deploy a snapshot, so the snapshot is deployed with the ADK's own
authenticated client (POST /v2/orchestrate/agents/{id}/versions/{X.Y.Z}/deploy). The ADK's deploy poll
can report a failure after the deploy succeeded, so the result is read back from the platform.
"""
import argparse
import ast
import copy
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from collections import defaultdict, deque
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
ASSETS = "assets"  # the use case folder; one repository per use case
DEPLOY_DIRS = {"dev": "non-production", "test": "non-production", "prod": "production"}
ADK_ENV = "wxo_cicd_target"

# AUTH_TYPE value -> ADK auth type for `orchestrate env add -t`.
# Friendly platform names and raw ADK values are both accepted.
AUTH_TYPES = {
    "ibmcloud": "ibm_iam", "ibm_iam": "ibm_iam",   # IBM Cloud (IAM), API key
    "aws": "mcsp", "mcsp": "mcsp", "mcsp_v1": "mcsp_v1", "mcsp_v2": "mcsp_v2",  # AWS (MCSP), API key
    "cpd": "cpd",                                   # Cloud Pak for Data, username + (API key | password)
    "k8s": "k8s",                                   # Kubernetes, same auth as CPD
}
CPD_LIKE = {"cpd", "k8s"}


def log(msg):
    print(f"[deploy] {msg}", flush=True)


def die(msg):
    print(f"[deploy][ERROR] {msg}", file=sys.stderr, flush=True)
    sys.exit(1)


def env_var(name, required=False):
    """Read a variable provided by the GitHub Environment; never print its value."""
    value = os.environ.get(name, "").strip()
    if required and not value:
        die(f"{name} is not set. Add it to the GitHub Environment this job runs in.")
    return value


class Runner:
    def __init__(self, dry_run):
        self.dry_run = dry_run

    def run(self, cmd, check=True, mask=()):
        shown = ["***" if c in mask else c for c in cmd]
        log("$ " + " ".join(shown))
        if self.dry_run:
            return 0
        rc = subprocess.run(cmd, cwd=ROOT).returncode
        if check and rc != 0:
            die(f"Command failed (exit {rc}): {' '.join(shown)}")
        return rc


def spec_files(directory, exts=(".yaml", ".yml")):
    if not directory.is_dir():
        return []
    return sorted(p for p in directory.rglob("*") if p.suffix.lower() in exts)


def load_yaml(path):
    with path.open(encoding="utf-8") as fh:
        return [d for d in yaml.safe_load_all(fh) if isinstance(d, dict)]


# --- app_id discovery (python @tool decorators / OpenAPI x-wxo-app-id) --------

def _resolve(node, consts):
    if isinstance(node, ast.Constant):
        return {str(node.value)}
    if isinstance(node, ast.Name):
        return {consts.get(node.id, node.id)}
    return set()


def _find_in_value(node, consts):
    found = set()
    if isinstance(node, ast.Dict):
        for k, v in zip(node.keys, node.values):
            if isinstance(k, ast.Constant) and k.value == "app_id":
                found |= _resolve(v, consts)
            else:
                found |= _find_in_value(v, consts)
    elif isinstance(node, ast.List):
        for e in node.elts:
            found |= _find_in_value(e, consts)
    return found


def python_app_ids(path):
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    consts = {t.id: n.value.value for n in tree.body if isinstance(n, ast.Assign)
              and isinstance(n.value, ast.Constant) and isinstance(n.value.value, str)
              for t in n.targets if isinstance(t, ast.Name)}
    ids = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            name = getattr(node.func, "id", None) or getattr(node.func, "attr", None)
            if name == "tool":
                for kw in node.keywords:
                    ids |= _resolve(kw.value, consts) if kw.arg == "app_id" else _find_in_value(kw.value, consts)
    return sorted(ids)


def openapi_app_ids(doc):
    ids = set()
    def walk(o):
        if isinstance(o, dict):
            v = o.get("x-wxo-app-id")
            ids.update([v] if isinstance(v, str) else [i for i in (v or []) if isinstance(i, str)])
            for x in o.values():
                walk(x)
        elif isinstance(o, list):
            for x in o:
                walk(x)
    walk(doc)
    return sorted(ids)


def load_doc(path):
    text = path.read_text(encoding="utf-8")
    try:
        return json.loads(text)
    except ValueError:
        return yaml.safe_load(text)


# --- importers ----------------------------------------------------------------

def import_connections(r, uc, deploy_dir):
    for folder in (uc / "connections", uc / "deploy" / deploy_dir / "connections"):
        for f in spec_files(folder):
            r.run(["orchestrate", "connections", "import", "--file", str(f)])


def import_models(r, uc):
    policies = []
    for f in spec_files(uc / "models"):
        for doc in load_yaml(f):
            if "policy" in doc and "strategy" in doc:
                policies.append(f)
            elif doc.get("kind") == "model":
                if doc.get("app_id"):
                    r.run(["orchestrate", "models", "import", "-f", str(f), "-a", doc["app_id"]])
                else:
                    log(f"Skipping model {f}: no app_id field")
    for f in policies:
        r.run(["orchestrate", "models", "policy", "import", "-f", str(f)])


def import_tools(r, uc):
    tools_dir = uc / "tools"
    for f in sorted(p for p in tools_dir.rglob("*") if p.is_file()) if tools_dir.is_dir() else []:
        if f.suffix == ".py" and "@tool" in f.read_text(encoding="utf-8"):
            cmd = ["orchestrate", "tools", "import", "-k", "python", "-f", str(f)]
            if f.parent != tools_dir and any(p != f for p in f.parent.rglob("*.py")):
                cmd += ["-p", str(f.parent)]  # multi-file tool package
            req = f.parent / "requirements.txt"
            if req.is_file():
                cmd += ["-r", str(req)]
            for app_id in python_app_ids(f):
                cmd += ["-a", app_id]
            r.run(cmd)
        elif f.suffix.lower() in (".yaml", ".yml", ".json"):
            doc = load_doc(f)
            if isinstance(doc, dict) and ("openapi" in doc or "swagger" in doc):
                cmd = ["orchestrate", "tools", "import", "-k", "openapi", "-f", str(f)]
                ids = openapi_app_ids(doc)
                if ids:
                    cmd += ["-a", ids[0]]  # openapi tools accept a single app_id
                r.run(cmd)


def import_toolkits(r, uc):
    for f in spec_files(uc / "toolkits"):
        for doc in load_yaml(f):
            if not doc.get("name"):
                die(f"{f}: toolkit 'name' is required")
            r.run(["orchestrate", "toolkits", "remove", "-n", str(doc["name"])], check=False)
            cmd = ["orchestrate", "toolkits", "import", "-f", str(f)]
            for app_id in doc.get("connections") or []:
                cmd += ["-a", str(app_id)]
            r.run(cmd)


def has_kb_constructor(path):
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except SyntaxError:
        return False
    return any(isinstance(n, ast.Call) and (getattr(n.func, "id", None) == "KnowledgeBase"
               or getattr(n.func, "attr", None) == "KnowledgeBase") for n in ast.walk(tree))


def import_knowledge(r, uc):
    kb_dir = uc / "knowledge"
    for f in sorted(p for p in kb_dir.rglob("*") if p.is_file()) if kb_dir.is_dir() else []:
        if f.suffix.lower() in (".yaml", ".yml", ".json") or (f.suffix == ".py" and has_kb_constructor(f)):
            r.run(["orchestrate", "knowledge-bases", "import", "-f", str(f)])


def ordered_agents(uc):
    """Return [(name, file)] ordered so collaborators are imported first."""
    files, deps = {}, defaultdict(set)
    for f in spec_files(uc / "agents", (".yaml", ".yml", ".json")):
        for doc in ([load_doc(f)] if f.suffix == ".json" else load_yaml(f)):
            if isinstance(doc, dict) and str(doc.get("kind", "native")).lower() in ("native", "external", "internal") and doc.get("name"):
                files.setdefault(doc["name"], f)
                deps[doc["name"]] |= {c for c in doc.get("collaborators") or [] if isinstance(c, str)}
    indeg = {a: len([d for d in deps[a] if d in files]) for a in files}
    queue, order = deque(sorted(a for a in files if indeg[a] == 0)), []
    while queue:
        a = queue.popleft()
        order.append(a)
        for b in sorted(files):
            if a in deps[b]:
                indeg[b] -= 1
                if indeg[b] == 0:
                    queue.append(b)
    if len(order) != len(files):
        die(f"{uc.name}: collaborator cycle between agents: {sorted(set(files) - set(order))}")
    return [(a, files[a]) for a in order]


def agents_to_release(uc, deploy_dir, imported):
    cfg = uc / "deploy" / deploy_dir / "agent_deploy_config.yaml"
    if not cfg.is_file():
        return imported
    docs = load_yaml(cfg)
    return [str(a) for a in (docs[0].get("agents") or [])] if docs else []


# --- versioning ---------------------------------------------------------------

VERSION = r"(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)"
TITLE_FORMAT = "(type)[X.Y.Z:label] description, e.g. (feat)[2.8.0:withskills] Add a new skill"
TITLE_RE = re.compile(r"^\((feat|fix|chore|docs|refactor|perf|test)\)"
                      rf"\[({VERSION})(?::([a-z0-9][a-z0-9_]{{0,19}}))?\]\s+(\S.*)$")
LEADING_SEMVER_RE = re.compile(r"^(\d+)\.(\d+)\.(\d+)")


def parse_title(title):
    """Parse the PR title `(type)[X.Y.Z:label] description`; fail with the expected format."""
    m = TITLE_RE.match((title or "").strip())
    if not m:
        die(f"PR title {title!r} does not match {TITLE_FORMAT}. "
            "X.Y.Z is the version of this release. The label is required in dev and not allowed "
            f"in test and prod (except ':{REIMPORT}'): lowercase a-z, 0-9 and _ (max 20).")
    return {"type": m.group(1), "version": m.group(2), "label": m.group(3), "desc": m.group(4)}


def semver_tuple(text):
    """(major, minor, patch) from the leading X.Y.Z of `text`; None when it has none."""
    m = LEADING_SEMVER_RE.match(str(text or ""))
    return tuple(int(x) for x in m.groups()) if m else None


REIMPORT = "reimport"  # the only label test/prod accept: retry the latest version on the platform


def check_title(env_name, pr):
    """Label rules for `env_name`; needs no tenant, so it runs before anything is imported."""
    label = pr["label"]
    if env_name == "dev":
        if not label:
            die(f"dev needs a label in the PR title, as in {TITLE_FORMAT}. "
                "It becomes the agent name suffix and the version tag.")
    elif label and label != REIMPORT:
        die(f"{env_name} does not take the label ':{label}'. Use (type)[X.Y.Z] description, "
            f"or (type)[X.Y.Z:{REIMPORT}] to retry the latest version on the platform.")


def plan_agent(env_name, git_name, latest, pr, tenant_known=True):
    """Name and version an agent gets in `env_name`. `latest` is the highest X.Y.Z the platform holds for it.

    dev      : <git_name>_v<X_Y_Z>_<label>, a mutable draft; no snapshot (a label is not a valid X.Y.Z).
    test/prod: clean <git_name> and an immutable snapshot X.Y.Z, which must be higher than `latest`.
               The label `reimport` instead requires X.Y.Z to equal `latest`: it retries a run that failed
               after the snapshot was created, without creating the snapshot again.
    """
    check_title(env_name, pr)
    v = pr["version"]
    if env_name == "dev":
        return {"git_name": git_name, "name": f"{git_name}_v{v.replace('.', '_')}_{pr['label']}",
                "version": v, "snapshot": False, "reimport": False}
    plan = {"git_name": git_name, "name": git_name, "version": v, "snapshot": True, "reimport": False}
    old = semver_tuple(latest)
    if pr["label"] == REIMPORT:
        if tenant_known and old != semver_tuple(v):
            die(f"'{git_name}': ':{REIMPORT}' needs version {v} to equal the latest on the platform "
                f"({latest or 'none'}). For a new version, drop the label and bump it.")
        plan["reimport"] = True
    elif old and old >= semver_tuple(v):
        die(f"'{git_name}': version {v} in the PR title is not higher than {latest} on the platform. "
            f"A snapshot is immutable; bump the version, or use ':{REIMPORT}' to retry a failed deploy.")
    return plan


def agent_versions(client, agent_id):
    """Snapshots the platform holds for the agent (raw v2 response; the ADK's own list_versions reads
    the wrong key and returns nothing, so it must not be used)."""
    data = client._get(f"{client.v2_base_endpoint}/{agent_id}/versions")
    items = data.get("agent_versions") if isinstance(data, dict) else None
    if items is None:
        die(f"Unexpected response when listing versions of agent {agent_id}: expected 'agent_versions'.")
    return items


def platform_agent(client, name):
    """(agent_id, snapshots) of the native agent `name`; (None, []) when it is not on the tenant yet."""
    if client is None:
        log(f"[dry-run] would read the versions of '{name}' from the platform.")
        return None, []
    drafts = client.get_draft_by_name(name)
    if not drafts:
        return None, []
    if len(drafts) != 1:
        die(f"Expected exactly one native agent named '{name}' on the tenant, found {len(drafts)}.")
    return drafts[0]["id"], agent_versions(client, drafts[0]["id"])


def latest_semver(snapshots):
    """Highest X.Y.Z among the snapshots; None when there is none."""
    found = [s["semantic_version"] for s in snapshots if semver_tuple(s.get("semantic_version"))]
    return max(found, key=semver_tuple) if found else None


def agent_doc(path, name):
    for doc in ([load_doc(path)] if path.suffix == ".json" else load_yaml(path)):
        if isinstance(doc, dict) and doc.get("name") == name:
            return copy.deepcopy(doc)
    die(f"{path}: agent '{name}' not found.")


def deploy_agents(r, uc, deploy_dir, env_name, pr, client, tmp_dir):
    """Import the agents. Agents to be released get their planned name; in test and prod the import also
    creates the snapshot (`--version`). The agent is imported from a temp single-agent copy; git is never
    modified and no version is written into any file. Returns the plans of the released agents."""
    ordered = ordered_agents(uc)
    to_release = set(agents_to_release(uc, deploy_dir, [n for n, _ in ordered]))
    plans = {}
    for name, f in ordered:
        if name in to_release:
            latest = None
            if env_name != "dev":
                _, snapshots = platform_agent(client, name)
                latest = latest_semver(snapshots)
            plans[name] = plan_agent(env_name, name, latest, pr, tenant_known=client is not None)
    renames = {n: p["name"] for n, p in plans.items()}
    for name, f in ordered:
        p = plans.get(name)
        if p is None:
            r.run(["orchestrate", "agents", "import", "-f", str(f)])
            continue
        doc = agent_doc(f, name)
        doc["name"] = p["name"]
        if doc.get("collaborators"):
            doc["collaborators"] = [renames.get(c, c) if isinstance(c, str) else c for c in doc["collaborators"]]
        out = tmp_dir / f"{p['name']}.yaml"
        out.write_text(yaml.safe_dump(doc, sort_keys=False, allow_unicode=True), encoding="utf-8")
        cmd = ["orchestrate", "agents", "import", "-f", str(out)]
        if p["snapshot"] and not p["reimport"]:
            cmd += ["--version", p["version"]]
        log(f"Agent '{name}' -> '{p['name']}' " + (f"snapshot {p['version']}" if p["snapshot"] else "draft"))
        r.run(cmd)
    return list(plans.values())


def get_client():
    from ibm_watsonx_orchestrate.cli.commands.agents.agents_controller import AgentsController
    return AgentsController().get_native_client()


# --- deploy a snapshot --------------------------------------------------------

DEPLOY_WAIT = (12, 5)  # attempts, seconds between them


def snapshot_status(client, agent_id, env_id, version):
    """Deployment status of snapshot `version` in environment `env_id`: success | failed | in_progress | None."""
    for s in agent_versions(client, agent_id):
        if s.get("semantic_version") == version:
            return (s.get("deployment_statuses") or {}).get(env_id)
    return None


def deploy_snapshots(plans, wxo_env, dry_run):
    """Deploy each planned snapshot to `wxo_env`; return [(name, version, result)].

    The ADK's own deploy poll can report a failure after the deploy succeeded, so the result is
    confirmed by reading the snapshot's deployment status from the platform."""
    results = []
    if any(not p["snapshot"] for p in plans):
        die("--release-to needs a snapshot to deploy, and dev creates none. Omit --release-to for dev.")
    if dry_run:
        for p in plans:
            log(f"[dry-run] deploy snapshot {p['version']} of '{p['name']}' to '{wxo_env}'")
            results.append((p["name"], p["version"], "dry-run"))
        return results
    client = get_client()
    for p in plans:
        name, version = p["name"], p["version"]
        agent_id, _ = platform_agent(client, name)
        if agent_id is None:
            die(f"Agent '{name}' is not on the tenant after the import.")
        envs = client.get_environments_for_agent(agent_id)
        env = next((e for e in envs if e.get("name") == wxo_env), None)
        if env is None:
            die(f"Agent '{name}' has no '{wxo_env}' environment. Available: {[e.get('name') for e in envs]}")
        if snapshot_status(client, agent_id, env["id"], version) == "success":
            log(f"Snapshot {version} of '{name}' is already deployed to '{wxo_env}'.")
            results.append((name, version, f"already deployed to {wxo_env}"))
            continue
        log(f"Deploying snapshot {version} of '{name}' to '{wxo_env}'")
        try:
            client._post(f"{client.v2_base_endpoint}/{agent_id}/versions/{version}/deploy",
                         data={"environment_id": env["id"]})
        except Exception as exc:
            die(f"Deploy API call failed for '{name}' {version} ({wxo_env}): {exc}")
        attempts, pause = DEPLOY_WAIT
        for _ in range(attempts):
            status = snapshot_status(client, agent_id, env["id"], version)
            if status == "success":
                break
            if status == "failed":
                die(f"Deploy of '{name}' {version} to '{wxo_env}' failed.")
            time.sleep(pause)
        else:
            die(f"Deploy of '{name}' {version} to '{wxo_env}' did not finish in {attempts * pause}s "
                f"(last status: {status}).")
        results.append((name, version, f"deployed to {wxo_env}"))
    return results


def write_summary(env_name, wxo_env, pr, results):
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if not path:
        return
    lines = [f"### wxO deploy: `{env_name}` ({wxo_env})", f"_{pr['type']} {pr['version']}: {pr['desc']}_", "",
             "| Agent | Version | Result |", "| --- | --- | --- |"] + [f"| {n} | {v} | {w} |" for n, v, w in results]
    with open(path, "a", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")


# --- tenant login -------------------------------------------------------------

def infer_type(url):
    """Infer the platform from the URL the same way the ADK does; None if unsure.

    Reliable: IBM Cloud (*.cloud.ibm.com) and AWS (*orchestrate.ibm.com).
    Heuristic: CPD hosts starting with 'https://cpd'. Kubernetes and other
    on-prem hostnames cannot be recognised from the URL.
    """
    u = url.lower()
    if ".cloud.ibm.com" in u:
        return "ibmcloud"
    if "orchestrate.ibm.com" in u:
        return "aws"
    if u.startswith("https://cpd"):
        return "cpd"
    return None


def login(r):
    """Register and activate the tenant from env vars, using the auth flow for its platform."""
    url = env_var("INSTANCE_URL", required=True)
    api_key, username, password = env_var("API_KEY"), env_var("WXO_USERNAME"), env_var("WXO_PASSWORD")
    kind = env_var("AUTH_TYPE").lower()
    if not kind:
        kind = infer_type(url)
        if not kind:
            die(f"Cannot infer the platform from INSTANCE_URL. Set AUTH_TYPE to one of {sorted(AUTH_TYPES)}.")
        log(f"AUTH_TYPE not set, inferred '{kind}' from INSTANCE_URL.")
    if kind not in AUTH_TYPES:
        die(f"AUTH_TYPE '{kind}' is not supported. Use one of {sorted(AUTH_TYPES)}.")
    adk_type = AUTH_TYPES[kind]

    add = ["orchestrate", "env", "add", "-n", ADK_ENV, "-u", url, "-t", adk_type]
    activate = ["orchestrate", "env", "activate", ADK_ENV]

    if adk_type in CPD_LIKE:
        if not username:
            die(f"AUTH_TYPE '{kind}' requires WXO_USERNAME.")
        if bool(api_key) == bool(password):
            die(f"AUTH_TYPE '{kind}' requires exactly one of API_KEY or WXO_PASSWORD.")
        secret = api_key or password
        activate += ["--username", username, "--api-key" if api_key else "--password", secret]
    else:
        secret = env_var("API_KEY", required=True)
        activate += ["--api-key", secret]

    r.run(add)
    r.run(activate, mask=(secret,))


# --- main ---------------------------------------------------------------------

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--env", required=True, choices=sorted(DEPLOY_DIRS),
                    help="selects deploy/<non-production|production>/ and labels the summary")
    ap.add_argument("--release-to", choices=["draft", "live"],
                    help="wxO environment each snapshot is deployed to; omit to import drafts only (dev)")
    ap.add_argument("--dry-run", action="store_true", help="print commands without running them")
    ap.add_argument("--skip-login", action="store_true",
                    help="local testing only: use the ADK's already active environment instead of INSTANCE_URL/API_KEY")
    args = ap.parse_args()
    deploy_dir = DEPLOY_DIRS[args.env]

    pr = parse_title(env_var("PR_TITLE"))  # validated first: a bad title must fail before anything is imported
    check_title(args.env, pr)  # label rules for this env (e.g. dev needs a label), before any import
    log(f"PR title OK: type={pr['type']} version={pr['version']} label={pr['label'] or '-'}")

    r = Runner(args.dry_run)
    if args.skip_login:
        log("--skip-login: using the ADK's active environment.")
    else:
        login(r)
    client = None if args.dry_run else get_client()

    uc = ROOT / ASSETS
    if not (uc / "agents").is_dir():
        die(f"No `{ASSETS}/agents/` folder found in the repository.")
    tmp_dir = Path(tempfile.mkdtemp(prefix="wxo-agents-"))
    log(f"=== {ASSETS} ===")
    import_connections(r, uc, deploy_dir)
    import_models(r, uc)
    import_tools(r, uc)
    import_toolkits(r, uc)
    import_knowledge(r, uc)
    unique = deploy_agents(r, uc, deploy_dir, args.env, pr, client, tmp_dir)
    if args.release_to:
        results = deploy_snapshots(unique, args.release_to, args.dry_run)
    else:
        log("No --release-to: agents were imported as drafts only, no snapshot deployed.")
        results = [(p["name"], p["version"], "draft") for p in unique]
    write_summary(args.env, args.release_to or "import only", pr, results)
    log("Done.")


if __name__ == "__main__":
    main()
