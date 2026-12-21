# CI/CD for watsonx Orchestrate: Implementation Plan

Source: `design/CICD_POV_NOV.pptx` (git-flow, 2+ tenant architecture, GitHub Actions, ADK CLI)
Status: **PLAN, nothing implemented yet**

> **Read `ROADMAP.md` first.** It holds the confirmed decisions and the schedule, and it wins on any conflict. Confirmed so far: SaaS; two tenants (non-prod holding dev and UAT, plus prod); both topologies supported (across tenants and single tenant); native frozen snapshot versions in every pipeline environment, with no version in the agent name; **release, blue/green and rollback (Phase 6) are parked**.

---

## 1. Goal and scope

Build a pipeline where **git is the only path** to promote watsonx Orchestrate (wxO) assets from dev to UAT to prod.

**In scope (per the deck)**
- One repo per use case, branch per environment (git-flow): `dev`, `uat`, `prod`
- Environments per branch: two tenants (non-prod holds dev and UAT as draft and live; prod is separate), or one tenant with name suffixes. Both are supported through environment profiles
- PR checks: secrets detection, vulnerability scan, SAST/code quality, agent eval smoke test
- Merge to `dev`/`uat`/`prod` triggers an ADK import (dev versions live in the agent name; UAT and prod use native frozen snapshots)
- Git release triggers the prod deploy (blue/green): **parked**
- Rollback: **parked**. Hotfix flow with back-merge stays in scope

**Out of scope for v1 (deck lists these as future or "need")**
- Canary and A/B (needs a second live environment, planned Q1 2027)
- Draft versions, Git UI integration, cross-tenant control plane, wxO-managed deployment
- Trunk-based variant (documented in Appendix B only)

---

## 2. Architecture at a glance

```mermaid
flowchart LR
    L[Local ADK] -->|PR: vX.Y.Z feat| DB[dev branch]
    DB -->|checks + merge| NP1[Non-prod tenant: draft]
    DB -->|PR promote| UB[uat branch]
    UB -->|merge: import to draft| NP1
    NP1 --> EV[UAT eval on draft]
    EV -->|pass| NP2[Non-prod tenant: live]
    UB -->|PR promote| PB[prod branch]
    PB -->|merge: import| PT[Prod tenant]
    PT -.->|release and rollback: parked| U[End users]
```

| Git event | Branch | Tenant | Action |
|---|---|---|---|
| PR opened to `dev`/`uat`/`prod` | any | none, or dev for smoke eval | Run checks only |
| Merge to `dev` | `dev` | Non-prod, draft | Import assets, release a native version |
| Merge to `uat` | `uat` | Non-prod | Import to draft, run eval on draft, deploy to live only if it passes |
| Merge to `prod` | `prod` | Prod | Import assets (**not live**) |
| Release published | `prod` | Prod | **Parked** (Phase 6) |
| Hotfix PR merged to `prod` | `prod` | Prod | Import, then back-merge PRs. Release step parked |

---

## 3. Phase 0: Decisions and prerequisites (Week 0)

Resolve these first. They change the pipeline.

| # | Decision | Recommendation | Owner |
|---|---|---|---|
| D1 | Git-flow vs trunk-based | Git-flow, per the deck (3 envs, per-env RBAC, selective promotion) | Arch |
| D2 | Tenant count | **Decided: 2** (non-prod for dev and UAT, plus prod). Single-tenant variant also supported (Appendix A) | Platform |
| D3 | Pilot use case | One agent with 1-2 Python tools, a connection, and optionally a KB | Product |
| D4 | VCS host | **Decided: personal github.com** (GitHub Enterprise has no Actions). See `ROADMAP.md` risks for plan limits | Platform |
| D5 | Secrets store | GitHub Environment secrets for v1, with Vault as an option later | Security |
| D6 | wxO deployment type | **Decided: SaaS.** Confirm AWS vs IBM Cloud, since it changes `env add --type` and auth | Platform |
| D7 | Eval pass thresholds | Defined with the use-case owner (see Phase 7) | QA |

