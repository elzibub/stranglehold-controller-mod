import struct, sys, os
def read(path):
    d = open(path,'rb').read(); off = 0
    n, = struct.unpack_from('<i', d, off); off += 4
    out = []
    while off < len(d):
        l, = struct.unpack_from('<i', d, off); off += 4
        if l < 0:  # UTF-16
            s = d[off:off-2*l].decode('utf-16-le').rstrip('\0'); off += -2*l
        else:
            s = d[off:off+l].decode('latin-1').rstrip('\0'); off += l
        out.append(s)
    return n, out
if __name__ == '__main__':
    src, dst = sys.argv[1], sys.argv[2]
    n, items = read(src)
    print("header count:", n, "strings:", len(items))
    for i in range(0, len(items)-1, 2):
        name = items[i].replace('\\','/').split('/')[-1]
        open(os.path.join(dst, name), 'w', encoding='utf-8').write(items[i+1])
        print(f"{len(items[i+1]):8d}  {items[i]}")
