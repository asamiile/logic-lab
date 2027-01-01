"""Decide whether a pull request that adds one algorithm may be merged without a human.

  check    find the pull request, check its files by rule, and write them to review/ for Claude
  finish   merge when the rules, the tests and the review all agree; comment and tell Discord

It always runs from main, reads the pull request as data, and never executes its code.
"""

import ast
import base64
import json
import os
import re
import subprocess
import sys
import urllib.request
from pathlib import Path

REPO = os.environ.get("GITHUB_REPOSITORY", "")
WEBHOOK_URL = os.environ.get("DISCORD_WEBHOOK_URL", "")
MANIFEST = ".agents/art_manifest.json"
REQUIRED_CHECKS = {"lint", "test (3.11)", "test (3.12)"}
MAX_LINES = {"code": 400, "test": 250, "readme": 80}
ALLOWED_IMPORTS = set(
    "__future__ collections colorsys dataclasses enum functools heapq itertools logic_lab math "
    "numpy pathlib py5 pytest random scipy typing".split()
)
ALLOWED_SUBMODULES = re.compile(
    r"(logic_lab|scipy)\.|numpy\.(typing|random|linalg|fft)$|collections\.abc$"
)
BANNED_NAMES = set(
    "__builtins__ __import__ __loader__ breakpoint compile delattr eval exec getattr globals input "
    "locals open setattr vars".split()
)
BANNED_ATTRIBUTES = set(
    "_os chmod ctypeslib distutils dump f2py fromfile hardlink_to launch load load_bytes load_json load_library "
    "load_pickle load_strings load_xml memmap open read_bytes read_text rename replace_with rmdir "
    "run_path save_bytes save_json save_pickle save_strings savetxt symlink_to system tofile "
    "touch unlink write_bytes write_text".split()
)
# Standard modules are reachable through others (`pathlib.os`, `dataclasses.sys`), and
# `scipy.io` and `numpy.save` write files.
BANNED_MODULES = set(
    "asyncio builtins ctypes importlib inspect io marshal modules multiprocessing os pickle popen "
    "posix runpy shutil socket subprocess sys tempfile threading urllib".split()
)
BANNED_ATTRIBUTES |= {"save", "savez", "savez_compressed", "genfromtxt", "loadtxt"}
PRIVATE_TEXT = [
    (r"/Users/|/home/\w|C:\\\\Users", "a path on someone's computer"),
    (r"[\w.+-]+@[\w-]+\.[a-z]{2,}", "an email address"),
    (
        r"(?i)(api[_-]?key|secret|password|token)\s*[=:]\s*['\"]\w{8,}",
        "something like a credential",
    ),
]


def gh(*args: str) -> str:
    return subprocess.run(["gh", *args], check=True, capture_output=True, text=True).stdout


def api(path: str):
    return json.loads(gh("api", f"repos/{REPO}/{path}"))


def read_file(path: str, ref: str) -> str:
    """Return a file at a commit. The raw form also works for files above 1 MB."""
    data = api(f"contents/{path}?ref={ref}")
    if data.get("encoding") != "base64":
        data = api(f"git/blobs/{data['sha']}")
    return base64.b64decode(data["content"]).decode("utf-8")


def is_banned(name: str) -> bool:
    return name in BANNED_ATTRIBUTES or name.lstrip("_") in BANNED_MODULES


def code_problems(path: str, source: str) -> list[str]:
    """Allow drawing and arithmetic only: no files, network, processes or dynamic code."""
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError) as error:
        return [f"`{path}` cannot be parsed: {error}"]
    found = set()
    for node in ast.walk(tree):
        modules = []
        if isinstance(node, ast.Import):
            modules = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            modules = [node.module or ""] if not node.level else ["(relative import)"]
            found |= {f"uses `{a.name}`" for a in node.names if is_banned(a.name)}
        elif isinstance(node, ast.Name) and node.id in BANNED_NAMES:
            found.add(f"uses `{node.id}`")
        elif isinstance(node, ast.Attribute):
            if is_banned(node.attr) or node.attr.startswith("__"):
                found.add(f"uses `.{node.attr}`")
        found |= {
            f"imports `{m}`"
            for m in modules
            if (m not in ALLOWED_IMPORTS and not ALLOWED_SUBMODULES.match(m))
            or any(map(is_banned, m.split(".")))
        }
    return [f"`{path}` {item}" for item in sorted(found)]


