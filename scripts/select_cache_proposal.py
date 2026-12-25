"""Select one unattempted draft from GitHub metadata, never from submitted code."""
import json
import re
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "creator-links"))
from stale_retry import retryable_attempts


def automatic_site(pr, repo_id):
    """Only the expected same-repository draft format can auto-publish."""
    head = pr.get("head") or {}
    match = re.fullmatch(r"cache-proposal/([a-z0-9]{1,32})/[0-9a-f]{64}", head.get("ref", ""))
    number = pr.get("number")
    if (pr.get("state") == "open" and pr.get("draft") is True
            and pr.get("base", {}).get("ref") == "main"
            and (head.get("repo") or {}).get("id") == repo_id
            and match and re.fullmatch(r"[0-9a-f]{40}", head.get("sha", ""))
            and type(number) is int and 1 <= number <= 9_999_999_999):
        return match[1]
    return None


def approved_writer_ids(permissions):
    # The repository owner may not be returned by the collaborators list for
    # an installation token. Use GitHub's effective per-user permission API.
    return {entry["user"]["id"] for entry in permissions
            if entry.get("permission") in ("admin", "write")
            and (entry.get("user") or {}).get("id") is not None}


def choose(pull_pages, run_pages, repo_id, approved_ids, base=None, jobs_by_id=None):
    runs = [run for page in run_pages for run in page["workflow_runs"]]
    if any(run["status"] != "completed" for run in runs):
        return None
    for pr in sorted((p for page in pull_pages for p in page), key=lambda p: p["number"]):
        site = automatic_site(pr, repo_id)
        if not site or (pr.get("user") or {}).get("id") not in approved_ids:
            continue
        number, sha = pr["number"], pr["head"]["sha"]
        if not retryable_attempts(f"Cache proposal #{number} @{sha} (publish)", runs, base, jobs_by_id or {}):
            continue
        return {"ref": "main", "inputs": {
            "pull_request": str(number), "commit": sha, "site": site, "publish": True,
        }}
    return None


if __name__ == "__main__":
    with open(sys.argv[1]) as f:
        pulls = json.load(f)
    with open(sys.argv[2]) as f:
        runs = json.load(f)
    with open(sys.argv[4]) as f:
        approved = approved_writer_ids(json.load(f))
    base = sys.argv[5] if len(sys.argv) > 5 else None
    jobs = json.load(open(sys.argv[6])) if len(sys.argv) > 6 else {}
    result = choose(pulls, runs, int(sys.argv[3]), approved, base, jobs)
    if result:
        print(json.dumps(result))
