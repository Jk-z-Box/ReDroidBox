# ReDroidBox

Run Android 13 x86_64 on a dedicated, headless Debian 13 amd64 host. Includes a Chinese terminal menu, browser control via Farm and Caddy, direct scrcpy access over ADB, VerySync, shared folders and a recursive photo/video indexer for `Shared`.

[中文说明](README.md) · [Command guide in Chinese](docs/guide.md) · [Component sources](docs/components.md)

## Installation

Use a dedicated machine or VM with systemd, the `binder_linux` kernel module, POSIX ACLs, a stable IPv4 address and a working default route. Allow at least 4 GB RAM and 20 GB free space, plus storage for your files. Install `curl` and `ca-certificates` first. Review the [security notes](SECURITY.md) and the installer before running as root in Bash.

```bash
bash <(curl -fsSL https://raw.githubusercontent.com/Jk-z-Box/ReDroidBox/v1.3.0/install.sh)
```

Choose 1 for full installation or 2 for custom settings. Enter the Web and VerySync usernames and passwords, verify the detected address, then confirm. Full installation enables a privileged Android container, Google apps, Magisk, Pixel properties and a host-wide `kernel.pid_max=65536` setting. Custom mode lets you disable these optional components and the PID adjustment. By default the installer adds MiXplorer 6.68.4 from the release assets and includes the bundled `nexus.xml` under `/system/etc/sysconfig/`. Use `--no-mixplorer` or `--no-nexus` to opt out. Existing installations of MiXplorer and custom XML files are preserved during upgrades. Third-party components remain subject to their own terms.

## Access

Run `rbox` for the menu, `rbox info` for addresses, `rbox doctor` for health checks and `rbox help` for shortcuts. Use `rbox web user`, `rbox web password` and `rbox sync password` to rotate credentials.

- Legacy rdctl deployments can use `bash install.sh --adopt --check` from an extracted release and then `bash install.sh --adopt` to attach the menu. Only the original three-container layout with its LAN, media and VerySync services is supported. In this mode, `rbox update` updates only the CLI and `rbox detach` removes the CLI without deleting data or services. Run `rbox help` for the supported subset of commands.
- LocalSend 1.19.0 defaults to port 6680 on new installations. Upgrades opt in with `rbox localsend enable 6680`.
- Open LocalSend manually to be discoverable. The network service never launches the app.
- Interactive setup suggests Macvlan DHCP. Unattended setup keeps Bridge unless configured otherwise. Use `rbox network switch dhcp` to request an address and `rbox network status` to view the saved MAC, lease and server. Reserve the MAC on your DHCP server if a stable address is required. To set a static address, reserve it outside the pool and use `rbox network switch macvlan <reserved-ip>`. Check with `rbox network test`, revert with `rbox network rollback`. Only use a trusted LAN. The additional interface makes Android listeners accessible to peers on that subnet.
- VerySync uses HTTP only on loopback and a dedicated HTTPS proxy for LAN access. Verify the new certificate after migration or renewal. Run `rbox sync remote` to check both endpoints, then test from a paired phone.
- Browser control on HTTPS port 8443 with HTTP/3 and TCP. Check the local CA fingerprint via `rbox web cert`.
- VerySync on HTTPS port 8886. Configure sync jobs in the UI.
- ADB on port 5555 with LAN filtering and RSA authentication. Use `rbox adb off` to close external access without interrupting the web client. Keep ADB off the public internet.
- `/mnt/data/Shared` maps to `/sdcard/Shared`. Only this tree is watched. `VerySync` and `Download` are writable, `Debian` is read-only on Android. Host shares require a separate backup.

Use `bash ci/check.sh` on Linux to validate the source release. Original code is distributed under the [MIT License](LICENSE).
