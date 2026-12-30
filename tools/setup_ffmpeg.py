"""Expose the packaged FFmpeg binary without installing Ubuntu multimedia packages."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

import imageio_ffmpeg


def main():
    source = Path(imageio_ffmpeg.get_ffmpeg_exe()).resolve()
    result = subprocess.run([str(source), '-hide_banner', '-encoders'],
                            capture_output=True, text=True, check=True, timeout=15)
    if 'libmp3lame' not in result.stdout:
        raise RuntimeError('Packaged FFmpeg does not support MP3 encoding')
    if not any(line.split()[1:2] == ['aac'] for line in result.stdout.splitlines()):
        raise RuntimeError('Packaged FFmpeg does not support AAC encoding')
    directory = Path(os.environ.get('RUNNER_TEMP', tempfile.gettempdir()))/'sanh-ffmpeg'
    directory.mkdir(parents=True, exist_ok=True)
    target = directory/('ffmpeg.exe' if os.name == 'nt' else 'ffmpeg')
    shutil.copy2(source, target)
    target.chmod(0o755)
    with open(os.environ['GITHUB_PATH'], 'a', encoding='utf-8') as stream:
        stream.write(str(directory) + '\n')
    print(f'FFmpeg ready: {target}', flush=True)


if __name__ == '__main__':
    main()
