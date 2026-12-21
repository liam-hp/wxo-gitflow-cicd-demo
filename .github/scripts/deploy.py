#!/usr/bin/env python3
"""Deploy this repository to a watsonx Orchestrate tenant with the ADK CLI and
release (version) the agents.

    PR_TITLE='(feat)[MINOR:withskills] Add a skill' deploy.py --env dev  --release-to draft
    PR_TITLE='(feat)[MINOR] Add a skill'            deploy.py --env prod --release-to live --dry-run

PR_TITLE (required) is the merged PR title: (type)[BUMP:label] description.
Versioning, per agent that is released (git keeps the clean name, e.g. `adlc_advisor`):
    dev      name  <agent>_v<base>_<label>   (e.g. adlc_advisor_v2_7_1_withskills)
             version  <base>-<label>         base = custom_agents_metadata.version in the YAML
    uat/prod name  <agent>                   version = version live in the tenant, bumped by BUMP
The new `version` and `prev_version` (the base) are written to custom_agents_metadata in a
temp copy of the YAML; git is never modified. The release `comments` start with `v<version>`.

The tenant comes from the GitHub Environment the job runs in, as env vars:
    INSTANCE_URL   (required)  tenant URL
    API_KEY        (required)  tenant API key
    AUTH_TYPE      (optional)  ibmcloud | aws | cpd | k8s (or ibm_iam | mcsp ...);
                               inferred from the URL when unset (not possible for k8s)
    WXO_USERNAME   (cpd/k8s)   required together with API_KEY or WXO_PASSWORD
    WXO_PASSWORD   (cpd/k8s)   use instead of API_KEY

Use cases: every top-level folder that contains an `agents/` folder. Steps per use case:
    connections -> models -> tools -> toolkits -> knowledge -> agents -> release

Release: after import, each agent is released to `--release-to` (`draft` or
`live`) through POST /agents/{id}/releases. wxO assigns its own integer version
label; the release `comments` carry the X.Y.Z version. `orchestrate agents deploy`
cannot send `comments`, so the ADK's own authenticated client is used instead.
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
from collections import defaultdict, deque
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
DEPLOY_DIRS = {"dev": "non-production", "uat": "non-production", "prod": "production"}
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

TITLE_FORMAT = "(type)[BUMP:label] description, e.g. (feat)[MINOR:withskills] Add a new skill"
TITLE_RE = re.compile(r"^\((feat|fix|chore|docs|refactor|perf|test)\)"
                      r"\[(MAJOR|MINOR|PATCH)(?::([a-z0-9][a-z0-9_]{0,19}))?\]\s+(\S.*)$")
SEMVER_RE = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")
START_VERSION = "0.1.0"  # first version of an agent that has nothing live yet


def parse_title(title):
    """Parse the PR title `(type)[BUMP:label] description`; fail with the expected format."""
    m = TITLE_RE.match((title or "").strip())
    if not m:
        die(f"PR title {title!r} does not match {TITLE_FORMAT}. "
            "BUMP is MAJOR, MINOR or PATCH; label is optional, lowercase a-z, 0-9 and _ (max 20).")
    return {"type": m.group(1), "bump": m.group(2), "label": m.group(3), "desc": m.group(4)}


def next_version(base, bump):
    """Bump `base` (X.Y.Z); an agent with nothing live starts at START_VERSION."""
    if base is None:
        return START_VERSION
    major, minor, patch = (int(x) for x in SEMVER_RE.match(base).groups())
    if bump == "MAJOR":
        return f"{major + 1}.0.0"
    if bump == "MINOR":
        return f"{major}.{minor + 1}.0"
    return f"{major}.{minor}.{patch + 1}"


def plan_agent(env_name, git_name, base, pr):
    """Name and version an agent gets in `env_name`.

    dev  : <git_name>_v<base with _>_<label>, version <base>-<label>   (the bump is not applied)
    uat/prod: clean <git_name>, version = base bumped by the PR title
    """
    if env_name == "dev":
        if not pr["label"]:
            die(f"dev needs a label in the PR title, as in {TITLE_FORMAT}. "
                "It becomes the agent name suffix and the version tag.")
        b = base or START_VERSION
        return {"git_name": git_name, "prev": base, "version": f"{b}-{pr['label']}",
                "name": f"{git_name}_v{b.replace('.', '_')}_{pr['label']}"}
    return {"git_name": git_name, "prev": base, "name": git_name, "version": next_version(base, pr["bump"])}


def check_semver(value, where):
    value = str(value)
    if not SEMVER_RE.match(value):
        die(f"{where}: version {value!r} is not X.Y.Z. Dev experiments must build on a clean uat/prod version.")
    return value


def live_version(client, name):
    """X.Y.Z currently live in this tenant for `name`, read from the release comments; None if nothing is live."""
    drafts = client.get_draft_by_name(name)
    if not drafts:
        return None
    if len(drafts) != 1:
        die(f"Expected exactly one native agent named '{name}' on the tenant, found {len(drafts)}.")
    data = client._get(f"{client.base_endpoint}/{drafts[0]['id']}/releases")
    items = data.get("items", []) if isinstance(data, dict) else data
    live = [v for v in items if any(e.get("name") == "live" for e in v.get("mapped_environments") or [])]
    if not live:
        return None
    cur = max(live, key=lambda v: v.get("version_label") or 0)
    for text in (cur.get("comments") or "", cur.get("semantic_version") or ""):
        m = re.match(r"v?(\d+\.\d+\.\d+)", text)
        if m:
            return m.group(1)
    die(f"The live version of '{name}' has no X.Y.Z version in its release comments "
        f"({cur.get('comments')!r}), so the next version cannot be computed. Release it once by hand "
        "with a comment starting 'vX.Y.Z'.")


def base_version(env_name, doc, name, client):
    """dev: the `version` carried in the agent YAML. uat/prod: the version live in the tenant."""
    if env_name == "dev":
        v = (doc.get("custom_agents_metadata") or {}).get("version")
        if v is None:
            log(f"'{name}' has no custom_agents_metadata.version; starting at {START_VERSION}.")
            return None
        return check_semver(v, name)
    if client is None:
        log(f"[dry-run] would read the live version of '{name}' from the tenant; starting at {START_VERSION}.")
        return None
    return live_version(client, name)


def agent_doc(path, name):
    for doc in ([load_doc(path)] if path.suffix == ".json" else load_yaml(path)):
        if isinstance(doc, dict) and doc.get("name") == name:
            return copy.deepcopy(doc)
    die(f"{path}: agent '{name}' not found.")


def deploy_agents(r, uc, deploy_dir, env_name, pr, client, tmp_dir):
    """Import the agents. Agents to be released get the planned name and version metadata
    (written to a temp copy; git is never modified). Returns the plans of the agents to release."""
    ordered = ordered_agents(uc)
    to_release = set(agents_to_release(uc, deploy_dir, [n for n, _ in ordered]))
    plans = {}
    for name, f in ordered:
        if name in to_release:
            plans[name] = plan_agent(env_name, name, base_version(env_name, agent_doc(f, name), name, client), pr)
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
        meta = dict(doc.get("custom_agents_metadata") or {})
        meta.pop("prev_version", None)  # stale after a manual clone; reset from the real base
        meta["version"] = p["version"]
        if p["prev"]:
            meta["prev_version"] = p["prev"]
        doc["custom_agents_metadata"] = meta
        out = tmp_dir / f"{p['name']}.yaml"
        out.write_text(yaml.safe_dump(doc, sort_keys=False, allow_unicode=True), encoding="utf-8")
        log(f"Agent '{name}' -> '{p['name']}' version {p['version']} (prev {p['prev'] or '-'})")
        r.run(["orchestrate", "agents", "import", "-f", str(out)])
    return list(plans.values())


def get_client():
    from ibm_watsonx_orchestrate.cli.commands.agents.agents_controller import AgentsController
    return AgentsController().get_native_client()


# --- release ------------------------------------------------------------------

def release_agents(items, wxo_env, dry_run):
    """Release each (name, comments, version) to `wxo_env`; return [(name, version, wxO version label)]."""
    results = []
    if dry_run:
        for n, comment, version in items:
            log(f"[dry-run] release agent '{n}' to '{wxo_env}' with comments={comment!r}")
            results.append((n, version, "dry-run"))
        return results
    from ibm_watsonx_orchestrate_clients.agents.agent_client import ReleaseMode

    client = get_client()
    for name, comment, version in items:
        drafts = client.get_draft_by_name(name)
        if len(drafts) != 1:
            die(f"Expected exactly one native agent named '{name}' on the tenant, found {len(drafts)}.")
        agent_id = drafts[0]["id"]
        envs = client.get_environments_for_agent(agent_id)
        env = next((e for e in envs if e.get("name") == wxo_env), None)
        if env is None:
            die(f"Agent '{name}' has no '{wxo_env}' environment. Available: {[e.get('name') for e in envs]}")
        log(f"Releasing '{name}' to '{wxo_env}'")
        try:
            client._post(f"{client.base_endpoint}/{agent_id}/releases",
                         data={"environment_id": env["id"], "comments": comment})
        except Exception as exc:  # surface the API response; first draft-release run validates this path
            die(f"Release API call failed for '{name}' ({wxo_env}): {exc}")
        if not client.poll_release_status(agent_id, env["id"], mode=ReleaseMode.DEPLOY):
            die(f"Release of '{name}' to '{wxo_env}' did not reach a deployed state.")
        results.append((name, version, latest_version(client, agent_id, env["id"])))
    return results


def latest_version(client, agent_id, env_id):
    """Best-effort lookup of the version_label now pointed to by the environment."""
    try:
        data = client._get(f"{client.base_endpoint}/{agent_id}/releases")
        items = data.get("items", []) if isinstance(data, dict) else data
        labels = [v["version_label"] for v in items if env_id in (v.get("points_to") or [])]
        return max(labels) if labels else "unknown"
    except Exception:
        return "unknown"


def write_summary(env_name, wxo_env, pr, results):
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if not path:
        return
    lines = [f"### wxO deploy: `{env_name}` ({wxo_env})", f"_{pr['type']} {pr['bump']}: {pr['desc']}_", "",
             "| Agent | Version | wxO version |", "| --- | --- | --- |"] + [f"| {n} | {v} | {w} |" for n, v, w in results]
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

def find_usecases():
    """Top-level folders (not hidden) that contain an `agents/` folder."""
    return sorted(p for p in ROOT.iterdir()
                  if p.is_dir() and not p.name.startswith(".") and (p / "agents").is_dir())


def release_comment(plan, env_name, pr):
    """`comments` stored on the release. The leading `v<version>` is read back by live_version()."""
    sha = (env_var("MERGE_SHA") or "local")[:7]
    parts = [f"v{plan['version']}", env_name, sha, f"PR #{env_var('PR_NUMBER') or '?'}"]
    if env_var("RUN_URL"):
        parts.append(env_var("RUN_URL"))
    parts.append(pr["desc"])
    return " | ".join(parts)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--env", required=True, choices=sorted(DEPLOY_DIRS),
                    help="selects deploy/<non-production|production>/ and labels the summary")
    ap.add_argument("--release-to", choices=["draft", "live"],
                    help="wxO environment each agent is released to; omit to import only (dev)")
    ap.add_argument("--dry-run", action="store_true", help="print commands without running them")
    ap.add_argument("--skip-login", action="store_true",
                    help="local testing only: use the ADK's already active environment instead of INSTANCE_URL/API_KEY")
    args = ap.parse_args()
    deploy_dir = DEPLOY_DIRS[args.env]

    pr = parse_title(env_var("PR_TITLE"))  # validated first: a bad title must fail before anything is imported
    log(f"PR title OK: type={pr['type']} bump={pr['bump']} label={pr['label'] or '-'}")

    r = Runner(args.dry_run)
    if args.skip_login:
        log("--skip-login: using the ADK's active environment.")
    else:
        login(r)
    client = None if args.dry_run else get_client()

    usecases = find_usecases()
    if not usecases:
        die("No use case folders found (a top-level folder containing an `agents/` folder).")
    tmp_dir = Path(tempfile.mkdtemp(prefix="wxo-agents-"))
    plans = []
    for uc in usecases:
        log(f"=== {uc.name} ===")
        import_connections(r, uc, deploy_dir)
        import_models(r, uc)
        import_tools(r, uc)
        import_toolkits(r, uc)
        import_knowledge(r, uc)
        plans += deploy_agents(r, uc, deploy_dir, args.env, pr, client, tmp_dir)

    seen, unique = set(), []
    for p in plans:  # the same agent name in two use cases is released once
        if p["name"] not in seen:
            seen.add(p["name"])
            unique.append(p)
    if args.release_to:
        items = [(p["name"], release_comment(p, args.env, pr), p["version"]) for p in unique]
        results = release_agents(items, args.release_to, args.dry_run)
    else:
        log("No --release-to: agents were imported only, no version released.")
        results = [(p["name"], p["version"], "not released") for p in unique]
    write_summary(args.env, args.release_to or "import only", pr, results)
    log("Done.")


if __name__ == "__main__":
    main()
