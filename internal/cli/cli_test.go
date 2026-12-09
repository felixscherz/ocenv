package cli

import (
	"bytes"
	"io"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"testing"
	"time"

	"github.com/felixscherz/ocenv/internal/fakeopencode"
	"github.com/felixscherz/ocenv/internal/server"
	"github.com/felixscherz/ocenv/internal/workspace"
)

func TestMain(m *testing.M) {
	fakeopencode.MaybeServe()
	os.Exit(m.Run())
}

type harness struct {
	app     *App
	ws      *workspace.Workspace
	outside string
	argv    []string
	env     []string
	execs   int
	stdout  bytes.Buffer
}

func newHarness(t *testing.T) *harness {
	t.Helper()
	t.Setenv(fakeopencode.Env, "1")
	base := workspace.Canonical(t.TempDir())
	h := &harness{outside: filepath.Join(base, "elsewhere")}
	h.ws = &workspace.Workspace{
		Slug:  "acme",
		Name:  "ACME",
		Root:  filepath.Join(base, "acme"),
		Data:  filepath.Join(base, "acme", "data"),
		State: filepath.Join(base, "acme", "data", "state"),
	}
	for _, d := range []string{h.outside, filepath.Join(h.ws.Root, "sub")} {
		if err := os.MkdirAll(d, 0o700); err != nil {
			t.Fatal(err)
		}
	}
	mgr := &server.Manager{
		StateDir:     filepath.Join(base, "state"),
		Opencode:     os.Args[0],
		StartTimeout: 10 * time.Second,
		Stderr:       io.Discard,
	}
	t.Cleanup(func() { _, _ = mgr.Stop(h.ws.Slug) })
	h.app = &App{
		Config:   &workspace.Config{Workspaces: []workspace.Workspace{*h.ws}, Path: "/cfg/workspaces.toml"},
		Manager:  mgr,
		Opencode: "/bin/opencode",
		Cwd:      h.outside,
		Stdout:   &h.stdout,
		Stderr:   io.Discard,
		Exec: func(argv, env []string) error {
			h.argv, h.env = argv, env
			h.execs++
			return nil
		},
	}
	return h
}

func (h *harness) run(t *testing.T, cwd string, args ...string) int {
	t.Helper()
	h.app.Cwd = cwd
	h.argv, h.env, h.execs = nil, nil, 0
	h.stdout.Reset()
	return h.app.Run(args)
}

func (h *harness) envVar(key string) string {
	v := ""
	for _, kv := range h.env {
		if k, val, ok := strings.Cut(kv, "="); ok && k == key {
			v = val
		}
	}
	return v
}

func (h *harness) state(t *testing.T) *server.State {
	t.Helper()
	st, err := h.app.Manager.Read(h.ws.Slug)
	if err != nil {
		t.Fatal(err)
	}
	return st
}

func TestOutsideWorkspaceIsPlainOpencode(t *testing.T) {
	h := newHarness(t)
	if code := h.run(t, h.outside, "run", "hi"); code != 0 {
		t.Fatalf("exit %d", code)
	}
	if !slices.Equal(h.argv, []string{"/bin/opencode", "run", "hi"}) {
		t.Errorf("argv = %q", h.argv)
	}
	if h.envVar("OCENV_WORKSPACE") != "" || h.state(t) != nil {
		t.Error("workspace env or server used outside a workspace")
	}
}

func TestInsideWorkspaceConnectsToItsServer(t *testing.T) {
	h := newHarness(t)
	if code := h.run(t, filepath.Join(h.ws.Root, "sub"), "run", "hi", "--", "-x"); code != 0 {
		t.Fatalf("exit %d", code)
	}
	st := h.state(t)
	if st == nil {
		t.Fatal("no server started")
	}
	want := []string{"/bin/opencode", "run", "hi", "--server", st.URL, "--", "-x"}
	if !slices.Equal(h.argv, want) {
		t.Errorf("argv = %q, want %q", h.argv, want)
	}
	for k, v := range map[string]string{
		"XDG_DATA_HOME":     h.ws.Data,
		"XDG_STATE_HOME":    h.ws.State,
		"OPENCODE_PASSWORD": st.Password,
		"OCENV_WORKSPACE":   "acme",
		"OCENV_STATE_DIR":   h.app.Manager.StateDir,
	} {
		if got := h.envVar(k); got != v {
			t.Errorf("%s = %q, want %q", k, got, v)
		}
	}
}

func TestDirectoryArgumentSelectsWorkspace(t *testing.T) {
	h := newHarness(t)
	if code := h.run(t, h.outside, "--session", "abc", h.ws.Root); code != 0 {
		t.Fatalf("exit %d", code)
	}
	if h.envVar("OCENV_WORKSPACE") != "acme" || !slices.Contains(h.argv, "--server") {
		t.Errorf("directory argument did not select the workspace: %q", h.argv)
	}
}

func TestRefusedSubcommandNeverRuns(t *testing.T) {
	h := newHarness(t)
	for _, sub := range []string{"pair", "acp", "serve"} {
		if code := h.run(t, h.ws.Root, sub); code == 0 || h.execs != 0 {
			t.Errorf("%s: exit %d, execs %d; want refusal", sub, code, h.execs)
		}
	}
}

