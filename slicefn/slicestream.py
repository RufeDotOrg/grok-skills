#!/usr/bin/env python3
"""slicestream.py: bulk writer for slice units.

  slicestream.py c  <unit> [input]   enums, structs, vars -> <unit>.slicec via slicec.py
  slicestream.py fn <unit> [input]   functions            -> <unit>.slicefn via slicefn --ruffc

Input is C source from stdin, or from the optional input file.
Parsing follows vaporize.c: a forward scan that skips comments, quotes and
# directives, tracks brace and paren depth, and ends a top-level item at a
';' (c) or at the '}' that closes a function body (fn).
"""
import os
import re
import shutil
import subprocess
import sys

IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
HERE = os.path.dirname(os.path.abspath(__file__))


class ParseError(Exception):
    pass


def usage():
    sys.stderr.write("usage: slicestream.py c|fn <unit> [input]\n")
    sys.exit(2)


def line_of(text, i):
    return text.count("\n", 0, i) + 1


def is_token(c):
    return c == "_" or c.isalnum()


def escaped(text, i):
    # vaporize match_escc: preceded by '\' that is not itself escaped
    return i >= 1 and text[i - 1] == "\\" and not (i >= 2 and text[i - 2] == "\\")


def scan(text):
    # Mark every char that is code (not comment, quote or directive), like the
    # vaporize.c main loop. Returns (code flags, comment start per char or -1).
    n = len(text)
    code = bytearray(n)
    cstart = [-1] * n
    comment = 0  # 1 // 2 /* */
    quote = 0    # 1 ' 2 "
    directive = 0
    cmt = -1
    i = 0
    while i < n:
        c = text[i]
        nxt = text[i + 1] if i + 1 < n else ""
        if not quote:
            if comment == 1:
                cstart[i] = cmt
                if nxt == "\n" or i + 1 >= n:
                    comment = 0
                i += 1
                continue
            if comment == 2:
                cstart[i] = cmt
                if c == "*" and nxt == "/":
                    cstart[i + 1] = cmt
                    comment = 0
                    i += 2
                    continue
                if i + 1 >= n:
                    raise ParseError("unterminated /* comment")
                i += 1
                continue
            if c == "/" and nxt == "/":
                comment, cmt = 1, i
                cstart[i] = i
                i += 1
                continue
            if c == "/" and nxt == "*":
                comment, cmt = 2, i
                cstart[i] = i
                i += 1
                continue
        if i > 2 and not escaped(text, i):
            if quote == 1:
                quote = 0 if c == "'" else 1
            elif quote == 2:
                quote = 0 if c == '"' else 2
            elif c == "'":
                quote = 1
            elif c == '"':
                quote = 2
            if quote:
                i += 1
                continue
        if directive:
            directive = 0 if c == "\n" and not escaped(text, i) else 1
        elif c == "#":
            directive = 1
        if directive:
            i += 1
            continue
        code[i] = 1
        i += 1
    if comment == 2:
        raise ParseError("unterminated /* comment")
    if quote:
        raise ParseError("unterminated %s quote" % ("'" if quote == 1 else '"'))
    return code, cstart


def masked(text, code):
    # code chars kept, everything else blanked (newlines kept for line counts)
    return "".join(c if code[i] else ("\n" if c == "\n" else " ") for i, c in enumerate(text))


def has_word(text, word):
    return re.search(r"(?<![A-Za-z0-9_])" + word + r"(?![A-Za-z0-9_])", text) is not None


def item_start(text, lo, hi):
    # first non-space char in [lo, hi): leading comments stay with their item
    s = lo
    while s < hi and text[s].isspace():
        s += 1
    return s


def split_c(text, code, cstart):
    # enums, structs, vars: an item ends at the ';' outside braces and parens
    items = []
    n = len(text)
    bracket = paren = eqsign = 0
    stmt = None
    prev = 0  # end of the previous item
    i = 0
    while i < n:
        if not code[i]:
            i += 1
            continue
        c = text[i]
        if stmt is None and not c.isspace():
            stmt = i
            eqsign = 0
        if c == "{":
            bracket += 1
        elif c == "}":
            bracket -= 1
            if bracket < 0:
                raise ParseError("line %d: unmatched '}'" % line_of(text, i))
        elif c == "(":
            paren += 1
        elif c == ")":
            paren -= 1
            if paren < 0:
                raise ParseError("line %d: unmatched ')'" % line_of(text, i))
        if paren or bracket:
            i += 1
            continue
        if c == "=":
            eqsign += 1
        if stmt is not None and c == "}" and eqsign == 0:
            # vaporize: a function's '}' is followed by a newline
            j = i + 1
            while j < n and text[j] == " ":
                j += 1
            if j >= n or text[j] == "\n":
                raise ParseError("line %d: function definition in c input" % line_of(text, i))
        if stmt is not None and c == ";":
            end = i + 1
            # keep a trailing comment on the same line
            j = end
            while j < n and text[j] in " 	":
                j += 1
            if j < n and cstart[j] == j:
                while j < n and text[j] != "\n":
                    j += 1
                end = j
            items.append((item_start(text, prev, i), end))
            stmt = None
            prev = end
        i += 1
    if bracket or paren:
        raise ParseError("unmatched '%s' at end of input" % ("{" if bracket else "("))
    if stmt is not None:
        raise ParseError("line %d: item has no ';'" % line_of(text, stmt))
    return items


