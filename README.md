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

Use Python 3.9+, Git and make. Install Command Line Tools with `xcode-select --install` if needed. Run these commands on each Mac without sudo.

```sh
git clone https://github.com/servertdot/t3-rex.git
cd t3-rex
make test && make install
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

## 3. Open T3 on iPhone

Run this in the primary Mac's Rex terminal.

```sh
~/.local/bin/t3-rex
```

Tap **Open T3 in Rex**, stay inside Rex and check the environment name. Use `~/.local/bin/t3-rex --read-only` for a new read-only session.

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

**On the Mac mini**, replace the example address 100.64.1.2 with the MacBook's Tailscale IPv4 address.

```sh
~/.local/bin/t3-rex-forward install 100.64.1.2
curl -fsS --max-time 8 http://127.0.0.1:3774/.well-known/t3/environment
```

Check that the returned `label` identifies the MacBook. Keep this device metadata private. The per-user LaunchAgent starts at login and runs one `tailscale nc` per TCP connection. Override ports with `--listen 3774 --remote 3773`.

**On iPhone**, add a second forward to the same Mac mini SSH host. No second SSH connection is required.

| Mac mini port | Example iPhone local port | Environment |
| --- | --- | --- |
| 3773 | 3773 or automatically assigned | Mac mini |
| 3774 | 3774 | MacBook |

**In a terminal on the MacBook**, run `~/.local/bin/t3-rex --code 3774`. If Rex assigned another local port to the second forward, use that number in both this command and the address below. Add `--read-only` if needed.

In the Mac mini web UI open **Settings → Environments → Add environment** and choose manual pairing. Enter `http://127.0.0.1:3774` and the temporary code from the MacBook. Keep its terminal open until paired. Verify a familiar thread on each Mac.

## Daily use and troubleshooting

- Check the environment before starting work. Each task runs on the selected Mac. A sleeping MacBook may pause its tasks. The Mac mini can continue as long as its server stays running.
- After locking the phone, return to Rex. In one test both environments reconnected without a new code after 22 minutes. iOS may suspend the tunnel. If the page stalls, reconnect SSH, check both forwards and reload.
- **Only the MacBook is offline** — check sleep, T3 and Serve on the MacBook. Repeat the 3774 check from the Mac mini. If it works, compare the second local port in Rex with the address in Environments.
- **Both are offline** — check the primary SSH connection, Tailscale and port 3773. A different local port can change the browser's storage origin. Try restoring the previous port first.
- Use an interactive terminal. If the command is missing, use the full path shown above.

## Security and revocation

- [Tailscale Serve](https://tailscale.com/docs/features/tailscale-serve) makes the port reachable inside the tailnet. Review [device access](https://tailscale.com/docs/concepts/device-visibility). Allow Rex to reach SSH on the primary Mac and that Mac to reach T3 on the second Mac. Review broader grants too. Keep T3 authentication enabled. Local processes on the Mac mini can reach both ports.
- New sessions default to chat reading and agent control. Agents can run commands with their own privileges. Read-only pairing does not downgrade existing sessions or restrict SSH. The Rex key may grant a full user shell.
- If you lose your phone, use a trusted device to disable the Rex device in Tailscale, remove its public key from all SSH hosts, terminate its active SSH connections and revoke its T3 sessions on both Macs. Link expiry does not end an established session.
- Migrating from the old gateway? Run `~/.local/bin/t3-mobile stop` on each previously configured Mac. Use `~/.local/bin/t3-mobile revoke` to also revoke the previous pairing. Check `"$TS" funnel status --json` on each Mac. Installing this helper leaves previous publications unchanged.

## Updates and removal

In the source directory run `git pull --ff-only`, then `make test && make install`. If forwarding to a second Mac, repeat the forwarder install command on the primary Mac with the same arguments to update the service copy.

Run `~/.local/bin/t3-rex-forward remove` on the Mac mini. Only if you added the MacBook Serve rule for this setup, remove it with `"$TS" serve --tcp=3773 off`. Remove Rex forwards, revoke browser sessions in T3 and delete `~/.local/bin/t3-rex` and `~/.local/bin/t3-rex-forward`.
