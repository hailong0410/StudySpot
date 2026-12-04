#!/usr/bin/env bash
# Executed on the GitHub Actions runner. Host identity must be pinned out of band.
set -euo pipefail
umask 077
ssh_files=$(mktemp -d)
trap 'rm -rf "$ssh_files"' EXIT
printf '%s\n' "${DEPLOY_KEY:?}" > "$ssh_files/key"
printf '%s\n' "${DEPLOY_KNOWN_HOSTS:?}" > "$ssh_files/known_hosts"
if [[ ! "$1" =~ ^ghcr\.io/hailong0410/studyspot@sha256:[0-9a-f]{64}$ ]] ||
   [[ ! "${DEPLOY_TARGET:?}" =~ ^[a-z_][a-z0-9_-]*@[A-Za-z0-9.-]+$ ]]; then
    echo "Invalid registry digest or SSH target." >&2
    exit 1
fi
ssh_options=(-F /dev/null -i "$ssh_files/key" -o IdentitiesOnly=yes -o BatchMode=yes
    -o StrictHostKeyChecking=yes -o "UserKnownHostsFile=$ssh_files/known_hosts")
if [[ -n "${REGISTRY_TOKEN:-}" ]]; then
    # Send the job-scoped registry credentials through SSH stdin, never as command arguments.
    target_environment=${DEPLOY_ENVIRONMENT:-staging}
    if [[ ! "${REGISTRY_USER:-}" =~ ^[A-Za-z0-9-]+(\[bot\])?$ ]] ||
       [[ "$target_environment" != staging && "$target_environment" != production ]]; then
        echo "Invalid registry username or deployment environment." >&2
        exit 1
    fi
    printf '%s\n' "$REGISTRY_USER" "$REGISTRY_TOKEN" |
        ssh "${ssh_options[@]}" "$DEPLOY_TARGET" "studyspot-$target_environment-deploy" "$1"
else
    ssh "${ssh_options[@]}" "$DEPLOY_TARGET" bash -s -- "$1" < scripts/deploy.sh
fi
