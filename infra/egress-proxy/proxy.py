"""Small HTTP CONNECT proxy: DNS answers are checked and the chosen IP is pinned."""
import asyncio
import ipaddress
import socket
from urllib.parse import urlsplit

MAX_HEADER = 16 * 1024


async def resolve_public(host: str, port: int) -> str:
    loop = asyncio.get_running_loop()
    try:
        answers = await loop.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise ValueError("DNS lookup failed") from exc
    ips = {item[4][0] for item in answers}
    parsed = [ipaddress.ip_address(ip) for ip in ips]
    if not parsed or any(not ip.is_global for ip in parsed):
        raise ValueError("Destination must resolve only to public addresses")
    return sorted(ips)[0]


async def pipe(reader, writer):
    try:
        while data := await reader.read(65536):
            writer.write(data)
            await writer.drain()
    except (ConnectionError, asyncio.CancelledError):
        pass
    finally:
        try:
            writer.close()
        except Exception:
            pass


async def handle(client_reader, client_writer):
    remote_writer = None
    try:
        header = await asyncio.wait_for(client_reader.readuntil(b"\r\n\r\n"), 10)
        if len(header) > MAX_HEADER:
            raise ValueError("Request headers too large")
        lines = header.decode("latin1").split("\r\n")
        method, target, version = lines[0].split(" ", 2)
        if method.upper() == "CONNECT":
            host, _, port_text = target.rpartition(":")
            port = int(port_text)
            if port != 443:
                raise ValueError("Only HTTPS CONNECT is allowed")
            destination = await resolve_public(host.strip("[]"), port)
            remote_reader, remote_writer = await asyncio.wait_for(asyncio.open_connection(destination, port), 8)
            client_writer.write(b"HTTP/1.1 200 Connection established\r\n\r\n")
            await client_writer.drain()
            await asyncio.gather(pipe(client_reader, remote_writer), pipe(remote_reader, client_writer))
            return
        parsed = urlsplit(target)
        if parsed.scheme != "http" or not parsed.hostname:
            raise ValueError("Only absolute HTTP URLs are supported")
        port = parsed.port or 80
        if port != 80:
            raise ValueError("Only standard HTTP ports are allowed")
        destination = await resolve_public(parsed.hostname, port)
        remote_reader, remote_writer = await asyncio.wait_for(asyncio.open_connection(destination, port), 8)
        path = parsed.path or "/"
        if parsed.query:
            path += "?" + parsed.query
        kept = [line for line in lines[1:] if line and not line.lower().startswith(("proxy-", "connection:"))]
        remote_writer.write((f"{method} {path} {version}\r\n" + "\r\n".join(kept) + "\r\n\r\n").encode("latin1"))
        await remote_writer.drain()
        await asyncio.gather(pipe(client_reader, remote_writer), pipe(remote_reader, client_writer))
    except Exception as exc:
        message = str(exc).replace("\r", " ").replace("\n", " ")[:150]
        try:
            client_writer.write(f"HTTP/1.1 403 Forbidden\r\nContent-Length: {len(message)}\r\nConnection: close\r\n\r\n{message}".encode())
            await client_writer.drain()
        except Exception:
            pass
    finally:
        client_writer.close()
        if remote_writer:
            remote_writer.close()


async def main():
    server = await asyncio.start_server(handle, "0.0.0.0", 4750, limit=MAX_HEADER + 1)
    async with server:
        await server.serve_forever()


asyncio.run(main())
