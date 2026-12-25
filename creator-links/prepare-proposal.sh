#!/usr/bin/env bash
# Run only from trusted main. Fetch the exact reviewed PR as data, never
# checkout, execute, source, or import code from the proposal.
set -euo pipefail
PR=$1
EXPECTED=$2
[[ "$PR" =~ ^[1-9][0-9]{0,9}$ && "$EXPECTED" =~ ^[0-9a-f]{40}$ ]]
prefix="$RUNNER_TEMP/creator-profile"
gh api "repos/$GITHUB_REPOSITORY/pulls/$PR" > "$prefix-pr.json"
jq -e --arg sha "$EXPECTED" --argjson repo "$GITHUB_REPOSITORY_ID" '
  .state == "open" and .head.sha == $sha and .base.ref == "main" and .base.repo.id == $repo
' "$prefix-pr.json" >/dev/null
gh api "repos/$GITHUB_REPOSITORY/compare/$(git rev-parse HEAD)...$EXPECTED" \
  --jq '{files: [.files[] | {filename,status}]}' > "$prefix-compare.json"
count=$(jq -er '.changed_files' "$prefix-pr.json")
jq -e --argjson count "$count" '(.files | length) == $count' "$prefix-compare.json" >/dev/null

# Public repo; no write credentials are available while reading candidate data.
# The partial fetch keeps unrelated candidate file contents out of the checkout.
depth=1
if [[ "${AUTO_PROFILE:-}" == publish ]]; then depth=2; fi
git fetch --no-tags --depth="$depth" --filter=blob:none origin "refs/pull/$PR/head"
[[ "$(git rev-parse FETCH_HEAD)" == "$EXPECTED" ]]

extract_data() {
  local path=$1 dest=$2 tree metadata name bytes
  tree=$(git ls-tree "$EXPECTED" -- "$path")
  IFS=$'\t' read -r metadata name <<< "$tree"
  [[ "$metadata" =~ ^100644\ blob\ [0-9a-f]{40}$ && "$name" == "$path" ]]
  bytes=$(git cat-file -s "$EXPECTED:$path")
  (( bytes <= 32 * 1024 * 1024 ))
  git cat-file blob "$EXPECTED:$path" > "$dest"
}

# Contribution PRs cannot change anything else. For old maintainers' direct
# snapshot PRs, validate only the proposed fixed JSON paths as data; no
# submitted validator code may execute, even when the PR edits a workflow.
if [[ "${3:-}" == "--validate-pr" ]] &&
   ! jq -e 'any(.files[]; .filename | startswith("creator-links/contributions/"))' "$prefix-compare.json" >/dev/null &&
   ! jq -e '.head.ref | startswith("creator-links/contribution-")' "$prefix-pr.json" >/dev/null; then
  for name in linked_accounts.json creator_profiles.json creator_profiles_v2.json creator_profiles_v3.json; do
    if jq -e --arg path "creator-links/$name" 'any(.files[]; .filename == $path)' "$prefix-compare.json" >/dev/null; then
      extract_data "creator-links/$name" "$prefix-$name"
      if [[ "$name" == linked_accounts.json ]]; then
        python3 creator-links/validate.py "$prefix-$name"
      else
        python3 creator-links/profiles.py "$prefix-$name"
      fi
    fi
  done
  exit 0
fi

auto_options=()
if [[ -n "${AUTO_PROFILE:-}" ]]; then auto_options+=(--automatic "$AUTO_PROFILE"); fi
if [[ "${AUTO_PROFILE:-}" == publish ]]; then
  author=$(jq -er '.user.id' "$prefix-pr.json")
  if [[ "$author" != 8496821 ]]; then
    login=$(jq -er '.user.login' "$prefix-pr.json")
    [[ "$login" =~ ^[A-Za-z0-9][A-Za-z0-9-]{0,38}$ ]]
    approved=$(gh api "repos/$GITHUB_REPOSITORY/collaborators/$login/permission" | jq -er --argjson id "$author" 'select(.user.id == $id and (.permission == "admin" or .permission == "write")) | .user.id')
    auto_options+=(--approved-writer-id "$approved")
  fi
fi
path=$(python3 creator-links/profile_proposal.py --metadata \
  "$prefix-pr.json" "$prefix-compare.json" "$EXPECTED" "$GITHUB_REPOSITORY_ID" "${auto_options[@]}")
extract_data "$path" "$prefix-proposal.json"
python3 creator-links/profile_proposal.py --blob "$prefix-proposal.json" "$path"
name_options=()
if [[ "${AUTO_PROFILE:-}" == publish ]]; then
  # A trusted writer-reviewed full export can change names only against its original
  # published profile baseline. Never let an older export undo newer names.
  if [[ "$(git ls-tree HEAD -- creator-links/creator_profiles.json)" == "$(git ls-tree "$EXPECTED^" -- creator-links/creator_profiles.json)" ]]; then
    name_options+=(--prefer-proposal-names)
  else
    name_options+=(--reject-name-conflicts)
  fi
elif [[ "${PREFER_PROPOSAL_NAMES:-false}" == true ]]; then
  name_options+=(--prefer-proposal-names)
fi
python3 creator-links/profiles.py creator-links/creator_profiles.json \
  --legacy creator-links/linked_accounts.json --compact-feed creator-links/creator_profiles_v2.json --social-feed creator-links/creator_profiles_v3.json --site-ids creator-links/site_ids.json \
  --merge "$prefix-proposal.json" --output "$prefix-published.json" \
  --legacy-output "$prefix-legacy.json" --compact-output "$prefix-v2.json" --social-output "$prefix-v3.json" "${name_options[@]}"
