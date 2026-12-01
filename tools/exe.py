import pefile, struct, bisect, os, pickle
import tempfile
# path to Binaries/Retail-Stranglehold.exe: pass it in, or set SH_EXE
EXE = os.environ.get('SH_EXE')
class Exe:
    def __init__(self, path=EXE):
        if not path:
            raise SystemExit('give the path to Retail-Stranglehold.exe (argument or SH_EXE=...)')
        self.pe = pe = pefile.PE(path, fast_load=True)
        self.base = pe.OPTIONAL_HEADER.ImageBase
        self.img = bytes(pe.get_memory_mapped_image())
        cache = os.path.join(tempfile.gettempdir(), 'sh_relocs_%x.pkl' % pe.FILE_HEADER.TimeDateStamp)
        if os.path.exists(cache):
            self.relocs = pickle.load(open(cache, 'rb'))
        else:
            pe.parse_data_directories(directories=[pefile.DIRECTORY_ENTRY['IMAGE_DIRECTORY_ENTRY_BASERELOC']])
            self.relocs = [r.rva for b in pe.DIRECTORY_ENTRY_BASERELOC for r in b.entries if r.type == 3]
            pickle.dump(self.relocs, open(cache, 'wb'))
        self._xref = None
    def u32(self, va): return struct.unpack_from('<I', self.img, va - self.base)[0]
    def bytes_at(self, va, n): return self.img[va - self.base: va - self.base + n]
    def xrefs(self):
        if self._xref is None:
            x = {}
            for rva in self.relocs:
                t = struct.unpack_from('<I', self.img, rva)[0]
                x.setdefault(t, []).append(self.base + rva)
            self._xref = x
        return self._xref
    def find_all(self, needle):
        out = []; i = self.img.find(needle)
        while i != -1: out.append(self.base + i); i = self.img.find(needle, i + 1)
        return out
    def wstr_va(self, s): return self.find_all(s.encode('utf-16-le') + b'\0\0')
    def read_wstr(self, va, maxn=200):
        b = self.bytes_at(va, maxn*2); s = b.decode('utf-16-le', 'replace'); return s.split('\0')[0]
    def disasm(self, va, n=200, count=0):
        from capstone import Cs, CS_ARCH_X86, CS_MODE_32
        md = Cs(CS_ARCH_X86, CS_MODE_32)
        return list(md.disasm(self.bytes_at(va, n), va, count))

def rtti_vtables(x, classname):
    """Return list of (vtable_va, col_offset) for an MSVC class (e.g. 'UWooGameViewportClient')."""
    import struct
    xr = x.xrefs()
    mangled = ('.?AV' + classname + '@@').encode() + b'\0'
    out = []
    for nva in x.find_all(mangled):
        td = nva - 8
        for col_ref in xr.get(td, []):           # COL.pTypeDescriptor at COL+12
            col = col_ref - 12
            sig, off, cdoff = struct.unpack_from('<III', x.img, col - x.base)
            if sig != 0: continue
            for vref in xr.get(col, []):         # vtable[-1] = &COL
                out.append((vref + 4, off))
    return out

def dis_func(x, va, maxlen=0x800, names=None):
    """Linear-sweep a function, stopping after a ret once no pending forward branch targets remain."""
    out = []; maxtarget = va
    for i in x.disasm(va, maxlen):
        s = f"{i.address:08x}  {i.mnemonic:7s} {i.op_str}"
        if names:
            import re
            for m in re.findall(r'0x[0-9a-f]{6,8}', i.op_str):
                v = int(m, 16)
                if v in names: s += f"   ; {names[v]}"
        out.append(s)
        if i.mnemonic.startswith('j') or i.mnemonic == 'call':
            try:
                t = int(i.op_str, 16)
                if i.mnemonic.startswith('j') and t > maxtarget: maxtarget = t
            except ValueError: pass
        if i.mnemonic in ('ret', 'jmp') and i.address >= maxtarget: break
    return out
def load_names(x):
    import pickle, os
    names = {}
    kp = os.path.join(os.environ.get('TMPDIR', '/tmp'), 'sh_keyglobals.pkl')
    if os.path.exists(kp):
        for k, g in pickle.load(open(kp, 'rb')).items(): names[g] = 'KEY_' + k; names[g+4] = 'KEY_' + k + '.Number'
    return names
