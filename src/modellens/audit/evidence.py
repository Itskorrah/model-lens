"""Optional, read-only Codex command evidence. Never replay commands or read messages."""

from __future__ import annotations

import os
import re
import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

SUMMARY = re.compile(
    r"(?m)^[= ]*((?:\d+ (?:passed|failed|skipped|errors?|xfailed|xpassed|warnings?|deselected)(?:, )?)+) in [\d.]+s(?: \([\d:]+\))?[ =]*\r?$"
)


def recent(root: Path, count: int) -> list[dict[str, Any]]:
    base = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
    path = base.resolve() / "thread_history_1.sqlite"
    if not path.is_file():
        raise ValueError("No supported Codex command history here. Run audit for fresh evidence.")
    results = []
    # Only extract pytest summaries for commands at this exact checkout root.
    query = """
    SELECT started_at_ms, completed_at_ms, json_extract(item_json,'$.exitCode'),
           json_extract(item_json,'$.aggregatedOutput')
      FROM thread_items
     WHERE item_type='commandExecution'
       AND json_extract(item_json,'$.cwd') = ? COLLATE BINARY
       AND json_extract(item_json,'$.command') LIKE '%pytest%'
       AND completed_at_ms IS NOT NULL AND started_at_ms IS NOT NULL
     ORDER BY completed_at_ms DESC LIMIT 300
    """
    try:
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=2)) as db:
            for _start, end, code, output in db.execute(query, (str(root),)):
                matches = SUMMARY.findall(re.sub(r"\x1b\[[0-9;]*m", "", output or ""))
                if not matches:
                    continue
                counts = [{k: int(n) for n, k in re.findall(r"(\d+) (\w+)", m)} for m in matches]
                flag = any(s.get("failed") or s.get("error") or s.get("errors") for s in counts)
                results.append(
                    {
                        "time": datetime.fromtimestamp(end / 1000, UTC).isoformat(
                            timespec="seconds"
                        ),
                        "exit": code,
                        "summaries": counts,
                        "conflict": bool(flag and code == 0),
                    }
                )
                if len(results) == count:
                    break
    except sqlite3.Error as exc:
        raise ValueError(
            "Codex history unavailable or unsupported. Run audit for fresh evidence."
        ) from exc
    return results
