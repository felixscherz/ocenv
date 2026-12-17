# ocenv

`ocenv` runs [opencode](https://opencode.ai) in an isolated profile: its own sessions, auth,
logs and prompt history. Link it as `opencode` ahead of the real binary on `PATH`, and every
`opencode` invocation, from your shell, an editor, a script or an agent, lands in the right
profile.

A profile is picked, in order, from:

1. `OCENV_PROFILE`, when it is set;
2. the directory: a profile can claim directory trees with `roots`;
3. `default_profile` in the config.

When none applies, `ocenv` is plain `opencode`: same arguments, same environment.

## Install

```sh
go install github.com/felixscherz/ocenv/cmd/ocenv@latest
```

With Nix: `nix profile install github:felixscherz/ocenv`, or use the flake's
`packages.<system>.default`. Or download a binary from the releases page. `ocenv` needs opencode v2,
and runs on macOS and Linux.

To use it in place of `opencode`, link it into a directory that comes before the real
opencode on `PATH`:

```sh
ln -s "$(command -v ocenv)" ~/.local/bin/opencode
```

Use a symlink (or a hard link), not a copy: `ocenv` finds the real opencode by skipping every
`opencode` on `PATH` that is `ocenv` itself, and it cannot recognize a copy. `ocenv` called by
its own name behaves the same.

## Configure

List profiles in `$XDG_CONFIG_HOME/ocenv/profiles.toml` (default `~/.config/ocenv/profiles.toml`):

```toml
default_profile = "personal"

[[profile]]
slug = "personal"
data = "~/.local/share/opencode-personal"

[[profile]]
slug = "acme"
name = "ACME"                            # optional, for display
data = "~/.local/share/opencode-acme"
roots = ["~/workspaces/acme"]            # optional: these trees select the profile
# state = "..."                          # optional, default <data>/state
# env = { HTTPS_PROXY = "http://proxy:3128" }
```

| Key | Meaning |
| --- | --- |
| `default_profile` | Profile used when neither `OCENV_PROFILE` nor a root applies. Without it, `ocenv` is plain `opencode` there. |
| `slug` | Lowercase letters, digits, `-` and `_`. Unique. |
| `data` | `XDG_DATA_HOME` for opencode: its database, auth and logs. Tools the agent runs (`gh`, `uv` and so on) also see it. |
| `state` | `XDG_STATE_HOME` for opencode: prompt history and TUI state. |
| `roots` | The profile applies when the target directory is a root or below it. With nested roots, the deepest wins. A root may belong to one profile only. |
| `env` | Variables set on opencode, after ocenv's own. |

Paths and `env` values may start with `~` and use `$VARS`. Unknown keys are an error, so typos
do not go unnoticed. Without a config file, `ocenv` is plain `opencode`.

If the config cannot be loaded, or `OCENV_PROFILE` names no profile, `ocenv` exits with an
error and opencode does not run: falling back would put your work in the wrong account.

## Use

```sh
cd ~/workspaces/acme/some/project
opencode                    # TUI with the acme profile
opencode run "..."          # same
opencode ~/workspaces/acme  # the directory argument picks the profile too
OCENV_PROFILE=personal opencode   # override the directory
```

Under a profile, `ocenv` runs opencode with:

| Variable | Value |
| --- | --- |
| `XDG_DATA_HOME` | the profile's `data` |
| `XDG_STATE_HOME` | the profile's `state` |
| `OPENCODE_DB` | `opencode.db`, so the database does not depend on opencode's release channel |
| `OPENCODE_AUTH_CONTENT` | empty, so inherited inline auth does not override the profile |
| `OCENV_PROFILE` | the profile's slug |

`OCENV_PROFILE` is exported however the profile was picked, so an `opencode` started from
inside a session (an agent's shell, say) stays in that session's profile, even in another
profile's root. It is also handy in prompts and status lines.

Each session runs with its own private server (`--standalone`) instead of opencode's shared
background service: `ocenv` adds the flag to the TUI and to `run`, `session`, `auth`,
`models`, `api`, `stats`, `reload`, `mini`, `machine`, `acp` and `pair`, unless you pass
`--server` or `--standalone` yourself. `mcp`, `debug`, `plugin`, `serve`, `upgrade` and
`uninstall` get the profile environment only. `opencode service ...` is passed through
unchanged: it manages the shared background service, which profiles do not use.

## Environment

| Variable | Meaning |
| --- | --- |
| `OCENV_PROFILE` | Profile to use, ahead of roots and the default. |
| `OCENV_CONFIG` | Config file. Default `$XDG_CONFIG_HOME/ocenv/profiles.toml`. |
| `OCENV_OPENCODE` | The real opencode binary. Default: the first `opencode` on `PATH` that is not ocenv. |

## Develop

```sh
go test -race ./...
```

The design is recorded in [docs/specs/profiles.md](docs/specs/profiles.md).