**Prerequisites checklist**
- [ ] wxO tenants provisioned (non-prod, prod) with a **service-account API key per tenant**
- [ ] ADK version pinned (`ibm-watsonx-orchestrate==X.Y.Z`)
- [ ] GitHub org admin access (branch protection, Environments, required reviewers)
- [ ] Integrated services reachable per environment: watsonx.ai project, watsonx.data Milvus
- [ ] Self-hosted or GitHub-hosted runner can reach both tenants

**Exit criteria:** D1-D7 recorded and the pilot use case chosen.

---

## 4. Phase 1: Repository scaffold (Week 1)

### 4.1 Layout (one repo per use case, same layout on every branch)

```
wxo-usecase-repo/
├── agents/                    # agent YAML (hand-written, in git)
├── tools/                     # Python tools (@tool) + flows
├── connections/
│   ├── dev/connections.template.yaml
│   ├── uat/connections.template.yaml
│   └── prod/connections.template.yaml
├── knowledge/                 # KB configs (Milvus_config.yaml)
├── config/wxai_config.yaml
├── evals/
│   ├── smoke/                 # quick-eval + small dataset (PR gate)
│   └── uat/                   # full evaluate datasets
├── scripts/
│   ├── activate_env.sh
│   ├── deploy_assets.sh       # ordered import
│   ├── resolve_connections.sh # envsubst of templates
│   └── set_live.sh
├── .github/
│   ├── workflows/
│   ├── CODEOWNERS
│   └── pull_request_template.md
├── requirements.txt           # tool deps
└── README.md
```

### 4.2 Conventions
- **Secrets never in git.** Connections use `*.template.yaml` with `${VAR}` placeholders, resolved at deploy time.
- **Asset names across environments:** in the two-tenant topology, names are identical in every environment. The single-tenant variant adds environment suffixes (`agent_dev`).
- **Versioning:** the agent name stays clean (`adlc_advisor`) in every pipeline environment. The version is a wxO native frozen snapshot with an integer label. Version-in-name (`adlc_advisor_v0_1_2_withskills`) is only for experiments and never goes through the pipeline. The deployment record maps git tag to native label.
- **SemVer in PR title**, e.g. `v1.2.7 (feat): add guardrails`. Allowed types: `feat`, `fix`, `chore`, `hotfix`.
- **Git tags** `vX.Y.Z` on `prod` mark releases.

### 4.3 Tasks
- [ ] Create the repo from the pilot use case
- [ ] Create the branches `dev` (default), `uat`, `prod`, all starting from the same commit
- [ ] Add scaffold, `.gitignore` (`.env`, `*resolved*.yaml`, `results/`), PR template

**Exit criteria:** a developer can clone, run `orchestrate agents import` locally, and see the agent in the Dev tenant.

---

## 5. Phase 2: Tenants, GitHub Environments, secrets (Week 1)

### 5.1 GitHub Environments

| GH Environment | Used by | Required reviewers | Branch restriction |
|---|---|---|---|
| `dev` | dev deploy job | none | `dev` |
| `uat` | uat deploy job | UAT approvers | `uat` |
| `prod-import` | prod import job | Prod approvers | `prod` |
| `prod-release` | prod set-live job | Prod approvers (can differ from import) | tags `v*` |

`prod-release` is created only when Phase 6 is picked up. The deck separates "push to prod" from "deploy", so two prod Environments are planned eventually.

### 5.2 Secrets and variables per Environment

| Name | Type | Example |
|---|---|---|
| `WXO_API_KEY` | secret | Tenant service-account key |
| `WXO_URL` | variable | `https://api.<region>.watson-orchestrate.ibm.com/instances/<id>` |
| `WXO_ENV_NAME` | variable | `dev` / `uat` / `prod` |
| `WXO_ENV_TYPE` | variable | `ibm_iam` / `mcsp` / `cpd` |
| Connection secrets | secret | `HR_USERNAME`, `DB_PASS`, and similar |

Rule: **prod secrets are visible only to prod-scoped jobs.**

### 5.3 Activation snippet (`scripts/activate_env.sh`)

