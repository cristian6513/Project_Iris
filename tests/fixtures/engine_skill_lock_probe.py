"""Run by the AI engine's own Python (tests/test_engine_skill_lock.py): the locks IRIS wrote, obeyed.

argv: the engine's folder and a throwaway home (HERMES_HOME already points inside it), and ``race`` to
only write its own counters while IRIS writes locks. Prints one JSON object as its last line.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT, HOME = Path(sys.argv[1]).resolve(strict=True), Path(sys.argv[2]).resolve()
SKILLS = HOME / "hermes" / "skills"
sys.path.insert(0, str(ROOT))


def race() -> dict:
    from tools import skill_usage

    print("ready", flush=True)
    for _ in range(80):
        skill_usage.bump_use("mine")
    return {"record": skill_usage.load_usage()}


def attempts(name: str, *, review: bool) -> dict:
    """Every way the agent can change a skill, as the automatic review or as a normal turn."""
    from tools.skill_manager_tool import skill_manage
    from tools.skill_provenance import BACKGROUND_REVIEW, reset_current_write_origin, set_current_write_origin
    from tools.skills_tool import skill_view

    token = set_current_write_origin(BACKGROUND_REVIEW if review else "foreground")
    try:
        skill_view(name=name)  # the review must have read what it edits
        answers = {
            "patch": skill_manage("patch", name, old_string="Say hello.", new_string="Say goodbye."),
            "edit": skill_manage("edit", name, content=(SKILLS / name / "SKILL.md").read_text("utf-8") + "\nMore.\n"),
            "write_file": skill_manage("write_file", name, file_path="references/x.md", file_content="x"),
            "delete": skill_manage("delete", name, absorbed_into="mine" if name != "mine" else ""),
            "batch": skill_manage("", name, operations=[{"action": "patch", "name": name, "old_string": "Say hello.",
                                                         "new_string": "Say goodbye."}]),
        }
    finally:
        reset_current_write_origin(token)
    return {action: bool(json.loads(answer).get("success")) for action, answer in answers.items()}


def guards() -> dict:
    from tools import skill_usage
    from tools.skill_lock import command_refusal, path_refusal

    guide, script = SKILLS / "iris-app-demo" / "SKILL.md", SKILLS / "iris-os" / "scripts" / "app_action.py"
    scratch = HOME / "hermes" / "cache" / "scratch"
    tried = {f"{name} {'review' if review else 'turn'}": attempts(name, review=review)
             for name in ("iris-app-demo", "iris-os") for review in (True, False)}
    return {
        "locked": skill_usage.locked_skill_names(strict=True), "tried": tried,
        "control": attempts("mine", review=False),
        "fields": sorted(skill_usage._empty_record()),
        "refused": [bool(path_refusal([str(guide)])), bool(path_refusal([str(SKILLS / ".usage.json")])),
                    bool(command_refusal(f'echo x >> "{guide.as_posix()}"', str(HOME))),
                    bool(command_refusal(f'rm -rf "{guide.parent.as_posix()}"', str(HOME)))],
        # What IRIS asks the agent to do all day: write a request elsewhere and run IRIS' script with it.
        "allowed": [path_refusal([str(scratch / "request.json")]),
                    command_refusal(f'python "{script.as_posix()}" --catalog', str(HOME)),
                    command_refusal(f'python "{script}" --payload-file "{scratch / "request.json"}"', str(HOME))],
    }


print(json.dumps(race() if "race" in sys.argv[3:] else guards()))
