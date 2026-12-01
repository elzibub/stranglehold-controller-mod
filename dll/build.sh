#!/bin/sh
# Builds DFEngine.dll (shpad) with clang + lld-link; no Windows SDK or MinGW needed.
set -eu
cd "$(dirname "$0")"
mkdir -p build
llvm-dlltool -m i386 -k -d kernel32.def -l build/kernel32.lib
llvm-dlltool -m i386 -k -d user32.def -l build/user32.lib
clang --target=i686-pc-windows-msvc -O2 -msse2 -ffreestanding -fno-builtin -fno-stack-protector \
      -fno-math-errno -fno-unwind-tables -fno-asynchronous-unwind-tables -Wall -Wextra -Wno-unused-parameter \
      -c shpad.c -o build/shpad.obj
lld-link /nologo /dll /nodefaultlib /entry:DllMain /machine:x86 /subsystem:windows \
         /def:DFEngine.def /out:build/DFEngine.dll build/shpad.obj build/kernel32.lib build/user32.lib
echo "built $(pwd)/build/DFEngine.dll"
