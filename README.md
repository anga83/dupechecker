# DupeChecker

A terminal application (TUI) that compares two directories by file content
hashes — independent of file names — and writes the result to a CSV report.

Built with Python's standard library only (`curses`, `hashlib`, `csv`);
no third-party dependencies. Requires Python 3.10+.

## How it works

1. Enter a **left** and a **right** directory.
2. Pick a **hash algorithm** (default `sha256`; also `sha512`, `sha1`, `md5`,
   `sha3_256`, `blake2b`, `blake2s`).
3. Confirm or change the **output CSV file** (an example path is prefilled).
4. Both directories are scanned recursively and every file is hashed.
5. Files are compared **by hash only** — identical content in
   `left/a.txt` and `right/copy.txt` counts as a match.
6. A scrollable, color-coded result view is shown and the CSV report is
   written to the chosen file (default: `dupe_report.csv` in the working
   directory).

## CSV report

The report has one row per finding with the columns
`Category, Hash, Size (Bytes), Left path, Right path` and three categories:

| Category        | Meaning                                                        |
| --------------- | -------------------------------------------------------------- |
| `MATCH`         | File on the left has a counterpart on the right (same hash)    |
| `DUPLICATE LEFT`| Two files on the left side share the same hash (same-side dup) |
| `DUPLICATE RIGHT`| Two files on the right side share the same hash (same-side dup)|
| `ONLY LEFT`     | File on the left has no counterpart on the right               |
| `ONLY RIGHT`    | File on the right has no counterpart on the left               |

If the same content exists multiple times on a side, every cross-side
combination is listed as its own `MATCH` row, and each pair of same-side
copies gets an additional `DUPLICATE LEFT`/`DUPLICATE RIGHT` row. The CSV is UTF-8 with BOM, so it opens
correctly in Excel.

## Usage

Interactive TUI (asks for both directories and the algorithm):

```bash
python3 dupechecker.py
```

Headless mode for scripts and automation:

```bash
python3 dupechecker.py /path/left /path/right --algo sha256 --csv report.csv
```

| Option         | Description                                    |
| -------------- | ---------------------------------------------- |
| `left, right`  | The two directories to compare (headless mode) |
| `--algo ALGO`  | Hash algorithm (default: `sha256`)             |
| `--csv FILE`   | Output CSV file (default: `dupe_report.csv`)   |
| `--list-algos` | List available hash algorithms and exit        |

## TUI keys

| Screen            | Keys                                                        |
| ----------------- | ----------------------------------------------------------- |
| Directory input   | `Tab`/`Enter` next field, `Enter` (last field) start, `Left`/`Right` move cursor, `Backspace`/`Delete` edit, `Ctrl+U` clear line, `ESC` cancel |

Paths may contain spaces; they can be typed as-is or wrapped in
`'single'` or `"double"` quotes, which are stripped automatically.
| Algorithm select  | `Up`/`Down` select, `Enter` confirm, `ESC` cancel           |
| Results           | `Up`/`Down`/`PgUp`/`PgDn` scroll, `s` rewrite CSV, `q` quit |

Unreadable files are skipped and reported. `Ctrl+C` aborts at any time.
