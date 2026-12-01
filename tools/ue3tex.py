# Decode Stranglehold Texture2D exports (DXT1/DXT5/A8R8G8B8/G8, LZO bulk data) to RGBA / PNG.
import sys, os, struct, zlib
sys.path.insert(0, os.path.dirname(__file__))
from ue3pkg import load_pkg
from ue3props import read_props
import lzochunks

PF = {2: 'A8R8G8B8', 3: 'G8', 5: 'DXT1', 6: 'DXT3', 7: 'DXT5'}

def _rgb565(c):
    r, g, b = (c >> 11) & 31, (c >> 5) & 63, c & 31
    return (r << 3 | r >> 2, g << 2 | g >> 4, b << 3 | b >> 2)

def _dxt(data, w, h, fmt):
    out = bytearray(w * h * 4); bs = 8 if fmt == 'DXT1' else 16; o = 0
    for by in range(0, h, 4):
        for bx in range(0, w, 4):
            blk = data[o:o + bs]; o += bs
            alpha = [255] * 16
            if fmt == 'DXT5':
                a0, a1 = blk[0], blk[1]
                bits = int.from_bytes(blk[2:8], 'little')
                pal = [a0, a1] + ([((6 - i) * a0 + (i + 1) * a1) // 7 for i in range(6)] if a0 > a1
                                  else [((4 - i) * a0 + (i + 1) * a1) // 5 for i in range(4)] + [0, 255])
                alpha = [pal[(bits >> (3 * i)) & 7] for i in range(16)]
                cb = blk[8:]
            elif fmt == 'DXT3':
                bits = int.from_bytes(blk[0:8], 'little')
                alpha = [((bits >> (4 * i)) & 15) * 17 for i in range(16)]
                cb = blk[8:]
            else:
                cb = blk
            c0, c1, idx = struct.unpack('<HHI', cb)
            p0, p1 = _rgb565(c0), _rgb565(c1)
            if c0 > c1 or fmt != 'DXT1':
                cols = [p0, p1, tuple((2 * a + b) // 3 for a, b in zip(p0, p1)), tuple((a + 2 * b) // 3 for a, b in zip(p0, p1))]
            else:
                cols = [p0, p1, tuple((a + b) // 2 for a, b in zip(p0, p1)), (0, 0, 0)]
            for i in range(16):
                x, y = bx + (i & 3), by + (i >> 2)
                if x < w and y < h:
                    r, g, b = cols[(idx >> (2 * i)) & 3]
                    a = alpha[i] if not (fmt == 'DXT1' and c0 <= c1 and (idx >> (2 * i)) & 3 == 3) else 0
                    out[(y * w + x) * 4:(y * w + x) * 4 + 4] = bytes((r, g, b, a))
    return bytes(out)

def decode_texture(p, idx):
    """Return (w, h, rgba bytes, format name) for the top mip of export #idx."""
    e = p.exports[idx - 1]
    _, props, o = read_props(p, e['off'], e['off'] + e['size'])
    pv = {pr.name: pr.value for pr in props}
    fmt = PF.get(pv.get('Format', 0), str(pv.get('Format')))
    d = p.d
    o += 16                                  # empty SourceArt bulk data header
    nmips, = struct.unpack_from('<i', d, o); o += 4
    flags, count, disk, _ = struct.unpack_from('<4i', d, o); o += 16
    payload = d[o:o + disk]; o += disk
    w, h = struct.unpack_from('<ii', d, o)
    if flags & 0x10:
        payload = lzochunks.decompress(payload)
    if fmt in ('DXT1', 'DXT3', 'DXT5'):
        rgba = _dxt(payload, w, h, fmt)
    elif fmt == 'A8R8G8B8':
        rgba = bytes(b for i in range(0, len(payload), 4) for b in (payload[i + 2], payload[i + 1], payload[i], payload[i + 3]))
    elif fmt == 'G8':
        rgba = bytes(b for g in payload for b in (g, g, g, 255))
    else:
        raise ValueError(f'unsupported format {fmt}')
    return w, h, rgba, fmt

def write_png(path, w, h, rgba, bg=None):
    """Write RGBA; with bg=(r,g,b) composite alpha onto that colour first (easier to view)."""
    if bg:
        px = bytearray()
        for i in range(0, len(rgba), 4):
            r, g, b, a = rgba[i:i + 4]
            px += bytes((r * a + bg[0] * (255 - a)) // 255 for r, bg_ in ((r, bg[0]),)) if False else bytes((
                (r * a + bg[0] * (255 - a)) // 255, (g * a + bg[1] * (255 - a)) // 255, (b * a + bg[2] * (255 - a)) // 255, 255))
        rgba = bytes(px)
    raw = b''.join(b'\0' + rgba[y * w * 4:(y + 1) * w * 4] for y in range(h))
    def chunk(t, data):
        return struct.pack('>I', len(data)) + t + data + struct.pack('>I', zlib.crc32(t + data) & 0xffffffff)
    open(path, 'wb').write(b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 6, 0, 0, 0))
                           + chunk(b'IDAT', zlib.compress(raw, 9)) + chunk(b'IEND', b''))

if __name__ == '__main__':
    # usage: ue3tex.py <package> <export full name> <out.png>
    p = load_pkg(sys.argv[1])
    byname = {p.fullname(i + 1): i + 1 for i in range(len(p.exports))}
    w, h, rgba, fmt = decode_texture(p, byname[sys.argv[2]])
    write_png(sys.argv[3], w, h, rgba, bg=(40, 40, 40))
    print(sys.argv[2], fmt, w, h, '->', sys.argv[3])
