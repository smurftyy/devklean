# Devklean BT

Devklean BT is the Bittensor layer of devklean: operational hygiene and safety
tooling for developers who run subnet miners, validators or local chains. It
finds the disk space that `btcli`, the `bittensor` SDK, miners and validators
leave behind, moves the safe parts to the OS trash, and checks wallets for
unsafe settings. Wallets and keys are never touched. It does not monitor
subnets, score miners or deploy anything.

It ships as a separate command, `devklean-bt`, installed with devklean:

```bash
pipx install devklean
devklean-bt scan
```

## Commands

```bash
devklean-bt scan                       # read-only: what is here and how it is classified
devklean-bt scan --root ~/code         # also look for subtensor checkouts under ~/code
devklean-bt scan --json                # machine-readable output (schema "devklean-bt/1")
devklean-bt scan --no-docker           # skip the Docker images and volumes report

devklean-bt clean --dry-run            # show the plan, change nothing
devklean-bt clean                      # move the "safe to clean" items to the trash (y/N prompt)
devklean-bt clean --include exports    # also clean debug exports and saved dashboards
devklean-bt clean --include model-caches --include builds --root ~/code
devklean-bt clean --include localnet   # chain databases left by scripts/localnet.sh
devklean-bt clean --include pm2-logs   # rotated pm2 log archives (live logs are kept)
devklean-bt clean --yes --json         # non-interactive; --json requires --yes or --dry-run

devklean-bt doctor                     # check wallets for unsafe settings (read-only)
devklean-bt doctor --json              # machine-readable (schema "devklean-bt-doctor/1")

devklean-bt rules                      # print the rule table
python -m devklean.ecosystems.bittensor rules   # same, without the console script
```

`clean` uses the same deletion path as `devklean clean`: items go to the OS
trash, are recorded in devklean's deletion history (`devklean history`), and a
plan above the configured size threshold still needs the typed `DELETE`
confirmation, which `--yes` does not skip.

### From an AI agent (MCP)

`devklean-mcp --bittensor` adds a read-only `bittensor_scan` tool to the
devklean MCP server (`pip install "devklean[mcp]"`, Python 3.10+). It returns
the same payload as `devklean-bt scan --json`, looks for subtensor checkouts
under the server's `--root` directories, and takes one argument, `docker`
(default true), to include or skip the Docker report. It reads your home
directory as `devklean-bt scan` does, which is why it is off unless you pass
the flag. It cleans nothing; the agent is told to point you to
`devklean-bt clean`. The same flag adds `bittensor_doctor`, which takes no
arguments and returns the `devklean-bt doctor --json` payload.

```bash
claude mcp add --transport stdio devklean -- devklean-mcp --root ~/code --bittensor
```

## How items are classified

Every finding has one of four actions:

| Action      | Meaning                                                             |
|-------------|---------------------------------------------------------------------|
| `clean`     | Regenerated automatically. Cleaned by default.                      |
| `opt_in`    | Safe but costly to rebuild, or a file the user saved. Cleaned only with `--include GROUP`. |
| `report`    | Shown with its size; never cleaned by Devklean BT.                  |
| `protected` | Never cleaned, never sized, never opened beyond what is needed to find a wallet path. |