def split_fn(text, code, cstart):
    # functions: an item ends at the '}' that closes the body at top level
    items = []
    n = len(text)
    bracket = paren = 0
    stmt = None
    opened = False
    prev = 0  # end of the previous item
    i = 0
    while i < n:
        if not code[i]:
            i += 1
            continue
        c = text[i]
        if stmt is None and not c.isspace():
            stmt = i
            opened = False
        if c == "(":
            paren += 1
        elif c == ")":
            paren -= 1
            if paren < 0:
                raise ParseError("line %d: unmatched ')'" % line_of(text, i))
        elif c == "{":
            bracket += 1
            opened = True
        elif c == "}":
            bracket -= 1
            if bracket < 0:
                raise ParseError("line %d: unmatched '}'" % line_of(text, i))
            if bracket == 0 and stmt is not None:
                end = i + 1
                # keep a trailing comment on the same line
                j = end
                while j < n and text[j] in " \t":
                    j += 1
                if j < n and cstart[j] == j:
                    while j < n and text[j] != "\n":
                        j += 1
                    end = j
                items.append((item_start(text, prev, end), end))
                stmt = None
                prev = end
        elif c == ";" and bracket == 0 and paren == 0 and stmt is not None and not opened:
            # vaporize: a definition passes through K&R parameter declarations until '{'
            k = i - 1
            while k > stmt and (not code[k] or text[k].isspace()):
                k -= 1
            if text[k] == ")":
                raise ParseError("line %d: declaration without a body in fn input" % line_of(text, i))
        i += 1
    if bracket or paren:
        raise ParseError("unmatched '%s' at end of input" % ("{" if bracket else "("))
    if stmt is not None:
        raise ParseError("line %d: function has no closing '}'" % line_of(text, stmt))
    return items


def strip_comments_strings(text):
    code, _ = scan(text)
    out = []
    for i, c in enumerate(text):
        if code[i]:
            out.append(c)
        elif c in "\"'":
            out.append(c)
        else:
            out.append("\n" if c == "\n" else " ")
    return "".join(out)


def drop_attributes(text):
    while True:
        j = text.find("__attribute__")
        if j < 0:
            return text
        k = j + len("__attribute__")
        while k < len(text) and text[k].isspace():
            k += 1
        if k < len(text) and text[k] == "(":
            depth = 0
            while k < len(text):
                if text[k] == "(":
                    depth += 1
                elif text[k] == ")":
                    depth -= 1
                    if depth == 0:
                        break
                k += 1
        text = text[:j] + " " + text[k + 1:]


def match_close(text, i):
    depth = 0
    for j in range(i, len(text)):
        if text[j] in "({":
            depth += 1
        elif text[j] in ")}":
            depth -= 1
            if depth == 0:
                return j
    return -1


def name_c(body):
    # the name slicec.py put expects: enum tag or member, struct tag, or a declared var
    s = strip_comments_strings(body)
    brace = s.find("{")
    if brace >= 0:
        head = s[:brace]
        if has_word(head, "enum"):
            m = re.match(r"\s*(?:typedef\s+)?enum\s+([A-Za-z_][A-Za-z0-9_]*)", s)
            if m:
                return m.group(1)
            close = match_close(s, brace)
            inner = s[brace + 1:close if close >= 0 else len(s)]
            for part in inner.split(","):
                m = IDENT.search(part)
                if m:
                    return m.group(0)
            return None
        if has_word(head, "struct") or has_word(head, "union"):
            m = re.match(r"\s*(?:typedef\s+)?(?:struct|union)\s+([A-Za-z_][A-Za-z0-9_]*)", s)
            return m.group(1) if m else None
        s_decl = head  # var with braced initializer
    else:
        s_decl = s
        m = re.match(r"\s*(?:typedef\s+)?(?:struct|union)\s+([A-Za-z_][A-Za-z0-9_]*)\s*;", s)
        if m and len(IDENT.findall(s)) == 2:
            return m.group(1)  # struct forward declaration
        if has_word(s, "typedef"):
            ids = IDENT.findall(s)
            return ids[-1] if ids else None
    # var: first declarator, same rules as slicec.py names_of
    part = drop_attributes(s_decl).strip().rstrip(";")
    depth = 0
    for k, ch in enumerate(part):
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
        if ch == "," and depth == 0:
            part = part[:k]
            break
    part = part.split("=", 1)[0]
    part = re.sub(r"\[[^\]]*\]", " ", part)
    m = re.search(r"\(\s*\*+\s*([A-Za-z_][A-Za-z0-9_]*)", part)
    if m:
        return m.group(1)
    prev = None
    while prev != part:
        prev = part
        part = re.sub(r"\([^()]*\)", " ", part)
    ids = IDENT.findall(part)
    return ids[-1] if ids else None


