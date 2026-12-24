"""Unit and integration tests for SSH Terminal (app-19) in OPENAI_MOCK_MODE."""
import os

os.environ["OPENAI_MOCK_MODE"] = "true"

from fastapi.testclient import TestClient

from app.ai_modules.ssh_terminal.session_mgr import (
    _get_state,
    get_terminal_snapshot,
    process_remote_data,
    read_user_log_file,
    update_logging_config,
)
from app.core.config import get_settings
from app.main import app


def _admin_headers(client: TestClient) -> dict[str, str]:
    settings = get_settings()
    resp = client.post(
        "/api/auth/login",
        json={"username": settings.ADMIN_USERNAME, "password": settings.ADMIN_PASSWORD},
    )
    assert resp.status_code == 200, resp.text
    token = resp.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_remote_stream_filter_displays_only_matches_and_logs_rest_to_file():
    """Verify remote incoming data is filtered BEFORE display and unmatched lines are written to file."""
    user_id = 99919
    st = _get_state(user_id)
    with st.lock:
        st.output.clear()
        st.pending_line_buf = ""
        st.log_filename = None
        st.log_files_mem.clear()
        st.matched_lines = 0
        st.filtered_out_lines = 0
        st.total_logged_lines = 0

    update_logging_config(
        user_id,
        logging_enabled=True,
        log_mode="filter",
        filter_pattern="ERROR|CRITICAL",
    )

    # Simulate raw remote SSH stream arriving in chunks (including partial line split across chunks)
    process_remote_data(st, "INFO server booted\nDEBUG cache warmed\nERR")
    process_remote_data(st, "OR db connection timeout\nINFO healthcheck ok\nCRITICAL disk 99%\n")

    snap = get_terminal_snapshot(user_id)
    # Screen output must contain ONLY matching lines
    assert "ERROR db connection timeout\n" in snap["output"]
    assert "CRITICAL disk 99%\n" in snap["output"]
    assert "INFO server booted" not in snap["output"]
    assert "DEBUG cache warmed" not in snap["output"]
    assert "INFO healthcheck ok" not in snap["output"]
    assert snap["matched_lines"] == 2
    assert snap["filtered_out_lines"] == 3
    assert snap["total_logged_lines"] == 5
    assert snap["log_filename"] and snap["log_filename"].startswith("session_log_")

    # Saved log file must contain ALL incoming remote lines regardless of screen filtering
    saved = read_user_log_file(user_id)
    assert "INFO server booted\n" in saved["content"]
    assert "DEBUG cache warmed\n" in saved["content"]
    assert "INFO healthcheck ok\n" in saved["content"]
    assert "ERROR db connection timeout\n" in saved["content"]
    assert "CRITICAL disk 99%\n" in saved["content"]

    # Incremental log_cursor / log_delta for local sshlog/ sync
    snap0 = get_terminal_snapshot(user_id, log_cursor=0)
    assert snap0["next_log_cursor"] == 5
    assert "INFO server booted\n" in snap0["log_delta"]
    assert "CRITICAL disk 99%\n" in snap0["log_delta"]
    snap_end = get_terminal_snapshot(user_id, log_cursor=snap0["next_log_cursor"])
    assert snap_end["log_delta"] == ""


