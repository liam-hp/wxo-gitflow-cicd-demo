# Custom Rules and Hooks

Status: **PLAN**. Nothing is built yet.
Read with `BUILD_PLAN.md` and `ROADMAP.md` (M3).

## The idea

The pipeline should let a team add its own rules without editing workflows.
A **rule** is a small check, defined in a file, that runs at one or more **hook points**.

The **design gate** is the first rule and the worked example below.
Any later rule uses the same pattern.

---

## 1. Hook points

| Hook point | Runs where | Enforced? | Use |
|---|---|---|---|
| `pre-commit` | Developer machine | No, can be skipped | Fast feedback |
| `pull_request` | GitHub Actions | **Yes**, as a required status check | Blocks the merge |
| `deploy` | Start of each deploy job | **Yes** | Re-checks the exact commit before anything touches a tenant |

Only `pull_request` and `deploy` are real enforcement. `pre-commit` is a convenience.

## 2. Rule definition

One file per rule in `rules/`, for example `rules/design-gate.yaml`.

| Field | Meaning |
|---|---|
| `id` | Unique, stable (`design-gate`) |
| `description` | One sentence |
| `applies_to` | Paths that trigger the rule, with exclusions |
| `runs_on` | One or more hook points |
| `severity` | `block` (fails the check) or `warn` (comment only) |
| `checks` | The list of checks, each with its own ID |
| `waiver` | How to bypass, who may approve, and where it is recorded |

The runner reads every file in `rules/`, works out which rules apply to the changed paths, and reports one result per check ID.
Adding a rule means adding a file. No workflow edit.

---

## 3. Worked example: the design gate

**Why this rule:** the ADLC says design before build. The rule turns that into something the pipeline can enforce.

### v1 (what gets built now)

One check, `DG-01`: a change touches `agents/<agent>/` but that folder has no `DESIGN.md`.

- **Trigger:** a change to anything under `agents/<agent>/` other than `DESIGN.md` itself.
- **Not checked:** what is inside the file. Content is not read in v1.
- **Severity:** `block`, on `pull_request` and `deploy`.
- **Output:** one line in the PR summary, pass or fail, naming the agent folder with no design.
- **The template** (`plan/templates/AGENT_DESIGN_TEMPLATE.md`) is what people copy to create `DESIGN.md`. It is never checked itself.

Deliberately small: it proves the framework end to end (rule file, runner, hook points, PR result) with the simplest real policy.

### Later (nonessential, not scheduled)

The checks below are optional depth. Each is a new check ID in the same rule file, with no workflow change.

| Check | Fails when | Why |
|---|---|---|
| `DG-01` exists | The agent folder has no `DESIGN.md` | Design comes first |
| `DG-02` front matter | Required keys are missing: `agent`, `display_name`, `owner`, `design_status`, `approved_by`, `approved_on` | Machine-readable header |
| `DG-03` name match | `agent` does not match the folder name or the manifest name | The design describes this agent |
| `DG-04` approved | `design_status` is not `approved` | Approval is explicit |
| `DG-05` complete | Any `TBD` or `Proposed:` is left in sections 1-8 | No open questions |
| `DG-06` gate ticked | Any box in section 9 is unticked | Gate items confirmed |
| `DG-07` approvers | The approver table has empty rows or `TBD` | Named sign-off |
| `DG-08` re-approval | `DESIGN.md` changed in the PR but `approved_on` did not | An edited design needs approval again |
| `DG-09` thresholds | Section 3g thresholds still empty | Evals are defined before build |
| `DG-10` no secrets | The file contains tenant URLs, keys or tokens (public repo) | Same scan as the secrets check, scoped to this file |

**Severity:** `block`, on `pull_request` and `deploy`. On `pre-commit` it only warns.

**Waiver:** a hotfix PR may bypass `DG-04` to `DG-07` with a label `design-waiver` plus a one-line reason in the PR. The waiver is written into the deployment record. `DG-10` can never be waived.

**Output:** a table in the PR summary showing each check as pass, fail or waived, with the line that failed.

**Fork PRs:** the rule only reads files and needs no secrets, so it is safe to run on pull requests from forks.

**Limit on a personal repo:** you are the only reviewer, so `approved_by` cannot be independently verified. The rule checks the field is filled in. Treat approval as a recorded declaration, not enforced separation of duties.

---

## 4. Other rules the same pattern fits

These are candidates only. None is decided.

| Rule ID | Trigger | Check |
|---|---|---|
| `version-name` | Agent manifest changes | Pipeline manifest name has no version suffix (`_vX_Y_Z` or similar). Experiments may carry one but never go through the pipeline |
| `pr-title` | Any PR | Title matches `vX.Y.Z (type): description` |
| `eval-before-uat` | Merge to `uat` | A dataset exists and thresholds are set for this agent |
| `model-available` | Manifest changes | The model named in the manifest is listed for every tenant in design section 6c |
| `prohibitions-covered` | Manifest changes | Each item in design 2g has a matching guideline in the manifest |
| `hitl-covered` | Tool changes | Every tool marked mandatory HITL in design 2h has an approval guideline |
| `no-prod-direct` | Any push to `prod` | Commit came from a merge of `uat`, not a direct push |

The last three link the design file to the build, so the design stays true as the agent changes.

---

## 5. Open decisions

1. ~~Rule runner language~~ **Decided: Python.**
2. Who may add a waiver label, given a one-person repo.
3. Whether `warn` rules should ever be promoted to `block` automatically after a trial period.

## 6. Build order

1. Rule file format and runner (M3).
2. `design-gate` rule with the single check `DG-01` (M3). `DG-02` to `DG-10` and the waiver are optional, later.
3. Run the runner at deploy start (M4).
4. Add the linking rules from section 4 once the pilot agent exists (M5).
