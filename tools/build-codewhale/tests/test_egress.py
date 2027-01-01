"""The 02#2 egress checker on strace records in strace's own formats, the stand-in on loopback, the runner's guards."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parents[1]
EGRESS = HERE / "egress"
sys.path.insert(0, str(EGRESS))

import check_egress  # noqa: E402

PORT = 43123
LOG = "POST /v1/chat/completions\n"
PID = "1234"
V4 = '{pid} connect(7, {{sa_family=AF_INET, sin_port=htons({port}), sin_addr=inet_addr("{host}")}}, 16) = 0'
V4_UNFINISHED = ('{pid} connect(7, {{sa_family=AF_INET, sin_port=htons({port}), sin_addr=inet_addr("{host}")}}, 16'
                 ' <unfinished ...>')
RESUMED = "{pid} <... connect resumed>) = 0"
V6 = ('{pid} connect(7, {{sa_family=AF_INET6, sin6_port=htons({port}), sin6_flowinfo=htonl(0), '
      'inet_pton(AF_INET6, "{host}", &sin6_addr), sin6_scope_id=0}}, 28) = 0')
SENDTO = ('{pid} sendto(5, "\\x12\\x34", 2, 0, {{sa_family=AF_INET, sin_port=htons({port}), '
          'sin_addr=inet_addr("{host}")}}, 16) = -1 ENETUNREACH (Network is unreachable)')
SENDTO_CONNECTED = '{pid} sendto(5, "abc", 3, MSG_NOSIGNAL, NULL, 0) = 3'
SENDMSG = ('{pid} sendmsg(5, {{msg_name={{sa_family=AF_INET, sin_port=htons({port}), sin_addr=inet_addr("{host}")}}, '
           'msg_namelen=16, msg_iov=[{{iov_base="x", iov_len=1}}], msg_iovlen=1, msg_controllen=0, msg_flags=0}}, 0)'
           ' = -1 ENETUNREACH')
SENDMMSG = ('{pid} sendmmsg(5, [{{msg_hdr={{msg_name={{sa_family=AF_INET, sin_port=htons({port}), '
            'sin_addr=inet_addr("{host}")}}, msg_namelen=16, msg_iov=[{{iov_base="x", iov_len=1}}], msg_iovlen=1, '
            'msg_controllen=0, msg_flags=0}}, msg_len=0}}], 1, 0) = -1 ENETUNREACH')
UNIX = '{pid} connect(5, {{sa_family=AF_UNIX, sun_path="/run/user/1000/bus"}}, 110) = -1 ENOENT'
EXIT = "{pid} +++ exited with {code} +++"


def trace(*lines: str, code: int = 0) -> str:
    """A record whose first line is the model contact (so the traced command's pid is PID) and which ends with
    its exit."""
    body = [V4.format(pid=PID, port=PORT, host="127.0.0.1"), *lines, EXIT.format(pid=PID, code=code)]
    return "\n".join(body)


def kinds(found):
    return sorted({kind for kind, _ in found})


def test_a_clean_run_passes():
    assert check_egress.judge(trace(UNIX.format(pid=PID), SENDTO_CONNECTED.format(pid=PID)), PORT, LOG) == []


@pytest.mark.parametrize("line", [
    V4.format(pid="1235", port=443, host="104.18.2.3"),
    V4.format(pid="1235", port=53, host="8.8.8.8"),
    V6.format(pid="1235", port=443, host="2606:4700::1"),
    V6.format(pid="1235", port=9, host="::1"),
    V4.format(pid="1235", port=9, host="127.0.0.2"),
    V6.format(pid="1235", port=443, host="::ffff:1.2.3.4"),
    V4_UNFINISHED.format(pid="1235", port=443, host="1.2.3.4"),
    SENDTO.format(pid="1235", port=53, host="192.0.2.1"),
    SENDMSG.format(pid="1235", port=53, host="192.0.2.1"),
    SENDMMSG.format(pid="1235", port=53, host="192.0.2.1"),
])
def test_any_destination_other_than_127_0_0_1_is_egress(line):
    found = check_egress.judge(trace(line), PORT, LOG)
    assert kinds(found) == ["egress"], found


def test_an_ipv4_mapped_127_0_0_1_is_127_0_0_1():
    assert check_egress.judge(trace(V6.format(pid=PID, port=9, host="::ffff:127.0.0.1")), PORT, LOG) == []


def test_an_unfinished_connect_is_judged_by_its_address_and_the_resumed_line_is_skipped():
    lines = (V4_UNFINISHED.format(pid="1235", port=9, host="127.0.0.1"), RESUMED.format(pid="1235"))
    assert check_egress.judge(trace(*lines), PORT, LOG) == []


@pytest.mark.parametrize("line, kind", [
    ("1235 connect(7, {sa_family=AF_INET, garbled}, 16) = 0", "unreadable"),
    ("1235 connect(7, 0x7ffd, 16) = -1 EFAULT", "unreadable"),
    ('1235 connect(7, {sa_family=AF_INET, sin_port=htons(9), sin_addr=inet_addr("999.1.1.1")}, 16) = 0', "unreadable"),
    ("1235 io_uring_setup(8, {flags=0, sq_thread_cpu=0}) = 9", "io_uring"),
])
def test_unusable_evidence_fails_closed(line, kind):
    assert kind in kinds(check_egress.judge(trace(line), PORT, LOG))


def test_an_empty_record_or_one_without_exit_records_or_with_a_killed_process_is_incomplete():
    assert kinds(check_egress.judge("", PORT, LOG)) == ["incomplete"]
    # strace -qq suppresses the exit records: such a trace is refused, never passed.
    no_exit = V4.format(pid=PID, port=PORT, host="127.0.0.1")
    assert "incomplete" in kinds(check_egress.judge(no_exit, PORT, LOG))
    killed = trace("1235 +++ killed by SIGKILL +++")
    assert "incomplete" in kinds(check_egress.judge(killed, PORT, LOG))


def test_a_worker_thread_first_in_the_record_does_not_decide_completeness():
    # The leader is not necessarily the first traced line; exit codes are the caller's to check.
    record = "\n".join([V4.format(pid="101", port=PORT, host="127.0.0.1"), "101 +++ exited with 0 +++",
                        "100 +++ exited with 1 +++"])
    assert check_egress.judge(record, PORT, LOG) == []


def test_the_runner_uses_one_q_so_strace_keeps_exit_records():
    text = (EGRESS / "run_exec_egress.sh").read_text()
    assert "strace -f -q -e" in text and "-qq" not in text.replace("-qq ", "") and "strace -f -qq" not in text


def test_the_reply_token_is_not_in_any_prompt_the_runner_sends():
    text = (EGRESS / "run_exec_egress.sh").read_text()
    prompt = text.split('exec "', 1)[1].split('"', 1)[0]
    assert "loopback-7f3a91" not in prompt and 'grep -q "loopback-7f3a91"' in text


def test_no_model_contact_or_no_chat_request_fails_the_positive_control():
    only_unix = "\n".join([UNIX.format(pid=PID), EXIT.format(pid=PID, code=0)])
    assert "no_contact" in kinds(check_egress.judge(only_unix, PORT, LOG))
    assert "no_chat" in kinds(check_egress.judge(trace(), PORT, "GET /v1/models\n"))


def _cli(tmp_path, text, log=LOG, *extra):
    t, m = tmp_path / "t.trace", tmp_path / "m.log"
    t.write_text(text)
    m.write_text(log)
    return check_egress.main(["--trace", str(t), "--model-port", str(PORT), "--model-log", str(m), *extra])


def test_the_negative_control_passes_only_on_egress_to_the_named_address_with_model_contact(tmp_path):
    bad = (V4.format(pid="1235", port=9, host="192.0.2.1"), SENDTO.format(pid="1235", port=9, host="192.0.2.1"))
    assert _cli(tmp_path, trace(*bad), LOG, "--expect-egress-to", "192.0.2.1") == 0
    # Not as expected: a checker that merely exits nonzero for another reason must not satisfy the control.
    assert _cli(tmp_path, trace(), LOG, "--expect-egress-to", "192.0.2.1") == 1
    no_contact = "\n".join([*bad, EXIT.format(pid="1235", code=0)])
    assert _cli(tmp_path, no_contact, LOG, "--expect-egress-to", "192.0.2.1") == 1
    assert _cli(tmp_path, trace(*bad, "1235 connect(7, {sa_family=AF_INET, x}, 16) = 0"), LOG,
                "--expect-egress-to", "192.0.2.1") == 1
    assert _cli(tmp_path, trace(V4.format(pid="1235", port=9, host="198.51.100.1")), LOG,
                "--expect-egress-to", "192.0.2.1") == 1


def test_the_loopback_model_answers_on_loopback_only(tmp_path):
    port_file, log = tmp_path / "port", tmp_path / "model.log"
    server = subprocess.Popen([sys.executable, "-I", str(EGRESS / "loopback_model.py"),
                               "--port-file", str(port_file), "--log", str(log)])
    try:
        for _ in range(100):
            if port_file.exists() and port_file.read_text():
                break
            time.sleep(0.05)
        base = f"http://127.0.0.1:{port_file.read_text()}/v1"
        models = json.loads(urllib.request.urlopen(f"{base}/models", timeout=5).read())
        assert [m["id"] for m in models["data"]] == ["deepseek-v4-pro", "egress-model"]
        request = urllib.request.Request(f"{base}/chat/completions", data=b'{"stream":true}', method="POST",
                                         headers={"content-type": "application/json"})
        body = urllib.request.urlopen(request, timeout=5).read().decode()
        assert '"content": "loopback-7f3a91"' in body and body.endswith("data: [DONE]\n\n")
        time.sleep(0.1)
        assert "POST /v1/chat/completions" in log.read_text()
    finally:
        server.terminate()
        server.wait(timeout=5)


def _runner(tmp_path, path_dirs, **env):
    sentinel = subprocess.Popen(["sleep", "30"])  # same process group as this test
    try:
        result = subprocess.run(["bash", str(EGRESS / "run_exec_egress.sh")], capture_output=True, text=True,
                                timeout=30, env={"PATH": os.pathsep.join(path_dirs), "TMPDIR": str(tmp_path), **env})
        assert sentinel.poll() is None, "the runner signalled a process it did not start"
        return result
    finally:
        sentinel.kill()
        sentinel.wait()


def _bin_dir(tmp_path, *names):
    """A PATH directory with links to the named real tools only (so strace can be absent)."""
    d = tmp_path / "bin"
    d.mkdir(exist_ok=True)
    for name in names:
        real = subprocess.run(["bash", "-c", f"command -v {name}"], capture_output=True, text=True).stdout.strip()
        if real.startswith("/") and not (d / name).is_symlink():
            (d / name).symlink_to(real)
    return str(d)


BASICS = ("bash", "mktemp", "rm", "cat", "sleep", "dirname", "realpath", "python3", "kill", "timeout", "grep",
          "find", "id", "env", "mkdir", "test", "seq")


def test_the_runner_refuses_without_strace_and_leaves_no_work_dir(tmp_path):
    result = _runner(tmp_path, [_bin_dir(tmp_path, *BASICS)], CODEWHALE_BIN=str(tmp_path / "missing"))
    assert result.returncode != 0
    assert "strace is not installed" in result.stdout + result.stderr
    assert not list(tmp_path.glob("egress.*")), "the work dir was left behind"


def test_the_runner_refuses_a_missing_binary(tmp_path):
    fake = tmp_path / "fakebin"
    fake.mkdir()
    (fake / "strace").write_text("#!/bin/sh\nexit 0\n")
    (fake / "strace").chmod(0o755)
    result = _runner(tmp_path, [str(fake), _bin_dir(tmp_path, *BASICS)], CODEWHALE_BIN=str(tmp_path / "missing"))
    assert result.returncode != 0
    assert "codewhale binary" in result.stdout + result.stderr
    assert not list(tmp_path.glob("egress.*"))


def _fakes(tmp_path, unshare_exit):
    fake = tmp_path / "fakebin"
    fake.mkdir(exist_ok=True)
    for name, body in (("strace", "exit 0"), ("unshare", f"exit {unshare_exit}"), ("codewhale", "exit 0")):
        (fake / name).write_text(f"#!/bin/sh\n{body}\n")
        (fake / name).chmod(0o755)
    return fake


def test_an_inherited_namespace_flag_is_ignored_and_a_failed_namespace_stops_the_runner(tmp_path):
    fake = _fakes(tmp_path, 1)
    for env in ({}, {"EGRESS_IN_NETNS": "1", "EGRESS_UID": "0"}):
        result = _runner(tmp_path, [str(fake), _bin_dir(tmp_path, *BASICS, "readlink", "awk")],
                         CODEWHALE_BIN=str(fake / "codewhale"), **env)
        assert result.returncode != 0
        output = result.stdout + result.stderr
        assert "network namespace" in output, output
        assert not list(tmp_path.glob("egress.*"))


def test_the_inner_half_refuses_when_it_cannot_prove_a_fresh_namespace(tmp_path):
    fake = _fakes(tmp_path, 1)
    sentinel = subprocess.Popen(["sleep", "30"])
    try:
        result = subprocess.run(
            ["bash", str(EGRESS / "run_exec_egress.sh"), "--inner", "net:[4026531840]"], capture_output=True,
            text=True, timeout=30,
            env={"PATH": os.pathsep.join([str(fake), _bin_dir(tmp_path, *BASICS, "readlink", "awk", "ip")]),
                 "TMPDIR": str(tmp_path), "CODEWHALE_BIN": str(fake / "codewhale")})
        assert sentinel.poll() is None
    finally:
        sentinel.kill()
        sentinel.wait()
    assert result.returncode != 0
    assert any(text in result.stdout for text in ("namespace", "interfaces other than lo", "cannot list")), result.stdout
    assert not list(tmp_path.glob("egress.*"))


def test_the_container_image_is_the_official_ubuntu_pinned_by_digest_with_a_non_root_user():
    text = (EGRESS / "Dockerfile").read_text()
    froms = [line for line in text.splitlines() if line.startswith("FROM ")]
    assert froms == ["FROM ubuntu@sha256:541f4bc68ba6724c7bbf055e3f8e9fd1be134f690a5521a22e7904249ed82f09"]
    assert "USER 10001:10001" in text and "curl" not in text and "wget" not in text


def test_the_preflight_runs_the_container_hardened_and_without_mounts():
    text = (EGRESS / "container_preflight.sh").read_text()
    run = text[text.index("docker run"):text.index("<<'PROBE'")]
    for flag in ("--network none", "--read-only", "--cap-drop ALL", "--security-opt no-new-privileges",
                 "--user 10001:10001", "--tmpfs /tmp:rw,size=16m"):
        assert flag in run, flag
    for forbidden in ("--privileged", "--cap-add", "-v ", "--volume", "--mount", "docker.sock", "--network host",
                      "seccomp=unconfined", "--pid", "--userns"):
        assert forbidden not in run, forbidden


def test_the_container_egress_run_uses_the_preflight_flags_and_a_scoped_context():
    host = (EGRESS / "run_container_egress.sh").read_text()
    pre = (EGRESS / "container_preflight.sh").read_text()
    hardened = host[host.index("hardened=("):host.index(")", host.index("hardened=("))]
    for flag in ("--network none", "--read-only", "--cap-drop ALL", "--security-opt no-new-privileges",
                 "--user 10001:10001", "--tmpfs /tmp:rw,"):
        assert flag in hardened and flag in pre, flag
    runs = [line for line in host.splitlines() if "docker run " in line]
    assert runs and all('"${hardened[@]}"' in line for line in runs), runs
    assert "timeout 900" in runs[-1] and 'ldd_exit" -ne 0' in host and "not a dynamic executable" in host
    docker_lines = "\n".join(line for line in host.splitlines()
                             if line.startswith(("docker ", "  ", "missing=")) or "$(docker " in line)
    for forbidden in ("--privileged", "--cap-add", " -v ", "--volume", "--mount", "docker.sock", "--network host",
                      "seccomp=unconfined"):
        assert forbidden not in docker_lines, forbidden
    assert "sudo" not in host and "unshare" not in host
    copies = [line for line in host.splitlines() if line.startswith("cp ")]
    assert copies == ['cp "$bin" "$ctx/codewhale"',
                      'cp "$here/check_egress.py" "$here/loopback_model.py" "$here/container_egress.sh" "$ctx/"']


def test_the_inner_script_proves_isolation_without_touching_interfaces():
    inner = (EGRESS / "container_egress.sh").read_text()
    assert "ip link set" not in inner and "sudo" not in inner and "unshare" not in inner
    proof = inner.index("isolation proved")
    for check in ('"$inner_ns" != "$EGRESS_HOST_NS"', "interfaces other than lo are up", "IPv4 routes",
                  "IPv6 routes", "runs as root"):
        assert inner.index(check) < proof, check
    assert inner.index("isolation proved") < inner.index("loopback_model.py\" --port-file")


def test_the_sealed_exec_environment_matches_the_green_exec_harness():
    inner = (EGRESS / "container_egress.sh").read_text()
    sealed = inner[inner.index("sealed=("):inner.index("RUST_LOG=warn)")]
    for part in ('DEEPSEEK_BASE_URL="http://127.0.0.1:$port"', 'CODEWHALE_BASE_URL="http://127.0.0.1:$port"',
                 'DEEPSEEK_MODEL="egress-model"', 'CODEWHALE_MODEL="egress-model"', "XDG_CONFIG_HOME=",
                 'DEEPSEEK_API_KEY="synthetic-egress-key"', "env -i"):
        assert part in sealed, part
    assert "/v1" not in sealed and "--workspace" in inner and "--no-project-config exec" in inner


def test_a_failed_exec_is_diagnosed_judged_and_still_fails():
    inner = (EGRESS / "container_egress.sh").read_text()
    failed = inner[inner.index('if [ "$exec_exit" -ne 0 ]'):inner.index('\nfi\n', inner.index('if [ "$exec_exit" -ne 0 ]'))]
    assert "sanitize" in failed and "doctor" in failed and 'check "$work/run.trace" || true' in failed
    assert failed.rstrip().endswith('fail "codewhale exec failed before a reply, so this is no egress proof"')
    assert "s/synthetic-egress-key/[synthetic key]/g" in inner


def test_the_run_image_carries_the_system_trust_store_and_the_run_checks_it():
    # run 53181500906: reqwest's rustls-platform-verifier found no system CA and the route preflight failed
    host = (EGRESS / "run_container_egress.sh").read_text()
    inner = (EGRESS / "container_egress.sh").read_text()
    install = next(line for line in host.splitlines() if "apt-get install" in line)
    assert "ca-certificates" in install.split() and "--no-install-recommends" in install
    check = inner.index("[ -s /etc/ssl/certs/ca-certificates.crt ] || fail")
    assert inner.index("isolation proved") < check < inner.index("loopback_model.py\" --port-file")
    assert "SSL_CERT" not in inner and "danger" not in inner.lower() and "insecure" not in inner.lower()


def test_sanitize_never_aborts_the_diagnosis_under_pipefail():
    inner = (EGRESS / "container_egress.sh").read_text()
    line = next(line for line in inner.splitlines() if line.startswith("sanitize()"))
    assert "head -c 20000 || true" in line
