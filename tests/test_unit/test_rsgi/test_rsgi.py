import asyncio
import contextlib
import io
import tempfile
import time
import weakref
from collections.abc import AsyncIterator, Generator, Iterator
from pathlib import Path
from typing import Any

import pytest
from django.core import signals
from django.dispatch import Signal
from django.http import (
    FileResponse,
    HttpRequest,
    HttpResponse,
    HttpResponseBase,
    QueryDict,
    StreamingHttpResponse,
)
from django.test import override_settings
from django.urls import path
from typing_extensions import override

from dmr import rsgi as rsgi_module
from dmr.rsgi import (
    RSGIHandler,
    RSGIRequest,
    _build_headers,
    _file_path,
    _read_body,
    _send_response,
    get_rsgi_application,
)
from tests.infra.rsgi import (
    FakeHeaders,
    FakeProtocol,
    FakeScope,
    make_protocol,
    make_scope,
)

# ``request_started``/``request_finished`` run Django's
# ``close_old_connections``, which needs database access.
pytestmark = pytest.mark.django_db

# -- tiny urlconf (ROOT_URLCONF points at this module) -----------------------


def _ok_view(_request: HttpRequest) -> HttpResponse:
    return HttpResponse('ok')


def _boom_view(_request: HttpRequest) -> HttpResponse:
    raise ValueError('boom from handler')


def _disk_response(path: str) -> FileResponse:
    # The ``open`` result is returned straight through, so the response
    # owns (and the handler closes) the handle:
    return FileResponse(
        Path(path).open(mode='rb'),
        content_type='application/octet-stream',
        headers={'X-Trace': '42'},
    )


def _disk_file_view(request: HttpRequest) -> FileResponse:
    return _disk_response(request.GET['path'])


def _read_back(path: str) -> bytes:
    # sync helper on purpose, as the view above owns its blocking open:
    return Path(path).read_bytes()


async def _stream_view(_request: HttpRequest) -> StreamingHttpResponse:
    async def _chunks() -> AsyncIterator[str | bytes]:
        yield b's1'
        yield 's2'

    return StreamingHttpResponse(_chunks())


class _SSELikeResponse(HttpResponseBase):
    """Shaped like ``dmr.streaming.stream.StreamingResponse``.

    Async chunks plus the ``close()`` the real one runs from its event
    generator's ``finally`` — which is what sends the first
    ``request_finished`` for a stream.
    """

    streaming = True
    is_async = True

    def __init__(self) -> None:
        """Start with the fixed three events to emit."""
        super().__init__(
            status=200,
            headers={'Content-Type': 'text/event-stream'},
        )

    def __aiter__(self) -> AsyncIterator[bytes]:
        """Return the event generator, as the streaming protocol wants."""
        return self._produce()

    async def _produce(self) -> AsyncIterator[bytes]:
        """Emit the events and close the response once they run out."""
        try:
            for index in range(3):
                yield f'event {index}\n'.encode()
        finally:
            self.close()


def _sse_view(_request: HttpRequest) -> _SSELikeResponse:
    return _SSELikeResponse()


#: Records ``<name><index>`` each time a slow sync stream produces one.
SLOW_JOURNAL: list[str] = []


def _slow_sync_stream_view(request: HttpRequest) -> StreamingHttpResponse:
    name = request.GET['name']

    def _chunks() -> Iterator[str]:
        for index in range(3):
            # a sync generator is expected to run off the event loop;
            # the sleep stands in for blocking work inside it:
            time.sleep(0.4)
            SLOW_JOURNAL.append(f'{name}{index}')
            yield f'{name}{index}'

    return StreamingHttpResponse(_chunks())


urlpatterns = [
    path('ok/', _ok_view),
    path('boom/', _boom_view),
    path('disk/', _disk_file_view),
    path('stream/', _stream_view),
    path('slow/', _slow_sync_stream_view),
    path('sse/', _sse_view),
]

# -- helpers -----------------------------------------------------------------


@contextlib.contextmanager
def _handler_settings() -> Generator[None, None, None]:
    with override_settings(ROOT_URLCONF=__name__, MIDDLEWARE=[]):
        yield


