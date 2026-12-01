#!/usr/bin/env python3
"""Build DFEngine.dll and package a release zip into dist/.

The zip is the committed tree (git archive of HEAD) plus the freshly built dll/build/DFEngine.dll,
so users can run install.py without a compiler. Commit (and tag) first:
  git tag v1.0 && tools/make_release.py
"""
import os
import subprocess
import sys
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def git(*args):
    return subprocess.run(['git', *args], cwd=ROOT, check=True, capture_output=True, text=True).stdout.strip()


def main():
    if git('status', '--porcelain', '--untracked-files=no'):
        sys.exit('commit your changes first (the zip is built from HEAD)')
    subprocess.run(['sh', os.path.join(ROOT, 'dll', 'build.sh')], check=True)
    version = git('describe', '--tags', '--always')
    name = f'stranglehold-controller-mod-{version}'
    os.makedirs(os.path.join(ROOT, 'dist'), exist_ok=True)
    out = os.path.join(ROOT, 'dist', name + '.zip')
    git('archive', '--format=zip', f'--prefix={name}/', '-o', out, 'HEAD')
    with zipfile.ZipFile(out, 'a', zipfile.ZIP_DEFLATED) as z:
        z.write(os.path.join(ROOT, 'dll', 'build', 'DFEngine.dll'), f'{name}/dll/build/DFEngine.dll')
    print(f'wrote {out}')


if __name__ == '__main__':
    main()
