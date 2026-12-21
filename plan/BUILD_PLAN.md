# Build Plan: Full ADLC Build

Status: **PLAN**. Nothing is built yet.
Read with `ROADMAP.md` (decisions, schedule, risks). Where they conflict, the roadmap wins.
Custom pipeline rules, including the design gate, are specified in `CUSTOM_RULES.md`.

## The rule

**No agent is built until its design file is approved.**
Every agent has `agents/<agent>/DESIGN.md`, created from `plan/templates/AGENT_DESIGN_TEMPLATE.md`. The pipeline enforces this (see Phase 2).

---

## Phases at a glance

| Phase | Name | ADLC stage | Output | Roadmap link |
|---|---|---|---|---|
| 0 | Foundations | 6 (environments) | Access to both tenants, repo, ADK pinned | M0, M2 |
| 1 | Agent design | 1, 2, 3, 4, 5, 6 | Approved `DESIGN.md` | new, gates M5 |
| 2 | Pipeline | 5, 6 | PR checks, deploy on merge, design gate check | M3, M4 |
| 3 | Build | 4, 9 | Agent, tools, knowledge base in git | M5 |
| 4 | Evaluate | 3, 5 | Datasets, thresholds, UAT gate | M6 |
| 5 | Promote | 6 | dev, uat, prod import through the pipeline | M4, M5 |
| 6 | Operate | 8 | Regression, drift, traces, hotfix | M8 |
| 7 | Release | 7 | **Parked** | M7 |

Phases 0 and 1 run in parallel. Phase 3 cannot start for an agent until Phase 1 is approved for it.

---

## Phase 0: Foundations

Do the roadmap M0 and M2 items. Short version:
- Which tenant is on AWS and which is on IBM Cloud
- One API key per tenant, and both auth types (`ibm_iam`, `mcsp`) activate non-interactively
- ADK 2.17.0 or later pinned
- Version REST calls proven on both clouds
- Public repo, `dev` / `uat` / `prod` branches, environment profiles

**Exit:** `orchestrate agents list` works against both tenants from the runner.

---

## Phase 1: Agent design (per agent)

Fill `agents/<agent>/DESIGN.md`. Sections follow the ADLC stages.

| Step | Design file section | What gets decided | Who signs |
|---|---|---|---|
| 1.1 | 1 Discover | Problem, baseline, KPIs, budget, scale, stakeholders | Business owner |
| 1.2 | 2 Scope | One use case, actions, prohibitions, HITL, channels | Business owner, security |
| 1.3 | 3 Evals | Examples, edge cases, red-team cases, **thresholds** | Business owner |
| 1.4 | 4 Architecture | Connections, knowledge, tools, behavior, LLM, plug-ins, collaborators, controls | Lead developer |
| 1.5 | 5 Security | Promotion blockers, audit, retention | Security |
| 1.6 | 6 Environments | Tenant map, models per tenant, versioning and tag mapping | Lead developer |

**Order matters:** evals (1.3) come before architecture (1.4). Thresholds are fixed before anyone designs the solution.

**Exit gate (design gate):**
- No `TBD` or `Proposed:` left in the file
- `design_status: approved`, with approver names and date
- Nothing client-confidential (public repo)

---

## Phase 2: Pipeline

Build the pipeline once. All agents use it.

| Step | What | Roadmap |
|---|---|---|
| 2.1 | PR checks: title, secrets scan, CVE scan, lint, YAML validation, tool unit tests | M3 |
| 2.2 | **Rules framework and the `design-gate` rule** (`CUSTOM_RULES.md`): a PR that changes an agent fails unless its `DESIGN.md` is approved and complete | M3 |
| 2.3 | Deploy scripts: connections, knowledge, tools, collaborators, then supervisors | M4 |
| 2.4 | Workflows: `deploy-dev`, `deploy-uat`, `deploy-prod-import` | M4 |
| 2.5 | Version step for uat and prod (REST), deployment record | M4 |

**Exit:** a PR with a fake secret, a vulnerable dependency, a bad title or an unapproved design is blocked.

---

## Phase 3: Build (per agent)

Starts only after the agent's design gate.

| Step | What | Comes from design section |
|---|---|---|
| 3.1 | Connections (no secrets in git) | 4a |
| 3.2 | Knowledge base source files and import | 4b |
| 3.3 | Tools and their unit tests | 4c, 2c |
| 3.4 | Collaborator agents | 4i |
| 3.5 | Supervisor manifest: instructions, guidelines, LLM, style | 4d, 4e, 2g |
| 3.6 | Plug-ins and controls, if the design calls for them | 4f, 4j |
| 3.7 | Optional: Bob skills and MCP servers to speed this up | ADLC tooling side note (not a stage) |

**Exit:** the agent imports cleanly to dev, and tool unit tests pass.

---

## Phase 4: Evaluate (per agent)

| Step | What | Comes from design section |
|---|---|---|
| 4.1 | Dataset: core paths, edge cases | 3a, 3b, 3c |
| 4.2 | Red-teaming cases | 3d |
| 4.3 | Multi-turn stories if needed | 3e |
| 4.4 | Baseline stored | 3g |
| 4.5 | Wire the PR smoke eval and the UAT gate | 3g, 6e |

Evals run against the **draft** state, so the UAT order is: import to draft, eval, then live only on pass.

**Exit:** a deliberately degraded agent fails UAT, and the unchanged agent passes.

---

## Phase 5: Promote

| Step | What |
|---|---|
| 5.1 | Merge to `dev`: import to draft, release a native version |
| 5.2 | Merge to `uat`: import to draft, eval, deploy live only if it passes, native frozen version |
| 5.3 | Merge to `prod`: import to the prod tenant as a native frozen version, **not live** |
| 5.4 | Deployment record: git tag mapped to native version label |

Making a prod version live is **parked** (Phase 7).

**Exit:** the pilot agent reaches the prod tenant through the pipeline only.

---

## Phase 6: Operate

| Step | What | Comes from design section |
|---|---|---|
| 6.1 | Scheduled regression runs and drift alerts | 8a |
| 6.2 | Trace export, PII removal, failures become new evals | 8c |
| 6.3 | Hotfix path and back-merge PRs | 6e |
| 6.4 | Business impact reviewed against the KPIs | 8d, 1f |

**Exit:** a simulated regression raises an alert, and a hotfix goes through.

---

## Phase 7: Release (parked)

Blue/green, canary and rollback. Not scheduled. See Roadmap M7.

---

## The pilot through these phases

The pilot is `adlc_advisor`. It runs every phase above, so it tests the process as well as the pipeline.

| Phase | Pilot work |
|---|---|
| 1 | Write `agents/adlc_advisor/DESIGN.md` |
| 3 | `v0.1.0`: knowledge base, `get_stage_checklist`, `classify_hitl_risk` |
| 3 | `v0.2.0`: `check_feature_availability`, `instructions_reviewer_agent` |
| 4 | Smoke and UAT datasets, thresholds |
| 5 | `v0.2.1` through dev, uat and prod import |
| 4 | `v0.3.0` with a degraded prompt, which UAT must block |

A new agent is added the same way: copy the template, get the design approved, then build.
