"""Python runtime source for translated sequential C# console Task programs."""

PYTHON_RUNTIME = r'''
import codecs as _cs_codecs
from contextlib import ExitStack as _cs_ExitStack
import os as _cs_os
import signal as _cs_signal
import sys as _cs_sys
import time as _cs_time


def _cs_wrap(value, bits):
    sign = 1 << (bits - 1)
    return (value + sign) % (sign << 1) - sign


def _cs_range(array, start, count):
    if start < 0 or count < 0 or start + count > len(array):
        raise IndexError('array segment is outside bounds')
    return slice(start, start + count)


def _cs_index(array, index):
    if index < 0:
        raise IndexError('array index is outside bounds')
    return array[index]


def _cs_array(kind, length):
    if length < 0:
        raise OverflowError('negative array length')
    return bytearray(length) if kind == 'byte' else ['\0'] * length


class _CSOperationCanceled(Exception):
    pass


class _CSCancellationToken:
    IsCancellationRequested = False

    def check(self):
        if self.IsCancellationRequested:
            raise _CSOperationCanceled('The operation was canceled.')


class _CSCancellationSource:
    def __init__(self):
        self._token = _CSCancellationToken()
        self._disposed = False

    @property
    def Token(self):
        if self._disposed:
            raise RuntimeError('The CancellationTokenSource has been disposed.')
        return self._token

    def Cancel(self):
        self.Token.IsCancellationRequested = True

    def __enter__(self):
        return self

    def __exit__(self, *_exception):
        self._disposed = True


def _cs_delay(milliseconds, token):
    if milliseconds < -1:
        raise ValueError('delay must be at least -1 milliseconds')
    deadline = float('inf') if milliseconds == -1 else _cs_time.monotonic() + milliseconds / 1000
    while True:
        token.check()
        remaining = deadline - _cs_time.monotonic()
        if remaining <= 0:
            return
        _cs_time.sleep(min(remaining, 0.02))


def _cs_file_exists(path):
    return _cs_os.path.isfile(path)


class _CSFileInfo:
    def __init__(self, path):
        self.path = path

    @property
    def Length(self):
        return _cs_os.stat(self.path).st_size


def _cs_open_stream(path, share):
    if _cs_os.name != 'nt':
        return open(path, 'rb', buffering=0)

    # Use a Win32 handle so read/write/delete sharing is preserved. The
    # Python CRT open API cannot request all FileShare combinations.
    import ctypes
    from ctypes import wintypes
    import msvcrt

    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.CreateFileW.argtypes = [
        wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
        wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE,
    ]
    kernel.CreateFileW.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.CloseHandle.restype = wintypes.BOOL
    handle = kernel.CreateFileW(path, 0x80000000, share, None, 3, 0x80, None)
    if handle == ctypes.c_void_p(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        descriptor = msvcrt.open_osfhandle(handle, _cs_os.O_RDONLY | _cs_os.O_BINARY)
    except BaseException:
        kernel.CloseHandle(handle)
        raise
    try:
        return _cs_os.fdopen(descriptor, 'rb', buffering=0)
    except BaseException:
        _cs_os.close(descriptor)
        raise


class _CSFileStream:
    def __init__(self, path, mode, access, share):
        if mode != 1 or access != 1:
            raise ValueError('only file open for reading is supported')
        self.file = _cs_open_stream(path, share)

    @property
    def Length(self):
        return _cs_os.fstat(self.file.fileno()).st_size

    def Seek(self, position, origin):
        return self.file.seek(position, origin)

    def ReadAsync(self, buffer, start, count, token):
        token.check()
        return self.file.readinto(memoryview(buffer)[_cs_range(buffer, start, count)])

    def __enter__(self):
        return self

    def __exit__(self, *_exception):
        self.file.close()


class _CSDecoder:
    def __init__(self, encoding):
        self.decoder = _cs_codecs.getincrementaldecoder(encoding)(errors='replace')

    def Reset(self):
        self.decoder.reset()

    def GetChars(self, buffer, start, count, chars, char_start):
        value = self.decoder.decode(buffer[_cs_range(buffer, start, count)], final=False)
        data = value.encode('utf-16-le')
        units = [chr(data[i] | data[i + 1] << 8) for i in range(0, len(data), 2)]
        chars[_cs_range(chars, char_start, len(units))] = units
        return len(units)


class _CSConsoleCancelEvent:
    Cancel = False


class _CSConsole:
    def __init__(self):
        self.handlers = []

    @property
    def output_encoding(self):
        return _cs_sys.stdout.encoding

    @output_encoding.setter
    def output_encoding(self, encoding):
        for stream in (_cs_sys.stdout, _cs_sys.stderr):
            if hasattr(stream, 'reconfigure'):
                stream.reconfigure(encoding=encoding)

    def line(self, value):
        print(value, flush=True)

    def error_line(self, value):
        print(value, file=_cs_sys.stderr, flush=True)

    def write(self, chars, start, count):
        text = ''.join(chars[_cs_range(chars, start, count)])
        display = text.encode('utf-16-le', 'surrogatepass').decode('utf-16-le', 'replace')
        print(display, end='', flush=True)

    def add_cancel_handler(self, handler):
        if not self.handlers:
            _cs_signal.signal(_cs_signal.SIGINT, self._cancel)
            if hasattr(_cs_signal, 'SIGBREAK'):
                _cs_signal.signal(_cs_signal.SIGBREAK, self._cancel)
        self.handlers.append(handler)

    def _cancel(self, _signal, _frame):
        event = _CSConsoleCancelEvent()
        for handler in self.handlers:
            handler(None, event)
        if not event.Cancel:
            raise KeyboardInterrupt


_cs_console = _CSConsole()
'''
