"""Materialise tracked HEAD frontend sources for a separate regression baseline.

Never changes the working sources, dependencies, Git index or any credentials.
"""
import io
from pathlib import Path
import subprocess
import zipfile

ROOT = Path(__file__).resolve().parents[1]
DEST = ROOT / 'private/calendar-frontend-head-baseline'
archive = subprocess.check_output(['git', 'archive', '--format=zip', 'HEAD', 'frontend/src',
    'frontend/vitest.config.ts', 'frontend/package.json', 'frontend/tsconfig.app.json', 'frontend/tsconfig.json', 'frontend/tsconfig.node.json',
    'backend/enrolment_api/skills_radar/defaults.json'], cwd=ROOT)
with zipfile.ZipFile(io.BytesIO(archive)) as zipped:
    for item in zipped.infolist():
        path = (DEST / item.filename).resolve()
        assert path.is_relative_to(DEST.resolve())
        if not item.is_dir():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(zipped.read(item))
print('Original HEAD frontend sources extracted into private/calendar-frontend-head-baseline/frontend.')
