"""Pure-Python tests (no Django needed) for the new hardening helpers."""
import os
import socket
import struct
import subprocess
import sys
import threading

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "elimu"))

from cryptography.fernet import Fernet  # noqa: E402
import crypto  # noqa: E402
from filescan import has_active_pdf_content  # noqa: E402
from malware import MalwareFound, ScanUnavailable, clamd_instream  # noqa: E402
from netutils import ip_in, parse_networks, real_ip  # noqa: E402

TRUSTED = parse_networks(["10.0.0.5", "127.0.0.1"])


# ---- trusted-proxy client IP ----------------------------------------------------------------
def test_xff_ignored_when_peer_is_not_a_trusted_proxy():
    assert real_ip("203.0.113.9", "1.2.3.4", TRUSTED) == "203.0.113.9"  # attacker cannot spoof


def test_xff_used_when_peer_is_trusted_proxy():
    assert real_ip("10.0.0.5", "198.51.100.7", TRUSTED) == "198.51.100.7"


def test_spoofed_leftmost_hop_is_ignored():
    # client sent "9.9.9.9"; nginx appended the real address
    assert real_ip("10.0.0.5", "9.9.9.9, 198.51.100.7", TRUSTED) == "198.51.100.7"


def test_chain_of_trusted_proxies_is_skipped():
    assert real_ip("10.0.0.5", "198.51.100.7, 10.0.0.5", TRUSTED) == "198.51.100.7"


def test_malformed_header_falls_back_to_peer():
    assert real_ip("10.0.0.5", "not-an-ip", TRUSTED) == "10.0.0.5"


def test_cidr_allowlist():
    nets = parse_networks(["196.201.214.0/24"])
    assert ip_in("196.201.214.200", nets) and not ip_in("8.8.8.8", nets) and not ip_in("garbage", nets)
    assert not ip_in("196.201.214.200", [])  # an empty allowlist matches nothing


# ---- PDF active content ----------------------------------------------------------------------
@pytest.mark.parametrize("bad", [b"/JavaScript (alert(1))", b"/JS (x)", b"/OpenAction 5 0 R", b"/Launch", b"/EmbeddedFile"])
def test_active_pdf_content_detected(bad):
    assert has_active_pdf_content(b"%PDF-1.4\n1 0 obj << " + bad + b" >> endobj")


def test_plain_pdf_passes():
    assert not has_active_pdf_content(b"%PDF-1.4\n1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj /JSON-like")


# ---- clamd protocol (against a fake scanner) --------------------------------------------------
def _fake_clamd(reply):
    srv = socket.socket(); srv.bind(("127.0.0.1", 0)); srv.listen(1)
    got = {}

    def run():
        conn, _ = srv.accept()
        buf = b""
        while not buf.startswith(b"zINSTREAM\0"):
            buf += conn.recv(4096)
        buf = buf[len(b"zINSTREAM\0"):]
        payload = b""
        while True:
            while len(buf) < 4:
                buf += conn.recv(4096)
            n = struct.unpack("!I", buf[:4])[0]; buf = buf[4:]
            if n == 0:
                break
            while len(buf) < n:
                buf += conn.recv(4096)
            payload += buf[:n]; buf = buf[n:]
        got["payload"] = payload
        conn.sendall(reply); conn.close(); srv.close()

    t = threading.Thread(target=run, daemon=True); t.start()
    return srv.getsockname()[1], got, t


def test_clamd_clean_file():
    port, got, t = _fake_clamd(b"stream: OK\0")
    assert clamd_instream([b"hello " * 5000], "127.0.0.1", port) == "OK"
    t.join(2)
    assert got["payload"] == b"hello " * 5000  # every byte was streamed


def test_clamd_infected_file_raises():
    port, _, _ = _fake_clamd(b"stream: Eicar-Test-Signature FOUND\0")
    with pytest.raises(MalwareFound) as e:
        clamd_instream([b"X5O!"], "127.0.0.1", port)
    assert "Eicar" in e.value.signature


def test_clamd_unreachable_fails_closed():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close()
    with pytest.raises(ScanUnavailable):
        clamd_instream([b"x"], "127.0.0.1", port, timeout=1)


def test_clamd_garbage_reply_fails_closed():
    port, _, _ = _fake_clamd(b"stream: ERROR\0")
    with pytest.raises(ScanUnavailable):
        clamd_instream([b"x"], "127.0.0.1", port)


# ---- field encryption --------------------------------------------------------------------------
def test_encrypt_roundtrip_and_ciphertext_differs():
    k = [Fernet.generate_key().decode()]
    c = crypto.encrypt("+254712345678", k)
    assert c.startswith("enc1:") and "254712345678" not in c
    assert crypto.decrypt(c, k) == "+254712345678"
    assert crypto.encrypt(c, k) == c  # never double-encrypts


def test_blank_and_legacy_plaintext_pass_through():
    k = [Fernet.generate_key().decode()]
    assert crypto.encrypt("", k) == "" and crypto.decrypt("", k) == ""
    assert crypto.decrypt("UPI-123", k) == "UPI-123"


def test_key_rotation_old_data_still_readable():
    old, new = Fernet.generate_key().decode(), Fernet.generate_key().decode()
    c = crypto.encrypt("secret", [old])
    assert crypto.decrypt(c, [new, old]) == "secret"
    rotated = crypto.rotate(c, [new, old])
    assert crypto.decrypt(rotated, [new]) == "secret"


def test_wrong_key_raises():
    c = crypto.encrypt("secret", [Fernet.generate_key().decode()])
    with pytest.raises(RuntimeError):
        crypto.decrypt(c, [Fernet.generate_key().decode()])


def test_no_keys_refuses_to_store():
    with pytest.raises(RuntimeError):
        crypto.encrypt("x", [])


# ---- frontend escaping (runs the page's own esc()/clean() in Node) ----------------------------
def test_frontend_esc_and_clean():
    import re
    html = open(os.path.join(os.path.dirname(__file__), "..", "frontend", "index.html"), encoding="utf-8").read()
    esc = re.search(r"const esc = .*?;\n", html).group(0)
    clean = re.search(r"const clean = .*?;\n", html).group(0)
    name_re = re.search(r"const NAME_RE = .*?;\n", html).group(0)
    js = esc + clean + name_re + """
    const out = [esc('<img src=x onerror=alert(1)>'), esc(`"'&`), clean('<b>x</b>"\\'`&'), NAME_RE.test('Wanjiru Njeri'), NAME_RE.test('<script>')];
    console.log(JSON.stringify(out));"""
    res = subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout.strip()
    import json
    a, b, c, ok, bad = json.loads(res)
    assert "<" not in a and ">" not in a and "&lt;img" in a
    assert b == "&quot;&#39;&amp;"
    assert not any(ch in c for ch in "<>\"'`&")
    assert ok is True and bad is False


def test_frontend_has_no_unpinned_cdn_or_latest():
    html = open(os.path.join(os.path.dirname(__file__), "..", "frontend", "index.html"), encoding="utf-8").read()
    assert "@latest" not in html
    import re
    for src in re.findall(r'<script src="(https://[^"]+)"', html):
        assert re.search(r"[@/]\d+\.\d+", src), f"unpinned: {src}"
