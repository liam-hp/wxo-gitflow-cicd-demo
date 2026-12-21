# Roadmap: wxO CI/CD and ADLC Advisor Pilot

Status: **PLAN, nothing implemented yet**
Companion docs: `CICD_IMPLEMENTATION_PLAN.md` (detailed phases), `design/CICD_POV_NOV.pptx` (source design)

---

## 1. Confirmed decisions

| # | Decision | Value |
|---|---|---|
| 1 | Branching | Git-flow: `dev`, `uat`, `prod` |
| 2 | Platform | watsonx Orchestrate **SaaS** |
| 3 | Environment topologies | **Both**: environments across tenants, and multiple environments inside one tenant |
| 4 | Tenants | Non-prod tenant (dev + UAT) on **AWS**, and prod tenant on **IBM Cloud** |
| 5 | Pilot use case | `adlc_advisor`: an agent that coaches teams through the eight ADLC stages |
| 6 | Pilot knowledge source | A **sanitized** ADLC deck (no client name, no on-prem release details) |
| 7 | Manifest linter tool | Not in v1. Ships later, as `v0.3.0` |
| 8 | Versioning | **Pipeline environments (dev, UAT, prod):** the agent name stays clean (`adlc_advisor`) and the version is a wxO native frozen snapshot (immutable, environments point to a version). **Experiments and sandbox only:** version in the name, for example `adlc_advisor_v0_1_2_withskills`. These never go through the pipeline |
| 9 | Release and blue/green | **Parked** (see M7 and section 6). Not being built yet |
| 10 | Git host | **Personal github.com account, public repo**, with GitHub Actions (the GitHub Enterprise instance does not support Actions). Limits in section 6 |
| 11 | SaaS flavor | **One tenant on AWS, one on IBM Cloud; the pipeline must support both.** Auth type is set per tenant in the profile: AWS = `mcsp`, IBM Cloud = `ibm_iam`. Which tenant is on which cloud is still open |
| 12 | Build approach | **Full ADLC build, design first.** Every agent needs an approved `agents/<agent>/DESIGN.md` (template: `plan/templates/AGENT_DESIGN_TEMPLATE.md`) before it is built. Phases are in `BUILD_PLAN.md` |


---

## 2. The central design choice: one pipeline, environment profiles

Both topologies run the **same workflows**. What differs is a small profile file per environment. The pipeline reads the profile, so no workflow is forked per topology.

```yaml
# config/environments/uat.yaml  (illustrative)
name: uat
branch: uat
github_environment: uat
tenant:
  env_name: nonprod              # ADK environment name used in `orchestrate env add`
  auth_type: mcsp                # non-prod is AWS. ibm_iam (IBM Cloud) | mcsp (AWS), passed as `--type`
  url_var: WXO_NONPROD_URL
  api_key_secret: WXO_NONPROD_API_KEY
isolation: draft-live            # tenant | draft-live | name-suffix
name_suffix: ""                  # e.g. "_uat" when isolation = name-suffix
deploy_live: true                # promote to live only AFTER the eval passes
eval_profile: full               # smoke | full | none (evals always run against the draft state)
```

| Isolation mechanism | How an environment is separated | Used for |
|---|---|---|
| `tenant` | Own tenant, own credentials | Prod vs non-prod |
| `draft-live` | Draft state = dev, Live state = UAT, in the same tenant | Dev vs UAT in the non-prod tenant |
| `name-suffix` | Assets carry the environment in the name (`agent_dev`, `agent_uat`, no suffix for prod) | Teams with only one tenant |

**Topology A, across tenants (target for this engagement)**

| Branch | Tenant | State |
|---|---|---|
| `dev` | Non-prod | Draft |
| `uat` | Non-prod | Live |
| `prod` | Prod | Draft (blue), then Live (green) on release |

Caveat: a UAT import overwrites the Dev draft in the shared non-prod tenant. Developers build locally with the ADK and treat the shared draft as scratch space.

**UAT job order (the docs say evals run only against draft environments):**
1. Import to **draft**
2. Run the UAT eval against the draft
3. Only if the eval passes, deploy to **live**

So the eval is a true gate: a failing agent never reaches live. The job runs as one unit under a concurrency lock.

**Topology B, one tenant, multiple environments**

| Branch | Tenant | Separation |
|---|---|---|
| `dev` | Single | `name-suffix` (`_dev`) |
| `uat` | Single | `name-suffix` (`_uat`) |
| `prod` | Single | No suffix |

A templating step rewrites names at deploy time. It must also rewrite **collaborator references, connection names and knowledge base names**, otherwise `agent_dev` would call the prod collaborator.

