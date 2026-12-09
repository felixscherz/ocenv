// Package cli routes an ocenv invocation: plain opencode outside workspaces, the workspace's own
// server inside one, `ocenv opencode ...` for opencode with the workspace environment alone, and
// `ocenv service ...` for managing workspace servers.
package cli

import (
	"errors"
	"fmt"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"text/tabwriter"
	"time"

	"github.com/felixscherz/ocenv/internal/server"
	"github.com/felixscherz/ocenv/internal/workspace"
)

// App holds everything an invocation depends on, so tests can replace it.
type App struct {
	Config   *workspace.Config
	Manager  *server.Manager
	Opencode string // opencode binary
	Cwd      string
	Stdout   io.Writer
	Stderr   io.Writer
	// Exec replaces the process with argv; it only returns on failure.
	Exec func(argv []string, env []string) error
}

// Subcommands that accept --server and so can talk to the workspace server.
var serverSubcommands = set("run", "session", "auth", "models", "api", "stats", "reload", "mini", "machine")

// Subcommands that run locally: they get the workspace's data and state dirs but no server.
var localSubcommands = set("mcp", "debug", "plugin", "upgrade", "update", "uninstall")

// Subcommands that cannot be pointed at a workspace server and would reach the default
// background service or start their own; ocenv refuses them inside a workspace.
var refusedSubcommands = set("acp", "pair", "serve")

// Root flags that take a separate value, so the value is not mistaken for a directory.
var valueFlags = set("--session", "-s", "--prompt", "-p", "--server", "--log-level", "--completions")

func set(items ...string) map[string]bool {
	m := make(map[string]bool, len(items))
	for _, s := range items {
		m[s] = true
	}
	return m
}

// Run handles one invocation and returns the exit code.
func (a *App) Run(args []string) int {
	if err := a.run(args); err != nil {
		fmt.Fprintf(a.Stderr, "ocenv: %v\n", err)
		return 1
	}
	return 0
}

func (a *App) run(args []string) error {
	if len(args) > 0 && args[0] == "service" {
		return a.service(args[1:])
	}
	if len(args) > 0 && args[0] == "opencode" {
		return a.local(args[1:])
	}
	sub, ws := a.target(args)
	if ws == nil {
		return a.exec(args, os.Environ())
	}

	switch {
	case refusedSubcommands[sub]:
		return fmt.Errorf("%q cannot use the %s workspace server; run it outside %s, or as plain `opencode %s` if you mean the default server", sub, ws.Slug, ws.Root, sub)
	case localSubcommands[sub], helpOrVersion(args), hasFlag(args, "--server"), hasFlag(args, "--standalone"):
		// No workspace server: these run locally, or the caller picked the server.
		return a.exec(args, server.WorkspaceEnv(os.Environ(), ws, "", a.Manager.StateDir))
	}
	st, err := a.Manager.Ensure(ws)
	if err != nil {
		return err
	}
	return a.exec(withServer(args, st.URL), server.WorkspaceEnv(os.Environ(), ws, st.Password, a.Manager.StateDir))
}

// local runs `ocenv opencode ...`: opencode with the workspace environment, no server routing.
// Commands that talk to a server would reach the default background service with workspace
// data, so they need an explicit --server or --standalone.
func (a *App) local(args []string) error {
	sub, ws := a.target(args)
	if ws == nil {
		return a.exec(args, os.Environ())
	}
	needsServer := sub == "" || serverSubcommands[sub] || sub == "acp" || sub == "pair"
	if needsServer && !helpOrVersion(args) && !hasFlag(args, "--server") && !hasFlag(args, "--standalone") {
		what := "opencode"
		if sub != "" {
			what += " " + sub
		}
		return fmt.Errorf("`ocenv %s` would reach the default opencode server with %s data; use `ocenv %s` for the workspace server, or pass --standalone or --server",
			what, ws.Slug, strings.TrimPrefix(strings.TrimPrefix(what, "opencode"), " "))
	}
	password := ""
	if status, st, err := a.Manager.Check(ws.Slug); err == nil && status == server.Running {
		password = st.Password // so --server <workspace url> authenticates
	}
	return a.exec(args, server.WorkspaceEnv(os.Environ(), ws, password, a.Manager.StateDir))
}

