import socket
import time

import pytest
from harness import Node

from bch_mining_stack.config import Apply, Command
from bch_mining_stack.manager import Manager


def port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def wait(predicate, timeout=6):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if predicate():
            return
        time.sleep(0.04)
    raise AssertionError("timeout")


@pytest.fixture
def node():
    with Node() as n:
        yield n


@pytest.fixture
def cfg(node):
    return dict(
        network="mainnet",
        rpc=dict(port=node.port, username="fake", password="dummy-xyz"),
        stratum=dict(
            host="127.0.0.1",
            port=port(),
            min_difficulty=1e-12,
            initial_difficulty=1e-12,
        ),
        jobs=dict(tip_poll_s=0.25),
    )


@pytest.fixture
def manager(tmp_path):
    m = Manager(tmp_path, b"abcd", tmp_path / "runtime_status.json")
    yield m
    m.close()


def run(m, kind="apply", request_id="first", cfg=None):
    p = dict(request_id=request_id, expected_revision=m.revision)
    body = Apply(**p, candidate_config=cfg) if cfg else Command(**p)
    op = m.enqueue(kind, body)

    def read():
        return m.operation(op["operation_id"])

    wait(lambda: read()["state"] not in ("QUEUED", "RUNNING"))
    return read()
