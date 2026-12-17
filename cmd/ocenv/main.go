// Command ocenv runs opencode in an isolated profile: its own data, state and auth.
//
// Link it as `opencode` ahead of the real binary on PATH and every opencode invocation picks a
// profile from OCENV_PROFILE, the directory, or the configured default. See README.md.
package main

import (
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"syscall"

	"github.com/felixscherz/ocenv/internal/cli"
	"github.com/felixscherz/ocenv/internal/profile"
)

func main() {
	os.Exit(run())
}

func run() int {
	cfg, err := profile.Load(configPath())
	if err != nil {
		fmt.Fprintf(os.Stderr, "ocenv: %v\n", err)
		return 1
	}
	cwd, err := os.Getwd()
	if err != nil {
		fmt.Fprintf(os.Stderr, "ocenv: %v\n", err)
		return 1
	}
	self, _ := os.Executable()
	app := &cli.App{
		Config: cfg,
		FindOpencode: func() (string, error) {
			return findOpencode(os.Getenv("OCENV_OPENCODE"), os.Getenv("PATH"), self)
		},
		Cwd:     cwd,
		Environ: os.Environ(),
		Stderr:  os.Stderr,
		Exec: func(argv, env []string) error {
			return syscall.Exec(argv[0], argv, env)
		},
	}
	return app.Run(os.Args[1:])
}

// configPath is $OCENV_CONFIG, else $XDG_CONFIG_HOME/ocenv/profiles.toml (default ~/.config).
func configPath() string {
	if p := os.Getenv("OCENV_CONFIG"); p != "" {
		return p
	}
	base := os.Getenv("XDG_CONFIG_HOME")
	if !filepath.IsAbs(base) {
		home, _ := os.UserHomeDir()
		base = filepath.Join(home, ".config")
	}
	return filepath.Join(base, "ocenv", "profiles.toml")
}

const setOpencode = "set OCENV_OPENCODE to the real opencode binary"

// findOpencode is explicit (from $OCENV_OPENCODE), else the first executable `opencode` on
// path that is not ocenv itself, so an `opencode` link to ocenv does not loop.
func findOpencode(explicit, path, self string) (string, error) {
	selfInfo, selfErr := os.Stat(self)
	isSelf := func(bin string) bool {
		info, err := os.Stat(bin)
		return selfErr == nil && err == nil && os.SameFile(info, selfInfo)
	}
	if explicit != "" {
		if isSelf(explicit) {
			return "", fmt.Errorf("OCENV_OPENCODE=%s is ocenv itself; %s", explicit, setOpencode)
		}
		return explicit, nil
	}
	for _, dir := range filepath.SplitList(path) {
		if dir == "" {
			dir = "."
		}
		bin := filepath.Join(dir, "opencode")
		info, err := os.Stat(bin)
		if err != nil || info.IsDir() || info.Mode()&0o111 == 0 || isSelf(bin) {
			continue
		}
		if !filepath.IsAbs(bin) {
			if abs, err := filepath.Abs(bin); err == nil {
				bin = abs
			}
		}
		return bin, nil
	}
	return "", errors.New("no opencode on PATH other than ocenv itself; " + setOpencode)
}
