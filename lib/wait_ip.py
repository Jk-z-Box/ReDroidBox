"""Wait for a static address or DHCP lease before starting the GUI."""

import socket, sys, time


def wait(ip):
    for _ in range(75):
        with socket.socket() as sock:
            try:
                sock.bind((ip, 0))
                return
            except OSError:
                time.sleep(1)
    raise SystemExit("Local IP unavailable: " + ip)


if __name__ == "__main__":
    wait(sys.argv[1])
