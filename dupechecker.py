#!/usr/bin/env python3
"""DupeChecker – TUI for comparing two directories via file hashes.

Compares all files of two directories by content hash, independent of
file names, using a selectable hash algorithm, and creates a CSV report
with three categories: MATCH (left/right path), ONLY LEFT, ONLY RIGHT.

Without arguments the interactive TUI (curses) starts. With arguments a
headless mode runs, e.g.:

    python3 dupechecker.py /path/left /path/right --algo sha256 --csv report.csv
"""

from __future__ import annotations

import argparse
import csv
import curses
import hashlib
import os
import sys

# Curated, sensibly sorted selection; sha256 as the default.
HASH_ALGOS = ["sha256", "sha512", "sha1", "md5", "sha3_256", "blake2b", "blake2s"]
DEFAULT_ALGO = "sha256"
CHUNK_SIZE = 1024 * 1024  # 1 MiB per read
CSV_DEFAULT = "dupe_report.csv"

KIND_MATCH = "MATCH"
KIND_ONLY_LEFT = "ONLY LEFT"
KIND_ONLY_RIGHT = "ONLY RIGHT"
KIND_DUP_LEFT = "DUPLICATE LEFT"
KIND_DUP_RIGHT = "DUPLICATE RIGHT"

CSV_FIELDS = ["Category", "Hash", "Size (Bytes)", "Left path", "Right path"]


# --------------------------------------------------------------------------
# Core logic
# --------------------------------------------------------------------------

def scan_files(root: str) -> list[str]:
    """Returns relative paths of all regular files under root."""
    result: list[str] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames.sort()
        for name in sorted(filenames):
            full = os.path.join(dirpath, name)
            if os.path.isfile(full) and not os.path.islink(full):
                result.append(os.path.relpath(full, root))
    return result


def hash_file(path: str, algo: str) -> tuple[str | None, int]:
    """Hashes a file; returns (hexdigest|None on error, size)."""
    h = hashlib.new(algo)
    size = 0
    try:
        with open(path, "rb") as fh:
            while True:
                chunk = fh.read(CHUNK_SIZE)
                if not chunk:
                    break
                h.update(chunk)
                size += len(chunk)
    except OSError:
        return None, 0
    return h.hexdigest(), size


def build_index(root: str, algo: str, progress=None) -> tuple[dict[str, list[str]], list[str], dict[str, int]]:
    """Builds hash -> [relative paths] for a directory, including file sizes."""
    files = scan_files(root)
    index: dict[str, list[str]] = {}
    sizes: dict[str, int] = {}
    errors: list[str] = []
    for i, rel in enumerate(files):
        full = os.path.join(root, rel)
        digest, _size = hash_file(full, algo)
        if digest is None:
            errors.append(rel)
        else:
            index.setdefault(digest, []).append(rel)
            try:
                sizes[digest] = os.path.getsize(full)
            except OSError:
                pass
        if progress:
            progress(i + 1, len(files), rel)
    return index, errors, sizes


def _dup_rows(idx: dict[str, list[str]], sizes: dict[str, int], kind: str) -> list[dict]:
    """Rows for same-side duplicates: every pair of files sharing a hash."""
    rows: list[dict] = []
    for digest in sorted(idx.keys()):
        paths = sorted(idx[digest])
        if len(paths) < 2:
            continue
        size = sizes.get(digest, "")
        for a in range(len(paths)):
            for b in range(a + 1, len(paths)):
                rows.append({
                    "Category": kind,
                    "Hash": digest,
                    "Size (Bytes)": size,
                    "Left path": paths[a],
                    "Right path": paths[b],
                })
    return rows


