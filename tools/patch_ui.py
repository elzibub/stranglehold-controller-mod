# Same-size edits to the WooScreenSet menu data (ui_*.xxx) so the console button prompts that
# shpad un-hides in pad mode show the right icon.
#
# Prompt elements carry an empty "marker" handler naming their button (2102 B, 2105 A, 2112 X,
# 2113 Y, 2110 Start, 2109 Back, 2114-2117 LB/RB/LT/RT). A few PC-only prompts were given a
# placeholder icon that disagrees with their marker; nobody noticed because the PC renderer never
# draws pad icons. The ui_*.xxx packages are uncompressed, so edits are written in place.
#
# usage: patch_ui.py <pristine ui_xxx.xxx> <out.xxx>     (packages without edits are copied)
import sys, os, struct
sys.path.insert(0, os.path.dirname(__file__))
from ue3pkg import load_pkg
from ue3props import export_props
from screenset import pages

TAG_POLY = 0x504F4C59

# package -> [(page, POLY record offset, field, old, new, why)]
EDITS = {
    'ui_shell.xxx': [
        # main menu "Exit Game": Y marker (2113); on PC, Y (event 1011) opens the exit confirmation
        # because the console storage-device branch was compiled out. Icon was Nav_A.
        ('m_MainMenu', 0xDFB4, 'texture', 'Generic_Elements-Nav_A', 'Generic_Elements-Nav_Y',
         'main menu "Exit Game" prompt: A icon -> Y'),
    ],
    'ui_ingame.xxx': [
        # pause-menu options "Save and Exit": Start marker (2110, Start = save and exit there), but
        # a placeholder A icon. The Start icon lives in ui_shell, outside this page's texture
        # lookup chain, so hide the wrong icon instead (the B "Cancel and Exit" prompt keeps its).
        ('ig_PauseMenu', 0x2DAA4, 'flags', 0x8001, 0x8000,
         'pause options "Save and Exit" prompt: hide placeholder A icon'),
    ],
}


def plan(path):
    """Return [(file offset, old bytes, new bytes, why)] for this package."""
    edits = EDITS.get(os.path.basename(path).lower(), [])
    if not edits:
        return []
    p = load_pkg(path)
    if p.chunks or p.d[4:8] == b'\x00\x00\x02\x00':
        raise SystemExit(f'{path}: compressed package, expected a plain one')
    i = [k for k, e in enumerate(p.exports) if p.clsname(e) == 'WooScreenSet'][0]
    raw = [pr for pr in export_props(p, i + 1) if pr.name == 'RawData'][0]
    blob_off = raw.value_off + 4
    blob = p.d[blob_off: raw.value_off + raw.size]
    by_name = {pg.name: pg for pg in pages(blob)}
    out = []
    for page, rec, field, old, new, why in edits:
        pg = by_name[page]
        if struct.unpack_from('<I', pg.d, rec)[0] != TAG_POLY:
            raise SystemExit(f'{page}: no POLY record at {rec:#x}')
        if field == 'texture':
            fo, cur = rec + 0x70, pg.i(rec + 0x70)
            want_old, want_new = pg.strings.index(old), pg.strings.index(new)
        else:
            fo, cur = rec + 0x0C, pg.i(rec + 0x0C)
            want_old, want_new = old, new
        if cur not in (want_old, want_new):
            raise SystemExit(f'{page}@{rec:#x}: unexpected value {cur:#x} ({why})')
        off = blob_off + pg.off + fo
        out.append((off, struct.pack('<i', want_old), struct.pack('<i', want_new), why))
    return out


def is_patched(path):
    """True if every edit for this package is already applied."""
    data = open(path, 'rb').read()
    return all(data[off:off + 4] == new for off, old, new, why in plan(path))


def patch_file(src, dst, verbose=False):
    """Apply the edits to src and write dst. Returns a summary line."""
    data = bytearray(open(src, 'rb').read())
    edits = plan(src)
    changed = 0
    for off, old, new, why in edits:
        cur = bytes(data[off:off + 4])
        if cur == new:
            if verbose: print(f'  already: {why}')
            continue
        if cur != old:
            raise SystemExit(f'{src}@{off:#x}: unexpected bytes {cur.hex()} (wanted {old.hex()}) ({why})')
        data[off:off + 4] = new
        changed += 1
        if verbose: print(f'  {why}')
    open(dst, 'wb').write(data)
    return f'{os.path.basename(src)}: {changed} edit(s)' + ('' if edits else ' (nothing to patch, copied)')


def main():
    print(patch_file(sys.argv[1], sys.argv[2], verbose=True))


if __name__ == '__main__':
    main()