def test_login_shell_banner_and_prompts_always_displayed_in_filter_mode():
    """Even when Filter 보기 is active, login shell banner and shell prompts must always be shown."""
    user_id = 99920
    st = _get_state(user_id)
    with st.lock:
        st.output.clear()
        st.pending_line_buf = ""
        st.log_filename = None
        st.log_files_mem.clear()
        st.matched_lines = 0
        st.filtered_out_lines = 0
        st.total_logged_lines = 0
        st.username = "ops"
        st.login_banner_active = True

    update_logging_config(
        user_id,
        logging_enabled=True,
        log_mode="filter",
        filter_pattern="ERROR",
    )

    # 1. Login banner + initial shell prompt arrive right after login
    process_remote_data(st, "Welcome to Ubuntu 24.04 LTS\nLast login: Tue Dec 16\nops@prod:~$ ", flush_partial=True)
    # 2. User types a command; remote echoes it along with normal + matching output
    with st.lock:
        st.recent_inputs.append("cat app.log")
    process_remote_data(st, "cat app.log\nINFO normal line\nERROR disk full\nops@prod:~/logs$ ", flush_partial=True)

    snap = get_terminal_snapshot(user_id)
    assert "Welcome to Ubuntu 24.04 LTS\n" in snap["output"]
    assert "ops@prod:~$ " in snap["output"]
    assert "cat app.log\n" in snap["output"]
    assert "ERROR disk full\n" in snap["output"]
    assert "ops@prod:~/logs$ " in snap["output"]
    # Non-matching log line is still excluded from screen, while ALL lines are saved to the log file
    assert "INFO normal line" not in snap["output"]
    saved = read_user_log_file(user_id)
    assert "Welcome to Ubuntu 24.04 LTS\n" in saved["content"]
    assert "ops@prod:~$ " in saved["content"]
    assert "INFO normal line\n" in saved["content"]
    assert "ERROR disk full\n" in saved["content"]


def test_single_key_raw_data_sends_without_newline():
    """Verify single-key mode sends raw bytes directly without appending newline."""
    from app.ai_modules.ssh_terminal.session_mgr import send_terminal_input

    class _FakeChannel:
        closed = False

        def __init__(self) -> None:
            self.sent: list[bytes] = []

        def sendall(self, data: bytes) -> None:
            self.sent.append(data)

    user_id = 99921
    st = _get_state(user_id)
    fake_ch = _FakeChannel()
    with st.lock:
        st.channel = fake_ch

    try:
        send_terminal_input(user_id, raw_data="y")
        send_terminal_input(user_id, raw_data="\x1b[A")
        send_terminal_input(user_id, command="ls -la")
        assert fake_ch.sent == [b"y", b"\x1b[A", b"ls -la\n"]
    finally:
        with st.lock:
            st.channel = None


def test_log_file_auto_rotates_at_limit_on_line_boundary(monkeypatch):
    """Verify log files rotate when exceeding limit (1MB in prod) without splitting lines."""
    from app.ai_modules.ssh_terminal import session_mgr

    monkeypatch.setattr(session_mgr, "MAX_LOG_FILE_BYTES", 60)

    user_id = 99922
    st = _get_state(user_id)
    with st.lock:
        st.output.clear()
        st.pending_line_buf = ""
        st.log_filename = None
        st.log_files_mem.clear()
        st.log_chunks.clear()
        st.matched_lines = 0
        st.filtered_out_lines = 0
        st.total_logged_lines = 0

    update_logging_config(user_id, logging_enabled=True, log_mode="all", filter_pattern="")

    # Each line is 25 bytes -> 2 lines (50B) fit in part001, next 2 lines (50B) in part002, etc.
    sample_lines = [f"LINE-{i:02d} 0123456789abcdef\n" for i in range(1, 6)]
    process_remote_data(st, "".join(sample_lines))

    snap = get_terminal_snapshot(user_id, log_cursor=0)
    entries = snap["log_entries"]
    assert len(entries) == 3
    assert entries[0]["filename"].endswith("_part001.log")
    assert entries[1]["filename"].endswith("_part002.log")
    assert entries[2]["filename"].endswith("_part003.log")

    # Every rotated file must stay within limit and end on a complete line boundary
    combined = ""
    for entry in entries:
        disk = read_user_log_file(user_id, entry["filename"])
        assert disk["size_bytes"] <= 60
        assert disk["content"].endswith("\n")
        assert disk["content"] == entry["delta"]
        combined += disk["content"]

    assert combined == "".join(sample_lines)
    # Verify ZERO log files were written to backend server disk
    from pathlib import Path
    server_log_dir = Path(__file__).resolve().parents[1] / "service_dbs" / "ssh_terminal_logs"
    assert not server_log_dir.exists()


