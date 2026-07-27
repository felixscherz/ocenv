# ocenv - Design Document

## Context

Running multiple "flavors" of [opencode](https://opencode.ai) side by side (personal
vs. work auth, company-specific providers, per-project config) is currently done with
hand-maintained shell aliases:

```sh
alias opencode-work="XDG_CONFIG_HOME=... opencode"
```

This does not scale. Each new context is another bespoke alias, there is no single place
to see how contexts differ, and - most importantly - opencode's `OPENCODE_CONFIG`
environment variable is a **single file pointer, not a stack**. You cannot express
"always include my company's providers *and* this project's config" through it. If a
project needs its own config file you must choose one or the other.

**ocenv** replaces the aliases with a declarative model of *identities* and *profiles*,
and a launcher that composes layered opencode config and starts opencode with the right
isolated environment.

## How opencode resolves config (verified against source)

From `packages/opencode/src/config/config.ts` in the opencode repo, config sources are
merged in this order (**later wins**):

1. Remote / well-known config (from auth accounts)
2. **Global base** - `config.json` / `opencode.json` / `opencode.jsonc` under
   `Global.Path.config`, which resolves to `OPENCODE_CONFIG_DIR ?? $XDG_CONFIG_HOME/opencode`
3. `OPENCODE_CONFIG` - one extra file
4. Project configs, walking up the tree (unless `OPENCODE_DISABLE_PROJECT_CONFIG`)
5. `.opencode/` directory configs (and `OPENCODE_CONFIG_DIR`)
6. `OPENCODE_CONFIG_CONTENT` - inline JSON string, merged **last / highest precedence**

Merge semantics (`mergeConfig` = remeda `mergeDeep`):

- Objects deep-merge; **source arrays replace target arrays**.
- The only special-cased array is `instructions`, which is concatenated + de-duplicated
  (`mergeConfigConcatArrays`, config.ts:45).
- `provider` is an **object keyed by provider id**, so providers compose via deep merge -
  this is why "company providers as a layer" works cleanly across sources.

Storage paths (independent XDG bases, `packages/core/src/global.ts`):

| Data | Path | XDG base |
|------|------|----------|
| Config | `$XDG_CONFIG_HOME/opencode` | `XDG_CONFIG_HOME` |
| **Auth** (`auth.json`) | `$XDG_DATA_HOME/opencode` | `XDG_DATA_HOME` |
| State | `$XDG_STATE_HOME/opencode` | `XDG_STATE_HOME` |
| Cache | `$XDG_CACHE_HOME/opencode` | `XDG_CACHE_HOME` |

**Key correction to the original mental model:** auth lives under `XDG_DATA_HOME`, *not*
`XDG_CONFIG_HOME`. Separating `XDG_CONFIG_HOME` alone does not separate auth - so
`XDG_DATA_HOME` is the one XDG base ocenv must redirect. It does *not* redirect the other
three by default (see the Identity section for why): config is handled via `OPENCODE_CONFIG`,
and state/cache stay shared.

## Model

**Identity** - an isolated opencode footprint. Isolation is deliberately narrow: only
`XDG_DATA_HOME` is redirected (so auth and the session db are per-identity), and the
composed config is injected through `OPENCODE_CONFIG`. State, cache, and the shared global
config stay shared. Auth (`auth.json`) persists in the identity's data dir, so
`opencode auth login` is done once per identity.

