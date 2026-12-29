#!/usr/bin/env python3
"""Slice file tool: get/put/clear/at/search fixed-size source slots (size: SLOT). See SKILL.md."""
import ctypes
import mmap
import os
import re
import sys

SLOT = 1024
PAD = b" "        # 0x20: pad byte, and every byte of an empty block
EDGE = b"\n"      # 0x0A: header (byte 0 of first block) and footer (last byte of last block)
CONT = "//"       # index line: this block continues the function named on the previous line
empty_slot = PAD * SLOT

# ---- generic slot format ----

def load_index(path):
    return open(path).read().splitlines()


def save_index(path, names):
    open(path, "w").write("\n".join(names) + "\n")


def decl_name(line):
    # declaration: the identifier immediately before '('; otherwise the whole line
    p = line.find("(")
    if p < 0:
        return line
    e = p
    while e > 0 and line[e - 1] in " \t":
        e -= 1
    b = e
    while b > 0 and (line[b - 1].isalnum() or line[b - 1] == "_"):
        b -= 1
    if b == e:
        return line
    return line[b:e]


def slots_of(names, name):
    # first block is the name or a declaration; the following lines are CONT
    if not name:
        return -1, 0
    i = -1
    for n, line in enumerate(names):
        if line == name or (line != CONT and decl_name(line) == name):
            i = n
            break
    if i < 0:
        return -1, 0
    n = len(names)
    k = i + 1
    while k < n and names[k] == CONT:
        k += 1
    return i, k - i


def owner(names, slot):
    while slot > 0 and names[slot] == CONT:
        slot -= 1
    return names[slot]


def first_empty(names, need):
    n = len(names)
    i = 0
    while i < n:
        try:
            i = names.index("", i)
        except ValueError:
            return -1
        k = i + 1
        while k < n and names[k] == "":
            k += 1
        if k - i >= need:
            return i
        i = k
    return -1


def fill(mm, off, size):
    # memset the mmap to PAD; drop the buffer view so mm can resize/close
    view = ctypes.c_char.from_buffer(mm, off)
    ctypes.memset(ctypes.addressof(view), PAD[0], size)
    del view


def double_memory(names, mm):
    n = len(names)
    mm.resize(n * 2 * SLOT)
    fill(mm, n * SLOT, n * SLOT)
    names.extend([""] * n)


def pack(body):
    # header + body + pad + footer, filling whole blocks
    if isinstance(body, str):
        body = body.encode()
    if not body.endswith(b"\n"):
        body += b"\n"
    used = 1 + len(body) + 1
    cap = ((used + SLOT - 1) // SLOT) * SLOT
    return EDGE + body + PAD * (cap - used) + EDGE


def unpack(raw):
    # drop header and footer, then the pad
    return raw[1:-1].rstrip(PAD)


def pair_paths(path):
    """foo.slicefn -> (foo.slicefn, foo.sliceindex)."""
    if not path.endswith(".slicefn"):
        sys.stderr.write("not a slicefn file: %s\n" % path)
        sys.exit(1)
    return path, path[:-len(".slicefn")] + ".sliceindex"


# ---- per-extension validation (C is the only entry) ----

def check_body_c(name, body):
    text = body.decode() if isinstance(body, bytes) else body
    if not re.search(r"\b" + re.escape(name) + r"\s*\(", text):
        sys.stderr.write("%s: no signature\n" % name)
        sys.exit(1)


def declaration(body):
    # None: block comment in the header. "": no '{'.
    # Any "//" comment is outside that header, from "//" through its newline.
    # A '{' inside a stripped comment is not the opening brace. After that,
    # the first '{' on a captured line ends the header, /* in the header is
    # an error, and any other newline becomes one space. That '{' becomes ';'.
    text = body.decode() if isinstance(body, bytes) else body
    out = []
    k = 0
    n = len(text)
    while k < n:
        nl = k
        while nl < n and text[nl] not in "\n\r":
            nl += 1
        line = text[k:nl]
        cut = line.find("//")
        skipped_nl = cut >= 0
        if skipped_nl:
            line = line[:cut]
            if nl < n and text[nl] == "\r":
                nl += 1
            if nl < n and text[nl] == "\n":
                nl += 1
        if not line and skipped_nl:
            k = nl
            continue
        brace = line.find("{")
        block = line.find("/*")
        if block >= 0 and (brace < 0 or block < brace):
            return None
        if brace >= 0:
            out.append(line[:brace])
            line = "".join(out)
            if not line:
                return ""
            return line + ";"
        out.append(line)
        if not skipped_nl and nl < n:
            out.append(" ")
            if text[nl] == "\r":
                nl += 1
            if nl < n and text[nl] == "\n":
                nl += 1
        k = nl
    return ""


# ---- CLI ----

def usage():
    sys.stderr.write(
        "usage: slicefn.py <file.slicefn> get|put|clear <name>\n"
        "       slicefn.py <file.slicefn> rename <old> <new>\n"
        "       slicefn.py <file.slicefn> search <pattern>\n"
        "       slicefn.py <file.slicefn> at < offsets\n"
        "       slicefn.py <file.slicefn> rebuild\n"
    )
    sys.exit(1)


if len(sys.argv) < 3:
    usage()
SOURCE, INDEX = pair_paths(sys.argv[1])
cmd = sys.argv[2]
if cmd == "at" or cmd == "rebuild":
    name = ""
elif len(sys.argv) < (5 if cmd == "rename" else 4):
    usage()
else:
    name = sys.argv[3]
have = os.path.exists(SOURCE), os.path.exists(INDEX)
if have != (True, True):
    if cmd != "put" or have != (False, False):  # rename needs an existing pair
        sys.stderr.write("slice pair incomplete: %s %s\n" % (SOURCE, INDEX))
        sys.exit(1)
    # put on a missing pair creates it: one empty slot, grown by put as needed
    open(SOURCE, "wb").write(empty_slot)
    open(INDEX, "w").write("\n")
names = load_index(INDEX)
f = open(SOURCE, "r+b")
mm = mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_WRITE)
if len(names) * SLOT != len(mm):
    sys.stderr.write("slice size mismatch: index %d slots, file %d bytes (want %d)\n"
                     % (len(names), len(mm), len(names) * SLOT))
    sys.exit(1)
