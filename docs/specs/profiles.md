# Profiles: ocenv as an opencode shim

Status: Implemented
Date: 2026-12-17

## Background

ocenv v2 runs opencode against one long-running server per workspace. A workspace is a
directory tree (`root`) with its own data and state directories; inside it, `ocenv` starts the
workspace's `opencode serve` and connects with `--server`. Outside every workspace, `ocenv` is
plain opencode and uses opencode's default background service.

This only helps when `ocenv` is what gets called. Other tools, scripts and editors call
`opencode` directly, and so do agents running inside a session. The goal is to put ocenv in
place of the global `opencode` binary, so that every invocation lands in the right account. An
explicit `OCENV_PROFILE` variable selects the account; the directory selects it otherwise; a
configured default covers the rest. Accounts are isolated the way Orca isolates opencode:
through `XDG_DATA_HOME`, `XDG_STATE_HOME`, `OPENCODE_DB` and an empty `OPENCODE_AUTH_CONTENT`.

## Reasoning

- A shim must be transparent: same arguments, same exit code, no ocenv-specific subcommands
  in the way. So ocenv has no subcommands of its own any more, and `ocenv` and `opencode`
  (a link to ocenv) behave the same.
- Server management per workspace is the bulk of ocenv's complexity (state files, locks,
  health checks, process groups, `ocenv service`). Running every profile with
  `--standalone` removes all of it. The cost is that each TUI starts its own server and open
  sessions do not see each other live; that was accepted.
- An account (auth, sessions, history) is the unit of isolation, not a directory. Directories
  are one way to pick an account, so a profile carries `roots` rather than a workspace carrying
  data directories.
- Picking the wrong account silently is the failure that matters: work for one client lands
  in another's data. Every ambiguous or broken input therefore stops ocenv before opencode runs.

## Alternatives considered

- **Keep workspaces with servers, add profiles beside them.** Two concepts with overlapping
  data directories and a precedence table between them. Rejected as more complex than needed.
- **Select profiles only through `OCENV_PROFILE`, by directory via direnv.** Works only in
  shells with the direnv hook, not for editors or launchers. Rejected in favor of `roots`.
- **Detect the shim from argv[0] and keep `ocenv service`/`ocenv opencode`.** Unnecessary once
  servers are gone.
- **Export `OCENV_PROFILE` only when it was set explicitly.** A nested `opencode` (an agent's
  shell `cd`ing into another profile's root) would switch accounts mid-session. Rejected.
- **Fall back to plain opencode when the config is broken.** Would silently put work in the
  default account. Rejected.
- **Refuse while a leftover `workspaces.toml` exists.** ocenv has one known user; their file
  is migrated by hand instead.

## Design

### Configuration (NORMATIVE)

- The config file is `$OCENV_CONFIG`, else `$XDG_CONFIG_HOME/ocenv/profiles.toml`
  (`XDG_CONFIG_HOME` defaults to `~/.config`).
- A missing file is an empty config.
- Top-level key `default_profile` (optional): the slug of a profile.
- `[[profile]]` entries with keys:

  | Key | Required | Meaning |
  | --- | --- | --- |
  | `slug` | yes | Matches `^[a-z0-9][a-z0-9_-]*$`; unique. |
  | `name` | no | For display; defaults to `slug`. |
  | `data` | yes | Becomes `XDG_DATA_HOME`. |
  | `state` | no | Becomes `XDG_STATE_HOME`; defaults to `<data>/state`. |
  | `roots` | no | Directory trees that select this profile. |
  | `env` | no | Variables set on opencode, after ocenv's own. |

- Paths (`data`, `state`, `roots`) and `env` values expand a leading `~` and `$VARS`. Paths
  must be absolute after expansion; existing paths are resolved through symlinks.
- Load fails, and ocenv exits 1 before running anything, when: the file does not parse, it
  has unknown keys, a slug is invalid or duplicated, `data` is missing, a path is not
  absolute, the same root (after expansion and symlink resolution) appears more than once
  across all profiles, or `default_profile` names no profile.

### Resolution (NORMATIVE)

The target directory is the root command's `[directory]` argument when it names an existing
directory, otherwise the current directory. The profile is, in order:

1. `OCENV_PROFILE`, when set and not empty. An unknown slug exits 1 with an error that lists
   the configured slugs; opencode does not run.
2. The profile whose root is the target directory or contains it. With nested roots the
   deepest wins.
3. `default_profile`, when set.
4. None: ocenv execs the real opencode with the arguments and environment unchanged.

### Running under a profile (NORMATIVE)

- ocenv execs the real opencode with the environment it received plus, in this order:
  `XDG_DATA_HOME=<data>`, `XDG_STATE_HOME=<state>`, `OPENCODE_DB=opencode.db`,
  `OPENCODE_AUTH_CONTENT=` (set, empty), `OCENV_PROFILE=<slug>`, then the profile's `env`.
- `OCENV_PROFILE` is exported however the profile was selected.
- `--standalone` is added for the root command (TUI) and the subcommands `run`, `session`,
  `auth`, `models`, `api`, `stats`, `reload`, `mini`, `machine`, `acp` and `pair`; it is
  inserted after the arguments, ahead of the first `--`. It is not added when the arguments
  already contain `--server` or `--standalone` (also in `=value` form), or `--help`, `-h`,
  `--version` or `-v`.
- Other subcommands (`mcp`, `debug`, `plugin`, `upgrade`, `update`, `uninstall`, `serve`)
  get the profile environment and no flag.
- `service` is passed through with the arguments and environment unchanged.

### Finding opencode (NORMATIVE)

- `$OCENV_OPENCODE` when set; otherwise the first `opencode` on `PATH` that is not the
  running ocenv executable (compared by file identity, so symlinks and hard links to ocenv
  are skipped).
- `$OCENV_OPENCODE` pointing at ocenv itself, or no other `opencode` on `PATH`, exits 1 with an
  error naming `OCENV_OPENCODE`.
- A copy of the ocenv binary named `opencode` is not detected; the README says to install
  the shim as a symlink.

### Removed

Workspaces and everything tied to their servers: `[[workspace]]`, `port`, `pass_env`,
`ocenv service`, `ocenv opencode`, the state directory with its server files,
`OCENV_WORKSPACE` and `OCENV_STATE_DIR`. This is a breaking change.

### Guidance

- Directory matching keeps today's `Match`/`Canonical` logic.
- Tests capture `Exec` instead of replacing the process; the fake opencode server is no
  longer needed.

## Open questions

- A persistent server per profile, if standalone startup turns out too slow. Until then, every
  session is standalone.
- `pass_env` and a way to list profiles were left out; add them when needed.
