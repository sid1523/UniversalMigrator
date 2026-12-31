"""The checksums of zlib. Compression has no counterpart: its bytes depend on the version of the C library."""
from _umig import trap


class error(Exception):
    pass


def _table():
    table = []
    for n in range(256):
        for _ in range(8):
            n = (n >> 1) ^ 0xEDB88320 if n & 1 else n >> 1
        table.append(n)
    return table


_TABLE = _table()


def crc32(data, value=0):
    c = value ^ 0xFFFFFFFF
    for x in bytes(data):
        c = _TABLE[(c ^ x) & 255] ^ (c >> 8)
    return c ^ 0xFFFFFFFF


def adler32(data, value=1):
    a, b = value & 0xFFFF, (value >> 16) & 0xFFFF
    for x in bytes(data):
        a = (a + x) % 65521
        b = (b + a) % 65521
    return (b << 16) | a


def compress(data, /, level=-1, wbits=15):
    trap("zlib.compress")


def decompress(data, /, wbits=15, bufsize=16384):
    trap("zlib.decompress")


def compressobj(*args, **kwargs):
    trap("zlib.compressobj")


def decompressobj(*args, **kwargs):
    trap("zlib.decompressobj")
