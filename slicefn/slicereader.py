#!/usr/bin/env python3
import argparse
import os
import shutil
import subprocess
import sys

SUFFIXES = (".slicec", ".sliceindex", ".slicefn", ".c")


def strip_unit(target):
    for suf in SUFFIXES:
        if target.endswith(suf):
            return target[: -len(suf)]
    return target


def clean(data):
    lines = []
    for line in data.split(b"\n"):
        line = line.rstrip(b" \t")
        if line:
            lines.append(line)
    return b"\n".join(lines) + b"\n" if lines else b""


def strip_padding(data):
    # Drop aligned 16-byte steps consisting only of ASCII spaces.
    out = bytearray()
    for i in range(0, len(data), 16):
        step = data[i:i + 16]
        if step != b" " * 16:
            out += step
    return clean(bytes(out))


def read_stripped(path):
    if not os.path.isfile(path):
        print(f"slicereader.py: missing file: {path}", file=sys.stderr)
        sys.exit(1)
    with open(path, "rb") as f:
        return strip_padding(f.read())


def main():
    p = argparse.ArgumentParser(
        description="Read a slice unit with padding removed (.slicec, .sliceindex, optional --fn for .slicefn) formatted with clang-format."
    )
    p.add_argument("target", help="Slice unit path (base path or .c/.slicec/.sliceindex/.slicefn)")
    p.add_argument("--fn", action="store_true", help="Also include .slicefn definitions")
    args = p.parse_args()

    base = strip_unit(args.target)
    parts = [f"{base}.slicec", f"{base}.sliceindex"]
    if args.fn:
        parts.append(f"{base}.slicefn")

    chunks = [read_stripped(path) for path in parts]
    data = b"\n".join(chunks)

    clang_format = shutil.which("clang-format")
    if not clang_format:
        sys.stdout.buffer.write(clean(data))
        return
    fmt = subprocess.run(
        [clang_format, f"--assume-filename={base}.c"],
        input=data,
        check=False,
    )
    if fmt.returncode != 0:
        sys.exit(fmt.returncode)


if __name__ == "__main__":
    main()
