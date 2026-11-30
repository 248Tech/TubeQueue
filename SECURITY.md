# Security

TubeQueue controls a TV on your home network, so it is built to expose as little as possible:

- **Telegram:** the bot uses long polling (outbound HTTPS only, no open ports). Only user ids in `telegram_allowed_ids` can control the TV; everyone else gets their id back and is ignored.
- **HTTP API:** listens on `127.0.0.1` by default. With `"bind": "0.0.0.0"` (helper on a Pi) it is reachable from your LAN, but requests must carry the `X-TubeQueue` header, and requests from web-page origins are refused (no CORS is ever granted), so websites in your browser can't drive it. Anyone on your LAN who knows this can still start a YouTube video on the TV — don't expose the port to the internet.
- **Secrets:** the bot token lives only in `helper/config.json` (gitignored, `chmod 600` by the installer). The setup scripts read it from a hidden prompt so it never lands in shell history.
- **ADB:** anything with your adb key can control the TV. Keep `~/.android/adbkey` private, and turn ADB debugging off if you stop using TubeQueue.

Found a vulnerability? Please open a [private security advisory](https://github.com/248Tech/TubeQueue/security/advisories/new) rather than a public issue.