**Rule:** CI must deploy the pilot under both profiles, so neither topology can rot.

---

## 3. Milestones

Indicative durations, assuming one platform engineer plus part-time wxO developer and security. Week 1 starts the week of 30 Nov 2026. Add buffer for year-end holidays.

```mermaid
gantt
    dateFormat  YYYY-MM-DD
    axisFormat  W%W
    section Foundations
    M0 Decisions and access            :m0, 2026-11-30, 10d
    M1 Sanitized ADLC deck and KB      :m1, 2026-11-30, 10d
    section Pipeline
    M2 Repo, profiles, activation      :m2, after m0, 10d
    M3 PR checks                       :m3, after m2, 10d
    M4 Deploy on merge, both topologies:m4, after m3, 15d
    section Pilot agent
    M5 adlc_advisor v0.1 to v0.2       :m5, after m2, 20d
    section Quality and release
    M6 Evaluation gates                :m6, after m3, 15d
    M8 Hotfix and operations           :m8, after m4, 10d
    M9 Hardening and handover          :m9, after m8, 10d
```

### M0: Decisions and access (weeks 1-2)

- [x] Tenant clouds: non-prod = AWS, prod = IBM Cloud (confirmed by owner)
- [ ] Confirm tenant URLs and an **API key per tenant**. Docs: both flavors use Settings > API details > Generate API key. On **IBM Cloud** it redirects to IBM Cloud IAM to create the key; on **AWS** the key is generated in place, limited to **10 keys per tenant, not deletable** (IBM Support resets them). The docs describe no "service account". On IBM Cloud, check whether a Service ID key works
- [ ] Prove `env activate` works non-interactively for **both** auth types (`ibm_iam` and `mcsp`) from a runner
- [ ] Prove the version REST calls (release, switch) work on **both** clouds. The same call may behave differently per flavor
- [ ] Confirm which ADK version the tenants support; pin it. Native agent versioning needs **ADK 2.17.0 or later**
- [ ] Confirm native versioning works on the SaaS tenants (non-prod and prod). Docs (checked): no CLI command for versions; REST only (`POST /v1/orchestrate/agents/{id}/releases`, then `.../releases/{version}/environment/{env_id}`). The REST pages sit under "Developer Edition API" in the docs, so **test them against a real SaaS tenant**
- [ ] Spike: does the release response return the integer `version_label`? Can `semantic_version` or `version_name` (present on the list response) be set, so the git tag can live on the version? The release request only documents `environment_id` and `comments`; fallback is to put the git tag in `comments`
- [ ] Create the **public** personal github.com repo, then confirm Environments, secrets and branch protection work on it
- [ ] Public-repo hardening: fork PR workflows need approval, no secrets for fork PRs, tenant URLs and keys only in Environment variables and secrets (never in git)
- [ ] Secrets approach for v1: GitHub Environment secrets
- [ ] Confirm region and whether the runner can reach both tenants

**Exit:** `orchestrate agents list` succeeds against both tenants from a laptop.

### M1: Sanitized ADLC deck and KB (weeks 1-2, parallel)

- [x] Draft sanitized deck: `design/ADLC_Overview.pptx`
- [ ] Review: confirm nothing client-specific remains (names, example agent names, release numbers, on-prem sections)
- [ ] Convert to KB source files (one document per stage plus the CI/CD deck)
- [ ] Decide KB store: built-in vector store first, external Milvus later

**Exit:** reviewed deck approved as the only KB source.

### M2: Repo, environment profiles, activation (weeks 3-4)

- [ ] Repo from the pilot, branches `dev`, `uat`, `prod`
- [ ] `config/environments/*.yaml` for **both** topologies
- [ ] `scripts/activate_env.sh` (activate per job; remote auth expires after 2 hours)
- [ ] GitHub Environments: `dev`, `uat`, `prod-import` (`prod-release` is created when M7 is picked up)
- [ ] Branch protection and CODEOWNERS

**Exit:** a workflow lists agents in each environment using only its profile.

### M3: PR checks (weeks 5-6)

- [ ] **Custom rules framework:** one YAML file per rule in `rules/`, a runner that applies them at `pull_request` and `deploy` (spec: `CUSTOM_RULES.md`)
- [ ] **First rule, `design-gate`:** a PR that adds or changes an agent fails unless `agents/<agent>/DESIGN.md` has `design_status: approved` and no `TBD` or `Proposed:` left (checks DG-01 to DG-10)
- [ ] PR title check (`vX.Y.Z (feat): desc`)
- [ ] Secrets scan, dependency/CVE scan, SAST and lint, YAML validation, tool unit tests
- [ ] Smoke eval (`quick-eval`) wired in once M6 datasets exist

