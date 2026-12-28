#!/usr/bin/env python3
"""Compare two .slicefn files by function name. Function order does not matter.

Names come from the .sliceindex first lines (or the identifier before '(' for
declarations). Code diffs are the default and pipe slicefn get into diff.
--index lists index-line changes.

With one target, the left side (a/) is its staged copy from git and the right
side (b/) is the file in the working tree, like git diff <file>.
"""
import os
import shutil
import subprocess
import sys

SLOT = 1024
CONT = "//"


def usage():
    sys.stderr.write("usage: slicediff.py [--index] <A.slicefn> <B.slicefn>\n"
                     "       slicediff.py [--index] <F.slicefn>\n")
    sys.exit(2)


def die(msg):
    sys.stderr.write(msg if msg.endswith("\n") else msg + "\n")
    sys.exit(2)


def decl_name(line):
    p = line.find("(")
    if p < 0:
        return line
    e = p
    while e > 0 and line[e - 1] in " \t":
        e -= 1
    b = e
    while b > 0 and (line[b - 1].isalnum() or line[b - 1] == "_"):
        b -= 1
    return line[b:e] if b != e else line


def funcs_from_lines(lines):
    lines = {line.strip() for line in lines} - {CONT, ""}
    return {decl_name(line): line for line in lines}


def load_funcs(path):
    if not path.endswith(".slicefn"):
        die("not a slicefn file: %s\n" % path)
    if not os.path.isfile(path):
        die("no such file: %s\n" % path)
    index = path[:-len(".slicefn")] + ".sliceindex"
    if not os.path.isfile(index):
        die("missing index: %s\n" % index)
    return funcs_from_lines(open(index).read().splitlines())


def git_staged(path, base):
    # bytes of the staged copy of base, or None if it is not in git's index
    d = os.path.dirname(os.path.abspath(path))
    r = subprocess.run(["git", "-C", d, "ls-files", "--stage", "--", "./" + base],
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if r.returncode != 0:
        die(r.stderr.decode("utf-8", "replace") or "git ls-files failed\n")
    if not r.stdout.strip():
        return None
    r = subprocess.run(["git", "-C", d, "show", ":./" + base],
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if r.returncode != 0:
        die(r.stderr.decode("utf-8", "replace") or "git show failed\n")
    return r.stdout


def load_staged(path):
    # staged .slicefn bytes and ordered index lines; (b"", []) if not staged
    index = os.path.basename(path)[:-len(".slicefn")] + ".sliceindex"
    data = git_staged(path, os.path.basename(path))
    idx = git_staged(path, index)
    if (data is None) != (idx is None):
        die("only one of the staged pair exists: %s\n" % path)
    if data is None:
        return b"", []
    return data, idx.decode().splitlines()


def staged_get(data, lines, name):
    # same text slicefn get prints, from in-memory staged bytes, in a memfd
    i = next(n for n, line in enumerate(lines)
             if line.strip() == name or (line != CONT and decl_name(line) == name))
    k = i + 1
    while k < len(lines) and lines[k] == CONT:
        k += 1
    fd = os.memfd_create("slicediff")
    os.write(fd, data[i * SLOT + 1:k * SLOT - 1].rstrip(b" "))
    os.lseek(fd, 0, os.SEEK_SET)
    return fd


def slicefn_cmd():
    exe = shutil.which("slicefn")
    if exe:
        return [exe]
    here = os.path.join(os.path.dirname(os.path.abspath(__file__)), "slicefn.py")
    if os.path.isfile(here):
        return ["python3", here]
    die("slicediff: slicefn not found\n")


def start_get(cmd, path, name):
    return subprocess.Popen(
        cmd + [path, "get", name], stdout=subprocess.PIPE, stderr=subprocess.PIPE)


def wait_get(proc):
    err = proc.stderr.read()
    if proc.wait() != 0:
        die(err.decode("utf-8", "replace") or "slicefn get failed\n")


def run_diff(name, pa, pb):
    # a side is None (/dev/null), a slicefn get process, or a memfd
    args = ["diff", "-u", "--label", "a/%s" % name, "--label", "b/%s" % name]
    fds = []
    for p in (pa, pb):
        if p is None:
            args.append("/dev/null")
        else:
            fd = p if isinstance(p, int) else p.stdout.fileno()
            args.append("/dev/fd/%d" % fd)
            fds.append(fd)
    try:
        diff = subprocess.Popen(args, pass_fds=tuple(fds))
    except OSError as e:
        die("slicediff: diff: %s\n" % e)
    for p in (pa, pb):
        if isinstance(p, int):
            os.close(p)
        elif p is not None:
            p.stdout.close()
    rc = diff.wait()
    for p in (pa, pb):
        if p is not None and not isinstance(p, int):
            wait_get(p)
    if rc not in (0, 1):
        die("slicediff: diff failed on %s\n" % name)
    return rc


def diff_code(get_a, get_b, a, b):
    differ = False
    for name in sorted(set(a) | set(b)):
        pa = get_a(name) if name in a else None
        pb = get_b(name) if name in b else None
        if run_diff(name, pa, pb) == 1:
            differ = True
    sys.exit(1 if differ else 0)


def main():
    index = "--index" in sys.argv[1:]
    argv = [a for a in sys.argv[1:] if a != "--index"]
    if len(argv) not in (1, 2):
        usage()
    b_path = argv[-1]
    b = load_funcs(b_path)
    if len(argv) == 2:
        a_path = argv[0]
        a = load_funcs(a_path)
        get_a = lambda name: start_get(slicefn_cmd(), a_path, name)
    else:
        data, lines = load_staged(b_path)
        a = funcs_from_lines(lines)
        get_a = lambda name: staged_get(data, lines, name)
    if not index:
        diff_code(get_a, lambda name: start_get(slicefn_cmd(), b_path, name), a, b)
        return
    differ, out = False, []
    for name in sorted(set(a) | set(b)):
        if name not in b:
            out.append("-%s\n" % name)
            differ = True
        elif name not in a:
            out.append("+%s\n" % name)
            differ = True
        elif a[name] != b[name]:
            out.append("%s\n" % name)
            differ = True
    na, nb = len(a), len(b)
    if na == nb:
        out.append("%d functions\n" % len(set(a) | set(b)))
    else:
        out.append("%d vs %d functions\n" % (na, nb))
    if differ:
        sys.stdout.write("".join(out))
    sys.exit(1 if differ else 0)


if __name__ == "__main__":
    main()
