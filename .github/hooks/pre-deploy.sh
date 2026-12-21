#!/usr/bin/env bash
# PLACEHOLDER: pre-deploy hook. Runs before anything is pushed to the tenant.
# Add real checks here later (evals, tests, secret scanning, approvals).
# A non-zero exit code stops the deployment.
set -euo pipefail

ENVIRONMENT="${1:?usage: pre-deploy.sh <env>}"
echo "[hook] pre-deploy placeholder for '${ENVIRONMENT}': nothing to do yet."
