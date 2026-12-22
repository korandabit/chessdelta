"""Bundle SKILL.md + chessdelta.py into dist/chess-delta-profiler.zip for upload as a Claude skill."""
import os, zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
out = os.path.join(ROOT, 'dist', 'chess-delta-profiler.zip')
os.makedirs(os.path.dirname(out), exist_ok=True)
with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as z:
    for f in ('SKILL.md', 'chessdelta.py'):
        z.write(os.path.join(ROOT, f), 'chess-delta-profiler/' + f)
print('wrote', out)
