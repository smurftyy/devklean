# Contributing to devklean

Thanks for your interest in improving devklean! Bug reports, feature ideas, and
pull requests are all welcome.

By participating you agree to follow the [Code of Conduct](CODE_OF_CONDUCT.md).
Security issues should be reported privately — see [SECURITY.md](SECURITY.md).

## Branches

| Branch | Purpose |
|--------|---------|
| `dev`  | Integration branch. **All pull requests target `dev`.** |
| `main` | Release branch. Only receives merges from `dev` when a release is cut. |

Create your branch from the latest `dev`:

```bash
git checkout dev
git pull
git checkout -b fix/short-description
```

## Finding something to work on

1. Browse issues labelled
   [`good first issue`](https://github.com/smurftyy/devklean/labels/good%20first%20issue)
   or [`help wanted`](https://github.com/smurftyy/devklean/labels/help%20wanted).
2. Comment on the issue to say you would like to take it. The maintainer will
   assign it to you so two people don't work on the same thing.
3. If you have not opened a PR within about two weeks, the issue may be
   reassigned. Say so in the issue if you need more time.
4. For changes without an issue, open one (or a
   [Discussion](https://github.com/smurftyy/devklean/discussions)) first, so the
   approach can be agreed before you write code.

## Development setup

devklean targets Python 3.8+ and has no build-time dependencies beyond
[Hatchling](https://hatch.pypa.io/latest/).

```bash
git clone https://github.com/smurftyy/devklean.git
cd devklean
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
python -m pip install -e ".[dev]"
```

This installs devklean in editable mode plus the dev tools (pytest, ruff, mypy,
build).

## Running checks locally

Run the same checks CI runs, in the same order (lint first, it's fastest):

```bash
ruff check .              # lint
ruff format --check .     # formatting (drop --check to auto-format)
mypy                      # type check (src/devklean)
pytest                    # test suite
pytest --cov=devklean --cov-report=term-missing   # with coverage
```

Some tests are platform-specific (permissions, symlinks, mounted-drive
detection) and skip cleanly when not applicable, so the suite runs green on
Linux, macOS, and Windows.

## How we work

- **Tests first.** This codebase is built with TDD — add a failing test before
  the implementation, and keep the suite green. New behavior needs a test.
- **Keep safety/integrity logic centralized.** Path safety lives in
  `SafetyValidator`; metadata integrity in the `integrity`/`doctor` modules.
  Extend those rather than scattering checks.
- **Match the surrounding style.** Small, focused modules; type hints;
  `from __future__ import annotations`.

## Pull requests

Before opening a PR against `dev`:

1. `ruff check .`, `ruff format --check .`, and `mypy` are clean.
2. `pytest` passes (ideally on your OS; CI covers the rest).
3. New or changed behavior has tests.
4. Add a note under `## [Unreleased]` in [CHANGELOG.md](CHANGELOG.md).

Keep PRs focused and describe the motivation. A short, imperative commit subject
(e.g. "add --json to history") is appreciated.

## Project layout

```
src/devklean/
  cli/          argument parsing, command dispatch, command handlers
  config/       TOML config loading, precedence, validation; DEFAULT_TARGETS
  deletion/     send2trash, compression, safety validator, metadata, integrity
  output/       renderers (text/json), console/theme/color
  scanner/      directory traversal and size computation
  signatures/   artifact signature registry used by `explain` and `analyze`
  tui.py        curses-based interactive mode (`clean -i`, Linux/macOS only)
  logging_setup.py
tests/          pytest suite (mirrors the package)
web/            landing page (Vite + React + TypeScript); see web/README.md
examples/       example config and JSON scan output/schema
```

## Releasing

Maintainers: see [RELEASING.md](RELEASING.md) for how to cut a release.