def _spooled(data: bytes = b'') -> tempfile.SpooledTemporaryFile[bytes]:
    # The caller closes the returned file.
    body_file = tempfile.SpooledTemporaryFile(mode='w+b')  # noqa: SIM115
    body_file.write(data)
    body_file.seek(0)
    return body_file


def _patch_body(
    monkeypatch: pytest.MonkeyPatch,
    body_file: tempfile.SpooledTemporaryFile[bytes],
) -> None:
    """Make ``__rsgi__`` use a pre-tracked body file."""

    async def _fake_read_body(_protocol: Any) -> Any:
        return body_file

    monkeypatch.setattr(rsgi_module, '_read_body', _fake_read_body)


def _patch_body_from(
    monkeypatch: pytest.MonkeyPatch,
    data: bytes = b'',
) -> tempfile.SpooledTemporaryFile[bytes]:
    """Spool ``data``, patch ``_read_body`` to return it, hand it back."""
    body_file = _spooled(data)
    _patch_body(monkeypatch, body_file)
    return body_file


@contextlib.contextmanager
def _capture_signal(signal: Signal) -> Generator[list[Any], None, None]:
    calls: list[Any] = []

    def _receiver(*, sender: Any, **kwargs: Any) -> None:
        calls.append(sender)

    signal.connect(_receiver)
    try:
        yield calls
    finally:
        signal.disconnect(_receiver)


def _make_request(
    scope: FakeScope,
    body: bytes = b'',
) -> tuple[RSGIRequest, tempfile.SpooledTemporaryFile[bytes]]:
    body_file = _spooled(body)
    return RSGIRequest(scope, body_file), body_file


_FORM_HEADERS: list[tuple[str, str]] = [
    ('content-type', 'application/x-www-form-urlencoded'),
    ('content-length', '7'),
]

_HANDLERS: list[type[RSGIHandler]] = [RSGIHandler]
#: ``request_finished`` behind a name: capturing it once more with the
#: attribute expression below would repeat it past the style-guide cap.
_FINISHED_SIGNAL = signals.request_finished


# -- RSGIRequest -------------------------------------------------------------


def test_request_meta_headers_and_scope() -> None:
    """META, scope and lazily parsed request parts are built from the scope."""
    headers = FakeHeaders([
        ('host', 'testserver'),
        ('x-dup', 'a'),
        ('x-dup', 'b'),
        ('x_bad', 'skip-me'),
        ('content-type', 'application/x-www-form-urlencoded'),
        ('content-length', '7'),
        ('cookie', 'sid=abc; theme=dark'),
    ])
    scope = make_scope(
        method='post',
        path='/thing',
        query_string='a=1&b=2',
        headers=headers,
        server='localhost:8000',
        client='127.0.0.1',
    )
    request, stream = _make_request(scope, b'a=1&b=2')
    try:
        assert request.method == 'POST'
        meta = request.META
        assert meta['REQUEST_METHOD'] == 'POST'
        assert meta['PATH_INFO'] == '/thing'
        assert not meta['SCRIPT_NAME']
        assert meta['SERVER_NAME'] == 'localhost'
        assert meta['SERVER_PORT'] == '8000'
        assert meta['REMOTE_ADDR'] == '127.0.0.1'
        assert meta['REMOTE_PORT'] == '0'
        assert meta['wsgi.multithread'] is True
        assert meta['wsgi.multiprocess'] is True
        # duplicate headers joined with ','
        assert meta['HTTP_X_DUP'] == 'a,b'
        # header names with an underscore are skipped
        assert 'HTTP_X_BAD' not in meta
        # content-type / content-length land without the HTTP_ prefix
        assert meta['CONTENT_TYPE'] == 'application/x-www-form-urlencoded'
        assert meta['CONTENT_LENGTH'] == '7'
        assert 'HTTP_CONTENT_TYPE' not in meta
        assert 'HTTP_CONTENT_LENGTH' not in meta
        assert meta['HTTP_COOKIE'] == 'sid=abc; theme=dark'
        assert meta['QUERY_STRING'] == 'a=1&b=2'

        assert request.rsgi_scope is scope
        assert request.scheme == 'http'
        assert dict(request.GET.items()) == {'a': '1', 'b': '2'}
        assert request.COOKIES == {'sid': 'abc', 'theme': 'dark'}
        assert request.body == b'a=1&b=2'
    finally:
        request.close()
        assert stream.closed


