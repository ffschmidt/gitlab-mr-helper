# gitlab

An `fft` command component (`fft gitlab ...`) for reviewing GitLab merge requests. It's a
**closed system**: everything you need -- reading MRs and their comments, and posting
replies/comments/resolves -- goes through `fft gitlab`. You never have to call
[`glab`](https://gitlab.com/gitlab-org/cli) or know its flags, even though `glab` is what
this component uses under the hood to actually reach GitLab.

## Why this exists

`glab` already does almost everything needed for MR review -- listing/viewing/diffing MRs,
listing discussions, posting notes, resolving threads. What it doesn't do is stop between
drafting a comment and it landing on GitLab: `glab mr note create`/`resolve` post
**immediately**. That gap matters most exactly when a comment wasn't typed by a human at
the keyboard (e.g. drafted by an agent on your behalf). This component wraps `glab`
end-to-end and adds that missing stop for anything that writes.

## Prerequisites

- Python 3 (stdlib only, no extra pip install).
- [`glab`](https://gitlab.com/gitlab-org/cli), authenticated: `glab auth login --hostname
  <your-gitlab-host>`. Any GitLab instance `glab` can log into works; the host isn't
  hardcoded anywhere in this component. Credentials live in `glab`'s own config
  (`~/.config/glab-cli/config.yml`) -- this component never stores or sees a token itself.

## Install

```sh
fft component install --path .
```

## Reading

```sh
fft gitlab mr list                     # open MRs in the current project (from the git remote)
fft gitlab mr list --state all         # or: opened (default) | merged | closed
fft gitlab mr view 42                  # title, author, labels, ...
fft gitlab mr diff 42                  # the diff
fft gitlab mr comments 42              # every discussion thread: id, author, resolved?, full text
fft gitlab mr comments 42 --unresolved-only
```

`fft gitlab mr comments` is the one to use before staging a reply/resolve -- it prints the
discussion id (an 8-character prefix) each thread needs below. For a diff/inline thread it
also prints the file and line(s) it's anchored to, e.g.:

```
[30fd941e] unresolved  src/main/java/.../OrderService.java:146
  a.libert  2026-08-17T12:44:03.443Z
    Die Konflikt-Erkennung steht auf zwei ungeprüften Annahmen: ...
```

a multiline thread shows a range (`...:140-150`), and a comment on a removed line shows
`...:100 (old)`. A thread with no file/line is a general, non-diff MR comment.

## Writing: stage -> edit -> submit

Nothing reaches GitLab until you type `y` at `queue submit`.

```sh
# 1. stage actions -- purely local, nothing is sent
fft gitlab queue add reply 42 --discussion abc12345 --body "Good catch, fixed in the next push."
fft gitlab queue add comment 42 --body "LGTM overall, one nit below."
fft gitlab queue add resolve 42 --discussion abc12345

# inline diff comments -- new discussion threads on a specific file/line, not replies
fft gitlab queue add comment 42 --file src/main/java/Foo.java --line 42 \
  --body "This needs refactoring"
fft gitlab queue add comment 42 --file src/main/java/Foo.java --line 10:15 \
  --body "Extract this block"                          # multiline range, "start:end"
fft gitlab queue add comment 42 --file src/main/java/Foo.java --old-line 7 \
  --body "Why was this removed?"                        # comment on the removed/old side

# 2. review / edit the queue
fft gitlab queue list
fft gitlab queue show <item-id>
fft gitlab queue edit <item-id>      # opens $EDITOR on the queued item's file directly

# 3. submit -- prints the full batch, then asks a single y/N before sending anything
fft gitlab queue submit --all
# or submit only specific items:
fft gitlab queue submit <item-id> [<item-id> ...]

# discard something you staged but changed your mind about
fft gitlab queue remove <item-id>
```

Queued items are plain text files under
`${XDG_STATE_HOME:-~/.local/state}/fft-gitlab/queue/<project>/<item-id>.txt` -- a small
header (`type`, `project`, `mr`, `discussion`, `file`, `line`, `old_line`, `created_at`), a
`---` line, then the body. Editing that file by hand works exactly like `queue edit`.

`--file`/`--line`/`--old-line` only apply to `queue add comment` (a new discussion thread);
`--line` and `--old-line` are mutually exclusive and both require `--file` -- `fft` rejects
the combination immediately, before anything is staged.

`--repo OWNER/REPO` (or `OWNER/GROUP/REPO` for a nested namespace) is optional on `queue add
reply/comment/resolve`; without it, the project is parsed from the `origin` git remote of
the current directory, same as `glab` itself.

`fft gitlab auth status` is a thin wrapper around `glab auth status`; logging in stays a
direct `glab auth login` call so token handling isn't duplicated here.

## Note

`glab mr note resolve` is marked experimental by GitLab CLI itself; if it misbehaves, the
error from `glab` is surfaced as-is and the queued item stays queued (it's not silently
dropped on failure).
