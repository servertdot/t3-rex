# t3-mobile

[Инструкция на русском](README.ru.md)

Connect the T3 Code iPhone app to a Mac while keeping another VPN active on the phone. Tailscale runs on the Mac. You do not need a VPS or Tailscale on iOS.

```text
iPhone → HTTPS / WSS → Tailscale Funnel :443 → local gateway → local T3 Code server
```

This is an unofficial, single-device gateway for macOS. **Funnel creates a public endpoint.** Anyone can request T3 discovery metadata, which may include your environment name, platform and server version. A public certificate can disclose the Mac's DNS name. Use a neutral device name before enabling HTTPS. If the endpoint must remain private, do not use Funnel.

## 1. Prepare the Mac

- Use a logged-in macOS desktop account. Run the installer as yourself, without sudo.
- Install Xcode Command Line Tools with `xcode-select --install` if needed. The package uses Apple's Python 3.9+, Swift, AppKit and Core Image. No npm or pip dependencies.
- Install Node.js 24 LTS or 26 LTS. With mise, run `mise install node@24` and `export PATH="$HOME/.local/share/mise/installs/node/24/bin:$PATH"`. Alternatively use `brew install node@24` and `export PATH="$(brew --prefix node@24)/bin:$PATH"`.
- Start T3 Code with a local server on 127.0.0.1. This integration expects the default `~/.t3/userdata` directory, a T3 CLI with pairing and session commands, DPoP token exchange and the RPC WebSocket ticket endpoint. Compatibility can change between T3 releases.
- Sign in to Tailscale.app in /Applications. Follow the [Funnel setup guide](https://tailscale.com/docs/features/tailscale-funnel) to enable MagicDNS, HTTPS and Funnel permission for this Mac. Reserve Tailscale HTTPS port 443 for the gateway. Do not publish T3 itself.

## 2. Install

Download **Code → Download ZIP** on GitHub, unzip, then open Terminal in the folder containing this README. You can also use a Git clone. Keep the source directory separate from the installed service.

```sh
make test && make install
export PATH="$HOME/.local/bin:$PATH"
t3-mobile status
```

The tests use temporary directories, fake credentials and local test servers. The installer builds the QR window locally and registers a per-user LaunchAgent. Expect **unpaired** and **Funnel off** before pairing. If your shell cannot find the command in a new window, add the PATH line to your shell profile or use `~/.local/bin/t3-mobile`.

## 3. Pair one phone

```sh
t3-mobile pair --read-only
```

Keep Terminal open. In T3 Code on iPhone, use the environment pairing scanner to scan the QR within three minutes. Closing the QR window cancels pairing. Keep the QR private. Open a thread and run the checks below on your Mac.

```sh
t3-mobile doctor
t3-mobile stats
```

A successful connection increments the WebSocket count. Backgrounding the iOS app can close the connection. On a second Mac, install and pair independently. Never copy pairing state between Macs.

**To send prompts and operate agents**, run `t3-mobile pair` without the flag. If already paired, revoke first and scan a fresh QR. This grants orchestration control, which can allow agents to run shell commands or modify files with your permissions. Even read-only access can reveal sensitive conversations.

## Operations

| Command | Effect |
| --- | --- |
| `t3-mobile status` | Show Funnel, LaunchAgent and granted scopes |
| `t3-mobile doctor` | Check a paired installation, runtime, private file modes and registration |
| `t3-mobile stats` | Show HTTP and WebSocket counts since startup, without credentials |
| `t3-mobile stop` | Stop the gateway and its Funnel, keeping the pairing |
| `t3-mobile start` / `restart` | Resume or reload the gateway |
| `t3-mobile revoke` | Disable local access and revoke the session in T3 |

**Lost phone?** Run `t3-mobile revoke` immediately. If T3 is offline, retry after it starts to finish server-side revocation. A stop alone preserves the pairing.

### Updates and removal

Close any pairing window. From a fresh source checkout run `make test && make update`. The updater backs up the previous code and plist locally, preserves registration and tries to roll back if startup fails. A running service briefly disconnects. A stopped service stays stopped.

To remove the installation, first complete revocation and run `t3-mobile stop`. Remove only the installed command `~/.local/bin/t3-mobile`, the plist `~/Library/LaunchAgents/local.t3.mobile.plist` and the application directory `~/.local/share/t3-mobile` after checking its contents. Leave T3 and other Tailscale routes intact.

### Troubleshooting

- **Funnel unavailable** — check the Mac is awake, Tailscale is signed in, Funnel is allowed and port 443 is free. Check whether the phone's VPN permits the public DNS name. Retry pairing after initial certificate provisioning.
- **Threads do not open** — keep T3 in the foreground, run `doctor` and compare `stats` before and after opening a thread. Discovery alone does not prove authentication. Look for a new WebSocket connection.
- **After a T3 update** — start the local server and run `t3-mobile restart`. The gateway resolves the CLI from the current process or the stable CLI location, with the installed path as fallback.
- **After reboot** — log in to macOS and start T3 and Tailscale. LaunchAgent runs in the user session. The gateway cannot wake a sleeping Mac.

## Trust and privacy

T3 validates signed DPoP proofs and token expiry. The gateway pins one device key and token digest, restricts routes and makes issued WebSocket tickets single-use. An unconfirmed token rotation can be retried with the previous token and the same key until T3 rejects it or the new token is confirmed. The previous token cannot request a session or ticket through the gateway. Rate limits reduce load but cannot guarantee availability.

Keep runtime files, backups, logs and QR images out of Git and support requests. The advanced `pair --pipe` option sends a live pairing credential to stdout and is only for a trusted QR renderer. Never redirect it to a file or log. Before committing, run `make check` to examine the Git index for unexpected files and common secret formats. This is a guardrail, not a guarantee.
