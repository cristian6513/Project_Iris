"""A temporary file the engine refused to overwrite is not a failure for the person once Iris wrote
the same request to another file and the app took it (Iris Chess, 2026-12-30). Any other failed write
keeps the notice."""

import json

import pytest

from core.response_text import split_failed_writes
from core.turn_writes import TurnWrites

SCRATCH = r"C:\Users\Una Persona\AppData\Local\hermes\cache\scratch"
OLD, NEW = SCRATCH + r"\chess_move.json", SCRATCH + r"\chess_move2.json"
REPLY = json.dumps({"texto_hablado": "Caballo a c6. ¿Qué me propones ahora?", "emocion": "neutral",
                    "animacion_virtual": "point"}, ensure_ascii=False)
HEADERS = {
    "en": "⚠️ File-mutation verifier: {n} file edit(s) FAILED this turn despite any wording above that may suggest "
          "otherwise. Run `git status` or `read_file` to confirm what actually landed.",
    "es": "⚠️ Verificador de modificación de archivos: {n} edición(es) de archivo FALLARON en este turno, aunque el "
          "texto de arriba sugiera lo contrario. Ejecuta `git status` o `read_file` para confirmar qué se aplicó realmente.",
}


def notice(*paths, tool="write_file", language="en", count=None, extra=""):
    lines = [HEADERS[language].format(n=count or len(paths))]
    lines += [f"  • `{path}` — [{tool}] Refusing to overwrite {path}: it exists but this task has not seen its…"
              for path in paths]
    return REPLY + "\n\n" + "\n".join(lines) + extra


def move(uci="b8c6", app="iris-chess", action="move", comment="Caballo a c6"):
    return json.dumps({"schema": "iris.app-intent/v1", "app": app, "action": action,
                       "args": {"uci": uci, "comment": comment, "by": "ia"}}, ensure_ascii=False)


def turn(*steps):
    """``(tool, args, ended well)`` as the session stream tells it: the end names only the tool."""
    writes = TurnWrites()
    for tool, args, ended_well in steps:
        writes.note("tool.started", {"tool_name": tool, "args": args})
        writes.note("tool.completed" if ended_well else "tool.failed", {"tool_name": tool, "args": None})
    return writes


def write(path, content, ended_well=True):
    return "write_file", {"path": path, "content": content}, ended_well


def send(path, ended_well=True):
    path = path.replace("\\", "/")
    return "terminal", {"command": f'python "C:/x/app_action.py" --payload-file "{path}"', "timeout": 120}, ended_well


STATE = send(SCRATCH + r"\chess_state.json")


@pytest.mark.parametrize("language", ["en", "es"])
def test_the_move_of_the_report_keeps_iris_answer(language):
    writes = turn(STATE, write(OLD, move(), False), write(NEW, move()), send(NEW))
    assert writes.settle(notice(OLD, language=language)) == REPLY


def test_the_same_request_may_be_worded_again():
    writes = turn(write(OLD, move(), False), write(NEW, move(comment="¡Defiendo e5!")), send(NEW))
    assert writes.settle(notice(OLD)) == REPLY


def test_several_files_all_replaced():
    third, fourth = SCRATCH + r"\a.json", SCRATCH + r"\b.json"
    read = move(app="mail", action="list")
    writes = turn(write(OLD, move(), False), write(third, read, False), write(NEW, move()), send(NEW),
                  write(fourth, read), send(fourth))
    assert writes.settle(notice(OLD, third)) == REPLY


OTHER = r"C:\Users\Una Persona\Documents\informe.txt"


@pytest.mark.parametrize("steps,failed", [
    ((), (OLD,)),
    ((write(OLD, move(), False),), (OLD,)),
    ((write(OLD, move(), False), send(OLD)), (OLD,)),  # the old move, sent again
    ((write(OLD, move(), False), write(NEW, move())), (OLD,)),  # written and never sent
    ((write(OLD, move(), False), write(NEW, move()), send(NEW, False)), (OLD,)),  # the app did not take it
    ((write(OLD, move(), False), write(NEW, move(), False), send(NEW)), (OLD, NEW)),
    ((write(OLD, move(), False), write(NEW, move(action="get_state")), send(NEW)), (OLD,)),  # another request
    ((write(NEW, move()), send(NEW), write(OLD, move(), False)), (OLD,)),  # sent before, not after
    ((write(OTHER, "hola", False), write(NEW, "hola"), send(NEW)), (OTHER,)),  # a file of the person's
    ((write(OLD, move(), False), write(NEW, move()), send(NEW), write(OTHER, "hola", False)), (OLD, OTHER)),
])
def test_any_other_failure_keeps_the_notice(steps, failed):
    text = notice(*failed)
    assert turn(*steps).settle(text) == text


def test_a_list_that_does_not_tell_everything_keeps_the_notice():
    writes = turn(write(OLD, move(), False), write(NEW, move()), send(NEW))
    for text in (notice(OLD, count=2), notice(OLD, tool="patch"), notice(OLD, extra="\nOtra línea"),
                 notice(OLD, count=12, extra="\n  … and 11 more")):
        assert writes.settle(text) == text


def test_an_answer_without_a_notice_and_an_example_of_one_are_left_alone():
    writes = turn(write(OLD, move(), False), write(NEW, move()), send(NEW))
    example = "Así se ve:\n```\n" + HEADERS["en"].format(n=1) + "\n  • `" + OLD + "` — [write_file] x\n```"
    for text in ("", REPLY, "hola", example):
        assert writes.settle(text) == text
        assert split_failed_writes(text) == (text, [])


def test_odd_events_are_ignored():
    writes = TurnWrites()
    for data in ({}, {"tool_name": "write_file"}, {"tool_name": "write_file", "args": "x"}, {"tool_name": None}):
        writes.note("tool.started", data)
        writes.note("tool.completed", data)
        writes.note("tool.progress", data)
    text = notice(OLD)
    assert writes.settle(text) == text
