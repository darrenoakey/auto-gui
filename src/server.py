"""
FastAPI server for auto-gui.
Web dashboard for auto-managed processes.
"""
import asyncio
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.responses import HTMLResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from health import start_health_watch
from html_checker import check_port_returns_html
from changes import poll as poll_changes
from changes import revision as change_revision
from icon_generator import (
    get_change_version,
    has_icon,
    queue_icon_generation,
    start_icon_worker,
    stop_icon_worker,
)
from process_scanner import get_registered_process_names, scan_processes
from state_manager import (
    StateError,
    get_all_visible_items,
    get_icons_dir,
    get_last_scan,
    get_process,
    get_project_root,
    get_visible_html_processes,
    list_websites,
    mark_process_invisible,
    update_last_scan,
    update_process,
    update_website,
)

from fastapi import WebSocket
from access import for_client, visible_to
from proxy import proxy_http_request, proxy_websocket, resolve_item


# Scan interval in seconds
SCAN_INTERVAL = 30  # 30 seconds

# Process name to exclude (self)
SELF_NAME = "auto-gui"

# Set by ./run serve before uvicorn binds. None in tests, which must not
# os._exit the pytest process.
HEALTH_PORT: int | None = None


async def scan_and_update_processes(trigger_icons: bool = True, force_icons: bool = False):
    """Scans for processes and updates state.

    Args:
        trigger_icons: If True, trigger icon generation for items without icons.
                      Set to False during startup to avoid blocking.
        force_icons: If True, ignore failure cooldown and retry failed items.
    """
    # Run the blocking subprocess call in a thread to avoid freezing the event loop
    loop = asyncio.get_event_loop()
    processes = await loop.run_in_executor(None, scan_processes)
    current_names = set()

    for proc in processes:
        name = proc["name"]
        port = proc["port"]
        status = proc.get("status", "running")

        # Skip self
        if name == SELF_NAME:
            continue

        current_names.add(name)

        # Get existing state
        existing = get_process(name)
        is_dead = status in ("dead", "stopped")

        if is_dead:
            # Dead/stopped processes can't serve HTTP - preserve existing is_html
            is_html = existing.get("is_html", False) if existing else False
            protocol = existing.get("protocol", "http") if existing else "http"
        elif existing and existing.get("is_html"):
            # Once a process is identified as HTML, it stays that way forever.
            # But always recheck protocol - a service can switch HTTP <-> HTTPS.
            is_html = True
            _, detected_protocol = await check_port_returns_html(port)
            protocol = detected_protocol or existing.get("protocol", "http")
        else:
            is_html, protocol = await check_port_returns_html(port)
            if protocol is None:
                protocol = "http"  # Default fallback

        update_process(
            name=name,
            port=port,
            is_html=is_html,
            visible=True,
            is_dead=is_dead,
            workdir=proc.get("workdir"),
            protocol=protocol,
        )

        # Icon queuing for running processes is handled below in the
        # get_visible_html_processes() loop, which covers ALL visible HTML
        # processes (running + dead) in one place.

    # Look up everything auto knows about (running, dead, or stopped). We only
    # hide a process when auto itself has forgotten it. If the registered set
    # comes back empty we treat that as "auto unreachable" and skip hiding so
    # we never wipe the dashboard during a transient failure.
    registered_names = get_registered_process_names()

    # Handle processes that are visible but not currently running
    for proc in get_visible_html_processes():
        name = proc["name"]
        if registered_names and name not in registered_names and name not in current_names:
            # Auto no longer knows about this process - hide it from the dashboard
            mark_process_invisible(name)

        # Queue icon generation for ANY visible HTML process without an icon,
        # whether running or dead. Dead/stopped processes still need icons.
        if trigger_icons and not has_icon(name):
            queue_icon_generation(name, is_website=False, force=force_icons)
        elif has_icon(name) and proc.get("icon_status") != "ready":
            update_process(name, icon_status="ready")

    # Queue website icons (only if missing - no timestamp checks)
    if trigger_icons:
        for website in list_websites():
            wname = website["name"]
            if not has_icon(wname):
                queue_icon_generation(wname, is_website=True, force=force_icons)
            elif website.get("icon_status") != "ready":
                update_website(wname, icon_status="ready")

    update_last_scan()


# Icon generation is imported from icon_generator module


