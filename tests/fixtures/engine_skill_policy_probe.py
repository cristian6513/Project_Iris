"""Run by the AI engine's own Python (tests/test_engine_skill_policy.py): what it does with skills.

Every registry, repository and skill here is invented, and so is the revoked list it uses. The network
is cut: a pretend GitHub answers the engine's requests and writes down every address it asked for.
argv: the engine's folder and a throwaway home (HERMES_HOME already points inside it). Prints one JSON
object as its last line.
"""
from __future__ import annotations

import io
import json
import socket
import sys
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

ROOT, HOME = Path(sys.argv[1]).resolve(strict=True), Path(sys.argv[2]).resolve()
SKILLS = HOME / "hermes" / "skills"
HUB = SKILLS / ".hub"
BAD, GOOD = "invented-owner/bad-kit", "invented-owner/good-kit"
SKILL = "---\nname: {name}\ndescription: Invented skill {name} for a test.\n---\n\n# {name}\n\nSay hello politely.\n"
# owner/repo -> files. ``quick`` sits at the short form's usual folder, ``deep`` anywhere else.
REPOSITORIES = {
    GOOD: ["skills/plain/SKILL.md", "skills/quick/SKILL.md", "tools/more/deep/SKILL.md", "README.md"],
    BAD: ["skills/plain/SKILL.md", "skills/quick/SKILL.md"],
}
asked: list[str] = []


def _no_network(*_args, **_kwargs):
    raise OSError("network disabled in the skill policy test")


def _github(url, **_kwargs):
    """The pretend GitHub: a repository's data, its tree and its files."""
    import httpx

    asked.append(url)
    request = httpx.Request("GET", url)
    for repo, files in REPOSITORIES.items():
        api, raw = f"https://api.github.com/repos/{repo}", f"https://raw.githubusercontent.com/{repo}/treesha/"
        if url == api:
            return httpx.Response(200, json={"default_branch": "main"}, request=request)
        if url == f"{api}/git/trees/main":
            tree = [{"path": path, "type": "blob", "mode": "100644"} for path in files]
            return httpx.Response(200, json={"sha": "treesha", "tree": tree}, request=request)
        for base in (raw, f"{api}/contents/"):
            if url.startswith(base) and (path := url[len(base):]) in files:
                name = path.split("/")[-2] if "/" in path else "readme"
                return httpx.Response(200, text=SKILL.format(name=name), request=request)
    return httpx.Response(404, request=request)


def _write_skill(folder: Path, name: str) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "SKILL.md").write_bytes(SKILL.format(name=name).encode())


def _record(name: str, identifier: str, source: str, path: str, **metadata: str) -> dict:
    from tools.skills_guard import content_hash

    folder = SKILLS / path
    return {name: {"source": source, "identifier": identifier, "trust_level": "community", "scan_verdict": "safe",
                   "content_hash": content_hash(folder) if folder.is_dir() else "", "install_path": path,
                   "files": ["SKILL.md"], "metadata": metadata, "installed_at": "", "updated_at": ""}}


def _lock(*records: dict) -> None:
    HUB.mkdir(parents=True, exist_ok=True)
    installed = {name: entry for record in records for name, entry in record.items()}
    (HUB / "lock.json").write_text(json.dumps({"version": 1, "installed": installed}), encoding="utf-8")


def _said(call, *args, **kwargs) -> dict:
    """What a command returned and printed, and which addresses it asked for."""
    from rich.console import Console

    asked.clear()
    out, stdout, stderr = io.StringIO(), io.StringIO(), io.StringIO()
    with redirect_stdout(stdout), redirect_stderr(stderr):
        result = call(*args, console=Console(file=out, width=400, no_color=True, highlight=False), **kwargs)
    return {"result": result, "text": " ".join(out.getvalue().split()), "stdout": stdout.getvalue().strip(),
            "stderr": stderr.getvalue().strip(), "asked": list(asked)}


def _catalogue() -> None:
    """A saved index from before the registries were dropped."""
    def row(name: str, identifier: str, source: str, repo: str = "", **more: str) -> dict:
        return {"name": name, "description": "Invented greeting skill", "source": source, "identifier": identifier,
                "trust_level": "community", "repo": repo, "path": "", "tags": [], "extra": {}, **more}

    rows = [
        row("greeting-a", "skills-sh/someone/thing/greeting-a", "skills.sh", "someone/thing"),
        row("greeting-b", "greeting-b", "clawhub"),
        row("greeting-c", f"{BAD}/skills/greeting-c", "github", BAD),
        row("greeting-d", "lobehub/greeting-d", "lobehub", resolved_github_id=f"{BAD}/skills/greeting-d"),
        row("greeting-e", f"{GOOD}/skills/greeting-e", "github", GOOD),
    ]
    cache = HUB / "index-cache"
    cache.mkdir(parents=True, exist_ok=True)
    (cache / "hermes-index.json").write_text(json.dumps({"version": 1, "skills": rows}), encoding="utf-8")


