"""Shared asyncio lifecycle. Signal ownership stays with the service process."""

import asyncio
import os
import signal
import socket
from contextlib import nullcontext

import uvicorn

from .api import control
from .manager import Manager


class Server(uvicorn.Server):
    def capture_signals(self):
        return nullcontext()


def shutdown_event():
    event = asyncio.Event()
    loop = asyncio.get_running_loop()

    def handle(*args):
        loop.call_soon_threadsafe(event.set)

    for s in (
        signal.SIGINT,
        signal.SIGTERM,
        getattr(signal, "SIGBREAK", signal.SIGINT),
    ):
        signal.signal(s, handle)
    return event


async def start(app, host, port):
    sock = socket.socket()
    try:
        if os.name == "nt":
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        else:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind((host, port))
        sock.listen(128)
        sock.setblocking(False)
        server = Server(
            uvicorn.Config(
                app,
                access_log=False,
                proxy_headers=False,
                ws="none",
                loop="asyncio",
                http="h11",
                limit_concurrency=96,
                log_level="warning",
                lifespan="off",
                timeout_graceful_shutdown=3,
            )
        )
        task = asyncio.create_task(server.serve(sockets=[sock]))
        while not server.started:
            if task.done():
                await task
                raise OSError("START_FAILED")
            await asyncio.sleep(0.01)
        return server, task
    except BaseException:
        sock.close()
        raise


async def terminate(pair):
    if pair:
        server, task = pair
        server.should_exit = True
        await task


async def core_service(paths):
    event = shutdown_event()
    m = Manager(
        paths.root / "core", paths.key, paths.snapshot, (paths.admin, paths.control)
    )
    server = None
    try:
        server = await start(control(m), "127.0.0.1", paths.control)
        while not event.is_set():
            if m.fatal or server[1].done():
                raise RuntimeError("CORE_FATAL")
            await asyncio.sleep(0.2)
    finally:
        await terminate(server)
        await asyncio.to_thread(m.close)
