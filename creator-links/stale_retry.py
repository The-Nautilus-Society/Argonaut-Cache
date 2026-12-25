"""Only retry a trusted, bounded stale-main publication; never reuse validation."""
import re

SHA = re.compile(r"[0-9a-f]{40}")
MARKER = "Confirm stale-main retry eligibility"
PUBLISH_STEPS = {
    "Cache proposal": "Publish only if the validated base is still the tip",
    "Creator profiles": "Publish only if both exact baseline and reviewed PR head still match",
}


def stale_publish_failure(job, step_name):
    if job.get("conclusion") != "failure":
        return False
    steps = job.get("steps", [])
    for i, step in enumerate(steps):
        if step.get("name") != step_name or step.get("conclusion") != "failure":
            continue
        # A setup, validation or token failure must never become a retry.
        if any(item.get("conclusion") != "success" for item in steps[:i]):
            return False
        markers = [item for item in steps if item.get("name") == MARKER]
        if markers:
            return any(item.get("conclusion") == "success" for item in markers)
        # Legacy workflows lacked the marker. A failed final publication
        # step plus an advanced main permits one fresh bounded revalidation;
        # never retry earlier validation/token failures or unchanged main.
        return all(item.get("conclusion") in ("success", "skipped")
                   for item in steps[i + 1:])
    return False


def retryable_attempts(title, runs, base, jobs_by_id):
    attempts = [run for run in runs if run.get("display_title") == title]
    if not attempts:
        return True
    if (not SHA.fullmatch(base or "") or len(attempts) >= 3
            or not title.endswith(" (publish)")):
        return False
    seen = set()
    for run in attempts:
        old = run.get("head_sha", "")
        if (run.get("conclusion") != "failure" or run.get("run_attempt") != 1
                or run.get("event") != "workflow_dispatch" or run.get("head_branch") != "main"
                or not SHA.fullmatch(old) or old == base or old in seen):
            return False
        seen.add(old)
        jobs = jobs_by_id.get(str(run.get("id")), [])
        step_name = PUBLISH_STEPS[title.split(" #", 1)[0]]
        if not any(stale_publish_failure(job, step_name) for job in jobs):
            return False
    return True
