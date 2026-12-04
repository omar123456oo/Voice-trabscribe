"""Crash-tolerant 16-bit PCM WAV writer for live recording.

The header is written first with placeholder sizes. Every chunk is flushed and fsynced, so after a
crash all acknowledged audio is on disk and `repair_header` can make the file valid again.
"""

import os
import struct
from pathlib import Path

from app.core.errors import EngineError, InvalidParams

HEADER_SIZE = 44
BITS = 16


def _header(sample_rate: int, channels: int, data_bytes: int) -> bytes:
    block_align = channels * BITS // 8
    return (
        b"RIFF"
        + struct.pack("<I", 36 + data_bytes)
        + b"WAVEfmt "
        + struct.pack("<IHHIIHH", 16, 1, channels, sample_rate, sample_rate * block_align, block_align, BITS)
        + b"data"
        + struct.pack("<I", data_bytes)
    )


class WavAppender:
    def __init__(self, path: Path, sample_rate: int, channels: int = 1):
        self.path = Path(path)
        self.sample_rate = sample_rate
        self.channels = channels
        self.data_bytes = 0
        self.next_seq = 0
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._f = open(self.path, "xb")  # never overwrite an existing file
        self._f.write(_header(sample_rate, channels, 0))
        self._sync()

    @property
    def duration_ms(self) -> int:
        return self.data_bytes * 1000 // (self.sample_rate * self.channels * BITS // 8)

    def append(self, pcm: bytes, seq: int) -> int:
        """Append one chunk. Chunks must arrive in order (seq 0, 1, 2, ...). Returns total data bytes."""
        if seq != self.next_seq:
            raise EngineError("CHUNK_OUT_OF_ORDER", f"Expected audio chunk {self.next_seq}, got {seq}")
        if not pcm or len(pcm) % (self.channels * BITS // 8):
            raise InvalidParams("pcm must contain whole 16-bit samples")
        try:
            self._f.write(pcm)
            self._sync()
        except OSError:
            self._rollback()
            raise
        self.data_bytes += len(pcm)
        self.next_seq += 1
        return self.data_bytes

    def _rollback(self) -> None:
        """Drop a partly written chunk so the next chunk starts on a sample boundary."""
        try:
            self._f.seek(HEADER_SIZE + self.data_bytes)
            self._f.truncate()
        except OSError:
            pass

    def close(self) -> None:
        if self._f.closed:
            return
        self._f.seek(0)
        self._f.write(_header(self.sample_rate, self.channels, self.data_bytes))
        self._sync()
        self._f.close()

    def _sync(self) -> None:
        self._f.flush()
        os.fsync(self._f.fileno())


def repair_header(path: Path) -> int:
    """Rewrite the size fields of a WAV file written by WavAppender after a crash. Returns duration in ms."""
    path = Path(path)
    with open(path, "r+b") as f:
        head = f.read(HEADER_SIZE)
        if len(head) < HEADER_SIZE or head[:4] != b"RIFF" or head[8:12] != b"WAVE" or head[36:40] != b"data":
            raise EngineError("CORRUPT_FILE", "The recording file header is damaged")
        channels, sample_rate = struct.unpack("<HI", head[22:28])
        block_align = channels * BITS // 8
        if channels < 1 or sample_rate < 1:
            raise EngineError("CORRUPT_FILE", "The recording file header is damaged")
        size = os.fstat(f.fileno()).st_size
        data_bytes = (size - HEADER_SIZE) // block_align * block_align
        f.truncate(HEADER_SIZE + data_bytes)
        f.seek(0)
        f.write(_header(sample_rate, channels, data_bytes))
        f.flush()
        os.fsync(f.fileno())
    return data_bytes * 1000 // (sample_rate * block_align)
