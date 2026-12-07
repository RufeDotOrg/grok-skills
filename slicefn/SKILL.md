---
name: slicefn
description: >
  REQUIRED for accessing `*.slice*` files.
---

# slicefn Skill

  Named sets of functions, accessible without parsing the source language by using fixed-size contiguous blocks of bytes.

  Storage: file pair on disk
- **read-only** access to `<name>.sliceindex` - newline delimited list of functions
- **tool-only** access to `<name>.slicefn` - do not put the whole file into your context; prefer `rg -boe <regex> <.slicefn>` or slicefn operations

  Tool Command: slicefn [--ruffc] <filename> <operation>
- Runner: slicefn.py ships with this skill. A native slicefn may also be on PATH and is preferred: if `command -v slicefn` succeeds, use it; otherwise run `python3 slicefn.py` from this folder with the same arguments.
- Filename: path to the `.slicefn`
- Operations:
  `get <function>` - output the function definition stripped of header, footer, and padding
  `clear <function>` - replace a function definition with empty blocks; prints patch style output for the index
  `put <function>` - clear a function definition, then add the stdin function definition; returns patch style output for the index, as it may change. The implementation may refuse to place a function by returning non-zero; that code should be out of the `.slicefn`.
  `at` - each stdin line starts with a byte offset; the rest is ignored. output is one index line per input line. An offset in an empty block returns an empty line; an offset in a continuation block returns the owning index line; an offset past the end or a line with no leading offset returns non-zero
  `search <pattern>` - literal one-pass search of the mmap buffer: on a hit, write that function's definition (same as `get`) to stdout and resume at the next bucket after the function. Each matching function is emitted once. The consumer may grep stdout for surrounding lines. For regular expressions, prefer `rg` or `grep`, for example `rg -boe <regex> <.slicefn>`.
  `rebuild` - Ruff-C only, rewrite `.sliceindex` from the `.slicefn`. No function argument and no stdout. The `.slicefn` is left as it is.
- `.slicefn` is the only suffix, regardless of language
- Halt on any non-zero return value
- **Confirm with the user before a put operation that would create a file**

## Padding

Functions are embedded into contiguous fixed-size binary blocks. Each block maps to one line of the `.sliceindex`.

- ascii space (0x20) is the pad byte appended to fill the rest of a function's last storage block.
- byte 0 of a function's first block is always newline (0x0A)
- last byte of a function's last block is always newline (0x0A)
- an empty block is ascii space (0x20)

## Growth (implementation detail of `put`)

- `*.slicefn`: Growth doubles the binary blob, bulk memset to ascii space (0x20)
- `*.sliceindex`: Growth means the line count doubles, append newline bytes (0x0A)

## `.sliceindex` file

- Newline-delimited text, exactly one line per block.
- A function occupies its first line and the following run of `//` lines.
- A first line is a function name or a declaration. `//` is never a function name.
- `get`, `put`, and `clear` select a function by name.

### Cache Guidelines

The `.sliceindex` may be cached:
- `at`: valid cache
- `get <function>`: valid cache
- `search <pattern>`: valid cache
- `put <function>`: patch the cache using stdout
- `clear <function>`: patch the cache using stdout
- skip empty lines and continuation lines when collecting names
- Ruff-C declaration line, use the identifier before `(` as name

Function definitions may be cached after `get` or updated on `put` and removed on `clear`.

### Patch Format

Put and clear may patch the `.sliceindex` file, allowing the cache to update:

Diff style output is processed as:
- index growth operation: `=<lines>`
- empty line/name operation: `-<line> <name>`
- set line/name operation: `+<line> <name>`
- `<name>` is the function. A line in both the old span and the new span is omitted.
- outputs are ordered by operation `=` `-` `+`: growth, empty, then set
- lines are never removed
- no output with return code of zero implies no change to the index

## Search

`search <pattern>` is a literal byte search of the mmap buffer, in one pass. On a hit, the full unpacked definition is written to stdout (same as `get`) and the walk resumes at the next bucket after that function, so several hits in one function still emit it once. A hit in an empty bucket is skipped. A hit in a continuation block emits the function that block continues. No hits is a zero exit with empty stdout. The consumer may grep that stdout for surrounding lines, or use it as-is.

For regular expressions, prefer `rg` or `grep` on the `.slicefn`, for example `rg -boe <regex> <.slicefn>`. Leading byte offsets can be piped to `at`. Do not grep multiple .slicefn files.

## Ruff-C (`--ruffc`)

- use `--ruffc` when the project's AGENTS.md opts in
- `put` captures the function declaration, ignoring `//` comments, prohibiting `/*` multiline comments, then replacing newlines with ` `.
- `put` may return non-zero if unable to process a C declaration
- Declarations terminate with `;` by replacing the first `{`
- `at` returns the text of the function declaration
- patch lines carry the function name

### Rebuild

- `rebuild` writes a new `<name>.sliceindex` without a full parse of the source language
  An all-space block is an empty line. A function starts at a block whose first byte is newline and ends at the first block whose last byte is newline and whose next block is past the end, empty, or starts with newline. Each function is processed by `put` rules.
- Write function declarations on the first line.
- Continuations are `//`
- Failure returns non-zero and leaves the old `.sliceindex` alone.