def test_trigger_memory_logging_zero_disk_until_hit_and_respects_line_limit():
    """Verify trigger mode keeps logs in memory with zero disk writes until trigger fires, dumping last N lines."""
    user_id = 99923
    st = _get_state(user_id)
    with st.lock:
        st.output.clear()
        st.pending_line_buf = ""
        st.log_filename = None
        st.log_files_mem.clear()
        st.log_chunks.clear()
        st.matched_lines = 0
        st.filtered_out_lines = 0
        st.total_logged_lines = 0
        st.trigger_hit_count = 0
        st.login_banner_active = False

    # Configure memory-only ring buffer of 3 lines, trigger on "CRASH"
    update_logging_config(
        user_id,
        logging_enabled=True,
        log_mode="trigger",
        filter_pattern="CRASH",
        trigger_buffer_lines=3,
        trigger_output_screen=True,
        trigger_save_disk=True,
    )

    # 1. Send 5 normal lines -> NO disk file created, NO screen output, ring holds last 3 lines
    process_remote_data(st, "L1\nL2\nL3\nL4\nL5\n")
    snap_before = get_terminal_snapshot(user_id, log_cursor=0)
    assert snap_before["log_filename"] is None
    assert snap_before["trigger_hit_count"] == 0
    assert snap_before["filter_hit_count"] == 0
    assert snap_before["memory_buffered_lines"] == 3
    assert snap_before["output"] == ""

    # 2. Send a trigger line -> dumps only the last 3 lines (L4, L5, CRASH!) to screen & disk
    process_remote_data(st, "FATAL CRASH detected\n")
    snap_after = get_terminal_snapshot(user_id, log_cursor=0)
    assert snap_after["trigger_hit_count"] == 1
    assert snap_after["filter_hit_count"] == 1
    assert snap_after["log_filename"] and snap_after["log_filename"].startswith("trigger_log_")
    assert "L3\n" not in snap_after["output"]
    assert "L4\n" in snap_after["output"]
    assert "L5\n" in snap_after["output"]
    assert "FATAL CRASH detected\n" in snap_after["output"]

    saved = read_user_log_file(user_id, snap_after["log_filename"])
    assert "L3\n" not in saved["content"]
    assert "L4\n" in saved["content"]
    assert "L5\n" in saved["content"]
    assert "FATAL CRASH detected\n" in saved["content"]


def test_ssh_terminal_api_profiles_logging_and_ai_auto_script():
    with TestClient(app) as client:
        headers = _admin_headers(client)

        # 1. Init
        init_res = client.post("/api/ai-apps/app-19/run", json={"action": "init"}, headers=headers)
        assert init_res.status_code == 200, init_res.text
        body = init_res.json()["result"]
        assert "profiles" in body
        assert "terminal" in body

        # 2. Save profile (password is never persisted)
        save_res = client.post(
            "/api/ai-apps/app-19/run",
            json={
                "action": "save_profile",
                "name": "테스트서버",
                "host": "10.0.0.5",
                "port": 2222,
                "username": "ops",
                "logging_enabled": True,
                "log_mode": "filter",
                "filter_pattern": "ERROR|WARN",
            },
            headers=headers,
        )
        assert save_res.status_code == 200, save_res.text
        saved_profile = save_res.json()["result"]["saved"]
        assert saved_profile["host"] == "10.0.0.5"
        assert saved_profile["port"] == 2222
        assert "password" not in saved_profile

        # 3. Dynamic logging config update (invalid regex rejected with 400)
        bad_regex = client.post(
            "/api/ai-apps/app-19/run",
            json={
                "action": "update_logging",
                "logging_enabled": True,
                "log_mode": "filter",
                "filter_pattern": "[invalid(",
            },
            headers=headers,
        )
        assert bad_regex.status_code == 400

        ok_log = client.post(
            "/api/ai-apps/app-19/run",
            json={
                "action": "update_logging",
                "logging_enabled": True,
                "log_mode": "filter",
                "filter_pattern": "ERROR|WARN",
            },
            headers=headers,
        )
        assert ok_log.status_code == 200, ok_log.text
        assert ok_log.json()["result"]["terminal"]["log_mode"] == "filter"

        # 4. AI filter command generation from natural-language example
        flt_res = client.post(
            "/api/ai-apps/app-19/run",
            json={
                "action": "generate_filter",
                "description": "#으로 시작하고, VISUAL 글자가 있는 Line만 출력",
            },
            headers=headers,
        )
        assert flt_res.status_code == 200, flt_res.text
        flt_data = flt_res.json()["result"]
        assert flt_data["regex"] == r"^\#.*VISUAL" or flt_data["regex"] == "^#.*VISUAL"
        assert "grep -E" in flt_data["command"]
        import re as _re

        compiled = _re.compile(flt_data["regex"])
        assert compiled.search("# 12:00 VISUAL frame ok")
        assert not compiled.search("# 12:00 AUDIO frame ok")
        assert not compiled.search("INFO VISUAL frame ok")

        # 5. Delete profile cleanup
        del_res = client.post(
            "/api/ai-apps/app-19/run",
            json={"action": "delete_profile", "profile_id": saved_profile["id"]},
            headers=headers,
        )
        assert del_res.status_code == 200


