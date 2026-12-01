# Reader for Stranglehold's WooScreenSet menu data (WooScreenSet.RawData in ui_*.xxx).
#
# Layout (all offsets inside a page are relative to the page's 'SDAT' tag):
#   'SSET' u32 version(0x20000) u32 ? u32 ? u32 npages u32 nameOffsets[npages] -> page names
#   per page: 'SDAT' u16 version(1) u16 0 u32 graphicsRoot u32 animTable u32 stringTable
#     stringTable: u32 count, u32 offset[count] -> NUL-terminated strings (referenced by index)
#     animTable:   u32 count, count * 0x18 { f32 speed?, ?, ?, ?, ptr targets[], ptr track }
#   graphics records (4CC tags stored byte-reversed in the file):
#     'OBJ '  +0x0c type (3 = container, 2 = interactive element), +0x10/+0x14/+0x18 ptrs,
#             +0x38/+0x3c position (f32), +0x70 nHandlers, +0x74 handler ptr[nHandlers]
#             handler block: u32 eventId, u32 nInstr, u32 ?, then nInstr * {i32 -1, u32 opcode,
#             u32 packed (branch/label info), ptr args}; args: u32 n, ptr arg[n], each arg = {u32 kind, value...}
#             (kind 0 = int literal, 9 = variable, 10 = object pointer)
#     'GROP'  group of child records, +0x20 = count
#     'POLY'  textured quad, +0x0c initial visibility flag, +0x70 texture name (string index)
#     'TEXT'  +0x10 text key (string index), +0x14 font (string index)
#   Event ids 1000-1032 propagate through objects (0x9B39B0); opcodes are dispatched by the
#   action factory 0x9B8EA0 (classes from RTTI below); >= 11000 are game-registered actions.
#
# usage: screenset.py <ui_xxx.xxx> [page-name] [--tree] [--strings]
import sys, os, struct, re
sys.path.insert(0, os.path.dirname(__file__))
from ue3pkg import load_pkg
from ue3props import export_props

OPCODES = {  # opcode -> action class (from the factory jump table + RTTI in Retail-Stranglehold.exe)
    1000: 'SetFocus', 1014: 'SetFocus', 1071: 'SetFocus',
    1002: 'Visible', 1008: 'Visible', 1009: 'Visible',
    1004: 'SendObjectEvent', 1032: 'SendObjectEvent', 1076: 'SendObjectEvent',
    1007: 'SetScreenVisible', 1072: 'SetScreenVisible',
    1016: 'PlayAnim', 1019: 'PlayAnim', 1017: 'StopAnim', 1020: 'SetAnimSpeed',
    1021: 'PlayAnimUntil', 1033: 'PlayAnimUntil', 1022: 'SnapAnim', 1064: 'SnapAnim', 1074: 'SnapAnim',
    1023: 'BlockEventsUntil', 1024: 'WaitAnim', 1056: 'WaitAnim', 1026: 'SetForward',
    1027: 'Enable', 1073: 'Enable', 1018: 'UserConfirm', 1028: 'UserConfirm', 1029: 'UserConfirm',
    1030: 'UserConfirm', 1031: 'UserConfirm', 1034: 'Math', 1038: 'Math',
    1035: 'If', 1036: 'If', 1039: 'If', 1040: 'If', 1065: 'Else', 1047: 'Sound',
    1050: 'Question', 1051: 'Question', 1052: 'Question', 1053: 'Question', 1054: 'Question', 1055: 'Question',
    1075: 'RemoveData', 1077: 'EventDataCheck', 1078: 'EventDataCheck', 1079: 'EventDataCheck',
    1090: 'LevelLoad', 1091: 'LevelLoad', 1092: 'LevelSendEvent', 11001: 'IfNavButton(game)',
}
TAGS = {b' JBO': 'OBJ', b'PORG': 'GROP', b'YLOP': 'POLY', b'TXET': 'TEXT'}


def screenset_blob(path):
    p = load_pkg(path)
    i = [k for k, e in enumerate(p.exports) if p.clsname(e) == 'WooScreenSet'][0]
    raw = [pr for pr in export_props(p, i + 1) if pr.name == 'RawData'][0]
    return p.d[raw.value_off + 4: raw.value_off + raw.size]