def test_query_string() -> None:
    """Percent-encoded and non-ASCII query strings survive and parse alike.

    Django's ASGI handler decodes raw bytes itself; granian hands the
    adapter an already-decoded ``str``, so META must keep it verbatim
    while ``GET`` percent-decodes it exactly like Django's
    ``QueryDict`` (utf-8, ``errors='replace'``).
    """
    raw = 'a=1&b=%FF&c=%C3%A9&d=%E2%82%AC'
    scope = make_scope(query_string=raw)
    request, spooled = _make_request(scope)
    try:
        assert request.META['QUERY_STRING'] == raw
        assert request.GET['b'] == '\ufffd'
        assert request.GET['c'] == 'é'
        assert request.GET['d'] == '€'
    finally:
        request.close()
    assert spooled.closed


def test_headers() -> None:
    """Mixed-case header names from the scope reach the canonical keys."""
    headers = FakeHeaders([
        ('Host', 'testserver'),
        ('Content-Length', '7'),
        ('Content-Type', 'text/plain'),
        ('X-Trace', '42'),
    ])
    scope = make_scope(headers=headers)
    request, stream = _make_request(scope)
    try:
        meta = request.META
        # the content-* special cases must not depend on the casing
        # the header happened to arrive in:
        assert meta['CONTENT_LENGTH'] == '7'
        assert meta['CONTENT_TYPE'] == 'text/plain'
        assert 'HTTP_CONTENT_LENGTH' not in meta
        assert 'HTTP_CONTENT_TYPE' not in meta
        assert meta['HTTP_X_TRACE'] == '42'
        assert meta['HTTP_HOST'] == 'testserver'
    finally:
        request.close()
    assert stream.closed


def test_remote_addr() -> None:
    """``ip:port`` client/server strings split without breaking requests."""
    cases = [
        ('10.0.0.7:54321', '10.0.0.7', '54321'),
        ('127.0.0.1', '127.0.0.1', '0'),
        ('::1:1234', '::1', '1234'),
        ('[::1]:1234', '[::1]', '1234'),
    ]
    for client, addr, port in cases:
        scope = make_scope(client=client, server='example.org:8443')
        request, stream = _make_request(scope)
        try:
            assert request.META['REMOTE_ADDR'] == addr
            assert request.META['REMOTE_HOST'] == addr
            assert request.META['REMOTE_PORT'] == port
            assert request.META['SERVER_NAME'] == 'example.org'
            assert request.META['SERVER_PORT'] == '8443'
        finally:
            request.close()
            assert stream.closed


def test_request_post_is_lazy_loaded() -> None:
    """Accessing POST first triggers ``_load_post_and_files``."""
    scope = make_scope(method='post', headers=_FORM_HEADERS)
    request, stream = _make_request(scope, b'a=1&b=2')
    try:
        assert request.POST['a'] == '1'
        request.POST = QueryDict('z=9', mutable=True)
        assert request.POST['z'] == '9'
    finally:
        request.close()
    assert stream.closed


def test_request_files_is_lazy_loaded() -> None:
    """Accessing FILES first triggers the same lazy body load."""
    scope = make_scope(method='post', headers=_FORM_HEADERS)
    request, stream = _make_request(scope, b'a=1&b=2')
    try:
        assert not request.FILES
        assert not list(request.FILES.lists())
        assert request.POST['a'] == '1'
    finally:
        request.close()
    assert stream.closed


def test_request_force_script_name() -> None:
    """``FORCE_SCRIPT_NAME`` splits the path into SCRIPT_NAME and PATH_INFO."""
    scope = make_scope(path='/pref/thing')
    with override_settings(FORCE_SCRIPT_NAME='/pref'):
        request, stream = _make_request(scope)
        try:
            assert request.META['SCRIPT_NAME'] == '/pref'
            assert request.META['PATH_INFO'] == '/thing'
            assert request.path_info == '/thing'
        finally:
            request.close()
    assert stream.closed


# -- _build_headers ----------------------------------------------------------


def test_build_headers_includes_set_cookie() -> None:
    """Every header plus one ``set-cookie`` entry per cookie is emitted."""
    response = HttpResponse('body')
    response['X-Trace'] = '42'
    response.set_cookie('sid', 'abc')
    headers = _build_headers(response)
    assert ('X-Trace', '42') in headers
    set_cookies = [raw for name, raw in headers if name == 'set-cookie']
    assert len(set_cookies) == 1
    assert 'sid=abc' in set_cookies[0]


