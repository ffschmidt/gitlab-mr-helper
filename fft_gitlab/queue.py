"""Local queue for staged GitLab MR review actions.

Each item is one plain-text file: a small `key: value` header block, a `---`
separator, then the free-form body (empty for `resolve` items). Plain text
instead of YAML/JSON on purpose -- a human (or an editor) can open, read and
edit a queued reply/comment directly without fighting escaping rules for
multi-line bodies, and no third-party dependency is needed to read/write it.

Nothing in this module talks to GitLab. It only manages files under the local
state directory; `glabclient.py` is what actually submits an item.
"""
from __future__ import annotations

import datetime
import os
import re
import secrets
from dataclasses import dataclass
from pathlib import Path

VALID_TYPES = {"reply", "comment", "resolve"}


def state_dir() -> Path:
    base = os.environ.get("XDG_STATE_HOME") or str(Path.home() / ".local" / "state")
    return Path(base) / "gitlab-mr-helper"


def _queue_root() -> Path:
    return state_dir() / "queue"


@dataclass
class QueueItem:
    id: str
    type: str
    project: str
    mr: str
    discussion: str | None
    created_at: str
    body: str
    path: Path
    file: str | None = None
    line: str | None = None
    old_line: str | None = None

    def target(self) -> str:
        if self.type in ("reply", "resolve"):
            return f"{self.project} MR !{self.mr} discussion {self.discussion}"
        if self.file:
            loc = self.line or (f"old:{self.old_line}" if self.old_line else "")
            where = f"{self.file}:{loc}" if loc else self.file
            return f"{self.project} MR !{self.mr} (diff comment @ {where})"
        return f"{self.project} MR !{self.mr} (new comment)"


_HEADER_RE = re.compile(r"^(?P<key>[a-z_]+):\s?(?P<value>.*)$")
_HEADER_KEYS = ("type", "project", "mr", "discussion", "file", "line", "old_line", "created_at")


def _write(
    path: Path,
    type_: str,
    project: str,
    mr: str,
    discussion: str | None,
    created_at: str,
    body: str,
    file: str | None = None,
    line: str | None = None,
    old_line: str | None = None,
) -> None:
    values = {
        "type": type_,
        "project": project,
        "mr": mr,
        "discussion": discussion,
        "file": file,
        "line": line,
        "old_line": old_line,
        "created_at": created_at,
    }
    lines = [f"{key}: {values[key]}" for key in _HEADER_KEYS if values[key]]
    header = "\n".join(lines)
    path.write_text(f"{header}\n---\n{body}", encoding="utf-8")


def _read(path: Path) -> QueueItem:
    text = path.read_text(encoding="utf-8")
    if "\n---\n" in text:
        header_block, body = text.split("\n---\n", 1)
    else:
        header_block, body = text, ""
    fields: dict[str, str] = {}
    for line in header_block.splitlines():
        m = _HEADER_RE.match(line)
        if m:
            fields[m.group("key")] = m.group("value")
    return QueueItem(
        id=path.stem,
        type=fields.get("type", "?"),
        project=fields.get("project", "?"),
        mr=fields.get("mr", "?"),
        discussion=fields.get("discussion") or None,
        created_at=fields.get("created_at", "?"),
        body=body,
        path=path,
        file=fields.get("file") or None,
        line=fields.get("line") or None,
        old_line=fields.get("old_line") or None,
    )


def _new_id() -> str:
    root = _queue_root()
    while True:
        candidate = secrets.token_hex(4)
        if not root.exists() or not any(root.rglob(f"{candidate}.txt")):
            return candidate


def add(
    project: str,
    type_: str,
    mr: str,
    discussion: str | None,
    body: str,
    file: str | None = None,
    line: str | None = None,
    old_line: str | None = None,
) -> QueueItem:
    if type_ not in VALID_TYPES:
        raise ValueError(f"unknown queue item type {type_!r}")
    if type_ in ("reply", "resolve") and not discussion:
        raise ValueError(f"'{type_}' needs a discussion id")
    if type_ in ("reply", "comment") and not body.strip():
        raise ValueError(f"'{type_}' needs a non-empty body")
    if (file or line or old_line) and type_ != "comment":
        raise ValueError("--file/--line/--old-line only apply to a new comment, not reply/resolve")
    if line and old_line:
        raise ValueError("--line and --old-line are mutually exclusive")
    if (line or old_line) and not file:
        raise ValueError("--line/--old-line require --file")

    item_id = _new_id()
    created_at = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
    project_dir = _queue_root() / project
    project_dir.mkdir(parents=True, exist_ok=True)
    path = project_dir / f"{item_id}.txt"
    _write(path, type_, project, mr, discussion, created_at, body, file, line, old_line)
    return _read(path)


def list_items(project: str | None = None) -> list[QueueItem]:
    root = _queue_root()
    if not root.exists():
        return []
    items = [_read(f) for f in sorted(root.rglob("*.txt"))]
    if project:
        items = [it for it in items if it.project == project]
    return sorted(items, key=lambda it: it.created_at)


def find(item_id: str) -> QueueItem:
    root = _queue_root()
    matches = list(root.rglob(f"{item_id}.txt")) if root.exists() else []
    if not matches:
        raise LookupError(f"no queued item {item_id!r}")
    if len(matches) > 1:
        raise LookupError(f"item id {item_id!r} matches more than one file, this should not happen")
    return _read(matches[0])


def remove(item_id: str) -> None:
    find(item_id).path.unlink()
