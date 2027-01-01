"""Upgrade uv.lock, test it, commit it to main, and report to Discord.

Users of the package get the newest versions pyproject.toml allows, so this also
shows whether logic-lab still works for them. It never publishes a release.

  upgrade  upgrade uv.lock without installing anything
  check    install the new versions and run the tests, without access to secrets
  finish   commit uv.lock if the tests passed, and report; runs no third-party code
"""

import hashlib
import json
import os
import re
import subprocess
import sys
import urllib.request
from pathlib import Path

REPO = os.environ["GITHUB_REPOSITORY"]
DRY_RUN = os.environ.get("DRY_RUN") != "false"
WEBHOOK_URL = os.environ.get("DISCORD_WEBHOOK_URL", "")

BASE = "main"
# Keep in sync with test.yml.
LINT = [["ruff", "check", "src/", "tests/"], ["black", "--check", "src/", "tests/"]]
TEST = ["pytest", "tests/"]
CHECKS = [("3.11", [*LINT, TEST]), ("3.12", [TEST])]


class StepFailed(Exception):
    pass


def run(*args):
    result = subprocess.run(args, capture_output=True, text=True)
    print(f"$ {' '.join(args)}\n{result.stdout}{result.stderr}", flush=True)
    if result.returncode != 0:
        raise StepFailed(f"`{' '.join(args)}` failed")
    return result.stdout + result.stderr


def upgrade():
    """Upgrade uv.lock and return the changed packages, major updates first."""
    output = run("uv", "lock", "--upgrade")
    major, other = [], []
    for name, before, after in re.findall(r"^Updated (\S+) (v.+) -> (v.+)$", output, re.M):
        if before.split(".")[0] != after.split(".")[0]:
            major.append(f"{name} {before} -> {after} (major)")
        else:
            other.append(f"{name} {before} -> {after}")
    other += re.findall(r"^(?:Added|Removed) .+$", output, re.M)
    return major + other


def lock_digest():
    return hashlib.sha256(Path("uv.lock").read_bytes()).hexdigest()


def output(**values):
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as out:
        for key, value in values.items():
            assert "\n" not in value
            out.write(f"{key}={value}\n")


def run_checks():
    for python, commands in CHECKS:
        run("uv", "sync", "--locked", "--group", "dev", "--python", python)
        for command in commands:
            run("uv", "run", "--no-sync", *command)


def commit():
    run("git", "config", "user.name", "github-actions[bot]")
    run("git", "config", "user.email", "41898282+github-actions[bot]@users.noreply.github.com")
    run("git", "commit", "-m", "chore(deps): upgrade uv.lock", "--", "uv.lock")
    # Rejected if main has moved, so an untested combination is never pushed.
    run("git", "push", "origin", f"HEAD:{BASE}")


def open_prs():
    output = run(
        "gh", "pr", "list", "-R", REPO, "--state", "open", "--limit", "50",
        "--json", "number,title,url",
    )  # fmt: skip
    return [f"- [#{pr['number']}](<{pr['url']}>) {pr['title']}" for pr in json.loads(output)]


def notify(lines):
    report = "\n".join(lines)
    print(report)
    if not WEBHOOK_URL:
        print("::warning::DISCORD_WEBHOOK_URL is not set; skipped the Discord notification")
        return
    run_url = f"https://github.com/{REPO}/actions/runs/{os.environ.get('GITHUB_RUN_ID', '')}"
    # Discord rejects messages over 2000 characters.
    content = report if len(report) <= 1800 else report[:1800].rsplit("\n", 1)[0] + "\n..."
    body = {"content": f"{content}\nDetails: <{run_url}>", "allowed_mentions": {"parse": []}}
    request = urllib.request.Request(
        WEBHOOK_URL,
        data=json.dumps(body).encode(),
        # Discord blocks urllib's default User-Agent.
        headers={"Content-Type": "application/json", "User-Agent": "monthly-update"},
    )
    try:
        urllib.request.urlopen(request, timeout=30).close()
    except (OSError, ValueError) as error:
        # The exception text can contain the webhook URL, which is a secret.
        raise SystemExit(f"Discord notification failed: {type(error).__name__}") from None


def upgrade_step():
    base = run("git", "rev-parse", "HEAD").strip()
    output(base=base, changes=json.dumps(upgrade()), digest=lock_digest())


def check_step():
    try:
        run_checks()
    except StepFailed as failure:
        output(error=str(failure))
        raise SystemExit(1) from None


def finish():
    lines = [f"**{REPO} monthly update**" + (" (dry run, nothing changed)" if DRY_RUN else "")]
    changes, prs, error = json.loads(os.environ.get("CHANGES") or "null"), [], None
    result = os.environ.get("CHECK_RESULT")
    try:
        prs = open_prs()
        if changes is None:
            raise StepFailed("could not upgrade uv.lock")
        # uv sometimes only rewrites markers, which is not worth a commit.
        if not changes:
            lines.append("Dependencies: already up to date")
        elif result != "success":
            raise StepFailed(os.environ.get("CHECK_ERROR") or f"the tests ended with: {result}")
        elif lock_digest() != os.environ["DIGEST"]:
            raise StepFailed("uv.lock is not the file that was upgraded")
        else:
            if not DRY_RUN:
                commit()
            lines.append(f"{'Would commit' if DRY_RUN else 'Committed'} updates, tests passed")
    except StepFailed as failure:
        error = str(failure)
        lines.append(f"Failed, nothing committed: {error}")
        lines.append("If a test failed, users who install logic-lab now may hit the same problem.")
    except Exception as failure:
        lines.append(f"Failed: unexpected {type(failure).__name__}")
        raise
    finally:
        # The PRs come first so that a long list of updates never hides them.
        lines += [f"Needs manual review: {len(prs)}", *prs]
        changes = changes or []
        lines += [f"Changed packages: {len(changes)}", *(f"- {change}" for change in changes)]
        notify(lines)
    if error:
        raise SystemExit(1)


if __name__ == "__main__":
    {"upgrade": upgrade_step, "check": check_step, "finish": finish}[sys.argv[1]]()
