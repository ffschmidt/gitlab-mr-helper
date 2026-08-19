# gitlab-mr-helper

A tool for reviewing GitLab merge requests. It's a **closed system**: everything you need --
reading MRs and their comments, and posting replies/comments/resolves -- goes through this
tool's own commands. You never have to call [`glab`](https://gitlab.com/gitlab-org/cli) or
know its flags, even though `glab` is what runs underneath to actually reach GitLab.

Same code, two ways to run it -- pick whichever fits:

- **standalone**: `gmh ...` (any machine, `glab` is the only real dependency)
- **as an `fft` command component**: `fft gitlab ...` (if you already use the
  [`fft`](https://github.com/Joessst-Dev/fft-cli) CLI and want it alongside its other
  commands)

Every example below is written as `gmh ...`; substitute `fft gitlab ...` if that's how you
installed it -- the commands, flags and behavior are identical either way.

## Why this exists

`glab` already does almost everything needed for MR review -- listing/viewing/diffing MRs,
listing discussions, posting notes, resolving threads. What it doesn't do is stop between
drafting a comment and it landing on GitLab: `glab mr note create`/`resolve` post
**immediately**. That gap matters most exactly when a comment wasn't typed by a human at
the keyboard (e.g. drafted by an agent on your behalf). This tool wraps `glab` end-to-end
and adds that missing stop for anything that writes.

## Prerequisites

- Python 3.9+ (stdlib only at runtime -- no third-party Python dependencies).
- [`glab`](https://gitlab.com/gitlab-org/cli), authenticated: `glab auth login --hostname
  <your-gitlab-host>`. Any GitLab instance `glab` can log into works; the host isn't
  hardcoded anywhere in this tool. Credentials live in `glab`'s own config
  (`~/.config/glab-cli/config.yml`) -- this tool never stores or sees a token itself.

## Install

Standalone (puts `gmh` on your `PATH`), no checkout needed:

```sh
pipx install git+https://github.com/ffschmidt/gitlab-mr-helper.git   # recommended -- isolated environment
# or: pip install --user git+https://github.com/ffschmidt/gitlab-mr-helper.git
# from a local checkout instead: pipx install . / pip install --user .
```

As an `fft` component, from the published release (no checkout needed):

```sh
fft component install ffschmidt/gitlab-mr-helper
# pin a version: fft component install ffschmidt/gitlab-mr-helper@v0.3.0
```

Or from a local checkout:

```sh
fft component install --path .
```

## Reading

```sh
gmh mr list                     # open MRs in the current project (from the git remote)
gmh mr list --state all         # or: opened (default) | merged | closed
gmh mr view 42                  # title, author, labels, ...
gmh mr diff 42                  # the diff
gmh mr comments 42              # every discussion thread: id, author, resolved?, full text
gmh mr comments 42 --unresolved-only
```

`gmh mr comments` is the one to use before staging a reply/resolve -- it prints the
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
gmh queue add reply 42 --discussion abc12345 --body "Good catch, fixed in the next push."
gmh queue add comment 42 --body "LGTM overall, one nit below."
gmh queue add resolve 42 --discussion abc12345

# inline diff comments -- new discussion threads on a specific file/line, not replies
gmh queue add comment 42 --file src/main/java/Foo.java --line 42 \
  --body "This needs refactoring"
gmh queue add comment 42 --file src/main/java/Foo.java --line 10:15 \
  --body "Extract this block"                          # multiline range, "start:end"
gmh queue add comment 42 --file src/main/java/Foo.java --old-line 7 \
  --body "Why was this removed?"                        # comment on the removed/old side

# 2. review / edit the queue
gmh queue list
gmh queue show <item-id>
gmh queue edit <item-id>      # opens $EDITOR on the queued item's file directly

# 3. submit -- prints the full batch, then asks a single y/N before sending anything
gmh queue submit --all
# or submit only specific items:
gmh queue submit <item-id> [<item-id> ...]

# discard something you staged but changed your mind about
gmh queue remove <item-id>
```

Queued items are plain text files under
`${XDG_STATE_HOME:-~/.local/state}/gitlab-mr-helper/queue/<project>/<item-id>.txt` (the state
dir keeps the project name `gitlab-mr-helper` even though the command is `gmh`) -- a small
header (`type`, `project`, `mr`, `discussion`, `file`, `line`, `old_line`, `created_at`), a
`---` line, then the body. Editing that file by hand works exactly like `queue edit`.

`--file`/`--line`/`--old-line` only apply to `queue add comment` (a new discussion thread);
`--line` and `--old-line` are mutually exclusive and both require `--file` -- rejected
immediately, before anything is staged.

`--repo OWNER/REPO` (or `OWNER/GROUP/REPO` for a nested namespace) is optional on `queue add
reply/comment/resolve`; without it, the project is parsed from the `origin` git remote of
the current directory, same as `glab` itself.

`gmh auth status` is a thin wrapper around `glab auth status`; logging in stays a
direct `glab auth login` call so token handling isn't duplicated here.

## Note

`glab mr note resolve` is marked experimental by GitLab CLI itself; if it misbehaves, the
error from `glab` is surfaced as-is and the queued item stays queued (it's not silently
dropped on failure).

## Releasing a new version

`fft component install owner/repo` only accepts a GitHub *release*, matched by exact asset
filename (verified against `fft-cli`'s own source, `internal/component/install.go`/
`archive.go` -- not guessed from docs):

- one archive per platform, named exactly
  `fft-component-gitlab_<version-without-v>_<os>_<arch>.tar.gz` (`.zip` on Windows) --
  `gitlab` is `component.yaml`'s `name:` field, not the repo name. `<os>`/`<arch>` must match
  Go's `runtime.GOOS`/`GOARCH` values.
- flat archive layout, no wrapping directory: `component.yaml` and `bin/` at the archive
  root. The executable bit on `bin/gmh` must already be set when the archive is created.
- a `checksums.txt` release asset (exact name), one `<sha256>  <filename>` line per archive,
  SHA256 over the raw archive bytes. A release without one is refused at install time.

Since this component is pure Python (byte-identical everywhere), one build serves every
platform -- just repackage it under each platform's filename instead of cross-compiling:

```sh
version=$(grep '^version:' component.yaml | awk '{print $2}')
stage=$(mktemp -d) && mkdir -p "$stage/bin"
cp component.yaml "$stage/" && cp bin/gmh "$stage/bin/" && chmod +x "$stage/bin/gmh"
cp -r fft_gitlab "$stage/" # *.py only, no __pycache__

dist=$(mktemp -d)
for platform in darwin_amd64 darwin_arm64 linux_amd64 linux_arm64; do
  (cd "$stage" && tar czf "$dist/fft-component-gitlab_${version}_${platform}.tar.gz" component.yaml bin fft_gitlab)
done
(cd "$stage" && zip -qr "$dist/fft-component-gitlab_${version}_windows_amd64.zip" component.yaml bin fft_gitlab)
(cd "$dist" && shasum -a 256 *.tar.gz *.zip > checksums.txt)
```

Then: bump `version:` in `component.yaml` (and `pyproject.toml`), commit, `git tag v<version>
&& git push origin v<version>`, and create a GitHub release for that tag with every file in
`$dist` attached (all `.tar.gz`/`.zip` archives plus `checksums.txt`).
