import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from motion.quality import MotionQualityError, validate_composite


@unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg is required for Motion composite verification")
class MotionSourcePreservationTests(unittest.TestCase):
    def test_black_video_cannot_pass_as_a_valid_composite(self):
        ffmpeg = shutil.which("ffmpeg") or "ffmpeg"
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "source.mp4"
            same = root / "same.mp4"
            black = root / "black.mp4"
            subprocess.run(
                [ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
                 "-f", "lavfi", "-i", "color=c=0x808080:s=128x128:r=12:d=2",
                 "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=2",
                 "-shortest", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
                 "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709",
                 "-c:a", "aac", "-b:a", "96k", str(source)],
                check=True, capture_output=True, timeout=90,
            )
            shutil.copyfile(source, same)
            subprocess.run(
                [ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
                 "-f", "lavfi", "-i", "color=c=black:s=128x128:r=12:d=2",
                 "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=2",
                 "-shortest", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
                 "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709",
                 "-c:a", "aac", "-b:a", "96k", str(black)],
                check=True, capture_output=True, timeout=90,
            )
            self.assertTrue(validate_composite(source, same, 2000)["verified"])
            with self.assertRaisesRegex(MotionQualityError, "изменилось вне approved Motion-сцен"):
                validate_composite(source, black, 2000)


if __name__ == "__main__":
    unittest.main()
