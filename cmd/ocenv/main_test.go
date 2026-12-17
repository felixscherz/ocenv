package main

import (
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
)

func writeExe(t *testing.T, path, body string) {
	t.Helper()
	if err := os.MkdirAll(filepath.Dir(path), 0o700); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(path, []byte(body), 0o755); err != nil {
		t.Fatal(err)
	}
}

func TestFindOpencodeSkipsSelf(t *testing.T) {
	base := t.TempDir()
	self := filepath.Join(base, "bin", "ocenv")
	writeExe(t, self, "#!/bin/sh\n")
	shimDir, realDir := filepath.Join(base, "shim"), filepath.Join(base, "real")
	if err := os.MkdirAll(shimDir, 0o700); err != nil {
		t.Fatal(err)
	}
	if err := os.Symlink(self, filepath.Join(shimDir, "opencode")); err != nil {
		t.Fatal(err)
	}
	hardDir := filepath.Join(base, "hard")
	if err := os.MkdirAll(hardDir, 0o700); err != nil {
		t.Fatal(err)
	}
	if err := os.Link(self, filepath.Join(hardDir, "opencode")); err != nil {
		t.Fatal(err)
	}
	writeExe(t, filepath.Join(base, "noexec", "opencode"), "")
	if err := os.Chmod(filepath.Join(base, "noexec", "opencode"), 0o644); err != nil {
		t.Fatal(err)
	}
	real := filepath.Join(realDir, "opencode")
	writeExe(t, real, "#!/bin/sh\n")
	path := strings.Join([]string{shimDir, hardDir, filepath.Join(base, "noexec"), filepath.Join(base, "missing"), realDir}, string(os.PathListSeparator))

	if got, err := findOpencode("", path, self); err != nil || got != real {
		t.Errorf("findOpencode = %q, %v; want %q", got, err, real)
	}
	if _, err := findOpencode("", shimDir, self); err == nil || !strings.Contains(err.Error(), "OCENV_OPENCODE") {
		t.Errorf("only the shim on PATH: err = %v", err)
	}
	if got, err := findOpencode("/opt/opencode", path, self); err != nil || got != "/opt/opencode" {
		t.Errorf("explicit: %q, %v", got, err)
	}
	if _, err := findOpencode(filepath.Join(shimDir, "opencode"), path, self); err == nil || !strings.Contains(err.Error(), "ocenv itself") {
		t.Errorf("explicit self: err = %v", err)
	}
}

// TestShim builds ocenv, links it as `opencode` ahead of a fake opencode that prints its
// arguments and environment, and runs it the way other tools would.
func TestShim(t *testing.T) {
	if testing.Short() {
		t.Skip("builds the binary")
	}
	base := t.TempDir()
	bin := filepath.Join(base, "bin", "ocenv")
	build := exec.Command("go", "build", "-o", bin, ".")
	if out, err := build.CombinedOutput(); err != nil {
		t.Fatalf("go build: %v\n%s", err, out)
	}
	shimDir := filepath.Join(base, "shim")
	if err := os.MkdirAll(shimDir, 0o700); err != nil {
		t.Fatal(err)
	}
	if err := os.Symlink(bin, filepath.Join(shimDir, "opencode")); err != nil {
		t.Fatal(err)
	}
	writeExe(t, filepath.Join(base, "real", "opencode"),
		"#!/bin/sh\necho \"args: $*\"\necho \"profile: ${OCENV_PROFILE-unset}\"\necho \"data: ${XDG_DATA_HOME-unset}\"\n")
	root := filepath.Join(base, "work", "acme")
	if err := os.MkdirAll(root, 0o700); err != nil {
		t.Fatal(err)
	}
	cfg := filepath.Join(base, "profiles.toml")
	writeExe(t, cfg, `default_profile = "home"
[[profile]]
slug = "home"
data = "/d/home"
[[profile]]
slug = "acme"
data = "/d/acme"
roots = ["`+root+`"]
`)

	run := func(dir, config string, extraEnv []string, args ...string) (string, error) {
		cmd := exec.Command(filepath.Join(shimDir, "opencode"), args...)
		cmd.Dir = dir
		cmd.Env = append([]string{
			"PATH=" + shimDir + string(os.PathListSeparator) + filepath.Join(base, "real") + string(os.PathListSeparator) + "/usr/bin:/bin",
			"HOME=" + base,
			"OCENV_CONFIG=" + config,
		}, extraEnv...)
		out, err := cmd.CombinedOutput()
		return string(out), err
	}

	out, err := run(root, cfg, nil, "run", "hi")
	if err != nil || !strings.Contains(out, "args: run hi --standalone") || !strings.Contains(out, "profile: acme") || !strings.Contains(out, "data: /d/acme") {
		t.Errorf("in root: %v\n%s", err, out)
	}
	out, err = run(base, cfg, nil)
	if err != nil || !strings.Contains(out, "args: --standalone") || !strings.Contains(out, "profile: home") {
		t.Errorf("default: %v\n%s", err, out)
	}
	out, err = run(base, filepath.Join(base, "none.toml"), nil, "run", "hi")
	if err != nil || !strings.Contains(out, "args: run hi\n") || !strings.Contains(out, "profile: unset") {
		t.Errorf("no config: %v\n%s", err, out)
	}
	out, err = run(base, cfg, []string{"OCENV_PROFILE=nope"})
	if code := exitCode(err); code != 1 || !strings.Contains(out, "OCENV_PROFILE=nope") || strings.Contains(out, "args:") {
		t.Errorf("unknown profile: exit %d\n%s", code, out)
	}
	broken := filepath.Join(base, "broken.toml")
	writeExe(t, broken, "[[profile]\n")
	out, err = run(base, broken, nil)
	if code := exitCode(err); code != 1 || strings.Contains(out, "args:") {
		t.Errorf("broken config: exit %d\n%s", code, out)
	}
}

func exitCode(err error) int {
	if ee, ok := err.(*exec.ExitError); ok {
		return ee.ExitCode()
	}
	if err != nil {
		return -1
	}
	return 0
}
