# t3-mobile · T3 Code in Rex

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
git clone https://github.com/servertdot/t3-mobile.git
cd t3-mobile
make test && make install
```

## Open a chat

1. In Rex, go to **Remote Hosts → Edit Host → Forwards**. Forward the Mac's T3 port to the same local port on the iPhone. The default is **3773 → localhost:3773**. Use the port in the link if yours differs.
2. In that Mac's Rex terminal, run `~/.local/bin/t3-rex` and tap **Open T3 in Rex**. Keep the page inside Rex. For a new read-only session use `~/.local/bin/t3-rex --read-only`.
3. If the browser is already signed in, tap the plain localhost link. Enter requests another link. Type **q** and press Enter to quit the helper. Keep the SSH session connected.

**Keep the sign-in link private.** It expires after three minutes. Quitting requests revocation of the pending link. An established browser session stays authorized until it expires or you revoke it in T3. The default grants chat reading and agent control. Agents can run commands under their own permissions. Read-only pairing does not downgrade a previous browser session.

## Troubleshooting

- **No page** — reopen the SSH session, check the forward and make sure T3 is running. If the phone was locked or Rex went into the background, iOS may have suspended the tunnel.
- **Switching Macs** — close the first forward before reusing the same local port. Check the environment name before sending a prompt. If the browser remembers the wrong Mac, sign out and pair again.
- **No link** — run the helper interactively in Rex. It refuses redirected input or output to keep credentials out of logs.

## Moving from the old gateway

The [previous revision](https://github.com/servertdot/t3-mobile/tree/b2c73092a9155ca2662e769d2eec435e440f9d4f) used a public gateway. Installing `t3-rex` leaves that service and the old `t3-mobile` command untouched. After verifying Rex, run `~/.local/bin/t3-mobile stop` on each previously configured Mac to stop that gateway. Use `~/.local/bin/t3-mobile revoke` to also revoke its pairing. Check `tailscale funnel status --json` for remaining public routes.

To uninstall this helper, remove `~/.local/bin/t3-rex`. Revoke browser sessions separately in T3.
