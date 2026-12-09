// Package server starts, finds, checks and stops one opencode server per workspace.
//
// Each running server is described by <state dir>/server-<slug>.json, written with mode 0600
// because it holds the server password. A lock file next to it keeps two ocenv processes from
// starting two servers for the same workspace.
package server

import (
	"bufio"
	"bytes"
	"context"
	"crypto/rand"
	"encoding/base64"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"io/fs"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"strconv"
	"strings"
	"syscall"
	"time"

	"github.com/felixscherz/ocenv/internal/workspace"
)

// State is what a client needs to join a running server.
type State struct {
	Slug      string    `json:"slug"`
	URL       string    `json:"url"`
	PID       int       `json:"pid"`
	Password  string    `json:"password"`
	Root      string    `json:"root"`
	Log       string    `json:"log"`
	StartedAt time.Time `json:"started_at"`
}

// Manager handles the servers of all workspaces.
type Manager struct {
	// StateDir holds the state, lock and log files.
	StateDir string
	// Opencode is the opencode binary.
	Opencode string
	// StartTimeout bounds how long Ensure waits for a new server to answer.
	StartTimeout time.Duration
	// Stderr receives progress messages.
	Stderr io.Writer
}

// Status of a workspace server.
type Status int

const (
	Stopped Status = iota // no state file
	Running               // state file and the server answers with its PID
	Stale                 // state file but no answering server
)

func (s Status) String() string {
	return [...]string{"stopped", "running", "stale"}[s]
}

func (m *Manager) statePath(slug string) string {
	return filepath.Join(m.StateDir, "server-"+slug+".json")
}

func (m *Manager) lockPath(slug string) string {
	return filepath.Join(m.StateDir, "server-"+slug+".lock")
}

// LogPath is where the server's output goes.
func (m *Manager) LogPath(slug string) string {
	return filepath.Join(m.StateDir, "server-"+slug+".log")
}

// lock takes an exclusive lock for slug, blocking until it is free.
func (m *Manager) lock(slug string) (func(), error) {
	if err := os.MkdirAll(m.StateDir, 0o700); err != nil {
		return nil, err
	}
	f, err := os.OpenFile(m.lockPath(slug), os.O_CREATE|os.O_RDWR, 0o600)
	if err != nil {
		return nil, err
	}
	if err := syscall.Flock(int(f.Fd()), syscall.LOCK_EX); err != nil {
		f.Close()
		return nil, fmt.Errorf("lock %s: %w", f.Name(), err)
	}
	return func() { f.Close() }, nil
}

// Read returns the state file for slug, or nil if there is none.
func (m *Manager) Read(slug string) (*State, error) {
	b, err := os.ReadFile(m.statePath(slug))
	if errors.Is(err, fs.ErrNotExist) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	var st State
	if err := json.Unmarshal(b, &st); err != nil {
		return nil, fmt.Errorf("%s: %w", m.statePath(slug), err)
	}
	return &st, nil
}

func (m *Manager) write(st *State) error {
	b, err := json.MarshalIndent(st, "", "  ")
	if err != nil {
		return err
	}
	tmp, err := os.CreateTemp(m.StateDir, ".server-"+st.Slug+"-*.json")
	if err != nil {
		return err
	}
	defer os.Remove(tmp.Name())
	if _, err := tmp.Write(append(b, '\n')); err != nil {
		tmp.Close()
		return err
	}
	if err := tmp.Close(); err != nil {
		return err
	}
	return os.Rename(tmp.Name(), m.statePath(st.Slug))
}

// Healthy reports whether the server in st answers an authenticated request with its own PID.
// Matching the PID rules out a different server that took over the port.
func Healthy(st *State) bool {
	ctx, cancel := context.WithTimeout(context.Background(), 2*time.Second)
	defer cancel()
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, st.URL+"/api/info", nil)
	if err != nil {
		return false
	}
	req.SetBasicAuth("opencode", st.Password)
	resp, err := http.DefaultClient.Do(req)
	if err != nil {
		return false
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		return false
	}
	var info struct {
		PID int `json:"pid"`
	}
	if err := json.NewDecoder(resp.Body).Decode(&info); err != nil {
		return false
	}
	return info.PID == st.PID
}

