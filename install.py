#!/usr/bin/env python3
"""Install, update or remove the Stranglehold controller mod.

usage:
  python install.py "<Stranglehold folder>"               install (or update) the mod
  python install.py --uninstall "<Stranglehold folder>"   put the original files back

The Stranglehold folder is the one that contains Binaries and StrangleholdGame, for example
"C:\\GOG Games\\Stranglehold". Before anything is changed, the original files are copied to
<Stranglehold folder>/shpad-backup; --uninstall restores them from there.
"""
import argparse
import os
import re
import shutil
import struct
import subprocess
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
DLL = os.path.join(ROOT, 'dll', 'build', 'DFEngine.dll')
BUILD_SH = os.path.join(ROOT, 'dll', 'build.sh')
INI = os.path.join(ROOT, 'dll', 'shpad.ini')
OFFSETS = os.path.join(ROOT, 'dll', 'offsets.h')
UI_PACKAGES = ['ui_shell.xxx', 'ui_ingame.xxx']
sys.path.insert(0, os.path.join(ROOT, 'tools'))


def die(msg):
    sys.exit('error: ' + msg)


class Game:
    def __init__(self, path):
        self.root = os.path.abspath(path)
        self.bin = os.path.join(self.root, 'Binaries')
        self.cooked = os.path.join(self.root, 'StrangleholdGame', 'CookedPC')
        self.backup = os.path.join(self.root, 'shpad-backup')
        self.exe = os.path.join(self.bin, 'Retail-Stranglehold.exe')
        if not os.path.isfile(self.exe) or not os.path.isdir(self.cooked):
            die(f'Stranglehold not found in "{self.root}"\n'
                '       (give the folder that contains Binaries and StrangleholdGame)')

    def b(self, name): return os.path.join(self.bin, name)
    def c(self, name): return os.path.join(self.cooked, name)
    def k(self, name): return os.path.join(self.backup, name)

    def packages(self):
        """Startup_<lang>.xxx (control scripts) and the patched ui_*.xxx (menu data)."""
        startup = sorted(n for n in os.listdir(self.cooked) if re.fullmatch(r'(?i)startup_\w+\.xxx', n))
        return [(n, 'startup') for n in startup] + [(n, 'ui') for n in UI_PACKAGES]


def exe_timestamp(path):
    with open(path, 'rb') as f:
        head = f.read(4096)
    pe = struct.unpack_from('<I', head, 0x3C)[0]
    if head[pe:pe + 4] != b'PE\0\0':
        die(f'{path} is not a Windows executable')
    return struct.unpack_from('<I', head, pe + 8)[0]


def supported_timestamp():
    with open(OFFSETS) as f:
        m = re.search(r'#define\s+SH_EXE_TIMESTAMP\s+0x([0-9A-Fa-f]+)', f.read())
    return int(m[1], 16)


def is_ours(dll_path):
    with open(dll_path, 'rb') as f:
        return b'shpad' in f.read()


def replace(src, dst):
    try:
        os.replace(src, dst)
    except PermissionError:
        die(f'cannot write {dst} - close the game and try again')


def merge_ini(template, installed):
    """Keep the user's settings; append (with their comments) keys that newer versions added."""
    with open(installed, encoding='latin-1') as f:
        text = f.read()
    have = {m[1] for m in re.finditer(r'(?m)^([A-Za-z]+)=', text)}
    add, comments = [], []
    for line in open(template, encoding='latin-1').read().splitlines():
        if line.startswith(';'):
            comments.append(line)
            continue
        m = re.match(r'([A-Za-z]+)=', line)
        if m and m[1] not in have:
            add += comments + [line]
        comments = []
    if add:
        with open(installed, 'a', encoding='latin-1') as f:
            f.write(('' if text.endswith('\n') or not text else '\n') + '\n'.join(add) + '\n')
    return [l.split('=')[0] for l in add if not l.startswith(';')]


def ensure_dll():
    if os.path.isfile(DLL):
        return
    if os.name != 'nt' and all(shutil.which(t) for t in ('clang', 'lld-link', 'llvm-dlltool')):
        print('building DFEngine.dll ...', flush=True)
        if subprocess.run(['sh', BUILD_SH]).returncode == 0 and os.path.isfile(DLL):
            return
        die('building DFEngine.dll failed (see the output above). Use a release download,\n'
            '       which includes the DLL.')
    die('dll/build/DFEngine.dll is missing. Use a release download (it includes the DLL),\n'
        '       or build it with dll/build.sh (needs clang, lld and llvm-dlltool).')


