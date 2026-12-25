"""Select an exact public draft for trusted-main validation or owner publication."""
import json
import sys
from stale_retry import retryable_attempts

from profile_proposal import OWNER_ID, BRANCH, SHA


def choose(pull_pages, run_pages, repo_id, approved_ids=(), base=None, jobs_by_id=None):
    runs = [run for page in run_pages for run in page["workflow_runs"]]
    if any(run["status"] != "completed" for run in runs):
        return None
    for pr in sorted((p for page in pull_pages for p in page), key=lambda p: p["number"]):
        head = pr.get("head") or {}
        number = pr.get("number")
        if (pr.get("state") != "open" or pr.get("draft") is not True
                or (pr.get("base") or {}).get("ref") != "main"
                or (head.get("repo") or {}).get("id") != repo_id
                or not BRANCH.fullmatch(head.get("ref", ""))
                or not SHA.fullmatch(head.get("sha", ""))
                or type(number) is not int or not 1 <= number <= 9_999_999_999):
            continue
        publish = (pr.get("user") or {}).get("id") in {OWNER_ID, *approved_ids}
        mode = "publish" if publish else "validate"
        sha = head["sha"]
        if not retryable_attempts(f"Creator profiles #{number} @{sha} ({mode})", runs, base, jobs_by_id or {}):
            continue
        return {"ref": "main", "inputs": {"pull_request": str(number), "commit": sha, "site": "creator-profiles", "publish": publish}}
    return None


if __name__ == "__main__":
    with open(sys.argv[1]) as f:
        pulls = json.load(f)
    with open(sys.argv[2]) as f:
        runs = json.load(f)
    with open(sys.argv[4]) as f:
        permissions = json.load(f)
    approved = {entry["user"]["id"] for entry in permissions
                if entry.get("permission") in ("admin", "write") and (entry.get("user") or {}).get("id") is not None}
    base = sys.argv[5] if len(sys.argv) > 5 else None
    jobs = json.load(open(sys.argv[6])) if len(sys.argv) > 6 else {}
    result = choose(pulls, runs, int(sys.argv[3]), approved, base, jobs)
    if result:
        print(json.dumps(result))