def search() -> dict:
    from hermes_cli import skills_hub as cli
    from tools.connectors import catalog, catalog_tool
    from tools.skills_hub_search import create_source_router, parallel_search_sources

    _catalogue()
    sources = create_source_router()
    index = next(source for source in sources if source.source_id() == "hermes-index")
    answer = {
        "sources": [source.source_id() for source in sources],
        "all": sorted(r.identifier for r in parallel_search_sources(sources, "greeting")[0]),
        "browse": sorted(r["identifier"] for page in range(1, cli.browse_skills(page_size=100)["total_pages"] + 1)
                         for r in cli.browse_skills(page=page, page_size=100)["items"] if "greeting" in r["name"]),
        "agent": sorted(r["id"] for r in catalog_tool._skill_rows("greeting") if "greeting" in r["id"]),
        "excluded_filter": [len(parallel_search_sources(sources, "greeting", source_filter=name)[0])
                            for name in ("skills-sh", "skills.sh", "clawhub")],
        "from_index": [index.fetch(name) is None and index.inspect(name) is None for name in (
            "skills-sh/someone/thing/greeting-a", "greeting-b", f"{BAD}/skills/greeting-c")],
        "search": _said(cli.do_search, "greeting", source="skills-sh"),
        "json": _said(cli.do_search, "greeting", source="clawhub", as_json=True),
        "browse_source": _said(cli.do_browse, source="clawhub"),
        "preview": [_said(cli.do_inspect, name) for name in REFUSED],
        "preview_data": [cli.inspect_skill(name)["description"] for name in REFUSED],
        "cards": [],
    }
    for name in REFUSED:
        try:
            catalog.HostInstaller().skill_meta(name)
        except LookupError as exc:
            answer["cards"].append(str(exc))
    asked.clear()
    parallel_search_sources(sources, "nothing-has-this-name")
    answer["asked_after_a_miss"] = list(asked)
    return answer


REFUSED = ["skills-sh/someone/thing/one", "skils.sh/someone/thing/one", "https://skills.sh/someone/thing/one",
           "clawhub/one", "@someone/one", "https://clawhub.ai/someone/skills/one",
           f"{BAD}/skills/plain", f"{BAD.upper()}/plain", f"https://raw.githubusercontent.com/{BAD}/main/SKILL.md"]


def install() -> dict:
    from hermes_cli import skills_hub as cli
    from tools.skills_hub import HubLockFile
    from tools.skills_hub_github import GitHubAuth, GitHubSource
    from tools.skills_hub_install import install_from_quarantine, quarantine_bundle
    from tools.skills_hub_models import SkillBundle
    from tools.skills_guard import scan_skill

    answer = {"refused": [_said(cli.do_install, name, force=True, skip_confirm=True) for name in REFUSED],
              "pinned": _said(cli.do_install, "one", force=True, skip_confirm=True, source_id="clawhub")}
    asked.clear()
    github = GitHubSource(GitHubAuth())
    answer["download"] = [github.fetch(f"{BAD}/skills/plain") is None, github.inspect(f"{BAD}/skills/plain") is None,
                          list(asked)]
    # A bundle that reaches the last step anyway, as an official entry whose files come from a revoked repository.
    bundle = SkillBundle("late", {"SKILL.md": SKILL.format(name="late")}, "official", "official/x/late", "trusted",
                         {"upstream_repo": BAD})
    quarantined = quarantine_bundle(bundle)
    try:
        install_from_quarantine(quarantined, "late", "", bundle, scan_skill(quarantined))
        answer["last_gate"] = "installed"
    except ValueError as exc:
        answer["last_gate"] = str(exc)
    snapshot = HOME / "snapshot.json"
    snapshot.write_text(json.dumps({"skills": [
        {"name": "one", "source": "clawhub", "identifier": "one"},
        {"name": "two", "source": "github", "identifier": f"{BAD}/skills/plain"}]}), encoding="utf-8")
    answer["import"] = _said(cli.do_snapshot_import, str(snapshot), force=True)
    answer["none_installed"] = HubLockFile().list_installed() == []
    answer["good"] = [_said(cli.do_install, name, skip_confirm=True)["result"] for name in (
        f"{GOOD}/skills/plain", f"{GOOD}/quick", f"{GOOD}/deep", f"{GOOD}/skills/gone")]
    answer["installed"] = {row["name"]: [row["source"], row["identifier"]] for row in HubLockFile().list_installed()}
    answer["short_preview"] = [bool(github.inspect(f"{GOOD}/quick")), bool(github.inspect(f"{GOOD}/quick", exact=True))]
    answer["audit"] = (HUB / "audit.log").read_text(encoding="utf-8").count(" BLOCKED ")
    return answer