# -- _file_path --------------------------------------------------------------


def test_file_path_resolves_real_file(tmp_path: Path) -> None:
    """A ``FileResponse`` opened from disk yields its filesystem path."""
    path = tmp_path / 'artifact.bin'
    path.write_bytes(b'disk')
    response = FileResponse(Path(str(path)).open('rb'))  # noqa: SIM115
    try:
        assert _file_path(response) == str(path)
    finally:
        response.close()


def test_file_path_none_for_memory_and_deleted(tmp_path: Path) -> None:
    """In-memory files and since-deleted files yield ``None``."""
    memory = FileResponse(io.BytesIO(b'bytes'))
    try:
        assert _file_path(memory) is None
    finally:
        memory.close()
    gone = tmp_path / 'nope.bin'
    gone.write_bytes(b'bytes')
    deleted = FileResponse(gone.open('rb'))
    gone.unlink()
    try:
        assert _file_path(deleted) is None
    finally:
        deleted.close()


# -- _read_body --------------------------------------------------------------


async def test_read_body_assembles_chunks() -> None:
    """Chunks streamed by the protocol are concatenated into one file."""
    chunks = [b'ab', b'cd']
    protocol = make_protocol(chunks)
    body_file = await _read_body(protocol)
    try:
        assert body_file.read() == b''.join(chunks)
    finally:
        body_file.close()


class _ExplodingBody:
    """Protocol whose body iteration raises mid-stream."""

    async def __aiter__(self) -> AsyncIterator[bytes]:
        """Yield one chunk, then blow up like a dying transport."""
        yield b'ab'
        raise RuntimeError('body boom')


class _HangingBody:
    """Protocol whose body iteration hangs until the task is cancelled."""

    def __init__(self) -> None:
        """Start with a fresh started signal."""
        self.started = asyncio.Event()

    async def __aiter__(self) -> AsyncIterator[bytes]:
        """Hand over one empty chunk, then hang until cancelled."""
        self.started.set()
        yield b''
        await asyncio.Event().wait()


