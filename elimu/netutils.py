"""Pure helpers (no Django) for trusted-proxy client-IP resolution and CIDR allowlists."""
from __future__ import annotations

import ipaddress
from typing import Iterable


def parse_networks(items: Iterable[str]):
    nets = []
    for raw in items:
        raw = raw.strip()
        if raw:
            nets.append(ipaddress.ip_network(raw, strict=False))
    return nets


def ip_in(ip: str | None, nets) -> bool:
    try:
        addr = ipaddress.ip_address((ip or "").strip())
    except ValueError:
        return False
    return any(addr in n for n in nets)


def real_ip(remote_addr: str | None, x_forwarded_for: str | None, trusted_nets) -> str | None:
    """Return the real client IP.

    X-Forwarded-For is believed ONLY when the TCP peer (remote_addr) is one of our trusted proxies.
    We then walk the header right-to-left and return the first hop that is not itself a trusted proxy,
    so a client cannot spoof its address by sending its own X-Forwarded-For.
    """
    if not remote_addr or not x_forwarded_for or not ip_in(remote_addr, trusted_nets):
        return remote_addr
    for hop in reversed([h.strip() for h in x_forwarded_for.split(",") if h.strip()]):
        try:
            ipaddress.ip_address(hop)
        except ValueError:
            return remote_addr  # malformed header: do not trust any of it
        if not ip_in(hop, trusted_nets):
            return hop
    return remote_addr
