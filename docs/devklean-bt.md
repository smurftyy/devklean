# Devklean BT

Devklean BT is the Bittensor layer of devklean. It finds the disk space that
`btcli`, the `bittensor` SDK, miners and validators leave behind, and moves the
safe parts to the OS trash. Wallets and keys are never touched.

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

devklean-bt clean --dry-run            # show the plan, change nothing
devklean-bt clean                      # move the "safe to clean" items to the trash (y/N prompt)
devklean-bt clean --include exports    # also clean debug exports and saved dashboards
devklean-bt clean --include model-caches --include builds --root ~/code
devklean-bt clean --yes --json         # non-interactive; --json requires --yes or --dry-run

devklean-bt rules                      # print the rule table
python -m devklean.ecosystems.bittensor rules   # same, without the console script
```

`clean` uses the same deletion path as `devklean clean`: items go to the OS
trash, are recorded in devklean's deletion history (`devklean history`), and a
plan above the configured size threshold still needs the typed `DELETE`
confirmation, which `--yes` does not skip.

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
| `bt.neuron-data`      | report               | high   | `~/.bittensor/miners` (neuron logs and validator state) |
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
   budget or part of it cannot be read.

Paths are compared after resolving symlinks. Configured wallet paths are read
from `wallet_path` in `btcli.json` (`BTCLI_CONFIG`), `config.yml`
(`BTCLI_CONFIG_PATH`) and `btcli.yaml`.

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
- Bittensor local development documentation and the subtensor repository:
  `node-subtensor` package and `target/` build output.

The wallet layout was also checked against a wallet created by `btcli` 11.3.11
(`btcli wallet create --no-password`) in a throwaway home directory.

## Project history

devklean predates the 2026 Bittensor Global Hackathon. Devklean BT (the
`devklean-bt` command, `src/devklean/ecosystems/` and the `tests/*bittensor*`
files) is new work built for it.
