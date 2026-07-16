import tempfile
import unittest
from pathlib import Path

from core.utils.temp_audio_cleanup import cleanup_temp_wav_files


class TempAudioCleanupTests(unittest.TestCase):
    def test_only_removes_wav_files_from_temp_directory(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            temp_path = Path(temp_dir)
            wav_file = temp_path / "voice.wav"
            upper_wav_file = temp_path / "voice.WAV"
            log_file = temp_path / "server.log"
            nested_dir = temp_path / "nested"
            nested_wav_file = nested_dir / "keep.wav"

            nested_dir.mkdir()
            wav_file.write_bytes(b"wav")
            upper_wav_file.write_bytes(b"wav")
            log_file.write_text("log", encoding="utf-8")
            nested_wav_file.write_bytes(b"wav")

            deleted_files, failed_files = cleanup_temp_wav_files(temp_path)

            self.assertEqual(set(deleted_files), {wav_file, upper_wav_file})
            self.assertEqual(failed_files, [])
            self.assertFalse(wav_file.exists())
            self.assertFalse(upper_wav_file.exists())
            self.assertTrue(log_file.exists())
            self.assertTrue(nested_wav_file.exists())

    def test_missing_temp_directory_is_ignored(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            missing_path = Path(temp_dir) / "missing"

            deleted_files, failed_files = cleanup_temp_wav_files(missing_path)

            self.assertEqual(deleted_files, [])
            self.assertEqual(failed_files, [])


if __name__ == "__main__":
    unittest.main()