Why not isolate all four XDG bases? opencode reads its storage locations from the raw
`XDG_*` env vars, and those are inherited by every child process opencode spawns (the bash
tool, `$EDITOR`, an embedded terminal, `nvim`). Overriding `XDG_CONFIG_HOME` /
`XDG_STATE_HOME` / `XDG_CACHE_HOME` would silently redirect those tools' own config/state/
cache too. Only `XDG_DATA_HOME` is unavoidable, because `auth.json` lives there and opencode
exposes no non-XDG override for it - so that single redirect (and its lone side effect,
`nvim`'s plugin dir) is the price of per-identity auth. Config isolation is instead done
with the opencode-specific `OPENCODE_CONFIG` file pointer, which never touches XDG.

An identity may set `isolate_config = true` to also drop the shared `~/.config/opencode`
global base. opencode always reads that base from `$XDG_CONFIG_HOME/opencode` (the
`OPENCODE_CONFIG_DIR` override only *adds* a dir at precedence #5, it does not replace the
base - verified against the binary), so the only way to suppress it is to point
`XDG_CONFIG_HOME` at an empty dir. That redirect *is* inherited by child tools, hence it is
opt-in rather than the default.

**Layer** - a named, reusable fragment contributing a config payload and/or environment
variables. The config payload has one source (inline `config` table *or* a `file`
reference, never both). The environment is independent and comes from up to three sources
on the same layer: `env_file` (dotenv-style `KEY=VALUE` file, or a list of them),
`env_command` (a command whose stdout is parsed as `KEY=VALUE` lines), and inline `env`
literals. A layer may be config-only, file-only, env-only (any env source), or a mix. E.g.
`company-providers` (config), `company-secrets` (`env`-only), `bw-secrets` (`env_command`).

Env composes on its own axis. Within a layer (`resolve_layer_env`) the sources fold
`env_file` → `env_command` → inline `env`, so an explicit inline literal wins. `env_file`
is pure data (no `$VAR` interpolation or command substitution); `env_command` runs on the
host at prepare-time via `shlex.split` with no shell, bounded by a timeout, inheriting
`os.environ` (so a secrets-manager session like `BW_SESSION` flows through) and failing the
launch on a missing binary or nonzero exit. Both share one `parse_env_lines` parser.
Command execution is gated by `run_env_commands` on `prepare`/`resolve_profile_layer_envs`
so inert callers can skip it; `doctor` never runs commands, it only checks the binary
resolves on `PATH`. The resolved per-layer dicts then fold left-to-right across layers
(later wins, a flat replace - no deep merge), and `profile.env` is applied last. Secrets
from `env_command` reach opencode only through the in-memory `execvpe` env; the only thing
written to disk is the composed config, which references them via opencode's `{env:...}`.
ocenv's *managed* vars (`XDG_DATA_HOME`, `OPENCODE_CONFIG`, and `XDG_CONFIG_HOME` for a
hermetic identity) are pinned last of all in `build_env`, so layer/profile env can never
override them; when a layer/profile does set one, ocenv keeps its own value and emits a
warning naming the clobbered var(s).

**Profile** - the launchable unit: an identity + an ordered list of layers + extra env +
a working directory. Launching composes the layers into an effective base config and
starts opencode.

### Mapping ocenv concepts to opencode levers

