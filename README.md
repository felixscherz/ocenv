# ocenv

`ocenv` runs [opencode](https://opencode.ai) in a separate environment per workspace, with its own server.

Outside every configured workspace, `ocenv` is plain `opencode`: same arguments, same default
background service. Inside a workspace root, or any directory below it, `ocenv` connects to that
workspace's own `opencode serve`, starting it in the background first if it is not running.
Each workspace server keeps its sessions, auth, logs and prompt history in the workspace's
own directories, so work for one customer never lands in another's or in your default data.

## Install

```sh
go install github.com/felixscherz/ocenv/cmd/ocenv@latest
```

With Nix: `nix profile install github:felixscherz/ocenv`, or use the flake's
`packages.<system>.default`. Or download a binary from the releases page. `ocenv` needs opencode v2 on `PATH`
(or `OCENV_OPENCODE` pointing at it), and runs on macOS and Linux.

## Configure

List workspaces in `$XDG_CONFIG_HOME/ocenv/workspaces.toml` (default
`~/.config/ocenv/workspaces.toml`):

```toml
[[workspace]]
slug = "acme"                            # used in file names and `ocenv service ... acme`
name = "ACME"                            # optional, for display
root = "~/workspaces/acme"               # the tree this workspace covers
data = "~/workspaces/acme/opencode-data"
# state = "..."    # optional, default <data>/state
# port = 49375     # optional, default: any free port
# env = { HTTPS_PROXY = "http://proxy:3128" }   # set on the server
# pass_env = ["LITELLM_API_KEY"]                 # fallback from the background service, see below
```

| Key | Meaning |
| --- | --- |
| `slug` | Lowercase letters, digits, `-` and `_`. Unique. |
| `root` | `ocenv` uses this workspace when the target directory is `root` or below it. With nested roots, the deepest one wins. The server runs with `root` as its working directory. |
| `data` | `XDG_DATA_HOME` for the server and its clients: opencode's database, auth and logs. Tools the agent runs (`gh`, `uv` and so on) also see it. |
| `state` | `XDG_STATE_HOME` for the server and its clients: prompt history and TUI state. |
| `port` | Pins the server port. |
| `env` | Variables set on the server. `~` and `$VARS` expand. |
| `pass_env` | Variables to fetch from the default background service (`opencode service get env NAME`) when they are not set in `ocenv`'s environment. Unset in both, `ocenv` warns. |

The server inherits the environment of the `ocenv` call that starts it, with `env` and `pass_env`
applied on top. That environment is fixed until the server restarts: a later `ocenv` from another
shell reuses the running server, so use `ocenv service restart` after changing variables.

Paths may start with `~` and use `$VARS`. Unknown keys are an error, so typos do not
go unnoticed. Without a config file, `ocenv` is plain `opencode`.

## Use

```sh
cd ~/workspaces/acme/some/project
ocenv                 # TUI on the acme server, starting it if needed
ocenv run "..."       # same server
ocenv ~/workspaces/acme   # the directory argument picks the workspace too
```

The target directory is the `[directory]` argument when one is given, otherwise the
current directory.

Inside a workspace:

- `run`, `session`, `auth`, `models`, `api`, `stats`, `reload`, `mini`, `machine` and the
  TUI connect to the workspace server.
- `mcp`, `debug`, `plugin`, `upgrade` and `uninstall` run locally with the workspace's data
  and state directories.
- `acp`, `pair` and `serve` are refused: they cannot be pointed at the workspace server and
  would reach the default service instead.
- An explicit `--server` or `--standalone` is left alone; the workspace directories still apply.

## Run opencode with the workspace environment only

```sh
ocenv opencode debug paths      # data and state paths of the current workspace
ocenv opencode mcp auth github  # MCP tokens land in the workspace data
```

`ocenv opencode ...` runs opencode with the workspace's `XDG_DATA_HOME`, `XDG_STATE_HOME` and
`OCENV_*` variables, and nothing else: no server is started and no `--server` is added. If the
workspace server is running, `OPENCODE_PASSWORD` is set too, so an explicit
`--server <url>` authenticates. The server-only `env` and `pass_env` are not applied.

Commands that talk to a server (the TUI, `run`, `session`, `auth`, `models`, `api`, `stats`,
`reload`, `mini`, `machine`, `acp`, `pair`) would reach the default background service with
workspace data, so `ocenv opencode` refuses them unless you pass `--server` or
`--standalone`. Use bare `ocenv` for those. Outside every workspace, `ocenv opencode` is
plain `opencode`.

## Manage servers

```sh
ocenv service list              # every workspace and its server
ocenv service status [slug]     # URL, PID, start time, paths
ocenv service start [slug]
ocenv service stop [slug]
ocenv service restart [slug]
ocenv service logs [-f] [slug]
```

Without a slug, these act on the workspace of the current directory. Outside every
workspace, `ocenv service ...` is `opencode service ...` and manages the default background
service. Inside a workspace, opencode's other service actions (`get`, `set`, `unset`) are
refused, because workspace servers take their environment from `workspaces.toml`.

## How it works

A running server is recorded in `$XDG_STATE_HOME/ocenv/server-<slug>.json` (default
`~/.local/state/ocenv`), mode 0600: URL, PID, password and start time. Next to it are a lock
file and the server log.

On each invocation inside a workspace, `ocenv`:

1. takes the workspace's lock, so parallel `ocenv` calls start one server, not several;
2. if a state file exists, asks the server for `/api/info` with its password and checks that
   the PID it reports is the recorded one. If so, `ocenv` uses that server;
3. otherwise stops whatever is left of the old server (only if that PID still runs an
   `opencode serve`), deletes the state file, and starts
   `opencode serve --hostname 127.0.0.1 --port 0` in its own session with a new random
   password. Once the server answers, `ocenv` writes the state file;
4. replaces itself with `opencode ... --server <url>`, with `OPENCODE_PASSWORD`,
   `XDG_DATA_HOME` and `XDG_STATE_HOME` set for the workspace.

`ocenv` also sets `OCENV_WORKSPACE=<slug>` (useful in prompts and status lines) and
`OCENV_STATE_DIR`, so that `ocenv` run from a shell inside opencode still finds its servers
even though `XDG_STATE_HOME` points into the workspace there.

`ocenv service stop` sends SIGTERM to the server's process group, which also takes down MCP
servers and other children, and SIGKILL after 10 seconds.

## Environment

| Variable | Default |
| --- | --- |
| `OCENV_CONFIG` | `$XDG_CONFIG_HOME/ocenv/workspaces.toml` |
| `OCENV_STATE_DIR` | `$XDG_STATE_HOME/ocenv` |
| `OCENV_OPENCODE` | `opencode` on `PATH` |

## Develop

```sh
go test -race ./...
```

The tests use the test binary itself as a stand-in for `opencode serve`
(`internal/fakeopencode`), so they need neither opencode nor network access.