def name_fn(body):
    # the identifier right before the parameter '(' in the header, as slicefn reads it
    code, _ = scan(body)
    s = masked(body, code)
    brace = s.find("{")
    head = s[:brace] if brace >= 0 else s
    for m in re.finditer(r"\(", head):
        e = m.start()
        while e > 0 and head[e - 1].isspace():
            e -= 1
        b = e
        while b > 0 and is_token(head[b - 1]):
            b -= 1
        if b == e:
            continue
        # (*name)( is a function pointer declarator, not the function name
        k = b
        while k > 0 and head[k - 1].isspace():
            k -= 1
        if k > 0 and head[k - 1] == "*":
            k -= 1
            while k > 0 and head[k - 1].isspace():
                k -= 1
            if k > 0 and head[k - 1] == "(":
                continue
        return head[b:e]
    return None


def find_tool(name, env):
    override = os.environ.get(env)
    if override:
        if override.endswith(".py"):
            return [sys.executable, override]
        return [override]
    exe = shutil.which(name)
    if exe:
        return [exe]
    return [sys.executable, os.path.join(HERE, name + ".py")]


def unit_prefix(arg):
    for suf in (".sliceindex", ".slicefn", ".slicec", ".c"):
        if arg.endswith(suf) and len(arg) > len(suf):
            return arg[:-len(suf)]
    return arg


def main():
    if len(sys.argv) not in (3, 4) or sys.argv[1] not in ("c", "fn"):
        usage()
    kind, unit = sys.argv[1], unit_prefix(sys.argv[2])
    if len(sys.argv) == 4:
        with open(sys.argv[3], "rb") as f:
            raw = f.read()
    else:
        raw = sys.stdin.buffer.read()
    if os.name != "nt" and b"\r" in raw:
        sys.stderr.write("slicestream: input contains '\\r'\n")
        sys.exit(1)
    text = raw.decode("utf-8", "replace")

    path = unit + (".slicec" if kind == "c" else ".slicefn")
    if not os.path.exists(path):
        sys.stderr.write("slicestream: no such file: %s\n" % path)
        sys.exit(1)
    if kind == "fn" and not os.path.exists(unit + ".sliceindex"):
        sys.stderr.write("slicestream: no such file: %s\n" % (unit + ".sliceindex"))
        sys.exit(1)

    try:
        code, cstart = scan(text)
        spans = split_c(text, code, cstart) if kind == "c" else split_fn(text, code, cstart)
    except ParseError as e:
        sys.stderr.write("slicestream: parse error: %s\n" % e)
        sys.exit(1)
    # a directive at the start of a line is skipped by the scan; slicec rejects '#',
    # but functions may contain compiler directives
    for k, c in enumerate(text):
        if kind == "c" and c == "#" and not code[k] and text[:k].rsplit("\n", 1)[-1].strip() == "":
            sys.stderr.write("slicestream: line %d: '#' directive is not stored\n" % line_of(text, k))
            sys.exit(1)
    if not spans:
        sys.stderr.write("slicestream: no items in input\n")
        sys.exit(1)

    if kind == "c":
        cmd = find_tool("slicec", "SLICEC") + [path, "put"]
        label = "slicec"
    else:
        cmd = find_tool("slicefn", "SLICEFN") + ["--ruffc", path, "put"]
        label = "slicefn"

    failed = 0
    for a, b in spans:
        body = text[a:b].strip() + "\n"
        name = name_c(body) if kind == "c" else name_fn(body)
        if not name:
            print("failed ?: cannot find the item name")
            failed += 1
            continue
        try:
            r = subprocess.run(cmd + [name], input=body.encode(), capture_output=True)
            rc = r.returncode
            msg = (r.stderr + r.stdout).decode("utf-8", "replace")
        except OSError as e:
            rc, msg = 127, "cannot run %s: %s" % (cmd[0], e)
        if rc == 0:
            print("wrote %s" % name)
        else:
            failed += 1
            msg = " ".join(msg.split())
            print("failed %s: %s put exit %d%s" % (name, label, rc, (": " + msg) if msg else ""))
    print("%d written, %d failed, in %s" % (len(spans) - failed, failed, path))
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