```bash
#!/usr/bin/env bash
set -euo pipefail
orchestrate env add -n "$WXO_ENV_NAME" -u "$WXO_URL" --type "$WXO_ENV_TYPE" || true
orchestrate env activate "$WXO_ENV_NAME" --api-key "$WXO_API_KEY"
```

Remote auth **expires after 2 hours**. Run activation at the start of each job and keep jobs short.

### 5.4 Tasks
- [ ] Generate a service-account API key per tenant, one owner per key, with a rotation schedule
- [ ] Create the GH Environments (`dev`, `uat`, `prod-import`), set reviewers, secrets, variables
- [ ] Smoke test: a workflow that only runs `activate_env.sh` and `orchestrate agents list` per environment

**Exit criteria:** `agents list` works from Actions for both tenants.

---

## 6. Phase 3: Branch protection and governance (Week 1-2)

| Branch | Protection |
|---|---|
| `dev` | PR required, 1 review, required status checks (Phase 4), no force-push |
| `uat` | PR required, 1-2 reviews, CODEOWNERS review, required checks, **only PRs from `dev` or `hotfix/*`** |
| `prod` | PR required, 2 reviews incl. prod approvers, required checks, linear history, only PRs from `uat` or `hotfix/*` |

- `CODEOWNERS`: scope per path, for example `agents/` goes to the agent owners and `connections/prod/` to the platform team.
- Enforce PR-title SemVer with a check (Phase 4).
- Nobody has direct write access to `uat` or `prod`. Break-glass is documented in Phase 9.

**Exit criteria:** a direct push to `uat` or `prod` is rejected.

---

## 7. Phase 4: CI, PR checks (Week 2-3)

One workflow, `.github/workflows/pr-checks.yml`, triggered on `pull_request` to `dev`, `uat` and `prod`. The jobs run in parallel and all are required status checks.

| Job | Tool (suggested) | Fails when |
|---|---|---|
| `pr-title` | `amannn/action-semantic-pull-request` or a regex | Title doesn't match `vX.Y.Z (type): desc` |
| `secrets-scan` | gitleaks | Any secret found |
| `dependency-scan` | pip-audit / Trivy on `requirements.txt` | High or critical CVE |
| `sast` | Semgrep or Bandit, plus ruff | High findings |
| `yaml-validate` | Schema and lint check on agents/connections, plus check that templates contain no literal secrets | Invalid file |
| `tool-unit-tests` | pytest | Test failures |
| `agent-eval-smoke` | `orchestrate evaluations quick-eval` (Phase 7) | Below threshold |

Skeleton:

```yaml
name: pr-checks
on:
  pull_request:
    branches: [dev, uat, prod]
permissions:
  contents: read
  pull-requests: read
jobs:
  secrets-scan:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        with: { fetch-depth: 0 }
      - uses: gitleaks/gitleaks-action@v2
  sast:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - run: pip install bandit ruff && bandit -r tools/ -ll && ruff check .
  # dependency-scan, yaml-validate, tool-unit-tests, pr-title ...
```

**Security note:** PR checks run on untrusted code. Use `pull_request` (not `pull_request_target`), and give the smoke-eval job only the **dev** credentials via its own Environment.

**Exit criteria:** a PR with a seeded fake secret, a vulnerable dependency, and a bad title is blocked.

---

## 8. Phase 5: CD, deploy on merge (Week 3-4)

### 8.1 Asset import order (`scripts/deploy_assets.sh`)

Order matters because of dependencies:

1. Connections (apps), then credentials from the resolved template
2. Knowledge bases (Milvus config). These are **tenant-scoped, so they hit draft and live immediately**
3. Python tools and flows
4. Toolkits (MCP), if used
5. Collaborator agents first, then supervisor agents

```bash
#!/usr/bin/env bash
set -euo pipefail
./scripts/resolve_connections.sh "$ENV_DIR"            # envsubst template -> resolved file
orchestrate connections import -f "connections/resolved.yaml"
for kb in knowledge/*.yaml;  do orchestrate knowledge-bases import -f "$kb"; done
for t in tools/*.py;         do orchestrate tools import -k python -f "$t" -r requirements.txt; done
for a in $(cat agents/ORDER); do orchestrate agents import -f "agents/$a.yaml"; done   # ORDER = dependency order
```

