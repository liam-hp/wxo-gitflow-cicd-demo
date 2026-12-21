---
schema_version: 1
agent: TBD                 # ADK agent name without version, e.g. adlc_advisor
display_name: TBD          # clean name users see
owner: TBD
design_status: draft       # draft | in-review | approved
approved_by: TBD
approved_on: TBD
target_version: 0.1.0
---

# Agent Design: TBD

> **How to use this file**
> - One file per agent, at `agents/<agent>/DESIGN.md`. It is filled in **before any build starts**.
> - Every answer is one of: a **confirmed answer**, `Proposed: ...` (a suggestion waiting for approval), or `TBD` (open).
> - The design gate (section 9) passes only when **no `TBD` and no `Proposed:` remain** and every gate box is ticked.
> - This file is **checked by the pipeline**: the `design-gate` rule (`plan/CUSTOM_RULES.md`, checks DG-01 to DG-10) blocks any build change for this agent until the file is approved. Keep the front matter keys and the section 9 checkboxes in place, because the rule reads them.
> - Edit an approved design and you must set a new `approved_on` date, or the rule fails (DG-08).
> - Stage IDs (1a, 2g, ...) follow the ADLC overview deck. Stage 7 (deployment strategy) is parked and not needed here.
> - This repo is public: write nothing client-confidential, no real customer data, no URLs or keys.

---

## 1. Discover (ADLC stage 1)

| ID | Decision | Answer |
|---|---|---|
| 1a | What problem does the agent solve? | TBD |
| 1b | Who owns the process today? | TBD |
| 1c | How is the process done today? (steps, decision points) | TBD |
| 1d | Who does it today? (roles, personas) | TBD |
| 1e | Baseline before the agent: handle time, weekly volume, error rate, hours | TBD |
| 1f | How will success be measured? (target KPIs) | TBD |
| 1g | Budget: build cost and ongoing token envelope | TBD |
| 1h | Expected scale: users, concurrency, peak | TBD |
| 1i | Stakeholders (fill the table below) | TBD |

| Role | Name | Touchpoint |
|---|---|---|
| Exec sponsor | TBD | Budget, value sign-off |
| Business owner / SME | TBD | Process, golden dataset, UAT sign-off |
| Lead developer | TBD | Manifest, tools, pipeline |
| Security and legal | TBD | Data classification, risk tier |

## 2. Scope (ADLC stage 2)

| ID | Decision | Answer |
|---|---|---|
| 2a | The **one** use case. In scope / out of scope | TBD |
| 2b | Information the agent may access, and access level | TBD |
| 2c | Actions the agent takes (fill the table below) | TBD |
| 2d | External systems, their owners, how access is provisioned | TBD |
| 2e | What good looks like: accuracy and response time targets | TBD |
| 2f | UX: tone, structure, language | TBD |
| 2g | What the agent must **NOT** do | TBD |
| 2h | Sensitive data and guardrails (PII, secrets) | TBD |
| 2i | How it is triggered, and which channels | TBD |

**2c Actions**

| Action | LLM judgment or deterministic? | Tool type (Python, OpenAPI, MCP, Flow) |
|---|---|---|
| TBD | TBD | TBD |

**2h Human-in-the-loop (HITL) and risk**

| Action category | Execution mode (autonomous, autonomous + log, mandatory HITL) | Risk | Control |
|---|---|---|---|
| TBD | TBD | TBD | TBD |

## 3. Evals (ADLC stage 3) - locked before build

| ID | Decision | Answer |
|---|---|---|
| 3a | Source of real inputs and expected answers. Sample size agreed with the business owner | TBD |
| 3b | Core paths covered | TBD |
| 3c | Edge cases: ambiguous, incomplete, out of domain | TBD |
| 3d | Adversarial and safety cases (red-teaming) with expected responses | TBD |
| 3e | Single-turn or multi-turn? Simulated user stories needed? | TBD |
| 3f | Custom analysis needed beyond the built-in metrics (runs, traces, latency)? | TBD |
| 3g | Pass/fail thresholds (table below). Set **before** engineering begins | TBD |

Dataset location: `evals/<agent>/` (TBD until the repo exists).
Note: evaluations run against the **draft** state only. `quick-eval` covers Python tools only.

