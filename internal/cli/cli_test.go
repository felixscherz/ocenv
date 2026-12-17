package cli

import (
	"bytes"
	"errors"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"testing"

	"github.com/felixscherz/ocenv/internal/profile"
)

type harness struct {
	app    *App
	base   string
	argv   []string
	env    []string
	execs  int
	stderr bytes.Buffer
}

// newHarness configures profiles "home" (the default), "acme" (root <base>/acme) and
// "inner" (root <base>/acme/inner).
func newHarness(t *testing.T) *harness {
	t.Helper()
	base := profile.Canonical(t.TempDir())
	h := &harness{base: base}
	for _, d := range []string{"elsewhere", "acme/sub", "acme/inner"} {
		if err := os.MkdirAll(filepath.Join(base, d), 0o700); err != nil {
			t.Fatal(err)
		}
	}
	h.app = &App{
		Config: &profile.Config{
			Path:           "/cfg/profiles.toml",
			DefaultProfile: "home",
			Profiles: []profile.Profile{
				{Slug: "home", Data: "/data/home", State: "/data/home/state"},
				{Slug: "acme", Data: "/data/acme", State: "/state/acme", Roots: []string{filepath.Join(base, "acme")},
					Env: map[string]string{"HTTPS_PROXY": "http://proxy", "OPENCODE_DB": "custom.db"}},
				{Slug: "inner", Data: "/data/inner", State: "/data/inner/state", Roots: []string{filepath.Join(base, "acme", "inner")}},
			},
		},
		FindOpencode: func() (string, error) { return "/bin/opencode", nil },
		Stderr:       &h.stderr,
		Exec: func(argv, env []string) error {
			h.argv, h.env = argv, env
			h.execs++
			return nil
		},
	}
	return h
}

// run invokes ocenv from base/cwd with the given environment.
func (h *harness) run(t *testing.T, cwd string, environ []string, args ...string) int {
	t.Helper()
	h.app.Cwd = filepath.Join(h.base, cwd)
	h.app.Environ = append([]string{"PATH=/bin", "XDG_DATA_HOME=/caller/data", "OPENCODE_AUTH_CONTENT={}"}, environ...)
	h.argv, h.env, h.execs = nil, nil, 0
	h.stderr.Reset()
	return h.app.Run(args)
}

func (h *harness) envVar(key string) string { return getenv(h.env, key) }

func (h *harness) wantProfile(t *testing.T, slug, data string) {
	t.Helper()
	if got := h.envVar("OCENV_PROFILE"); got != slug {
		t.Errorf("OCENV_PROFILE = %q, want %q", got, slug)
	}
	if got := h.envVar("XDG_DATA_HOME"); got != data {
		t.Errorf("XDG_DATA_HOME = %q, want %q", got, data)
	}
}

func (h *harness) wantArgv(t *testing.T, want ...string) {
	t.Helper()
	if !slices.Equal(h.argv, append([]string{"/bin/opencode"}, want...)) {
		t.Errorf("argv = %q, want opencode %q", h.argv, want)
	}
}

func TestResolutionOrder(t *testing.T) {
	for name, tc := range map[string]struct {
		cwd     string
		environ []string
		args    []string
		slug    string
		data    string
	}{
		"default outside every root": {cwd: "elsewhere", slug: "home", data: "/data/home"},
		"root":                       {cwd: "acme/sub", slug: "acme", data: "/data/acme"},
		"deepest root wins":          {cwd: "acme/inner", slug: "inner", data: "/data/inner"},
		"explicit beats root":        {cwd: "acme/sub", environ: []string{"OCENV_PROFILE=home"}, slug: "home", data: "/data/home"},
		"empty OCENV_PROFILE unset":  {cwd: "acme/sub", environ: []string{"OCENV_PROFILE="}, slug: "acme", data: "/data/acme"},
		"directory argument":         {cwd: "elsewhere", args: []string{"../acme/inner"}, slug: "inner", data: "/data/inner"},
		"missing directory argument": {cwd: "acme", args: []string{"no-such-dir"}, slug: "acme", data: "/data/acme"},
	} {
		t.Run(name, func(t *testing.T) {
			h := newHarness(t)
			if code := h.run(t, tc.cwd, tc.environ, tc.args...); code != 0 {
				t.Fatalf("exit %d: %s", code, h.stderr.String())
			}
			h.wantProfile(t, tc.slug, tc.data)
		})
	}
}

