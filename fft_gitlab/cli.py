from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

from . import glabclient, mr, queue


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        # No explicit prog: argparse defaults to basename(sys.argv[0]), which is
        # already correct whether this runs as `fft gitlab ...` (fft execs this
        # script directly, argv[0] is its path) or standalone as `gitlab-mr-helper`.
        description=(
            "Read GitLab merge requests and their comments, and stage review actions "
            "(reply/comment/resolve) locally -- review and edit them, and only submit "
            "them via glab after one explicit approval."
        ),
    )
    parser.set_defaults(help_parser=parser)
    sub = parser.add_subparsers(dest="command", required=False)

    mr_p = sub.add_parser("mr", help="read merge requests and their discussion threads")
    mr_p.set_defaults(help_parser=mr_p)
    mr_sub = mr_p.add_subparsers(dest="mr_command", required=False)
    mr_sub.add_parser("help", help="show this help message")

    mr_list_p = mr_sub.add_parser("list", help="list merge requests")
    mr_list_p.add_argument("--repo", help="OWNER/REPO; default: parsed from the git remote in cwd")
    mr_list_p.add_argument("--state", choices=["opened", "merged", "closed", "all"])

    mr_view_p = mr_sub.add_parser("view", help="show one merge request")
    mr_view_p.add_argument("mr", help="merge request IID, e.g. 42")
    mr_view_p.add_argument("--repo", help="OWNER/REPO; default: parsed from the git remote in cwd")

    mr_diff_p = mr_sub.add_parser("diff", help="show one merge request's diff")
    mr_diff_p.add_argument("mr", help="merge request IID, e.g. 42")
    mr_diff_p.add_argument("--repo", help="OWNER/REPO; default: parsed from the git remote in cwd")

    mr_comments_p = mr_sub.add_parser(
        "comments",
        help="list a merge request's discussion threads, with the discussion ids `queue add` needs",
    )
    mr_comments_p.add_argument("mr", help="merge request IID, e.g. 42")
    mr_comments_p.add_argument("--repo", help="OWNER/REPO; default: parsed from the git remote in cwd")
    mr_comments_p.add_argument("--unresolved-only", action="store_true")

    queue_p = sub.add_parser("queue", help="manage the local review-action queue")
    queue_p.set_defaults(help_parser=queue_p)
    queue_sub = queue_p.add_subparsers(dest="queue_command", required=False)
    queue_sub.add_parser("help", help="show this help message")

    add_p = queue_sub.add_parser("add", help="stage a new review action -- nothing is sent")
    add_p.set_defaults(help_parser=add_p)
    add_sub = add_p.add_subparsers(dest="action", required=False)
    add_sub.add_parser("help", help="show this help message")

    reply_p = add_sub.add_parser("reply", help="stage a reply to an existing discussion thread")
    reply_p.add_argument("mr", help="merge request IID, e.g. 42")
    reply_p.add_argument("--discussion", required=True, help="discussion id, see `glab mr note list`")
    _add_body_args(reply_p, required=True)
    reply_p.add_argument("--repo", help="OWNER/REPO; default: parsed from the git remote in cwd")

    comment_p = add_sub.add_parser(
        "comment",
        help="stage a new top-level or inline diff MR comment (--file/--line for the latter)",
    )
    comment_p.add_argument("mr", help="merge request IID, e.g. 42")
    _add_body_args(comment_p, required=True)
    comment_p.add_argument("--repo", help="OWNER/REPO; default: parsed from the git remote in cwd")
    comment_p.add_argument(
        "--file", help="file path for an inline diff comment, e.g. src/main/java/Foo.java; omit for a plain top-level comment"
    )
    comment_p.add_argument(
        "--line",
        help="line on the new/added side: a single line like 42, or a range like 10:15 (multiline comment); requires --file",
    )
    comment_p.add_argument(
        "--old-line", help="line on the removed/old side, for commenting on a deleted line; requires --file, mutually exclusive with --line"
    )

    resolve_p = add_sub.add_parser("resolve", help="stage resolving a discussion thread")
    resolve_p.add_argument("mr", help="merge request IID, e.g. 42")
    resolve_p.add_argument("--discussion", required=True, help="discussion id, see `glab mr note list`")
    resolve_p.add_argument("--repo", help="OWNER/REPO; default: parsed from the git remote in cwd")

    list_p = queue_sub.add_parser("list", help="list queued items")
    list_p.add_argument("--project", help="only show items for OWNER/REPO")

    show_p = queue_sub.add_parser("show", help="show one queued item in full")
    show_p.add_argument("item_id")

    edit_p = queue_sub.add_parser("edit", help="open $EDITOR on a queued item's file")
    edit_p.add_argument("item_id")

    remove_p = queue_sub.add_parser("remove", help="discard a queued item -- it is never sent")
    remove_p.add_argument("item_id")

    submit_p = queue_sub.add_parser(
        "submit",
        help="show the selected items in full once more and, only after an explicit y/N, send them via glab",
    )
    submit_p.add_argument("items", nargs="*", help="item ids to submit")
    submit_p.add_argument("--all", action="store_true", help="submit every queued item (optionally scoped by --project)")
    submit_p.add_argument("--project", help="scope --all to items of OWNER/REPO")

    auth_p = sub.add_parser("auth", help="wraps `glab auth` -- login itself stays a direct `glab auth login` call")
    auth_p.set_defaults(help_parser=auth_p)
    auth_sub = auth_p.add_subparsers(dest="auth_command", required=False)
    auth_sub.add_parser("status", help="wraps `glab auth status`")
    auth_sub.add_parser("help", help="show this help message")

    sub.add_parser("help", help="show this help message")

    return parser


