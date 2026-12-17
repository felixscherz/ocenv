// Package profile loads the profile list and picks the profile for an invocation.
package profile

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

// Profile is one [[profile]] entry: an isolated opencode account. Paths are absolute and
// canonical after Load.
type Profile struct {
	Slug string `toml:"slug"`
	Name string `toml:"name"`
	// Data becomes XDG_DATA_HOME: opencode's database, auth and logs.
	Data string `toml:"data"`
	// State becomes XDG_STATE_HOME (prompt history, TUI state). Defaults to <data>/state.
	State string `toml:"state"`
	// Roots are the directory trees that select this profile.
	Roots []string `toml:"roots"`
	// Env is set on opencode after ocenv's own variables. Values expand ~ and $VARS.
	Env map[string]string `toml:"env"`
}

// Config is the whole profiles.toml file.
type Config struct {
	DefaultProfile string    `toml:"default_profile"`
	Profiles       []Profile `toml:"profile"`
	Path           string    `toml:"-"`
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
	if err := cfg.validate(); err != nil {
		return nil, fmt.Errorf("%s: %w", path, err)
	}
	return cfg, nil
}

func (c *Config) validate() error {
	slugs := map[string]bool{}
	roots := map[string]string{}
	for i := range c.Profiles {
		p := &c.Profiles[i]
		if err := p.normalize(); err != nil {
			return fmt.Errorf("profile %d (%q): %w", i+1, p.Slug, err)
		}
		if slugs[p.Slug] {
			return fmt.Errorf("duplicate profile slug %q", p.Slug)
		}
		slugs[p.Slug] = true
		for _, r := range p.Roots {
			if other, ok := roots[r]; ok {
				return fmt.Errorf("root %s is listed by both %q and %q", r, other, p.Slug)
			}
			roots[r] = p.Slug
		}
	}
	if c.DefaultProfile != "" && !slugs[c.DefaultProfile] {
		return fmt.Errorf("default_profile %q is not a profile (have: %s)", c.DefaultProfile, strings.Join(c.Slugs(), ", "))
	}
	return nil
}

func (p *Profile) normalize() error {
	if !slugPattern.MatchString(p.Slug) {
		return fmt.Errorf("slug must match %s", slugPattern)
	}
	if p.Name == "" {
		p.Name = p.Slug
	}
	var err error
	if p.Data, err = absPath("data", p.Data); err != nil {
		return err
	}
	if p.State == "" {
		p.State = filepath.Join(p.Data, "state")
	} else if p.State, err = absPath("state", p.State); err != nil {
		return err
	}
	for i, r := range p.Roots {
		if p.Roots[i], err = absPath("roots", r); err != nil {
			return err
		}
	}
	for k, v := range p.Env {
		p.Env[k] = Expand(v)
	}
	return nil
}

// absPath expands ~ and $VARS, requires an absolute result, and resolves symlinks where the
// path exists so that /tmp and /private/tmp compare equal.
func absPath(key, p string) (string, error) {
	if p == "" {
		return "", fmt.Errorf("%s must not be empty", key)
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

// Match returns the profile with a root that is dir or contains it, preferring the deepest
// root, or nil.
func (c *Config) Match(dir string) *Profile {
	dir = Canonical(dir)
	var best *Profile
	bestLen := -1
	for i := range c.Profiles {
		p := &c.Profiles[i]
		for _, r := range p.Roots {
			if (dir == r || strings.HasPrefix(dir, strings.TrimSuffix(r, string(filepath.Separator))+string(filepath.Separator))) && len(r) > bestLen {
				best, bestLen = p, len(r)
			}
		}
	}
	return best
}

// Find returns the profile with the given slug, or nil.
func (c *Config) Find(slug string) *Profile {
	for i := range c.Profiles {
		if c.Profiles[i].Slug == slug {
			return &c.Profiles[i]
		}
	}
	return nil
}

// Slugs lists the configured slugs, sorted.
func (c *Config) Slugs() []string {
	out := make([]string, len(c.Profiles))
	for i, p := range c.Profiles {
		out[i] = p.Slug
	}
	sort.Strings(out)
	return out
}
