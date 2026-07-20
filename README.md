# ocenv

Run multiple "flavors" of [opencode](https://opencode.ai) side by side - personal vs. work
auth, company-specific providers, per-project config - from a single declarative file
instead of a pile of hand-maintained shell aliases.

opencode's `OPENCODE_CONFIG` is a single file pointer, not a stack, so you cannot express
"always include my company's providers *and* this project's config". ocenv replaces the
aliases with a model of **identities**, **layers**, and **profiles**, composes layered
config, and launches opencode in a fully isolated environment.

## Concepts

- **Identity** - an isolated opencode footprint. Owns its own four XDG base directories
  (`config`, `data`, `state`, `cache`), so auth, config, state, and cache are fully
  separated. `opencode auth login` is done once per identity.
- **Layer** - a named, reusable opencode config fragment: either inline in `ocenv.toml`, or
  a reference to an external JSON/JSONC file (e.g. your company's providers).
- **Profile** - the launchable unit: an identity + an ordered list of layers + extra env +
  a working directory. Launching folds the layers into one config and starts opencode.

Layers are merged with opencode's own semantics (objects deep-merge, arrays replace, and
`instructions` is concatenated + de-duplicated), and written as opencode's **global base**
config - so a project's own `.opencode` config still wins, exactly as normal.

## Getting started

Requires Python 3.13+, [uv](https://docs.astral.sh/uv/), and `opencode` on your `PATH`.

```sh
# install
uv sync

# 1. create a config
mkdir -p ~/.config/ocenv
cp examples/ocenv.toml ~/.config/ocenv/ocenv.toml   # then edit to taste

# 2. see what a profile resolves to (no opencode launched)
uv run ocenv --profile work show

# 3. inspect the isolated environment
uv run ocenv --profile work env

# 4. authenticate the identity once
uv run ocenv --profile work opencode -- auth login

# 5. launch opencode with the composed, isolated environment
uv run ocenv --profile work opencode
```

Set a profile for the whole shell with the `OCENV_PROFILE` environment variable so you can
drop the flag:

```sh
export OCENV_PROFILE=work
uv run ocenv opencode
```

## CLI

Profile selection is a **global** option (aws-cli style) and must come *before* the command:

```
ocenv --profile <p> opencode [-- <opencode args...>]   # compose + launch opencode
ocenv --profile <p> show                               # print the composed config as JSON
ocenv --profile <p> env                                # print the resolved env (export lines)
ocenv list                                             # list profiles + identities
```

Everything after `--` is passed straight through to opencode:

```sh
ocenv --profile work opencode -- run "summarize this repo"
ocenv --profile work opencode -- debug config          # opencode's own resolved config
```

`--profile` / `-p` also reads from the `OCENV_PROFILE` env var. Point ocenv at a specific
config file with `--config <path>`; otherwise it is discovered at
`$XDG_CONFIG_HOME/ocenv/ocenv.toml` (falling back to `~/.config/ocenv/ocenv.toml`).

## Configuration

`ocenv.toml` has three sections - `layers`, `identities`, and `profiles`:

```toml
[layers.personal-base.config]                          # inline opencode fragment
model = "anthropic/claude-opus-4-8"

[layers.company-providers]
file = "~/workspaces/acme/.opencode/providers.json"   # external JSON/JSONC file

[identities.work]
root = "~/.local/share/ocenv/identities/work"          # optional; defaults to a managed path

[profiles.work]
identity = "work"
layers = ["personal-base", "company-providers"]        # applied in order, later wins
cwd = "~/workspaces/acme"
[profiles.work.env]
SOME_TOKEN = "..."
```

See the [`examples/`](examples/) directory for complete, commented configurations.

## How isolation works

Each identity gets its own `XDG_CONFIG_HOME`, `XDG_DATA_HOME`, `XDG_STATE_HOME`, and
`XDG_CACHE_HOME` (auth lives under `XDG_DATA_HOME`, not `XDG_CONFIG_HOME`). ocenv also
**scrubs** opencode's own config-pointer env vars (`OPENCODE_CONFIG`,
`OPENCODE_CONFIG_CONTENT`, `OPENCODE_CONFIG_DIR`, `OPENCODE_DISABLE_PROJECT_CONFIG`) from the
launched environment, so a stray value in your shell cannot leak config into an otherwise
isolated identity.

## Development

```sh
uv sync
uv run pytest              # unit + integration tests
```

Integration tests exec the real `opencode` binary and assert against `opencode debug config`
/ `opencode debug paths`; they skip automatically when `opencode` is not installed.

See [`DESIGN.md`](DESIGN.md) for the full design rationale and opencode config-resolution
details.