def _add_body_args(parser: argparse.ArgumentParser, required: bool) -> None:
    group = parser.add_mutually_exclusive_group(required=required)
    group.add_argument("--body", help="comment text; pass '-' to read from stdin")
    group.add_argument("--body-file", help="path to a file with the comment text")


def _resolve_body(args: argparse.Namespace) -> str:
    body_file = getattr(args, "body_file", None)
    if body_file:
        return Path(body_file).read_text(encoding="utf-8")
    body = getattr(args, "body", None)
    if body == "-":
        return sys.stdin.read()
    return body or ""


def _print_item(item: queue.QueueItem) -> None:
    print(f"id:        {item.id}")
    print(f"type:      {item.type}")
    print(f"project:   {item.project}")
    print(f"mr:        !{item.mr}")
    if item.discussion:
        print(f"discussion: {item.discussion}")
    if item.file:
        loc = item.line or (f"old:{item.old_line}" if item.old_line else "")
        print(f"file:      {item.file}" + (f":{loc}" if loc else ""))
    print(f"created:   {item.created_at}")
    print(f"path:      {item.path}")
    if item.body.strip():
        print("body:")
        for line in item.body.splitlines():
            print(f"  {line}")


_MR_STATE_FLAGS = {"opened": None, "merged": "--merged", "closed": "--closed", "all": "--all"}


def cmd_mr_list(args: argparse.Namespace) -> int:
    gl_args = ["mr", "list"]
    if args.repo:
        gl_args += ["-R", args.repo]
    flag = _MR_STATE_FLAGS[args.state or "opened"]
    if flag:
        gl_args.append(flag)
    return glabclient.passthrough(gl_args)


def cmd_mr_view(args: argparse.Namespace) -> int:
    gl_args = ["mr", "view", args.mr]
    if args.repo:
        gl_args += ["-R", args.repo]
    return glabclient.passthrough(gl_args)


def cmd_mr_diff(args: argparse.Namespace) -> int:
    gl_args = ["mr", "diff", args.mr]
    if args.repo:
        gl_args += ["-R", args.repo]
    return glabclient.passthrough(gl_args)


def cmd_mr_comments(args: argparse.Namespace) -> int:
    raw = glabclient.mr_note_list_json(args.mr, args.repo)
    print(mr.format_comments(raw, unresolved_only=args.unresolved_only))
    return 0


def cmd_add(args: argparse.Namespace) -> int:
    project = glabclient.resolve_project(args.repo)
    body = _resolve_body(args) if args.action != "resolve" else ""
    discussion = getattr(args, "discussion", None)
    file = getattr(args, "file", None)
    line = getattr(args, "line", None)
    old_line = getattr(args, "old_line", None)
    item = queue.add(
        project=project,
        type_=args.action,
        mr=args.mr,
        discussion=discussion,
        body=body,
        file=file,
        line=line,
        old_line=old_line,
    )
    print(f"[{item.id}] queued {item.type} -> {item.target()}  (not sent yet)")
    if item.body.strip():
        print("body:")
        for line in item.body.splitlines():
            print(f"  {line}")
    return 0


