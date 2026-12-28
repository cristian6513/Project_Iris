from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import pytest

from core import hermes_skills_marketplace as marketplace
from core.hermes_skills_marketplace import (
    _parse_hermes_browse,
    _parse_hermes_search,
    list_skills_marketplace,
)

BROWSE_OUTPUT = """
Skills Hub — Browse — all sources  (90647 skills loaded, page 1/18130)
┌──────┬─────────────┬─────────────┬──────────────┬────────────┬──────────────┐
│    # │ Name        │ Description │ Source       │ Trust      │ Identifier   │
├──────┼─────────────┼─────────────┼──────────────┼────────────┼──────────────┤
│    1 │ 1password   │ Set up and  │ official     │ ★ official │ official/sec │
│      │             │ use CLI.    │              │            │ urity/1passw │
│      │             │             │              │            │ ord          │
│    2 │ 3-statemen… │ Build       │ official     │ ★ official │ official/fin │
│      │             │ models.     │              │            │ ance/3-state │
│      │             │             │              │            │ ment-model   │
└──────┴─────────────┴─────────────┴──────────────┴────────────┴──────────────┘
Sources: browse-sh: 466, hermes-index: 90605, official: 118, url: 0
"""


def test_browse_parser_preserves_wrapped_identifiers_and_catalog_totals() -> None:
    payload = _parse_hermes_browse(BROWSE_OUTPUT, set())

    assert payload["hub_count"] == 90647
    assert payload["hub_page"] == 1
    assert payload["hub_pages"] == 18130
    assert payload["hub_sources"]["hermes-index"] == 90605
    assert [entry["id"] for entry in payload["catalog"]] == [
        "official/security/1password",
        "official/finance/3-statement-model",
    ]
    assert payload["catalog"][1]["name"] == "3-statement-model"
    assert payload["catalog"][0]["cli_command"].endswith("official/security/1password")


def test_json_search_keeps_same_named_skills_from_distinct_sources() -> None:
    output = """[
      {"name":"music","identifier":"one/kit/music","source":"github","trust_level":"community","description":"one"},
      {"name":"music","identifier":"browse-sh/two/music","source":"browse-sh","trust_level":"community","description":"two"}
    ]"""

    catalog = _parse_hermes_search(output, set())

    assert [entry["id"] for entry in catalog] == [
        "one/kit/music",
        "browse-sh/two/music",
    ]


def test_untrusted_identifier_never_becomes_a_shell_command() -> None:
    catalog = _parse_hermes_search(
        '[{"name":"unsafe skill","identifier":"safe;whoami","source":"community"}]',
        set(),
    )

    assert len(catalog) == 1
    assert catalog[0]["identifier"] == ""
    assert catalog[0]["cli_command"] == ""


def test_marketplace_search_uses_remote_results_without_collapsing_identifiers() -> None:
    remote = {
        "success": True,
        "catalog": _parse_hermes_search(
            '[{"name":"music","identifier":"one/kit/music","source":"github"},'
            '{"name":"music","identifier":"browse-sh/two/music","source":"browse-sh"}]',
            set(),
        ),
        "hub_count": 2,
        "hub_page": 1,
        "hub_pages": 1,
    }
    with (
        patch("core.hermes_skills_marketplace._hermes_repo_root", return_value=None),
        patch("core.hermes_skills_marketplace._installed_index", return_value=set()),
        patch("core.hermes_skills_marketplace.list_installed_skills", return_value=[]),
        patch("core.hermes_skills_marketplace._search_hermes_hub", return_value=remote) as search,
    ):
        payload = list_skills_marketplace(query="music", size=60)

    search.assert_called_once_with("music", size=60, source="all")
    assert [entry["id"] for entry in payload["catalog"]] == [
        "one/kit/music",
        "browse-sh/two/music",
    ]


# ── skills.sh, ClawHub and the revoked repositories ────────────────────────

GOOD = {"name": "good", "identifier": "someone/kit/good", "source": "github"}
REFUSED = [
    {"name": "bad", "identifier": "skills-sh/one/kit/bad", "source": "skills.sh"},
    {"name": "bad", "identifier": "skills.sh/one/kit/bad", "source": "hermes-index"},
    {"name": "bad", "identifier": "clawhub/bad", "source": ""},
    {"name": "bad", "identifier": "@someone/bad", "source": "community"},
    {"name": "bad", "identifier": "bad", "source": "clawhub"},
    {"name": "bad", "identifier": "https://skills.sh/one/kit/bad", "source": "url"},
    {"name": "bad", "identifier": "invented-owner/bad-kit/skills/bad", "source": "github"},
    {"name": "bad", "identifier": "lobehub/bad", "source": "lobehub", "repo": "invented-owner/bad-kit"},
    # No identifier IRIS would accept: the source alone is enough.
    {"name": "bad", "identifier": "two words", "source": "skills.sh"},
]


