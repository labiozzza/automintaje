import tempfile
import unittest
from pathlib import Path

from file_lock import lock_exclusive_nonblocking, unlock


class FileLockTests(unittest.TestCase):
    def test_nonblocking_lock_is_exclusive_and_released(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "lock"
            first = path.open("a+b")
            second = path.open("a+b")
            try:
                lock_exclusive_nonblocking(first)
                with self.assertRaises(BlockingIOError):
                    lock_exclusive_nonblocking(second)
                unlock(first)
                lock_exclusive_nonblocking(second)
                unlock(second)
            finally:
                first.close()
                second.close()


if __name__ == "__main__":
    unittest.main()
