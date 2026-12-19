# devklean
Safely reclaim disk space from regenerable dev artifacts, moved to the system trash, never `rm -rf`.

[![CI](https://github.com/smurftyy/devklean/actions/workflows/ci.yml/badge.svg)](https://github.com/smurftyy/devklean/actions/workflows/ci.yml)
[![PyPI version](https://img.shields.io/pypi/v/devklean.svg)](https://pypi.org/project/devklean/)
[![Python versions](https://img.shields.io/pypi/pyversions/devklean.svg)](https://pypi.org/project/devklean/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://github.com/smurftyy/devklean/blob/main/LICENSE)
[![Website](https://img.shields.io/website?url=https%3A%2F%2Fdevklean.smurftyy.dev&up_message=online&up_color=green&down_message=offline&down_color=red&label=Landing%20Page)](https://devklean.smurftyy.dev)

**Reclaim disk space by safely cleaning up development artifacts** — `node_modules`, `.venv`, build caches, and other regenerable directories — with a trash-backed safety net so nothing is ever lost to a typo.

![devklean in action](docs/assets/devklean.png)

<!-- TODO: insert terminal recording GIF of `devklean clean` here -->

## Why

Development trees accumulate gigabytes of regenerable junk. `devklean` finds it, shows you exactly what it found and how big it is, and removes it **to your native system trash** — the Recycle Bin on Windows, Trash on macOS, the freedesktop trash on Linux — not `rm -rf`, so a mistaken delete is recoverable from your trash. It refuses to touch dangerous paths, makes large deletions require an explicit typed confirmation, and keeps a history of what it removed.

## Installation

```bash
# Recommended: isolated install as a standalone CLI tool
pipx install devklean

# Or into the current environment
pip install devklean
```

Requires Python 3.8+. Runtime dependencies are `send2trash` (used for all deletions) and `tomli` (only on Python < 3.11). `zstandard` is an optional dependency, only needed for `compress_format = "zstd"` — see [Compression](#compression).

## Quick start

```bash
# See what could be cleaned under the current directory — no changes made
devklean scan

# Scan and delete (with confirmation), moving items to the trash
devklean clean

# Preview a clean without deleting anything
devklean clean --dry-run
```

## Commands

| Command | What it does |
| --- | --- |
| `devklean scan [PATH]` | Find cleanable directories and report sizes. Never deletes. |
| `devklean clean [PATH]` | Scan, then delete (to trash) after confirmation. |
| `devklean analyze [PATH]` | Scan and report a signature-backed analysis: risk, staleness, structural issues, workspace health. |
| `devklean explain PATH` | Explain what a single directory is, using the artifact-signature registry. |
| `devklean restore` | Explain how to recover deleted items from your system trash. |
| `devklean history` | Show previous cleanup operations (timestamp, size, strategy, item count, compressed archives). |
| `devklean stats` | Summarise cleanup activity: space reclaimed, operations, items, compressed archives and a breakdown by artifact type. |
| `devklean doctor` | Inspect and repair the deletion metadata store. |
| `devklean --version` | Print the version. |

**Default command:** running `devklean` with no subcommand defaults to `clean` — so `devklean` is `devklean clean`, and `devklean ~/code` is `devklean clean ~/code`. As a convenience, a bare `devklean --dry-run` (without `-i`) is treated as a `scan` preview.

### `scan`

```bash
devklean scan                 # scan current directory
devklean scan ~/projects      # scan a specific path
devklean scan --json          # machine-readable output for tooling
```

If Docker is installed and its daemon is running, `scan` also prints a
**Docker** section with the output of `docker system df` (images, containers,
local volumes, build cache) and how much Docker reports as reclaimable. This is
read-only: devklean never removes Docker data, the figures are not added to the
scan total, and nothing in that section is restorable from the trash. When
Docker is not installed or not running, the section is omitted. In `--json`
output the report appears under a `docker` key (see
[`examples/scan.schema.json`](examples/scan.schema.json)). Set `docker = false`
under `[defaults]` to turn this off.

### `clean`

```bash
devklean clean                  # scan + delete with a y/N confirmation
devklean clean ~/projects       # clean a specific path
devklean clean --dry-run        # show what *would* be deleted; delete nothing
devklean clean -i               # interactive: pick items in a TUI (Linux/macOS only)
devklean clean --allow-symlinks # permit deleting symlinked targets (blocked by default)
devklean clean -y               # skip the y/N prompt (large deletions still require typing DELETE)
devklean clean --compress       # compress eligible directories (gzip) before sending them to trash
```

| Flag | Meaning |
| --- | --- |
| `--dry-run` | Report what would be deleted; make no changes. Output says "would delete". |
| `-i`, `--interactive` | Choose items in a terminal UI (SPACE select, A all, D none, ENTER confirm, Q quit). **Linux/macOS only** — see [Platform support](#platform-support). |
| `--allow-symlinks` | Allow deleting symbolic links. Off by default (symlinks are blocked). |
| `-y`, `--yes` | Skip the standard confirmation. Deletions over the size threshold still require typing `DELETE`. |
| `--compress` | Compress eligible directories into a sibling archive before trashing them, shrinking their footprint in trash. Off by default — see [Compression](#compression). |

### `analyze`

```bash
devklean analyze                 # analyze the current directory
devklean analyze ~/projects      # analyze a specific path
devklean analyze --verbose       # also print the workspace-health formula and its raw inputs
```

Scans like `scan`/`clean`, then cross-references every cleanable directory against the artifact-signature registry (the same data `explain` uses) and buckets each into:

- **Recognized** — has a registry entry: shown with its risk tier, ecosystem, and a staleness estimate for its parent project (last git commit date, falling back to the newest source-file mtime).
- **Not recognized** — no registry entry, so no risk/confidence verdict is given.

It also flags project roots with conflicting package-manager lockfiles (e.g. both `package-lock.json` and `pnpm-lock.yaml` present) and prints an overall **workspace health** score from 0-100, weighted by recognized directories' risk and size. `analyze` never deletes anything — it's a read-only report. When Docker disk usage is available it is listed at the end of the report, outside the health score.

### `explain`

```bash
devklean explain node_modules          # explain a directory relative to the current path
devklean explain ~/code/app/.next      # explain an absolute path
```

Looks up the given path's directory name in the artifact-signature registry and prints what it is: ecosystem, what generates it, how to regenerate it, risk tier, confidence, and the rationale behind the entry. An unrecognized directory gets no fabricated risk or confidence verdict.

### `restore`

devklean moves items to your operating system's own trash, which the OS owns —
so recovery is done through your file manager's trash, not through devklean.
This command just shows you how:

```bash
devklean restore   # explains how to recover from the Recycle Bin / Trash
```

- **Windows** — open the Recycle Bin and restore the item.
- **macOS** — open Trash in Finder and "Put Back".
- **Linux** — open Trash in your file manager and restore.

If the item was deleted with `--compress`, what lands in trash is a `.tar.gz`
(or `.tar.zst`, if `compress_format = "zstd"`) archive rather than the original
directory — restore the archive from trash, then extract it to the original
path yourself, e.g. `tar -xzf <name>.tar.gz`. devklean does not decompress
automatically (yet).

When your history contains compressed items, `restore` lists the most recent
ones with the archive file name to look for in the trash and the exact command
that extracts it. Archive names start with a dot (for example
`.node_modules-9j53_3ut.tar.gz`), so enable hidden files in your file manager
if it does not show them.

Run `devklean history` to see what was removed and when.

### `history`

```bash
devklean history            # human-readable table of past cleanups
devklean history --verbose  # also list every item, its archive name and extract command
devklean history --json     # machine-readable, including per-item archive details
```

The `ARCHIVED` column counts items that went to the trash as compressed
archives rather than as the original directory.

### `stats`

```bash
devklean stats                 # all-time totals and a breakdown by artifact type
devklean stats --since 30d     # add a column for the last 30 days (also 12h, 4w)
devklean stats --since 2026-11-01
devklean stats --json          # machine-readable
```

Reads the same deletion metadata as `history`. Sizes are measured before
cleaning, and the space returns to your disk once you empty the trash.
Restores from the trash happen outside devklean, so they are not counted.
Corrupt metadata records are skipped and reported, as in `history`.

### `doctor`

```bash
devklean doctor        # report corrupt metadata; prompt before removing it
devklean doctor --yes  # remove corrupt records without prompting
```

`doctor` also reports whether Docker disk usage can be read (installed, daemon
running, or timed out) so a missing Docker section in `scan` or `analyze` can be
explained.

## Usage example

```text
$ devklean clean ~/code/my-app
devklean scanning /home/me/code/my-app...

TYPE                   SIZE  PATH
──────────────────────────────────────────────────────────────────────
Node.js              612.0 MB  /home/me/code/my-app/node_modules
Python venv          188.0 MB  /home/me/code/my-app/.venv
Build output          34.0 MB  /home/me/code/my-app/dist
──────────────────────────────────────────────────────────────────────
TOTAL                834.0 MB

Delete 3 directories (~834.0 MB)? (y/N) y

  ✓ /home/me/code/my-app/node_modules
  ✓ /home/me/code/my-app/.venv
  ✓ /home/me/code/my-app/dist

✓ Moved 3 directories (~834.0 MB) to the trash.
  Empty the trash to get the disk space back.
```

<!-- TODO: insert terminal recording GIF of interactive mode (`devklean clean -i`) here -->

## Devklean BT (Bittensor)

Bittensor-aware disk hygiene and wallet safety checks for developers who run
subnet miners, validators or local chains.

`devklean-bt` finds the disk space that `btcli`, the `bittensor` SDK, miners
and validators leave behind: chain metadata caches, debug logs and exports,
Hugging Face models, subtensor build output, local network chain state and
rotated pm2 logs. It also reports the size of a synced node's chain data and
of subtensor Docker images and volumes. Wallets and keys are never
touched, and every item goes through the same trash and history path as
`devklean clean`. `devklean-bt doctor` checks wallets for key files other users
can read, an unencrypted coldkey and wallets inside a Git repository, and says
when it could not check everything.

```bash
devklean-bt scan                  # read-only report
devklean-bt clean --dry-run       # show the plan
devklean-bt clean                 # move the safe items to the trash
devklean-bt clean --include model-caches --include builds --root ~/code
devklean-bt clean --include localnet  # localnet.sh chain databases, when no node runs
devklean-bt clean --include pm2-logs  # rotated pm2 miner and validator logs
devklean-bt doctor                # wallet safety check; exit 0 ok, 1 warnings, 2 incomplete
```

See [docs/devklean-bt.md](docs/devklean-bt.md) for the rules, the wallet
protection, the sources each location was taken from, and a
[validation run](docs/devklean-bt.md#validation-run) against the real
`bittensor` and `bittensor-cli` tools.

## Platform support

`devklean` runs on **Linux, macOS, and Windows**. All core commands — `scan`,
`clean`, `analyze`, `explain`, `history`, `doctor`, and `restore` — work on
every platform.

**Known limitation:** interactive mode (`-i` / `--interactive`) is **Linux/macOS
only** for now. It is built on Python's `curses` module, which is not available
on Windows. Running `devklean clean -i` on Windows prints a clear message and
exits without making changes, rather than crashing — use `devklean clean`
(non-interactive) instead. Windows support for interactive mode may come in a
future release.

## Configuration

`devklean` reads TOML config with the precedence **project > global > built-in defaults**:

1. A project file `.devklean.toml`, discovered by walking up from the current directory.
2. The global file `~/.config/devklean/config.toml` (or `$XDG_CONFIG_HOME/devklean/config.toml`).

```toml
# ~/.config/devklean/config.toml or ./.devklean.toml

# Directory names to never touch (merged into the ignore list)
exclude = ["node_modules", ".git"]

[defaults]
dry_run = false
interactive = false
default_yes = false          # skip the y/N prompt (the large-deletion DELETE gate still applies)
compress = false             # compress eligible directories before trashing them
compress_min_size = 10485760 # bytes; directories smaller than this are trashed uncompressed (default 10 MiB)
compress_format = "gzip"     # "gzip" (stdlib, default) or "zstd" (needs the devklean[zstd] extra)
theme = "default"            # "default" or "mono"
docker = true                # report Docker disk usage (read-only) in scan, analyze and doctor
confirm_threshold = 1073741824   # bytes; deletions >= this require typing DELETE (default 1 GiB)
path = "."

[targets]
exclude = ["dist"]           # remove built-in target *types*
[targets.custom]
".turbo" = "Turborepo cache" # add custom target directory types

[ignore]
paths = ["/keep/this/node_modules"]   # absolute paths to skip
directories = ["vendor"]              # directory names to skip
```

Scalar keys from the project file override the global file; list keys (`exclude`, `ignore.*`) are unioned. Unknown keys and malformed TOML produce a warning rather than a crash.

Color follows the `theme` setting and is automatically disabled when output is piped or `NO_COLOR` is set.

## Compression

Common artifacts (`node_modules`, `.venv`, `.next`, build caches) often compress
to a fraction of their on-disk size. Pass `--compress` (or set `compress = true`
in config) and devklean will archive each eligible directory into a sibling
`.tar.gz` (gzip, the default) before sending *that* to trash instead of the raw
directory — shrinking how much space the deletion actually occupies in trash
before it's emptied. `zstd` is available as an opt-in format (see below) for a
better compression ratio.

Compression is always ordered for safety: devklean compresses to a temp
archive, verifies it (test-extracts every entry and cross-checks the file
count and total uncompressed size against the source), and only *after*
`send2trash` confirms the archive is in the trash does it remove the original
directory. If compression or verification fails, or `send2trash` itself fails,
the original directory is left completely untouched and the error is reported
per-item — nothing is ever partially deleted.

- Only applies to directories (not symlinks) at or above `compress_min_size`
  (default 10 MiB); smaller directories and files are trashed as-is, since the
  archive/verify overhead rarely pays for itself below that size.
- The archive path, format, original size, and compressed size are recorded in
  deletion metadata, so `history` and `doctor` see compressed deletions the
  same as uncompressed ones.
- Off by default, so existing scripts and habits aren't surprised by archives
  appearing in trash.
- Restoring a compressed item is manual today — see [`restore`](#restore).

### zstd (optional)

```bash
pip install 'devklean[zstd]'
```

```toml
[defaults]
compress = true
compress_format = "zstd"
```

If `compress_format = "zstd"` is set but the `zstandard` package isn't
installed, devklean logs a warning and falls back to gzip rather than
crashing.

## Use with AI agents (MCP)

<!-- mcp-name: io.github.smurftyy/devklean -->

devklean ships an optional [Model Context Protocol](https://modelcontextprotocol.io) server, so
AI agents and MCP clients can find, explain and clean development artifacts through devklean
instead of shell commands. It needs Python 3.10+ (the MCP SDK's minimum); the CLI itself still
supports 3.8+.

```bash
pipx install "devklean[mcp]"     # or: pip install "devklean[mcp]"
devklean-mcp --root ~/code       # stdio server; --root is repeatable
```

**Tools**

| Tool | What it does |
| --- | --- |
| `scan` | Same data as `devklean scan --json`, plus a `scan_id` and an `item_id` per directory. Read-only. |
| `explain` | Same lookup as `devklean explain`. Read-only. |
| `analyze` | Same report as `devklean analyze`: recognized and unrecognized artifacts, staleness, lockfile conflicts, health score. Read-only. |
| `doctor` | Reports corrupt metadata records. Read-only: repair with `devklean doctor` in a terminal. |
| `history` | Previous cleanup operations, newest first. Read-only. |
| `clean` | Moves directories from a recent scan to the trash. Dry run by default. |
| `bittensor_scan` | Only with `--bittensor`. Same data as `devklean-bt scan --json`. Read-only; see [Devklean BT](docs/devklean-bt.md). |
| `bittensor_doctor` | Only with `--bittensor`. Same data as `devklean-bt doctor --json`. Read-only. |

**Safety model**

- Every path must resolve, after following symbolic links, inside an allowed root. Roots come
  from `--root` (default: your home directory); the filesystem root and protected system
  directories are refused as roots.
- `clean` accepts only `item_id`s from a `scan_id` returned in the last 15 minutes
  (`--scan-ttl`), never raw paths.
- Before anything moves, each item is checked again: it still exists, is still inside the
  roots, is not protected or a symbolic link, and has not grown by more than 10% (or 100 MiB)
  since the scan. If any item fails, nothing is moved.
- A real clean needs `dry_run: false` and `confirm: true`. When the client supports
  elicitation, the server also asks the user to approve the listed items.
- Each call is capped at 50 items (`--max-items`) and 10 GiB (`--max-gb`).
- Items go to the system trash through the same pipeline as `devklean clean`, and are recorded
  in `devklean history`. There is no permanent deletion.

**Client setup**

Claude Code:

```bash
claude mcp add --transport stdio devklean -- devklean-mcp --root ~/code
```

Clients that read an `mcpServers` JSON block (use absolute paths; `~` is not expanded there):

```json
{
  "mcpServers": {
    "devklean": {
      "command": "devklean-mcp",
      "args": ["--root", "/home/you/code"]
    }
  }
}
```

Without a global install, `uvx --from "devklean[mcp]" devklean-mcp --root /home/you/code`
runs the server in a temporary environment.

## Logs

`devklean` writes detailed structured logs (commands, scanned/deleted paths, sizes, errors) to:

```
~/.cache/devklean/logs/latest.log   # or $XDG_CACHE_HOME/devklean/logs/latest.log
```

Logs rotate (5 backups) and are kept entirely separate from terminal output.

## FAQ

**Why didn't it delete something?**
`devklean` refuses to delete paths that should never be removed: the filesystem root, your home directory, mounted drive roots, protected system directories (`/etc`, `/usr`, …), and symbolic links. Symlinks can be allowed with `--allow-symlinks`. Each refusal prints the specific reason.

**It asked me to type `DELETE` — why?**
Deletions whose total size meets the `confirm_threshold` (default 1 GiB) require an explicit typed confirmation as an extra guard against large accidental deletes. This gate is intentionally **not** bypassed by `--yes` or `default_yes`; only `--dry-run` skips it.

**Where do deleted files go? Can I get them back?**
Items are moved to your operating system's native trash (Recycle Bin on Windows, Trash on macOS, the freedesktop trash on Linux), not permanently deleted. Recover them through your file manager's trash UI — devklean does not own that trash and can't move items back. Run `devklean history` to see what was removed, or `devklean restore` for recovery instructions.

**How do I exclude a folder?**
Add its name to `exclude` (global or project `.devklean.toml`), or an absolute path to `[ignore].paths`. See [Configuration](#configuration).

**Where are the logs?**
`~/.cache/devklean/logs/latest.log` (see [Logs](#logs)).

**How do I turn off colors?**
Set `NO_COLOR=1`, pipe the output, or set `theme = "mono"` in config.

**Something looks wrong with my history data.**
Run `devklean doctor` to detect and remove corrupt metadata records.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md) — pull requests target the `dev` branch.
Bug reports and PRs are welcome; [`good first issue`](https://github.com/smurftyy/devklean/labels/good%20first%20issue)
is a good place to start. Questions and ideas go in [Discussions](https://github.com/smurftyy/devklean/discussions).

This project follows a [Code of Conduct](CODE_OF_CONDUCT.md). To report a security
issue, see [SECURITY.md](SECURITY.md).

## License

MIT — see [LICENSE](LICENSE).
