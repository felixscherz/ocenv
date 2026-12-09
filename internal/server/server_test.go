package server

import (
	"encoding/json"
	"io"
	"net/http"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"syscall"
	"testing"
	"time"

	"github.com/felixscherz/ocenv/internal/fakeopencode"
	"github.com/felixscherz/ocenv/internal/workspace"
)

func TestMain(m *testing.M) {
	fakeopencode.MaybeServe()
	os.Exit(m.Run())
}

func setup(t *testing.T) (*Manager, *workspace.Workspace) {
	t.Helper()
	t.Setenv(fakeopencode.Env, "1")
	base := workspace.Canonical(t.TempDir())
	ws := &workspace.Workspace{
		Slug:  "t",
		Name:  "Test",
		Root:  filepath.Join(base, "root"),
		Data:  filepath.Join(base, "data"),
		State: filepath.Join(base, "data", "state"),
		Env:   map[string]string{"WS_VAR": "from-config"},
	}
	if err := os.MkdirAll(ws.Root, 0o700); err != nil {
		t.Fatal(err)
	}
	m := &Manager{
		StateDir:     filepath.Join(base, "ocenv"),
		Opencode:     os.Args[0],
		StartTimeout: 10 * time.Second,
		Stderr:       io.Discard,
	}
	t.Cleanup(func() { _, _ = m.Stop(ws.Slug) })
	return m, ws
}

type info struct {
	PID int               `json:"pid"`
	Env map[string]string `json:"env"`
	Cwd string            `json:"cwd"`
}

func getInfo(t *testing.T, st *State) info {
	t.Helper()
	req, _ := http.NewRequest(http.MethodGet, st.URL+"/api/info", nil)
	req.SetBasicAuth("opencode", st.Password)
	resp, err := http.DefaultClient.Do(req)
	if err != nil {
		t.Fatal(err)
	}
	defer resp.Body.Close()
	var i info
	if err := json.NewDecoder(resp.Body).Decode(&i); err != nil {
		t.Fatal(err)
	}
	return i
}

func TestEnsureStartsIsolatedServerAndReusesIt(t *testing.T) {
	m, ws := setup(t)
	ws.PassEnv = []string{"PASSED"}
	t.Setenv("PASSED", "from-ocenv-env")

	st, err := m.Ensure(ws)
	if err != nil {
		t.Fatal(err)
	}
	fi, err := os.Stat(m.statePath(ws.Slug))
	if err != nil {
		t.Fatal(err)
	}
	if fi.Mode().Perm() != 0o600 {
		t.Errorf("state file mode = %v, want 0600", fi.Mode().Perm())
	}
	i := getInfo(t, st)
	if i.PID != st.PID || i.Cwd != ws.Root {
		t.Errorf("pid/cwd = %d/%q, want %d/%q", i.PID, i.Cwd, st.PID, ws.Root)
	}
	want := map[string]string{"XDG_DATA_HOME": ws.Data, "XDG_STATE_HOME": ws.State, "WS_VAR": "from-config", "PASSED": "from-ocenv-env"}
	for k, v := range want {
		if i.Env[k] != v {
			t.Errorf("server %s = %q, want %q", k, i.Env[k], v)
		}
	}

	again, err := m.Ensure(ws)
	if err != nil {
		t.Fatal(err)
	}
	if again.PID != st.PID {
		t.Errorf("second Ensure started pid %d, want reuse of %d", again.PID, st.PID)
	}
}

func TestEnsureReplacesDeadServer(t *testing.T) {
	m, ws := setup(t)
	st, err := m.Ensure(ws)
	if err != nil {
		t.Fatal(err)
	}
	_ = syscall.Kill(st.PID, syscall.SIGKILL)
	waitGone(t, st.PID)
	if status, _, _ := m.Check(ws.Slug); status != Stale {
		t.Fatalf("status = %v, want stale", status)
	}
	next, err := m.Ensure(ws)
	if err != nil {
		t.Fatal(err)
	}
	if next.PID == st.PID || !Healthy(next) {
		t.Fatalf("want a new healthy server, got %+v", next)
	}
}

func TestStaleStateNeverKillsForeignProcess(t *testing.T) {
	m, ws := setup(t)
	// A state file whose PID is now some other process (here: the test itself).
	if err := os.MkdirAll(m.StateDir, 0o700); err != nil {
		t.Fatal(err)
	}
	if err := m.write(&State{Slug: ws.Slug, URL: "http://127.0.0.1:1", PID: os.Getpid(), Password: "x"}); err != nil {
		t.Fatal(err)
	}
	st, err := m.Ensure(ws) // would kill the test run if it signalled the stale PID
	if err != nil {
		t.Fatal(err)
	}
	if st.PID == os.Getpid() {
		t.Fatal("reused the foreign PID")
	}
}

func TestConcurrentEnsureStartsOneServer(t *testing.T) {
	m, ws := setup(t)
	var wg sync.WaitGroup
	pids := make([]int, 5)
	for i := range pids {
		wg.Add(1)
		go func() {
			defer wg.Done()
			st, err := m.Ensure(ws)
			if err != nil {
				t.Error(err)
				return
			}
			pids[i] = st.PID
		}()
	}
	wg.Wait()
	for _, p := range pids[1:] {
		if p != pids[0] {
			t.Fatalf("got several servers: %v", pids)
		}
	}
}

func TestStop(t *testing.T) {
	m, ws := setup(t)
	st, err := m.Ensure(ws)
	if err != nil {
		t.Fatal(err)
	}
	stopped, err := m.Stop(ws.Slug)
	if err != nil || !stopped {
		t.Fatalf("Stop = %v, %v", stopped, err)
	}
	waitGone(t, st.PID)
	if _, err := os.Stat(m.statePath(ws.Slug)); !os.IsNotExist(err) {
		t.Errorf("state file still there: %v", err)
	}
	if stopped, err := m.Stop(ws.Slug); err != nil || stopped {
		t.Errorf("second Stop = %v, %v; want false, nil", stopped, err)
	}
}

func TestStartupFailureReportsLog(t *testing.T) {
	m, ws := setup(t)
	t.Setenv("FAKE_OPENCODE_FAIL", "1")
	_, err := m.Ensure(ws)
	if err == nil || !strings.Contains(err.Error(), m.LogPath(ws.Slug)) {
		t.Fatalf("want error naming the log, got %v", err)
	}
	log, _ := os.ReadFile(m.LogPath(ws.Slug))
	if !strings.Contains(string(log), "failing on purpose") {
		t.Errorf("log lacks server output: %q", log)
	}
	if st, _ := m.Read(ws.Slug); st != nil {
		t.Errorf("state file written for a failed start: %+v", st)
	}
}

func waitGone(t *testing.T, pid int) {
	t.Helper()
	for range 100 {
		if !alive(pid) {
			return
		}
		time.Sleep(50 * time.Millisecond)
	}
	t.Fatalf("pid %d still alive", pid)
}