| Rule                  | Action               | Risk   | Location |
|-----------------------|----------------------|--------|----------|
| `bt.runtime-cache`    | clean                | low    | `~/.bittensor/runtime-cache` (`BITTENSOR_RUNTIME_CACHE_DIR`) |
| `bt.substrate-cache`  | clean                | low    | `~/.cache/async-substrate-interface` (`CACHE_LOCATION`) |
| `bt.debug-log`        | clean                | low    | `~/.bittensor/debug.txt` (`BTCLI_DEBUG_FILE`) |
| `bt.debug-export`     | opt_in: `exports`    | low    | `~/.bittensor/debug-export` |
| `bt.dashboards`       | opt_in: `exports`    | low    | `~/.bittensor/dashboard` |
| `bt.hf-model`         | opt_in: `model-caches` | medium | each `models--*`, `datasets--*`, `spaces--*` entry of the Hugging Face hub cache |
| `bt.subtensor-target` | opt_in: `builds`     | medium | `target/` of a subtensor checkout found under `--root` |
| `bt.localnet-state`   | opt_in: `localnet`   | medium | `/tmp/one`, `/tmp/two`, `/tmp/three`: `chains/bittensor/db` (Linux and macOS) |
| `bt.pm2-rotated-log`  | opt_in: `pm2-logs`   | low    | pm2 log archives in `~/.pm2/logs` (`PM2_DEFAULT_LOG_PATH`) and `pm2`/`agent` archives in `~/.pm2` (`PM2_HOME`) |
| `bt.node-chain-data`  | report               | high   | the default `--base-path` of `node-subtensor` |
| `bt.docker-image`     | report               | medium | subtensor images in Docker (`scan` only) |
| `bt.docker-volume`    | report               | high or medium | subtensor chain volumes in Docker (`scan` only) |
| `bt.neuron-data`      | report               | high   | `~/.bittensor/miners` (neuron logs and validator state) |
| `bt.pm2-log`          | report               | medium | live pm2 process logs in `~/.pm2/logs` and the daemon log `~/.pm2/pm2.log` (`PM2_LOG_FILE_PATH`) |
| `bt.unrecognized`     | report               | high   | any other entry in `~/.bittensor` |
| `bt.wallets`          | protected            | high   | `~/.bittensor/wallets` and every configured `wallet_path` |
| `bt.user-data`        | protected            | high   | `config.yml`, `btcli.yaml`, `btcli.json`, `btcli_*`, `bittensor.db`, `extension_bridge.*` |

Notes on specific rules:

- **Substrate cache.** async-substrate-interface keeps a single SQLite file at
  `CACHE_LOCATION`. If that path is a directory instead, the layout is not the
  documented one and the finding is downgraded to `report`.
- **Hugging Face cache.** The hub cache is shared with every other tool on the
  machine, so models are listed individually and only cleaned on request. The
  location follows `HF_HUB_CACHE`, then `HF_HOME/hub`, then
  `$XDG_CACHE_HOME/huggingface/hub`, then `~/.cache/huggingface/hub`.
- **Subtensor builds.** A directory counts as a subtensor checkout when it has
  a `Cargo.toml` and a `target/` directory, and its `Cargo.toml` or
  `node/Cargo.toml` names the `node-subtensor` package. Other Rust projects are
  ignored. A `target/` relocated with `CARGO_TARGET_DIR` is not offered.
- **Localnet state.** `scripts/localnet.sh` in the subtensor repository runs
  its nodes with `--base-path /tmp/one`, `/tmp/two` and `/tmp/three` and, on
  each run, purges their chain state with `node-subtensor purge-chain` unless
  `--no-purge` is given. Devklean BT offers exactly what `purge-chain` removes,
  the `chains/bittensor/db` directory, and leaves node keys and the rest of the
  base path in place. Before it offers the database, and again right before
  each deletion, it reads the process list (`/proc`, or `ps` where there is no
  `/proc`). If any `node-subtensor` process is running, including one inside a
  Docker container, or the list cannot be read, the database is only reported.
  Localnet state is not looked for on Windows, where the script does not run.
- **pm2 logs.** Many miners and validators run under pm2, which writes each
  process's output to `<app>-out.log` and `<app>-error.log` in
  `$PM2_HOME/logs` (with `-<pm_id>` before `.log` for cluster instances) and
  its own log to `$PM2_HOME/pm2.log`. pm2 keeps those files open, so moving
  one to the trash would not free its space; they are reported with the
  `pm2 flush <app>` command that empties them in place (`pm2 flush` with no
  name also empties `pm2.log`). Rotated archives are offered under
  `--include pm2-logs`: pm2-logrotate's `<name>__<date>.log` (and `.log.gz`
  with `compress`), and the numbered (`.log.1`, `.log.2.gz`) and dated
  (`.log-YYYYMMDD`) names that logrotate gives files under the configuration
  `pm2 logrotate` writes. In `$PM2_HOME` itself only archives of `pm2.log` and
  `agent.log` are offered; `dump.pm2`, module configuration and every other
  file are left alone. pm2 runs other software too, so the group is opt-in.
  A log whose `out_file` or `error_file` points outside the logs directory is
  not found.