func TestProfileEnvironment(t *testing.T) {
	h := newHarness(t)
	if code := h.run(t, "acme", nil, "run", "hi"); code != 0 {
		t.Fatalf("exit %d", code)
	}
	for key, want := range map[string]string{
		"XDG_DATA_HOME":  "/data/acme",
		"XDG_STATE_HOME": "/state/acme",
		"OCENV_PROFILE":  "acme",
		"HTTPS_PROXY":    "http://proxy",
		"OPENCODE_DB":    "custom.db", // the profile's env goes on top
		"PATH":           "/bin",
	} {
		if got := h.envVar(key); got != want {
			t.Errorf("%s = %q, want %q", key, got, want)
		}
	}
	if !slices.Contains(h.env, "OPENCODE_AUTH_CONTENT=") || slices.Contains(h.env, "OPENCODE_AUTH_CONTENT={}") {
		t.Errorf("OPENCODE_AUTH_CONTENT not set to empty: %q", h.env)
	}

	h.run(t, "elsewhere", nil)
	if got := h.envVar("OPENCODE_DB"); got != "opencode.db" {
		t.Errorf("OPENCODE_DB = %q", got)
	}
}

func TestStandaloneFlag(t *testing.T) {
	for name, tc := range map[string]struct{ args, want []string }{
		"tui":              {nil, []string{"--standalone"}},
		"tui with dir":     {[]string{"-c", "."}, []string{"-c", ".", "--standalone"}},
		"run":              {[]string{"run", "hi"}, []string{"run", "hi", "--standalone"}},
		"before --":        {[]string{"run", "hi", "--", "-x"}, []string{"run", "hi", "--standalone", "--", "-x"}},
		"acp":              {[]string{"acp"}, []string{"acp", "--standalone"}},
		"pair":             {[]string{"pair"}, []string{"pair", "--standalone"}},
		"session":          {[]string{"session", "list"}, []string{"session", "list", "--standalone"}},
		"explicit server":  {[]string{"run", "--server", "http://x"}, []string{"run", "--server", "http://x"}},
		"server= form":     {[]string{"run", "--server=http://x"}, []string{"run", "--server=http://x"}},
		"standalone given": {[]string{"--standalone"}, []string{"--standalone"}},
		"help":             {[]string{"run", "--help"}, []string{"run", "--help"}},
		"version":          {[]string{"-v"}, []string{"-v"}},
		"mcp":              {[]string{"mcp", "list"}, []string{"mcp", "list"}},
		"debug":            {[]string{"debug", "paths"}, []string{"debug", "paths"}},
		"serve":            {[]string{"serve"}, []string{"serve"}},
		"upgrade":          {[]string{"upgrade"}, []string{"upgrade"}},
	} {
		t.Run(name, func(t *testing.T) {
			h := newHarness(t)
			if code := h.run(t, "elsewhere", nil, tc.args...); code != 0 {
				t.Fatalf("exit %d", code)
			}
			h.wantArgv(t, tc.want...)
			h.wantProfile(t, "home", "/data/home")
		})
	}
}

func TestServiceIsPassedThrough(t *testing.T) {
	h := newHarness(t)
	if code := h.run(t, "acme", []string{"OCENV_PROFILE=acme"}, "service", "status"); code != 0 {
		t.Fatalf("exit %d", code)
	}
	h.wantArgv(t, "service", "status")
	if !slices.Equal(h.env, h.app.Environ) {
		t.Errorf("env changed: %q", h.env)
	}
}

func TestNoProfileIsPlainOpencode(t *testing.T) {
	h := newHarness(t)
	h.app.Config.DefaultProfile = ""
	if code := h.run(t, "elsewhere", nil, "run", "hi"); code != 0 {
		t.Fatalf("exit %d", code)
	}
	h.wantArgv(t, "run", "hi")
	if !slices.Equal(h.env, h.app.Environ) {
		t.Errorf("env changed: %q", h.env)
	}
}

func TestUnknownProfileRefuses(t *testing.T) {
	h := newHarness(t)
	if code := h.run(t, "acme", []string{"OCENV_PROFILE=acm"}, "run", "hi"); code != 1 {
		t.Fatalf("exit %d, want 1", code)
	}
	if h.execs != 0 {
		t.Error("opencode ran")
	}
	if msg := h.stderr.String(); !strings.Contains(msg, "OCENV_PROFILE=acm") || !strings.Contains(msg, "have: acme, home, inner") {
		t.Errorf("stderr = %q", msg)
	}
}

func TestMissingOpencodeFails(t *testing.T) {
	h := newHarness(t)
	h.app.FindOpencode = func() (string, error) { return "", errors.New("no opencode") }
	if code := h.run(t, "elsewhere", nil); code != 1 || !strings.Contains(h.stderr.String(), "no opencode") {
		t.Fatalf("exit %d, stderr %q", code, h.stderr.String())
	}
}
