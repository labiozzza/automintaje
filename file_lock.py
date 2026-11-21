"""Small cross-platform, non-blocking exclusive file locks."""

import errno
import os
import sys


def _fd(handle):
    return handle if isinstance(handle, int) else handle.fileno()


def lock_exclusive_nonblocking(handle):
    fd = _fd(handle)
    if os.name == "nt":
        import msvcrt

        if os.fstat(fd).st_size == 0:
            os.write(fd, b"\0")
        os.lseek(fd, 0, os.SEEK_SET)
        try:
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        except OSError as exc:
            if exc.errno in {errno.EACCES, errno.EDEADLK, errno.EAGAIN} or getattr(exc, "winerror", None) in {33, 36}:
                raise BlockingIOError(errno.EWOULDBLOCK, "Lock is already held") from exc
            raise
        return

    import fcntl

    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)


def unlock(handle):
    fd = _fd(handle)
    if os.name == "nt":
        import msvcrt

        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        return

    import fcntl

    fcntl.flock(fd, fcntl.LOCK_UN)