- **Node chain data.** Without `--base-path`, `node-subtensor` keeps its chain
  in `$XDG_DATA_HOME/node-subtensor` (default `~/.local/share/node-subtensor`)
  on Linux, `~/Library/Application Support/node-subtensor` on macOS and
  `%LOCALAPPDATA%\node-subtensor\data` on Windows. That can be a synced mainnet
  or testnet chain (about 128 GB for a lite node), so its size is reported and
  nothing is cleaned. A node started with `--base-path` elsewhere is not found.
- **Docker.** `scan` runs `docker system df -v --format "{{json .}}"` (30-second
  timeout) and reports images from `ghcr.io/raofoundation/subtensor`,
  `ghcr.io/raofoundation/subtensor-localnet` and the older
  `ghcr.io/opentensor` names, and the volumes declared by subtensor's Compose
  files: `mainnet-lite-volume`, `mainnet-archive-volume`,
  `testnet-lite-volume` and `testnet-archive-volume` (synced chains, high
  risk), and `subtensor-alice`, `subtensor-bob` and `subtensor-localnet-data`
  (local networks). A volume is matched by its `com.docker.compose.volume`
  label, its name, or a Compose `<project>_` prefix. Each finding names the
  Docker command that removes it; devklean never runs it. `clean` does not
  call Docker. If Docker is missing, the scan says nothing; if the daemon is
  not running, it says the report was skipped.
- **Neuron data.** `~/.bittensor/miners` can hold validator state that a
  running validator needs. Devklean BT reports its size and leaves it alone.

## Wallet protection

Detection never offers a wallet, but cleaning does not rely on that alone.
`devklean-bt clean` passes every item through `BittensorSafetyValidator`, which
runs devklean's standard checks (filesystem root, home directory, mount points,
protected system directories, symlinks) and then refuses any path that:

1. is inside a wallet directory (`~/.bittensor/wallets` or a configured
   `wallet_path`);
2. contains a wallet directory, which covers `~/.bittensor` itself and every
   directory above it;
3. is one of the protected entries of `~/.bittensor` listed above;
4. is named like key material (`coldkey`, `coldkeypub.txt`, `hotkeys`,
   `evmkeys`);
5. is a directory that contains key material anywhere below it, for example a
   wallet copied into a cache directory;
6. cannot be fully searched for key material, because it exceeds the scan
   budget or part of it cannot be read;
7. is inside a localnet base path (`/tmp/one`, `/tmp/two`, `/tmp/three`)
   while a `node-subtensor` process is running or the process list cannot be
   read. This check runs at deletion time, after any confirmation prompt.

Paths are compared after resolving symlinks. Configured wallet paths are read
from `wallet_path` in `btcli.json` (`BTCLI_CONFIG`), `config.yml`
(`BTCLI_CONFIG_PATH`) and `btcli.yaml`.

## Wallet safety check (`devklean-bt doctor`)

`doctor` reads the wallets under `~/.bittensor/wallets` and any configured
`wallet_path`, and reports settings that put keys at risk. It changes nothing:
each warning comes with a command for you to run. It never reads more of a key
file than its first few bytes and never prints key contents.

A result has one of three levels, and the command's exit status follows the
most serious one, so it can gate a script:

| Result | Exit status | Meaning |
| --- | --- | --- |
| `ok` | 0 | Every wallet was checked and nothing was found. |
| `warnings` | 1 | At least one problem was found. |
| `incomplete` | 2 | Nothing was found, but part of a wallet could not be checked, so this is not a clean result. |

`--json` reports the result as `status`, with `warnings` and `incomplete`
counts.

