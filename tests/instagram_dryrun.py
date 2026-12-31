#!/usr/bin/env python3
"""Local dry-run for files/Instagram with no outbound network.

Uses the real test username `imsotrapped` and synthetic passwords only.
Run from the htk repository root:

    python3 tests/instagram_dryrun.py

The script:
  * blocks Python socket connections and DNS lookups;
  * replaces requests with an in-memory stub;
  * runs from a temporary directory so database/ and __pycache__ are not
    written into the repository;
  * exercises PasswordManager, Browser, and the Instagram CLI parser.
"""

import importlib.util
import os
import shutil
import socket
import sys
import tempfile
import types
from pathlib import Path

sys.dont_write_bytecode = True

USERNAME = "imsotrapped"
SYNTHETIC_PASSWORDS = [
    "dryrun-not-a-real-password-1",
    "dryrun-not-a-real-password-2",
    "",
]

network_attempts = []


class NetworkBlocked(RuntimeError):
    pass


def block_network(*args, **kwargs):
    network_attempts.append((args, kwargs))
    raise NetworkBlocked("outbound network disabled by instagram_dryrun.py")


socket.socket.connect = block_network
socket.socket.connect_ex = block_network
socket.create_connection = block_network
socket.getaddrinfo = block_network


class FakeCookies(dict):
    def get_dict(self):
        return dict(self)


class FakeResponse:
    def __init__(self, json_data=None, cookies=None):
        self._json = json_data or {}
        self.cookies = FakeCookies(cookies or {})
        self.status_code = 200
        self.text = ""

    def json(self):
        return self._json


class FakeSession:
    instances = []

    def __init__(self):
        self.headers = {}
        self.proxies = {}
        self.cookies = FakeCookies({
            "csrftoken": "dryrun-csrf-token",
            "rur": "dryrun-rur",
        })
        self.requests = []
        FakeSession.instances.append(self)

    def get(self, url, **kwargs):
        self.requests.append(("GET", url, {}))
        return FakeResponse(cookies={"csrftoken": "dryrun-csrf-token"})

    def post(self, url, data=None, **kwargs):
        self.requests.append(("POST", url, dict(data or {})))
        return FakeResponse(json_data={
            "authenticated": False,
            "user": True,
            "message": "dryrun",
        })

    def close(self):
        pass


def fake_get(url, **kwargs):
    raise NetworkBlocked("requests.get blocked: {}".format(url))


# Force the Instagram code to use the in-memory session stub.
fake_requests = types.ModuleType("requests")
fake_requests.Session = FakeSession
fake_requests.get = fake_get
sys.modules["requests"] = fake_requests


class _Fore:
    def __getattr__(self, name):
        return ""


colorama = types.ModuleType("colorama")
colorama.Fore = _Fore()
sys.modules["colorama"] = colorama


class _BeautifulSoup:
    pass


bs4 = types.ModuleType("bs4")
bs4.BeautifulSoup = _BeautifulSoup
sys.modules["bs4"] = bs4


class FakeDisplay:
    def __init__(self):
        self.messages = []

    def info(self, message):
        self.messages.append(message)


class FakeProxy:
    addr = {
        "http": "http://127.0.0.1:9",
        "https": "http://127.0.0.1:9",
    }


def find_repo_root():
    candidates = [
        Path(os.environ["HTK_ROOT"]) if os.environ.get("HTK_ROOT") else None,
        Path.cwd(),
        Path(__file__).resolve().parent.parent,
    ]

    for candidate in candidates:
        if candidate is None:
            continue

        root = candidate.resolve()
        if (root / "files" / "Instagram" / "instagram.py").is_file():
            return root

    raise SystemExit(
        "Run this from the htk repository root or set HTK_ROOT. "
        "Could not find files/Instagram/instagram.py."
    )


def main():
    repo_root = find_repo_root()
    ig_root = repo_root / "files" / "Instagram"
    sys.path.insert(0, str(ig_root))

    tmp_dir = Path(tempfile.mkdtemp(prefix="htk-instagram-dryrun-"))
    original_cwd = Path.cwd()

    try:
        os.chdir(str(tmp_dir))
        passlist = tmp_dir / "synthetic-passwords.txt"
        passlist.write_text(
            "\n".join(SYNTHETIC_PASSWORDS) + "\n",
            encoding="utf-8",
        )

        from lib.browser import Browser
        from lib.const import response_codes
        from lib.password_manager import PasswordManager

        display = FakeDisplay()
        manager = PasswordManager(USERNAME, str(passlist), 10, display)
        manager.start()

        assert manager.is_read is True
        assert manager.passlist == SYNTHETIC_PASSWORDS[:2], manager.passlist
        assert manager.list_size == 2
        manager.list_remove(SYNTHETIC_PASSWORDS[0])
        assert manager.attempts == 1
        assert manager.passlist == [SYNTHETIC_PASSWORDS[1]]

        browser = Browser(USERNAME, SYNTHETIC_PASSWORDS[0], FakeProxy())
        browser.attempt()
        assert browser.is_attempted is True
        assert browser.is_found is False
        assert browser.is_active is False

        session = FakeSession.instances[-1]
        assert [request[0] for request in session.requests] == ["GET", "POST"]
        posted = session.requests[1][2]
        assert posted["username"] == USERNAME
        assert posted["password"] == SYNTHETIC_PASSWORDS[0]

        assert browser.check_response({"authenticated": True}) == response_codes["succeed"]
        assert browser.check_response({"message": "checkpoint_required"}) == response_codes["succeed"]
        assert browser.check_response({"message": "checkpoint", "status": "fail"}) == response_codes["locked"]
        assert browser.check_response({"errors": ["dryrun"]}) == response_codes["locked"]
        assert browser.check_response({}) == response_codes["failed"]

        spec = importlib.util.spec_from_file_location(
            "dryrun_instagram", str(ig_root / "instagram.py")
        )
        instagram = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(instagram)

        assert instagram.valid_int("0") == 0
        assert instagram.valid_int("3") == 3

        original_argv = sys.argv
        try:
            sys.argv = [
                "instagram.py",
                USERNAME,
                str(passlist),
                "-m",
                "3",
                "-nc",
            ]
            parsed = instagram.args()
        finally:
            sys.argv = original_argv

        assert parsed.username == USERNAME
        assert parsed.mode == 3
        assert parsed.color is True

        assert network_attempts == [], network_attempts

        print("PASS username:", USERNAME)
        print("PASS PasswordManager loaded synthetic passwords:", manager.passlist)
        print("PASS Browser attempt used in-memory GET/POST stub")
        print("PASS Instagram CLI parser accepted username and mode")
        print("PASS outbound network calls blocked: 0 attempted")
    finally:
        os.chdir(str(original_cwd))
        shutil.rmtree(str(tmp_dir), ignore_errors=True)


if __name__ == "__main__":
    main()