> Exact flags for each `import` and for connection credentials should be verified with `--help` for the pinned ADK version before coding. Tools listed in an agent's `tools:` section are also deployed automatically on agent import.

### 8.2 Workflows

| Workflow | Trigger | Environment | Steps |
|---|---|---|---|
| `deploy-dev.yml` | push to `dev` | `dev` | activate, deploy_assets, record version |
| `deploy-uat.yml` | push to `uat` | `uat` | activate, import to draft, **UAT eval on draft** (Phase 7), deploy to live only if it passes, record version |
| `deploy-prod-import.yml` | push to `prod` | `prod-import` | activate, deploy_assets, record version. **Does not set live** |

Common to all: `concurrency: { group: deploy-<env>, cancel-in-progress: false }` so deploys never overlap.

### 8.3 Selective promotion (deck: "PR specific assets")
- Default: whole-branch promotion (`dev` to `uat` PR).
- For a subset: branch off `uat`, use `git checkout dev -- agents/foo.yaml tools/bar.py`, and open the PR to `uat`.
- Document this in the README and give the PR template a "scope" checkbox.

### 8.4 Version recording
After each import, the job writes a deployment record (see Phase 10) containing the git SHA, tag or PR title version, environment, and the wxO agent version identifier retrieved from the tenant.

**Decided:** all pipeline environments use native frozen snapshots (ADK 2.17.0+, REST `agent-releases` API), with no version in the name.

**Open item:** the docs show no CLI command for releasing, listing or switching versions. The pipeline may need to call the REST API for those steps. Confirm in Roadmap M0.

**Exit criteria:** a merge to each branch updates only its tenant, and the assets are visible there.

---

## 9. Phase 6: Prod release, blue/green and rollback (Week 4) **PARKED**

> Not being built yet. Content below is a pre-decision draft and is **out of date**: blue and green are now expected to be two native frozen versions of the same agent, with cutover by switching the live environment's version through the REST API. Re-plan this phase before picking it up. See `ROADMAP.md` M7.

### 9.1 Mapping the deck's blue/green onto wxO
- **Blue** = the version currently live
- **Green** = the newly imported version (merge to `prod` creates it but it is not live)
- **Cutover** = a git release runs `orchestrate agents deploy`, which promotes draft to live
- **Rollback** = `orchestrate agents undeploy` (reverts live to the previous live state), or redeploying a prior tag

### 9.2 `release-prod.yml`

```yaml
name: release-prod
on:
  release:
    types: [published]
jobs:
  deploy-live:
    runs-on: ubuntu-latest
    environment: prod-release          # approval gate
    steps:
      - uses: actions/checkout@v4
        with: { ref: ${{ github.event.release.tag_name }} }
      - run: pip install ibm-watsonx-orchestrate==${{ vars.ADK_VERSION }}
      - run: ./scripts/activate_env.sh
      - run: orchestrate agents deploy --name "$AGENT_NAME"   # loop over agents in ORDER
      - run: ./scripts/post_deploy_check.sh                    # health/smoke chat against live
```

- Guard: the tag must point to a commit on `prod` that has already been imported successfully.
- `WXO_AGENT_DEPLOYMENT_TIMEOUT` (default 300s) can be raised for large agents.
- Post-deploy check: a short scripted conversation against live. On failure, the job runs the rollback step automatically and fails.

### 9.3 Rollback runbooks

| Scenario | Action |
|---|---|
| Bad release, caught immediately | Run `rollback-prod.yml` (manual dispatch) which calls `orchestrate agents undeploy --name X` |
| Need an earlier known-good version | Re-run the import from tag `vA.B.C` (workflow dispatch with a tag input) and then deploy |
| Bad KB change | Redeploy the previous KB config from git. **It affects draft and live immediately**, so treat KB changes as high risk and release them separately |
| Bad merge to `prod` branch, not yet released | `git revert` the merge via PR and re-import. Live is unaffected |