// target finds the subcommand and the workspace of the target directory: the root command's
// directory argument if it names one, otherwise the current directory.
func (a *App) target(args []string) (string, *workspace.Workspace) {
	sub, dirArg := parseArgs(args)
	dir := a.Cwd
	if sub == "" && dirArg != "" {
		p := workspace.Expand(dirArg)
		if !filepath.IsAbs(p) {
			p = filepath.Join(a.Cwd, p)
		}
		if info, err := os.Stat(p); err == nil && info.IsDir() {
			dir = p
		}
	}
	return sub, a.Config.Match(dir)
}

func (a *App) exec(args, env []string) error {
	return a.Exec(append([]string{a.Opencode}, args...), env)
}

// parseArgs finds the subcommand, or for the root command its directory argument.
func parseArgs(args []string) (sub, dir string) {
	for i := 0; i < len(args); i++ {
		arg := args[i]
		if arg == "--" {
			if i+1 < len(args) {
				return "", args[i+1]
			}
			return "", ""
		}
		if strings.HasPrefix(arg, "-") {
			if valueFlags[arg] {
				i++
			}
			continue
		}
		if serverSubcommands[arg] || localSubcommands[arg] || refusedSubcommands[arg] || arg == "service" {
			return arg, ""
		}
		return "", arg
	}
	return "", ""
}

func hasFlag(args []string, flag string) bool {
	for _, a := range args {
		if a == "--" {
			return false
		}
		if a == flag || strings.HasPrefix(a, flag+"=") {
			return true
		}
	}
	return false
}

func helpOrVersion(args []string) bool {
	return hasFlag(args, "--help") || hasFlag(args, "-h") || hasFlag(args, "--version") || hasFlag(args, "-v")
}

// withServer appends --server, which opencode only accepts after the subcommand, ahead of any "--".
func withServer(args []string, url string) []string {
	out := make([]string, 0, len(args)+2)
	for i, a := range args {
		if a == "--" {
			out = append(out, "--server", url)
			return append(out, args[i:]...)
		}
		out = append(out, a)
	}
	return append(out, "--server", url)
}

const serviceUsage = `usage: ocenv service <action> [slug]

Manage workspace servers. Without a slug, the action applies to the workspace of the current
directory; outside every workspace, ocenv service passes through to opencode service.

  list                 all workspaces and their servers
  status [slug]        whether the server is running, its URL and PID
  start [slug]         start the server if it is not running
  stop [slug]          stop the server
  restart [slug]       stop, then start
  logs [-f] [slug]     show (or follow) the server log
`

