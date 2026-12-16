# t3-rex · T3 Code in Rex on iPhone

[Инструкция на русском](README.ru.md)

Use one Rex SSH connection to work with one or two T3 Code environments. In this example the Mac mini stays on, so work there can continue when you close the MacBook. For one Mac, follow steps 1–3. For two, add step 4.

```text
iPhone · Rex with built-in Tailscale
  └── SSH → Mac mini
             ├── 127.0.0.1:3773 → T3 on Mac mini
             └── 127.0.0.1:3774 → tailscale nc → Tailscale Serve → T3 on MacBook
```

Rex provides the browser and SSH forwarding. The helper creates a sign-in link. No native T3 mobile app, public Funnel, VPS or router port forwarding is required. Another iPhone VPN can stay active if it allows Rex to connect.

## 1. Prepare each Mac

Install [T3 Code](https://github.com/pingdotgg/t3code) and Tailscale.app in /Applications. Join the same tailnet. Start T3 with its loopback server and default `~/.t3` directory. For an always-on Mac, check `t3 service status` and optionally run `t3 service install`. Finish active tasks before switching launch methods. Sign in to macOS after reboot.

### Install the Go CLI

Choose one method. For Homebrew, use GitHub SSH access to this repository. Inspect the formula first. If Homebrew requests trust, approve just this formula with `brew trust --formula servertdot/t3-rex/t3-rex`.

```sh
brew tap servertdot/t3-rex git@github.com:servertdot/t3-rex.git
brew install --HEAD servertdot/t3-rex/t3-rex
```

Alternatively build from source with Go 1.23+, Git and make. No third-party Go modules are required.

```sh
git clone https://github.com/servertdot/t3-rex.git
cd t3-rex
make test && make install
export PATH="$HOME/.local/bin:$PATH"
```

For a prebuilt binary download the macOS artifact from a successful GitHub Actions run. Verify it with `shasum -a 256 -c SHA256SUMS` in the extracted directory. Install the matching binary as `~/.local/bin/t3-rex` with mode 700 (arm64 for Apple Silicon, amd64 for Intel). Builds are not notarized. If macOS blocks one, build from source. Make sure the SSH shell can find the command with `command -v t3-rex`.

```sh
curl -fsS --max-time 5 -o /dev/null -w '%{http_code}\n' http://127.0.0.1:3773/.well-known/t3/environment
```

Expect HTTP 200. Substitute the actual T3 port wherever needed if it differs. The helper looks for `~/.t3/bin/t3` and falls back to the running service's versioned executable. T3 must support `t3 auth pairing create --scope`.

## 2. Connect Rex to the primary Mac

1. Use your existing SSH setup or enable **System Settings → General → Sharing → Remote Login** for the intended user only. Check which networks can reach SSH.
2. Join the same tailnet using Tailscale inside Rex. In **Settings → Remote Hosts → SSH Key**, create a key if needed and select **Copy Public Key**.
3. Append the public key as a separate line to `~/.ssh/authorized_keys` on the primary Mac. Preserve existing keys. Use mode 700 for the directory and 600 for the file. SSH must permit local TCP forwarding.
4. Set the Tailscale CLI path in each new terminal where needed. Check the primary Mac's address, login and host key fingerprint.

```sh
TS=/Applications/Tailscale.app/Contents/MacOS/Tailscale
"$TS" ip -4
whoami
ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub
```

5. In **Remote Hosts**, add `ssh://USER@TAILSCALE_IP:22` with the actual user, address and SSH port. On first connection verify the fingerprint for the same key type. In **Edit Host → Forwards**, add the Mac's port 3773. Note the local port assigned by Rex.

## Choose a route

Run `t3-rex setup` on the primary Mac. Press Enter for local-only access. To add another Mac, configure Serve on it first (step 4), then select it by number. The CLI reuses a known mapping or picks a free port starting at 3774. Use the printed port in Rex. It cannot set the iPhone port or edit your tailnet policy.

| CLI | Purpose |
| --- | --- |
| `t3-rex hosts`, `t3-rex status` | List local forwards |
| `t3-rex doctor` | Check T3, Tailscale and each endpoint from this Mac |
| `t3-rex pair --code 3774` | Show a code on the second Mac |
| `t3-rex hosts remove 3774` | Remove one local forward |

## 3. Open T3 on iPhone

Run this in the primary Mac's Rex terminal.

```sh
t3-rex
```

Tap **Open T3 in Rex**, stay inside Rex and check the environment name. Use `t3-rex --read-only` for a new read-only session.

**3773 → localhost:55001** is an example of automatic port assignment. T3 still listens on 3773 on the Mac. Tap the terminal link so Rex can use the forward. If it works, leave the mapping alone. Keeping the browser address and port stable helps preserve saved environments.

Keep the link private and avoid sharing screenshots of codes. It expires after three minutes. Enter replaces the link. Press q and Enter to exit the helper, which requests revocation of any unused link. Keep SSH connected. If signed in, use the plain localhost link.

## 4. Add the MacBook to the same window

Pair once per browser. The [T3 web client](https://github.com/pingdotgg/t3code/blob/main/docs/internals/remote.md) stores connections locally. It does not inherit the desktop app's saved environments.

**On the MacBook**, inspect existing routes and get its address.

```sh
TS=/Applications/Tailscale.app/Contents/MacOS/Tailscale
"$TS" serve status
"$TS" ip -4
```

Keep an existing matching forward. If port 3773 is free in Serve, first restrict access to it to the Mac mini in your tailnet policy. Then run:

```sh
"$TS" serve --bg --tcp=3773 tcp://127.0.0.1:3773
```

**On the Mac mini**, skip the install command if setup already added the forward. Otherwise replace the example address 100.64.1.2 with the MacBook's Tailscale IPv4 address.

```sh
t3-rex hosts add 100.64.1.2 --listen 3774
curl -fsS --max-time 8 http://127.0.0.1:3774/.well-known/t3/environment
```

Check that the returned `label` identifies the MacBook. Keep this device metadata private. The per-user LaunchAgent starts at login and runs one `tailscale nc` per TCP connection. Override ports with `--listen 3774 --remote 3773`.

**On iPhone**, add a second forward to the same Mac mini SSH host. No second SSH connection is required.

| Mac mini port | Example iPhone local port | Environment |
| --- | --- | --- |
| 3773 | 3773 or automatically assigned | Mac mini |
| 3774 | 3774 | MacBook |

**In a terminal on the MacBook**, run `t3-rex --code 3774`. If Rex assigned another local port to the second forward, use that number in both this command and the address below. Add `--read-only` if needed.

In the Mac mini web UI open **Settings → Environments → Add environment** and choose manual pairing. Enter `http://127.0.0.1:3774` and the temporary code from the MacBook. Keep its terminal open until paired. Verify a familiar thread on each Mac.

## Daily use and troubleshooting

- Check the environment before starting work. Each task runs on the selected Mac. A sleeping MacBook may pause its tasks. The Mac mini can continue as long as its server stays running.
- After locking the phone, return to Rex. In one test both environments reconnected without a new code after 22 minutes. iOS may suspend the tunnel. If the page stalls, reconnect SSH, check both forwards and reload.
- **Only the MacBook is offline** — check sleep, T3 and Serve on the MacBook. Repeat the 3774 check from the Mac mini. If it works, compare the second local port in Rex with the address in Environments.
- **Both are offline** — check the primary SSH connection, Tailscale and port 3773. A different local port can change the browser's storage origin. Try restoring the previous port first.
- Use an interactive terminal. If the command is missing, check PATH in the SSH shell or use the full path from the installation step.

## Security and revocation

- [Tailscale Serve](https://tailscale.com/docs/features/tailscale-serve) makes the port reachable inside the tailnet. Review [device access](https://tailscale.com/docs/concepts/device-visibility). Allow Rex to reach SSH on the primary Mac and that Mac to reach T3 on the second Mac. Review broader grants too. Keep T3 authentication enabled. Local processes on the Mac mini can reach both ports.
- New sessions default to chat reading and agent control. Agents can run commands with their own privileges. Read-only pairing does not downgrade existing sessions or restrict SSH. The Rex key may grant a full user shell.
- If you lose your phone, use a trusted device to disable the Rex device in Tailscale, remove its public key from all SSH hosts, terminate its active SSH connections and revoke its T3 sessions on both Macs. Link expiry does not end an established session.
- Migrating from the old gateway? Run `~/.local/bin/t3-mobile stop` on each previously configured Mac. Use `~/.local/bin/t3-mobile revoke` to also revoke the previous pairing. Check `"$TS" funnel status --json` on each Mac. Installing this helper leaves previous publications unchanged.

## Updating and migrating from Python

Use `git pull --ff-only && make test && make install` or `brew upgrade --fetch-HEAD t3-rex` for Homebrew. Keep one installation on PATH. The same binary handles pairing and forwarding. The legacy command `t3-rex-forward` is a compatibility symlink in source and Homebrew installs.

On the primary Mac run `t3-rex hosts` to see existing jobs. Repeat `t3-rex service install 100.64.1.2 --listen 3774 --remote 3773` with your original IP and ports to switch the legacy job to Go. This may briefly disconnect the second environment. Check `t3-rex doctor`. The SSH keys, T3 sessions and Tailscale configuration stay intact. The old Python file in ~/.local/share/t3-rex can be removed once the migration is verified.

## Removal

Run `t3-rex uninstall` on each Mac to remove all managed forwards and local CLI installs in ~/.local/bin. For Homebrew follow with `brew uninstall t3-rex`. Remove the Rex forwards and revoke browser sessions separately. Only if you added the MacBook Serve rule for this setup, remove it with `"$TS" serve --tcp=3773 off`.