**Exit:** a PR with a fake secret, a vulnerable dependency and a bad title is blocked.

### M4: Deploy on merge, both topologies (weeks 6-9)

- [ ] `deploy_assets.sh`: connections, knowledge bases, tools, collaborators, then supervisors
- [ ] Name-suffix templating step (topology B), including references
- [ ] Workflows: `deploy-dev`, `deploy-uat`, `deploy-prod-import`, concurrency lock per environment
- [ ] Matrix test: the pilot deploys cleanly under **topology A and topology B**
- [ ] Deployment record written per run (SHA, version, environment, actor)

**Exit:** a merge to each branch updates only its environment, in both topologies.

### M5: Pilot agent `adlc_advisor` (weeks 5-8, parallel)

| Version | Content | Proves |
|---|---|---|
| `v0.1.0` | KB, `get_stage_checklist`, `classify_hitl_risk` | Full path dev to prod |
| `v0.2.0` | `check_feature_availability`, `instructions_reviewer_agent` (collaborator) | Import order, routing evals |
| `v0.2.1` | Prompt fix | Smoke eval passes |
| `v0.3.0` | `lint_agent_manifest` plus a **deliberately degraded prompt** | UAT gate blocks the PR |

**Before any build:** write and approve `agents/adlc_advisor/DESIGN.md` (BUILD_PLAN Phase 1). The pilot is the first agent through the design gate.

Assets:
- Supervisor `adlc_advisor`, collaborator `instructions_reviewer_agent`
- Tools: `get_stage_checklist`, `classify_hitl_risk`, `check_feature_availability`
- Knowledge base from the sanitized deck

**Exit:** v0.2.1 is deployed to dev and UAT in the non-prod tenant and answers all smoke cases.

**Version labels (to define in M0):** the agent name stays `adlc_advisor` in every pipeline environment. The platform assigns an integer version label to each frozen snapshot. The deployment record maps the git tag (`v0.2.0`) to the native label, for example `v0.2.0` = version 3.

### M6: Evaluation gates (weeks 6-9, parallel)

| Stage | Dataset | Gate |
|---|---|---|
| PR smoke | about 5 cases | No schema mismatch or hallucinated tool call |
| UAT | about 15 cases, 2-3 runs | Thresholds agreed with the owner |
| Optional | red-teaming plan | No new failures against baseline |

- [ ] Evals run against the **draft** state (docs: remote evals support draft only); `quick-eval` covers Python tools only
- [ ] Thresholds defined **before** the first UAT run, from the ADLC stage 3 rule
- [ ] Baseline stored in `evals/baseline.json`
- [ ] Results uploaded as artifacts and summarized on the PR

**Exit:** the degraded `v0.3.0` fails UAT, and an unchanged agent passes.

### M7: Release, blue/green, rollback (PARKED, not scheduled)

Not being built yet. When picked up, release uses native frozen snapshot versions: blue and green are two versions of the same agent, and cutover is switching which version the live environment points to. Revisit when production release becomes a priority.

Scope when it is picked up:
- [ ] Merge to `prod` imports the new version but does not set it live
- [ ] Release workflow deploys it (approval on `prod-release`)
- [ ] Post-deploy smoke chat; automatic rollback on failure
- [ ] Rollback runbook rehearsed and timed
- [ ] Cutover and rollback mechanism confirmed: switch the live environment between versions, or deploy and undeploy

**Exit:** rehearsed deploy followed by rollback, with timings recorded.

### M8: Hotfix and operations (weeks 10-11)

- [ ] `Hotfix:` path with reduced checks, then automatic back-merge PRs (`prod` to `uat` to `dev`). The release step stays parked with M7
- [ ] Drift job: nightly `agents export` per environment, diffed against git
- [ ] Notifications, break-glass procedure, API key rotation runbook

**Exit:** a rehearsed hotfix reaches `dev` within one working day.

### M9: Hardening and handover (weeks 12-13)

- [ ] Developer guide and runbooks
- [ ] Template repository plus reusable workflows
- [ ] Onboard one more use case against the template
- [ ] Retrospective and next-quarter plan

**Exit:** a second team deploys through the pipeline without help.

### Later (deprioritized, not scheduled)

Nice to have. None of these blocks a milestone.