def compare(left_idx: dict[str, list[str]], right_idx: dict[str, list[str]],
            left_sizes: dict[str, int], right_sizes: dict[str, int]) -> list[dict]:
    """Compares both indices by hash; returns rows for the CSV report."""
    rows: list[dict] = []

    for digest in sorted(left_idx.keys() & right_idx.keys()):
        size = left_sizes.get(digest, "")
        for lp in sorted(left_idx[digest]):
            for rp in sorted(right_idx[digest]):
                rows.append({
                    "Category": KIND_MATCH,
                    "Hash": digest,
                    "Size (Bytes)": size,
                    "Left path": lp,
                    "Right path": rp,
                })
    rows.extend(_dup_rows(left_idx, left_sizes, KIND_DUP_LEFT))
    rows.extend(_dup_rows(right_idx, right_sizes, KIND_DUP_RIGHT))
    for digest in sorted(left_idx.keys() - right_idx.keys()):
        size = left_sizes.get(digest, "")
        for lp in sorted(left_idx[digest]):
            rows.append({
                "Category": KIND_ONLY_LEFT,
                "Hash": digest,
                "Size (Bytes)": size,
                "Left path": lp,
                "Right path": "",
            })
    for digest in sorted(right_idx.keys() - left_idx.keys()):
        size = right_sizes.get(digest, "")
        for rp in sorted(right_idx[digest]):
            rows.append({
                "Category": KIND_ONLY_RIGHT,
                "Hash": digest,
                "Size (Bytes)": size,
                "Left path": "",
                "Right path": rp,
            })
    return rows


def write_csv(rows: list[dict], path: str) -> None:
    with open(path, "w", newline="", encoding="utf-8-sig") as fh:
        writer = csv.DictWriter(fh, fieldnames=CSV_FIELDS)
        writer.writeheader()
        writer.writerows(rows)


def run_headless(args: argparse.Namespace) -> int:
    """Non-interactive mode for scripts and tests."""
    left, right = os.path.abspath(args.left), os.path.abspath(args.right)
    for side, root in (("left", left), ("right", right)):
        if not os.path.isdir(root):
            print(f"Error: {side} directory does not exist: {root}", file=sys.stderr)
            return 2
    for label, root in (("left ", left), ("right", right)):
        print(f"Hashing {label}: {root}")
    left_idx, left_err, left_sizes = build_index(
        left, args.algo, lambda n, t, p: print(f"\r  left : {n}/{t}", end="", flush=True))
    print()
    right_idx, right_err, right_sizes = build_index(
        right, args.algo, lambda n, t, p: print(f"\r  right: {n}/{t}", end="", flush=True))
    print()
    rows = compare(left_idx, right_idx, left_sizes, right_sizes)
    write_csv(rows, args.csv)
    matches = sum(1 for r in rows if r["Category"] == KIND_MATCH)
    dup_l = sum(1 for r in rows if r["Category"] == KIND_DUP_LEFT)
    dup_r = sum(1 for r in rows if r["Category"] == KIND_DUP_RIGHT)
    only_l = sum(1 for r in rows if r["Category"] == KIND_ONLY_LEFT)
    only_r = sum(1 for r in rows if r["Category"] == KIND_ONLY_RIGHT)
    print(f"Report: {args.csv}")
    print(f"Hash algorithm: {args.algo}")
    print(f"MATCH: {matches}  DUPLICATE LEFT: {dup_l}  DUPLICATE RIGHT: {dup_r}  "
          f"ONLY LEFT: {only_l}  ONLY RIGHT: {only_r}")
    for label, errs in (("left", left_err), ("right", right_err)):
        for e in errs:
            print(f"Warning: unreadable ({label}): {e}", file=sys.stderr)
    return 0


# --------------------------------------------------------------------------
# TUI
# --------------------------------------------------------------------------

