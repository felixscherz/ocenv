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
`XDG_CONFIG_HOME`. Separating `XDG_CONFIG_HOME` alone does not fully separate auth. ocenv
therefore isolates all four XDG bases per identity.

## Model

**Identity** - an isolated opencode installation footprint. Owns the four XDG base
directories, so auth, config, state, and cache are fully separated. Auth (`auth.json`)
persists in the identity's data dir, so `opencode auth login` is done once per identity.

**Layer** - a named, reusable opencode config fragment (inline table in `ocenv.toml`, or a
reference to a JSON/JSONC file). E.g. `company-providers`, `personal-base`.

**Profile** - the launchable unit: an identity + an ordered list of layers + extra env +
a working directory. Launching composes the layers into an effective base config and
starts opencode.

### Mapping ocenv concepts to opencode levers

| ocenv concept | opencode mechanism |
|---------------|--------------------|
| Identity isolation | `XDG_DATA_HOME` / `XDG_CONFIG_HOME` / `XDG_STATE_HOME` / `XDG_CACHE_HOME` |
| Composed base config | written to `<identity>/config/opencode/opencode.json` → becomes opencode's **global base** (precedence #2) |
| Project config still layers on top | native project `.opencode` merge (precedence #4-5) is untouched |
| Forced last-mile overrides (optional) | `OPENCODE_CONFIG_CONTENT` (precedence #6) |
| Extra process env / cwd | plain env vars + `chdir` before exec |

Writing the composed config as the **global base** (rather than `OPENCODE_CONFIG_CONTENT`)
is deliberate: it keeps ocenv's config at the *lowest* precedence so a project's own
`.opencode` config still wins, matching normal opencode expectations. `OPENCODE_CONFIG_CONTENT`
is reserved for the rare "this must override everything" case.

## Configuration file: `ocenv.toml`

Discovered at `$XDG_CONFIG_HOME/ocenv/ocenv.toml` (falling back to `~/.config/ocenv/ocenv.toml`),
overridable with `--config`. Parsed with stdlib `tomllib` (Python 3.13).

```toml
# Reusable config fragments -------------------------------------------------

# A layer sets exactly one source: an inline fragment under `.config`, or a `file`
# reference. ocenv directives (`file`) and the opencode payload (`.config`) never mix.

[layers.personal-base.config]
# inline fragment
model = "anthropic/claude-opus-4-8"

[layers.company-providers]
# reference an existing file (JSON or JSONC), path is expanded
file = "~/workspaces/acme/acme-opencode/.opencode/providers.json"

[layers.timetrack.config.provider.company]
# inline nested provider config
name = "Company Gateway"

# Identities ----------------------------------------------------------------

[identities.personal]
# root defaults to the managed location if omitted:
#   ~/.local/share/ocenv/identities/<name>
[identities.work]
root = "~/.local/share/ocenv/identities/work"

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

Rename the existing scaffold package `opencode_builder` → `ocenv`.

```
src/ocenv/
  __init__.py
  models.py     # Identity, Layer, Profile, Config (pydantic models)
  loader.py     # locate + parse ocenv.toml into Config; resolve layer refs
  compose.py    # merge_deep() mirroring opencode's mergeConfig semantics
  paths.py      # per-identity XDG base dir resolution + materialization
  launch.py     # build env, write composed config, chdir, os.execvp("opencode")
  cli.py        # Typer app
```

### Core functions

- `compose.merge_deep(base: dict, overlay: dict) -> dict` - deep-merge dicts, overlay
  arrays replace base arrays, `instructions` concatenated + de-duplicated. Mirrors
  opencode so `ocenv show` output matches what opencode will actually load.
- `compose.compose_profile(profile, layers) -> dict` - fold the profile's layers
  left-to-right through `merge_deep`.
- `paths.identity_dirs(identity) -> XdgDirs` - resolve/create the four base dirs.
- `launch.build_env(profile, identity) -> dict[str, str]` - start from `os.environ`,
  **scrub opencode's own config levers** (see below), set the four XDG vars, then merge
  profile `env`.
- `launch.launch(profile, args)` - materialize composed config to
  `<config_home>/opencode/opencode.json`, `os.chdir(profile.cwd)`,
  `os.execvpe("opencode", ["opencode", *args], env)`.

`os.execvpe` (not `subprocess`) so opencode's TUI cleanly takes over the terminal and
signals/exit codes pass through; the binary is found on `PATH`.

**Env scrubbing (required for isolation).** Setting the four XDG vars is not sufficient:
opencode reads several env vars that point at config *outside* the XDG bases, and a stray
value in the parent shell silently breaks isolation. (Verified: a shell with
`OPENCODE_CONFIG` set leaked an unrelated provider into an otherwise isolated
`opencode debug config`.) `build_env` therefore starts from `os.environ` and **removes**
these unless a profile opts back in:

- `OPENCODE_CONFIG` - extra config file (precedence #3)
- `OPENCODE_CONFIG_CONTENT` - inline JSON (precedence #6); ocenv itself may set this for
  the rare "override everything" case
- `OPENCODE_CONFIG_DIR` - redirects the config dir (precedence #2/#5)
- `OPENCODE_DISABLE_PROJECT_CONFIG` - would suppress native project merge (precedence #4)

### Library vs CLI

`cli.py` is a thin Typer layer over the library functions above, so profiles can be driven
either from `ocenv.toml` (CLI) or programmatically by importing `ocenv`.

## CLI surface (Typer)

Profile selection is a **global option** (aws-cli style), not a positional argument, so it
is declared once on the top-level callback and applies uniformly to every command:

```
ocenv --profile <p> opencode [-- <opencode args...>]  # set up env + compose, exec opencode
ocenv --profile <p> show                              # print effective composed config as JSON
ocenv --profile <p> env                               # print resolved env (export lines)
ocenv list                                            # list profiles + identities (ignores --profile)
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

Add to `pyproject.toml` (currently zero deps, `requires-python >=3.13`):

- `typer` - CLI
- `pydantic` - `ocenv.toml` schema validation + clear errors

TOML reading uses stdlib `tomllib`. Rename the project from `opencode-builder` to `ocenv`
and update the `[project].name` and entry point.

Add a console script entry point:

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

- **Config validation depth** - validate composed output against opencode's JSON schema
  (`https://opencode.ai/config.json`) in `ocenv show`? Nice safety net, optional.
- **JSONC layers** - file layers may be `.jsonc`; need a comment-tolerant parser if so.
- **Shell completions** - Typer can generate them; `ocenv --install-completion`.
