"""Thin subprocess wrapper around `glab`.

`fft gitlab` is a closed system: the user never has to call `glab` (or know its
flags) directly -- this module is the only place that does. glab already owns
GitLab auth for any host (`glab auth login --hostname ...`), so this module
never touches credentials itself.
"""
from __future__ import annotations

import shutil
import subprocess


class GlabError(RuntimeError):
    pass


def require_glab() -> None:
    if shutil.which("glab") is None:
        raise GlabError(
            "glab is not on PATH. Install it (e.g. `brew install glab`), then run "
            "`glab auth login --hostname <your-gitlab-host>` once."
        )


def _run(args: list[str]) -> str:
    require_glab()
    result = subprocess.run(["glab", *args], capture_output=True, text=True)
    if result.returncode != 0:
        raise GlabError(result.stderr.strip() or f"glab {' '.join(args)} failed with exit {result.returncode}")
    return result.stdout


def passthrough(args: list[str]) -> int:
    """Run a glab command with its stdout/stderr/exit-code passed straight through.

    Used for read-only commands (mr list/view/diff) where glab's own terminal
    output is already what the user should see -- no need to recreate it.
    """
    require_glab()
    return subprocess.run(["glab", *args]).returncode


def create_note(
    project: str,
    mr: str,
    body: str,
    reply_to: str | None = None,
    file: str | None = None,
    line: str | None = None,
    old_line: str | None = None,
) -> str:
    args = ["mr", "note", mr, "-R", project, "-m", body]
    if reply_to:
        args += ["--reply", reply_to]
    if file:
        args += ["--file", file]
        if line:
            args += ["--line", line]
        if old_line:
            args += ["--old-line", old_line]
    return _run(args)


def resolve_discussion(project: str, mr: str, discussion: str) -> str:
    return _run(["mr", "note", "resolve", mr, discussion, "-R", project])


def mr_note_list_json(mr: str, repo: str | None) -> str:
    args = ["mr", "note", "list", mr, "-F", "json"]
    if repo:
        args += ["-R", repo]
    return _run(args)


def auth_status() -> str:
    return _run(["auth", "status"])


def resolve_project(explicit: str | None) -> str:
    if explicit:
        return explicit
    try:
        result = subprocess.run(
            ["git", "config", "--get", "remote.origin.url"],
            capture_output=True,
            text=True,
            check=True,
        )
    except (subprocess.CalledProcessError, FileNotFoundError):
        raise GlabError(
            "no --repo given and no git remote 'origin' found in the current directory; "
            "pass --repo OWNER/REPO (or OWNER/GROUP/REPO for a nested namespace) explicitly"
        )
    project = _parse_project_from_remote(result.stdout.strip())
    if not project:
        raise GlabError(
            f"could not parse an OWNER/REPO project out of remote url {result.stdout.strip()!r}; "
            "pass --repo explicitly"
        )
    return project


def _parse_project_from_remote(url: str) -> str | None:
    url = url.strip()
    if url.endswith(".git"):
        url = url[: -len(".git")]
    if url.startswith("git@") or (":" in url and "://" not in url):
        _, _, path = url.partition(":")
    elif "://" in url:
        _, _, rest = url.partition("://")
        _, _, path = rest.partition("/")
    else:
        return None
    path = path.strip("/")
    return path or None
