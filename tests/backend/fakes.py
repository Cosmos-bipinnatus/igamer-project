import io


class FakeSSEResponse:
    """In-memory mock for urllib SSE HTTP response supporting readline()."""

    def __init__(self, lines):
        self._buf = io.BytesIO(''.join(lines).encode('utf-8'))

    def readline(self):
        return self._buf.readline()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


class ChunkSSEResponse:
    """In-memory mock for urllib SSE response delivering raw byte chunks via read1()."""

    def __init__(self, chunks):
        self._items = list(chunks)

    def read1(self, size=8192):
        return self._items.pop(0) if self._items else b''

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False
