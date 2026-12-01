# UE3 tagged-property reader for Stranglehold packages (ver 375 / licensee 25).
# read_props() returns (netindex, [Prop], end_offset); each Prop records where its value
# lives in the package buffer so callers can patch values in place.
import struct, sys, os
sys.path.insert(0, os.path.dirname(__file__))
from ue3pkg import Pkg, load_pkg


class Prop:
    __slots__ = ('name', 'index', 'type', 'size', 'value', 'value_off', 'extra')

    def __init__(self, name, index, typ, size, value, value_off, extra=None):
        self.name, self.index, self.type, self.size = name, index, typ, size
        self.value, self.value_off, self.extra = value, value_off, extra

    def key(self):
        return self.name if not self.index else f'{self.name}[{self.index}]'


def read_props(p, off, end):
    d = p.d; o = off
    netidx, = struct.unpack_from('<i', d, o); o += 4
    props = []
    while o < end:
        ni, nn = struct.unpack_from('<ii', d, o); o += 8
        name = p.nm(ni, nn)
        if name == 'None':
            break
        ti, tn = struct.unpack_from('<ii', d, o); o += 8
        typ = p.nm(ti, tn)
        size, aidx = struct.unpack_from('<ii', d, o); o += 8
        extra = None
        if typ == 'StructProperty':
            si, sn = struct.unpack_from('<ii', d, o); o += 8
            extra = p.nm(si, sn)
        if typ == 'BoolProperty':            # value stored in the tag (UBOOL, 4 bytes)
            v, = struct.unpack_from('<i', d, o)
            props.append(Prop(name, aidx, typ, 4, bool(v), o)); o += 4
            continue
        raw = d[o:o + size]
        props.append(Prop(name, aidx, typ, size, decode(p, typ, raw, extra), o, extra))
        o += size
    return netidx, props, o


def decode(p, typ, raw, extra):
    if typ == 'IntProperty':
        return struct.unpack('<i', raw)[0]
    if typ == 'FloatProperty':
        return round(struct.unpack('<f', raw)[0], 6)
    if typ == 'NameProperty':
        return p.nm(*struct.unpack('<ii', raw))
    if typ in ('ObjectProperty', 'ClassProperty'):
        return ('obj', struct.unpack('<i', raw)[0])
    if typ == 'ByteProperty':
        return raw[0] if len(raw) == 1 else p.nm(*struct.unpack('<ii', raw))
    if typ == 'StrProperty':
        n = struct.unpack_from('<i', raw)[0]
        if n < 0:
            return raw[4:4 - 2 * n].decode('utf-16-le').rstrip('\0')
        return raw[4:4 + n].decode('latin-1').rstrip('\0')
    if typ == 'ArrayProperty':
        n = struct.unpack_from('<i', raw)[0]; body = raw[4:]
        if n == 0:
            return []
        if len(body) == 4 * n:
            return [('obj', v) for v in struct.unpack('<%di' % n, body)]
        if len(body) == 8 * n:
            return [p.nm(*struct.unpack_from('<ii', body, 8 * k)) for k in range(n)]
        return ('rawarray', n, body.hex())
    if typ == 'StructProperty':
        return (extra, raw.hex())
    return (typ, raw.hex())


def export_props(p, idx):
    """Props of export #idx (1-based)."""
    e = p.exports[idx - 1]
    return read_props(p, e['off'], e['off'] + e['size'])[1]


def fmt(p, v):
    if isinstance(v, tuple) and len(v) == 2 and v[0] == 'obj':
        i = v[1]
        if i == 0:
            return 'None'
        if not (-len(p.imports) <= i <= len(p.exports)):
            return str(i)
        cls = p.clsname(p.exports[i - 1]) if i > 0 else p.imports[-i - 1]['cls']
        return f"{cls}'{p.fullname(i)}'"
    if isinstance(v, list):
        return '[' + ', '.join(fmt(p, x) for x in v) + ']'
    return repr(v)


if __name__ == '__main__':
    p = load_pkg(sys.argv[1]); flt = sys.argv[2] if len(sys.argv) > 2 else ''
    for i, e in enumerate(p.exports):
        fn = p.fullname(i + 1)
        if flt and not fn.startswith(flt):
            continue
        if e['size'] <= 0:
            continue
        try:
            ni, props, end = read_props(p, e['off'], e['off'] + e['size'])
        except Exception as ex:
            print(f'#{i + 1} {p.clsname(e)} {fn}: ERR {ex}')
            continue
        tail = e['off'] + e['size'] - end
        print(f'#{i + 1} {p.clsname(e)} {fn}' + (f'  (+{tail} bytes native)' if tail else ''))
        for pr in props:
            print(f'    {pr.key()} = {fmt(p, pr.value)}')
