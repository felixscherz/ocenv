package profile

import (
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func writeConfig(t *testing.T, body string) string {
	t.Helper()
	p := filepath.Join(t.TempDir(), "profiles.toml")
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
	if len(cfg.Profiles) != 0 || cfg.DefaultProfile != "" || cfg.Match("/") != nil {
		t.Fatalf("want empty config, got %+v", cfg)
	}
}

func TestLoadExpandsAndDefaults(t *testing.T) {
	home, _ := os.UserHomeDir()
	t.Setenv("OCENV_TEST_DIR", "/srv/x")
	cfg, err := Load(writeConfig(t, `
default_profile = "acme"

[[profile]]
slug = "acme"
data = "$OCENV_TEST_DIR/data"
roots = ["~/acme-does-not-exist"]
env = { TOKEN_FILE = "~/token", PLAIN = "$OCENV_TEST_DIR" }
`))
	if err != nil {
		t.Fatal(err)
	}
	p := cfg.Profiles[0]
	if p.Data != "/srv/x/data" || p.State != "/srv/x/data/state" || p.Name != "acme" {
		t.Errorf("got %+v", p)
	}
	if len(p.Roots) != 1 || p.Roots[0] != filepath.Join(home, "acme-does-not-exist") {
		t.Errorf("roots = %q", p.Roots)
	}
	if p.Env["TOKEN_FILE"] != filepath.Join(home, "token") || p.Env["PLAIN"] != "/srv/x" {
		t.Errorf("env = %v", p.Env)
	}
	if cfg.DefaultProfile != "acme" {
		t.Errorf("default = %q", cfg.DefaultProfile)
	}
}

func TestLoadRejects(t *testing.T) {
	for name, tc := range map[string]struct{ body, want string }{
		"unknown key":       {"[[profile]]\nslug = \"a\"\ndata = \"/d\"\nport = 1\n", "unknown keys: profile.port"},
		"old workspace":     {"[[workspace]]\nslug = \"a\"\n", "unknown keys"},
		"bad slug":          {"[[profile]]\nslug = \"A b\"\ndata = \"/d\"\n", "slug must match"},
		"missing data":      {"[[profile]]\nslug = \"a\"\n", "data must not be empty"},
		"relative data":     {"[[profile]]\nslug = \"a\"\ndata = \"rel\"\n", "data must be an absolute path"},
		"relative root":     {"[[profile]]\nslug = \"a\"\ndata = \"/d\"\nroots = [\"rel\"]\n", "roots must be an absolute path"},
		"duplicate slug":    {"[[profile]]\nslug = \"a\"\ndata = \"/d\"\n[[profile]]\nslug = \"a\"\ndata = \"/e\"\n", "duplicate profile slug"},
		"shared root":       {"[[profile]]\nslug = \"a\"\ndata = \"/d\"\nroots = [\"/w/x\"]\n[[profile]]\nslug = \"b\"\ndata = \"/e\"\nroots = [\"/w/x/\"]\n", `listed by both "a" and "b"`},
		"root twice in one": {"[[profile]]\nslug = \"a\"\ndata = \"/d\"\nroots = [\"/w/x\", \"/w/x\"]\n", "listed by both"},
		"unknown default":   {"default_profile = \"nope\"\n[[profile]]\nslug = \"a\"\ndata = \"/d\"\n", `default_profile "nope" is not a profile`},
		"syntax":            {"[[profile]\n", "profiles.toml"},
	} {
		t.Run(name, func(t *testing.T) {
			_, err := Load(writeConfig(t, tc.body))
			if err == nil || !strings.Contains(err.Error(), tc.want) {
				t.Fatalf("err = %v, want %q", err, tc.want)
			}
		})
	}
}

func TestMatchPrefersDeepestRoot(t *testing.T) {
	base := Canonical(t.TempDir())
	outer, inner := filepath.Join(base, "w"), filepath.Join(base, "w", "inner")
	if err := os.MkdirAll(filepath.Join(inner, "sub"), 0o700); err != nil {
		t.Fatal(err)
	}
	link := filepath.Join(base, "link")
	if err := os.Symlink(inner, link); err != nil {
		t.Fatal(err)
	}
	cfg := &Config{Profiles: []Profile{
		{Slug: "outer", Roots: []string{"/elsewhere", outer}},
		{Slug: "inner", Roots: []string{inner}},
	}}
	for dir, want := range map[string]string{
		outer:                             "outer",
		filepath.Join(outer, "x"):         "outer",
		inner:                             "inner",
		filepath.Join(inner, "sub"):       "inner",
		filepath.Join(link, "sub"):        "inner",
		base:                              "",
		filepath.Join(base, "w-sibling"):  "",
		filepath.Join(base, "winner-not"): "",
	} {
		got := ""
		if p := cfg.Match(dir); p != nil {
			got = p.Slug
		}
		if got != want {
			t.Errorf("Match(%s) = %q, want %q", dir, got, want)
		}
	}
}
