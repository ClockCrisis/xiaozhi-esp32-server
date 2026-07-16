from pathlib import Path
from typing import List, Tuple


TEMP_WAV_DIR = Path(__file__).resolve().parents[2] / "tmp"


def cleanup_temp_wav_files(
    temp_dir: Path = TEMP_WAV_DIR,
) -> Tuple[List[Path], List[Tuple[Path, OSError]]]:
    """删除服务器临时目录第一层中的 WAV 文件。"""
    temp_dir = Path(temp_dir)
    deleted_files = []
    failed_files = []

    if not temp_dir.exists():
        return deleted_files, failed_files

    try:
        entries = list(temp_dir.iterdir())
    except OSError as error:
        return deleted_files, [(temp_dir, error)]

    for file_path in entries:
        try:
            if not file_path.is_file() or file_path.suffix.lower() != ".wav":
                continue
            file_path.unlink()
            deleted_files.append(file_path)
        except OSError as error:
            failed_files.append((file_path, error))

    return deleted_files, failed_files