def manifest_problems(before: dict, after: dict, expected_path: str) -> list[str]:
    """The manifest may gain exactly one well-described entry, and nothing else may change."""
    old = {entry["path"]: entry for entry in before["entries"]}
    added = [entry for entry in after["entries"] if entry["path"] not in old]
    kept = [entry for entry in after["entries"] if entry["path"] in old]
    rest_before = {k: v for k, v in before.items() if k != "entries"}
    rest_after = {k: v for k, v in after.items() if k != "entries"}
    if kept != before["entries"] or rest_before != rest_after:
        return [f"`{MANIFEST}` changes existing entries"]
    if [entry["path"] for entry in added] != [expected_path]:
        return [f"`{MANIFEST}` must gain exactly one entry, for `{expected_path}`"]
    entry, problems = added[0], []
    if entry.get("category") != expected_path.split("/")[0]:
        problems.append("the manifest `category` is not the domain folder")
    if len(entry.get("concepts", [])) < 4 or len(entry.get("good_for", [])) < 2:
        problems.append("the manifest entry needs at least 4 `concepts` and 2 `good_for`")
    if len(entry.get("visual_use", "")) < 40:
        problems.append("the manifest `visual_use` is too short")
    if entry.get("title", "").lower() in {e["title"].lower() for e in before["entries"]}:
        problems.append(f"the title `{entry['title']}` already exists")
    if any(e.get("visual_use") == entry.get("visual_use") for e in before["entries"]):
        problems.append("the manifest `visual_use` is the generated default")
    return problems


def find_problems(files: list[dict], texts: dict, before: dict, domains: set[str]) -> list[str]:
    """Check the changed files. ``texts`` maps each path to its new content."""
    changed = {f["filename"]: f["status"] for f in files}
    main = [re.fullmatch(r"src/logic_lab/(\w+)/(\w+)/\2\.py", path) for path in changed]
    main = [match for match in main if match]
    if len(main) != 1:
        return ["it must add exactly one `src/logic_lab/{domain}/{name}/{name}.py`"]
    domain, name = main[0].groups()
    folder, test = f"src/logic_lab/{domain}/{name}", f"tests/test_{name}.py"
    expected = {
        f"{folder}/{name}.py": "added",
        f"{folder}/README.md": "added",
        f"{folder}/__init__.py": "added",
        test: "added",
        MANIFEST: "modified",
    }
    problems = []
    if domain not in domains - {"mcp", "shared"}:
        problems.append(f"`{domain}` is not an existing domain")
    for path in sorted(changed.keys() - expected.keys()):
        problems.append(f"`{path}` is outside the files of one algorithm")
    for path, status in expected.items():
        if path not in changed:
            problems.append(f"`{path}` is missing")
        elif changed[path] != status:
            problems.append(f"`{path}` is {changed[path]}, expected {status}")
    if problems:
        return problems

    limits = {f"{folder}/{name}.py": "code", test: "test", f"{folder}/README.md": "readme"}
    for path, kind in limits.items():
        text = texts[path]
        if len(text.splitlines()) > MAX_LINES[kind] or len(text) > 200 * MAX_LINES[kind]:
            problems.append(f"`{path}` is longer than {MAX_LINES[kind]} lines")
        problems += [
            f"`{path}` contains {what}" for rx, what in PRIVATE_TEXT if re.search(rx, text)
        ]
        if path.endswith(".py"):
            problems += code_problems(path, text)
    if texts[f"{folder}/__init__.py"].strip():
        problems.append(f"`{folder}/__init__.py` must be empty")
    if len(re.findall(r"^\s*def test_\w+", texts[test], re.M)) < 2 or "assert" not in texts[test]:
        problems.append(f"`{test}` needs at least 2 tests with assertions")
    try:
        problems += manifest_problems(
            before, json.loads(texts[MANIFEST]), f"{domain}/{name}/{name}.py"
        )
    except (ValueError, KeyError, TypeError) as error:
        problems.append(f"`{MANIFEST}` is not valid: {error!r}")
    return problems


def find_pull_request() -> dict | None:
    """From the number given by hand, or from the commit that the finished test run belongs to."""
    if os.environ.get("PR_NUMBER"):
        return api(f"pulls/{int(os.environ['PR_NUMBER'])}")
    sha = os.environ["HEAD_SHA"]
    for pull in api(f"commits/{sha}/pulls"):
        if pull["state"] == "open" and pull["head"]["sha"] == sha:
            return api(f"pulls/{pull['number']}")
    return None


def output(**values: str) -> None:
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as out:
        for key, value in values.items():
            assert "\n" not in value
            out.write(f"{key}={value}\n")


