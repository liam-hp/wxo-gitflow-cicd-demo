#!/usr/bin/env python3
"""PR checks that run before merge, so a bad PR fails here and not in the deploy run.

1. Branch order: `test` only takes PRs from `dev`, and `main` only from `test`.
2. PR title: when the PR changes `assets/` (the same condition that triggers a deploy),
   the title must be valid for the target environment. The rules are deploy.py's own.

Inputs (env vars): BASE_REF, HEAD_REF, HEAD_REPO, REPO, BASE_SHA, HEAD_SHA, PR_TITLE
"""
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import deploy  # noqa: E402  (reuses parse_title and check_title)

BASE_TO_ENV = {"dev": "dev", "test": "test", "main": "prod"}
SOURCE_FOR = {"test": "dev", "main": "test"}  # target branch -> the only allowed source branch


def changed_assets(base_sha, head_sha):
    out = subprocess.run(["git", "diff", "--name-only", f"{base_sha}...{head_sha}"],
                         check=True, capture_output=True, text=True).stdout
    return [f for f in out.splitlines() if f.startswith(f"{deploy.ASSETS}/")]


def main():
    base, head = deploy.env_var("BASE_REF"), deploy.env_var("HEAD_REF")
    env_name = BASE_TO_ENV.get(base)
    if not env_name:
        deploy.log(f"Target branch '{base}' is not a deploy branch: nothing to check.")
        return

    required = SOURCE_FOR.get(base)
    if required:
        if deploy.env_var("HEAD_REPO") != deploy.env_var("REPO") or head != required:
            deploy.die(f"PRs into '{base}' must come from '{required}', not '{head}'. "
                       "The flow is dev -> test -> main.")
        deploy.log(f"Branch order OK: {head} -> {base}")

    files = changed_assets(deploy.env_var("BASE_SHA", True), deploy.env_var("HEAD_SHA", True))
    if not files:
        deploy.log(f"No changes under {deploy.ASSETS}/: this PR deploys nothing, title not checked.")
        return
    pr = deploy.parse_title(deploy.env_var("PR_TITLE"))
    deploy.check_title(env_name, pr)
    deploy.log(f"PR title OK for {env_name}: type={pr['type']} version={pr['version']} "
               f"label={pr['label'] or '-'} ({len(files)} file(s) under {deploy.ASSETS}/)")


if __name__ == "__main__":
    main()