at, count = slots_of(names, name)
if cmd == "at":
    # stdin: each line starts with a byte offset (e.g. grep -bo "offset:match"); rest ignored
    out = []
    for line in sys.stdin.buffer.read().splitlines():
        m = re.match(rb"[0-9]+", line)
        if not m:
            sys.stderr.write("at: no leading byte offset: %r\n" % line)
            sys.exit(1)
        off = int(m.group())
        if off >= len(mm):
            sys.stderr.write("at: offset %d past end (%d bytes)\n" % (off, len(mm)))
            sys.exit(1)
        out.append(owner(names, off // SLOT) + "\n")
    sys.stdout.write("".join(out))
elif cmd == "get":
    if at < 0:
        sys.stderr.write("%s: not found\n" % name)
        sys.exit(1)
    sys.stdout.buffer.write(unpack(mm[at * SLOT : (at + count) * SLOT]))
elif cmd == "put" or cmd == "rename":
    old = name
    if cmd == "rename":
        # rename the function in its signature; the body then goes through put
        new = sys.argv[4]
        if at < 0:
            sys.stderr.write("%s: not found\n" % name)
            sys.exit(1)
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", new):
            sys.stderr.write("%s: not a function name\n" % new)
            sys.exit(1)
        if slots_of(names, new)[0] >= 0:
            sys.stderr.write("%s: already exists\n" % new)
            sys.exit(1)
        text = unpack(mm[at * SLOT : (at + count) * SLOT]).decode()
        brace = text.find("{")
        hit = None
        for m in re.finditer(r"\b" + re.escape(name) + r"(?=\s*\()", text):
            if brace >= 0 and m.start() > brace:
                break
            if "//" not in text[text.rfind("\n", 0, m.start()) + 1 : m.start()]:
                hit = m
                break
        if hit is None:
            sys.stderr.write("%s: no signature\n" % name)
            sys.exit(1)
        body = (text[: hit.start()] + new + text[hit.end() :]).encode()
        name = new
    else:
        body = sys.stdin.buffer.read()
    label = declaration(body)
    if label is None:
        sys.stderr.write("%s: multiline comments are not supported\n" % name)
        sys.exit(1)
    if not label:
        sys.stderr.write("%s: no declaration\n" % name)
        sys.exit(1)
    check_body_c(name, label)
    grew = len(names)
    packed = pack(body)
    need = len(packed) // SLOT
    exists = at >= 0
    dest = -1
    if exists:
        # keep the start block when the new body fits in this span plus the
        # empty blocks directly after it
        k = at + count
        while k < len(names) and names[k] == "":
            k += 1
        if k - at >= need:
            dest = at
    else:
        count = 0
        at = 0
    if dest < 0:
        if exists:
            names[at : at + count] = [""] * count
        dest = first_empty(names, need)
        while dest < 0:
            double_memory(names, mm)
            dest = first_empty(names, need)
    for i in range(at, at + count):
        if not dest <= i < dest + need:
            names[i] = ""
    names[dest : dest + need] = [label] + [CONT] * (need - 1)
    if count:
        fill(mm, at * SLOT, count * SLOT)
    mm[dest * SLOT : (dest + need) * SLOT] = packed
    mm.flush()
    save_index(INDEX, names)
    # index patch: =<total lines> on growth, -<line> <name> emptied, +<line> <name> filled
    out = []
    if len(names) != grew:
        out.append("=%d\n" % len(names))
    if cmd == "rename":
        # the index line changes in every slot: old name out, new name in
        out += ["-%d %s\n" % (i, old) for i in range(at, at + count)]
        out += ["+%d %s\n" % (i, name) for i in range(dest, dest + need)]
    else:
        for i in range(at, at + count):
            if not dest <= i < dest + need:
                out.append("-%d %s\n" % (i, name))
        for i in range(dest, dest + need):
            if not at <= i < at + count:
                out.append("+%d %s\n" % (i, name))
    sys.stdout.write("".join(out))
elif cmd == "clear":
    if at < 0:
        sys.stderr.write("%s: not found\n" % name)
        sys.exit(1)
    names[at : at + count] = [""] * count
    fill(mm, at * SLOT, count * SLOT)
    mm.flush()
    save_index(INDEX, names)
    sys.stdout.write("".join("-%d %s\n" % (at + k, name) for k in range(count)))
elif cmd == "rebuild":
    # header is byte 0 of the first block; footer is the last byte of the last
    # block. A footer counts only when the next block is past the end, empty,
    # or itself a header, so a body newline on a block edge does not end the span.
    n = len(names)
    built = [""] * n
    i = 0
    while i < n:
        if mm[i * SLOT : (i + 1) * SLOT] == empty_slot:
            i += 1
            continue
        if mm[i * SLOT : i * SLOT + 1] != EDGE:
            sys.stderr.write("rebuild: slot %d has no header\n" % i)
            sys.exit(1)
        j = i
        found = False
        while j < n:
            nxt = j + 1
            if mm[(j + 1) * SLOT - 1 : (j + 1) * SLOT] == EDGE and (
                nxt == n
                or mm[nxt * SLOT : (nxt + 1) * SLOT] == empty_slot
                or mm[nxt * SLOT : nxt * SLOT + 1] == EDGE
            ):
                found = True
                break
            j += 1
        if not found:
            sys.stderr.write("rebuild: slot %d has no footer\n" % i)
            sys.exit(1)
        raw = unpack(mm[i * SLOT : (j + 1) * SLOT])
        label = declaration(raw)
        if label is None:
            sys.stderr.write(
                "rebuild: slot %d: multiline comments are not supported\n" % i
            )
            sys.exit(1)
        if not label:
            sys.stderr.write("rebuild: slot %d has no declaration\n" % i)
            sys.exit(1)
        built[i] = label
        for k in range(i + 1, j + 1):
            built[k] = CONT
        i = j + 1
    names = built
    save_index(INDEX, names)
elif cmd == "search":
    # literal one-pass find on the mmap; on a hit, write the unpacked definition
    # and resume at the next bucket after that function
    pat = name.encode()
    if not pat:
        sys.stderr.write("search: empty pattern\n")
        sys.exit(1)
    i, nslots, nbytes = 0, len(names), len(mm)
    while i < nbytes:
        off = mm.find(pat, i)
        if off < 0:
            break
        slot = off // SLOT
        if not names[slot]:
            i = (slot + 1) * SLOT
            continue
        # name on the first block; following CONT lines belong to that function
        start = slot
        while start > 0 and names[start] == CONT:
            start -= 1
        end = start + 1
        while end < nslots and names[end] == CONT:
            end += 1
        sys.stdout.buffer.write(unpack(mm[start * SLOT : end * SLOT]))
        i = end * SLOT
else:
    usage()
mm.close()
f.close()
