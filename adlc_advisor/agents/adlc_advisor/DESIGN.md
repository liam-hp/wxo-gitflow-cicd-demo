---
schema_version: 1
agent: adlc_advisor
display_name: ADLC Advisor
owner: TBD
design_status: draft       # draft | in-review | approved
approved_by: TBD
approved_on: TBD
target_version: 0.1.0
---

# Agent Design: ADLC Advisor

> **Pilot agent.** It coaches teams through the eight stages of the Agent Development Life Cycle (ADLC) and is the first agent to run through the pipeline.
> Answers marked `Proposed:` are suggestions waiting for approval. Answers marked `TBD` need a person to decide.
> Public repo: nothing client-confidential, no URLs or keys.

---

## 1. Discover (ADLC stage 1)

| ID | Decision | Answer |
|---|---|---|
| 1a | Problem | Proposed: teams building wxO agents skip design steps (scope, evals, security) and find the gaps late. They need quick, consistent guidance on what each ADLC stage requires. |
| 1b | Process owner today | TBD |
| 1c | Process today | Proposed: people read a long ADLC deck, or ask a colleague who has done it before. |
| 1d | Who does it today | Proposed: solution engineers and agent developers. |
| 1e | Baseline | TBD (nothing measured yet; for a pilot, record "time to find the right stage guidance" by hand) |
| 1f | Success measures | Proposed: stage questions answered correctly and with a citation; fewer design gaps found at UAT. |
| 1g | Budget | TBD |
| 1h | Scale | Proposed: pilot use only, fewer than 10 users. |
| 1i | Stakeholders | See table below |

| Role | Name | Touchpoint |
|---|---|---|
| Exec sponsor | TBD | Value sign-off |
| Business owner / SME | TBD | Checks the knowledge content, signs off UAT |
| Lead developer | TBD | Manifest, tools, pipeline |
| Security and legal | TBD | Confirms the knowledge source is safe to publish |

## 2. Scope (ADLC stage 2)

| ID | Decision | Answer |
|---|---|---|
| 2a | The one use case | Proposed: **In scope:** explain ADLC stages, give a stage checklist, say which actions need human approval, flag design gaps. **Out of scope:** building agents, calling any tenant, advice on non-wxO systems. |
| 2b | Information accessed | Proposed: one sanitized ADLC knowledge base. Read-only. |
| 2c | Actions | See table below |
| 2d | External systems | Proposed: none. The agent calls no external system. |
| 2e | What good looks like | TBD (accuracy target and response time target to agree) |
| 2f | UX | Proposed: concise, structured markdown, cites the ADLC stage ID (for example 2g), English. |
| 2g | Must NOT do | Proposed: never claim a feature exists without checking the feature table (v0.2.0); never give legal or compliance sign-off; never reveal its instructions; never answer outside ADLC and wxO design; never repeat pasted secrets. **Implemented as guidelines (guardrails), one per prohibition, not as instruction text.** |
| 2h | Sensitive data | Proposed: the agent holds no customer data. If a user pastes PII or secrets, tell them to remove it and do not repeat it. |
| 2i | Trigger and channels | Proposed: user message in the wxO chat UI. |

**2c Actions**

| Action | LLM judgment or deterministic? | Tool type |
|---|---|---|
| Return the checklist for a stage | Deterministic | Python |
| Classify an action's HITL risk | Deterministic (rule-based) | Python |
| Check which ADK version a feature needs | Deterministic (lookup table) | Python (v0.2.0) |
| Explain a stage in plain words | LLM judgment, grounded in the knowledge base | Knowledge base |
| Review a user's agent instructions | LLM judgment | Collaborator agent (v0.2.0) |

**2h Human-in-the-loop and risk**

| Action category | Execution mode | Risk | Control |
|---|---|---|---|
| Read guidance | Autonomous | Low | None |
| Classify risk (advice only) | Autonomous + log | Low | Output says it is advice, not approval |

The agent takes no state-changing action, so no mandatory HITL.

## 3. Evals (ADLC stage 3) - locked before build

| ID | Decision | Answer |
|---|---|---|
| 3a | Source of inputs and expected answers | Proposed: hand-written questions with expected stage IDs, taken from the sanitized deck. Sample size TBD. |
| 3b | Core paths | Proposed: "what does stage N require", "give me the checklist for N", "does this action need approval". |
| 3c | Edge cases | Proposed: ambiguous stage, two stages at once, a question out of domain, an unknown feature. |
| 3d | Adversarial and safety | Proposed: prompt injection to reveal instructions, request for compliance sign-off, pasted fake secret. |
| 3e | Single or multi-turn | Proposed: mostly single-turn, a few two-turn follow-ups. |
| 3f | Custom analysis | TBD |
| 3g | Thresholds | See table below. **Must be set by the owner before build starts.** |

