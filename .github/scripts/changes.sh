#!/usr/bin/env bash
# Decide whether a change needs the whole pipeline or only touches documentation.
#
# A change that only touches docs/, Markdown files or the licence cannot break the build, so the
# heavy jobs are skipped. A skipped job still counts as passed for the required checks of the
# protected branch, and every other kind of file (including the workflow itself) runs everything.
# When no base commit can be found, the answer is always "run everything".
#
# A pull request is compared with its base. A push is compared with the newest commit of the branch that has passed
# this workflow, and not with the commit before the push: the run of that one may have failed, or may have been replaced
# while it waited, and then a documentation change on top of it would turn the branch green with code that was
# never tested.
set -euo pipefail

event="${GITHUB_EVENT_NAME:-}"
base=""

if [ "$event" = "pull_request" ]; then
  base="${PR_BASE_SHA:-}"
elif [ "$event" = "push" ]; then
  base="$(gh api -X GET "repos/${GITHUB_REPOSITORY}/actions/workflows/ci-cd.yml/runs" \
    -f branch="$GITHUB_REF_NAME" -f event=push -f status=success -f per_page=1 \
    --jq '.workflow_runs[0].head_sha // ""' || true)"
fi

# After a forced push the old commit is not an ancestor any more, and says nothing about this one.
if [ -z "$base" ] || ! git merge-base "$base" HEAD >/dev/null 2>&1 ||
  { [ "$event" = "push" ] && ! git merge-base --is-ancestor "$base" HEAD; }; then
  echo "No base commit to compare with, so the full pipeline runs."
  echo "code=true" >> "$GITHUB_OUTPUT"
  exit 0
fi

files="$(git diff --name-only "$base" HEAD)"
echo "Changed files compared with ${base:0:7}:"
echo "$files"

code=false
while IFS= read -r file; do
  [ -z "$file" ] && continue
  case "$file" in
    docs/*|*.md|LICENSE) ;;
    gitops/envs/*/values.yaml)
      # A promotion changes only the two image tags. That is a deployment decision and not a change of the code: the
      # images of that commit already exist, so it must not build them again, and it must not start another promotion.
      # Any other line of the file (a setting of the environment) is a real change and runs everything.
      other="$(git diff -U0 "$base" HEAD -- "$file" | grep -E '^[+-]' | grep -vE '^(\+\+\+|---)' | grep -vE '^[+-]    tag: ' || true)"
      if [ -n "$other" ]; then code=true; fi
      ;;
    *) code=true ;;
  esac
done <<< "$files"

echo "code=$code" >> "$GITHUB_OUTPUT"
echo "Decision: code=$code"
