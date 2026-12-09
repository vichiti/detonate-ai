"""Tiny HTTP proxy that every browser connection goes through.

Why: the page-level request filter does not see redirects, and the browser
resolves DNS again after any check we do. This proxy decides at connect time:
it resolves the host once, refuses non-public addresses (unless host:port is
allowlisted), and then connects to exactly the address it checked.

Handles plain HTTP (absolute-form requests) and CONNECT tunnels (HTTPS, WSS).
"""

import asyncio
import socket
from urllib.parse import urlsplit, urlunsplit

from netguard import is_public

HEADER_TIMEOUT = 10
CONNECT_TIMEOUT = 10
HOP_BY_HOP = ("proxy-connection:", "connection:", "keep-alive:", "proxy-authorization:")


def split_host_port(authority, default_port):
    """'example.com:443' -> ('example.com', 443); '[::1]:80' -> ('::1', 80)."""
    parts = urlsplit("//" + authority)
    return (parts.hostname or "").lower(), parts.port or default_port


class EgressProxy:
    def __init__(self, allow, on_block):
        self.allow = allow          # {(host, port)} that may be private
        self.on_block = on_block    # callback(url, reason)
        self.server = None
        self.port = None

    async def start(self):
        self.server = await asyncio.start_server(self.handle, "127.0.0.1", 0)
        self.port = self.server.sockets[0].getsockname()[1]
        return self

    async def close(self):
        if self.server:
            self.server.close()

    async def decide(self, host, port):
        """Returns (block_reason, ip_to_connect)."""
        try:
            infos = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
        except socket.gaierror:
            return "dns_failed", None
        ips = [info[4][0] for info in infos]
        if not ips:
            return "dns_failed", None
        if (host, port) not in self.allow and not all(is_public(ip) for ip in ips):
            return "private_ip", None
        return None, ips[0]

    async def handle(self, client_reader, client_writer):
        try:
            head = await asyncio.wait_for(client_reader.readuntil(b"\r\n\r\n"), HEADER_TIMEOUT)
            lines = head.decode("latin-1").split("\r\n")
            method, target, version = lines[0].split(" ", 2)

            if method == "CONNECT":
                host, port = split_host_port(target, 443)
                shown_url = f"https://{host}:{port}"
            else:
                parts = urlsplit(target)
                if parts.scheme != "http" or not parts.hostname:
                    await self.reply(client_writer, 400, "bad_request")
                    return
                host, port = parts.hostname.lower(), parts.port or 80
                shown_url = target

            reason, ip = await self.decide(host, port)
            if reason:
                self.on_block(shown_url, reason)
                await self.reply(client_writer, 403, reason)
                return

            try:
                upstream_reader, upstream_writer = await asyncio.wait_for(
                    asyncio.open_connection(ip, port), CONNECT_TIMEOUT)
            except (OSError, TimeoutError):
                await self.reply(client_writer, 502, "connect_failed")
                return

            if method == "CONNECT":
                client_writer.write(b"HTTP/1.1 200 Connection Established\r\n\r\n")
            else:
                path = urlunsplit(("", "", parts.path or "/", parts.query, ""))
                headers = [line for line in lines[1:] if line and not line.lower().startswith(HOP_BY_HOP)]
                request = [f"{method} {path} {version}", *headers, "Connection: close", "", ""]
                upstream_writer.write("\r\n".join(request).encode("latin-1"))

            await asyncio.gather(
                self.pipe(client_reader, upstream_writer),
                self.pipe(upstream_reader, client_writer),
            )
        except (asyncio.IncompleteReadError, asyncio.LimitOverrunError, TimeoutError, ValueError):
            pass
        finally:
            client_writer.close()

    @staticmethod
    async def reply(writer, status, reason):
        text = {400: "Bad Request", 403: "Forbidden", 502: "Bad Gateway"}[status]
        writer.write(
            f"HTTP/1.1 {status} {text}\r\nX-Detonate-Blocked: {reason}\r\n"
            f"Content-Length: 0\r\nConnection: close\r\n\r\n".encode())
        await writer.drain()

    @staticmethod
    async def pipe(reader, writer):
        try:
            while data := await reader.read(65536):
                writer.write(data)
                await writer.drain()
        except (ConnectionError, OSError):
            pass
        finally:
            writer.close()
