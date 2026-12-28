#!/usr/bin/env python3
import os
import sys

SUFFIXES = (".sliceindex", ".slicefn", ".slicec", ".c")


def strip_unit(target):
    for suf in SUFFIXES:
        if target.endswith(suf):
            return target[: -len(suf)]
    return target


def list_units():
    def fail(e):
        print(f"sliceunit.py: {e}", file=sys.stderr)
        sys.exit(1)

    units = []
    for root, dirs, files in os.walk(".", onerror=fail):
        for name in dirs + files:
            if name.endswith(".slicefn"):
                path = os.path.join(root, name)
                if path.startswith("." + os.sep):
                    path = path[2:]
                units.append(path[:-len(".slicefn")])

    for u in sorted(units):
        print(u)


def init_unit(target):
    p = strip_unit(target)
    d = os.path.dirname(p)
    unit = os.path.basename(p)
    if not unit:
        print(f"sliceunit.py: invalid target: {target}", file=sys.stderr)
        sys.exit(1)
    if d:
        os.makedirs(d, exist_ok=True)

    with open(f"{p}.c", "wb") as f:
        f.write(
            f'#include "{unit}.slicec"\n#include "{unit}.sliceindex"\n#include "{unit}.slicefn"\n'.encode(
                "ascii"
            )
        )
    with open(f"{p}.slicec", "wb") as f:
        f.write(b" " * 65536)
    with open(f"{p}.slicefn", "wb") as f:
        f.write(b" " * 131072)
    with open(f"{p}.sliceindex", "wb") as f:
        f.write(b"\n" * 128)

    for ext in (".c", ".slicec", ".slicefn", ".sliceindex"):
        path = f"{p}{ext}"
        print(f"{os.path.getsize(path):>8}  {path}")


def main():
    args = sys.argv[1:]
    if not args:
        list_units()
        return
    for target in args:
        init_unit(target)


if __name__ == "__main__":
    main()