// Check returns the status and state of the workspace server without changing anything.
func (m *Manager) Check(slug string) (Status, *State, error) {
	st, err := m.Read(slug)
	if err != nil || st == nil {
		return Stopped, nil, err
	}
	if Healthy(st) {
		return Running, st, nil
	}
	return Stale, st, nil
}

// Ensure returns a running server for ws, starting one if needed.
func (m *Manager) Ensure(ws *workspace.Workspace) (*State, error) {
	unlock, err := m.lock(ws.Slug)
	if err != nil {
		return nil, err
	}
	defer unlock()

	st, err := m.Read(ws.Slug)
	if err != nil {
		return nil, err
	}
	if st != nil {
		if Healthy(st) {
			return st, nil
		}
		fmt.Fprintf(m.Stderr, "ocenv: server for %s at %s does not answer, starting a new one\n", ws.Slug, st.URL)
		if err := m.terminate(st); err != nil {
			return nil, err
		}
		if err := os.Remove(m.statePath(ws.Slug)); err != nil && !errors.Is(err, fs.ErrNotExist) {
			return nil, err
		}
	}
	return m.start(ws)
}

// Stop stops the workspace server and removes its state file. It reports whether there was one.
func (m *Manager) Stop(slug string) (bool, error) {
	unlock, err := m.lock(slug)
	if err != nil {
		return false, err
	}
	defer unlock()
	st, err := m.Read(slug)
	if err != nil || st == nil {
		return false, err
	}
	if err := m.terminate(st); err != nil {
		return false, err
	}
	if err := os.Remove(m.statePath(slug)); err != nil && !errors.Is(err, fs.ErrNotExist) {
		return false, err
	}
	return true, nil
}

var listening = regexp.MustCompile(`server listening on (http://\S+)`)

func (m *Manager) start(ws *workspace.Workspace) (*State, error) {
	for _, dir := range []string{ws.Data, ws.State} {
		if err := os.MkdirAll(dir, 0o700); err != nil {
			return nil, err
		}
	}
	password, err := newPassword()
	if err != nil {
		return nil, err
	}
	env, err := m.serverEnv(ws, password)
	if err != nil {
		return nil, err
	}

	logPath := m.LogPath(ws.Slug)
	logFile, err := os.OpenFile(logPath, os.O_CREATE|os.O_WRONLY|os.O_APPEND, 0o600)
	if err != nil {
		return nil, err
	}
	defer logFile.Close()
	offset, err := logFile.Seek(0, io.SeekEnd)
	if err != nil {
		return nil, err
	}
	fmt.Fprintf(logFile, "--- ocenv: starting server for %s at %s\n", ws.Slug, time.Now().Format(time.RFC3339))

	cmd := exec.Command(m.Opencode, "serve", "--hostname", "127.0.0.1", "--port", strconv.Itoa(ws.Port))
	cmd.Dir = ws.Root
	cmd.Env = env
	cmd.Stdout = logFile
	cmd.Stderr = logFile
	// Its own session: the server outlives the terminal and is stopped as a process group.
	cmd.SysProcAttr = &syscall.SysProcAttr{Setsid: true}
	if err := cmd.Start(); err != nil {
		return nil, fmt.Errorf("start %s serve: %w", m.Opencode, err)
	}
	exited := make(chan error, 1)
	go func() { exited <- cmd.Wait() }()

	fmt.Fprintf(m.Stderr, "ocenv: starting opencode server for %s (log: %s)\n", ws.Slug, logPath)
	st := &State{
		Slug:      ws.Slug,
		PID:       cmd.Process.Pid,
		Password:  password,
		Root:      ws.Root,
		Log:       logPath,
		StartedAt: time.Now().UTC().Truncate(time.Second),
	}
	deadline := time.After(m.StartTimeout)
	tick := time.NewTicker(100 * time.Millisecond)
	defer tick.Stop()
	for {
		select {
		case err := <-exited:
			return nil, fmt.Errorf("opencode server for %s exited during startup (%v); see %s", ws.Slug, err, logPath)
		case <-deadline:
			_ = killGroup(st.PID, syscall.SIGKILL)
			return nil, fmt.Errorf("opencode server for %s did not come up within %s; see %s", ws.Slug, m.StartTimeout, logPath)
		case <-tick.C:
		}
		if st.URL == "" {
			st.URL = findURL(logPath, offset)
			if st.URL == "" {
				continue
			}
		}
		if Healthy(st) {
			if err := m.write(st); err != nil {
				_ = killGroup(st.PID, syscall.SIGKILL)
				return nil, err
			}
			return st, nil
		}
	}
}

