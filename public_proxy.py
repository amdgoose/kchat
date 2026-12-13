"""Networkless browsers reach the public Web only through this Unix socket proxy.
Resolve once, reject nonpublic addresses, connect to the validated IP (no DNS rebinding).
"""

import ipaddress
import select
import socket
import socketserver
import threading
import time
from urllib.parse import urlsplit

LIMIT = threading.BoundedSemaphore(32)


def public_addresses(host, port):
    if not isinstance(port, int) or not 1 <= port <= 65535:
        raise ValueError('Invalid public port')
    try:
        results = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror as error:
        raise ValueError('Public destination could not be resolved') from error
    if not results or any(not ipaddress.ip_address(r[4][0]).is_global for r in results):
        raise ValueError('Nonpublic address')
    return results


class Handler(socketserver.BaseRequestHandler):
    def handle(self):
        if not LIMIT.acquire(blocking=False):
            return
        upstream = None
        try:
            self.request.settimeout(10)
            header = b''
            while b'\r\n\r\n' not in header:
                part = self.request.recv(4096)
                if not part:
                    return
                header += part
                if len(header) > 32768:
                    raise ValueError('Header too large')
            head, body = header.split(b'\r\n\r\n', 1)
            lines = head.decode('iso-8859-1').split('\r\n')
            method, target, version = lines[0].split(' ', 2)
            url = urlsplit('https://' + target if method == 'CONNECT' else target)
            if url.username or url.password or not url.hostname:
                raise ValueError('Invalid destination')
            if method != 'CONNECT' and url.scheme != 'http':
                raise ValueError('Invalid scheme')
            port = url.port or (443 if method == 'CONNECT' else 80)
            for family, kind, proto, _, addr in public_addresses(url.hostname, port):
                try:
                    upstream = socket.socket(family, kind, proto)
                    upstream.settimeout(10)
                    upstream.connect(addr)
                    break
                except OSError:
                    if upstream:
                        upstream.close()
                    upstream = None
            if upstream is None:
                raise OSError('Connection failed')
            if method == 'CONNECT':
                self.request.sendall(b'HTTP/1.1 200 Connection Established\r\n\r\n')
            else:
                path = (url.path or '/') + ('?' + url.query if url.query else '')
                headers = [
                    line
                    for line in lines[1:]
                    if line.split(':', 1)[0].lower()
                    not in ('host', 'proxy-authorization', 'proxy-connection', 'connection')
                ]
                upstream.sendall(
                    (
                        method
                        + ' '
                        + path
                        + ' '
                        + version
                        + '\r\nHost: '
                        + url.netloc
                        + '\r\nConnection: close\r\n'
                        + '\r\n'.join(headers)
                        + '\r\n\r\n'
                    ).encode('iso-8859-1')
                )
            if body:
                upstream.sendall(body)
            deadline = time.monotonic() + 90
            total = 0
            while time.monotonic() < deadline:
                ready, _, _ = select.select([self.request, upstream], [], [], 10)
                if not ready:
                    continue
                for source in ready:
                    data = source.recv(65536)
                    if not data:
                        return
                    total += len(data)
                    if total > 25 * 1024 * 1024:
                        return
                    (upstream if source is self.request else self.request).sendall(data)
        except Exception:
            try:
                self.request.sendall(b'HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\n\r\n')
            except OSError:
                pass
        finally:
            if upstream:
                upstream.close()
            LIMIT.release()


class Server(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True
