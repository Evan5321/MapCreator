"""TASK-0008：搜索延迟预算（p95 ≤ 100 ms，docs/TESTING.md §5）。"""

from __future__ import annotations

import time
from pathlib import Path

import pytest

from mapcreator.db import repo

COUNT = 3000
ROUNDS = 100
BUDGET_MS = 100.0


@pytest.fixture(scope="module")
def perf_db(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """3000 条标注的库，用来测检索延迟而不是功能。"""
    path = tmp_path_factory.mktemp("perf") / "annotations.db"
    conn = repo.connect(path, journal_mode="DELETE")
    try:
        repo.init_schema(conn, world_id="aetheria", default_lang="zh")
        annotations = [
            (
                f"anno.city.city{index:04d}",
                "city",
                f"City{index} 城市{index}",
                12.0 + index % 10,
                8.0 + index % 10,
                "2026-11-30T00:00:00+00:00",
            )
            for index in range(COUNT)
        ]
        conn.executemany(
            """INSERT INTO annotation(id, kind, search_text, lon, lat, updated_at)
               VALUES(?, ?, ?, ?, ?, ?)""",
            annotations,
        )
        conn.executemany(
            """INSERT INTO annotation_name(annotation_id, lang, name, role, is_primary)
               VALUES(?, 'zh', ?, 'name', 1)""",
            [(row[0], f"城市{index}") for index, row in enumerate(annotations)],
        )
        conn.commit()
    finally:
        conn.close()
    return path


def _p95(path: Path, query: str) -> float:
    conn = repo.connect(path, journal_mode="DELETE")
    try:
        durations = []
        for _ in range(ROUNDS):
            started = time.perf_counter()
            repo.search(conn, query)
            durations.append((time.perf_counter() - started) * 1000)
    finally:
        conn.close()
    durations.sort()
    return durations[int(ROUNDS * 0.95) - 1]


def test_fts_query_p95_within_budget(perf_db: Path) -> None:
    """≥3 字符走 FTS trigram。"""
    assert _p95(perf_db, "城市1500") < BUDGET_MS


def test_short_query_p95_within_budget(perf_db: Path) -> None:
    """1-2 字符走 LIKE 全表扫描（D-017 的回退路径）。"""
    assert _p95(perf_db, "城市") < BUDGET_MS
