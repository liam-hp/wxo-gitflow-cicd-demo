#!/usr/bin/env bash
# PLACEHOLDER: post-deploy hook. Runs after agents are imported and released.
# Add real steps here later (smoke tests, notifications, release tagging).
set -euo pipefail

ENVIRONMENT="${1:?usage: post-deploy.sh <env>}"
echo "[hook] post-deploy placeholder for '${ENVIRONMENT}': nothing to do yet."
