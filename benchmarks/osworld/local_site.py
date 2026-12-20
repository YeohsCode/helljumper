"""Connect a single OSWorld site on the Mac to the disposable Ubuntu guest."""

import json
import os
import socket
import urllib.request
from contextlib import contextmanager

if __package__:
    from .docker_boot import docker
else:
    from docker_boot import docker

SITES = {"052": "travelhubpro", "068": "dinogame", "101": "glbviewer"}


@contextmanager
def local_site(key, port):
    if key not in SITES or not 1024 <= port <= 65535:
        raise ValueError("Expected a supported site task and unprivileged port")
    suffix = f"localhost:{port}"
    os.environ["WEBSITE_HOST_SUFFIX"] = suffix
    os.environ["NO_PROXY"] = "127.0.0.1,localhost,.localhost"
    # Chrome resolves *.localhost internally. macOS getaddrinfo does not.
    hostname = f"{SITES[key]}.localhost"
    original = socket.getaddrinfo

    def resolve(host, *args, **kwargs):
        return original("127.0.0.1" if host == hostname else host, *args, **kwargs)

    socket.getaddrinfo = resolve
    try:
        yield
    finally:
        socket.getaddrinfo = original


def forward_site(env, key, port, *, native=False):
    """Use QEMU user networking. Neither proxy listens on a public interface."""
    if type(port) is not int or not 1024 <= port <= 65535:
        raise ValueError("Invalid local site port")
    conf = f"""
pid /tmp/hj-nginx.pid;
error_log /tmp/hj-nginx.log;
events {{ worker_connections 128; }}
http {{
    access_log off;
    server {{
        listen 127.0.0.1:{port};
        location / {{
            proxy_set_header Host $http_host;
            proxy_pass http://host.docker.internal:{port};
        }}
    }}
}}
"""
    if not native:
        docker(
            "exec",
            env.provider.container,
            "sh",
            "-c",
            'printf "%s" "$1" >/tmp/helljumper.conf && nginx -c /tmp/helljumper.conf',
            "helljumper",
            conf,
        )
    env.setup_controller.launch(
        [
            "socat",
            f"TCP-LISTEN:{port},bind=127.0.0.1,reuseaddr,fork",
            f"TCP:20.20.20.1:{port}",
        ]
    )
    command = [
        "curl",
        "--retry",
        "2",
        "--retry-connrefused",
        "--max-time",
        "8",
        "-sI",
        "-o",
        "/dev/null",
        "-w",
        "%{http_code}",
        f"http://127.0.0.1:{port}/",
        "-H",
        f"Host: {SITES[key]}.localhost:{port}",
    ]
    request = urllib.request.Request(
        f"http://127.0.0.1:{env.server_port}/execute",
        data=json.dumps({"command": command}).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=45) as response:
        probe = json.load(response)
    if probe.get("returncode") != 0 or probe["output"].strip() != "200":
        raise RuntimeError("Ubuntu could not reach the local OSWorld site")
