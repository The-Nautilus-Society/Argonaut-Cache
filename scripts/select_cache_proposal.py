"""Select one unattempted draft from GitHub metadata, never from submitted code."""
import json
import re
import sys


def choose(pull_pages, run_pages, repo_id):
    runs = [run for page in run_pages for run in page["workflow_runs"]]
    # Do not queue validation behind a still-running manual or automatic run.
    if any(run["status"] != "completed" for run in runs):
        return None
    attempted = {run["display_title"] for run in runs}
    for pr in sorted((p for page in pull_pages for p in page), key=lambda p: p["number"]):
        head = pr.get("head") or {}
        match = re.fullmatch(r"cache-proposal/([a-z0-9]{1,32})/[0-9a-f]{64}", head.get("ref", ""))
        sha = head.get("sha", "")
        number = pr["number"]
        if (pr.get("state") != "open" or not pr.get("draft")
                or pr.get("base", {}).get("ref") != "main"
                or (head.get("repo") or {}).get("id") != repo_id
                or not match or not re.fullmatch(r"[0-9a-f]{40}", sha)
                or type(number) is not int or not 1 <= number <= 9_999_999_999):
            continue
        if f"Cache proposal #{number} @{sha} (publish)" in attempted:
            continue
        return {"ref": "main", "inputs": {
            "pull_request": str(number), "commit": sha, "site": match[1], "publish": True,
        }}
    return None


if __name__ == "__main__":
    with open(sys.argv[1]) as f:
        pulls = json.load(f)
    with open(sys.argv[2]) as f:
        runs = json.load(f)
    result = choose(pulls, runs, int(sys.argv[3]))
    if result:
        print(json.dumps(result))
