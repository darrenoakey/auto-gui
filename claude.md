# Auto-GUI Project

FastAPI web dashboard for auto-managed processes with dual themes (space/dark, nature/light).

## Project Structure

```
src/                    # Python source files (all have co-located tests)
  server.py             # FastAPI app with lifespan management
  state_manager.py      # JSON state persistence in local/state.json
  process_scanner.py    # Parses `auto -q ps` output
  html_checker.py       # Checks if ports serve HTML (requires 200 + HTML structure)
  icon_generator.py     # Idempotent icon pipeline using daz-agent-sdk
static/                 # CSS, JS, images
templates/              # Jinja2 templates
local/                  # Runtime artifacts (gitignored)
  state.json            # Process/website state
  icons/                # Generated icons (PNG with transparency)
  {name}_summary.txt    # App summaries
  {name}_icon_prompt.txt # Icon generation prompts
```

## Key Design Decisions

### Cascading Icon Generation (No Timestamps)
The icon generator uses a 3-step **cascading** pipeline. NO timestamp checking - only checks if files exist:
1. Summary file → created if missing (uses daz-agent-sdk)
2. Icon prompt file → created if missing (or if step 1 ran)
3. PNG → created if missing (or if step 2 ran), using daz-agent-sdk's public durable Codex-only image API

**Key design principle**: If any step runs, ALL downstream steps run (`force_downstream` boolean passed through the chain).

**To regenerate an icon**: Delete the `*_icon_prompt.txt` file. Summary stays, but prompt/png regenerate.

**Atomic swap**: Image files are generated to `.tmp` files, then atomically swapped in. The old icon stays visible until the new one is completely ready. This ensures there's never a moment without a valid icon.

**Empty response guard**: `save_summary()` raises `ValueError` on empty summaries, and `query_text_with_backoff()` rejects empty AI responses. This prevents 0-byte summary files from silently blocking the pipeline.

### Background Icon Worker
Icon generation runs in a **separate background worker**, completely decoupled from the main server:
- Queue-based processing with duplicate prevention
- Server startup doesn't trigger icon generation (deferred until server is fully running)
- Uses daz-agent-sdk >=0.2.17 with a deterministic caller-owned idempotency key and operation-state file
- The durable SDK operation recovers the same accepted job after ambiguous submission or process restart; it never creates a replacement job for the same request
- Waits without an overall image-generation deadline and leaves the previous icon installed until a fully decoded PNG is ready
- One item processed at a time to avoid overwhelming the system

### daz-agent-sdk (NOT raw Anthropic API)
Always use `daz_agent_sdk` for programmatic AI — provider-agnostic with tier-based routing. See `~/.claude/skills/ai/skill.md`.

**CRITICAL**: Always specify `cwd=get_project_root()` in `agent.ask()` calls when running in a daemon process. The SDK may spawn subprocesses that inherit the working directory. If the process was started by `auto` from a directory that becomes unavailable (external drive, temp dir, etc.), the SDK fails. Using an explicit, code-relative cwd avoids this.

### Server Trigger Logic
The server triggers icon generation based on file existence (`has_icon(name)`), NOT state.json `icon_status`. This ensures proper idempotent behavior.

### HTML Detection
`html_checker.py` tries both HTTP and HTTPS, requiring HTTP 200 status AND actual HTML structure in body (`<!doctype html` or `<html`). This filters out API servers and error pages. Special case: if HTTPS requires a client certificate (`CERTIFICATE_REQUIRED`), we assume it's a GUI and return True (most client-cert services are web dashboards).

### URL Routing
`GET /{name}` and `GET /{name}/{iframe_path:path}` serve the same `index.html` with `selected_process` and `selected_iframe_path` set, enabling direct URL navigation and refresh persistence for nested iframe paths. `/api/processes` is declared before the catch-all route, and `/static`/`/icons` are mounted StaticFiles, so app routes do not shadow them. Frontend uses `pushState`/`popState` for browser history integration.

Iframe traffic is loaded from the other loopback host (`localhost` vs `127.0.0.1`, same port) so proxied SSE and hot-reload sockets do not share the dashboard's six HTTP/1.1 connections. A responsive `/healthz` does not prove the page can get a connection. Hidden iframes are parked at `about:blank` so leaving an app closes its streams. The injected shim posts `auto-gui:navigate` on load, history changes, and `auto-gui:request-location`. Same-origin history reading remains only when the hosts match.

The injected proxy shim must rewrite both root-relative URLs and absolute URLs whose origin equals the Auto-GUI page origin. Proxied apps can construct requests as `window.location.origin + "/api/..."`; leaving those absolute same-origin URLs unchanged sends them into Auto-GUI's catch-all route, which returns dashboard HTML with HTTP 200 and makes the embedded app appear permanently loading when JSON parsing fails. Preserve query strings and hashes, do not double-prefix already-proxied paths, and leave genuinely external origins unchanged. `proxy_test.py::TestShimBrowserRewriting` covers fetch strings, `Request`, XHR, history navigation, exact prefix boundaries, and external URLs in Chromium.