class TextInput:
    """Single-line input field with a movable cursor inside the curses TUI."""

    def __init__(self, label: str, value: str = ""):
        self.label = label
        self.value = value
        self.pos = len(value)
        self.active = False

    def insert(self, ch: str) -> None:
        self.value = self.value[:self.pos] + ch + self.value[self.pos:]
        self.pos += 1

    def backspace(self) -> None:
        if self.pos > 0:
            self.value = self.value[:self.pos - 1] + self.value[self.pos:]
            self.pos -= 1

    def delete(self) -> None:
        if self.pos < len(self.value):
            self.value = self.value[:self.pos] + self.value[self.pos + 1:]

    def handle_key(self, key) -> None:
        """Handles an editing key (Enter is handled by the caller)."""
        if key == "\x15":  # Ctrl+U: clear the whole line
            self.value = ""
            self.pos = 0
        elif key in (curses.KEY_BACKSPACE, 127, 8, "\x7f", "\x08"):
            self.backspace()
        elif key == curses.KEY_DC:
            self.delete()
        elif key == curses.KEY_LEFT:
            self.pos = max(0, self.pos - 1)
        elif key == curses.KEY_RIGHT:
            self.pos = min(len(self.value), self.pos + 1)
        elif key == curses.KEY_HOME:
            self.pos = 0
        elif key == curses.KEY_END:
            self.pos = len(self.value)
        elif isinstance(key, str) and key.isprintable():
            self.insert(key)


