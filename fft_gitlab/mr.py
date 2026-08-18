"""Formats `glab mr note list -F json` into a compact discussion-thread view.

Verified shape (glab 1.113.0, GitLab REST `merge_requests/:iid/discussions`):
a list of discussion objects, each `{"id": <40-char hex>, "notes": [...]}`.
Each note carries `body`, `author.username`, `created_at`, `system` (True for
GitLab-generated notes like "added 3 commits" -- not real review comments),
and, if the note can be resolved at all, `resolvable`/`resolved`. A diff note
additionally carries `position`: `new_path`/`new_line` (added/context side),
`old_path`/`old_line` (removed side), and -- for a multiline comment -- a
`line_range` with `start`/`end` sub-objects. Only the root note of a diff
discussion reliably carries `position`; replies in the same thread may not,
so the position is read off the first note that has one and shown once per
discussion, not repeated per reply.

The discussion `id` here is the full 40-char id; `queue add reply/resolve
--discussion <id>` and `glab` itself both accept a 8+ character prefix of it,
so only the first 8 characters are shown -- short enough to type, long enough
to be unambiguous in practice.
"""
from __future__ import annotations

import json


def _format_position(position: dict | None) -> str | None:
    if not position:
        return None
    path = position.get("new_path") or position.get("old_path")
    if not path:
        return None

    line_range = position.get("line_range")
    if line_range:
        start = line_range.get("start", {})
        end = line_range.get("end", {})
        start_line = start.get("new_line") or start.get("old_line")
        end_line = end.get("new_line") or end.get("old_line")
        if start_line and end_line:
            return f"{path}:{start_line}-{end_line}"

    if position.get("new_line"):
        return f"{path}:{position['new_line']}"
    if position.get("old_line"):
        return f"{path}:{position['old_line']} (old)"
    return path


def format_comments(raw_json: str, unresolved_only: bool = False) -> str:
    discussions = json.loads(raw_json)
    blocks: list[str] = []

    for disc in discussions:
        notes = [n for n in disc.get("notes", []) if not n.get("system")]
        if not notes:
            continue

        resolvable = [n for n in notes if n.get("resolvable")]
        if resolvable:
            resolved = all(n.get("resolved") for n in resolvable)
        else:
            resolved = None  # not a resolvable thread (e.g. a general top-level comment)

        if unresolved_only and resolved is not False:
            continue

        short_id = disc.get("id", "")[:8]
        status = {True: "resolved", False: "unresolved"}.get(resolved, "comment")
        position = next((_format_position(n.get("position")) for n in notes if n.get("position")), None)

        header = f"[{short_id}] {status}"
        if position:
            header += f"  {position}"
        lines = [header]
        for note in notes:
            author = note.get("author", {}).get("username", "?")
            created = note.get("created_at", "?")
            lines.append(f"  {author}  {created}")
            for line in note.get("body", "").splitlines():
                lines.append(f"    {line}")
        blocks.append("\n".join(lines))

    if not blocks:
        return "no unresolved comments" if unresolved_only else "no comments"
    return "\n\n".join(blocks)
