# Changelog

All notable changes to this project are documented here.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [1.3.1] - 2026-12-28

### Changed

- `devklean-bt doctor` now distinguishes a clean result from one it could not
  complete. A wallets directory, wallet, key directory or coldkey that cannot
  be read, a wallet or key file that is a symbolic link, and more entries than
  the 500-per-directory limit are reported at a new `incomplete` level; the
  command then exits with status 2 instead of 0, and `--json` adds `status`
  and an `incomplete` count. A wallets directory that is itself a symbolic
  link is now followed instead of being skipped (#73).
- `devklean-bt doctor` lists the installed versions of `bittensor`,
  `bittensor-cli`, `async-substrate-interface` and pm2 next to the versions
  Devklean BT's rules were checked against, and marks a different major or
  minor version. Nothing is executed to find them (`tools` in `--json`) (#73).

### Added

- A documented validation run of Devklean BT against the real `bittensor`
  11.3.11 and `bittensor-cli` 9.23.2 tools, with its raw output, in
  `docs/devklean-bt.md` and `docs/validation/2026-12-19/` (#73).

## [1.3.0] - 2026-12-18

### Added

- `devklean stats` summarises cleanup activity from the deletion history:
  space reclaimed, operation and item counts, compressed archives, partial
  deletions and a breakdown by artifact type. `--since` adds a column for a
  window (`7d`, `4w`, `12h` or an ISO date) and `--json` emits machine-readable
  output (#28). Partial deletions, whose original directory is still on disk,
  are counted but excluded from space reclaimed.
- Read-only Docker disk usage in `scan`, `analyze` and `doctor` (#31).
  devklean runs `docker system df --format json` with a 10-second timeout and
  shows images, containers, local volumes and build cache with Docker's
  reclaimable estimate. The figures are kept separate from the scan total and
  the workspace health score, and devklean never removes Docker data. The
  section is omitted when Docker is not installed or its daemon is not
  running; `doctor` reports which. `scan --json` gains an optional `docker`
  object. Disable with `docker = false` under `[defaults]`.
- `examples/scan.schema.json` now documents the existing `permission_errors`
  field and the new `docker` object.
- MCP server (`devklean-mcp`, optional `devklean[mcp]` extra, Python 3.10+): exposes
  `scan`, `explain`, `analyze`, `doctor` and `history` as read-only tools and a `clean` tool
  that moves items to the trash. All paths are confined to the roots given with `--root`;
  `clean` accepts only ids from a recent scan, re-validates each item, is a dry run by default,
  requires `confirm`, asks the user through elicitation when the client supports it, and is
  capped per call. Closes #29 and #30.
- Devklean BT: a `devklean-bt` command (`scan`, `clean`, `rules`) that finds
  and cleans Bittensor clutter: the SDK runtime metadata cache, the
  async-substrate-interface cache, btcli debug logs and exports, saved
  dashboards, Hugging Face models (opt-in) and subtensor `target/` builds
  (opt-in). Wallets, keys and btcli configuration are never cleaned;
  `BittensorSafetyValidator` refuses any path inside or containing a wallet,
  named like key material, or holding key material. Documented in
  `docs/devklean-bt.md`.
- Devklean BT finds the chain databases left by subtensor's
  `scripts/localnet.sh` (`/tmp/one`, `/tmp/two`, `/tmp/three`) and offers them
  under `--include localnet`, but only when no `node-subtensor` process is
  running; the guard checks the process list again at deletion time. It also
  reports, without cleaning, the size of a node's chain data at the default
  `--base-path`.
- `devklean-bt scan` reports subtensor Docker images and chain volumes, with
  the size Docker gives, through `docker system df -v`. They are never
  removed; `--no-docker` skips the check.
- `devklean-mcp --bittensor` adds a read-only `bittensor_scan` tool that
  returns the `devklean-bt scan --json` payload, with subtensor checkouts
  looked for under the server's `--root` directories.
- `devklean-bt doctor` checks Bittensor wallets for key files other users can
  read or change, an unencrypted coldkey and wallets inside a Git repository,
  and reports free disk space for a node. It is read-only, prints a fix for
  each warning and exits with status 1 when it finds one. `--json` emits the
  `devklean-bt-doctor/1` schema, and `devklean-mcp --bittensor` exposes the
  same report as a read-only `bittensor_doctor` tool.
- Devklean BT finds pm2 logs. Rotated archives from pm2-logrotate and
  logrotate are cleaned with `--include pm2-logs`; live process logs and
  `pm2.log` are reported with the `pm2 flush` command that empties them,
  because pm2 keeps them open. `PM2_HOME`, `PM2_DEFAULT_LOG_PATH` and
  `PM2_LOG_FILE_PATH` are honoured. Long groups in the text report show their
  largest items and a count of the rest.

### Changed

- The `clean` summary now reads "Moved N directories (~SIZE) to the trash."
  followed by a reminder that the space is returned only when the trash is
  emptied. When `--compress` was used, the summary instead reports how many
  directories were compressed, that their originals were deleted, and the
  total size of the archives kept in the trash. The previous wording
  ("freed ~SIZE") did not distinguish the two cases.
- README tagline replaced with a description of what devklean does.
- `history` shows an `ARCHIVED` column with the number of items in each
  operation that went to the trash as compressed archives, and a new
  `--verbose` flag lists every item with its archive file name and extract
  command. `history --json` (output version 1.1) adds `compressed_count` and
  a per-item `items` list with archive details to each operation.
- `restore` lists recently compressed items with the archive name to look for
  in the trash and the command that extracts it (#15).

### Fixed

- The size in the `clean` summary and in `devklean-bt clean` output (text and
  `--json`) now counts only the items that reached the trash; items that
  failed or were only partially removed are no longer included.
- `stats --since` accepts ISO 8601 timestamps ending in `Z` on Python 3.8 to
  3.10.

## [1.2.0] - 2026-11-29

### Added

- Python 3.13 is now tested in CI (Linux, macOS, Windows) and declared via
  the `Programming Language :: Python :: 3.13` classifier. No code changes
  were needed; the universal `py3-none-any` wheel is unchanged.

### Fixed

- Compress-before-trash where the archive reaches trash but the original
  directory cannot be removed is now a distinct `partial` outcome on
  `DeleteResult` (not success, not plain failure). The trashed archive is
  recorded in metadata with `status = "partial"` (schema version 6) so
  `history` and `doctor` can see it; CLI output warns plainly instead of
  reporting a generic failure.

## [1.1.0] - 2026-07-09

### Added

- **`analyze [PATH]`** — scan for cleanable directories and cross-reference
  them against a new artifact-signature registry: buckets results into
  recognized (a known artifact type, with risk tier, confidence, and a
  staleness estimate for its parent project) and unrecognized (no registry
  entry, no verdict fabricated), flags project roots with conflicting
  package-manager lockfiles, and reports an overall workspace-health score
  (0-100). `--verbose` prints the scoring formula and its raw inputs.
- **`explain PATH`** — look up a single directory against the same
  signature registry and explain what it is: ecosystem, what generates it,
  how to regenerate it, risk tier, confidence, and the rationale behind the
  entry. An unrecognized path gets no risk/confidence verdict at all.
- Artifact-signature registry (`devklean.signatures`) backing both commands
  above — static, maintainer-assigned data (not inferred) covering
  `node_modules`, `venv`/`.venv`/`env`, `__pycache__`, `.next`, `dist`, and
  `.cache`.
- `--compress` flag (and matching `compress` config default) for `clean`:
  when set, eligible directories are archived into a sibling `.tar.gz` (or
  `.tar.zst`, via the `devklean[zstd]` extra) before being sent to trash,
  shrinking the footprint of large artifacts like `node_modules` or
  `.venv`. Compression is ordered for safety — archive, verify, send the
  archive to trash, and only then remove the original — so a failure at
  any step leaves the source directory untouched. New `compress_min_size`
  and `compress_format` config keys tune the size threshold and archive
  format. Metadata schema bumped to version 5 to record the archive path,
  format, and original/compressed sizes; restoring a compressed item
  currently requires unpacking the archive by hand after pulling it out of
  trash.

## [1.0.2] - 2026-07-01

### Changed

- Replaced `print()` calls in the console layer with `click.echo()` for improved
  Unicode and Windows terminal compatibility.
- Fixed `src/devklean/__main__.py` to correctly import `main` from
  `devklean.cli.main`.
- Made package `__init__.py` imports lazy to avoid pulling in `send2trash`
  during unrelated imports.
- Added `click` as a runtime dependency.
- Updated Windows guard test to work in subprocesses with `PYTHONPATH=src`.

## [1.0.1] - 2026-06-30

### Fixed

- Pressing Ctrl+C (e.g. at a `clean` confirmation prompt) now exits cleanly with
  a short `Aborted.` notice and exit code 130 (the Unix SIGINT convention)
  instead of dumping a `KeyboardInterrupt` traceback.
- `doctor` now flags records with an unrecognized `strategy` value as corrupt.
  Stores containing legacy strategy values (e.g. `"recording"`, `"rec"`) were
  previously reported as healthy; the only recognized strategy is `"trash"`.

## [1.0.0] - 2026-06-30

First stable release. No breaking changes to the CLI since `0.1.0`; this
release marks the API and behavior as stable.

### Added

- A default-command shorthand: running `devklean <path>` (or `devklean` with no
  arguments) is treated as a `scan`, so the most common operation needs no
  subcommand.
- Permission errors encountered while scanning are now tracked and surfaced in
  `--json` output.

### Changed

- Path resolution now honors `XDG_*` environment variables consistently across
  log, config, and deletion-metadata paths on all platforms.
  - Note: if you previously had `XDG_*` variables set, devklean may now resolve
    these paths to different locations than before; existing logs, config, and
    metadata in the old locations will not be migrated automatically.
- Console output is forced to UTF-8 on Windows to render the `✓`/`✗`/`⚠`
  symbols without raising `UnicodeEncodeError`.

### Fixed

- Non-interactive commands no longer crash on Windows. The `curses` import (a
  Unix-only module) is now loaded lazily, so `scan`, `clean`, `history`,
  `doctor`, and `restore` import and run on Windows.

### Known limitations

- Interactive mode (`-i` / `--interactive`) is **Linux/macOS only** because it
  depends on `curses`, which is unavailable on Windows. On Windows, `devklean
  clean -i` now prints a clear message and exits cleanly instead of raising an
  `ImportError`. All other commands work on Windows.

## [0.1.0] - 2026-06-28

First public pre-release.

### Added

- **Scanning** — discover cleanable directories (`node_modules`, `.venv`,
  `__pycache__`, `dist`, caches, and more) with size reporting; `scan` command
  with `--json` output.
- **Cleaning** — `clean` command moves items to the native operating-system
  trash (Recycle Bin on Windows, Trash on macOS, freedesktop trash on Linux) via
  `send2trash`, with a size summary and confirmation. Supports `--dry-run`,
  interactive selection (`-i`), `--allow-symlinks`, and `-y/--yes`.
- **History & recovery** — `history` lists past cleanup operations (timestamp,
  reclaimed size, strategy, item count) in text or `--json`. Recovery is done
  through the OS trash UI (the OS owns the trash); `restore` explains how.
- **Safety layer** — a centralized `SafetyValidator` blocks deletion of the
  filesystem root, home directory, mounted drive roots, protected system
  directories, and symlinks (opt in with `--allow-symlinks`); protected
  locations reached via a symlink (e.g. macOS `/etc`) are classified as
  protected and cannot be bypassed with `--allow-symlinks`. Large deletions
  (≥ 1 GiB by default) require typing `DELETE`.
- **Integrity** — `doctor` command detects corrupt metadata and removes only
  confirmed-corrupt records after confirmation; reads degrade gracefully and
  surface warnings.
- **Configuration** — TOML config with precedence project (`.devklean.toml`) >
  global (`~/.config/devklean/config.toml`) > built-in defaults; keys for
  `exclude`, `default_yes`, `theme`, `confirm_threshold`, targets, and ignores;
  validation warns on unknown keys / malformed TOML without crashing.
- **Logging** — structured, rotating file logs at
  `~/.cache/devklean/logs/latest.log`, separate from terminal output.
- **UX** — consistent `✓`/`✗`/`⚠` messaging, color that respects `NO_COLOR`,
  non-tty output, and a `theme` setting; polished interactive mode.
- **Performance** — `os.scandir`-based size computation and concurrent
  per-target sizing.
- **Packaging** — distributable via `pip`/`pipx`; MIT licensed.

[Unreleased]: https://github.com/smurftyy/devklean/compare/v1.3.1...HEAD
[1.3.1]: https://github.com/smurftyy/devklean/compare/v1.3.0...v1.3.1
[1.3.0]: https://github.com/smurftyy/devklean/compare/v1.2.0...v1.3.0
[1.2.0]: https://github.com/smurftyy/devklean/compare/v1.1.0...v1.2.0
[1.1.0]: https://github.com/smurftyy/devklean/compare/v1.0.2...v1.1.0
[1.0.2]: https://github.com/smurftyy/devklean/compare/v1.0.1...v1.0.2
[1.0.1]: https://github.com/smurftyy/devklean/compare/v1.0.0...v1.0.1
[1.0.0]: https://github.com/smurftyy/devklean/compare/v0.1.0...v1.0.0
[0.1.0]: https://github.com/smurftyy/devklean/releases/tag/v0.1.0
