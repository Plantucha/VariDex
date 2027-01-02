# SPDX-License-Identifier: Apache-2.0
"""Write BGZF, the packed form of a genome VCF, with the same bytes on each computer.

The blocks hold the bytes as they are, with no compression. A compressor can change its
output with its version, and the made-up person must be equal byte for byte.
"""

import struct
import zlib

BLOCK = 60_000
HEAD = b"\x1f\x8b\x08\x04\x00\x00\x00\x00\x00\xff\x06\x00BC\x02\x00"
END = bytes.fromhex("1f8b08040000000000ff0600424302001b0003000000000000000000")


def _block(data: bytes) -> bytes:
    size = len(data)
    stored = b"\x01" + struct.pack("<HH", size, size ^ 0xFFFF) + data
    total = len(HEAD) + 2 + len(stored) + 8
    tail = struct.pack("<II", zlib.crc32(data), size)
    return HEAD + struct.pack("<H", total - 1) + stored + tail


def pack(data: bytes) -> bytes:
    """Return the data as BGZF with its end mark."""
    parts = (data[start : start + BLOCK] for start in range(0, len(data), BLOCK))
    return b"".join(map(_block, parts)) + END
