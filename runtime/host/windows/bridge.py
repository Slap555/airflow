from __future__ import annotations

import ctypes
import json
import os
from pathlib import Path
import sys
import threading
from typing import Protocol

from .read_report import ReadFailure, parse_report

NATIVE_LIBRARY_NAME = "airflow_native.dll"
MAXIMUM_MESSAGE_BYTES = 64 * 1024 * 1024
STATUS_OK = 0
DIAGNOSTIC_OPERATIONS = frozenset({
    "system.version", "system.input_enabled", "screen.focused", "screen.tree", "screen.geometry",
    "screen.probe", "screen.inspect", "security.foreground",
    "guard.start", "guard.status", "guard.stop", "guard.stop_owned",
    "screen.pin", "screen.unpin", "screen.pinned_tree", "screen.pinned_geometry", "screen.inspect_pinned",
})


SCREEN_READS = frozenset({"screen.focused", "screen.tree", "screen.geometry",
                          "screen.pinned_tree", "screen.pinned_geometry"})

TEST_INPUT_OPERATIONS = frozenset({"guard.start_test", "input.key", "input.text", "input.mouse"})
ACTION_OPERATIONS = frozenset({"input.target_click", "input.target_invoke", "input.target_text",
                               "input.visual_click", "input.visual_scroll"})


class NativeCallError(OSError):
    def __init__(self, status: int, detail: ReadFailure | None = None) -> None:
        self.status = status
        self.detail = detail
        super().__init__(f"the native Airflow call failed with status {status}")


class _Reply(ctypes.Structure):
    _fields_ = [("data", ctypes.POINTER(ctypes.c_uint8)), ("length", ctypes.c_size_t)]


class Transport(Protocol):
    def call(self, operation: str, payload: dict[str, object]) -> object:
        """Send one operation with a JSON object payload and return its JSON result."""


class Library(Protocol):
    def call(self, operation: str, payload: bytes) -> tuple[int, bytes]:
        """Send one operation and return the native status and reply bytes."""


class Bridge:
    def __init__(self, path: Path | None = None, *, enable_test_input: bool = False) -> None:
        if path is not None and not path.is_absolute():
            raise OSError("the native Airflow library path must be absolute")

        self._test_input = enable_test_input is True
        self._actions = os.environ.get("AIRFLOW_ENABLE_SENDINPUT") == "1"
        self._path = path
        self._native: Library | None = None
        self._load_lock = threading.Lock()

    def call(self, operation: str, payload: dict[str, object]) -> object:
        """Send `operation` with `payload` and return the decoded JSON result.

        Raises:
            OSError: The native library is unavailable, the call failed or the reply is not JSON.
        """
        if operation not in DIAGNOSTIC_OPERATIONS and not (
            self._test_input and operation in TEST_INPUT_OPERATIONS
        ) and not (
            self._actions and operation in ACTION_OPERATIONS
        ):
            raise PermissionError("the Windows Python bridge permits diagnostics only")

        if operation in SCREEN_READS and not payload:
            suffix = operation.split(".")[1]
            pinned = suffix.startswith("pinned_")
            request_operation = "screen.inspect_pinned" if pinned else "screen.inspect"
            request = encode_request(request_operation, {"operation": suffix.removeprefix("pinned_")})
            status, answer = self._library().call(request_operation, request)
            report = parse_report(decode_reply(status, answer))
            if report.failure is not None:
                raise NativeCallError(1, report.failure)
            return report.result

        request = encode_request(operation, payload)
        status, answer = self._library().call(operation, request)
        return decode_reply(status, answer)

    def _library(self) -> Library:
        with self._load_lock:
            if self._native is None:
                self._native = load_library(str(self._path) if self._path is not None else library_path())

            return self._native


class _CtypesLibrary:
    def __init__(self, path: str) -> None:
        library = ctypes.CDLL(path)

        try:
            self._call = library.airflow_call
            self._free = library.airflow_reply_free
        except AttributeError as error:
            raise OSError("the native Airflow library has no entry points") from error

        self._call.restype = ctypes.c_int32
        self._call.argtypes = [
            ctypes.c_char_p,
            ctypes.c_size_t,
            ctypes.c_char_p,
            ctypes.c_size_t,
            ctypes.POINTER(_Reply),
        ]

        self._free.restype = None
        self._free.argtypes = [ctypes.POINTER(_Reply)]

    def call(self, operation: str, payload: bytes) -> tuple[int, bytes]:
        operation_bytes = operation.encode("utf-8")
        reply = _Reply()

        status = self._call(
            operation_bytes, len(operation_bytes), payload, len(payload), ctypes.byref(reply)
        )

        if status != STATUS_OK:
            return status, b""

        try:
            if reply.length > MAXIMUM_MESSAGE_BYTES:
                raise OSError("the native reply is larger than the native message limit")

            answer = b"" if reply.length == 0 else ctypes.string_at(reply.data, reply.length)
        finally:
            self._free(ctypes.byref(reply))

        return STATUS_OK, answer


def library_path() -> str:
    """The native library path beside the interpreter, never the working directory."""
    executable = Path(sys.executable or "")

    if not executable.is_absolute():
        raise OSError("the native Airflow library needs an absolute interpreter path")

    return str(executable.parent / NATIVE_LIBRARY_NAME)


def load_library(path: str) -> Library:
    """Load the native library at `path` for this platform.

    Args:
        path: Explicit absolute library path; the default is beside the interpreter.

    Raises:
        OSError: The platform is not Windows, the path is relative or no library sits there.
    """
    if sys.platform != "win32":
        raise OSError("the native Airflow library is available on Windows only")

    library = Path(path)
    if not library.is_absolute():
        raise OSError("the native Airflow library path must be absolute")

    if not library.is_file():
        raise OSError(f"the native Airflow library is missing at {path}")

    # An absolute path makes Windows search the library's own folder, never the working directory.
    return _CtypesLibrary(str(library))


def is_within_message_limit(operation_length: int, payload_length: int) -> bool:
    """Whether the operation and payload together fit the native message limit."""
    return operation_length + payload_length <= MAXIMUM_MESSAGE_BYTES


def encode_request(operation: str, payload: dict[str, object]) -> bytes:
    """Encode `payload` as the UTF-8 JSON object the native library receives."""
    request = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")

    if not is_within_message_limit(len(operation.encode("utf-8")), len(request)):
        raise OSError("the request is larger than the native message limit")

    return request


def decode_reply(status: int, answer: bytes) -> object:
    """Decode the native reply, raising OSError for a failed or malformed call."""
    if status != STATUS_OK:
        raise NativeCallError(status)

    if len(answer) > MAXIMUM_MESSAGE_BYTES:
        raise OSError("the native reply is larger than the native message limit")

    try:
        return json.loads(answer, parse_constant=_refuse_non_finite)
    except ValueError as error:
        raise OSError("the native Airflow reply is not valid JSON") from error


def _refuse_non_finite(token: str) -> object:
    raise ValueError(f"the native Airflow reply carries {token}")