func TestLocalSubcommandGetsWorkspaceEnvWithoutServer(t *testing.T) {
	h := newHarness(t)
	h.run(t, h.ws.Root, "mcp", "list")
	if !slices.Equal(h.argv, []string{"/bin/opencode", "mcp", "list"}) || h.envVar("XDG_DATA_HOME") != h.ws.Data {
		t.Errorf("argv %q, XDG_DATA_HOME %q", h.argv, h.envVar("XDG_DATA_HOME"))
	}
	if h.state(t) != nil {
		t.Error("started a server for a local subcommand")
	}
}

func TestExplicitServerIsLeftAlone(t *testing.T) {
	h := newHarness(t)
	h.run(t, h.ws.Root, "run", "--server", "http://x", "hi")
	if !slices.Equal(h.argv, []string{"/bin/opencode", "run", "--server", "http://x", "hi"}) || h.state(t) != nil {
		t.Errorf("argv %q", h.argv)
	}
}

func TestServiceCommands(t *testing.T) {
	h := newHarness(t)

	if code := h.run(t, h.outside, "service", "start", "acme"); code != 0 || h.state(t) == nil {
		t.Fatalf("start by slug: exit %d", code)
	}
	h.run(t, h.outside, "service", "list")
	if !strings.Contains(h.stdout.String(), "running") {
		t.Errorf("list: %s", h.stdout.String())
	}
	h.run(t, h.ws.Root, "service", "status")
	if !strings.Contains(h.stdout.String(), "acme (ACME): running") {
		t.Errorf("status: %s", h.stdout.String())
	}
	if code := h.run(t, h.ws.Root, "service", "stop"); code != 0 || h.state(t) != nil {
		t.Errorf("stop: exit %d", code)
	}
	if code := h.run(t, h.outside, "service", "stop", "nope"); code == 0 {
		t.Error("unknown slug accepted")
	}

	// Outside workspaces the default service is opencode's.
	h.run(t, h.outside, "service", "status")
	if !slices.Equal(h.argv, []string{"/bin/opencode", "service", "status"}) {
		t.Errorf("passthrough argv = %q", h.argv)
	}
	// Inside one, opencode's own service settings are refused.
	if code := h.run(t, h.ws.Root, "service", "set", "env", "A", "b"); code == 0 || h.execs != 0 {
		t.Error("service set ran inside a workspace")
	}
}

func TestParseArgs(t *testing.T) {
	cases := []struct {
		args     []string
		sub, dir string
	}{
		{nil, "", ""},
		{[]string{"run", "x"}, "run", ""},
		{[]string{"--log-level", "debug", "session", "list"}, "session", ""},
		{[]string{"-s", "run", "/tmp"}, "", "/tmp"},
		{[]string{"--continue", "proj"}, "", "proj"},
		{[]string{"--", "run"}, "", "run"},
	}
	for _, c := range cases {
		sub, dir := parseArgs(c.args)
		if sub != c.sub || dir != c.dir {
			t.Errorf("parseArgs(%q) = %q, %q; want %q, %q", c.args, sub, dir, c.sub, c.dir)
		}
	}
}

func TestOpencodeSubcommandRunsWithWorkspaceEnvOnly(t *testing.T) {
	h := newHarness(t)
	if code := h.run(t, h.ws.Root, "opencode", "debug", "paths"); code != 0 {
		t.Fatalf("exit %d", code)
	}
	if !slices.Equal(h.argv, []string{"/bin/opencode", "debug", "paths"}) {
		t.Errorf("argv = %q", h.argv)
	}
	if h.envVar("XDG_DATA_HOME") != h.ws.Data || h.envVar("XDG_STATE_HOME") != h.ws.State {
		t.Errorf("workspace env missing: %q", h.env)
	}
	if h.state(t) != nil {
		t.Error("started a server")
	}

	// Outside a workspace it is plain opencode.
	h.run(t, h.outside, "opencode", "debug", "paths")
	if h.envVar("OCENV_WORKSPACE") != "" {
		t.Error("workspace env outside a workspace")
	}
}

func TestOpencodeSubcommandRefusesDefaultServer(t *testing.T) {
	h := newHarness(t)
	for _, args := range [][]string{{"opencode"}, {"opencode", "run", "hi"}, {"opencode", "pair"}} {
		if code := h.run(t, h.ws.Root, args...); code == 0 || h.execs != 0 {
			t.Errorf("%q: exit %d, execs %d; want refusal", args, code, h.execs)
		}
	}
	if code := h.run(t, h.ws.Root, "opencode", "run", "--standalone", "hi"); code != 0 || h.execs != 1 {
		t.Errorf("--standalone refused: exit %d", code)
	}
}

func TestOpencodeSubcommandPassesPasswordOfRunningServer(t *testing.T) {
	h := newHarness(t)
	h.run(t, h.ws.Root, "service", "start")
	st := h.state(t)
	h.run(t, h.ws.Root, "opencode", "session", "list", "--server", st.URL)
	if h.envVar("OPENCODE_PASSWORD") != st.Password {
		t.Error("password of the running workspace server not passed")
	}
}
