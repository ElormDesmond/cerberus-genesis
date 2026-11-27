package main

import (
	"fmt"
	"net"
	"os"
	"path/filepath"
	"sync"
	"time"
)

func main() {
	start := time.Now()
	fmt.Println("--- GENESIS REFLEX SCAN: INITIALIZING ---")

	var wg sync.WaitGroup
	wg.Add(2)

	// 1. Fast Port Scan (Common Ports)
	go func() {
		defer wg.Done()
		commonPorts := []int{21, 22, 23, 25, 53, 80, 443, 3306, 8080}
		for _, port := range commonPorts {
			address := fmt.Sprintf("127.0.0.1:%d", port)
			conn, err := net.DialTimeout("tcp", address, 100*time.Millisecond)
			if err == nil {
				fmt.Printf("[ALARM] Open Port Detected: %d\n", port)
				conn.Close()
			}
		}
	}()

	// 2. Sensitive Permissions Check.
	// Per-file policy: a world-readable /etc/passwd is NORMAL on Linux, so we
	// only alarm on what is genuinely dangerous for each path.
	go func() {
		defer wg.Done()
		// mask = the permission bits that are dangerous for this file.
		checks := map[string]os.FileMode{
			"/etc/shadow": 0007, // must not be readable OR writable by others
			"/etc/passwd": 0002, // readable is fine; world-writable is not
			"/root":       0007, // others should have no access at all
		}
		for f, mask := range checks {
			info, err := os.Stat(f)
			if err != nil {
				continue
			}
			mode := info.Mode()
			if mode&mask != 0 {
				fmt.Printf("[ALARM] Insecure Permissions: %s (%v)\n", f, mode.Perm())
			}
		}
	}()

	wg.Wait()
	
	// 3. User Home Check for sensitive files.
	// Skip high-volume / irrelevant trees so the scan stays sub-second instead
	// of crawling caches, trash, and dependency dirs.
	skipDirs := map[string]bool{
		".git": true, "venv": true, ".venv": true, "node_modules": true,
		".cache": true, ".local": true, ".npm": true, "__pycache__": true,
		".Trash": true, ".mozilla": true, "go": true,
	}
	home, _ := os.UserHomeDir()
	filepath.Walk(home, func(path string, info os.FileInfo, err error) error {
		if err != nil {
			return nil
		}
		if info.IsDir() && skipDirs[info.Name()] {
			return filepath.SkipDir
		}
		if info.Name() == ".env" || info.Name() == "id_rsa" {
			fmt.Printf("[ALARM] Sensitive File Exposed: %s\n", path)
		}
		return nil
	})

	fmt.Printf("\n--- SCAN COMPLETE in %v ---\n", time.Since(start))
}
