"""Copy an explicitly selected local playlist as an opaque file. Never resolve entries."""
from __future__ import annotations

import os
import stat
import tempfile
import uuid
from pathlib import Path

MAX_BYTES = 8 * 1024 * 1024


def push_local_playlist(filename, push):
    if not filename or "://" in str(filename):
        raise ValueError("Choose a local .m3u or .m3u8 file, not a website.")
    path = Path(filename).expanduser()
    if path.suffix.lower() not in {".m3u", ".m3u8"}:
        raise ValueError("Choose a .m3u or .m3u8 playlist.")
    # Validate the selected file and snapshot a bounded number of bytes before ADB
    # sees it. Do not follow links or block on special files. No third-party URLs.
    before = path.lstat()
    if not stat.S_ISREG(before.st_mode) or not 1 <= before.st_size <= MAX_BYTES:
        raise ValueError("Select an ordinary, nonempty playlist of at most 8 MiB.")
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    with os.fdopen(os.open(path, flags), "rb") as source, tempfile.TemporaryDirectory() as tmp:
        opened = os.fstat(source.fileno())
        if not (os.path.samestat(before, opened) and stat.S_ISREG(opened.st_mode)):
            raise ValueError("The selected file changed; choose it again.")
        staged = Path(tmp) / ("selected" + path.suffix.lower())
        with staged.open("xb") as target:
            left = MAX_BYTES + 1
            while left:
                chunk = source.read(min(left, 65536))
                if not chunk:
                    break
                target.write(chunk)
                left -= len(chunk)
        after = os.fstat(source.fileno())
        if (staged.stat().st_size != opened.st_size or after.st_mtime_ns != opened.st_mtime_ns
                or after.st_size != opened.st_size or left == 0):
            raise ValueError("The playlist changed while reading; no copy was sent.")
        # An independently named destination keeps previous imports and user's files.
        remote = "/sdcard/Download/MoBox-" + uuid.uuid4().hex + path.suffix.lower()
        return push(staged, remote), remote