def test_ssh_terminal_session_mgr_helpers_and_connect_lifecycle(monkeypatch):
    import time
    import pytest
    from app.ai_modules.ssh_terminal import session_mgr

    # Prompt & echo detection edge cases
    assert session_mgr._is_login_shell_prompt("") is False
    assert session_mgr._is_login_shell_prompt("ops@host:~$ ", "ops") is True
    assert session_mgr._is_login_shell_prompt("[ops@custom-box] >", "ops") is True
    assert session_mgr._is_login_shell_prompt("just a normal log line", "ops") is False

    from collections import deque
    recent = deque(["", "ls -la"])
    assert session_mgr._is_user_command_echo("   ", recent, "ops") is False
    assert session_mgr._is_user_command_echo("ops@host:~$ ls -la", recent, "ops") is True
    assert session_mgr._is_user_command_echo("ls -la", recent, "ops") is False

    assert session_mgr._compile_filter("") is None
    with pytest.raises(ValueError):
        session_mgr._compile_filter("[unclosed(")

    # _connect_paramiko with fake paramiko module (no real network)
    class _FakeTransport:
        def __init__(self):
            self.keepalive = None

        def set_keepalive(self, val):
            self.keepalive = val

    class _FakeSSHClient:
        def __init__(self, fail_msg=None):
            self.closed = False
            self.fail_msg = fail_msg
            self.transport = _FakeTransport()
            self.policy = None

        def load_system_host_keys(self):
            pass

        def set_missing_host_key_policy(self, p):
            self.policy = p

        def connect(self, **kwargs):
            if self.fail_msg:
                raise RuntimeError(self.fail_msg)

        def get_transport(self):
            return self.transport

        def close(self):
            self.closed = True

    class _FakeParamiko:
        def __init__(self, fail_msg=None):
            self.fail_msg = fail_msg

        def SSHClient(self):
            return _FakeSSHClient(self.fail_msg)

        def AutoAddPolicy(self):
            return "auto"

        def RejectPolicy(self):
            return "reject"

    monkeypatch.setattr(session_mgr, "paramiko", _FakeParamiko())
    cl = session_mgr._connect_paramiko("10.0.0.1", 22, "ops", "pw", trust_new_host_key=True)
    assert cl.policy == "auto"
    assert cl.transport.keepalive == 15

    monkeypatch.setattr(session_mgr, "paramiko", _FakeParamiko("Server not found in known_hosts"))
    with pytest.raises(RuntimeError, match="known_hosts"):
        session_mgr._connect_paramiko("10.0.0.1", 22, "ops", "pw", trust_new_host_key=False)

    monkeypatch.setattr(session_mgr, "paramiko", None)
    with pytest.raises(RuntimeError, match="paramiko"):
        session_mgr._connect_paramiko("10.0.0.1", 22, "ops", "pw")

    # start_terminal + reader thread + send + clear + stop (fully fake channel)
    class _FakeChannel:
        def __init__(self, chunks):
            self._chunks = list(chunks)
            self.closed = False
            self.sent = []

        def settimeout(self, t):
            pass

        def recv(self, n):
            if not self._chunks:
                return b""
            item = self._chunks.pop(0)
            if isinstance(item, Exception):
                raise item
            return item

        def sendall(self, data):
            self.sent.append(data)

        def close(self):
            self.closed = True

    class _ConnectedClient:
        def __init__(self):
            self.ch = _FakeChannel([b"Welcome\nops@srv:~$ ", TimeoutError(), b""])

        def invoke_shell(self, **kwargs):
            return self.ch

        def close(self):
            pass

    monkeypatch.setattr(session_mgr, "_connect_paramiko", lambda *a, **kw: _ConnectedClient())
    uid = 99955
    with pytest.raises(ValueError):
        session_mgr.start_terminal(uid, host="10.0.0.1", port=22, username="ops", password="pw", logging_enabled=True, log_mode="filter", filter_pattern="")

    snap = session_mgr.start_terminal(
        uid,
        host="10.0.0.1",
        port=22,
        username="ops",
        password="pw",
        logging_enabled=True,
        log_mode="all",
    )
    assert "ops@10.0.0.1:22" in snap["status"] or snap["status"] == "터미널 연결 종료"
    time.sleep(0.15)
    # Also test clear & stop & disconnected send error & FileNotFoundError
    cleared = session_mgr.clear_terminal_output(uid)
    assert cleared["output"] == ""
    session_mgr.stop_terminal(uid)
    with pytest.raises(RuntimeError):
        session_mgr.send_terminal_input(uid, "whoami")
    with pytest.raises(FileNotFoundError):
        session_mgr.read_user_log_file(uid, "missing_file.log")