**3g Thresholds** (targets come from 2e)

| Metric | dev (smoke) | uat (gate) | Notes |
|---|---|---|---|
| Tool call precision | TBD | TBD | |
| Tool call recall | TBD | TBD | |
| Journey success | TBD | TBD | |
| Text match | TBD | TBD | |
| Faithfulness / answer relevancy (if RAG) | TBD | TBD | |
| P95 latency | TBD | TBD | |
| Red-teaming attack success rate | TBD | TBD | |

Owner of the thresholds: TBD

## 4. Architecture (ADLC stage 4)

| ID | Decision | Answer |
|---|---|---|
| 4a | Connections: system, auth kind, credential scope (team or member), who holds the credential, different per tenant? | TBD |
| 4b | Knowledge: sources, ingestion, update frequency, sensitive content, access control. Knowledge bases are **tenant-scoped**, so draft and live share them | TBD |
| 4c | Tools: kind and reason for each (fill the table below) | TBD |
| 4d | Behavior: agent style, instruction sections, LLM vs deterministic split, if-then guidelines | TBD |
| 4e | LLM selection and expectations (latency, accuracy) | TBD |
| 4f | Pre/post-invoke plug-ins needed? | TBD |
| 4g | Target channels (matches 2i) | TBD |
| 4h | Context variables passed in | TBD |
| 4i | Collaborator agents | TBD |
| 4j | Controls and guardrails bound to the agent, tools, models. Confirm availability on both tenants | TBD |

**4c Tools**

| Tool | Type | Why this type | Rate limit needed? |
|---|---|---|---|
| TBD | TBD | TBD | TBD |

## 5. Security and compliance (ADLC stage 5)

| ID | Decision | Answer |
|---|---|---|
| 5a | What blocks promotion: PII, dependency CVEs, exposed secrets, red-team failure. Thresholds | TBD |
| 5b | What must be recorded immutably (identity, logs, audit, HITL approvals) and where | TBD |
| 5c | Retention and residency by data type: traces, knowledge, logs | TBD |
| 5e | Security and governance review: who, when, evidence | TBD |

## 6. Environments and versioning (ADLC stage 6)

| ID | Decision | Answer |
|---|---|---|
| 6a | Environment map (table below): who has access to each | TBD |
| 6b | Backend systems per environment (mocks for dev) | TBD |
| 6c | Models available per environment/tenant and the fallback if one is missing | TBD |
| 6d | Versioning: name pattern in dev, display name, how git tag maps to the native version label in uat and prod | TBD |
| 6e | Promotion gates: eval profile per environment, smoke test, approvers | TBD |

| Pipeline env | Tenant | Cloud (AWS or IBM Cloud) | State | Access |
|---|---|---|---|---|
| dev | TBD | TBD | draft | TBD |
| uat | TBD | TBD | live | TBD |
| prod | TBD | TBD | TBD | TBD |

## 7. Deployment strategy (ADLC stage 7)

Parked. Not required for the design gate. See Roadmap M7.

## 8. Observe and improve (ADLC stage 8)

| ID | Decision | Answer |
|---|---|---|
| 8a | Regression schedule, drift tracking, read-only probes in prod, who is alerted | TBD |
| 8b | Dashboards reviewed (usage, ops, quality, risk) and by whom | TBD |
| 8c | Trace export, PII removal, how failures become new evals | TBD |
| 8d | How business impact is tracked against 1f | TBD |

## 9. Design gate

- [ ] No `TBD` or `Proposed:` left in sections 1 to 8
- [ ] 2g prohibitions documented
- [ ] 2h HITL and sensitive-data rules set
- [ ] 3g thresholds locked, with an owner
- [ ] 4b/4c: every knowledge source and tool justified
- [ ] 5a promotion blockers agreed
- [ ] 6c model availability confirmed on every tenant the agent deploys to
- [ ] 6d versioning and tag mapping agreed
- [ ] Contains nothing client-confidential (public repo)

| Approver | Role | Date |
|---|---|---|
| TBD | Business owner | TBD |
| TBD | Lead developer | TBD |
| TBD | Security / governance | TBD |

## 10. Decision log and open questions

| Date | Decision or question | Owner | Status |
|---|---|---|---|
| TBD | TBD | TBD | open |
