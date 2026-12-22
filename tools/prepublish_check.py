"""Fail if any tracked file contains a denylisted token (usernames, real names, local paths).

The denylist lives in .prepublish-denylist (gitignored, one token per line) so the tokens
themselves never enter the repo. Git history is not checked: publish from a fresh root commit.
"""
import os, subprocess, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DENY = os.path.join(ROOT, '.prepublish-denylist')

def main():
    if not os.path.exists(DENY): sys.exit('no .prepublish-denylist; create one (one token per line)')
    tokens = [t.strip().lower() for t in open(DENY, encoding='utf-8') if t.strip() and not t.startswith('#')]
    files = subprocess.run(['git', 'ls-files'], cwd=ROOT, capture_output=True, text=True, check=True).stdout.split()
    hits = []
    for f in files:
        try: text = open(os.path.join(ROOT, f), encoding='utf-8', errors='ignore').read().lower()
        except OSError: continue
        hits += ['%s: %s' % (f, t) for t in tokens if t in text or t in f.lower()]
    print('\n'.join(hits) or 'clean: %d tracked files, %d tokens' % (len(files), len(tokens)))
    sys.exit(1 if hits else 0)

if __name__ == '__main__':
    main()
