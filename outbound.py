"""HTTP direto com DNS validado uma vez por salto. Sem proxies ou cookies implícitos."""
from __future__ import annotations

import http.client
import io
import ipaddress
import socket
import ssl
import threading
import time
import urllib.error
import urllib.parse
from contextlib import contextmanager

from limits import InvalidContent, bounded_read, remaining

_PRIVATE = tuple(map(ipaddress.ip_network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")))
_SPECIAL = tuple(map(ipaddress.ip_network, (
    "192.0.0.0/24", "192.88.99.0/24", "168.63.129.16/32", "100.64.0.0/10",
    "2001::/23", "2002::/16", "3fff::/20",
)))
_V6_PUBLIC = ipaddress.ip_network("2000::/3")


class BlockedURL(ValueError):
    def __init__(self):
        super().__init__("Destino HTTP não autorizado")


class BlockedRedirect(BlockedURL):
    """Recusa de um salto, sem guardar Location."""


def parse_url(url: str):
    if (not url or len(url) > 8192 or "\\" in url
            or any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in url)):
        raise BlockedURL()
    try:
        parts = urllib.parse.urlsplit(url)
        host = (parts.hostname or "").encode("idna").decode("ascii").lower().rstrip(".")
        port = parts.port
    except (ValueError, UnicodeError):
        raise BlockedURL() from None
    if (parts.scheme not in ("http", "https") or not host or port == 0 or parts.username is not None
            or "%" in host or any(c in host for c in "/@?#\\")
            or host in ("localhost", "metadata", "metadata.google.internal", "metadata.azure.internal")
            or host.endswith((".localhost", ".local", ".internal"))):
        raise BlockedURL()
    return parts, host, port or (443 if parts.scheme == "https" else 80)


def _public(ip) -> bool:
    if ip.version == 6:
        if ip.ipv4_mapped:
            return _public(ip.ipv4_mapped)
        if ip not in _V6_PUBLIC:
            return False
    return (ip.is_global and not ip.is_multicast and not ip.is_reserved
            and not any(ip in net for net in _SPECIAL))


def _addresses(host, port, private=False):
    addresses = []
    for family, _, _, _, target in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM):
        if family not in (socket.AF_INET, socket.AF_INET6) or "%" in target[0]:
            raise BlockedURL()
        ip = ipaddress.ip_address(target[0])
        internal = private and str(ip) == host and any(ip in net for net in _PRIVATE)
        if not internal and not _public(ip):
            raise BlockedURL()
        addresses.append((family, ip))
    if not addresses:
        raise BlockedURL()
    return addresses


def _shutdown(sock):
    try:
        sock.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass


@contextmanager
def _exchange(parts, host, port, addresses, method, headers, body, deadline):
    # Não reutilizar o resolvedor do HTTPConnection nem repetir após o primeiro byte enviado.
    tls = parts.scheme == "https"
    conn = http.client.HTTPConnection(host, port)
    conn.default_port = 443 if tls else 80
    conn.auto_open = False
    sock = None
    timer = None
    try:
        for index, (family, ip) in enumerate(addresses):
            sock = socket.socket(family, socket.SOCK_STREAM)
            sock.settimeout(remaining(deadline))
            try:
                sock.connect((str(ip), port))
                break
            except OSError:
                sock.close()
                if index == len(addresses) - 1:
                    raise
        if ipaddress.ip_address(sock.getpeername()[0]) != ip:
            raise BlockedURL()
        if tls:
            context = ssl.create_default_context()
            sock.settimeout(remaining(deadline))
            sock = context.wrap_socket(sock, server_hostname=host)
        sock.settimeout(remaining(deadline))
        timer = threading.Timer(remaining(deadline), _shutdown, args=(sock,))
        timer.daemon = True
        timer.start()
        conn.sock = sock
        path = urllib.parse.quote(parts.path or "/", safe="/%:@!$&'()*+,;=-._~")
        if parts.query:
            path += "?" + urllib.parse.quote(parts.query, safe="/%?:@!$&'()*+,;=-._~")
        conn.request(method, path, body=body, headers=headers)
        with conn.getresponse() as response:
            yield response
    finally:
        if timer:
            timer.cancel()
        conn.close()
        if sock:
            sock.close()


@contextmanager
def open_request(request, timeout, *, evolution=None):
    deadline = time.monotonic() + timeout
    url = request.full_url
    method = request.get_method()
    headers = {k: v for k, v in request.header_items() if k.lower() not in
               ("host", "connection", "proxy-authorization", "transfer-encoding", "content-length")}
    for hop in range(6):
        parts, host, port = parse_url(url)
        private = False
        if evolution is not None:
            if method != "POST" or hop or not url.startswith(evolution.rstrip("/") + "/message/sendText/"):
                raise BlockedURL()
            base, base_host, base_port = parse_url(evolution)
            if base.query or base.fragment or (parts.scheme, host, port) != (base.scheme, base_host, base_port):
                raise BlockedURL()
            try:
                address = ipaddress.ip_address(host)
                private = any(address in net for net in _PRIVATE)
            except ValueError:
                pass
        if parts.scheme != "https" and not private and (
            method != "GET" or any(k.lower() in ("authorization", "apikey", "cookie") for k in headers)
        ):
            raise BlockedURL()
        if hop:
            from collection_budget import active
            if active.get():
                active.get().request()
        try:
            addresses = _addresses(host, port, private)
        except BlockedURL:
            if hop:
                raise BlockedRedirect() from None
            raise
        with _exchange(parts, host, port, addresses, method, headers, request.data, deadline) as response:
            if response.status in (301, 302, 303, 307, 308):
                location = response.headers.get("Location")
                if method != "GET" or request.data is not None or not location or hop == 5:
                    raise BlockedRedirect()
                try:
                    target = urllib.parse.urljoin(url, location)
                    new, new_host, new_port = parse_url(target)
                except ValueError:
                    raise BlockedRedirect() from None
                if parts.scheme == "https" and new.scheme != "https":
                    raise BlockedRedirect()
                if (parts.scheme, host, port) != (new.scheme, new_host, new_port):
                    headers = {k: v for k, v in headers.items() if k.lower() in ("accept", "user-agent")}
                url = target
                continue
            if not 200 <= response.status < 300:
                try:
                    detail = bounded_read(response, 16384, deadline)
                except (InvalidContent, OSError, http.client.HTTPException):
                    detail = b""
                raise urllib.error.HTTPError("", response.status, "HTTP", response.headers, io.BytesIO(detail))
            yield response
            return