Port-based apps use the canonical `/proxy/{name}/` directory URL so relative assets resolve beneath the app prefix; path-style websites keep the slashless proxy base because their configured path may identify a concrete object. The shim rewrites `EventSource` URLs as well as fetch/XHR/WebSocket URLs. `text/event-stream` responses are forwarded incrementally with their upstream headers, no SSE read deadline, downstream backpressure, and guaranteed upstream closure when the client disconnects; other response types retain buffered rewrite behavior.

### is_html Persistence
Once a process is identified as `is_html: true`, it **stays that way forever** - never rechecked or downgraded. This prevents GUI apps from disappearing if they're temporarily unavailable during a scan. Non-HTML processes continue to be checked (they might become GUI apps). A GUI app only disappears when completely removed from auto.

### Loopback-only entries
`src/access.py` hides a website marked `loopback_only` (set by `./run add --loopback-only`) from every non-loopback client: it is left out of `/`, `/{name}` and `/api/processes`, and `/proxy/{name}` returns 404 and WebSocket upgrades close with 1008. The check uses the socket peer address; there is no trusted forwarding header. Use it for any pinned app that binds only to 127.0.0.1, so the dashboard never widens that app's access.

## Commands

```bash
./run serve              # Start server on port 2000
./run deploy             # auto -q restart auto-gui, then wait for /healthz
./run test               # Run pytest
./run add "name" url     # Add manual website (--loopback-only: this Mac only)
./run remove name        # Remove website
./run list               # List websites
```

## Testing

All tests are in `src/*_test.py` files. Run with `pytest src/`.

**E2E smoke tests** (`TestSmokeE2E` in `server_test.py`) use Playwright against the live server at localhost:2000. They auto-skip if the server isn't running. Each test saves a screenshot to `local/smoke_*.png` for visual verification.

## Gotchas

- Filter out "auto-gui" from its own process list (SELF_NAME constant)
- CSS `.process-icon` should NOT have a background color (interferes with transparency)
- CSS backdrop-filter (frosting) should only be on sidebar, not the main content area
- Icon prompts need explicit requirements: flat solid background (no gradients), bold simple shapes for tiny display, high contrast
- Frontend asks `GET /api/changes?since=<revision>` once a minute. The usual body is `{"changed": false}`. A yes carries typed messages (`processes`, `icons`, `websites`, `resync`); only then does the client fetch `/api/processes`. Do not poll the full list, and do not treat `last_scan` or an unchanged process rewrite as a change. A different `server_pid` reloads the page.
- **Use `auto -q restart auto-gui`** to restart the server, never `./run serve` directly
- Process list is sorted alphabetically - sorting happens both server-side (`get_all_visible_items`) and client-side (JS rebuilds list on each poll)
- Dead vs removed: processes still in auto's state.json but not running are "dead" (shown with ✕), processes completely removed from auto are hidden
- Popout button uses event.target check in `handleButtonClick()` to distinguish clicks on the ↗ from clicks on the main button
- The icon generator uses only `agent.image()` from daz-agent-sdk >=0.2.17. Pass `provider="codex"`, no model or inference overrides, `timeout=None`, and the deterministic caller-owned `idempotency_key` plus `operation_state`; never add a direct IGS HTTP client or alternate provider.
- The mac mini service may return an RGB PNG with a checkerboard background even when `transparent: true`; keep `normalize_icon_png()` in the pipeline so saved dashboard icons are 128x128 RGBA with real alpha.
- `SCAN_INTERVAL` is 30 seconds (not 10 minutes) — dead/alive detection should be responsive
- **State file permission errors**: macOS sandbox can cause transient `PermissionError` on launchd-spawned processes accessing files on external drives. The `StateError` exception provides clear recovery hints (`auto -q restart auto-gui`). Smoke tests in `state_manager_test.py` verify accessibility.
- **A live PID can stop listening and hang the page for days.** auto only restarts dead PIDs. `src/health.py` probes `http://127.0.0.1:<port>/healthz` from a thread and `os._exit`s after 3 failures (~1 minute) so watch respawns it. `/healthz` must stay free of state and scans. Lifespan must yield before the process scan, or a stuck scan leaves the socket accepting with nobody answering. `HEALTH_PORT` is set only by `./run serve`; tests leave it unset so the probe cannot kill pytest.
- **A healthy `/healthz` can still leave the browser hung.** Safari/Chrome allow six HTTP/1.1 connections per host. Proxied chat streams used to occupy all six, so clicks queued forever. Do not put iframe `src` back on the dashboard host, do not keep hidden iframes loaded, and do not poll icons or `/api/processes` on a timer.