class Page:
    def __init__(self, blob, off, end, name):
        self.name, self.off = name, off
        self.d = blob[off:end]
        st = self.u(0x14)
        self.strings = [self.cstr(self.u(st + 4 + 4 * k)) for k in range(self.u(st))]
        self.records = sorted((m.start(), TAGS[m.group()]) for m in
                              re.finditer(b'|'.join(re.escape(t) for t in TAGS), self.d[:self.u(0x10)]))

    def u(self, o): return struct.unpack_from('<I', self.d, o)[0]
    def i(self, o): return struct.unpack_from('<i', self.d, o)[0]
    def f(self, o): return struct.unpack_from('<f', self.d, o)[0]

    def cstr(self, o):
        e = self.d.find(b'\0', o)
        return self.d[o:e].decode('latin-1')

    def s(self, idx):
        return self.strings[idx] if 0 <= idx < len(self.strings) else f'#{idx}'

    def describe(self, ptr):
        """Name a pointer target (a graphics record) for readable output."""
        for o, t in self.records:
            if o == ptr:
                if t == 'POLY': return f'POLY@{o:#x}({self.s(self.i(o + 0x70))})'
                if t == 'TEXT': return f'TEXT@{o:#x}({self.s(self.i(o + 0x10))})'
                return f'{t}@{o:#x}'
        return f'{ptr:#x}'

    def args(self, ptr):
        out = []
        if not (0 < ptr < len(self.d)): return out
        n = self.u(ptr)
        for k in range(min(n, 8)):
            a = self.u(ptr + 4 + 4 * k)
            if not (0 < a < len(self.d)): out.append('?'); continue
            kind, v = self.u(a), self.i(a + 4)
            if kind == 0: out.append(str(v))
            elif kind == 10: out.append(self.describe(v))
            elif kind == 9: out.append(f'var{v}')
            else: out.append(f'k{kind}:{v}')
        return out

    def handlers(self, obj):
        n = self.i(obj + 0x70)
        if not 0 <= n < 64: return []
        out = []
        for k in range(n):
            h = self.u(obj + 0x74 + 4 * k)
            ev, ninstr = self.u(h), self.u(h + 4)
            body = []
            o = h + 12
            for j in range(min(ninstr, 64)):
                rec = o + 16 * j
                if self.i(rec) != -1: break
                op, packed, ap = self.u(rec + 4), self.u(rec + 8), self.u(rec + 12)
                body.append(f'{OPCODES.get(op, op)}[{packed:#x}]({", ".join(self.args(ap))})')
            out.append((ev, body))
        return out


def pages(blob):
    n = struct.unpack_from('<I', blob, 16)[0]
    offs = struct.unpack_from(f'<{n}I', blob, 20)
    names = [blob[o:blob.index(b'\0', o)].decode('latin-1') for o in offs]
    starts = [m.start() for m in re.finditer(b'TADS', blob)][:n]
    ends = starts[1:] + [len(blob)]
    return [Page(blob, s, e, nm) for nm, s, e in zip(names, starts, ends)]


def annotate_trace(log_path, packages):
    """Map shpad.log 'scr page=.. h=+.. i=.. op=..' lines back to page / element names."""
    by_key = {}
    for pkg in packages:
        for pg in pages(screenset_blob(pkg)):
            pg.pkg = os.path.basename(pkg)
            by_key.setdefault(pg.u(0x14), []).append(pg)
            owner = {}
            for o, t in pg.records:
                if t == 'OBJ':
                    n = pg.i(o + 0x70)
                    for k in range(n if 0 <= n < 64 else 0):
                        owner[pg.u(o + 0x74 + 4 * k)] = o
            pg.owner = owner
    def label(pg, obj):
        texts = [pg.s(pg.i(o + 0x10)) for o, t in pg.records if t == 'TEXT' and o > obj][:1]
        return f'OBJ@{obj:#x} pos=({pg.f(obj + 0x38):.0f},{pg.f(obj + 0x3c):.0f}) "{texts[0] if texts else ""}"'
    for line in open(log_path, errors='replace'):
        m = re.match(r'scr page=([0-9A-F]+) h=\+([0-9A-F]+) i=(\d+) op=(\d+) (\w+)\((.*)\)', line.strip())
        if not m:
            continue
        key, h, i, op, nm, args = int(m[1], 16), int(m[2], 16), int(m[3]), int(m[4]), m[5], m[6]
        for pg in by_key.get(key, []):
            obj = pg.owner.get(h)
            ev = pg.u(h) if h < len(pg.d) else '?'
            args2 = re.sub(r'obj\+([0-9A-F]+)', lambda mm: pg.describe(int(mm[1], 16)), args)
            print(f'{pg.pkg}:{pg.name} {label(pg, obj) if obj else f"h+{h:#x}"} ev={ev} i={i} {nm}({args2})')


def main():
    if '--map-trace' in sys.argv:
        a = [x for x in sys.argv[1:] if x != '--map-trace']
        annotate_trace(a[0], a[1:]); return
    args = [a for a in sys.argv[1:] if not a.startswith('--')]
    blob = screenset_blob(args[0])
    for pg in pages(blob):
        if len(args) > 1 and pg.name != args[1]:
            print(f'{pg.name}') if len(args) == 1 else None
            continue
        print(f'== page {pg.name} ({len(pg.records)} records, {len(pg.strings)} strings)')
        if '--strings' in sys.argv:
            for k, s in enumerate(pg.strings): print(f'   str[{k}] {s!r}')
        if '--tree' in sys.argv:
            for o, t in pg.records:
                if t == 'OBJ':
                    print(f'  {o:#07x} OBJ type={pg.i(o + 12)} pos=({pg.f(o + 0x38):.0f},{pg.f(o + 0x3c):.0f})')
                    for ev, body in pg.handlers(o):
                        print(f'           on event {ev}: ' + ('; '.join(body) if body else '(empty)'))
                elif t == 'POLY':
                    print(f'  {o:#07x}   POLY {pg.s(pg.i(o + 0x70))} vis={pg.i(o + 0x0c)}')
                elif t == 'TEXT':
                    print(f'  {o:#07x}   TEXT {pg.s(pg.i(o + 0x10))} font={pg.s(pg.i(o + 0x14))}')
    if len(args) == 1:
        print('\n'.join(pg.name for pg in pages(blob)))


if __name__ == '__main__':
    main()
