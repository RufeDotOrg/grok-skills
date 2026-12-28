#!/usr/bin/env python3
"""slicec.py: put, get and clear enums, structs and vars in a whitespace-padded .slicec file."""
import os
import re
import sys

SLOT = 256
PAD = b" "
EDGE = b"\n"
BASE = (107, 42, 107)  # enum, struct, var
KINDS = {"enum": 0, "struct": 1, "var": 2}
IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


def usage():
    sys.stderr.write("usage: slicec.py <file.slicec> get|put|clear <name>\n")
    sys.exit(2)


def die(msg):
    sys.stderr.write(msg + "\n")
    sys.exit(1)


def out_path(path):
    if path.endswith(".slicec"):
        return path
    die("%s: want a .slicec path" % path)


def ranges(nslots):
    if nslots < 256 or nslots % 256:
        die("bad file size: %d slots, want a multiple of 256" % nslots)
    scale = nslots // 256
    out = []
    start = 0
    for n in BASE:
        out.append((start, start + n * scale))
        start += n * scale
    return out


def slot(data, i):
    return data[i * SLOT:(i + 1) * SLOT]


def empty(data, i, nslots):
    return i >= nslots or slot(data, i) == PAD * SLOT


def items(data, lo, hi):
    # (start, end) slots, end exclusive
    nslots = len(data) // SLOT
    found = []
    i = lo
    while i < hi:
        s = slot(data, i)
        if s == PAD * SLOT or s[0:1] != EDGE:
            i += 1
            continue
        j = i
        while True:
            cur = slot(data, j)
            nxt = j + 1
            tail = cur[-1:] == EDGE and (
                nxt >= nslots or empty(data, nxt, nslots) or slot(data, nxt)[0:1] == EDGE
            )
            if tail:
                break
            j += 1
            if j >= hi:
                die("item at slot %d runs past its range" % i)
        found.append((i, j + 1))
        i = j + 1
    return found


def unpack(data, a, b):
    raw = data[a * SLOT:b * SLOT]
    return raw[1:-1].rstrip(PAD)


def strip_comments(text):
    text = re.sub(r"//[^\n]*", "", text)
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    return text


def names_of(kind, body):
    text = strip_comments(body.decode("utf-8", "replace"))
    names = []
    if kind == "enum":
        m = re.match(r"\s*(?:typedef\s+)?enum\s+([A-Za-z_][A-Za-z0-9_]*)", text)
        if m:
            names.append(m.group(1))
        brace = text.find("{")
        inner = text[brace + 1:] if brace >= 0 else ""
        for part in inner.split(","):
            m = IDENT.search(part)
            if m:
                names.append(m.group(0))
        return names
    if kind == "struct":
        m = re.match(r"\s*(?:typedef\s+)?(?:struct|union)\s+([A-Za-z_][A-Za-z0-9_]*)", text)
        if m:
            names.append(m.group(1))
        return names
    # var: declarator names, not the type, array sizes, or parameter lists
    text = text.strip()
    text = drop_attributes(text)
    depth = 0
    parts = []
    cur = []
    for ch in text:
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
        if ch == "," and depth == 0:
            parts.append("".join(cur))
            cur = []
        else:
            cur.append(ch)
    parts.append("".join(cur))
    for part in parts:
        part = part.split("=", 1)[0]
        part = re.sub(r"\[[^\]]*\]", " ", part)
        m = re.search(r"\(\s*\*+\s*([A-Za-z_][A-Za-z0-9_]*)", part)
        if m:
            names.append(m.group(1))
            continue
        # drop parameter lists
        prev = None
        while prev != part:
            prev = part
            part = re.sub(r"\([^()]*\)", " ", part)
        ids = IDENT.findall(part)
        if ids:
            names.append(ids[-1])
    return names


def scan_text(text):
    # comments, string and char literals blanked, so braces and ';' inside them do not count
    out = []
    i = 0
    n = len(text)
    while i < n:
        c = text[i]
        if text.startswith("//", i):
            j = text.find("\n", i)
            i = n if j < 0 else j
            continue
        if text.startswith("/*", i):
            j = text.find("*/", i + 2)
            i = n if j < 0 else j + 2
            out.append(" ")
            continue
        if c in "\"'":
            j = i + 1
            while j < n and text[j] != c:
                j += 2 if text[j] == "\\" else 1
            out.append(c + c)
            i = j + 1
            continue
        out.append(c)
        i += 1
    return "".join(out)