def check() -> None:
    pull = find_pull_request()
    if not pull or pull["state"] != "open" or pull["draft"]:
        print("No open pull request for this run")
        return
    sha, problems = pull["head"]["sha"], []
    if (pull["head"]["repo"] or {}).get("full_name") != REPO or pull["base"]["ref"] != "main":
        problems.append("it must come from a branch of this repository and target `main`")
    if not re.match(r"feat: add \w", pull["title"]):
        problems.append("its title must start with `feat: add`, which the release notes use")
    if pull["mergeable"] is False:
        problems.append("it conflicts with `main`")
    runs = api(f"commits/{sha}/check-runs?per_page=100")["check_runs"]
    passed = {run["name"] for run in runs if run["conclusion"] == "success"}
    if missing := REQUIRED_CHECKS - passed:
        problems.append(f"these checks have not passed: {', '.join(sorted(missing))}")
    if pull["changed_files"] > 10:
        problems.append("it changes more than 10 files")
    if not problems:
        files = api(f"pulls/{pull['number']}/files?per_page=100")
        texts = {
            f["filename"]: read_file(f["filename"], sha) for f in files if f["status"] != "removed"
        }
        domains = {p.name for p in Path("src/logic_lab").iterdir() if p.is_dir()}
        before = json.loads(Path(MANIFEST).read_text(encoding="utf-8"))
        problems = find_problems(files, texts, before, domains)
        if not problems:
            known = {entry["path"] for entry in before["entries"]}
            entries = json.loads(texts.pop(MANIFEST))["entries"]
            texts["manifest_entry.json"] = json.dumps(
                [e for e in entries if e["path"] not in known][0], indent=2
            )
            for path, text in texts.items():
                target = Path("review") / Path(path).name
                target.parent.mkdir(exist_ok=True)
                target.write_text(text, encoding="utf-8")
    print("\n".join(problems) or "All rules passed")
    output(
        number=str(pull["number"]),
        sha=sha,
        ok=str(not problems).lower(),
        problems=json.dumps(problems),
    )


def notify(text: str) -> None:
    """Report to Discord, as monthly_update.py does."""
    if not WEBHOOK_URL:
        print("::warning::DISCORD_WEBHOOK_URL is not set; skipped the Discord notification")
        return
    # Discord rejects messages over 2000 characters.
    content = text if len(text) <= 1800 else text[:1800] + "..."
    body = {"content": content, "allowed_mentions": {"parse": []}}
    request = urllib.request.Request(
        WEBHOOK_URL,
        data=json.dumps(body).encode(),
        # Discord blocks urllib's default User-Agent.
        headers={"Content-Type": "application/json", "User-Agent": "auto-merge-algorithm"},
    )
    try:
        urllib.request.urlopen(request, timeout=30).close()
    except (OSError, ValueError) as error:
        # The exception text can contain the webhook URL, which is a secret.
        raise SystemExit(f"Discord notification failed: {type(error).__name__}") from None


def merge(number: str, title: str, sha: str) -> None:
    # --match-head-commit fails if something was pushed after the check.
    options = ["--squash", "--delete-branch", "--subject", f"{title} (#{number})", "--body", ""]
    gh("pr", "merge", number, "-R", REPO, *options, "--match-head-commit", sha)


def finish() -> None:
    run_url = f"https://github.com/{REPO}/actions/runs/{os.environ.get('GITHUB_RUN_ID', '')}"
    number, live = os.environ.get("NUMBER", ""), os.environ.get("LIVE") == "true"
    if not number:
        notify(
            f"❌ **{REPO}**: the automatic check of a new algorithm stopped\nDetails: <{run_url}>"
        )
        return
    problems = json.loads(os.environ.get("PROBLEMS") or "[]")
    review = json.loads(os.environ.get("REVIEW") or "{}")
    rules_ok = os.environ.get("RULES_OK") == "true" and not problems
    approved = rules_ok and review.get("approve") is True and not review.get("blocking_problems")
    if rules_ok and not review:
        problems = ["Claude's review did not finish (is `CLAUDE_CODE_OAUTH_TOKEN` set?)"]
    elif rules_ok and not approved:
        problems = review.get("blocking_problems") or ["Claude did not approve it"]

    title = api(f"pulls/{number}")["title"]
    merged = False
    if approved and live:
        try:
            merge(number, title, os.environ["SHA"])
            merged = True
        except subprocess.CalledProcessError as error:
            problems = [f"GitHub refused the merge: {(error.stderr or '').strip()[:300]}"]
    if merged:
        status = "✅ Merged automatically"
        try:
            # A merge made with the workflow's own token does not start other workflows.
            gh("workflow", "run", "release.yml", "-R", REPO, "--ref", "main")
        except subprocess.CalledProcessError:
            problems = ["The release workflow did not start; run **Release** by hand"]
    elif approved and not live:
        status = "☑️ Would be merged (dry run: `AUTO_MERGE_LIVE` is not `true`, or started by hand)"
    else:
        status = "⚠️ Not merged. Push a fix to try again, or merge it by hand"

    lines = [status, f"Rules: {'passed' if rules_ok else 'failed'}"]
    if review:
        verdict = "approved" if approved else "not approved"
        lines.append(f"Claude's review: {verdict}. {review.get('summary', '')}")
    lines += [f"- {problem}" for problem in problems]
    print("\n".join(lines))
    try:
        gh("pr", "comment", number, "-R", REPO, "--body", "\n\n".join(lines))
    finally:
        link = f"<https://github.com/{REPO}/pull/{number}>"
        notify("\n".join([f"**{REPO}** {title} {link}", *lines, f"Details: <{run_url}>"]))


if __name__ == "__main__":
    {"check": check, "finish": finish}[sys.argv[1]]()
