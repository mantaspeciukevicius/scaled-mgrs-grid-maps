"""Bound how often each client can start a render."""
from collections import deque
from ipaddress import ip_address, ip_network
import os
from threading import Lock
from time import monotonic

from fastapi import HTTPException, Request

WINDOW = 60
MAX_CLIENT_BUCKETS = 4096
limits = {'print': 12, 'viewport': 30}
buckets = {}
lock = Lock()


def client_key(request: Request):
    peer = request.client.host if request.client else 'unknown'
    trusted = os.getenv('MAP_TRUSTED_EDGE_PEER')
    value = request.headers.get('CF-Connecting-IP') if trusted and peer == trusted else peer
    try:
        address = ip_address(value or peer)
        if address.version == 6 and address.ipv4_mapped:
            address = address.ipv4_mapped
        return str(ip_network(f'{address}/64', strict=False) if address.version == 6 else address)
    except ValueError:
        return peer


def admit_render(request: Request, queue: str):
    key = (client_key(request), queue)
    with lock:
        now = monotonic()
        cutoff = now - WINDOW
        for expired in [k for k, entries in buckets.items() if entries[-1] <= cutoff]:
            del buckets[expired]
        if key not in buckets and len(buckets) >= MAX_CLIENT_BUCKETS:
            raise HTTPException(429, 'Too many render clients. Try again shortly.', headers={'Retry-After': str(WINDOW)})
        entries = buckets.setdefault(key, deque())
        while entries and entries[0] <= cutoff:
            entries.popleft()
        if len(entries) >= limits[queue]:
            remaining = max(1, int(entries[0] + WINDOW - now) + 1)
            raise HTTPException(429, 'Too many map requests. Try again shortly.', headers={'Retry-After': str(remaining)})
        entries.append(now)
