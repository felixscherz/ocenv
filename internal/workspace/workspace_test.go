package workspace

import (
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func writeConfig(t *testing.T, body string) string {
	t.Helper()
	p := filepath.Join(t.TempDir(), "workspaces.toml")
	if err := os.WriteFile(p, []byte(body), 0o600); err != nil {
		t.Fatal(err)
	}
	return p
}

func TestLoadMissingFileIsEmpty(t *testing.T) {
	cfg, err := Load(filepath.Join(t.TempDir(), "nope.toml"))
	if err != nil {
		t.Fatal(err)
	}
	if len(cfg.Workspaces) != 0 || cfg.Match("/") != nil {
		t.Fatalf("want no workspaces, got %+v", cfg.Workspaces)
	}
}

func TestLoadExpandsAndDefaults(t *testing.T) {
	home, _ := os.UserHomeDir()
	t.Setenv("OCENV_TEST_DIR", "/srv/x")
	cfg, err := Load(writeConfig(t, `
[[workspace]]
slug = "acme"
root = "~/acme-does-not-exist"
data = "$OCENV_TEST_DIR/data"
`))
	if err != nil {
		t.Fatal(err)
	}
	ws := cfg.Workspaces[0]
	if ws.Root != filepath.Join(home, "acme-does-not-exist") {
		t.Errorf("root = %q", ws.Root)
	}
	if ws.Data != "/srv/x/data" || ws.State != "/srv/x/data/state" || ws.Name != "acme" {
		t.Errorf("got %+v", ws)
	}
}

func TestLoadRejects(t *testing.T) {
	cases := map[string]string{
		"unknown keys":      "[[workspace]]\nslug = \"a\"\nroot = \"/a\"\ndata = \"/d\"\nroots = \"/b\"\n",
		"is required":       "[[workspace]]\nslug = \"a\"\nroot = \"/a\"\n",
		"absolute path":     "[[workspace]]\nslug = \"a\"\nroot = \"rel\"\ndata = \"/d\"\n",
		"slug must match":   "[[workspace]]\nslug = \"A b\"\nroot = \"/a\"\ndata = \"/d\"\n",
		"duplicate":         "[[workspace]]\nslug = \"a\"\nroot = \"/a\"\ndata = \"/d\"\n[[workspace]]\nslug = \"a\"\nroot = \"/b\"\ndata = \"/e\"\n",
		"port 70000 out of": "[[workspace]]\nslug = \"a\"\nroot = \"/a\"\ndata = \"/d\"\nport = 70000\n",
	}
	for want, body := range cases {
		_, err := Load(writeConfig(t, body))
		if err == nil || !strings.Contains(err.Error(), want) {
			t.Errorf("%s: got %v", want, err)
		}
	}
}

func TestMatchPrefersDeepestRootAndRespectsPathBoundaries(t *testing.T) {
	cfg := &Config{Workspaces: []Workspace{
		{Slug: "outer", Root: "/w/a"},
		{Slug: "inner", Root: "/w/a/b"},
		{Slug: "other", Root: "/w/ab"},
	}}
	cases := map[string]string{
		"/w/a":       "outer",
		"/w/a/x":     "outer",
		"/w/a/b":     "inner",
		"/w/a/b/c/d": "inner",
		"/w/ab/c":    "other",
		"/w/abc":     "",
		"/w":         "",
	}
	for dir, want := range cases {
		got := ""
		if ws := cfg.Match(dir); ws != nil {
			got = ws.Slug
		}
		if got != want {
			t.Errorf("Match(%q) = %q, want %q", dir, got, want)
		}
	}
}

func TestMatchResolvesSymlinks(t *testing.T) {
	real := t.TempDir()
	link := filepath.Join(t.TempDir(), "link")
	if err := os.Symlink(real, link); err != nil {
		t.Fatal(err)
	}
	cfg := &Config{Workspaces: []Workspace{{Slug: "s", Root: Canonical(real)}}}
	if cfg.Match(link) == nil {
		t.Fatal("symlinked dir did not match its target's workspace")
	}
}