def test_ssh_terminal_handler_branches_and_non_mock_ai(monkeypatch):
    from app.ai_modules.ssh_terminal import handler as ssh_handler
    from app.ai_modules.ssh_terminal import session_mgr
    from app.core.config import get_settings

    # _strip_code_fences & _mock_generate_filter variants
    assert ssh_handler._strip_code_fences("```json\n{\"a\":1}\n```") == '{"a":1}'
    assert ssh_handler._strip_code_fences("plain") == "plain"
    assert ssh_handler._mock_generate_filter("#으로 시작").get("regex") == "^#"
    assert "ERROR|WARN" in ssh_handler._mock_generate_filter("ERROR 또는 WARN").get("regex")
    assert "START.*END" in ssh_handler._mock_generate_filter("START 그리고 END").get("regex")
    assert "TIMEOUT" in ssh_handler._mock_generate_filter("TIMEOUT만 출력").get("regex")
    assert "ERROR|WARN|FAIL" in ssh_handler._mock_generate_filter("그냥 로그").get("regex")

    with TestClient(app) as client:
        headers = _admin_headers(client)

        # save_profile validation & update existing
        assert client.post("/api/ai-apps/app-19/run", json={"action": "save_profile", "name": "", "host": "", "username": ""}, headers=headers).status_code == 400
        assert client.post("/api/ai-apps/app-19/run", json={"action": "save_profile", "name": "p1", "host": "h", "username": "u", "port": 70000}, headers=headers).status_code == 400
        p1 = client.post("/api/ai-apps/app-19/run", json={"action": "save_profile", "name": "upd-srv", "host": "1.1.1.1", "username": "u1"}, headers=headers)
        assert p1.status_code == 200
        p2 = client.post("/api/ai-apps/app-19/run", json={"action": "save_profile", "name": "upd-srv", "host": "2.2.2.2", "username": "u2"}, headers=headers)
        assert p2.status_code == 200 and p2.json()["result"]["saved"]["host"] == "2.2.2.2"
        client.post("/api/ai-apps/app-19/run", json={"action": "delete_profile", "profile_id": p2.json()["result"]["saved"]["id"]}, headers=headers)

        # term_connect validation + mocked success/error
        assert client.post("/api/ai-apps/app-19/run", json={"action": "term_connect", "host": "", "username": "", "password": ""}, headers=headers).status_code == 400
        monkeypatch.setattr(ssh_handler, "start_terminal", lambda *a, **kw: {"connected": True, "status": "ok"})
        assert client.post("/api/ai-apps/app-19/run", json={"action": "term_connect", "host": "1.1.1.1", "username": "u", "password": "pw"}, headers=headers).status_code == 200
        monkeypatch.setattr(ssh_handler, "start_terminal", lambda *a, **kw: (_ for _ in ()).throw(ValueError("bad filter")))
        assert client.post("/api/ai-apps/app-19/run", json={"action": "term_connect", "host": "1.1.1.1", "username": "u", "password": "pw"}, headers=headers).status_code == 400
        monkeypatch.setattr(ssh_handler, "start_terminal", lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("conn refused")))
        assert client.post("/api/ai-apps/app-19/run", json={"action": "term_connect", "host": "1.1.1.1", "username": "u", "password": "pw"}, headers=headers).status_code == 400

        # term_send / poll / clear / disconnect / download_log 404 / unknown action
        assert client.post("/api/ai-apps/app-19/run", json={"action": "term_send", "command": "ls"}, headers=headers).status_code == 400
        assert client.post("/api/ai-apps/app-19/run", json={"action": "term_poll", "log_cursor": 0}, headers=headers).status_code == 200
        assert client.post("/api/ai-apps/app-19/run", json={"action": "term_clear"}, headers=headers).status_code == 200
        assert client.post("/api/ai-apps/app-19/run", json={"action": "term_disconnect", "log_cursor": 0}, headers=headers).status_code == 200
        assert client.post("/api/ai-apps/app-19/run", json={"action": "download_log", "filename": "nope.log"}, headers=headers).status_code == 404
        assert client.post("/api/ai-apps/app-19/run", json={"action": "generate_filter", "description": ""}, headers=headers).status_code == 400
        assert client.post("/api/ai-apps/app-19/run", json={"action": "invalid_act"}, headers=headers).status_code == 400

        # Non-mock AI generate_filter (fake client, zero real API calls)
        class _FakeAi:
            provider = "openai"
            default_model = "fake"
            _mock_mode = False

            def __init__(self, reply):
                self.reply = reply

            async def chat_completion(self, **kwargs):
                return self.reply

        fake_settings = get_settings().model_copy(update={"OPENAI_MOCK_MODE": False})
        monkeypatch.setattr(ssh_handler, "get_settings", lambda: fake_settings)
        monkeypatch.setattr(ssh_handler, "get_openai_client", lambda: _FakeAi('```json\n{"regex":"^ERR","command":"grep -E \'^ERR\'","explanation":"ERR 줄"}\n```'))
        r_ai = client.post("/api/ai-apps/app-19/run", json={"action": "generate_filter", "description": "ERR로 시작"}, headers=headers)
        assert r_ai.status_code == 200 and r_ai.json()["result"]["regex"] == "^ERR"

        monkeypatch.setattr(ssh_handler, "get_openai_client", lambda: _FakeAi('{"regex":"","command":"","explanation":""}'))
        assert client.post("/api/ai-apps/app-19/run", json={"action": "generate_filter", "description": "bad"}, headers=headers).status_code == 502


