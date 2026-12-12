# SPDX-FileCopyrightText: 2026 BIND 9 WSL 1 fork contributors
# SPDX-License-Identifier: MPL-2.0

"""Check dig's UDP and TCP behavior against a synthetic loopback DNS server."""

import argparse
import socket
import struct
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path


ANSWER = "192.0.2.41"


def make_reply(query, *, truncated=False):
    flags = 0x8380 if truncated else 0x8180
    header = struct.pack("!HHHHH", flags, 1, int(not truncated), 0, 0)
    response = query[:2] + header + query[12:]
    if not truncated:
        response += struct.pack("!HHHIH", 0xC00C, 1, 1, 30, 4)
        response += socket.inet_aton(ANSWER)
    return response


def serve_udp(listener, *, truncated=False):
    query, source = listener.recvfrom(512)
    listener.sendto(make_reply(query, truncated=truncated), source)


def serve_tcp(listener):
    connection, _ = listener.accept()
    with connection, connection.makefile("rb") as stream:
        connection.settimeout(5)
        (size,) = struct.unpack("!H", stream.read(2))
        response = make_reply(stream.read(size))
        connection.sendall(struct.pack("!H", len(response)) + response)


def serve_queries(udp, tcp):
    serve_udp(udp)
    serve_tcp(tcp)
    serve_udp(udp, truncated=True)
    serve_tcp(tcp)


def query(executable, port, *options):
    return subprocess.run(
        [
            executable,
            "-r",
            "@127.0.0.1",
            "-p",
            str(port),
            "wsl1-dig.test.",
            "A",
            "+noedns",
            "+time=2",
            "+tries=1",
            *options,
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        timeout=10,
        check=False,
    )


def require_answer(result, transport):
    expected = (ANSWER, "status: NOERROR", f"({transport})")
    if result.returncode != 0 or any(marker not in result.stdout for marker in expected):
        raise RuntimeError(
            f"Expected a DNS answer over {transport}, got exit {result.returncode}\n"
            f"{result.stdout}"
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dig", type=Path, help="path to the dig executable")
    executable = parser.parse_args().dig.absolute()

    with socket.socket() as tcp, socket.socket(type=socket.SOCK_DGRAM) as udp:
        tcp.bind(("127.0.0.1", 0))
        address = tcp.getsockname()
        udp.bind(address)
        tcp.listen()
        tcp.settimeout(5)
        udp.settimeout(5)
        with ThreadPoolExecutor(max_workers=1) as pool:
            server = pool.submit(serve_queries, udp, tcp)
            require_answer(query(executable, address[1], "+notcp", "+ignore"), "UDP")
            require_answer(query(executable, address[1], "+tcp"), "TCP")
            result = query(executable, address[1])
            require_answer(result, "TCP")
            if "Truncated, retrying in TCP mode." not in result.stdout:
                raise RuntimeError(f"Expected a UDP-to-TCP retry\n{result.stdout}")
            server.result()

    with socket.socket() as closed_endpoint:
        closed_endpoint.bind(("127.0.0.1", 0))
        result = query(executable, closed_endpoint.getsockname()[1], "+tcp")
        if result.returncode <= 0 or "connection refused" not in result.stdout.lower():
            raise RuntimeError(f"Expected a normal connection-refused error\n{result.stdout}")

    print("Passed UDP, forced TCP, UDP-to-TCP retry, and connection-refused checks.")


if __name__ == "__main__":
    main()