| Check | Level | Why |
| --- | --- | --- |
| `key_file_permissions` | warning | A coldkey, hotkey or EVM key that other users can read or change. `btcli` writes key files with mode `0600`. Fix: `chmod 600`. |
| `writable_by_others` | warning | A public key file or a wallet directory that other users can change, so a key could be swapped. Public key files may stay readable. Fix: `chmod 600` for a file, `chmod 700` for a directory. |
| `coldkey_unencrypted` | warning | A coldkey stored without a password. Fix: re-create it from its mnemonic with `btcli wallet regen-coldkey` and set a password. |
| `wallet_in_git_repo` | warning | The wallets directory is inside a Git working tree, where a commit could publish keys. |
| `unreadable` | incomplete | A wallets directory, wallet, key directory or coldkey that could not be read. |
| `symlink_not_followed` | incomplete | A wallet, coldkey or private key inside a wallet that is a symbolic link. Its target is not checked. |
| `too_many_entries` | incomplete | A wallets directory with more than 500 wallets, or a `hotkeys/` or `evmkeys/` directory with more than 500 keys. Only the first 500, in name order, are checked. |
| `wallets_symlinked` | info | The wallets directory itself is a symbolic link. It is followed and the wallets it points to are checked. |
| `permissions_not_checked` | info | On Windows, POSIX mode bits do not describe access, so the permission checks are skipped. |
| `disk_space` | info | Free space where a node keeps its chain data, against the roughly 128 GB a lite node needs. |

Hotkeys are normally stored without a password, so only the coldkey is checked
for encryption. A key file is treated as encrypted when it starts with
`$NACL`, `$ANSIBLE_VAULT` or `gAAAAA`, the prefixes `btwallet` recognises.

### Tool versions

