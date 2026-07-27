# ocenv

Run multiple "flavors" of [opencode](https://opencode.ai) side by side - personal vs. work
auth, company-specific providers, per-project config - from a single declarative file
instead of a pile of hand-maintained shell aliases.

opencode's `OPENCODE_CONFIG` is a single file pointer, not a stack, so you cannot express
"always include my company's providers *and* this project's config". ocenv replaces the
aliases with a model of **identities**, **layers**, and **profiles**, composes layered
config, and launches opencode in a fully isolated environment.

## Concepts

- **Identity** - an isolated opencode footprint. Redirects `XDG_DATA_HOME` so auth
  (`auth.json`) and the session db are per-identity, and injects the composed config via
  `OPENCODE_CONFIG`. State, cache, and your shared `~/.config/opencode` stay shared, so the
  redirect does not leak into other XDG-aware tools (e.g. `nvim`) launched from inside
  opencode. `opencode auth login` is done once per identity. Set `isolate_config = true`
  for a hermetic identity that also suppresses the shared global config.
- **Layer** - a named, reusable fragment contributing a config payload and/or environment
  variables. The config payload is either inline in `ocenv.toml` or a reference to an
  external JSON/JSONC file (e.g. your company's providers). The env is independent and
  comes from up to three sources that fold together (later wins): `env_file` (dotenv-style
  `KEY=VALUE` file(s)), `env_command` (a command whose stdout is parsed the same way - e.g.
  `bw`/`op`/`vault` to fetch secrets at launch with nothing stored in plaintext), and
  inline `env` (literals, applied last so they win). An env-only layer is a valid, reusable
  secrets/env bundle.
- **Profile** - the launchable unit: an identity + an ordered list of layers + extra env +
  a working directory. Launching folds the layers' config and env into one, and starts
  opencode.

Env from all sources composes left-to-right (later wins): within a layer, `env_file` then
`env_command` then inline `env`; then across layers in listed order; then `profile.env`
last. `env_command`s run on the host at launch, inheriting your shell's env (so a secrets
session like `BW_SESSION` flows through), and their output is injected in memory and never
written to disk. ocenv's own managed vars (`XDG_DATA_HOME`, `OPENCODE_CONFIG`, and
`XDG_CONFIG_HOME` for a hermetic identity) are pinned last of all, so env cannot
accidentally break isolation - if a layer/profile tries to set one, it is ignored and ocenv
warns.

Layers are merged with opencode's own semantics (objects deep-merge, arrays replace, and
`instructions` is concatenated + de-duplicated), and injected via `OPENCODE_CONFIG` - which
opencode loads *below* project config, so a project's own `.opencode` config still wins,
exactly as normal.

## Getting started

Requires Python 3.13+ and `opencode` on your `PATH`.

```sh
# install (as an isolated CLI tool)
uv tool install ocenv
# or: pipx install ocenv

# 1. scaffold a config (or copy examples/ocenv.toml), then edit to taste
ocenv init

# 2. check opencode is installed and every path/auth resolves
ocenv doctor

# 3. see what a profile resolves to (no opencode launched)
ocenv --profile work show

# 4. inspect the isolated environment
ocenv --profile work env

# 5. authenticate the identity once
ocenv --profile work opencode -- auth login

# 6. launch opencode with the composed, isolated environment
ocenv --profile work opencode
```

Set a profile for the whole shell with the `OCENV_PROFILE` environment variable so you can
drop the flag:

```sh
export OCENV_PROFILE=work
ocenv opencode
```

## CLI

Profile selection is a **global** option (aws-cli style) and must come *before* the command:

```
ocenv init                                             # scaffold a starter ocenv.toml
ocenv doctor [--validate]                              # check opencode + paths + auth
ocenv --profile <p> opencode [-- <opencode args...>]   # compose + launch opencode
ocenv --profile <p> exec -- <cmd...>                   # run any command in the isolated env
ocenv --profile <p> show [--validate]                  # print the composed config as JSON
ocenv --profile <p> env [--redact]                     # print the resolved env (export lines)
ocenv list                                             # list profiles + identities
```

Everything after `--` is passed straight through to opencode:

```sh
ocenv --profile work opencode -- run "summarize this repo"
ocenv --profile work opencode -- debug config          # opencode's own resolved config
```