- [ ] **Guideline cost spike:** the docs do not say whether the guideline matching step is one call or one per guideline, or whether calls run in parallel. They say only that matching adds a separate LLM call per turn (about 40% more calls, +0.5 to 3 s). On a real tenant, compare `adlc_advisor` latency with 1 guideline against 4. Use the result to set the P95 latency threshold in design 3g. Until then the design file states the docs' numbers and nothing more.
- [ ] Optional design-gate checks `DG-02` to `DG-10` and the design waiver (see `CUSTOM_RULES.md`)

---

## 4. Platform horizon (planned wxO capabilities)

These come from the CI/CD design deck and are **planned, not available today**. The pipeline is built so each can replace a workaround.

| Planned capability | What it replaces | Roadmap action |
|---|---|---|
| Custom named environments inside one tenant | Name-suffix templating (topology B) | Switch the profile's `isolation` to the native mechanism, delete the templating step |
| Multiple deployable (live) environments with their own endpoints | Single live environment, so no canary | Add a `live_canary` profile; enable canary and A/B |
| Versioning for tools, MCP servers and skills | Pinning tools by git SHA and name | Bind agents to specific tool versions |
| Draft versions (editable forks of a version) | One shared draft per tenant | Parallel optimizations without overwriting |
| Git UI integration, cross-tenant asset view, managed deployment | Scripts and workflows | Re-evaluate whether to keep custom workflows |

**Checkpoint:** review the platform release notes at the start of Q1 2027, then decide which workarounds to retire. Do not build against these until they ship.

---

## 5. Success measures

| Measure | Target |
|---|---|
| Deploys that go through the pipeline | 100% (no manual imports to UAT or prod) |
| Time from merged PR to UAT eval result | Under 30 minutes (tune after M6) |
| Rollback time | Parked with M7 |
| Seeded bad PRs blocked | 100% |
| Both topologies deploy the pilot in CI | Every merge |
| Drift detected and fixed | Within one day |

---

## 6. Risks and open items

| Item | Impact | Action | Milestone |
|---|---|---|---|
| Native version numbers differ per environment | The same git tag gets a different integer label in each tenant | Record the git tag and the native version number per environment in the deployment record | M4 |
| Native versioning availability | Needs ADK 2.17.0+ and tenant support | Confirm in M0. Fallback: version in the name everywhere (reverses decision 8) | M0 |
| Blue/green traffic switch | No documented platform traffic split | Parked with M7. Options: channel or app cutover, or native deploy and undeploy | Parked |
| Shared non-prod tenant (dev and UAT) | UAT deploy overwrites Dev draft | Local builds, one UAT job, document it | M2 |
| Name-suffix reference rewrites | Dev agent calls prod collaborator | Template test that fails on any unsuffixed reference | M4 |
| Knowledge bases are tenant-scoped | A KB change hits live immediately | Release KB changes on their own, gate with UAT eval | M5 |
| Eval flakiness | False gate failures | `n_runs`, tolerance bands, re-run policy | M6 |
| API key sprawl | Credential leak | One key per tenant, rotation runbook | M8 |
| Sanitization misses something | Client data in a shareable KB | Reviewer sign-off in M1 | M1 |
| **Public repo (decided)**: everything committed is world-readable | Client data, tenant URLs, internal names or real eval transcripts could leak | Only sanitized content in git (deck, KB source, prompts, eval data). Tenant URLs and keys live only in Environment variables and secrets. Secrets scan is a required PR check from day one | M0 |
| Public repo accepts fork PRs | A stranger's PR could run workflows | Require approval for outside contributors, `pull_request` only (never `pull_request_target`), no secrets in PR jobs | M3 |
| Personal account has no org features (docs): no push restrictions, no bypass lists, no teams | Cannot enforce who may push; the owner can bypass unless "Do not allow bypassing" is on | Enable "do not allow bypassing" on `dev`, `uat`, `prod`. Treat team RBAC as a demo, not enforcement | M2 |
| One person owns the repo | "Required reviewers" and CODEOWNERS approvals are self-approval; "prevent self-review" would block you | Demo with a second GitHub account as reviewer, or relax self-review. Say so when presenting | M2 |
| Tenant API keys held in a personal GitHub account | Work credentials outside corporate control | Use a sandbox tenant only, short-lived keys, and check your company policy before storing any key | M0 |

**Open questions**
1. ~~Which SaaS flavor?~~ Answered: one AWS, one IBM Cloud. Still open: which tenant is which, who owns each CI API key, and does an IBM Cloud Service ID key work?
2. ~~Which GitHub, and public or private?~~ Answered: personal github.com, public.
3. Who approves `prod-import`? (`prod-release` approver is parked with M7.)
4. What are the UAT eval thresholds? Owner and date.