def install(game, force):
    ts, want = exe_timestamp(game.exe), supported_timestamp()
    if ts != want and not force:
        die(f'unsupported Retail-Stranglehold.exe (timestamp {ts:#x}, expected {want:#x}).\n'
            '       Only the GOG release is supported; the mod would refuse to hook this exe.')
    try:
        import patch_startup
        import patch_ui
    except ImportError as e:
        die(f'{e}\n       install the Python dependencies first: pip install -r requirements.txt')
    ensure_dll()

    # decide where each package is patched from before touching anything: the pristine backup if
    # there is one, otherwise the live file (which is backed up first, unless it is already patched)
    plan = []
    for name, kind in game.packages():
        mod = patch_startup if kind == 'startup' else patch_ui
        live, saved = game.c(name), game.k(name)
        if not os.path.isfile(live):
            die(f'missing {live}')
        if os.path.isfile(saved):
            plan.append((name, mod, saved, False))
        elif mod.is_patched(live):
            print(f'warning: {name} is already patched and has no backup; uninstall cannot restore it')
            plan.append((name, mod, live, False))
        else:
            plan.append((name, mod, saved, True))

    if not os.path.isfile(game.b('DFEngine_orig.dll')) and is_ours(game.b('DFEngine.dll')):
        die('Binaries/DFEngine.dll is the mod but DFEngine_orig.dll is gone; '
            'restore the game files (GOG Galaxy: Verify / Repair) and run this again')

    os.makedirs(game.backup, exist_ok=True)

    # 1. stage everything next to its destination, so a failure here leaves the game untouched.
    #    Backing up a pristine file is harmless, so that happens now too.
    staged = []                                   # (tmp, destination)
    try:
        for name, mod, src, backup_first in plan:
            if backup_first:
                shutil.copy2(game.c(name), src)
            tmp = game.c(name) + '.shpad-tmp'
            staged.append((tmp, game.c(name)))
            print(mod.patch_file(src, tmp))
        dll_tmp = game.b('DFEngine.dll.shpad-tmp')
        staged.append((dll_tmp, game.b('DFEngine.dll')))
        shutil.copyfile(DLL, dll_tmp)
    except BaseException:
        for tmp, _ in staged:
            if os.path.isfile(tmp):
                os.remove(tmp)
        print('error: patching failed; no game files were changed', file=sys.stderr)
        raise

    # 2. the injector: our DFEngine.dll forwards CreateDFEngine to the original, renamed
    if not os.path.isfile(game.b('DFEngine_orig.dll')):
        shutil.copy2(game.b('DFEngine.dll'), game.k('DFEngine.dll'))
        replace(game.b('DFEngine.dll'), game.b('DFEngine_orig.dll'))
    elif not os.path.isfile(game.k('DFEngine.dll')):
        shutil.copy2(game.b('DFEngine_orig.dll'), game.k('DFEngine.dll'))
    if os.path.isfile(game.b('shpad.ini')):
        added = merge_ini(INI, game.b('shpad.ini'))
        print('installed DFEngine.dll; kept your shpad.ini' +
              (f' (added new settings: {", ".join(added)})' if added else ''))
    else:
        shutil.copyfile(INI, game.b('shpad.ini'))
        print('installed DFEngine.dll and shpad.ini')

    # 3. swap in the staged DLL, control scripts (Startup_<lang>.xxx) and menu data (ui_*.xxx)
    for tmp, dst in staged:
        replace(tmp, dst)

    print(f'done. Originals are in {game.backup}\n'
          'Launch the game; Binaries/shpad.log shows what the mod did.')


def uninstall(game):
    if os.path.isfile(game.b('DFEngine_orig.dll')):
        replace(game.b('DFEngine_orig.dll'), game.b('DFEngine.dll'))
        print('restored DFEngine.dll')
    elif os.path.isfile(game.b('DFEngine.dll')) and is_ours(game.b('DFEngine.dll')):
        if not os.path.isfile(game.k('DFEngine.dll')):
            die('cannot find the original DFEngine.dll; restore it with GOG Galaxy (Verify / Repair)')
        shutil.copy2(game.k('DFEngine.dll'), game.b('DFEngine.dll'))
        print('restored DFEngine.dll from the backup')
    for name in ('shpad.ini', 'shpad.log'):
        if os.path.isfile(game.b(name)):
            os.remove(game.b(name))
    for name, kind in game.packages():
        if os.path.isfile(game.k(name)):
            shutil.copy2(game.k(name), game.c(name) + '.shpad-tmp')
            replace(game.c(name) + '.shpad-tmp', game.c(name))
            print(f'restored {name}')
    print(f'uninstalled. The backups are still in {game.backup}; delete that folder if you like.')


def main():
    ap = argparse.ArgumentParser(description='Install or remove the Stranglehold controller mod.')
    ap.add_argument('game', help='the Stranglehold folder (the one containing Binaries)')
    ap.add_argument('--uninstall', action='store_true', help='restore the original game files')
    ap.add_argument('--force', action='store_true', help='install even if the exe version is unknown')
    a = ap.parse_args()
    game = Game(a.game)
    uninstall(game) if a.uninstall else install(game, a.force)


if __name__ == '__main__':
    main()