def has_word(text, word):
    return re.search(r"(?<![A-Za-z0-9_])" + word + r"(?![A-Za-z0-9_])", text) is not None


def match_close(text, i):
    # i at '(' or '{', return index of its match or -1
    depth = 0
    for j in range(i, len(text)):
        if text[j] in "({":
            depth += 1
        elif text[j] in ")}":
            depth -= 1
            if depth == 0:
                return j
    return -1


def drop_attributes(text):
    out = []
    i = 0
    while True:
        j = text.find("__attribute__", i)
        if j < 0:
            out.append(text[i:])
            return "".join(out)
        out.append(text[i:j])
        k = j + len("__attribute__")
        while k < len(text) and text[k].isspace():
            k += 1
        if k < len(text) and text[k] == "(":
            k = match_close(text, k)
            if k < 0:
                return "".join(out)
            k += 1
        out.append(" ")
        i = k


def rtokens(text):
    # Count tokens scanning back from the ';' to a ')' or '}',
    # skipping [...]. Negative when the scan reaches the start.
    count = 0
    in_token = 0
    sq = 0
    reached = True
    for j in range(len(text) - 1, -1, -1):
        c = text[j]
        if c == "]":
            sq += 1
        elif c == "[":
            sq -= 1
        if sq:
            continue
        if c in "})":
            reached = False
            break
        is_token = c == "_" or c.isalnum()
        count += (not in_token) and is_token
        in_token = is_token
    return -count if reached else count


def classify(body):
    # Follows vaporize.c: enum/struct/union with braces, typedef, and a bare
    # struct forward declaration are types; declarations of data are vars.
    text = body.decode("utf-8", "replace")
    s = scan_text(text).strip()
    if s.startswith("#"):
        word = s[1:].split()
        die("header directive #%s is not stored" % (word[0] if word else ""))
    brace = s.find("{")
    if brace >= 0:
        head = s[:brace]
        close = match_close(s, brace)
        if close < 0:
            die("unbalanced braces")
        after = s[close + 1:].lstrip(" \t")
        if after.startswith("\n") or after == "":
            die("function definition is not stored")
        if not after.rstrip().endswith(";"):
            die("cannot tell the category of the input")
        if not s.rstrip().endswith(";"):
            die("cannot tell the category of the input")
        if has_word(head, "enum"):
            return "enum"
        if has_word(head, "struct") or has_word(head, "union"):
            return "struct"
        if "=" in head:
            return "var"
        die("cannot tell the category of the input")
    if not s.endswith(";"):
        die("cannot tell the category of the input")
    if s.count(";") != 1:
        die("input must be one declaration")
    stmt = s[:-1]
    stmt = drop_attributes(stmt).strip()
    if has_word(stmt, "typedef"):
        return "enum" if has_word(stmt, "enum") else "struct"
    if "=" in stmt:
        return "var"
    count = rtokens(stmt)
    if count < 0 and has_word(stmt, "struct"):
        ids = IDENT.findall(stmt)
        if len(ids) == 2:
            return "struct"  # struct forward declaration: struct tagS;
    if count != 0:
        return "var"
    if re.search(r"\(\s*\*", stmt):
        return "var"  # function pointer
    die("function prototype is not stored")


