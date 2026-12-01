# Minimal UE3 package reader for Stranglehold (ver 375 / licensee 25, Midway "WOO ")
import struct, sys
class Pkg:
    def __init__(self, path, data=None):
        self.path = path
        d = self.d = data if data is not None else open(path,'rb').read()
        o = 0
        tag, ver, self.hdrsize = struct.unpack_from('<III', d, o); o += 12
        assert tag == 0x9E2A83C1
        self.ver, self.lic = ver & 0xffff, ver >> 16
        self.woo, self.x1, self.x2 = d[o:o+4], *struct.unpack_from('<II', d, o+4); o += 12
        n, = struct.unpack_from('<i', d, o); o += 4
        self.folder = d[o:o+n-1].decode('latin-1'); o += n
        (self.flags, self.namecount, self.nameoff, self.expcount, self.expoff,
         self.impcount, self.impoff, self.depoff) = struct.unpack_from('<8I', d, o); o += 32
        self.guid = d[o:o+16]; o += 16
        gc, = struct.unpack_from('<i', d, o); o += 4
        self.gens = [struct.unpack_from('<3i', d, o+12*i) for i in range(gc)]; o += 12*gc
        self.engver, self.cookver, self.compflags, ncc = struct.unpack_from('<4i', d, o); o += 16
        self.chunks = [struct.unpack_from('<4i', d, o+16*i) for i in range(ncc)]; o += 16*ncc
        self.after_hdr = o
        if self.chunks:
            self._decompress_chunks()
            d = self.d
        # names
        o = self.nameoff; self.names = []
        for i in range(self.namecount):
            n, = struct.unpack_from('<i', d, o); o += 4
            if n < 0:
                s = d[o:o-2*n].decode('utf-16-le')[:-1]; o += -2*n
            else:
                s = d[o:o+n].decode('latin-1')[:-1]; o += n
            o += 8  # flags
            self.names.append(s)
        # imports
        o = self.impoff; self.imports = []
        for i in range(self.impcount):
            cp, cpn, cn, cnn, outer, on, onn = struct.unpack_from('<7i', d, o); o += 28
            self.imports.append(dict(cpkg=self.nm(cp,cpn), cls=self.nm(cn,cnn), outer=outer, name=self.nm(on,onn)))
        # exports
        o = self.expoff; self.exports = []
        for i in range(self.expcount):
            cls, sup, outer, on, onn, arch = struct.unpack_from('<6i', d, o); o += 24
            oflags, = struct.unpack_from('<Q', d, o); o += 8
            ssize, soff = struct.unpack_from('<ii', d, o); o += 8
            ncm, = struct.unpack_from('<i', d, o); o += 4
            comps = [struct.unpack_from('<3i', d, o+12*k) for k in range(ncm)]; o += 12*ncm
            eflags, = struct.unpack_from('<i', d, o); o += 4
            ng, = struct.unpack_from('<i', d, o); o += 4
            o += 4*ng
            o += 16  # package guid
            self.exports.append(dict(cls=cls, sup=sup, outer=outer, name=self.nm(on,onn), arch=arch,
                                     oflags=oflags, size=ssize, off=soff, eflags=eflags))
        self.exp_end = o
    def _decompress_chunks(self):
        import lzo
        out = bytearray(self.d[:self.chunks[0][0]])
        for uoff, usz, coff, csz in self.chunks:
            c = self.d[coff:coff+csz]
            tag, bs, tc, tu = struct.unpack_from('<IIII', c, 0); p = 16
            nb = (tu + bs - 1)//bs
            blocks = [struct.unpack_from('<II', c, p+8*i) for i in range(nb)]; p += 8*nb
            buf = bytearray()
            for bc, bu in blocks:
                buf += lzo.decompress(c[p:p+bc], False, bu); p += bc
            assert len(out) == uoff, (len(out), uoff)
            out += buf
        self.d = bytes(out)
    def nm(self, i, n=0):
        s = self.names[i] if 0 <= i < len(self.names) else f'<badname {i}>'
        return s if n == 0 else f'{s}_{n-1}'
    def objname(self, idx):
        if idx == 0: return 'None'
        if idx > 0: return self.exports[idx-1]['name']
        return self.imports[-idx-1]['name']
    def fullname(self, idx):
        parts = []
        while idx != 0:
            if idx > 0:
                e = self.exports[idx-1]; parts.append(e['name']); idx = e['outer']
            else:
                im = self.imports[-idx-1]; parts.append(im['name']); idx = im['outer']
        return '.'.join(reversed(parts))
    def clsname(self, e):
        return self.objname(e['cls']) if e['cls'] else 'Class'


def load_pkg(path):
    """Open a package, transparently inflating fully-compressed (.uncompressed_size) ones."""
    import os
    data = open(path, 'rb').read()
    if os.path.exists(path + '.uncompressed_size') or data[4:8] == b'\x00\x00\x02\x00':
        from lzochunks import decompress
        data = decompress(data)
    return Pkg(path, data)


if __name__ == '__main__':
    p = load_pkg(sys.argv[1])
    print(f"ver={p.ver} lic={p.lic} names={p.namecount} imports={p.impcount} exports={p.expcount} chunks={len(p.chunks)} exp_end=0x{p.exp_end:x} depoff=0x{p.depoff:x} flags=0x{p.flags:x}")
    if len(sys.argv) > 2 and sys.argv[2] == 'exports':
        for i, e in enumerate(p.exports):
            print(f"{i+1:5d} {p.clsname(e):32s} {p.fullname(i+1):60s} size={e['size']} off=0x{e['off']:x}")
    if len(sys.argv) > 2 and sys.argv[2] == 'imports':
        for i, im in enumerate(p.imports):
            print(f"{-i-1:5d} {im['cpkg']}.{im['cls']:20s} {p.fullname(-i-1)}")
