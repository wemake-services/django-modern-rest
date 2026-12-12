"""Hermetic fakes for the granian RSGI transport objects.

No granian install, no network: the RSGI ``scope``, ``headers`` and
``protocol`` objects are plain Python fakes recording every call.
"""

import asyncio
from collections.abc import AsyncIterator
from typing import Any

DEFAULT_HEADERS: tuple[tuple[str, str], ...] = (('host', 'testserver'),)


class FakeHeaders:
    """Mimics granian's Headers: unique ``keys()`` + ``get_all()``."""

    def __init__(self, pairs: list[tuple[str, str]]) -> None:
        """Store the raw header pairs to serve from."""
        self._pairs = list(pairs)

    def keys(self) -> list[str]:
        """Return header names, deduplicated, in first-seen order."""
        seen: list[str] = []
        for name, _ in self._pairs:
            if name not in seen:
                seen.append(name)
        return seen

    def get_all(self, name: str) -> list[str]:
        """Return every value stored under ``name``."""
        return [value for key, value in self._pairs if key == name]


class FakeScope:
    """RSGI scope built from the RSGI defaults plus keyword overrides."""

    def __init__(self, **overrides: Any) -> None:
        """Apply overrides onto the defaults."""
        headers: Any = overrides.pop('headers', DEFAULT_HEADERS)
        defaults: dict[str, Any] = {
            'proto': 'http',
            'http_version': '1.1',
            'rsgi_version': '0.1',
            'scheme': 'http',
            'method': 'get',
            'path': '/ok/',
            'query_string': '',
            'authority': 'testserver',
            'server': 'localhost:8000',
            'client': '127.0.0.1:54321',
        }
        values = {**defaults, **overrides}
        for name, value in values.items():
            setattr(self, name, value)
        self.headers = (
            headers
            if isinstance(headers, FakeHeaders)
            else FakeHeaders(headers)
        )


class FakeTransport:
    """Streaming transport recording everything sent through it.

    With a ``disconnect_event``, the first ``send_bytes`` resolves it
    and then hangs, modelling a client abort arriving mid-send.
    """

    def __init__(self, disconnect_event: Any = None) -> None:
        """Start with empty send logs and an optional abort trigger."""
        self.sent_bytes: list[bytes] = []
        self._disconnect_event = disconnect_event

    async def send_bytes(self, data: bytes) -> None:
        """Record ``data``; abort mode resolves the event, then hangs."""
        if self._disconnect_event is not None:
            self._disconnect_event.set()
            await asyncio.Event().wait()
        self.sent_bytes.append(data)


def _raise_on_release(release: asyncio.Event) -> Any:
    """Awaitable that fails the disconnect watch once the test arms it."""

    async def _boom() -> None:
        await release.wait()
        raise RuntimeError('watcher boom')

    return _boom()


class FakeProtocol:
    """Records every response call; iterates ``chunks`` as the body."""

    def __init__(
        self,
        chunks: list[bytes] | None = None,
        disconnect: str = 'never',
    ) -> None:
        """Store body chunks, the disconnect mode, and a fresh transport."""
        self._chunks = list(chunks or [])
        self.calls: list[Any] = []
        self._disconnect = disconnect
        self._sent = asyncio.Event() if disconnect == 'on_send' else None
        # ``transport`` is nulled out by the release test to prove the
        # handler holds no reference, so the slot is untyped here:
        self.transport: Any = FakeTransport(self._sent)
        #: armed by the test to fail the watcher once the process task
        #: is provably suspended inside the response close:
        self.watcher_release = (
            asyncio.Event() if disconnect == 'raise' else None
        )

    async def __aiter__(self) -> AsyncIterator[bytes]:
        """Iterate the stored chunks as the incoming request body."""
        for chunk in self._chunks:
            yield chunk

    def response_bytes(
        self,
        status: int,
        headers: list[tuple[str, str]],
        body: bytes,
    ) -> None:
        """Record a buffered ``response_bytes`` call."""
        self.calls.append(('response_bytes', status, headers, body))

    def response_empty(
        self,
        status: int,
        headers: list[tuple[str, str]],
    ) -> None:
        """Record an empty ``response_empty`` call."""
        self.calls.append(('response_empty', status, headers))

    def response_file(
        self,
        status: int,
        headers: list[tuple[str, str]],
        path: str,
    ) -> None:
        """Record a ``response_file`` call with the filesystem ``path``."""
        self.calls.append(('response_file', status, headers, path))

    def response_stream(
        self,
        status: int,
        headers: list[tuple[str, str]],
    ) -> FakeTransport:
        """Record a ``response_stream`` call and hand out the transport."""
        self.calls.append(('response_stream', status, headers))
        transport: FakeTransport = self.transport
        return transport

    def client_disconnect(self) -> Any:
        """Return the disconnect awaitable for the configured mode."""
        if self._disconnect == 'raise':
            assert self.watcher_release is not None
            return _raise_on_release(self.watcher_release)

        async def _await_disconnect() -> None:
            """Return right away when disconnecting, block otherwise."""
            if self._disconnect == 'now':
                await asyncio.sleep(0)
                return
            if self._sent is not None:
                await self._sent.wait()
                return
            await asyncio.Event().wait()

        return _await_disconnect()


def make_scope(**overrides: Any) -> FakeScope:
    """Build a ``FakeScope`` with the given field overrides."""
    return FakeScope(**overrides)


def make_protocol(
    chunks: list[bytes] | None = None,
    disconnect: str = 'never',
) -> FakeProtocol:
    """Build a ``FakeProtocol`` streaming ``chunks``."""
    return FakeProtocol(chunks, disconnect)