async def background_scanner():
    """Background task that scans for processes periodically."""
    while True:
        try:
            await scan_and_update_processes()
        except Exception as e:
            print(f"Error scanning processes: {e}")
        await asyncio.sleep(SCAN_INTERVAL)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Lifecycle manager for the FastAPI app."""
    # Accept traffic before the process scan. A scan that waits on dead ports
    # must not leave the listen socket up with nobody answering.
    if HEALTH_PORT is not None:
        start_health_watch(HEALTH_PORT)

    # Start the icon generation worker (processes queue in background)
    start_icon_worker()

    # Start background scanner - it will queue icon generation on first run.
    # Keep a reference so the task is not garbage-collected mid-scan.
    startup_scan = asyncio.create_task(
        scan_and_update_processes(trigger_icons=False)
    )
    scanner_task = asyncio.create_task(background_scanner())

    print("Server ready - icon generation will run in background")
    yield

    # Shutdown: stop icon worker and cancel background scanner
    stop_icon_worker()
    startup_scan.cancel()
    scanner_task.cancel()
    for task in (startup_scan, scanner_task):
        try:
            await task
        except asyncio.CancelledError:
            pass


# Create FastAPI app
app = FastAPI(
    title="Auto-GUI",
    description="Web dashboard for auto-managed processes",
    lifespan=lifespan,
)

# Get paths
project_root = get_project_root()
static_dir = project_root / "static"
templates_dir = project_root / "templates"
icons_dir = get_icons_dir()

# Mount static files
app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")
app.mount("/icons", StaticFiles(directory=str(icons_dir)), name="icons")

# Setup templates
templates = Jinja2Templates(directory=str(templates_dir))


SERVER_PID = os.getpid()


@app.exception_handler(StateError)
async def state_error_handler(_request: Request, exc: StateError):
    """Handle state file errors with a clear error message."""
    return PlainTextResponse(
        f"State File Error\n\n{exc}\n\nTry: auto -q restart auto-gui",
        status_code=503,
    )


@app.api_route("/proxy/{name}", methods=["GET", "POST", "PUT", "DELETE", "PATCH", "HEAD", "OPTIONS"])
@app.api_route("/proxy/{name}/{path:path}", methods=["GET", "POST", "PUT", "DELETE", "PATCH", "HEAD", "OPTIONS"])
async def proxy_route(request: Request, name: str, path: str = ""):
    """Transparent reverse proxy: routes iframe traffic through Auto-GUI so
    embedded apps become same-origin, enabling automatic URL tracking."""
    item = resolve_item(name)
    if item is not None and not visible_to(item, _client_host(request)):
        return Response(content=f"Unknown process: {name}", status_code=404)
    return await proxy_http_request(name, path, request)


@app.websocket("/proxy/{name}")
@app.websocket("/proxy/{name}/{path:path}")
async def proxy_ws_route(ws: WebSocket, name: str, path: str = ""):
    """Proxy WebSocket upgrades through Auto-GUI."""
    item = resolve_item(name)
    if item is not None and not visible_to(item, _client_host(ws)):
        await ws.close(code=1008)
        return
    await proxy_websocket(name, path, ws)


@app.get("/healthz", response_class=PlainTextResponse)
async def healthz():
    """Liveness probe. Must not touch state or the process scan."""
    return "ok"


def _client_host(connection) -> str | None:
    """The connecting peer address; the dashboard has no trusted forwarder."""
    return connection.client.host if connection.client else None


def _page_context(items, last_scan, selected, iframe_path):
    return {
        "processes": items,
        "last_scan": last_scan,
        "server_pid": SERVER_PID,
        "change_revision": change_revision(),
        "selected_process": selected,
        "selected_iframe_path": iframe_path,
    }


@app.get("/", response_class=HTMLResponse)
async def index(request: Request):
    """Render the main dashboard page."""
    return templates.TemplateResponse(
        request,
        "index.html",
        _page_context(for_client(get_all_visible_items(), _client_host(request)), get_last_scan(), None, ""),
    )


@app.get("/api/changes")
async def api_changes(response: Response, since: int = 0):
    """Cheap poll. Unchanged renders are {"changed": false}; a yes names types."""
    response.headers["Cache-Control"] = "no-store"
    body = poll_changes(since)
    body["server_pid"] = SERVER_PID
    return body


@app.get("/api/processes")
async def api_processes(request: Request):
    """Return current processes and websites as JSON for polling."""
    items = for_client(get_all_visible_items(), _client_host(request))
    last_scan = get_last_scan()
    return {
        "processes": items,
        "last_scan": last_scan,
        "server_pid": SERVER_PID,
        "change_version": get_change_version(),
    }


@app.post("/api/scan")
async def api_scan():
    """Trigger a manual process scan. Retries previously-failed icon generation."""
    await scan_and_update_processes(force_icons=True)
    return {"status": "ok", "last_scan": get_last_scan()}


@app.get("/{name}", response_class=HTMLResponse)
@app.get("/{name}/{iframe_path:path}", response_class=HTMLResponse)
async def process_page(request: Request, name: str, iframe_path: str = ""):
    """Render the dashboard with a specific process selected via URL."""
    return templates.TemplateResponse(
        request,
        "index.html",
        _page_context(for_client(get_all_visible_items(), _client_host(request)), get_last_scan(), name, iframe_path),
    )