func findURL(logPath string, offset int64) string {
	f, err := os.Open(logPath)
	if err != nil {
		return ""
	}
	defer f.Close()
	if _, err := f.Seek(offset, io.SeekStart); err != nil {
		return ""
	}
	sc := bufio.NewScanner(f)
	for sc.Scan() {
		if m := listening.FindStringSubmatch(sc.Text()); m != nil {
			return strings.TrimRight(m[1], "/")
		}
	}
	return ""
}

// serverEnv is ocenv's environment plus the workspace isolation, the password and the
// workspace's own variables.
func (m *Manager) serverEnv(ws *workspace.Workspace, password string) ([]string, error) {
	env := WorkspaceEnv(os.Environ(), ws, password, m.StateDir)
	for _, name := range ws.PassEnv {
		v := os.Getenv(name)
		if v == "" {
			out, err := exec.Command(m.Opencode, "service", "get", "env", name).Output()
			if err != nil {
				return nil, fmt.Errorf("pass_env %s: opencode service get env: %w", name, err)
			}
			v = strings.TrimSpace(string(out))
		}
		if v == "" {
			fmt.Fprintf(m.Stderr, "ocenv: pass_env %s is not set in the environment or the background service\n", name)
			continue
		}
		env = SetEnv(env, name, v)
	}
	for k, v := range ws.Env {
		env = SetEnv(env, k, workspace.Expand(v))
	}
	return env, nil
}

// WorkspaceEnv points opencode's data and state at the workspace and sets the server password.
// An empty password is left unset. It is shared by the server and its clients, so client-side files such as prompt history stay
// in the workspace too. OCENV_STATE_DIR keeps ocenv invoked from inside the workspace (say, from an
// agent's shell) finding the same servers even though XDG_STATE_HOME has changed.
func WorkspaceEnv(env []string, ws *workspace.Workspace, password, ocStateDir string) []string {
	env = SetEnv(env, "XDG_DATA_HOME", ws.Data)
	env = SetEnv(env, "XDG_STATE_HOME", ws.State)
	if password != "" {
		env = SetEnv(env, "OPENCODE_PASSWORD", password)
	}
	env = SetEnv(env, "OCENV_WORKSPACE", ws.Slug)
	env = SetEnv(env, "OCENV_STATE_DIR", ocStateDir)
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

// terminate stops the process in st if it is still an opencode server; a PID that now
// belongs to something else is left alone.
func (m *Manager) terminate(st *State) error {
	if st.PID <= 0 || !isOpencodeServer(st.PID) {
		return nil
	}
	_ = killGroup(st.PID, syscall.SIGTERM)
	for range 100 {
		if !alive(st.PID) {
			return nil
		}
		time.Sleep(100 * time.Millisecond)
	}
	if err := killGroup(st.PID, syscall.SIGKILL); err != nil && !errors.Is(err, syscall.ESRCH) {
		return fmt.Errorf("kill server %d: %w", st.PID, err)
	}
	return nil
}

// killGroup signals the server's process group (it leads one, see Setsid), so MCP servers and
// other children go with it. Falls back to the process alone.
func killGroup(pid int, sig syscall.Signal) error {
	if err := syscall.Kill(-pid, sig); err == nil {
		return nil
	}
	return syscall.Kill(pid, sig)
}

func alive(pid int) bool {
	if syscall.Kill(pid, 0) != nil {
		return false
	}
	// A zombie still answers signal 0; ps shows it as state Z.
	out, err := exec.Command("ps", "-o", "stat=", "-p", strconv.Itoa(pid)).Output()
	return err == nil && !bytes.HasPrefix(bytes.TrimSpace(out), []byte("Z"))
}

// isOpencodeServer reports whether pid runs the command line ocenv starts servers with.
func isOpencodeServer(pid int) bool {
	if !alive(pid) {
		return false
	}
	out, err := exec.Command("ps", "-o", "command=", "-p", strconv.Itoa(pid)).Output()
	return err == nil && bytes.Contains(out, []byte(" serve --hostname 127.0.0.1 --port "))
}

func newPassword() (string, error) {
	b := make([]byte, 32)
	if _, err := rand.Read(b); err != nil {
		return "", err
	}
	return base64.RawURLEncoding.EncodeToString(b), nil
}
