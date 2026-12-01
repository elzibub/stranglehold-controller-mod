# Fully-compressed UE3 package container (the "<pkg>.uncompressed_size" style used by
# Stranglehold's CookedPC script/startup packages):
#   repeated groups of: u32 tag(0x9E2A83C1), u32 blocksize, u32 total_comp, u32 total_uncomp,
#                       nblocks * (u32 comp, u32 uncomp), block data...
#   then zero padding up to a 32 KiB boundary.
# Blocks are raw LZO1X streams.
import struct, sys, os, lzo

TAG = 0x9E2A83C1
PAD = 0x8000


def parse(d):
    """Return list of groups; each group = dict(bs, blocks=[(coff, csz, usz)]), plus end offset."""
    groups = []; off = 0
    while off + 16 <= len(d):
        tag, bs, csz, usz = struct.unpack_from('<IIII', d, off)
        if tag == 0:
            break
        if tag != TAG:
            raise ValueError(f'bad chunk tag {tag:#x} at {off:#x}')
        nb = (usz + bs - 1) // bs
        table = [struct.unpack_from('<II', d, off + 16 + 8 * i) for i in range(nb)]
        p = off + 16 + 8 * nb
        blocks = []
        for c, u in table:
            blocks.append((p, c, u)); p += c
        if p - (off + 16 + 8 * nb) != csz:
            raise ValueError('group compressed size mismatch')
        groups.append(dict(bs=bs, usz=usz, blocks=blocks))
        off = p
    return groups, off


def decompress(d):
    groups, _ = parse(d)
    out = bytearray()
    for g in groups:
        for coff, c, u in g['blocks']:
            out += lzo.decompress(d[coff:coff + c], False, u)
    return bytes(out)


def rebuild(orig, new_plain, level=9):
    """Re-emit the container for new_plain (same length as the original plaintext),
    recompressing only blocks whose plaintext changed. Returns (bytes, changed_block_count)."""
    groups, _ = parse(orig)
    out = bytearray(); upos = 0; changed = 0
    for g in groups:
        datas, table = [], []
        for coff, c, u in g['blocks']:
            old_plain = lzo.decompress(orig[coff:coff + c], False, u)
            plain = new_plain[upos:upos + u]
            if len(plain) != u:
                raise ValueError('plaintext length changed')
            if plain == old_plain:
                comp = orig[coff:coff + c]
            else:
                comp = lzo.compress(plain, level, False)
                if lzo.decompress(comp, False, u) != plain:
                    raise RuntimeError('LZO round-trip failed')
                changed += 1
            datas.append(comp); table.append((len(comp), u)); upos += u
        out += struct.pack('<IIII', TAG, g['bs'], sum(c for c, _ in table), g['usz'])
        for c, u in table:
            out += struct.pack('<II', c, u)
        for b in datas:
            out += b
    if upos != len(new_plain):
        raise ValueError('plaintext length mismatch')
    out += b'\0' * ((-len(out)) % PAD)
    return bytes(out), changed


if __name__ == '__main__':
    # usage: lzochunks.py decompress <in.xxx> <out.upk>
    if sys.argv[1] == 'decompress':
        open(sys.argv[3], 'wb').write(decompress(open(sys.argv[2], 'rb').read()))