func (a *App) service(args []string) error {
	if len(args) == 0 {
		if a.Config.Match(a.Cwd) == nil {
			return a.exec(append([]string{"service"}, args...), os.Environ())
		}
		fmt.Fprint(a.Stdout, serviceUsage)
		return nil
	}
	action, rest := args[0], args[1:]
	follow := false
	if action == "logs" {
		rest = dropFlag(rest, "-f", &follow)
	}
	if action == "list" {
		return a.list()
	}
	if action == "help" || action == "--help" || action == "-h" {
		fmt.Fprint(a.Stdout, serviceUsage)
		return nil
	}

	var ws *workspace.Workspace
	switch {
	case len(rest) == 1 && !strings.HasPrefix(rest[0], "-") && isWorkspaceAction(action):
		if ws = a.Config.Find(rest[0]); ws == nil {
			return fmt.Errorf("no workspace %q (have: %s)", rest[0], strings.Join(a.Config.Slugs(), ", "))
		}
	case len(rest) == 0:
		ws = a.Config.Match(a.Cwd)
	}
	if ws == nil {
		if cur := a.Config.Match(a.Cwd); cur != nil {
			return fmt.Errorf("inside workspace %s, `ocenv service %s` is not supported; workspace servers take their env from %s. Use `opencode service %s` for the default background service", cur.Slug, strings.Join(args, " "), a.Config.Path, strings.Join(args, " "))
		}
		return a.exec(append([]string{"service"}, args...), os.Environ())
	}

	switch action {
	case "status":
		return a.status(ws)
	case "start":
		st, err := a.Manager.Ensure(ws)
		if err != nil {
			return err
		}
		fmt.Fprintf(a.Stdout, "%s: running at %s (pid %d)\n", ws.Slug, st.URL, st.PID)
	case "stop":
		stopped, err := a.Manager.Stop(ws.Slug)
		if err != nil {
			return err
		}
		if stopped {
			fmt.Fprintf(a.Stdout, "%s: stopped\n", ws.Slug)
		} else {
			fmt.Fprintf(a.Stdout, "%s: not running\n", ws.Slug)
		}
	case "restart":
		if _, err := a.Manager.Stop(ws.Slug); err != nil {
			return err
		}
		st, err := a.Manager.Ensure(ws)
		if err != nil {
			return err
		}
		fmt.Fprintf(a.Stdout, "%s: running at %s (pid %d)\n", ws.Slug, st.URL, st.PID)
	case "logs":
		argv := []string{"tail", "-n", "200"}
		if follow {
			argv = append(argv, "-f")
		}
		log := a.Manager.LogPath(ws.Slug)
		if _, err := os.Stat(log); errors.Is(err, os.ErrNotExist) {
			return fmt.Errorf("%s: no log yet at %s", ws.Slug, log)
		}
		tail, err := exec.LookPath("tail")
		if err != nil {
			return err
		}
		argv[0] = tail
		return a.Exec(append(argv, log), os.Environ())
	}
	return nil
}

func isWorkspaceAction(action string) bool {
	switch action {
	case "status", "start", "stop", "restart", "logs":
		return true
	}
	return false
}

func dropFlag(args []string, flag string, found *bool) []string {
	out := args[:0:0]
	for _, a := range args {
		if a == flag {
			*found = true
			continue
		}
		out = append(out, a)
	}
	return out
}

func (a *App) status(ws *workspace.Workspace) error {
	status, st, err := a.Manager.Check(ws.Slug)
	if err != nil {
		return err
	}
	fmt.Fprintf(a.Stdout, "%s (%s): %s\n", ws.Slug, ws.Name, status)
	if st != nil {
		fmt.Fprintf(a.Stdout, "  url      %s\n  pid      %d\n  started  %s (%s ago)\n",
			st.URL, st.PID, st.StartedAt.Local().Format(time.DateTime), time.Since(st.StartedAt).Round(time.Second))
	}
	fmt.Fprintf(a.Stdout, "  root     %s\n  data     %s\n  state    %s\n  log      %s\n",
		ws.Root, ws.Data, ws.State, a.Manager.LogPath(ws.Slug))
	return nil
}

func (a *App) list() error {
	if len(a.Config.Workspaces) == 0 {
		fmt.Fprintf(a.Stdout, "no workspaces in %s\n", a.Config.Path)
		return nil
	}
	tw := tabwriter.NewWriter(a.Stdout, 0, 0, 2, ' ', 0)
	fmt.Fprintln(tw, "SLUG\tNAME\tSTATUS\tPID\tURL\tROOT")
	for i := range a.Config.Workspaces {
		ws := &a.Config.Workspaces[i]
		status, st, err := a.Manager.Check(ws.Slug)
		if err != nil {
			return err
		}
		pid, url := "-", "-"
		if st != nil {
			pid, url = fmt.Sprint(st.PID), st.URL
		}
		fmt.Fprintf(tw, "%s\t%s\t%s\t%s\t%s\t%s\n", ws.Slug, ws.Name, status, pid, url, ws.Root)
	}
	return tw.Flush()
}
