// Package fakeopencode lets a test binary stand in for `opencode serve`: it answers
// /api/info like the real server, behind the same password. Tests call MaybeServe from
// TestMain and point the code under test at os.Args[0] with FAKE_OPENCODE=1 set.
package fakeopencode

import (
	"encoding/json"
	"fmt"
	"net"
	"net/http"
	"os"
)

// Env marks a process as the fake server.
const Env = "FAKE_OPENCODE"

// MaybeServe runs the fake server and never returns when the process was started as one.
func MaybeServe() {
	if os.Getenv(Env) != "1" || len(os.Args) < 2 || os.Args[1] != "serve" {
		return
	}
	if os.Getenv("FAKE_OPENCODE_FAIL") == "1" {
		fmt.Println("fake: failing on purpose")
		os.Exit(3)
	}
	ln, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		fmt.Println(err)
		os.Exit(1)
	}
	password := os.Getenv("OPENCODE_PASSWORD")
	http.HandleFunc("/api/info", func(w http.ResponseWriter, r *http.Request) {
		if user, pw, ok := r.BasicAuth(); !ok || user != "opencode" || pw != password {
			w.WriteHeader(http.StatusUnauthorized)
			return
		}
		_ = json.NewEncoder(w).Encode(map[string]any{
			"pid": os.Getpid(),
			"env": map[string]string{
				"XDG_DATA_HOME":  os.Getenv("XDG_DATA_HOME"),
				"XDG_STATE_HOME": os.Getenv("XDG_STATE_HOME"),
				"WS_VAR":         os.Getenv("WS_VAR"),
				"PASSED":         os.Getenv("PASSED"),
			},
			"cwd": must(os.Getwd()),
		})
	})
	fmt.Printf("server listening on http://%s\n", ln.Addr())
	_ = http.Serve(ln, nil)
	os.Exit(0)
}

func must(s string, _ error) string { return s }
