"""The 02#2 egress checker on synthetic strace records, and the loopback model stand-in on loopback."""

from __future__ import annotations

import json
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE / "egress"))

import check_egress  # noqa: E402

MODEL = 43123
LOG = "POST /v1/chat/completions\n"
V4 = '1234 connect(7, {{sa_family=AF_INET, sin_port=htons({port}), sin_addr=inet_addr("{host}")}}, 16) = 0'
V6 = ('1234 connect(7, {{sa_family=AF_INET6, sin6_port=htons({port}), sin6_flowinfo=htonl(0), '
      'inet_pton(AF_INET6, "{host}", &sin6_addr), sin6_scope_id=0}}, 28) = 0')
UNIX = '1234 connect(5, {sa_family=AF_UNIX, sun_path="/run/user/1000/bus"}, 110) = -1 ENOENT'


def test_loopback_only_with_the_model_reached_passes():
    trace = "\n".join([V4.format(port=MODEL, host="127.0.0.1"), V6.format(port=9, host="::1"), UNIX])
    assert check_egress.judge(trace, MODEL, LOG) == []


def test_an_outside_ipv4_or_ipv6_destination_fails():
    for line in (V4.format(port=443, host="104.18.2.3"), V6.format(port=443, host="2606:4700::1"),
                 V4.format(port=53, host="8.8.8.8")):
        trace = V4.format(port=MODEL, host="127.0.0.1") + "\n" + line
        found = check_egress.judge(trace, MODEL, LOG)
        assert len(found) == 1 and "not loopback" in found[0], found


def test_an_ipv4_mapped_loopback_is_loopback_and_a_mapped_outside_address_is_not():
    ok = V6.format(port=MODEL, host="::ffff:127.0.0.1")
    assert check_egress.judge(ok, MODEL, LOG) == []
    bad = ok + "\n" + V6.format(port=443, host="::ffff:1.2.3.4")
    assert any("not loopback" in f for f in check_egress.judge(bad, MODEL, LOG))


def test_no_model_contact_or_no_chat_request_fails_the_positive_control():
    only_unix = UNIX
    found = check_egress.judge(only_unix, MODEL, LOG)
    assert any("never reached a model" in f for f in found)
    found = check_egress.judge(V4.format(port=MODEL, host="127.0.0.1"), MODEL, "GET /v1/models\n")
    assert any("no chat completion" in f for f in found)


def test_an_unreadable_connect_record_fails():
    trace = V4.format(port=MODEL, host="127.0.0.1") + "\n1234 connect(7, {sa_family=AF_INET, garbled}, 16) = 0"
    assert any("no readable address" in f or "unreadable" in f for f in check_egress.judge(trace, MODEL, LOG))


def test_the_loopback_model_answers_on_loopback_only(tmp_path):
    port_file, log = tmp_path / "port", tmp_path / "model.log"
    server = subprocess.Popen([sys.executable, "-I", str(HERE / "egress" / "loopback_model.py"),
                               "--port-file", str(port_file), "--log", str(log)])
    try:
        for _ in range(100):
            if port_file.exists() and port_file.read_text():
                break
            time.sleep(0.05)
        base = f"http://127.0.0.1:{port_file.read_text()}/v1"
        models = json.loads(urllib.request.urlopen(f"{base}/models", timeout=5).read())
        assert models["data"][0]["id"] == "deepseek-v4-pro"
        request = urllib.request.Request(f"{base}/chat/completions", data=b'{"stream":true}', method="POST",
                                         headers={"content-type": "application/json"})
        body = urllib.request.urlopen(request, timeout=5).read().decode()
        assert '"content": "egress-ok"' in body and body.endswith("data: [DONE]\n\n")
        time.sleep(0.1)
        assert "POST /v1/chat/completions" in log.read_text()
    finally:
        server.terminate()
        server.wait(timeout=5)