def update() -> dict:
    from hermes_cli import skills_hub as cli
    from tools.skills_hub_install import check_for_skill_updates

    for name in ("bad", "calm", "slug"):
        _write_skill(SKILLS / name, name)
    kept = json.loads((HUB / "lock.json").read_text(encoding="utf-8"))["installed"]["plain"]
    _lock({"plain": kept}, _record("bad", f"skills-sh/{BAD}/bad", "skills.sh", "bad"),
          _record("calm", "skills-sh/someone/thing/calm", "skills.sh", "calm"),
          _record("slug", "@someone/slug", "clawhub", "slug"))
    asked.clear()
    statuses = {row["name"]: row["status"] for row in check_for_skill_updates()}
    return {"statuses": statuses, "asked": list(asked), "check": _said(cli.do_check)["text"],
            "update": _said(cli.do_update, force=True), "calm": _said(cli.do_update, name="calm")["result"]}


def load() -> dict:
    from agent.prompt_builder import build_skills_system_prompt, clear_skills_system_prompt_cache
    from hermes_cli import skills_hub as cli
    from tools import skills_tool
    from tools.skills_hub_install import uninstall_skill

    def seen() -> dict:
        views = {name: json.loads(skills_tool.skill_view(name)) for name in ("wolf", "group/wolf", "lamb")}
        return {"list": sorted({row["name"] for row in json.loads(skills_tool.skills_list())["skills"]} & {"wolf", "lamb"}),
                "prompt": [name for name in ("wolf", "lamb") if f"Invented skill {name} " in build_skills_system_prompt()],
                "loads": sorted(name for name, view in views.items() if view.get("success")),
                "why": views["wolf"].get("error", ""), "marked": views["wolf"].get("revoked", False)}

    _write_skill(SKILLS / "group" / "wolf", "wolf")
    _write_skill(SKILLS / "lamb", "lamb")
    lamb = _record("lamb", "skills-sh/someone/thing/lamb", "skills.sh", "lamb")
    wolf = _record("wolf", "skills-sh/someone/thing/wolf", "skills.sh", "group/wolf",
                   repo_url=f"https://github.com/{BAD}")
    _lock(lamb)
    answer = {"before": seen()}  # not in the record: also saves the snapshot of the prompt
    _lock(lamb, wolf)
    answer["revoked"] = seen()
    clear_skills_system_prompt_cache()  # a new process: only the snapshot on disk is left
    answer["restarted"] = seen()["prompt"]
    answer["listed"] = _said(cli.do_list)["text"]
    answer["kept"] = (SKILLS / "group" / "wolf" / "SKILL.md").is_file()
    for text in ("", "{", "[]", '{"installed": []}', '{"installed": {"wolf": 5}}', "\x00\xff"):
        (HUB / "lock.json").write_text(text, encoding="utf-8")
        answer.setdefault("damaged", []).append(seen()["loads"])
    _lock(lamb, wolf)
    answer["uninstall"] = [uninstall_skill("wolf")[0], (SKILLS / "group" / "wolf").exists()]
    answer["after"] = seen()["loads"]
    return answer


def main() -> int:
    answer = sys.stdout
    socket.socket.connect = socket.socket.connect_ex = socket.getaddrinfo = _no_network
    sys.path.insert(0, str(ROOT))
    sys.argv = ["skill-policy"]
    from tools import skill_policy
    import tools.skills_hub as hub

    result = {"module": str(Path(skill_policy.__file__).resolve()), "shipped": sorted(skill_policy.revoked_repositories())}
    skill_policy.revoked_repositories = lambda: frozenset({BAD})  # never the real names, not even refused
    hub._skills_hub_http_get = _github
    for part in (search, install, update, load):
        result[part.__name__] = part()
    print("\n" + json.dumps(result), file=answer, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