def draw_center(stdscr, y: int, text: str, attr=0) -> None:
    max_y, max_x = stdscr.getmaxyx()
    if 0 <= y < max_y:
        x = max(0, (max_x - len(text)) // 2)
        try:
            stdscr.addnstr(y, x, text, max_x - 1, attr)
        except curses.error:
            pass


def read_key(stdscr):
    """get_wch with ESC handling: a bare ESC is returned as-is; an
    unrecognized escape sequence (e.g. arrow keys with a mismatched
    terminfo) is swallowed and None is returned."""
    key = stdscr.get_wch()
    if key != "\x1b":
        return key
    stdscr.timeout(50)
    swallowed = False
    try:
        while True:
            stdscr.get_wch()
            swallowed = True
    except curses.error:
        pass
    finally:
        stdscr.timeout(-1)
    return None if swallowed else "\x1b"


def screen_input(stdscr, title: str, fields: list[TextInput]) -> bool:
    """Shows input fields; Enter in the last field finishes. ESC cancels."""
    active = 0
    fields[0].active = True

    def draw() -> tuple[int, int] | None:
        """Draws the screen; returns (row, column) for the active cursor."""
        stdscr.erase()
        max_y, max_x = stdscr.getmaxyx()
        draw_center(stdscr, 1, title, curses.A_BOLD)
        draw_center(stdscr, 3, 'Spaces allowed; \'single\' or "double" quotes optional. '
                               "Tab/Enter switches, ESC cancels")
        cursor = None
        start_y = 5
        for i, field in enumerate(fields):
            y = start_y + i * 2
            label = field.label
            stdscr.addnstr(y, 2, label, max_x - 4, curses.A_BOLD)
            attr = curses.A_REVERSE if field.active else curses.A_UNDERLINE
            width = max(4, max_x - len(label) - 6)
            # Sliding window so the cursor stays visible in long paths.
            start = 0
            if len(field.value) > width:
                start = max(0, min(field.pos - width // 2, len(field.value) - width))
            shown = field.value[start:start + width]
            try:
                stdscr.addnstr(y, len(label) + 2, shown, max_x - len(label) - 4, attr)
            except curses.error:
                pass
            if field.active:
                cursor = (y, len(label) + 2 + (field.pos - start))
        draw_center(stdscr, max_y - 2, "[Tab/Enter] next field   [Arrows] move cursor   "
                                        "[Ctrl+U] clear   [ESC] Cancel")
        stdscr.refresh()
        return cursor

    while True:
        cursor = draw()
        if cursor:
            try:
                stdscr.move(*cursor)
            except curses.error:
                pass
            stdscr.refresh()

        key = read_key(stdscr)
        if key is None:
            continue
        if key == curses.KEY_RESIZE:
            continue
        if key == "\x1b":
            return False
        if key in ("\n", "\r", curses.KEY_ENTER, "\t", curses.KEY_DOWN):
            if key in ("\n", "\r", curses.KEY_ENTER) and active == len(fields) - 1:
                return True  # Enter in the last field finishes input
            fields[active].active = False
            active = (active + 1) % len(fields)
            fields[active].active = True
            continue
        if key in (curses.KEY_BTAB, curses.KEY_UP):
            fields[active].active = False
            active = (active - 1) % len(fields)
            fields[active].active = True
            continue
        fields[active].handle_key(key)


def screen_algo(stdscr, algos: list[str]) -> str | None:
    """Selects the hash algorithm with arrow keys; ESC cancels."""
    sel = algos.index(DEFAULT_ALGO) if DEFAULT_ALGO in algos else 0
    while True:
        stdscr.erase()
        max_y, max_x = stdscr.getmaxyx()
        draw_center(stdscr, 1, "Select hash algorithm", curses.A_BOLD)
        draw_center(stdscr, 3, "Arrow keys up/down, Enter confirms, ESC cancels")
        for i, algo in enumerate(algos):
            y = 5 + i
            if y >= max_y - 2:
                break
            attr = curses.A_REVERSE if i == sel else curses.A_NORMAL
            marker = "> " if i == sel else "  "
            try:
                stdscr.addnstr(y, 4, marker + algo, max_x - 6, attr)
            except curses.error:
                pass
        draw_center(stdscr, max_y - 2, "[Up/Down] select   [Enter] OK   [ESC] Cancel")
        stdscr.refresh()

        key = read_key(stdscr)
        if key is None:
            continue
        if key == curses.KEY_RESIZE:
            continue
        if key == "\x1b":
            return None
        if key in ("\n", "\r", curses.KEY_ENTER):
            return algos[sel]
        if key in (curses.KEY_UP, "k"):
            sel = (sel - 1) % len(algos)
        elif key in (curses.KEY_DOWN, "j"):
            sel = (sel + 1) % len(algos)


def screen_progress(stdscr, algo: str, left: str, right: str):
    """Scans and hashes both directories with a progress display."""
    state = {"left_n": 0, "left_t": 0, "right_n": 0, "right_t": 0, "current": ""}

    def draw():
        stdscr.erase()
        max_y, max_x = stdscr.getmaxyx()
        draw_center(stdscr, 1, "Comparing directories ...", curses.A_BOLD)
        draw_center(stdscr, 3, f"Algorithm: {algo}")
        draw_center(stdscr, 5, f"left : {left}")
        draw_center(stdscr, 6, f"right: {right}")
        if state["left_t"]:
            draw_center(stdscr, 8, f"left : {state['left_n']}/{state['left_t']} files hashed")
        if state["right_t"]:
            draw_center(stdscr, 9, f"right: {state['right_n']}/{state['right_t']} files hashed")
        cur = state["current"]
        if len(cur) > max_x - 8:
            cur = "..." + cur[-(max_x - 9):]
        draw_center(stdscr, 11, cur)
        draw_center(stdscr, max_y - 2, "Please wait ... (Ctrl+C aborts)")
        stdscr.refresh()

    def make_progress(prefix: str):
        def progress(n: int, total: int, rel: str):
            state[f"{prefix}_n"] = n
            state[f"{prefix}_t"] = total
            state["current"] = f"{prefix}: {rel}"
            if n % 20 == 0 or n == total:
                draw()
        return progress

    draw()
    left_idx, left_err, left_sizes = build_index(left, algo, make_progress("left"))
    right_idx, right_err, right_sizes = build_index(right, algo, make_progress("right"))
    return left_idx, right_idx, left_err, right_err, left_sizes, right_sizes


def screen_results(stdscr, algo: str, rows: list[dict], errors: list[str],
                   left: str, right: str, csv_path: str) -> str | None:
    """Shows the scrollable result and writes the CSV report."""
    lines: list[tuple[str, str]] = []  # (category, text)
    counts = {KIND_MATCH: 0, KIND_DUP_LEFT: 0, KIND_DUP_RIGHT: 0,
              KIND_ONLY_LEFT: 0, KIND_ONLY_RIGHT: 0}
    for r in rows:
        counts[r["Category"]] += 1
        if r["Category"] == KIND_MATCH:
            lines.append((r["Category"], f"{r['Left path']}  <->  {r['Right path']}"))
        elif r["Category"] == KIND_DUP_LEFT:
            lines.append((r["Category"], f"{r['Left path']}  <->  {r['Right path']}  [duplicate left]"))
        elif r["Category"] == KIND_DUP_RIGHT:
            lines.append((r["Category"], f"{r['Left path']}  <->  {r['Right path']}  [duplicate right]"))
        elif r["Category"] == KIND_ONLY_LEFT:
            lines.append((r["Category"], r["Left path"]))
        else:
            lines.append((r["Category"], r["Right path"]))

    offset = 0
    status = f"CSV written: {csv_path}"
    try:
        write_csv(rows, csv_path)
    except OSError as exc:
        status = f"CSV error: {exc}"

    while True:
        stdscr.erase()
        max_y, max_x = stdscr.getmaxyx()
        draw_center(stdscr, 1, "Results", curses.A_BOLD)
        summary = (f"{counts[KIND_MATCH]} matches   {counts[KIND_DUP_LEFT]} dup left   "
                   f"{counts[KIND_DUP_RIGHT]} dup right   {counts[KIND_ONLY_LEFT]} only left   "
                   f"{counts[KIND_ONLY_RIGHT]} only right   [{algo}]")
        draw_center(stdscr, 2, summary)
        draw_center(stdscr, 3, f"left : {left}")
        draw_center(stdscr, 4, f"right: {right}")
        top = 5
        if errors:
            draw_center(stdscr, 5, f"! {len(errors)} file(s) unreadable (skipped)",
                        curses.color_pair(2) | curses.A_BOLD)
            top = 6

        list_top = top + 1
        visible = max_y - list_top - 3
        if visible < 1:
            visible = 1
        offset = max(0, min(offset, max(0, len(lines) - visible)))
        for i in range(visible):
            idx = offset + i
            if idx >= len(lines):
                break
            kind, text = lines[idx]
            attr = curses.A_NORMAL
            if kind == KIND_MATCH:
                attr = curses.color_pair(1)
            elif kind == KIND_DUP_LEFT or kind == KIND_DUP_RIGHT:
                attr = curses.color_pair(4)
            elif kind == KIND_ONLY_LEFT:
                attr = curses.color_pair(2)
            elif kind == KIND_ONLY_RIGHT:
                attr = curses.color_pair(3)
            shown = text if len(text) <= max_x - 4 else text[:max_x - 7] + "..."
            try:
                stdscr.addnstr(list_top + i, 2, shown, max_x - 4, attr)
            except curses.error:
                pass
        if not lines:
            draw_center(stdscr, list_top, "No differences - both directories are hash-identical.")

        try:
            stdscr.addnstr(max_y - 2, 2, status[:max_x - 4], max_x - 4, curses.A_BOLD)
        except curses.error:
            pass
        draw_center(stdscr, max_y - 1, "[Up/Down/PgUp/PgDn] scroll   [s] rewrite CSV   [q] Quit")
        stdscr.refresh()

        key = read_key(stdscr)
        if key is None:
            continue
        if key == curses.KEY_RESIZE:
            continue
        if key in ("q", "Q", "\x1b"):
            return None
        if key in ("s", "S"):
            try:
                write_csv(rows, csv_path)
                status = f"CSV written: {csv_path}"
            except OSError as exc:
                status = f"CSV error: {exc}"
        elif key in (curses.KEY_UP, "k"):
            offset = max(0, offset - 1)
        elif key in (curses.KEY_DOWN, "j"):
            offset += 1
        elif key == curses.KEY_PPAGE:
            offset -= visible
        elif key == curses.KEY_NPAGE:
            offset += visible


def parse_path(raw: str) -> str:
    """Cleans a typed path: strips whitespace and matching surrounding
    single or double quotes (so paths with spaces can be quoted)."""
    path = raw.strip()
    if len(path) >= 2 and path[0] == path[-1] and path[0] in ("'", '"'):
        path = path[1:-1]
    return path.strip()


def run_tui(stdscr) -> int:
    curses.curs_set(1)
    curses.start_color()
    curses.use_default_colors()
    curses.init_pair(1, curses.COLOR_GREEN, -1)   # matches
    curses.init_pair(2, curses.COLOR_YELLOW, -1)  # only left
    curses.init_pair(3, curses.COLOR_CYAN, -1)    # only right
    curses.init_pair(4, curses.COLOR_MAGENTA, -1) # same-side duplicates
    stdscr.keypad(True)

    algos = [a for a in HASH_ALGOS if a in hashlib.algorithms_available]
    if not algos:
        algos = [DEFAULT_ALGO]

    while True:  # outer loop: allows retrying after cancelled algo selection
        fields = [TextInput("Left directory :"),
                  TextInput("Right directory:")]
        if not screen_input(stdscr, "DupeChecker - enter directories", fields):
            return 1
        left, right = parse_path(fields[0].value), parse_path(fields[1].value)
        left, right = os.path.expanduser(left), os.path.expanduser(right)
        problems = []
        if not left or not right:
            problems.append("Both directories must be provided.")
        else:
            if not os.path.isdir(left):
                problems.append(f"Left: not a directory: {left}")
            if not os.path.isdir(right):
                problems.append(f"Right: not a directory: {right}")
        if problems:
            max_y, max_x = stdscr.getmaxyx()
            for i, msg in enumerate(problems):
                draw_center(stdscr, max_y - 4 + i, msg[:max_x - 2], curses.color_pair(2) | curses.A_BOLD)
            stdscr.refresh()
            curses.napms(2500)
            continue

        algo = screen_algo(stdscr, algos)
        if algo is None:
            return 1

        # Ask for the output CSV; a sensible example is prefilled.
        csv_default = os.path.join(os.getcwd(), CSV_DEFAULT)
        while True:
            csv_fields = [TextInput("CSV output file:", csv_default)]
            if not screen_input(stdscr, "DupeChecker - output CSV file", csv_fields):
                return 1
            csv_path = os.path.expanduser(parse_path(csv_fields[0].value))
            if not csv_path:
                csv_path = csv_default
            csv_path = os.path.abspath(csv_path)
            if os.path.isdir(os.path.dirname(csv_path)):
                break
            max_y, max_x = stdscr.getmaxyx()
            msg = f"Directory does not exist: {os.path.dirname(csv_path)}"
            draw_center(stdscr, max_y - 4, msg[:max_x - 2], curses.color_pair(2) | curses.A_BOLD)
            stdscr.refresh()
            curses.napms(2500)

        left = os.path.abspath(left)
        right = os.path.abspath(right)
        left_idx, right_idx, left_err, right_err, left_sizes, right_sizes = screen_progress(
            stdscr, algo, left, right)
        rows = compare(left_idx, right_idx, left_sizes, right_sizes)
        screen_results(stdscr, algo, rows, left_err + right_err, left, right, csv_path)
        return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Compares two directories via file hashes and creates a "
                    "CSV report (MATCH / ONLY LEFT / ONLY RIGHT).")
    parser.add_argument("left", nargs="?", help="left directory")
    parser.add_argument("right", nargs="?", help="right directory")
    parser.add_argument("--algo", default=DEFAULT_ALGO,
                        help=f"hash algorithm (default: {DEFAULT_ALGO})")
    parser.add_argument("--csv", default=CSV_DEFAULT, help="output file (CSV)")
    parser.add_argument("--list-algos", action="store_true",
                        help="list available hash algorithms and exit")
    args = parser.parse_args()

    if args.list_algos:
        for a in HASH_ALGOS:
            print(a)
        return 0

    if args.left or args.right:
        if not (args.left and args.right):
            parser.error("Please provide both directories (or none for the TUI).")
        if args.algo not in hashlib.algorithms_available:
            parser.error(f"Unknown algorithm: {args.algo}")
        return run_headless(args)

    try:
        return curses.wrapper(run_tui)
    except KeyboardInterrupt:
        print("Aborted.")
        return 130


if __name__ == "__main__":
    sys.exit(main())