def cmd_list(args: argparse.Namespace) -> int:
    items = queue.list_items(project=args.project)
    if not items:
        print("queue is empty")
        return 0
    for it in items:
        first_line = next((l for l in it.body.splitlines() if l.strip()), "")
        if len(first_line) > 60:
            first_line = first_line[:57] + "..."
        print(f"{it.id}  {it.type:8}  {it.target():45}  {first_line}")
    return 0


def cmd_show(args: argparse.Namespace) -> int:
    _print_item(queue.find(args.item_id))
    return 0


def cmd_edit(args: argparse.Namespace) -> int:
    item = queue.find(args.item_id)
    editor = os.environ.get("EDITOR")
    if not editor:
        print(f"$EDITOR is not set. Edit this file directly, then run `queue show {item.id}` to check it:")
        print(f"  {item.path}")
        return 1
    subprocess.run([editor, str(item.path)])
    _print_item(queue.find(args.item_id))
    return 0


def cmd_remove(args: argparse.Namespace) -> int:
    queue.remove(args.item_id)
    print(f"[{args.item_id}] removed, was never sent")
    return 0


def cmd_submit(args: argparse.Namespace) -> int:
    if args.all:
        items = queue.list_items(project=args.project)
    else:
        if not args.items:
            print("no item ids given; pass --all or one or more item ids", file=sys.stderr)
            return 2
        items = [queue.find(i) for i in args.items]

    if not items:
        print("nothing to submit")
        return 0

    print(f"About to submit {len(items)} item(s) to GitLab:\n")
    for it in items:
        print(f"[{it.id}] {it.type} -> {it.target()}")
        if it.body.strip():
            for line in it.body.splitlines():
                print(f"    {line}")
        print()

    answer = input("Submit ALL of the above? [y/N] ").strip().lower()
    if answer != "y":
        print("Aborted -- nothing was sent. Items remain queued.")
        return 1

    failures = []
    for it in items:
        try:
            if it.type == "reply":
                glabclient.create_note(it.project, it.mr, it.body, reply_to=it.discussion)
            elif it.type == "comment":
                glabclient.create_note(it.project, it.mr, it.body, file=it.file, line=it.line, old_line=it.old_line)
            elif it.type == "resolve":
                glabclient.resolve_discussion(it.project, it.mr, it.discussion)
            queue.remove(it.id)
            print(f"[{it.id}] done")
        except glabclient.GlabError as e:
            print(f"[{it.id}] FAILED: {e}", file=sys.stderr)
            failures.append(it.id)

    if failures:
        print(f"\n{len(failures)} item(s) failed and remain queued: {', '.join(failures)}", file=sys.stderr)
        return 1
    return 0


def cmd_auth_status(args: argparse.Namespace) -> int:
    print(glabclient.auth_status())
    return 0


def _show_help(args: argparse.Namespace) -> int:
    args.help_parser.print_help()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command is None or args.command == "help":
        return _show_help(args)

    try:
        if args.command == "mr":
            if args.mr_command is None or args.mr_command == "help":
                return _show_help(args)
            return {
                "list": cmd_mr_list,
                "view": cmd_mr_view,
                "diff": cmd_mr_diff,
                "comments": cmd_mr_comments,
            }[args.mr_command](args)
        if args.command == "queue":
            if args.queue_command is None or args.queue_command == "help":
                return _show_help(args)
            if args.queue_command == "add":
                if args.action is None or args.action == "help":
                    return _show_help(args)
            return {
                "add": cmd_add,
                "list": cmd_list,
                "show": cmd_show,
                "edit": cmd_edit,
                "remove": cmd_remove,
                "submit": cmd_submit,
            }[args.queue_command](args)
        if args.command == "auth":
            if args.auth_command is None or args.auth_command == "help":
                return _show_help(args)
            if args.auth_command == "status":
                return cmd_auth_status(args)
    except (glabclient.GlabError, LookupError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    parser.error("unknown command")
    return 2