def test_ssh_session_mgr_connect_reader_and_trigger_edge_cases(monkeypatch):
    """Cover _connect_paramiko, start_terminal reader thread, ctrl-c send, and trigger prompt/echo branches."""
    import time
    import types
    import pytest
    from app.ai_modules.ssh_terminal import session_mgr as sm

    # 1. paramiko unavailable
    monkeypatch.setattr(sm, "paramiko", None)
    assert sm.is_paramiko_available() is False
    with pytest.raises(RuntimeError, match="paramiko"):
        sm._connect_paramiko("10.0.0.1", 22, "ops", "pw")

    # 2. Fake paramiko: known_hosts rejection and trust_new_host_key success
    class _FakeTransport:
        def __init__(self):
            self.keepalive = None

        def set_keepalive(self, sec):
            self.keepalive = sec

    class _FakeChannel:
        def __init__(self, chunks):
            self._chunks = list(chunks)
            self.closed = False
            self.sent = []
            self.timeout = None

        def settimeout(self, t):
            self.timeout = t

        def recv(self, _n):
            if not self._chunks:
                return b""
            nxt = self._chunks.pop(0)
            if isinstance(nxt, Exception):
                raise nxt
            return nxt

        def sendall(self, data):
            self.sent.append(data)

        def close(self):
            self.closed = True

    class _FakeSSHClient:
        fail_msg = None
        channel_chunks = [b"Welcome\nops@srv:~$ ", TimeoutError(), b"ERR boom\n", b""]

        def __init__(self):
            self.policy = None
            self.transport = _FakeTransport()
            self.closed = False

        def load_system_host_keys(self):
            pass

        def set_missing_host_key_policy(self, policy):
            self.policy = policy

        def connect(self, **_kwargs):
            if self.fail_msg:
                raise RuntimeError(self.fail_msg)

        def get_transport(self):
            return self.transport

        def invoke_shell(self, **_kwargs):
            return _FakeChannel(self.channel_chunks)

        def close(self):
            self.closed = True

    fake_paramiko = types.SimpleNamespace(
        SSHClient=_FakeSSHClient,
        AutoAddPolicy=lambda: "auto",
        RejectPolicy=lambda: "reject",
    )
    monkeypatch.setattr(sm, "paramiko", fake_paramiko)
    assert sm.is_paramiko_available() is True

    _FakeSSHClient.fail_msg = "Server not found in known_hosts"
    with pytest.raises(RuntimeError, match="known_hosts"):
        sm._connect_paramiko("10.0.0.1", 22, "ops", "pw", trust_new_host_key=False)

    _FakeSSHClient.fail_msg = "auth failed"
    with pytest.raises(RuntimeError, match="auth failed"):
        sm._connect_paramiko("10.0.0.1", 22, "ops", "pw", trust_new_host_key=True)

    _FakeSSHClient.fail_msg = None
    uid = 99988
    with pytest.raises(ValueError, match="필터 설정"):
        sm.start_terminal(uid, host="10.0.0.1", port=22, username="ops", password="pw", logging_enabled=True, log_mode="filter", filter_pattern="")

    # Start terminal with fake channel and wait briefly for reader thread to finish
    snap = sm.start_terminal(
        uid,
        host="10.0.0.1",
        port=22,
        username="ops",
        password="pw",
        trust_new_host_key=True,
        logging_enabled=True,
        log_mode="all",
    )
    assert "접속됨" in snap["status"] or "종료" in snap["status"]
    deadline = time.monotonic() + 2.0
    while time.monotonic() < deadline:
        cur = sm.get_terminal_snapshot(uid)
        if not cur["connected"]:
            break
        time.sleep(0.05)
    after = sm.get_terminal_snapshot(uid)
    assert "Welcome" in after["output"] and "ERR boom" in after["output"]
    assert sm.list_user_log_files(uid)

    # Trigger mode with prompt & single-key echo & ctrl-c send
    st = sm._get_state(uid)
    fake_ch = _FakeChannel([])
    with st.lock:
        st.channel = fake_ch
        st.recent_single_keys.append("x")
        st.username = "ops"
        st.login_banner_active = True
    sm.update_logging_config(uid, logging_enabled=True, log_mode="trigger", filter_pattern="BOOM")
    sm.process_remote_data(st, "ops@srv:~$ ", flush_partial=True)
    sm.process_remote_data(st, "x", flush_partial=True)
    sm.send_terminal_input(uid, raw_ctrl_c=True)
    assert fake_ch.sent == [b"\x03"]
    sm.clear_terminal_output(uid)
    sm.stop_terminal(uid)

