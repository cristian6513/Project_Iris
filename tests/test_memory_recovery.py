"""A damaged iris_memory.db never stops IRIS from opening, and nothing of it is deleted."""

from __future__ import annotations

import asyncio
import sqlite3
import time
from types import SimpleNamespace

import pytest

from core import memory_recovery
from core.memory import IRISMemory
from core.system_notices import FILE_NAME, SystemNoticeStore


def _open(path):
    async def run():
        memory = IRISMemory(SimpleNamespace(get_memory_db_path=lambda: path))
        await memory.initialize()
        try:
            await memory._db.execute("INSERT INTO conversations(timestamp, role, content) VALUES (1, 'user', 'sigo aquí')")
            await memory._db.commit()
            async with memory._db.execute("SELECT count(*) FROM conversations") as cursor:
                return (await cursor.fetchone())[0]
        finally:
            await memory.close()
    return asyncio.run(run())


@pytest.fixture
def db(tmp_path):
    path = tmp_path / "iris_memory.db"
    assert _open(path) == 1
    with sqlite3.connect(path) as conn:
        conn.executemany("INSERT INTO conversations(timestamp, role, content) VALUES (?, 'user', ?)",
                         [(time.time(), "mensaje guardado " * 20) for _ in range(400)])
    conn.close()
    return path


def _half(raw):
    return raw[:len(raw) // 2]


DAMAGE = {"garbage": lambda raw: b"no es una base " * 900, "first page": lambda raw: bytes(4096) + raw[4096:],
          "blank pages": lambda raw: raw[:4096] + bytes(len(raw) // 2 - 4096) + raw[len(raw) // 2:], "half": _half}


@pytest.mark.parametrize("damage", DAMAGE.values(), ids=DAMAGE)
def test_iris_opens_and_the_damaged_file_is_kept(db, damage):
    raw = damage(db.read_bytes())
    db.write_bytes(raw)
    assert _open(db) == 1  # a new memory that works
    kept = memory_recovery.copies(db.parent)
    assert [path.read_bytes() for path in kept] == [raw]
    assert _open(db) == 2 and len(memory_recovery.copies(db.parent)) == 1  # once


def test_a_healthy_or_empty_file_is_left_alone(db):
    assert _open(db) == 402 and memory_recovery.copies(db.parent) == []
    db.write_bytes(b"")
    assert _open(db) == 1 and memory_recovery.copies(db.parent) == []


def test_a_locked_file_is_not_damage(db):
    holder = sqlite3.connect(db, isolation_level=None)
    holder.execute("PRAGMA journal_mode=DELETE")
    holder.execute("BEGIN EXCLUSIVE")
    try:
        with pytest.raises(sqlite3.OperationalError):
            _open(db)
    finally:
        holder.close()
    assert memory_recovery.copies(db.parent) == [] and _open(db) == 402


def test_the_person_is_told_once(db):
    db.write_bytes(b"roto" * 2000)
    _open(db)
    memory_recovery.tell(db.parent)
    memory_recovery.tell(db.parent)
    notices = SystemNoticeStore(db.parent / FILE_NAME).inbox_rows()
    assert len(notices) == 1 and "dañado" in notices[0]["title"]
    assert memory_recovery.copies(db.parent)[0].name in notices[0]["text"]
