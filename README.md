# t3-rex · T3 Code in Rex

[Русская инструкция](README.ru.md)

Open T3 Code on your iPhone inside the Rex browser. Run one command in a Rex SSH terminal and tap the sign-in link. The chats and agents stay on the selected Mac.

```text
Rex browser on iPhone → Rex SSH forward → 127.0.0.1:3773 on the Mac → T3 Code
```

Rex handles SSH and port forwarding. The helper only creates a short-lived T3 sign-in link. It starts no server and publishes no public endpoint. You can use Rex's built-in Tailscale connection while keeping another VPN active on the phone, provided your network allows it.

## Set up each Mac

1. Start T3 Code on the Mac. The helper expects a loopback server, the default `~/.t3` directory and a T3 CLI that supports scoped pairing. It looks for `~/.t3/bin/t3` and falls back to the running T3 service's versioned binary.
2. Connect to the Mac in Rex over SSH. For a private remote connection, sign in to Tailscale on the Mac and in Rex, then use the Mac's tailnet address and your SSH key. Check that SSH port forwarding is allowed.
3. On the Mac, run the following in Terminal. Install Xcode Command Line Tools with `xcode-select --install` if Python 3 or make is missing.

```sh
git clone https://github.com/servertdot/t3-rex.git
cd t3-rex
make test && make install
```

## Open a chat

1. In Rex, go to **Remote Hosts → Edit Host → Forwards**. Forward the Mac's T3 port to the same local port on the iPhone. The default is **3773 → localhost:3773**. Use the port in the link if yours differs.
2. In that Mac's Rex terminal, run `~/.local/bin/t3-rex` and tap **Open T3 in Rex**. Keep the page inside Rex. For a new read-only session use `~/.local/bin/t3-rex --read-only`.
3. If the browser is already signed in, tap the plain localhost link. Enter requests another link. Type **q** and press Enter to quit the helper. Keep the SSH session connected.

**Keep the sign-in link private.** It expires after three minutes. Quitting requests revocation of the pending link. An established browser session stays authorized until it expires or you revoke it in T3. The default grants chat reading and agent control. Agents can run commands under their own permissions. Read-only pairing does not downgrade a previous browser session.

## Two Macs in one Rex window

Use an always-on Mac as the SSH host. Rex forwards two ports to that Mac. The browser stores the second connection locally and contacts both servers directly, as described in [T3's remote architecture](https://github.com/pingdotgg/t3code/blob/main/docs/internals/remote.md).

```text
iPhone · Rex SSH → Mac mini (127.0.0.1)
                   ├─ 3773 → Mac mini T3
                   └─ 3774 → tailscale nc → MacBook T3 on 3773
```

1. Run `make install` on both Macs. On the MacBook check `tailscale serve status`. If port 3773 is free in Serve, run `tailscale serve --bg --tcp=3773 tcp://127.0.0.1:3773` with Tailscale.app's CLI. This makes T3 reachable by permitted tailnet peers. Restrict that port to the intended peers in your tailnet policy. Keep T3 authentication enabled. Get the MacBook address with `tailscale ip -4`.
2. On Mac mini run `~/.local/bin/t3-rex-forward install 100.64.1.2`, substituting the MacBook's Tailscale IPv4 address. This installs a per-user LaunchAgent that listens only on loopback. Any local process can reach this port. Verify with `curl --max-time 8 http://127.0.0.1:3774/.well-known/t3/environment` and check the MacBook label.
3. In Rex, use **one Mac mini SSH host** with both forwards, 3773 → localhost:3773 and 3774 → localhost:3774. Open the Mac mini UI as above.
4. In a terminal **on the MacBook**, run `~/.local/bin/t3-rex --code 3774`. Add `--read-only` if desired. In the Mac mini web UI open **Settings → Environments → Add environment**, choose manual pairing and enter `http://127.0.0.1:3774` and the temporary code. Keep the terminal open until paired. Do not send the code in chat.
5. Check the labels before starting work. Both forwards must remain active. If the MacBook sleeps, only its environment goes offline. If the Mac mini sleeps or Rex disconnects, both routes go offline.

The optional forwarder assumes Tailscale.app in /Applications. It runs one `tailscale nc` per TCP connection. Override ports with `--listen 3774 --remote 3773`. Run `~/.local/bin/t3-rex-forward remove` on Mac mini to remove the LaunchAgent and its installed copy. Only if you added the MacBook Serve rule for this setup, remove it with `tailscale serve --tcp=3773 off`. Other Serve rules stay intact.

## Troubleshooting

- **No page** — reopen the SSH session, check the forward and make sure T3 is running. If the phone was locked or Rex went into the background, iOS may have suspended the tunnel.
- **Switching Macs** — close the first forward before reusing the same local port. Check the environment name before sending a prompt. If the browser remembers the wrong Mac, sign out and pair again.
- **No link** — run the helper interactively in Rex. It refuses redirected input or output to keep credentials out of logs.

## Moving from the old gateway

The [previous revision](https://github.com/servertdot/t3-rex/tree/b2c73092a9155ca2662e769d2eec435e440f9d4f) used a public gateway. Installing `t3-rex` leaves that service and the old `t3-mobile` command untouched. After verifying Rex, run `~/.local/bin/t3-mobile stop` on each previously configured Mac to stop that gateway. Use `~/.local/bin/t3-mobile revoke` to also revoke its pairing. Check `tailscale funnel status --json` for remaining public routes.

To uninstall this helper, remove `~/.local/bin/t3-rex` and `~/.local/bin/t3-rex-forward`. Revoke browser sessions separately in T3.