> Verify `undeploy` behavior in a lower tenant before relying on it. The docs describe it as reverting to the "previous live state".

**Exit criteria:** a rehearsed deploy followed by a rollback in UAT/Prod-like conditions, with timings recorded.

---

## 10. Phase 7: Agent evaluation gates (Week 3-5, in parallel)

| Stage | Command | Dataset | Gate |
|---|---|---|---|
| PR smoke | `orchestrate evaluations quick-eval -p evals/smoke -t tools/ -o results/` | Small, reference-less (Python tools only) | No schema mismatches or hallucinated tool calls |
| UAT eval | `orchestrate evaluations evaluate -c evals/uat/config.yaml` | Ground-truth dataset, `n_runs: 2-3` | Thresholds below |
| Optional | `orchestrate evaluations red-teaming plan/run` | Attack scenarios | No new failures vs baseline |


**Environment note:** per the docs, remote evaluations run only against **draft** environments. The UAT eval therefore runs after the draft import and before the live deploy, which makes it a real gate.


**Proposed thresholds** (calibrate on the pilot, don't treat as final): tool-call precision/recall, routing accuracy, `JourneySuccess`, and text match, each at or above the baseline minus a tolerance. Store the baseline in `evals/baseline.json` and compare in CI.

Notes:
- `quick-eval` only supports **Python tools** today.
- The `evaluate` config needs `auth_config.url` and `tenant_name` that match the env name used in `env add`.
- Upload `results/` as a workflow artifact and post a summary comment on the PR.
- Record datasets with `orchestrate evaluations generate` or by recording real chats, then review by hand.

**Exit criteria:** a deliberately degraded prompt fails the UAT gate, and the unchanged agent passes it.

---

## 11. Phase 8: Hotfix flow (Week 5)

```mermaid
flowchart LR
    P[prod branch] -->|branch| H[hotfix/desc]
    H -->|PR: Hotfix: desc| P
    P -->|merge: import to Prod| PT[Prod tenant]
    P -->|release| LIVE[deploy live]
    P -->|auto PR| U[uat]
    U -->|auto PR| D[dev]
```

1. Branch `hotfix/<desc>` from `prod`, PR title `Hotfix: <desc>`.
2. Reduced checks: secrets scan, SAST, smoke eval. The full eval is skipped (deck: "can bypass extensive checks & evals"). Implement this as a path in `pr-checks.yml` keyed on the base branch and title prefix.
3. Prod approvers merge, then the import runs, then a release deploys it.
4. `backmerge.yml` runs on push to `prod` when the commit came from a hotfix. It opens PRs `prod` to `uat` and `uat` to `dev`. A failed merge posts a conflict issue and **blocks the next promotion** until it is resolved.

**Exit criteria:** a rehearsed hotfix lands in prod and shows up on `dev` within one working day.

---

## 12. Phase 9: Audit, observability, operations (Week 5-6)

- **Audit trail:** git history plus PR approvals plus Actions logs. Add a `deployments.md` or JSON log (appended by the pipeline, or using GitHub's Deployments API) recording environment, SHA, version, actor, time, and eval result.
- **Notifications:** Slack or Teams on deploy, failure, release, rollback.
- **Drift detection:** a nightly job exports agents with `orchestrate agents export` from each tenant and diffs them against the branch. A diff opens an issue. This catches manual UI edits in UAT and prod.
- **Break-glass:** a documented, time-boxed admin bypass for prod, requiring a post-incident PR that reconciles git.
- **Key rotation:** a runbook per tenant API key, every 90 days.
- **Access:** developers keep UI and CLI access to Dev only. UAT and Prod are read-only for humans, where the tenant allows it.

---

## 13. Phase 10: Pilot, training, rollout (Week 6-8)

- [ ] Dry run end to end with the pilot use case: feature, PR, dev, uat, prod import (release and rollback joined in once Phase 6 is picked up)
- [ ] Developer guide: local ADK workflow, PR naming, selective promotion, hotfix
- [ ] Reusable template: convert the repo to a GitHub **template repo** and move the workflows to a **reusable workflow** repo so new use cases reuse them
- [ ] Onboard 2-3 more use cases, then collect feedback

---

## 14. Timeline

| Week | Work |
|---|---|
| 0 | Decisions, prerequisites (Phase 0) |
| 1 | Repo scaffold, environments and secrets, branch protection (Phases 1-3) |
| 2-3 | PR checks (Phase 4) |
| 3-4 | Deploy on merge (Phase 5) |
| - | Release, blue/green, rollback (Phase 6): **parked** |
| 3-5 | Evaluation gates (Phase 7) |
| 5 | Hotfix and back-merge (Phase 8) |
| 5-6 | Audit and operations (Phase 9) |
| 6-8 | Pilot, templating, rollout (Phase 10) |

Rough estimate: **6-8 weeks** for one platform engineer plus part-time support from a wxO developer and security.

---

## 15. Risks and mitigations

| Risk | Impact | Mitigation |
|---|---|---|
| Remote auth expires after 2h | Long jobs fail | Activate per job, keep jobs short |
| KBs are tenant-scoped, so a change hits live immediately | Unvetted change reaches users | Release KB changes separately and gate them with UAT eval |
| Only one live environment per tenant | No parallel live testing or canary | Accept this until Q1 2027 custom environments |
| Manual UI edits in UAT/Prod | Git and tenant drift | Drift job, restricted access |
| Eval flakiness (LLM judged) | False gate failures | `n_runs`, tolerance bands, a re-run policy |
| Secret leakage via PR from forks | Credential theft | `pull_request` only, no secrets for PR jobs except dev smoke eval, fork PRs disabled for private repos |
| ADK version drift | Pipeline breaks | Pin the ADK, upgrade through a PR |
| Version steps may need REST, not CLI | Extra pipeline code | Confirm in Roadmap M0 |
| `undeploy` semantics differ from assumption | Failed rollback | Rehearse when Phase 6 is picked up |
| Hotfix back-merge conflicts | Branches diverge | Auto PR plus blocking issue |
| Canary not possible on one live env | No gradual rollout | Documented gap, revisit with multi-live environments |

---

## 16. Open questions to confirm with the ADK or the wxO team

1. Is there a CLI path for releasing and switching native versions, or is REST required? (No CLI command found in the docs.)
2. Do native versions need to be enabled per tenant, and which ADK version is required (2.17.0 or later)?
3. Are service-account API keys supported on the SaaS tenants, and can they release and switch versions?
4. Exact commands for connection credentials in non-interactive mode, per environment (draft vs live).
5. Is `quick-eval` allowed against tools that call live connections, or does it need mocks?

---

## Appendix A: Single-tenant variant (deck slide 9)

Use when only one tenant is available.
- Same repo and branches.
- Asset names carry the environment: `agent_dev`, `agent_uat`, and no suffix for prod.
- Templating step rewrites names at deploy time (`sed` or a templating script), including collaborator references.
- Trade-offs: no hard isolation, connection and KB naming must also be suffixed, and eval and prod traffic share one tenant.
- Revisit when Q1 2027 custom environments arrive.

## Appendix B: Trunk-based variant (deck slide 8)

- One `main` branch, up to two environments (nonprod, prod).
- Environment-specific assets in folders (for example `connections/nonprod/`, `connections/prod/`).
- PR to `main` triggers checks, merge pushes to nonprod, a release pushes to prod and deploys.
- Hotfixes go through the full pipeline, with no back-merge needed.
- Pick this if the team wants a simpler pipeline and 2 environments are enough.

## Appendix C: Definition of done

- [ ] Protected flows run: PR check, merge deploy, hotfix (release deploy and rollback rehearsal are added when Phase 6 is picked up)
- [ ] Seeded secret, CVE, and bad-title PRs blocked
- [ ] Degraded agent fails the UAT eval gate
- [ ] No human has write access to UAT or prod branches or tenants outside break-glass
- [ ] Runbooks and the developer guide are published
- [ ] Pilot use case promoted to prod through the pipeline only
