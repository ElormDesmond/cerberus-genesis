package main

import (
	"encoding/json"
	"fmt"
	"net"
	"os"
	"os/signal"
	"syscall"
	"time"

	"github.com/shirou/gopsutil/v3/cpu"
	"github.com/shirou/gopsutil/v3/mem"
)

type SystemStats struct {
	CPUUsage float64 `json:"cpu_usage"`
	MemUsage float64 `json:"mem_usage"`
	Timestamp string  `json:"timestamp"`
}

func getStats() SystemStats {
	c, _ := cpu.Percent(0, false)
	m, _ := mem.VirtualMemory()
	
	usage := 0.0
	if len(c) > 0 {
		usage = c[0]
	}

	return SystemStats{
		CPUUsage: usage,
		MemUsage: m.UsedPercent,
		Timestamp: time.Now().Format(time.RFC3339),
	}
}

func main() {
	socketPath := "/tmp/cerberus.sock"

	// Cleanup existing socket
	if _, err := os.Stat(socketPath); err == nil {
		os.Remove(socketPath)
	}

	listener, err := net.Listen("unix", socketPath)
	if err != nil {
		fmt.Printf("Error listening on socket: %v\n", err)
		return
	}
	defer listener.Close()

	// Handle graceful shutdown
	sigChan := make(chan os.Signal, 1)
	signal.Notify(sigChan, os.Interrupt, syscall.SIGTERM)
	go func() {
		<-sigChan
		os.Remove(socketPath)
		os.Exit(0)
	}()

	fmt.Println("Cerberus Sensor Daemon (Go) is online and listening...")

	for {
		conn, err := listener.Accept()
		if err != nil {
			fmt.Printf("Error accepting connection: %v\n", err)
			continue
		}

		go handleConnection(conn)
	}
}

func handleConnection(conn net.Conn) {
	defer conn.Close()
	stats := getStats()
	jsonData, _ := json.Marshal(stats)
	conn.Write(jsonData)
}
