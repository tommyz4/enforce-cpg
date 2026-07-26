"""Optional SFTP source for pulling PBOs directly off a live DayZ game host
(issue #config-ingestion, Task 7).

**This targets live game servers, not a lab box.** On 2026-07-25 a hand-rolled
*parallel* PBO scan against a production DayZ host dropped its SFTP
connection twice mid-scan and, on a later attempt, timed the whole session
out. A game server's SFTP endpoint is not a file-hosting service -- it is a
side channel on a process that is also running the game loop, and it does
not tolerate a flurry of concurrent requests. Every access in this module is
therefore deliberately **sequential** (one file at a time, never fanned out)
and every operation gets **one bounded retry with a fixed backoff** if the
connection drops, then gives up loudly rather than hammering the host.

``paramiko`` is an optional dependency (the ``[remote]`` extra --
``pip install enforce-cpg[remote]``). It is imported lazily, only inside
:func:`open_source`, so the rest of the package -- and every other extra --
keeps working with a pure-stdlib install. If ``paramiko`` is not installed,
:func:`open_source` raises :class:`RemoteUnavailable` with an install hint,
never a bare ``ImportError``.

The functions here operate on an already-connected SFTP client (whatever
object :func:`open_source` hands back, or a test double with the same
``listdir_attr`` / ``open`` / ``stat`` surface) -- they do not know or care
whether it is a real ``paramiko.SFTPClient``.
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING, Any, Protocol

if TYPE_CHECKING:
    from .config import Source

# One retry beyond the initial attempt -- enough to survive a single dropped
# connection, never enough to turn into a hammering loop against a live host.
_MAX_ATTEMPTS = 2
_BACKOFF_SECONDS = 2.0


class RemoteUnavailable(Exception):
    """The SFTP source could not be used: ``paramiko`` is not installed, or
    the connection could not be established/recovered after the one bounded
    retry. Raised instead of a bare ``ImportError`` or a raw ``paramiko``
    exception so callers see a clear, actionable message."""


class SftpLike(Protocol):
    """The subset of ``paramiko.SFTPClient`` this module relies on -- also
    satisfied by a lightweight fake in tests, with no real network."""

    def listdir_attr(self, path: str) -> list[Any]: ...
    def open(self, path: str, mode: str = "r"): ...
    def stat(self, path: str) -> Any: ...


def _with_retry(op, description: str):
    """Run ``op()`` sequentially; on any exception, sleep once for
    ``_BACKOFF_SECONDS`` and retry exactly once more before giving up as
    :class:`RemoteUnavailable`. This is the module's one retry policy --
    every remote call below goes through it."""
    last_exc: Exception | None = None
    for attempt in range(_MAX_ATTEMPTS):
        try:
            return op()
        except Exception as exc:  # noqa: BLE001 -- deliberately broad: any
            # paramiko/network failure (SSHException, EOFError, OSError, ...)
            # should trigger the same bounded-retry-then-give-up policy.
            last_exc = exc
            if attempt + 1 < _MAX_ATTEMPTS:
                time.sleep(_BACKOFF_SECONDS)
                continue
    raise RemoteUnavailable(f"{description} failed after {_MAX_ATTEMPTS} attempts: {last_exc}") from last_exc


def list_pbos(sftp: SftpLike, root: str) -> list[str]:
    """List the ``*.pbo`` file names directly under ``root`` on ``sftp``.

    A single sequential ``listdir_attr`` call, retried once (see module
    docstring) if the connection drops mid-listing. Non-``.pbo`` entries
    (loose configs, logs, directories) are filtered out here so callers
    never have to re-check the extension.
    """
    entries = _with_retry(lambda: sftp.listdir_attr(root), f"listing {root!r}")
    return sorted(e.filename for e in entries if e.filename.lower().endswith(".pbo"))


def fetch_pbo(sftp: SftpLike, root: str, name: str) -> bytes:
    """Read one PBO's full contents from ``root/name`` on ``sftp``.

    Stats the file first (cheap, catches a vanished/renamed file before
    committing to a full read) then opens and reads it whole, in binary
    mode. Sequential, one bounded retry, same as :func:`list_pbos`.
    """
    remote_path = f"{root.rstrip('/')}/{name}"

    def _read() -> bytes:
        sftp.stat(remote_path)  # fail fast if the file is gone/unreadable
        with sftp.open(remote_path, "rb") as fh:
            return fh.read()

    return _with_retry(_read, f"fetching {remote_path!r}")


def open_source(source: Source) -> SftpLike:
    """Open a sequential SFTP connection for an ``sftp``-kind :class:`Source`.

    Imports ``paramiko`` lazily -- it is only needed here, never at package
    import time. If it is not installed, raises :class:`RemoteUnavailable`
    with an install hint instead of letting a bare ``ImportError`` surface.

    ``source.connection`` supplies the connection details read from the
    source's TOML block: ``host`` (required), ``port`` (default 22),
    ``username``, and either ``password`` or ``key_filename`` for auth.
    """
    try:
        import paramiko
    except ImportError as exc:
        raise RemoteUnavailable(
            "the 'sftp' source kind requires paramiko, which is not installed. "
            "Install it with: pip install enforce-cpg[remote]"
        ) from exc

    conn = source.connection
    if "host" not in conn:
        raise RemoteUnavailable(f"sftp source {source.name!r} is missing a 'host' in its TOML block")

    def _connect() -> SftpLike:
        transport = paramiko.Transport((conn["host"], int(conn.get("port", 22))))
        try:
            transport.connect(
                username=conn.get("username"),
                password=conn.get("password"),
                pkey=paramiko.RSAKey.from_private_key_file(conn["key_filename"])
                if "key_filename" in conn
                else None,
            )
            return paramiko.SFTPClient.from_transport(transport)
        except Exception:
            transport.close()
            raise

    return _with_retry(_connect, f"connecting to sftp source {source.name!r} ({conn['host']})")