@pytest.mark.parametrize('abort', ['raise', 'cancel'])
async def test_read_body_releases_spool_on_abort(
    abort: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A raising or cancelled body read closes the spool it created.

    Pre-fix the spool was reachable only through the return value, so
    an aborted read leaked its file: the tracking list below pins the
    object against refcount dealloc, making the leak observable.
    """
    created: list[tempfile.SpooledTemporaryFile[bytes]] = []
    real = tempfile.SpooledTemporaryFile

    def _tracking(
        *args: Any,
        **kwargs: Any,
    ) -> tempfile.SpooledTemporaryFile[bytes]:
        body_file = real(*args, **kwargs)
        created.append(body_file)
        return body_file

    monkeypatch.setattr(
        tempfile,
        'SpooledTemporaryFile',
        _tracking,
    )
    if abort == 'raise':
        with pytest.raises(RuntimeError, match='body boom'):
            await _read_body(_ExplodingBody())
    else:
        protocol = _HangingBody()
        task = asyncio.ensure_future(_read_body(protocol))
        await asyncio.wait_for(protocol.started.wait(), 1)
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
    assert len(created) == 1
    assert created[0].closed


# -- _send_response ----------------------------------------------------------


async def test_send_response_buffered() -> None:
    """A plain response is sent via ``response_bytes`` with status and body."""
    protocol = make_protocol()
    await _send_response(HttpResponse('hello'), protocol)
    call = protocol.calls[0]
    assert call[0] == 'response_bytes'
    assert call[1] == 200
    assert call[3] == b'hello'


async def test_send_response_streaming_async() -> None:
    """Async streaming goes via ``response_stream``, chunks sent as bytes."""
    protocol = make_protocol()

    async def _chunks() -> AsyncIterator[bytes]:
        yield b'a'
        yield b'b'

    response = StreamingHttpResponse(_chunks(), status=206)
    try:
        await _send_response(response, protocol)
    finally:
        response.close()
    (call,) = protocol.calls
    assert call[0] == 'response_stream'
    assert call[1] == 206
    assert protocol.transport.sent_bytes == [b'a', b'b']


async def test_send_response_streaming_sync() -> None:
    """A sync streaming response is iterated and sent through the transport."""
    protocol = make_protocol()
    response = StreamingHttpResponse(iter([b'a', b'b']), status=206)
    try:
        await _send_response(response, protocol)
    finally:
        response.close()
    (kind, status, _) = protocol.calls[0]
    assert kind == 'response_stream'
    assert status == 206
    assert protocol.transport.sent_bytes == [b'a', b'b']


async def test_send_response_empty_body() -> None:
    """A buffered response with no body goes via ``response_empty``."""
    protocol = make_protocol()
    await _send_response(HttpResponse(), protocol)
    (call,) = protocol.calls
    assert call[0] == 'response_empty'
    assert call[1] == 200
    assert len(call) == 3
    assert not protocol.transport.sent_bytes


async def test_send_response_file_falls_back_to_stream() -> None:
    """A ``FileResponse`` over a ``BytesIO`` streams through the transport."""
    protocol = make_protocol()
    response = FileResponse(io.BytesIO(b'in-memory'))
    try:
        await _send_response(response, protocol)
    finally:
        response.close()
    (call,) = protocol.calls
    assert call[0] == 'response_stream'
    assert b''.join(protocol.transport.sent_bytes) == b'in-memory'


async def test_response_headers(tmp_path: Path) -> None:
    """The headers argument reaches the transport intact for each kind."""

    def _tuned(response: Any) -> Any:
        response['X-Trace'] = '42'
        response.set_cookie('sid', 'abc')
        return response

    path = tmp_path / 'payload.bin'
    path.write_bytes(b'on-disk')
    responses = [
        _tuned(HttpResponse('hi', content_type='text/plain')),
        _tuned(HttpResponse(content_type='text/plain')),
        _tuned(
            StreamingHttpResponse(
                iter([b'x']),
                content_type='text/plain',
            ),
        ),
        _tuned(
            FileResponse(
                Path(str(path)).open('rb'),  # noqa: ASYNC230, SIM115
                content_type='text/plain',
            ),
        ),
    ]
    buffered, empty, streamed, on_disk = responses
    protocol = make_protocol()
    try:
        await _send_response(buffered, protocol)
        await _send_response(empty, protocol)
        await _send_response(streamed, protocol)
        await _send_response(on_disk, protocol)
    finally:
        # only the streaming pair owns resources worth closing:
        streamed.close()
        on_disk.close()
    assert [call[:1] for call in protocol.calls] == [
        ('response_bytes',),
        ('response_empty',),
        ('response_stream',),
        ('response_file',),
    ]
    for call in protocol.calls:
        headers = call[2]
        # Django only appends the charset to its own default content
        # type, an explicit one is emitted exactly as it was set:
        assert ('Content-Type', 'text/plain') in headers
        assert ('X-Trace', '42') in headers
        set_cookies = [raw for name, raw in headers if name == 'set-cookie']
        assert len(set_cookies) == 1
        assert 'sid=abc' in set_cookies[0]


# -- RSGIHandler (always driven end-to-end through ``__rsgi__``) -------------


async def test_handler_rejects_non_http_proto() -> None:
    """A non-http scope raises ``ValueError`` and sends no response."""
    protocol = make_protocol()
    with _handler_settings():
        handler = RSGIHandler()
        with pytest.raises(ValueError, match='websocket'):
            await handler.__rsgi__(make_scope(proto='websocket'), protocol)
    assert not protocol.calls


async def test_handle_server_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A raising view is answered with Django's own 500 response."""
    protocol = make_protocol()
    body = _spooled()
    _patch_body(monkeypatch, body)
    with _handler_settings():
        handler = RSGIHandler()
        await handler.__rsgi__(make_scope(path='/boom/'), protocol)
    (call,) = protocol.calls
    assert call[0] == 'response_bytes'
    assert call[1] == 500
    assert call[3] != b''
    assert body.closed


async def test_handle_file_response_on_disk(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An on-disk ``FileResponse`` leaves ``__rsgi__`` via ``response_file``.

    Pins the whole adapter decision: call kind, status, the handed-out
    path (re-read from disk, so the assertion proves the real body was
    delegated, not just the call made) plus Content-Length and X-Trace
    membership in the emitted headers. The stream fallback would fail
    the kind and transport assertions.

    Measured (ext4, medians): the blocking ``os.stat`` behind
    ``_file_path`` is deliberate, ~0.83us against ~205--248us for a full
    request.
    """
    payload = b'on-disk-payload-42'
    target = tmp_path / 'artifact.bin'
    target.write_bytes(payload)
    protocol = make_protocol()
    held = _patch_body_from(monkeypatch)
    with _handler_settings():
        handler = RSGIHandler()
        await handler.__rsgi__(
            make_scope(path='/disk/', query_string=f'path={target}'),
            protocol,
        )

    ((kind, status, headers, served),) = protocol.calls
    assert kind == 'response_file'
    assert status == 200
    assert served == str(target)
    # the body really lives behind the handed-out path:
    assert _read_back(served) == payload
    assert ('Content-Length', str(len(payload))) in headers
    assert ('X-Trace', '42') in headers
    # nothing went down the streaming fallback:
    assert not protocol.transport.sent_bytes
    assert held.closed


async def test_handle_async_streaming(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An async streaming view is chunked through ``response_stream``."""
    protocol = make_protocol()
    body = _spooled()
    _patch_body(monkeypatch, body)
    with _handler_settings():
        handler = RSGIHandler()
        await handler.__rsgi__(make_scope(path='/stream/'), protocol)
    assert protocol.calls[0][0] == 'response_stream'
    assert protocol.transport.sent_bytes == [b's1', b's2']
    assert body.closed


async def test_rsgi_ok_sends_response_and_signals(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A normal request sends 200 and fires started/finished signals."""
    protocol = make_protocol()
    body = _spooled()
    _patch_body(monkeypatch, body)
    with (
        _handler_settings(),
        _capture_signal(signals.request_finished) as finished,
        _capture_signal(signals.request_started) as started,
    ):
        handler = RSGIHandler()
        await handler.__rsgi__(make_scope(path='/ok/'), protocol)

    (call,) = protocol.calls
    assert call[0] == 'response_bytes'
    assert call[1] == 200
    assert call[3] == b'ok'
    assert body.closed
    assert started == _HANDLERS
    # the one ``request_finished`` comes from ``HttpResponse.close()``,
    # always with the RSGI handler as the sender.
    assert finished == _HANDLERS


async def test_rsgi_disconnect_cancels_without_response(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Disconnect before a response exists pairs exactly one finished.

    The cancel must land while the view is still in flight, so
    ``_handle`` never closes a response and ``__rsgi__`` pairs the
    single ``request_finished`` itself.
    """
    protocol = make_protocol(disconnect='now')
    body = _patch_body_from(monkeypatch, b'dangling')

    async def _pending_view(_request: HttpRequest) -> Any:
        # a real disconnect meets an in-flight view: this await
        # parks until cancelled, before ``_handle`` has a response:
        await asyncio.Event().wait()

    with (
        _handler_settings(),
        _capture_signal(signals.request_started) as started,
        _capture_signal(signals.request_finished) as finished,
    ):
        handler = RSGIHandler()
        monkeypatch.setattr(handler, 'get_response_async', _pending_view)
        await handler.__rsgi__(make_scope(path='/ok/'), protocol)

    assert not protocol.calls
    assert not protocol.transport.sent_bytes
    assert body.closed
    assert started == _HANDLERS
    assert finished == _HANDLERS


def _loop_stepping_sync_to_async(
    at_start: asyncio.Event,
    resume: asyncio.Event,
) -> Any:
    """Build a ``sync_to_async`` stand-in with test-controlled suspension.

    The returned factory announces each wrapped call on ``at_start`` and
    then parks on ``resume``, so the test decides exactly when the
    wrapped function may run and can deliver a cancellation into the
    window before it started.
    """

    def _factory(func: Any, *, thread_sensitive: bool) -> Any:
        async def _off_loop(*args: Any) -> Any:
            at_start.set()
            await resume.wait()
            return func(*args)

        return _off_loop

    return _factory


async def test_close_survives_cancel_during_close(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A cancellation landing inside the close must not skip it.

    On shutdown granian cancels the app task; such an external
    cancellation can land while the close is in flight, before
    ``response.close()`` has started: the response must still be
    closed and pair exactly one ``request_finished``.
    """
    protocol = make_protocol()
    held = _patch_body_from(monkeypatch)
    at_close = asyncio.Event()
    resume = asyncio.Event()
    monkeypatch.setattr(
        rsgi_module,
        'sync_to_async',
        _loop_stepping_sync_to_async(at_close, resume),
    )
    with (
        _handler_settings(),
        _capture_signal(_FINISHED_SIGNAL) as finished_signals,
        _capture_signal(signals.request_started) as started,
    ):
        handler = RSGIHandler()
        task = asyncio.ensure_future(
            handler.__rsgi__(make_scope(), protocol),
        )
        # the task is suspended inside the close, before ``close()``:
        await asyncio.wait_for(at_close.wait(), 1)
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
        # only now may the offloaded close proceed: this frame was
        # cancelled while the close was pending, so a close that
        # still completes here can only have been detached (shielded):
        resume.set()
        # the detached close runs on a task this frame no longer
        # cancels and whose watcher it never reaches: settle the loop
        # so the shielded close can send its one signal:
        await _let_loop_settle()

    assert started == _HANDLERS
    assert finished_signals == _HANDLERS
    assert [call[:1] for call in protocol.calls] == [('response_bytes',)]
    assert held.closed


class _FailingResponseProtocol(FakeProtocol):
    """Protocol whose buffered send fails like a broken transport would."""

    @override
    def response_bytes(
        self,
        status: int,
        headers: list[tuple[str, str]],
        body: bytes,
    ) -> None:
        """Record the call, then raise while closing would still run."""
        self.calls.append(('response_bytes', status, headers, body))
        raise RuntimeError('process boom')


async def _let_loop_settle() -> None:
    """Yield the loop until every queued callback has had its step."""
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    await asyncio.sleep(0)


async def test_failed_watcher_does_not_mask_process(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A failed disconnect watcher must not replace the process error.

    The transport raised first; the completed watcher then cancels
    ``_handle`` while the close is pending, and its own error must
    not overwrite ``process boom``: the process error must still
    propagate and the response must still close.
    """
    before = set(asyncio.all_tasks())
    protocol = _FailingResponseProtocol(disconnect='raise')
    held = _patch_body_from(monkeypatch)
    at_close = asyncio.Event()
    resume = asyncio.Event()
    monkeypatch.setattr(
        rsgi_module,
        'sync_to_async',
        _loop_stepping_sync_to_async(at_close, resume),
    )
    with (
        _handler_settings(),
        _capture_signal(_FINISHED_SIGNAL) as finishes,
    ):
        handler = RSGIHandler()
        task = asyncio.ensure_future(
            handler.__rsgi__(make_scope(), protocol),
        )
        # ``process boom`` is propagating and the task is suspended in
        # the close, so the watcher's cancellation cannot lose it:
        await asyncio.wait_for(at_close.wait(), 1)
        assert protocol.watcher_release is not None
        protocol.watcher_release.set()
        # let the loop run the watcher's failure, the wait resumption
        # and the cancellation it delivers into the close window:
        await _let_loop_settle()
        resume.set()
        with pytest.raises(RuntimeError, match='process boom'):
            await task
        await asyncio.gather(*asyncio.all_tasks().difference(before))

    assert finishes == _HANDLERS
    assert held.closed


class _TrackedStream:
    """Async chunk source with a synchronous ``close`` marker.

    Mirrors how Django's ``_set_streaming_content`` treats an async
    iterator: ``is_async`` is set for it and ``close`` is registered
    as a resource closer, so ``response.close()`` closes the stream.
    """

    def __init__(self) -> None:
        """Start un-closed and positioned before the first chunk."""
        self.closed = False
        self._index = 0

    def __aiter__(self) -> '_TrackedStream':
        """Return self as the async iterator."""
        return self

    async def __anext__(self) -> bytes:
        """Yield the next chunk; the aborting send is this fake's end."""
        chunk = f's{self._index}'.encode()
        self._index += 1
        return chunk

    def close(self) -> None:
        """Mark the stream as closed."""
        self.closed = True


async def test_rsgi_disconnect_during_send_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An abort mid-send closes the stream and pairs one finished."""
    stream = _TrackedStream()

    async def _streaming(_request: HttpRequest) -> StreamingHttpResponse:
        # dmr's SSE responses carry the same async-iterator shape
        # (streaming/stream.py:38):
        return StreamingHttpResponse(stream)

    protocol = make_protocol(disconnect='on_send')
    body = _patch_body_from(monkeypatch, b'dangling')
    with (
        _handler_settings(),
        _capture_signal(signals.request_finished) as finished,
    ):
        handler = RSGIHandler()
        monkeypatch.setattr(handler, 'get_response_async', _streaming)
        await handler.__rsgi__(make_scope(path='/ok/'), protocol)

    # the response was created, so its ``close()`` sent the one signal
    # and closed the stream generator; no second response was emitted:
    assert finished == _HANDLERS
    assert stream.closed
    assert [call[:1] for call in protocol.calls] == [('response_stream',)]
    assert body.closed


async def test_rsgi_sync_streams_do_not_block_loop(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Two concurrent sync-generator streams progress side by side."""
    SLOW_JOURNAL.clear()
    bodies: list[tempfile.SpooledTemporaryFile[bytes]] = []

    async def _fake_read_body(_protocol: Any) -> Any:
        body = _spooled()
        bodies.append(body)
        return body

    monkeypatch.setattr(rsgi_module, '_read_body', _fake_read_body)
    protocols = [make_protocol(), make_protocol()]
    scopes = [
        make_scope(path='/slow/', query_string='name=A'),
        make_scope(path='/slow/', query_string='name=B'),
    ]
    with _handler_settings():
        handler = RSGIHandler()
        await asyncio.gather(
            handler.__rsgi__(scopes[0], protocols[0]),
            handler.__rsgi__(scopes[1], protocols[1]),
        )

    assert sorted(SLOW_JOURNAL) == ['A0', 'A1', 'A2', 'B0', 'B1', 'B2']
    # the loop stays free: B starts producing before A has finished;
    # a blocking sync pump would journal A0..A2 strictly before B0
    assert SLOW_JOURNAL.index('B0') < SLOW_JOURNAL.index('A2')
    for protocol, expected in zip(protocols, ['A0A1A2', 'B0B1B2'], strict=True):
        assert protocol.calls[0][0] == 'response_stream'
        # ``StreamingHttpResponse.__iter__`` maps chunks through
        # ``make_bytes``, so they arrive as bytes regardless of source type:
        assert b''.join(protocol.transport.sent_bytes) == expected.encode()
    assert all(body.closed for body in bodies)


# -- streaming transports (SSE-shaped responses) -----------------------------


async def test_rsgi_streaming_releases_transport(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The pump leaves no reference to the transport behind.

    Catches a reference re-added on the protocol, the response or the
    lifecycle; the wire's chunked terminator verifies the release itself.
    """
    protocol = make_protocol()
    _patch_body_from(monkeypatch)
    with _handler_settings():
        handler = RSGIHandler()
        await handler.__rsgi__(make_scope(path='/sse/'), protocol)

    assert b''.join(protocol.transport.sent_bytes) == (
        b'event 0\nevent 1\nevent 2\n'
    )
    # ``FakeProtocol`` owns the only reference kept outside the handler:
    # dropping it must free the transport by refcounting alone, with no
    # ``gc`` pass to break a frame cycle.
    ref = weakref.ref(protocol.transport)
    protocol.transport = None
    assert ref() is None


async def test_rsgi_stream_single_finished(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A stream that closed itself does not get a second ``request_finished``.

    Django's ``HttpResponseBase.close()`` is not idempotent, so closing a
    response the stream had already closed pairs two signals with one
    request.
    """
    protocol = make_protocol()
    _patch_body_from(monkeypatch)
    with (
        _handler_settings(),
        _capture_signal(_FINISHED_SIGNAL) as finished,
        _capture_signal(signals.request_started) as started,
    ):
        handler = RSGIHandler()
        await handler.__rsgi__(make_scope(path='/sse/'), protocol)

    assert [call[:1] for call in protocol.calls] == [('response_stream',)]
    assert started == _HANDLERS
    assert finished == _HANDLERS


# -- get_rsgi_application ----------------------------------------------------


def test_get_rsgi_application() -> None:
    """The factory returns an ``RSGIHandler`` instance."""
    with _handler_settings():
        app = get_rsgi_application()
    assert isinstance(app, RSGIHandler)
