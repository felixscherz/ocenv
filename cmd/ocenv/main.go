// Command ocenv runs opencode, connecting to a separate server per workspace.
//
// Outside every configured workspace ocenv is plain opencode. Inside one, it starts that
// workspace's server if needed (with the workspace's own data and state directories) and
// connects to it. See README.md.
package main

import (
	"errors"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"syscall"
	"time"

	"github.com/felixscherz/ocenv/internal/cli"
	"github.com/felixscherz/ocenv/internal/server"
	"github.com/felixscherz/ocenv/internal/workspace"
)

func main() {
	os.Exit(run())
}

func run() int {
	fail := func(err error) int {
		fmt.Fprintf(os.Stderr, "ocenv: %v\n", err)
		return 1
	}
	cfg, err := workspace.Load(configPath())
	if err != nil {
		return fail(err)
	}
	opencode, err := findOpencode()
	if err != nil {
		return fail(err)
	}
	cwd, err := os.Getwd()
	if err != nil {
		return fail(err)
	}
	app := &cli.App{
		Config:   cfg,
		Opencode: opencode,
		Cwd:      cwd,
		Stdout:   os.Stdout,
		Stderr:   os.Stderr,
		Manager: &server.Manager{
			StateDir:     stateDir(),
			Opencode:     opencode,
			StartTimeout: 30 * time.Second,
			Stderr:       os.Stderr,
		},
		Exec: func(argv, env []string) error {
			return syscall.Exec(argv[0], argv, env)
		},
	}
	return app.Run(os.Args[1:])
}

// configPath is $OCENV_CONFIG, else $XDG_CONFIG_HOME/ocenv/workspaces.toml (default ~/.config).
func configPath() string {
	if p := os.Getenv("OCENV_CONFIG"); p != "" {
		return p
	}
	return filepath.Join(xdg("XDG_CONFIG_HOME", ".config"), "ocenv", "workspaces.toml")
}

// stateDir is $OCENV_STATE_DIR, else $XDG_STATE_HOME/ocenv (default ~/.local/state). ocenv sets
// OCENV_STATE_DIR for opencode because it also changes XDG_STATE_HOME there.
func stateDir() string {
	if p := os.Getenv("OCENV_STATE_DIR"); p != "" {
		return p
	}
	return filepath.Join(xdg("XDG_STATE_HOME", filepath.Join(".local", "state")), "ocenv")
}

func xdg(env, fallback string) string {
	if p := os.Getenv(env); filepath.IsAbs(p) {
		return p
	}
	home, _ := os.UserHomeDir()
	return filepath.Join(home, fallback)
}

// findOpencode is $OCENV_OPENCODE, else opencode on PATH, refusing ocenv itself (e.g. an
// `opencode` symlink to ocenv), which would loop.
func findOpencode() (string, error) {
	bin := os.Getenv("OCENV_OPENCODE")
	if bin == "" {
		var err error
		if bin, err = exec.LookPath("opencode"); err != nil {
			return "", errors.New("opencode not found on PATH (set OCENV_OPENCODE to its path)")
		}
	}
	self, err := os.Executable()
	if err == nil && workspace.Canonical(self) == workspace.Canonical(bin) {
		return "", fmt.Errorf("%s is ocenv itself; set OCENV_OPENCODE to the real opencode binary", bin)
	}
	return bin, nil
}
