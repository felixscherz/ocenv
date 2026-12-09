// Package workspace loads the workspace list and finds the workspace a directory belongs to.
package workspace

import (
	"errors"
	"fmt"
	"io/fs"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strings"

	"github.com/BurntSushi/toml"
)

// Workspace is one [[workspace]] entry. Paths are absolute and cleaned after Load.
type Workspace struct {
	Slug string `toml:"slug"`
	Name string `toml:"name"`
	// Root is the directory tree the workspace covers; its server runs from here.
	Root string `toml:"root"`
	// Data becomes XDG_DATA_HOME for the server and its clients: sessions, auth, logs.
	Data string `toml:"data"`
	// State becomes XDG_STATE_HOME (prompt history, TUI state). Defaults to <data>/state.
	State string `toml:"state"`
	// Port pins the server port. 0 picks a free one.
	Port int `toml:"port"`
	// Env is set on the server process.
	Env map[string]string `toml:"env"`
	// PassEnv names variables copied to the server from ocenv's environment or, when unset there,
	// from the default background service (`opencode service get env NAME`).
	PassEnv []string `toml:"pass_env"`
}

// Config is the whole workspaces.toml file.
type Config struct {
	Workspaces []Workspace `toml:"workspace"`
	Path       string      `toml:"-"`
}

var slugPattern = regexp.MustCompile(`^[a-z0-9][a-z0-9_-]*$`)

// Load reads the config at path. A missing file is an empty config: ocenv then behaves like opencode.
func Load(path string) (*Config, error) {
	cfg := &Config{Path: path}
	md, err := toml.DecodeFile(path, cfg)
	if errors.Is(err, fs.ErrNotExist) {
		return cfg, nil
	}
	if err != nil {
		return nil, fmt.Errorf("%s: %w", path, err)
	}
	if undecoded := md.Undecoded(); len(undecoded) > 0 {
		keys := make([]string, len(undecoded))
		for i, k := range undecoded {
			keys[i] = k.String()
		}
		return nil, fmt.Errorf("%s: unknown keys: %s", path, strings.Join(keys, ", "))
	}
	seen := map[string]bool{}
	for i := range cfg.Workspaces {
		ws := &cfg.Workspaces[i]
		if err := ws.normalize(); err != nil {
			return nil, fmt.Errorf("%s: workspace %d (%q): %w", path, i+1, ws.Slug, err)
		}
		if seen[ws.Slug] {
			return nil, fmt.Errorf("%s: duplicate workspace slug %q", path, ws.Slug)
		}
		seen[ws.Slug] = true
	}
	return cfg, nil
}

func (ws *Workspace) normalize() error {
	if !slugPattern.MatchString(ws.Slug) {
		return fmt.Errorf("slug must match %s", slugPattern)
	}
	if ws.Name == "" {
		ws.Name = ws.Slug
	}
	var err error
	if ws.Root, err = absPath("root", ws.Root); err != nil {
		return err
	}
	if ws.Data, err = absPath("data", ws.Data); err != nil {
		return err
	}
	if ws.State == "" {
		ws.State = filepath.Join(ws.Data, "state")
	} else if ws.State, err = absPath("state", ws.State); err != nil {
		return err
	}
	if ws.Port < 0 || ws.Port > 65535 {
		return fmt.Errorf("port %d out of range", ws.Port)
	}
	return nil
}

// absPath expands ~ and $VARS, requires an absolute result, and resolves symlinks where the
// path exists so that /tmp and /private/tmp compare equal.
func absPath(key, p string) (string, error) {
	if p == "" {
		return "", fmt.Errorf("%s is required", key)
	}
	p = Expand(p)
	if !filepath.IsAbs(p) {
		return "", fmt.Errorf("%s must be an absolute path or start with ~: %q", key, p)
	}
	return Canonical(p), nil
}

// Expand replaces a leading ~ with the home directory and expands $VARS.
func Expand(p string) string {
	p = os.ExpandEnv(p)
	if p == "~" || strings.HasPrefix(p, "~/") {
		if home, err := os.UserHomeDir(); err == nil {
			p = home + p[1:]
		}
	}
	return p
}

// Canonical cleans p and resolves symlinks if it exists.
func Canonical(p string) string {
	p = filepath.Clean(p)
	if resolved, err := filepath.EvalSymlinks(p); err == nil {
		return resolved
	}
	return p
}

// Match returns the workspace whose root contains dir, preferring the deepest root, or nil.
func (c *Config) Match(dir string) *Workspace {
	dir = Canonical(dir)
	var best *Workspace
	for i := range c.Workspaces {
		ws := &c.Workspaces[i]
		if dir == ws.Root || strings.HasPrefix(dir, ws.Root+string(filepath.Separator)) {
			if best == nil || len(ws.Root) > len(best.Root) {
				best = ws
			}
		}
	}
	return best
}

// Find returns the workspace with the given slug, or nil.
func (c *Config) Find(slug string) *Workspace {
	for i := range c.Workspaces {
		if c.Workspaces[i].Slug == slug {
			return &c.Workspaces[i]
		}
	}
	return nil
}

// Slugs lists the configured slugs, sorted.
func (c *Config) Slugs() []string {
	out := make([]string, len(c.Workspaces))
	for i, ws := range c.Workspaces {
		out[i] = ws.Slug
	}
	sort.Strings(out)
	return out
}
