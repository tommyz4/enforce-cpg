"""Tests for the optional SFTP source (Task 7). Everything here uses a fake
in-process SFTP double -- NEVER a real network connection, per project
policy on live game hosts (see enforce_cpg.remote module docstring)."""

import sys

import pytest

from enforce_cpg import remote
from enforce_cpg.config import Source


class _Attr:
    def __init__(self, filename):
        self.filename = filename


class FakeSftp:
    """Minimal double for the paramiko.SFTPClient surface remote.py uses:
    listdir_attr / open / stat. `drop_listdir_once=True` makes the first
    listdir_attr call raise, then succeed on the retry."""

    def __init__(self, files, drop_listdir_once=False):
        self._files = files
        self._drop_listdir_once = drop_listdir_once
        self.listdir_calls = 0

    def listdir_attr(self, path):
        self.listdir_calls += 1
        if self._drop_listdir_once and self.listdir_calls == 1:
            raise OSError("connection dropped")
        return [_Attr(name) for name in self._files]


def test_list_pbos_filters_to_pbo_only():
    sftp = FakeSftp(["a.pbo", "readme.txt", "B.PBO", "notes.log"])
    assert remote.list_pbos(sftp, "root") == ["B.PBO", "a.pbo"]


def test_list_pbos_retries_once_after_dropped_connection(monkeypatch):
    sftp = FakeSftp(["a.pbo"], drop_listdir_once=True)
    monkeypatch.setattr(remote.time, "sleep", lambda _seconds: None)

    result = remote.list_pbos(sftp, "root")

    assert result == ["a.pbo"]
    assert sftp.listdir_calls == 2  # one failure + one retry, not more


def test_list_pbos_gives_up_after_one_retry(monkeypatch):
    class AlwaysDropsSftp:
        def __init__(self):
            self.calls = 0

        def listdir_attr(self, path):
            self.calls += 1
            raise OSError("connection dropped")

    sftp = AlwaysDropsSftp()
    monkeypatch.setattr(remote.time, "sleep", lambda _seconds: None)

    with pytest.raises(remote.RemoteUnavailable):
        remote.list_pbos(sftp, "root")

    assert sftp.calls == 2  # exactly one bounded retry, never a hammering loop


def test_fetch_pbo_stats_then_reads(monkeypatch):
    class FakeFile:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self):
            return b"pbo-bytes"

    class StatOpenSftp:
        def __init__(self):
            self.stat_calls = []
            self.open_calls = []

        def stat(self, path):
            self.stat_calls.append(path)
            return object()

        def open(self, path, mode="r"):
            self.open_calls.append((path, mode))
            return FakeFile()

    sftp = StatOpenSftp()
    data = remote.fetch_pbo(sftp, "root", "a.pbo")

    assert data == b"pbo-bytes"
    assert sftp.stat_calls == ["root/a.pbo"]
    assert sftp.open_calls == [("root/a.pbo", "rb")]


def test_open_source_raises_remote_unavailable_without_paramiko(monkeypatch):
    monkeypatch.setitem(sys.modules, "paramiko", None)
    source = Source(
        name="game-host",
        kind="sftp",
        path="/pbos",
        load_order=0,
        connection={"host": "game.example.invalid", "username": "svc"},
    )

    with pytest.raises(remote.RemoteUnavailable) as exc_info:
        remote.open_source(source)

    assert "pip install enforce-cpg[remote]" in str(exc_info.value)
    assert not isinstance(exc_info.value, ImportError)


def test_open_source_requires_host(monkeypatch):
    # paramiko import must succeed (module present, even if minimal) so we
    # reach the connection-details check; a bare stub module is enough.
    monkeypatch.setitem(sys.modules, "paramiko", object())
    source = Source(
        name="game-host",
        kind="sftp",
        path="/pbos",
        load_order=0,
        connection={"username": "svc"},  # no host
    )

    with pytest.raises(remote.RemoteUnavailable, match="host"):
        remote.open_source(source)