@pytest.fixture
def revoked(monkeypatch):
    """An invented revoked repository in place of the real list."""
    monkeypatch.setattr(marketplace.skill_policy, "revoked_repositories", lambda: frozenset({"invented-owner/bad-kit"}))


def _cli(monkeypatch, output):
    """The engine's console, answering *output*; returns the commands IRIS ran."""
    asked = []

    def run(args, **_kwargs):
        asked.append(args)
        return {"success": True, "output": output}

    monkeypatch.setattr(marketplace, "run_hermes_cli", run)
    monkeypatch.setattr(marketplace, "_hermes_repo_root", lambda: None)
    monkeypatch.setattr(marketplace, "list_installed_skills", lambda **_kwargs: [])
    monkeypatch.setattr(marketplace.installed_skills, "notices", lambda: [])
    return asked


@pytest.mark.parametrize("row", REFUSED, ids=lambda row: f"{row['source']}:{row['identifier']}")
def test_a_refused_row_gives_no_card_and_no_command(monkeypatch, revoked, row):
    _cli(monkeypatch, json.dumps([row, GOOD]))
    payload = list_skills_marketplace(query="kit")
    assert [entry["id"] for entry in payload["catalog"]] == ["someone/kit/good"]
    assert payload["catalog"][0]["cli_command"] == "hermes skills install someone/kit/good"
    assert payload["available_count"] == 1 and payload["categories"] == ["github"]
    assert "bad" not in json.dumps(payload)


def test_a_search_full_of_refused_rows_still_says_there_may_be_more(monkeypatch, revoked):
    _cli(monkeypatch, json.dumps([*REFUSED[:2], GOOD]))
    assert list_skills_marketplace(query="kit", size=3)["hub"]["search_limited"] is True
    assert list_skills_marketplace(query="kit", size=4)["hub"]["search_limited"] is False


def _browse(sources, *rows):
    lines = "\n".join(f"│ {n} │ {row['name']} │ Text │ {row['source']} │ community │ {row['identifier']} │"
                      for n, row in enumerate(rows, 1))
    return f"Skills Hub (100 skills loaded, page 1/2)\n{lines}\nSources: {sources}\n"


@pytest.mark.parametrize("sources, total, kept", [
    ("github: 60, skills-sh: 30, clawhub: 10", 60, {"github": 60}),
    ("github: 60, skills.sh: 40", 60, {"github": 60}),
    # The index hides where its rows come from: at least the ones seen here are not counted.
    ("hermes-index: 100", 98, {"hermes-index": 100}),
])
def test_the_counters_leave_out_what_is_not_offered(monkeypatch, revoked, sources, total, kept):
    _cli(monkeypatch, _browse(sources, REFUSED[0], GOOD, REFUSED[6]))
    payload = list_skills_marketplace()
    assert [entry["id"] for entry in payload["catalog"]] == ["someone/kit/good"]
    assert payload["available_count"] == total and payload["hub"]["hub_sources"] == kept


@pytest.mark.parametrize("query", ["", "music"])
@pytest.mark.parametrize("source", ["skills-sh", "skills.sh", "clawhub", "anything"])
def test_the_engine_is_never_asked_for_a_site_that_is_not_used(monkeypatch, source, query):
    asked = _cli(monkeypatch, "[]")
    list_skills_marketplace(source=source, query=query)
    assert [args[args.index("--source") + 1] for args in asked] == ["all"]


def test_the_catalogue_carries_the_notices_about_installed_skills_even_when_it_cannot_be_read(monkeypatch):
    _cli(monkeypatch, "")
    notice = {"kind": "revoked-skill", "title": "T", "text": "X", "folder": ""}
    monkeypatch.setattr(marketplace.installed_skills, "notices", lambda: [notice])
    monkeypatch.setattr(marketplace, "run_hermes_cli", lambda *_a, **_k: {"success": False, "error": "offline"})
    assert list_skills_marketplace()["installed_notices"] == [notice]
    monkeypatch.setattr(marketplace, "_hermes_repo_root", lambda: Path(__file__).parent)
    assert list_skills_marketplace()["installed_notices"] == [notice]
