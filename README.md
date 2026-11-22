![](banner.jpg)

# Auto-GUI

A clean, beautiful web dashboard that lets you see all your background services at a glance. If you use [auto](https://github.com/darrenoakey/auto) to manage long-running processes, Auto-GUI gives them a home — complete with status indicators, clickable links, and auto-generated icons.

Icons use daz-agent-sdk's durable Codex-only image API. Each exact request has a deterministic operation identity, resumes the same IGS job across ambiguous submissions or restarts, waits without an overall deadline, validates the completed PNG, and replaces an existing icon atomically only after validation succeeds.

## Getting Started

Install the dependencies:

```bash
pip install -r requirements.txt
```

Start the dashboard:

```bash
./run serve
```

Open [http://localhost:2000](http://localhost:2000) in your browser — that's it!

## Features

### Live Process Dashboard

Auto-GUI automatically discovers every process managed by `auto` and displays them in a sortable list. Each process shows:

- **Status** — whether it's running or stopped
- **Port** — if it's listening on one
- **Quick link** — click to open any web-based service directly

The dashboard polls for changes in the background, so you never need to refresh.

### Auto-Generated Icons

Each service gets its own unique icon, generated automatically. This makes it easy to visually scan your dashboard and find what you're looking for.

### Manual Websites

Not everything runs through `auto`. You can pin any URL to your dashboard:

```bash
./run add "My App" https://myapp.example.com
./run add "Documentation" https://docs.example.com
./run add "Staging" https://staging.example.com
```

See what you've added:

```bash
./run list
```

Auto-GUI listens on every interface and proxies whatever it lists, so a site that only listens on `127.0.0.1` would become reachable from your network through the dashboard. Pin such a site with `--loopback-only`: it is then listed and proxied only for browsers on this Mac, and other clients get a 404:

```bash
./run add "Moss Triptych" http://127.0.0.1:8427 --loopback-only
```

Remove one you no longer need:

```bash
./run remove "My App"
```

### Dual Themes

The dashboard ships with two themes — a dark space theme and a light nature theme. Switch between them to suit your mood or environment.

### Direct Links

Every service has its own URL (e.g., `http://localhost:2000/my-service`). Nested iframe paths are also preserved in the Auto-GUI URL, so `http://localhost:2000/my-service/settings/users` refreshes the dashboard and points the iframe back at `/settings/users`.

### Iframe URL Tracking

When you navigate inside an embedded app (e.g. clicking a link that changes the iframe from `/` to `/dashboard/stats`), Auto-GUI updates its own address bar to match. That way a refresh — or bookmarking the URL — brings you back to the exact same screen, not the app's root.

This works **automatically for all apps** with zero per-app changes. Auto-GUI routes all iframe traffic through a transparent reverse proxy (`/proxy/{name}/...`), making every embedded app same-origin with the dashboard. The parent page can then read the iframe's current URL directly and sync it into the address bar. SPA navigations (`pushState`, `replaceState`), full-page link clicks, hash changes, and form submissions are all tracked. WebSocket upgrades are proxied too.

## Configuration

By default, the server runs on all interfaces at port 2000. You can change this:

```bash
./run serve --host 127.0.0.1 --port 8080
```

## Tips and Tricks

- **Running as a service** — Register Auto-GUI itself with `auto` so it starts automatically on login. Use `auto -q restart auto-gui` to restart it when needed.

- **Bookmark your favorites** — Since each process has its own URL, you can bookmark `http://localhost:2000/my-api` or a nested route such as `http://localhost:2000/my-api/admin/jobs` to jump straight to a specific service view.

- **Pin external services** — Use `./run add` to put frequently-visited internal tools, staging environments, or documentation sites right alongside your local services.

- **Run quality checks** — `./run remote-check` runs the full suite for the exact committed HEAD on the configured test Mac. Configure `local/config.toml` as described in `AGENTS.md`. On a test host, `./run check` runs the suite directly.

## License

This project is licensed under [CC BY-NC 4.0](https://darren-static.waft.dev/license) - free to use and modify, but no commercial use without permission.
