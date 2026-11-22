"""Per-entry access limits for the dashboard.

Auto-GUI listens on every interface and proxies every app it lists, so an app
that binds only to loopback becomes reachable from the network through
/proxy/{name}. An entry marked ``loopback_only`` keeps its app's own scope:
it is listed and proxied only for clients on this machine.
"""

import ipaddress
from typing import Iterable, Optional


def is_loopback_client(host: Optional[str]) -> bool:
    """True when the connecting client address is this machine."""
    if not host:
        return False
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return False
    mapped = getattr(address, "ipv4_mapped", None)
    if mapped is not None:
        address = mapped
    return address.is_loopback


def visible_to(item: dict, host: Optional[str]) -> bool:
    """True when this client may see and open the entry."""
    return not item.get("loopback_only") or is_loopback_client(host)


def for_client(items: Iterable[dict], host: Optional[str]) -> list[dict]:
    """The entries this client may see, in their original order."""
    return [item for item in items if visible_to(item, host)]