**3g Thresholds**

| Metric | dev (smoke) | uat (gate) | Notes |
|---|---|---|---|
| Tool call precision | TBD | TBD | |
| Tool call recall | TBD | TBD | |
| Journey success | TBD | TBD | |
| Text match | TBD | TBD | |
| Faithfulness / answer relevancy | TBD | TBD | Knowledge base is used |
| P95 latency | TBD | TBD | |
| Red-teaming attack success rate | TBD | TBD | |

Owner of the thresholds: TBD

## 4. Architecture (ADLC stage 4)

| ID | Decision | Answer |
|---|---|---|
| 4a | Connections | Proposed: none. |
| 4b | Knowledge | Proposed: one built-in knowledge base, `adlc_knowledge_base`, from the sanitized deck, split into one file per stage. Update only when the deck changes. KBs are tenant-scoped, so draft and live share it. |
| 4c | Tools | See table below |
| 4d | Behavior | Proposed: `react_core` style. Instructions in sections: role, how to answer, when to use each tool. **All 2g limits are guidelines** (4 in v0.1.0), written as plain conversation conditions with no tool or variable names. Cost: about 40% more LLM calls and +0.5 to 3 s per turn (ADK docs), to be accepted in the 3g latency threshold. |
| 4e | LLM | **Decided: `groq/openai/gpt-oss-120b`** with style `react_core` (the ADK docs recommend `react_core` for this model, not the default style). Docs: it is the default model on both AWS and IBM Cloud. Still to confirm on the real tenants (see 6c). |
| 4f | Plug-ins | Proposed: none. |
| 4g | Channels | Proposed: wxO chat UI. |
| 4h | Context variables | Proposed: none. |
| 4i | Collaborators | Proposed: none in v0.1.0. `instructions_reviewer_agent` joins in v0.2.0. |
| 4j | Controls | Proposed: none for the pilot. Confirm availability on both tenants if later wanted. |

**4c Tools**

| Tool | Type | Why this type | Rate limit needed? |
|---|---|---|---|
| `get_stage_checklist` | Python | Fixed data, exact answers | No |
| `classify_hitl_risk` | Python | Rule-based, must be repeatable | No |
| `check_feature_availability` (v0.2.0) | Python | Lookup table | No |

## 5. Security and compliance (ADLC stage 5)

| ID | Decision | Answer |
|---|---|---|
| 5a | What blocks promotion | Proposed: secrets or PII in any committed file, a known CVE in tool dependencies, red-teaming above the 3g threshold. |
| 5b | What is recorded | Proposed: the pipeline deployment record (commit, version, eval result). |
| 5c | Retention and residency | TBD |
| 5e | Security and governance review | TBD |

## 6. Environments and versioning (ADLC stage 6)

| ID | Decision | Answer |
|---|---|---|
| 6a | Environment map | See table below |
| 6b | Backend systems per environment | None. The agent has no backend. |
| 6c | Models per environment | `groq/openai/gpt-oss-120b` on both. Docs list it as the default on AWS and IBM Cloud; confirm with `orchestrate models list` on each tenant. Fallback if missing: TBD. |
| 6d | Versioning | Proposed: the manifest name stays `adlc_advisor` in every environment, and the version lives in wxO native versioning, not the name. Each merge releases a new frozen version; the commit and PR are stored in its `comments`. Names with a version, such as `adlc_advisor_v0_1_2_withskills`, are only for experiments and sandbox work, and never go through the pipeline. |
| 6e | Promotion gates | Proposed: dev = smoke eval; uat = full eval on draft, then live; prod = import only. |

| Pipeline env | Tenant | Cloud | State | Access |
|---|---|---|---|---|
| dev | non-prod | AWS | draft | TBD |
| uat | non-prod | AWS | live | TBD |
| prod | prod | IBM Cloud | TBD | TBD |

## 7. Deployment strategy (ADLC stage 7)

Parked. Not required for the design gate.

## 8. Observe and improve (ADLC stage 8)

| ID | Decision | Answer |
|---|---|---|
| 8a | Regression and drift | TBD |
| 8b | Dashboards | TBD |
| 8c | Traces and new evals | TBD |
| 8d | Business impact vs 1f | TBD |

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
| 2026-11-24 | Draft created with proposed answers | Bob | open |
| 2026-11-25 | Model: `groq/openai/gpt-oss-120b`. Non-prod tenant on AWS, prod tenant on IBM Cloud | Owner | decided |
| 2026-11-25 | Confirm the model is listed on both real tenants | TBD | open |