The rules were written against specific releases (see [Sources](#sources)).
`doctor` lists the installed version of each next to that release, and marks
one whose major or minor version differs, because a newer release may have
moved a file:

| Tool | Rules checked against |
| --- | --- |
| `bittensor` | 11.3.11 |
| `bittensor-cli` | 9.23.2 |
| `async-substrate-interface` | 2.2.1 |
| `pm2` | 7.1.4 |

Nothing is run to find them. Python packages are looked up in devklean's own
environment, then in the environment of the `btcli` on `PATH` (from the
interpreter on its first line). pm2's version is read from the `package.json`
beside the `pm2` script on `PATH`; `pm2 -v` is not run because pm2 7.1.4
connects to, and if needed starts, its daemon before it prints the version.
In `--json` the list is under `tools`.

## Validation run

On 2026-12-19 Devklean BT was run against a throwaway home directory on Linux
(Python 3.13) set up with the real Bittensor tools. The raw output is in
[`docs/validation/2026-12-19/`](validation/2026-12-19/).

Made by the tools themselves:

- `bittensor` 11.3.11 from PyPI: an unencrypted wallet `throwaway` with hotkey
  `miner1` (`btcli wallet create --no-password`) and a password-encrypted
  wallet `validator` (`Wallet.create_new_coldkey` with a password).
- `bittensor-cli` 9.23.2 from PyPI (with `async-substrate-interface` 2.2.1):
  `btcli wallet list` and `btcli subnets list --network finney`, which wrote
  `~/.bittensor/debug.txt`, `config.yml`, `bittensor.db` and the
  `~/.cache/async-substrate-interface` cache file.

Placed by hand, with the names the tools' sources give, because the
environment could not reach the Bittensor network, Hugging Face or a running
pm2:

- seven pm2-logrotate archives (`sn1-miner-out__<date>.log`, 2.6 MB each),
  live logs `sn1-miner-out.log` and `sn1-miner-error.log`, `pm2.log` and
  `dump.pm2` under `~/.pm2`;
- a Hugging Face hub entry `models--example--tiny-model` (7.6 MB) with a
  snapshot symlink to its blob.

Steps and results:

| Step | Result |
| --- | --- |
| `devklean-bt scan --no-docker` | 2 items safe to clean (41.5 KB), 8 opt-in (25.7 MB), 3 live pm2 logs reported, wallets, `config.yml` and `bittensor.db` protected |
| `devklean-bt clean --dry-run --include model-caches --include pm2-logs` | would move 10 items (25.7 MB), nothing changed |
| `devklean-bt clean --yes --include pm2-logs` | moved 9 items (18.1 MB) to the trash, recorded in `devklean history`; the Hugging Face entry stayed |
| SHA-256 and mode of every wallet file, `config.yml`, `bittensor.db`, `dump.pm2` and the live pm2 logs, before and after | identical |
| `devklean-bt doctor` | one warning, the unencrypted `throwaway` coldkey, with the `regen-coldkey` fix; the encrypted `validator` coldkey passed; exit status 1 |

Not covered by this run: the SDK's runtime metadata cache and a synced node's
chain data (both need network access to a chain), Docker images and volumes
(checked separately against Docker 29.10.1), and a pm2 daemon writing its own
logs.

## Sources

Locations were taken from the published package sources and official
documentation, not guessed:

- `bittensor` 11.3.11 (SDK and `btcli`): wallet layout, `btcli.json` and
  `btcli_*` files, runtime metadata cache, extension bridge files.
- `bittensor-cli` 9.23.2: `config.yml`, `btcli.yaml`, `debug.txt`,
  `debug-export`, `bittensor.db`, `miners` logging directory, `dashboard`.
- `async-substrate-interface` 2.2.1: `CACHE_LOCATION` cache file and
  `NO_CACHE`.
- Hugging Face Hub documentation: `HF_HUB_CACHE` and `HF_HOME`.
- `subtensor` repository (RaoFoundation/subtensor, `development` at
  `17c6919`): `scripts/localnet.sh` (base paths, `LOCALNET_PID_FILE`,
  `purge-chain`), `node/src/chain_spec/*.rs` (chain id `bittensor`) and
  `docker-compose.yml` / `docker-compose.localnet.yml` (images and volumes).
- Docker CLI (`docker/cli` at `40ad3dd`): `cli/command/system/df.go` and
  `cli/command/formatter/disk_usage.go`, `image.go`, `volume.go` for the
  `docker system df -v` JSON fields. Checked against Docker 29.10.1.
- `sc-cli` 0.55.0, `sc-service` 0.55.0 and `directories` 5.0.1: the default
  base path (`BasePath::from_project`, `ProjectDirs::data_local_dir`) and what
  `purge-chain` removes.
- Bittensor documentation, "Running a node": lite and archive disk sizes, and
  the 128 GB figure `doctor` compares free space against.
- `pm2` 7.1.4: `paths.js` (`PM2_HOME`, `PM2_DEFAULT_LOG_PATH`,
  `PM2_LOG_FILE_PATH`), `lib/Common.js` and `lib/God.js` (log file names),
  `lib/API/LogManagement.js` (`pm2 flush`) and
  `lib/templates/logrotate.d/pm2` (the logrotate configuration). pm2
  documentation, "Log Management".
- `pm2-logrotate` 3.0.1, `app.js`: archive names, `compress`, and rotation of
  `pm2.log` and `agent.log`.
- logrotate manual: `dateext` and its default `-%Y%m%d` format.
- `btwallet` (opentensor/btwallet at `5d63be5`), `src/keyfile.rs`: key files
  written with mode `0600` and the encrypted-keyfile prefixes. `bittensor`
  11.3.11 `keyfiles.py` writes key files with `0600` and wallet directories
  with `0700`.
- `btcli wallet regen-coldkey`, present in both `bittensor` 11.3.11 and
  `bittensor-cli` 9.23.2.
- Bittensor local development documentation and the subtensor repository:
  `node-subtensor` package and `target/` build output.

The wallet layout was also checked against a wallet created by `btcli` 11.3.11
(`btcli wallet create --no-password`) in a throwaway home directory.

## Project history

devklean predates the 2026 Bittensor Global Hackathon. Devklean BT (the
`devklean-bt` command, `src/devklean/ecosystems/` and the `tests/*bittensor*`
files) is new work built for it.
