# Read UE3 Font objects (Stranglehold v375): per-character texture rectangles.
import sys, os, struct
sys.path.insert(0, os.path.dirname(__file__))
from ue3pkg import load_pkg
from ue3props import export_props

def read_struct(p, d, o):
    """Read one tagged struct element at offset o; return (dict, new_offset)."""
    out = {}
    while True:
        name = p.nm(*struct.unpack_from('<ii', d, o)); o += 8
        if name == 'None':
            return out, o
        typ = p.nm(*struct.unpack_from('<ii', d, o)); o += 8
        size, _ = struct.unpack_from('<ii', d, o); o += 8
        raw = d[o:o + size]; o += size
        out[name] = raw[0] if typ == 'ByteProperty' and size == 1 else struct.unpack_from('<i', raw)[0]

def font_info(p, idx):
    info = {'chars': [], 'textures': [], 'remapped': 0}
    for pr in export_props(p, idx):
        if pr.name == 'Characters':
            n, = struct.unpack_from('<i', p.d, pr.value_off); o = pr.value_off + 4
            for _ in range(n):
                c, o = read_struct(p, p.d, o); info['chars'].append(c)
        elif pr.name == 'Textures':
            n, = struct.unpack_from('<i', p.d, pr.value_off)
            info['textures'] = list(struct.unpack_from('<%di' % n, p.d, pr.value_off + 4))
        elif pr.name == 'IsRemapped':
            info['remapped'] = pr.value
    return info

if __name__ == '__main__':
    p = load_pkg(sys.argv[1])
    byname = {p.fullname(i + 1): i + 1 for i in range(len(p.exports))}
    a, b = font_info(p, byname[sys.argv[2]]), font_info(p, byname[sys.argv[3]])
    print('textures:', [p.fullname(t) for t in a['textures']], [p.fullname(t) for t in b['textures']])
    for cp in [0x2A, 0x3C, 0x3E, 0x5E, 0xA2, 0xA3, 0xA5, 0xA7, 0xAA, 0xAB, 0xB6, 0xBB, 0x41, 0x61]:
        ca, cb = a['chars'][cp], b['chars'][cp]
        f = lambda c: f"{c.get('USize',0):3d}x{c.get('VSize',0):<3d} @({c.get('StartU',0):3d},{c.get('StartV',0):3d}) t{c.get('TextureIndex',0)}"
        print(f"U+{cp:04X} {chr(cp)!r:6s} {sys.argv[2]}: {f(ca)}   {sys.argv[3]}: {f(cb)}   {'SAME' if ca == cb else 'DIFFERENT'}")
