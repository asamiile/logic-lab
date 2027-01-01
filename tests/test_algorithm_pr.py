"""Tests for the rules that decide whether an algorithm may be merged automatically."""

import copy
import importlib.util
import json
import subprocess
from pathlib import Path

import pytest

MODULE_PATH = Path(__file__).resolve().parents[1] / ".github" / "scripts" / "algorithm_pr.py"
spec = importlib.util.spec_from_file_location("algorithm_pr", MODULE_PATH)
assert spec and spec.loader
rules = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rules)

FOLDER = "src/logic_lab/physics/new_wave"
CODE, TEST = f"{FOLDER}/new_wave.py", "tests/test_new_wave.py"
OLD_ENTRY = {"path": "physics/old/old.py", "title": "Old", "visual_use": "Something else entirely."}
NEW_ENTRY = {
    "path": "physics/new_wave/new_wave.py",
    "title": "New Wave",
    "category": "physics",
    "concepts": ["wave", "interference", "dispersion", "phase"],
    "visual_use": "Use for slow interference patterns that drift across the whole canvas.",
    "good_for": ["water", "fields"],
}
BEFORE = {"schema_version": 1, "entries": [OLD_ENTRY]}


@pytest.fixture
def pull():
    """A pull request that passes: (statuses by path, new text by path)."""
    statuses = {
        CODE: "added",
        f"{FOLDER}/README.md": "added",
        f"{FOLDER}/__init__.py": "added",
        TEST: "added",
        rules.MANIFEST: "modified",
    }
    texts = {
        CODE: "from pathlib import Path\nimport numpy as np\nimport py5\n\nOUT = Path(__file__).parent\nOUT.mkdir()\n",
        f"{FOLDER}/README.md": "# New Wave\n",
        f"{FOLDER}/__init__.py": "",
        TEST: "def test_a():\n    assert 1\n\n\ndef test_b():\n    assert 2\n",
        rules.MANIFEST: json.dumps({"schema_version": 1, "entries": [OLD_ENTRY, NEW_ENTRY]}),
    }
    return statuses, texts


def problems(pull) -> str:
    statuses, texts = pull
    files = [{"filename": path, "status": status} for path, status in statuses.items()]
    return "\n".join(rules.find_problems(files, texts, BEFORE, {"physics", "shared", "mcp"}))


def test_a_complete_algorithm_passes(pull) -> None:
    assert problems(pull) == ""


@pytest.mark.parametrize(
    "path", [".github/workflows/test.yml", "pyproject.toml", "AGENTS.md", "src/logic_lab/mcp/x.py"]
)
def test_other_files_are_rejected(pull, path) -> None:
    pull[0][path] = "modified"
    assert "outside the files of one algorithm" in problems(pull)


def test_a_second_algorithm_or_missing_file_is_rejected(pull) -> None:
    pull[0]["src/logic_lab/physics/b/b.py"] = "added"
    assert "exactly one" in problems(pull)
    del pull[0]["src/logic_lab/physics/b/b.py"], pull[0][TEST]
    assert f"`{TEST}` is missing" in problems(pull)


def test_changing_an_existing_algorithm_is_rejected(pull) -> None:
    pull[0][CODE] = "modified"
    assert "expected added" in problems(pull)


@pytest.mark.parametrize(
    "line",
    [
        "import os",
        "import subprocess",
        "import urllib.request",
        "import numpy.f2py",
        "from numpy import load",
        "from . import other",
        "open('x')",
        "eval('1')",
        "__import__('os')",
        "getattr(np, 'lo' + 'ad')",
        "np.load('x.npy')",
        "Path('x').write_text('y')",
        "Path('x').unlink()",
        "().__class__.__bases__",
        "__builtins__['eval']('1')",
        "py5.launch('x')",
    ],
)
@pytest.mark.parametrize("path", [CODE, TEST])
def test_code_that_reaches_outside_is_rejected(pull, path, line) -> None:
    pull[1][path] += line + "\n"
    assert path in problems(pull)


