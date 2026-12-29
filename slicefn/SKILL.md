---
name: slicefn
description: >
  REQUIRED for accessing `*.slice*` files.
---

# slicefn Skill

Named sets of C data, types, and functions, accessible without parsing the source language by using fixed-size contiguous blocks of bytes.

## C unit layout

- `<unit>.c` - includes only, in this order: `<unit>.slicec`, `<unit>.sliceindex`, `<unit>.slicefn`. Put system and project includes before these.
- `<unit>.slicec` - data and types: enums, structs, unions, globals, in fixed 256-byte padded slots. Initially 256 slots (65536 bytes).
- `<unit>.sliceindex` - **read-only** newline-delimited list of functions (function prototypes). Initially 128 lines.
- Functions may be in any order, static or not. `<unit>.sliceindex` is included before `<unit>.slicefn`, so its prototypes act as forward declarations for every function. Never forward declare by hand.
- `<unit>.slicefn` - **tool-only** functions in fixed 1024-byte padded blocks. Initially 128 blocks (131072 bytes). Do not read raw `.slicefn` or `.slicec` files into context (they are whitespace-padded); use `slicereader.py` (`--fn` for full definitions), `rg -boe <regex> <.slicefn>`, or `slicefn` operations.

## Tools

All scripts ship in this folder and use the Python 3 standard library. Run them as `python3 <this folder>/<script>`. `<unit>` is the base path; `sliceunit.py`, `slicereader.py`, and `slicestream.py` also accept a path with `.c`, `.slicec`, `.sliceindex`, or `.slicefn`.

### sliceunit.py

- `sliceunit.py` - list units recursively from the current directory, sorted, without suffixes.
- `sliceunit.py <unit> [<unit> ...]` - create each unit's four files and parent directories. **Initializing an existing unit overwrites its four files.** Confirm with the user before creating or overwriting a unit.

### slicereader.py

- `slicereader.py <unit>` - print `<unit>.slicec` and `<unit>.sliceindex` with padding removed.
- `slicereader.py --fn <unit>` - also print the full `<unit>.slicefn` definitions.
- Strips slot padding and pipes through `clang-format --assume-filename=<unit>.c` when `clang-format` is on PATH; otherwise prints the stripped C directly.

### slicestream.py

- `slicestream.py c <unit> [input]` - split C enums, structs, unions, and globals into items and write them to `<unit>.slicec`.
- `slicestream.py fn <unit> [input]` - split C function definitions and write them to `<unit>.slicefn` with `slicefn`, updating `<unit>.sliceindex`.
- Input is stdin, or the optional input file. The unit must already exist.
- Items are identified by name; an existing item of the same name is replaced.
- Rejects `\r` on non-Windows hosts. `c` input rejects `#` directives and function definitions; `fn` input rejects declarations without a body.
- Prints `wrote <name>` or `failed <name>: ...` per item and a summary. Exits non-zero if any item failed; earlier successful writes remain.
- Uses `slicefn` and `slicec` from PATH when present, otherwise the sibling `slicefn.py` and `slicec.py`. The `SLICEFN` and `SLICEC` environment variables override these.

### slicec.py

`slicec.py <unit>.slicec get|put|clear <name>`

- `get <name>` - print the item without slot markers or padding.
- `put <name>` - read one declaration from stdin and add or replace it. The kind is inferred from the input, which must declare `<name>`. Rejects empty input, `#`, and (on non-Windows hosts) `\r`; drops blank lines.
- `clear <name>` - replace the item's slots with spaces.

There is no index. The file is divided into three ranges, in order: enums (107 slots), structs and unions (42), and variables (107). Each item uses one or more contiguous slots with the same newline markers and space padding as `.slicefn`.

Names: enum tag or any enumerator; struct or union tag; declared variable name.

A new item is appended after the last item in its range. Replacing an item keeps its first slot and may use the empty slots directly after it; if the next item blocks growth, `put` fails. When the end of a range is reached, the file doubles and every range doubles, adding empty slots at the end of each range.

### slicefn.py

  Tool Command: slicefn <filename> <operation>
- Runner: slicefn.py ships with this skill. A native slicefn may also be on PATH and is preferred: if `command -v slicefn` succeeds, use it; otherwise run `python3 slicefn.py` from this folder with the same arguments.
- Filename: path to the `.slicefn`
- Operations:
  `get <function>` - output the function definition stripped of header, footer, and padding
  `clear <function>` - replace a function definition with empty blocks; prints patch style output for the index
  `put <function>` - clear a function definition, then add the stdin function definition; returns patch style output for the index, as it may change. The implementation may refuse to place a function by returning non-zero; that code should be out of the `.slicefn`.
  `at` - each stdin line starts with a byte offset; the rest is ignored. output is one index line per input line. An offset in an empty block returns an empty line; an offset in a continuation block returns the owning index line; an offset past the end or a line with no leading offset returns non-zero
  `search <pattern>` - literal one-pass search of the mmap buffer: on a hit, write that function's definition (same as `get`) to stdout and resume at the next bucket after the function. Each matching function is emitted once. The consumer may grep stdout for surrounding lines. For regular expressions, prefer `rg` or `grep`, for example `rg -boe <regex> <.slicefn>`.
  `rebuild` - rewrite `.sliceindex` from the `.slicefn`. No function argument and no stdout. The `.slicefn` is left as it is.
- `.slicefn` is the function-file suffix, regardless of language
- Halt on any non-zero return value
- Linux hosts may reject '\r' on input
- **Confirm with the user before a put operation that would create a file**

### slicediff.py

- `slicediff.py [--index] <A.slicefn> <B.slicefn>` - compare functions by name, ignoring order.
- `slicediff.py [--index] <F.slicefn>` - compare the staged git copy against the working tree.
- Default prints code diffs (requires `diff`); `--index` lists index-line changes. Exits 1 when differences are found.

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

## Ruff-C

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