`ocenv exec` runs an arbitrary command inside the same isolated, composed environment
(handy for scripts or debugging without launching the TUI):

```sh
ocenv --profile work exec -- printenv OPENCODE_CONFIG
```

`ocenv env` prints values sourced from `env_file`/`env_command` (i.e. secrets) in
plaintext - pass `--redact` to mask them with `***` (inline `env` literals stay visible):

`ocenv doctor` verifies `opencode` is on your `PATH` and that each profile's `cwd`,
file-layers, and `env_file`s exist, each layer's `env_command` binary resolves on `PATH`
(it is never executed during `doctor`), and each identity is authenticated; scope it to one
profile with `--profile`, or run it bare to check everything. With `--validate` it also
checks each in-scope profile's composed config against opencode's published JSON schema
(requires the `validate` extra; `--refresh-schema` re-fetches the cached schema).
`ocenv show --validate` does the same for a single profile's composed output
(install the extra with `uv tool install 'ocenv[validate]'`).

`--profile` / `-p` also reads from the `OCENV_PROFILE` env var. Point ocenv at a specific
config file with `--config <path>`; otherwise a project-local `ocenv.toml` is discovered
by walking up from the current directory (nearest wins), falling back to the global
`$XDG_CONFIG_HOME/ocenv/ocenv.toml` (or `~/.config/ocenv/ocenv.toml`).

Shell completions are available via Typer: `ocenv --install-completion` (or
`--show-completion` to print the script for your shell).

## Configuration

`ocenv.toml` has three sections - `layers`, `identities`, and `profiles`:

```toml
[layers.personal-base.config]                          # inline opencode fragment
model = "anthropic/claude-opus-4-8"

[layers.company-providers]
file = "~/workspaces/acme/.opencode/providers.json"   # external JSON/JSONC file

[layers.company-secrets.env]                           # env-only layer, reusable bundle
JIRA_URL = "https://jira.acme.example"

[identities.work]
root = "~/.local/share/ocenv/identities/work"          # optional; defaults to a managed path
isolate_config = true                                  # optional; suppress shared global config

[profiles.work]
identity = "work"
layers = ["personal-base", "company-providers", "company-secrets"]   # order: later wins
cwd = "~/workspaces/acme"
[profiles.work.env]
SOME_TOKEN = "..."                                      # applied after all layer env
```

See the [`examples/`](examples/) directory for complete, commented configurations.

## How isolation works

opencode resolves its storage locations from the raw `XDG_*` env vars, and those are
inherited by every process opencode spawns (the bash tool, `$EDITOR`, an embedded terminal,
`nvim`). Overriding all four would therefore redirect those tools too - so ocenv keeps the
redirect deliberately narrow:

- **`XDG_DATA_HOME`** → `<identity>/data`. This is the only store for `auth.json` (and the
  session db), and opencode offers no other override for it, so this redirect is
  unavoidable. It is the one leak that remains: `nvim`'s *data* (plugins) is redirected if
  you launch it from inside opencode, though its config/state/cache are untouched.
- **`OPENCODE_CONFIG`** → the composed config file. This is opencode-specific (not an XDG
  var, so no leak) and loads *below* project config, preserving "project wins".
- **state** and **cache** are left shared (`XDG_STATE_HOME` / `XDG_CACHE_HOME` untouched).
- your shared `~/.config/opencode` still applies as opencode's global base. Set
  `isolate_config = true` on an identity to suppress it: ocenv then points
  `XDG_CONFIG_HOME` at a managed empty dir (this redirect *is* inherited by child tools, so
  it is opt-in).

ocenv also **scrubs** opencode's other config-pointer env vars (`OPENCODE_CONFIG_CONTENT`,
`OPENCODE_CONFIG_DIR`, `OPENCODE_DISABLE_PROJECT_CONFIG`) from the launched environment, so
a stray value in your shell cannot leak config into an otherwise isolated identity.
`OPENCODE_CONFIG` is not scrubbed because ocenv sets it itself.

## Development

```sh
uv sync
uv run pytest              # unit + integration tests
```

Integration tests exec the real `opencode` binary and assert against `opencode debug config`
/ `opencode debug paths`; they skip automatically when `opencode` is not installed.

See [`DESIGN.md`](DESIGN.md) for the full design rationale and opencode config-resolution
details.
