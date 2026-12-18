// Package cli routes an invocation of ocenv, or of the `opencode` shim that links to it: it
// picks a profile and runs the real opencode with that profile's environment and a private
// server, or runs opencode unchanged when no profile applies.
package cli

import (
	"fmt"
	"io"
	"maps"
	"os"
	"path/filepath"
	"slices"
	"strings"

	"github.com/felixscherz/ocenv/internal/profile"
)

// App holds everything an invocation depends on, so tests can replace it.
type App struct {
	Config *profile.Config
	// FindOpencode locates the real opencode binary. It is only called when opencode runs.
	FindOpencode func() (string, error)
	Cwd          string
	// Environ is the environment ocenv received.
	Environ []string
	Stderr  io.Writer
	// Exec replaces the process with argv; it only returns on failure.
	Exec func(argv []string, env []string) error
}

// Subcommands that can run with a private server, so they get --standalone under a profile.
var standaloneSubcommands = set("run", "session", "auth", "models", "api", "stats", "reload", "mini", "machine")

// Subcommands that are not a directory argument; those not in standaloneSubcommands run with
// the profile environment only, except service.
var otherSubcommands = set("acp", "pair", "mcp", "debug", "plugin", "upgrade", "update", "uninstall", "serve", "service")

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
	sub, dirArg := parseArgs(args)
	p, err := a.resolve(dirArg)
	if err != nil {
		return err
	}
	if p == nil || sub == "service" {
		return a.exec(args, a.Environ)
	}
	if (sub == "" || standaloneSubcommands[sub]) && !helpOrVersion(args) && !hasFlag(args, "--server") && !hasFlag(args, "--standalone") {
		args = withStandalone(args)
	}
	return a.exec(args, ProfileEnv(a.Environ, p))
}

// resolve picks the profile: OCENV_PROFILE, else the profile whose root holds the target
// directory, else the default. nil means none applies.
func (a *App) resolve(dirArg string) (*profile.Profile, error) {
	if slug := getenv(a.Environ, "OCENV_PROFILE"); slug != "" {
		p := a.Config.Find(slug)
		if p == nil {
			have := strings.Join(a.Config.Slugs(), ", ")
			if have == "" {
				have = "none"
			}
			return nil, fmt.Errorf("OCENV_PROFILE=%s is not a profile in %s (have: %s)", slug, a.Config.Path, have)
		}
		return p, nil
	}
	if p := a.Config.Match(a.targetDir(dirArg)); p != nil {
		return p, nil
	}
	if a.Config.DefaultProfile != "" {
		return a.Config.Find(a.Config.DefaultProfile), nil
	}
	return nil, nil
}

// targetDir is the root command's directory argument if it names a directory, else the
// current directory.
func (a *App) targetDir(dirArg string) string {
	if dirArg != "" {
		p := profile.Expand(dirArg)
		if !filepath.IsAbs(p) {
			p = filepath.Join(a.Cwd, p)
		}
		if info, err := os.Stat(p); err == nil && info.IsDir() {
			return p
		}
	}
	return a.Cwd
}

func (a *App) exec(args, env []string) error {
	bin, err := a.FindOpencode()
	if err != nil {
		return err
	}
	return a.Exec(append([]string{bin}, args...), env)
}

// ProfileEnv is env with the profile's isolation variables, OCENV_PROFILE and its own env set.
func ProfileEnv(env []string, p *profile.Profile) []string {
	env = SetEnv(env, "XDG_DATA_HOME", p.Data)
	env = SetEnv(env, "XDG_STATE_HOME", p.State)
	env = SetEnv(env, "OPENCODE_DB", "opencode.db")
	// Inline auth inherited from the caller would override the profile's auth.json.
	env = SetEnv(env, "OPENCODE_AUTH_CONTENT", "")
	env = SetEnv(env, "OCENV_PROFILE", p.Slug)
	for _, k := range slices.Sorted(maps.Keys(p.Env)) {
		env = SetEnv(env, k, p.Env[k])
	}
	return env
}

// SetEnv sets key=value in env, replacing any earlier value.
func SetEnv(env []string, key, value string) []string {
	prefix := key + "="
	out := env[:0:0]
	for _, kv := range env {
		if !strings.HasPrefix(kv, prefix) {
			out = append(out, kv)
		}
	}
	return append(out, prefix+value)
}

func getenv(env []string, key string) string {
	v := ""
	for _, kv := range env {
		if k, val, ok := strings.Cut(kv, "="); ok && k == key {
			v = val
		}
	}
	return v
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
		if standaloneSubcommands[arg] || otherSubcommands[arg] {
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

// withStandalone appends --standalone, which opencode only accepts after the subcommand,
// ahead of any "--".
func withStandalone(args []string) []string {
	out := make([]string, 0, len(args)+1)
	for i, a := range args {
		if a == "--" {
			out = append(out, "--standalone")
			return append(out, args[i:]...)
		}
		out = append(out, a)
	}
	return append(out, "--standalone")
}
