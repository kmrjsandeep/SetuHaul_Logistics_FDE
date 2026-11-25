import subprocess
from pathlib import Path


def test_no_watermarks():
    root = Path(__file__).resolve().parents[2]
    result = subprocess.run(
        [str(root / 'scripts' / 'check_watermarks.sh')],
        cwd=root, capture_output=True, text=True, check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