@pytest.mark.parametrize(
    "text", ["/Users/someone/x", "someone@example.com", "API_KEY = 'abcdefgh1234'"]
)
def test_private_text_is_rejected(pull, text) -> None:
    pull[1][f"{FOLDER}/README.md"] += text
    assert "contains" in problems(pull)


def test_too_long_code_and_missing_tests_are_rejected(pull) -> None:
    pull[1][CODE] += "x = 1\n" * 500
    pull[1][TEST] = "def test_a():\n    pass\n"
    assert "longer than" in problems(pull) and "at least 2 tests" in problems(pull)


@pytest.mark.parametrize(
    "change, expected",
    [
        (lambda m: m["entries"].pop(0), "changes existing entries"),
        (lambda m: m["entries"][0].update(title="Renamed"), "changes existing entries"),
        (lambda m: m.update(schema_version=2), "changes existing entries"),
        (lambda m: m["entries"].append({"path": "physics/x/x.py"}), "exactly one entry"),
        (lambda m: m["entries"][1].update(title="old"), "already exists"),
        (lambda m: m["entries"][1].update(concepts=["3D"]), "at least 4"),
        (lambda m: m["entries"][1].update(category="optical"), "not the domain folder"),
    ],
)
def test_manifest_rules(pull, change, expected) -> None:
    manifest = copy.deepcopy(json.loads(pull[1][rules.MANIFEST]))
    change(manifest)
    pull[1][rules.MANIFEST] = json.dumps(manifest)
    assert expected in problems(pull)


APPROVED = {"approve": True, "summary": "Good.", "blocking_problems": []}


@pytest.fixture
def finish(monkeypatch):
    """Run finish() without network; return the gh calls and the Discord messages."""

    def run(rules_ok="true", review=APPROVED, live="true", number="1", fail=None):
        calls, messages = [], []

        def gh(*args):
            calls.append(args[:2])
            if args[:2] == fail:
                raise subprocess.CalledProcessError(1, "gh", stderr="head changed")
            return '{"title": "feat: add x"}'

        values = {"NUMBER": number, "SHA": "abc", "RULES_OK": rules_ok, "LIVE": live}
        values |= {"PROBLEMS": "[]", "REVIEW": json.dumps(review) if review else ""}
        for key, value in values.items():
            monkeypatch.setenv(key, value)
        monkeypatch.setattr(rules, "gh", gh)
        monkeypatch.setattr(rules, "notify", messages.append)
        rules.finish()
        return calls, messages

    return run


def test_merges_and_reports(finish) -> None:
    calls, messages = finish()
    assert ("pr", "merge") in calls and ("workflow", "run") in calls and ("pr", "comment") in calls
    assert len(messages) == 1 and "Merged automatically" in messages[0]


@pytest.mark.parametrize(
    "options, expected",
    [
        ({"live": "false"}, "Would be merged"),
        ({"review": APPROVED | {"approve": False}}, "Claude did not approve it"),
        ({"review": APPROVED | {"blocking_problems": ["wrong step"]}}, "wrong step"),
        ({"review": None}, "did not finish"),
        ({"rules_ok": "false"}, "Rules: failed"),
    ],
)
def test_does_not_merge_and_reports_why(finish, options, expected) -> None:
    calls, messages = finish(**options)
    assert ("pr", "merge") not in calls and ("pr", "comment") in calls
    assert len(messages) == 1 and expected in messages[0]


def test_reports_a_refused_merge_and_a_broken_check(finish) -> None:
    calls, messages = finish(fail=("pr", "merge"))
    assert "Not merged" in messages[0] and "head changed" in messages[0]
    assert ("workflow", "run") not in calls
    calls, messages = finish(number="")
    assert not calls and "stopped" in messages[0]


@pytest.mark.parametrize(
    "code",
    [
        "import pathlib\npathlib.os.popen('id')",
        "from pathlib import os",
        "import dataclasses\ndataclasses.sys.modules['subprocess']",
        "import random\nrandom._os.getcwd()",
        "from scipy.io import wavfile",
        "import numpy as np\nnp.save('x', np.zeros(1))",
    ],
)
def test_indirect_ways_to_reach_the_system_are_rejected(code) -> None:
    assert rules.code_problems("a.py", code)