def find(data, kind, name):
    lo, hi = ranges(len(data) // SLOT)[KINDS[kind]]
    hits = []
    for a, b in items(data, lo, hi):
        if name in names_of(kind, unpack(data, a, b)):
            hits.append((kind, a, b))
    if len(hits) > 1:
        die("%s: %s matches %d items" % (kind, name, len(hits)))
    return hits[0] if hits else None


def find_any(data, name):
    hits = []
    for kind in KINDS:
        lo, hi = ranges(len(data) // SLOT)[KINDS[kind]]
        for a, b in items(data, lo, hi):
            if name in names_of(kind, unpack(data, a, b)):
                hits.append((kind, a, b))
    if len(hits) > 1:
        die("%s matches %d items" % (name, len(hits)))
    return hits[0] if hits else None


def pack(body, slots):
    used = 1 + len(body) + 1
    cap = slots * SLOT
    return EDGE + body + PAD * (cap - used) + EDGE


def need_slots(body):
    used = 1 + len(body) + 1
    return (used + SLOT - 1) // SLOT


def normalize(raw):
    if os.name != "nt" and b"\r" in raw:
        die("stdin contains '\\r'")
    if b"#" in raw:
        die("stdin contains '#': compiler directives are not supported")
    lines = raw.split(b"\n")
    kept = [ln for ln in lines if ln.strip()]
    if not kept:
        die("empty input")
    body = b"\n".join(kept)
    if not body.endswith(b"\n"):
        body += b"\n"
    return body


def blank(n):
    return PAD * (n * SLOT)


def double(data):
    nslots = len(data) // SLOT
    rs = ranges(nslots)
    out = bytearray()
    for lo, hi in rs:
        out += data[lo * SLOT:hi * SLOT]
        out += blank(hi - lo)
    return bytes(out)


def span_room(data, a, b, hi):
    # slots from a up to the next item or the range end
    nslots = len(data) // SLOT
    end = b
    while end < hi and empty(data, end, nslots):
        end += 1
    return end - a


def place_end(data, lo, hi, need):
    # first slot after the last item, or lo if the range has no items
    its = items(data, lo, hi)
    start = its[-1][1] if its else lo
    if hi - start >= need and all(empty(data, i, len(data) // SLOT) for i in range(start, hi)):
        return start
    return -1


def write(path, data):
    tmp = path + ".tmp"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, path)


def main():
    if len(sys.argv) != 4:
        usage()
    arg, cmd, name = sys.argv[1:4]
    if cmd not in ("get", "put", "clear"):
        usage()
    if not name:
        die("empty name")
    path = out_path(arg)

    body = None
    kind = None
    if cmd == "put":
        body = normalize(sys.stdin.buffer.read())
        kind = classify(body)
        if name not in names_of(kind, body):
            die("%s: input does not declare %s" % (kind, name))

    if not os.path.exists(path):
        if cmd != "put":
            die("no such file: %s" % path)
        data = blank(256)
    else:
        data = open(path, "rb").read()
        if len(data) % SLOT:
            die("bad file size: %d bytes, not a multiple of %d" % (len(data), SLOT))
        ranges(len(data) // SLOT)

    if cmd == "get":
        hit = find_any(data, name)
        if not hit:
            die("%s not found" % name)
        sys.stdout.buffer.write(unpack(data, hit[1], hit[2]))
        return

    if cmd == "clear":
        hit = find_any(data, name)
        if not hit:
            die("%s not found" % name)
        a, b = hit[1], hit[2]
        data = data[:a * SLOT] + blank(b - a) + data[b * SLOT:]
        write(path, data)
        return

    need = need_slots(body)
    hit = find(data, kind, name)

    while True:
        lo, hi = ranges(len(data) // SLOT)[KINDS[kind]]
        if hit:
            a, b = hit[1], hit[2]
            room = span_room(data, a, b, hi)
            if need <= room:
                repl = pack(body, need) + blank(room - need)
                data = data[:a * SLOT] + repl + data[(a + room) * SLOT:]
                write(path, data)
                return
            # Doubling only adds empty slots at the end of the range.
            # A replacement blocked by the next item cannot grow in place.
            if a + room < hi:
                die("%s: %s does not fit before the next item" % (kind, name))
        else:
            start = place_end(data, lo, hi, need)
            if start >= 0:
                data = data[:start * SLOT] + pack(body, need) + data[(start + need) * SLOT:]
                write(path, data)
                return
        if need > (hi - lo) * 2:
            die("%s: %s needs %d slots, more than its range can hold" % (kind, name, need))
        data = double(data)
        if hit:
            hit = find(data, kind, name)


if __name__ == "__main__":
    main()
