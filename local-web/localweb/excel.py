"""Request-scoped cleanup for write-only exports, including interrupted saves."""

from contextlib import contextmanager, suppress
from pathlib import Path

from openpyxl import Workbook


@contextmanager
def export_book():
    book = Workbook(write_only=True)
    try:
        yield book
    finally:
        # The pinned OpenPyXL version otherwise keeps incomplete worksheet XML until process exit.
        for ws in book.worksheets:
            writer = ws._writer
            if writer and Path(writer.out).is_file():
                if not ws.closed:
                    with suppress(Exception):
                        ws.close()
                    # A failed row or footer may leave the writer's file handle open.
                    with suppress(Exception):
                        writer.close()
                with suppress(OSError, ValueError):
                    writer.cleanup()
        book.close()