| ocenv concept | opencode mechanism |
|---------------|--------------------|
| Auth / session isolation | `XDG_DATA_HOME` → `<identity>/data` |
| Composed config | written to `<identity>/opencode.json`, injected via `OPENCODE_CONFIG` (precedence #3) |
| Project config still layers on top | native project config merge (precedence #4-5) is untouched |
| Optional full config isolation | `isolate_config = true` → `XDG_CONFIG_HOME` = managed empty dir |
| Forced last-mile overrides (optional) | `OPENCODE_CONFIG_CONTENT` (precedence #6) |
| Extra process env / cwd | plain env vars + `chdir` before exec |

Injecting the composed config via `OPENCODE_CONFIG` (precedence #3) rather than the global
base (#2) or `OPENCODE_CONFIG_CONTENT` (#6) is deliberate on two counts. First, ocenv
already folds every layer into a single file, and `OPENCODE_CONFIG` is exactly a single-file
pointer. Second, #3 is still *below* project config (#4), so a project's own `.opencode`
config still wins, matching normal opencode expectations - while `OPENCODE_CONFIG`, unlike
`XDG_CONFIG_HOME`, is opencode-specific and so never leaks into other XDG-aware tools.
`OPENCODE_CONFIG_CONTENT` remains reserved for the rare "this must override everything" case.

## Configuration file: `ocenv.toml`

An explicit `--config` wins; otherwise a project-local `ocenv.toml` is discovered by
walking up from the cwd (nearest wins), falling back to
`$XDG_CONFIG_HOME/ocenv/ocenv.toml` (then `~/.config/ocenv/ocenv.toml`). Parsed with
stdlib `tomllib` (Python 3.13).

```toml
# Reusable fragments --------------------------------------------------------

# A layer's config payload has one source: an inline fragment under `.config`, or a `file`
# reference (never both). `env` is independent, so a layer may also be env-only.

[layers.personal-base.config]
# inline fragment
model = "anthropic/claude-opus-4-8"

[layers.company-providers]
# reference an existing file (JSON or JSONC), path is expanded
file = "~/workspaces/acme/acme-opencode/.opencode/providers.json"

[layers.company-secrets.env]
# env-only layer: a reusable bundle of environment variables
JIRA_URL = "https://jira.example"

[layers.timetrack.config.provider.company]
# inline nested provider config
name = "Company Gateway"

# Identities ----------------------------------------------------------------

[identities.personal]
# root defaults to the managed location if omitted:
#   ~/.local/share/ocenv/identities/<name>
[identities.work]
root = "~/.local/share/ocenv/identities/work"
# isolate_config = true   # optional: also suppress the shared ~/.config/opencode base

# Profiles ------------------------------------------------------------------

[profiles.work]
identity = "work"
layers = ["personal-base", "company-providers"]
cwd = "~/workspaces/acme"

[profiles.work.env]
SOME_TOKEN_ENV = "..."

[profiles.timetrack]
identity = "work"
layers = ["personal-base", "company-providers", "timetrack"]
cwd = "~/workspaces/company/timetrack"
```

Layers are applied in listed order (later layers win, following opencode's own deep-merge
semantics).

## Module layout

```
src/ocenv/
  __init__.py
  models.py     # Identity, Layer, Profile, Config (pydantic models)
  loader.py     # locate + parse ocenv.toml into Config; resolve layer refs + env sources
  compose.py    # merge_deep() mirroring opencode's mergeConfig semantics
  paths.py      # per-identity path resolution + the env delta + materialization
  launch.py     # build env, write composed config, chdir, os.execvp("opencode")
  doctor.py     # preflight diagnostics (paths, auth, env_command binaries)
  schema.py     # fetch/cache opencode's JSON schema + validate composed config
  cli.py        # Typer app
```

### Core functions

- `compose.merge_deep(base: dict, overlay: dict) -> dict` - deep-merge dicts, overlay
  arrays replace base arrays, `instructions` concatenated + de-duplicated. Mirrors
  opencode so `ocenv show` output matches what opencode will actually load.
- `compose.compose_layers(fragments) -> dict` - fold the layers' config payloads
  left-to-right through `merge_deep`.
- `compose.compose_env(layer_envs, profile_env) -> dict` - fold layer env left-to-right
  (flat replace), then apply `profile_env` last.
- `paths.identity_paths(identity, name) -> IdentityPaths` - resolve the identity's paths;
  `IdentityPaths.as_env()` returns the managed env delta (`XDG_DATA_HOME`, `OPENCODE_CONFIG`,
  and `XDG_CONFIG_HOME` when `isolate_config`).
- `launch.build_env(user_env, dirs) -> dict[str, str]` - start from `os.environ`,
  **scrub opencode's stray config levers** (see below), apply the composed layer/profile
  `user_env`, then apply `dirs.as_env()` **last** so managed vars always win.
  `clobbered_managed_vars` reports any managed var the user env tried to set, and
  `launch`/`env` warn on it.
- `launch.launch(profile, args)` - materialize composed config to `<identity>/opencode.json`,
  `os.chdir(profile.cwd)`, `os.execvpe("opencode", ["opencode", *args], env)`.

`os.execvpe` (not `subprocess`) so opencode's TUI cleanly takes over the terminal and
signals/exit codes pass through; the binary is found on `PATH`.

**Env scrubbing (required for isolation).** opencode reads several env vars that point at
config, and a stray value in the parent shell silently breaks isolation. (Verified: a shell
with `OPENCODE_CONFIG` set leaked an unrelated provider into an otherwise isolated
`opencode debug config`.) `build_env` therefore starts from `os.environ` and **removes**
these. Note `OPENCODE_CONFIG` is *not* scrubbed - ocenv sets it itself to the composed file,
which overrides any inherited value:

- `OPENCODE_CONFIG_CONTENT` - inline JSON (precedence #6); ocenv itself may set this for
  the rare "override everything" case
- `OPENCODE_CONFIG_DIR` - adds an extra config dir (precedence #5)
- `OPENCODE_DISABLE_PROJECT_CONFIG` - would suppress native project merge (precedence #4)

(`OPENCODE_CONFIG` is intentionally absent from this list: ocenv owns it.)

### Library vs CLI

`cli.py` is a thin Typer layer over the library functions above, so profiles can be driven
either from `ocenv.toml` (CLI) or programmatically by importing `ocenv`.

## CLI surface (Typer)

Profile selection is a **global option** (aws-cli style), not a positional argument, so it
is declared once on the top-level callback and applies uniformly to every command:

```
ocenv init                                              # scaffold a starter ocenv.toml
ocenv doctor                                            # preflight diagnostics
ocenv --profile <p> opencode [-- <opencode args...>]   # set up env + compose, exec opencode
ocenv --profile <p> exec -- <cmd...>                    # exec any command in the isolated env
ocenv --profile <p> show [--validate]                   # print effective composed config as JSON
ocenv --profile <p> env                                 # print resolved env (export lines)
ocenv list                                              # list profiles + identities (ignores --profile)
```

- `--profile` / `-p` is defined on the Typer callback with `envvar="OCENV_PROFILE"`, so it
  can also be set once per shell (the `AWS_PROFILE` equivalent).
- `ocenv opencode` is the launcher: it composes the profile, builds the isolated env, and
  `execvpe`s opencode with everything after `--` passed straight through. The `opencode`
  command uses `context_settings={"allow_extra_args": True, "ignore_unknown_options": True}`
  so opencode's own flags (`--help`, `--model`, ...) are not intercepted by Typer.
- The global option must come **before** the subcommand (a Click constraint):
  `ocenv --profile work opencode -- debug config`, not `ocenv opencode --profile work`.

`ocenv --profile <p> opencode -- debug config` is also the primary test lever: it lets
opencode resolve the composed config itself, so assertions run against opencode's real
resolution rather than ocenv's reimplementation of the merge. `ocenv show` remains the
payoff over aliases - it prints ocenv's composed base directly, making the layering
debuggable without launching opencode.

## Dependencies

`pyproject.toml` (`requires-python >=3.13`):

- `typer` - CLI
- `pydantic` - `ocenv.toml` schema validation + clear errors
- `json5` - parses JSON/JSONC layer files (JSON5 is a superset of JSONC: comments and
  trailing commas included). Chosen over a hand-rolled comment stripper after a naive
  regex-based one proved to corrupt `//` sequences inside strings (e.g. URLs).
- `jsonschema` (optional `validate` extra) - backs `ocenv show --validate`

TOML reading uses stdlib `tomllib`. The console script entry point is:

```toml
[project.scripts]
ocenv = "ocenv.cli:app"
```

## Verification

The core strategy is to let opencode resolve the composed environment itself and assert on
its output, so tests cover ocenv's composition *and* the env wiring end-to-end:

- `opencode debug config` prints the fully resolved config as JSON.
- `opencode debug paths` prints the resolved `data` / `config` / `cache` / `state`
  locations (as `key<whitespace>path` lines, not JSON).

Both honor the isolated `XDG_*` vars ocenv sets, so `ocenv --profile <p> opencode -- debug ...`
runs them inside the fully composed environment.

Two caveats when asserting on `debug config`: opencode **enriches** provider entries from
its catalog (extra `npm`/`models`/`cost` fields the source never set) and injects
remote/catalog keys (`$schema`, `username`, empty `agent`/`mode`/`plugin`). Assert on the
specific keys a layer sets, never deep-equal the whole blob.

1. `uv run ocenv list` - lists the profiles from a test `ocenv.toml`.
2. **Composition** - `ocenv --profile work opencode -- debug config`: assert the winning
   scalar comes from the last layer, `provider` deep-merges (both provider ids present),
   a non-`instructions` array is replaced by the last layer's, and `instructions` is
   concat + de-duplicated in the pinned order.
3. **Env scrub** - export a stray `OPENCODE_CONFIG` pointing at unrelated config, then run
   step 2: its keys must be **absent** from the resolved config.
4. **Isolation** - compare `ocenv --profile personal opencode -- debug paths` against
   `--profile work`: the four base dirs are disjoint and rooted under each identity.
5. **Auth isolation** - `ocenv --profile personal opencode -- auth login`, then confirm
   `work`'s `XDG_DATA_HOME/opencode/auth.json` is absent/empty.
6. **Project override** - a project `.opencode/opencode.json` with a distinct `model` still
   wins over the composed base in `debug config` (precedence #4 > #2).
7. **Compose fidelity** - the materialized `<config_home>/opencode/opencode.json` is
   JSON-identical to `ocenv show <p>`, isolating an ocenv compose bug from opencode's merge.
8. **Unit tests for `compose.merge_deep`** - object deep-merge, array replacement,
   `instructions` concat/de-dup, later-layer-wins - asserted against opencode's documented
   semantics.

## Open questions / future

See [NICE-TO-HAVE.md](NICE-TO-HAVE.md) for the backlog of smaller ideas.
