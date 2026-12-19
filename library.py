"""Read Vim help: tags files, help text, and the way ``:help`` matches and ranks tags.

The matching follows Vim's own source (``src/help.c`` ``find_help_tags`` and ``help_heuristic``,
``src/tag.c`` ``findtags_match_tag`` and ``findtags_in_help_init``); tags of a folder without a
tags file are made the way ``:helptags`` makes them (``src/help.c`` ``helptags_one``). The tag and
link syntax is the one of ``runtime/syntax/help.vim``.
"""
from __future__ import annotations

import math
import os
import re
import time
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

DEFAULT_MAX_CHARS = 12_000
MAX_CHARS_LIMIT = 100_000
MAX_FILE_BYTES = 32 * 1024 * 1024
MAX_QUERY_CHARS = 200
MAX_LINKS = 100
SEARCH_SECONDS = 60.0
TAG_SECONDS = 5.0  # for matching one pattern against every tag
MAX_CHOICES = 6  # variable repeats and grouped alternatives in one pattern
MAX_TAG_STEPS = 100_000_000  # ways a pattern may be tried on one tag (well under a second)
WALK_DEPTH = 6
WALK_BUDGET = 20_000  # folders looked at under one configured path
TAG_MANY = 300  # :help keeps the best 300 matches (vim.h)

_TAGS_FILE = re.compile(r"^tags(?:-([A-Za-z]{2}))?$")
_TRANSLATED = re.compile(r"^.+\.([A-Za-z]{2})x$")  # foo.jax: Japanese help, as :helptags reads them
# runtime/syntax/help.vim: helpHyperTextJump, helpSectionDelim.
_LINK = re.compile(r"(?<!\\)\|([#-)!+-~]+)\|")
_SECTION = re.compile(r"^===.*===$|^---.*--$")


class SettingsError(ValueError):
    """The plugin settings are unusable."""


class LookupFailed(ValueError):
    """A tag, file or line asked for does not exist."""


def configured_paths(value: Any) -> list[Path]:
    """Validate ``settings.paths``: help folders, tags files, or folders to look for them in."""
    if value in (None, ""):
        return []
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list) or not all(isinstance(p, str) and p.strip() for p in value):
        raise SettingsError("settings.paths must be a list of Vim help folders or folders holding them")
    return [Path(p.strip()).expanduser() for p in value]


def max_chars(value: Any) -> int:
    if value in (None, ""):
        return DEFAULT_MAX_CHARS
    if not isinstance(value, int) or isinstance(value, bool) or not 1_000 <= value <= MAX_CHARS_LIMIT:
        raise SettingsError(f"settings.max_chars must be an integer from 1000 to {MAX_CHARS_LIMIT}")
    return value


# --- Finding help folders ---------------------------------------------------------------------------

def _help_lang(name: str) -> str | None:
    """The language of a help file name, as :helptags gives it: ``.txt`` is English."""
    if name.lower().endswith(".txt"):
        return "en"
    match = _TRANSLATED.match(name)
    return match.group(1).lower() if match else None


@dataclass
class Collection:
    """The help of one language in one folder: from its tags file, or made like :helptags."""

    folder: Path
    lang: str
    tags_file: Path | None

    @property
    def source(self) -> str:
        return str(self.folder)


def _collections(folder: Path) -> list[Collection]:
    try:
        names = sorted(p.name for p in folder.iterdir() if p.is_file())
    except OSError:
        return []
    by_lang: dict[str, Path | None] = {}
    for name in names:
        match = _TAGS_FILE.match(name)
        if match:
            by_lang[(match.group(1) or "en").lower()] = folder / name
    if folder.name == "doc" or by_lang:
        # Help files without a tags file of their language (``:helptags`` never ran): make the tags.
        for name in names:
            lang = _help_lang(name)
            if lang and lang not in by_lang and name != "tags":
                by_lang[lang] = None
    order = sorted(by_lang, key=lambda lang: (lang != "en", lang))
    return [Collection(folder, lang, by_lang[lang]) for lang in order]


def _walk(root: Path, problems: list[str]) -> list[Path]:
    """Folders under *root* that hold help: a tags file, or a ``doc`` folder with help files."""
    found: list[Path] = []
    seen: set[str] = set()
    budget = WALK_BUDGET
    stack: list[tuple[Path, int]] = [(root, 0)]
    while stack:
        folder, depth = stack.pop()
        try:
            real = os.path.realpath(folder)
        except OSError:
            continue
        if real in seen:
            continue
        seen.add(real)
        budget -= 1
        if budget < 0:
            problems.append(f"{root}: stopped looking for help folders after {WALK_BUDGET} folders")
            break
        if _collections(folder):
            found.append(folder)
            continue
        if depth >= WALK_DEPTH:
            continue
        try:
            children = sorted((p for p in folder.iterdir() if p.is_dir() and not p.name.startswith(".")),
                              reverse=True)
        except OSError:
            continue
        stack.extend((child, depth + 1) for child in children)
    return found


def discover(paths: list[Path]) -> tuple[list[Collection], list[str]]:
    """Every help collection under the configured paths, in their order, and what went wrong."""
    collections: list[Collection] = []
    problems: list[str] = []
    seen: set[tuple[str, str]] = set()
    for path in paths:
        if path.is_file() and _TAGS_FILE.match(path.name):
            folders = [path.parent]
        elif path.is_dir():
            folders = _walk(path, problems)
        else:
            problems.append(f"{path}: not found")
            continue
        if not folders:
            problems.append(f"{path}: no Vim help found (a tags file, or a doc folder of help files)")
        for folder in folders:
            for collection in _collections(folder):
                key = (os.path.realpath(folder), collection.lang)
                if key not in seen:
                    seen.add(key)
                    collections.append(collection)
    return collections, problems


# --- Reading files -----------------------------------------------------------------------------------

def _read_text(path: Path) -> str:
    try:
        size = path.stat().st_size
    except OSError as exc:
        raise LookupFailed(f"{path}: {exc.strerror or exc}") from None
    if size > MAX_FILE_BYTES:
        raise LookupFailed(f"{path}: larger than {MAX_FILE_BYTES // (1024 * 1024)} MB, not read")
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise LookupFailed(f"{path}: {exc.strerror or exc}") from None
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return data.decode("latin-1")


def _lines(text: str) -> list[str]:
    return text.replace("\r\n", "\n").replace("\r", "\n").split("\n")


def _safe_name(name: str) -> bool:
    """A help file named by a tags file: relative, inside its folder (no ``..``), not hidden."""
    if not name or "\\" in name or name.startswith("/") or (len(name) > 1 and name[1] == ":"):
        return False
    return all(part not in ("", ".", "..") and not part.startswith(".") for part in name.split("/"))


@dataclass
class Tag:
    name: str
    file: str
    command: str
    collection: Collection = field(repr=False)


def _unescape_command(command: str) -> tuple[int | None, str | None]:
    """A tags file command: a line number, or a ``/pattern`` (``\\/`` and ``\\\\`` escaped)."""
    command = command.strip()
    if command.isdigit():
        return int(command), None
    if command[:1] in "/?":
        body = command[1:]
        if body.endswith(command[0]) and not body.endswith("\\" + command[0]):
            body = body[:-1]
        out, i = [], 0
        while i < len(body):
            if body[i] == "\\" and i + 1 < len(body) and body[i + 1] in "\\/?":
                out.append(body[i + 1])
                i += 2
                continue
            out.append(body[i])
            i += 1
        return None, "".join(out)
    return None, None


def _tag_definitions(line: str) -> list[str]:
    """The ``*tag*`` definitions on a line, by the rules of :helptags (``helptags_one``)."""
    found = []
    p1 = line.find("*")
    while p1 != -1:
        p2 = line.find("*", p1 + 1)
        if p2 == -1:
            break
        if p2 > p1 + 1:
            body = line[p1 + 1:p2]
            after = line[p2 + 1:p2 + 2]
            if (not any(c in body for c in " \t|") and (p1 == 0 or line[p1 - 1] in " \t")
                    and after in ("", " ", "\t", "\n", "\r")):
                found.append(body)
                p2 = line.find("*", p2 + 1)
                if p2 == -1:
                    break
        p1 = p2
    return found


def _starts_example(line: str) -> bool:
    """A line ending in `` >`` (or ``>`` plus a language name, ``>vim``) opens an example block."""
    stripped = line.rstrip("\r\n")
    end = len(stripped) - 1
    while end > 0 and (stripped[end].islower() and stripped[end].isascii() or stripped[end].isdigit()):
        end -= 1
    return end >= 0 and stripped[end:end + 1] == ">" and (end == 0 or stripped[end - 1] == " ")


def _ends_example(line: str) -> bool:
    return bool(line) and line[0] not in " \t"


def _help_files(collection: Collection) -> list[str]:
    """Help files of *collection*'s language under its folder, relative (``:helptags`` uses ``**``)."""
    names = []
    for current, dirs, files in os.walk(collection.folder):
        dirs[:] = sorted(d for d in dirs if not d.startswith("."))
        rel_dir = os.path.relpath(current, collection.folder)
        for name in sorted(files):
            if _help_lang(name) == collection.lang and not name.startswith("."):
                rel = name if rel_dir == "." else f"{rel_dir}/{name}".replace(os.sep, "/")
                names.append(rel)
    return names


def load_tags(collection: Collection, problems: list[str] | None = None) -> list[Tag]:
    """The tags of *collection*: its tags file, or made from its help files like :helptags."""
    tags: list[Tag] = []
    if collection.tags_file is not None:
        for raw in _lines(_read_text(collection.tags_file)):
            if not raw or raw.startswith("!_TAG_"):
                continue
            parts = raw.split("\t")
            if len(parts) < 3:
                continue
            name, file, command = parts[0], parts[1], "\t".join(parts[2:])
            tags.append(Tag(name, file, command, collection))
        return tags
    for file in _help_files(collection):
        try:
            text = _read_text(collection.folder / file)
        except LookupFailed as exc:
            if problems is not None:
                problems.append(str(exc))
            continue
        in_example = False
        for line in _lines(text):
            if in_example:
                if not _ends_example(line):
                    continue
                in_example = False
            for name in _tag_definitions(line):
                escaped = name.replace("\\", "\\\\").replace("/", "\\/")
                tags.append(Tag(name, file, f"/*{escaped}*", collection))
            if _starts_example(line):
                in_example = True
    tags.sort(key=lambda t: (t.name.encode("utf-8"), t.file))
    return tags


# --- :help matching ------------------------------------------------------------------------------------

_EXCEPT = {
    "*": "star", "g*": "gstar", "[*": "[star", "]*": "]star", ":*": ":star", "/*": "/star",
    "/\\*": "/\\\\star", '"*': "quotestar", "**": "starstar", "cpo-*": "cpo-star",
    "/\\(\\)": "/\\\\(\\\\)", "/\\%(\\)": "/\\\\%(\\\\)", "?": "?", "??": "??", ":?": ":?",
    "?<CR>": "?<CR>", "g?": "g?", "g?g?": "g?g?", "g??": "g??", "-?": "-?", "q?": "q?",
    "v_g?": "v_g?", "/\\?": "/\\\\?", "/\\z(\\)": "/\\\\z(\\\\)", "\\=": "\\\\=", ":s\\=": ":s\\\\=",
    "[count]": "\\[count]", "[quotex]": "\\[quotex]", "[range]": "\\[range]", ":[range]": ":\\[range]",
    "[pattern]": "\\[pattern]", "\\|": "\\\\bar", "\\%$": "/\\\\%\\$", "s/\\~": "s/\\\\\\~",
    "s/\\U": "s/\\\\U", "s/\\L": "s/\\\\L", "s/\\1": "s/\\\\1", "s/\\2": "s/\\\\2", "s/\\3": "s/\\\\3",
    "s/\\9": "s/\\\\9",
}
_EXPR_TABLE = ("!=?", "!~?", "<=?", "<?", "==?", "=~?", ">=?", ">?", "is?", "isnot?")


def _isalpha(c: str) -> bool:
    return c.isascii() and c.isalpha()


def _isalnum(c: str) -> bool:
    return c.isascii() and c.isalnum()


def help_pattern(arg: str) -> str:
    """The tag pattern ``:help {arg}`` searches for (``find_help_tags`` in Vim's ``src/help.c``)."""
    if arg[:5].lower() == "expr-":
        if arg[5:] in _EXPR_TABLE:
            return "".join("\\~" if c == "~" else c for c in arg)
    elif arg in _EXCEPT:
        return _EXCEPT[arg]
    if arg[:1] == "\\" and ((len(arg) == 2) or (len(arg) > 2 and arg[1] in "%_z@")):
        pattern = "/\\\\" + arg[1:]
        if pattern[3:5] == "_$":
            pattern = pattern[:4] + "\\$"
        return pattern
    out: list[str] = []
    if (arg[:1] == "[" and (arg[1:2] == ":" or arg[1:3] == "++")) or arg[:2] == "\\{":
        out.append("\\")
    start = 1 if arg[:2] == "('" else 0
    s = start
    while s < len(arg):
        c = arg[s]
        following = arg[s + 1] if s + 1 < len(arg) else ""
        if c == "|":
            out.append("bar")
            s += 1
            continue
        if c == '"':
            out.append("quote")
            s += 1
            continue
        if c == "*":
            out.append(".")
        elif c == "?":
            out.append(".")
            s += 1
            continue
        elif c in "$.~":
            out.append("\\")
        if c < " " or (c == "^" and following and (_isalpha(following) or following in "?@[\\]^")):
            built = "".join(out)
            if built and built[-1] not in "_\\":
                out.append("_")
            out.append("CTRL-")
            if c < " ":
                key = chr(ord(c) + ord("@"))
                out.append(key)
                if key == "\\":
                    out.append("\\")
            else:
                s += 1
                out.append(arg[s])
            if s + 1 < len(arg) and arg[s + 1] != "_":
                out.append("_")
            s += 1
            continue
        elif c == "^":
            out.append("\\")
        elif c == "\\" and following != "\\" and arg[start] == "/" and s == start + 1:
            out.append("\\")
        if arg[s:s + 7].upper() == "CTRL-\\_":
            out.append("CTRL-\\\\")
            s += 6
            c = arg[s]
        out.append(c)
        if c == "(" and following in ("{", "["):
            break
        if c == "'" and s > start and arg[start] == "'":
            break
        if c == "}" and s > start and arg[start] == "{":
            break
        s += 1
    pattern = "".join(out)
    if pattern.startswith("`"):
        if len(pattern) > 2 and pattern.endswith("`"):
            pattern = pattern[1:-1]
        elif len(pattern) > 3 and pattern.endswith("`,"):
            pattern = pattern[1:-2]
        elif len(pattern) > 4 and pattern.endswith("`\\."):
            pattern = pattern[1:-3]
    return pattern


# Vim's character classes; 'ignorecase' does not apply to them (pattern.txt, "character classes").
_CLASS_ESCAPES = {k: "(?-i:%s)" % v for k, v in {
    "s": "[ \\t]", "S": "[^ \\t]", "d": "[0-9]", "D": "[^0-9]", "w": "[0-9A-Za-z_]", "W": "[^0-9A-Za-z_]",
    "a": "[A-Za-z]", "A": "[^A-Za-z]", "l": "[a-z]", "L": "[^a-z]", "u": "[A-Z]", "U": "[^A-Z]",
    "x": "[0-9A-Fa-f]", "X": "[^0-9A-Fa-f]", "h": "[A-Za-z_]", "H": "[^A-Za-z_]",
    "o": "[0-7]", "O": "[^0-7]"}.items()}
# [:name:] inside a collection (pattern.txt); these do follow 'ignorecase'.
_POSIX_CLASSES = {
    "alnum": "0-9A-Za-z", "alpha": "A-Za-z", "blank": " \\t", "cntrl": "\\x00-\\x1f\\x7f", "digit": "0-9",
    "graph": "!-~", "lower": "a-z", "print": " -~", "punct": "!-/:-@\\[-`{-~", "space": " \\t\\n\\r\\f\\v",
    "upper": "A-Z", "xdigit": "0-9A-Fa-f", "return": "\\r", "tab": "\\t", "escape": "\\x1b",
    "backspace": "\\x08", "ident": "0-9A-Za-z_", "keyword": "0-9A-Za-z_\\xc0-\\xff",
    "fname": "0-9A-Za-z/.\\-_+,#$%~=",
}
_CHAR_ESCAPES = {"e": r"\x1b", "t": r"\t", "r": r"\r", "b": r"\x08", "n": r"\n"}


def _number_escape(text: str, at: int) -> tuple[int, int] | None:
    """``\\d123``, ``\\o40``, ``\\x20``, ``\\u20AC``, ``\\U1234abcd`` inside a collection: (code, end)."""
    kind = text[at:at + 1]
    digits = {"d": ("0123456789", 10, 10), "o": ("01234567", 8, 4), "x": ("0123456789abcdefABCDEF", 16, 2),
              "u": ("0123456789abcdefABCDEF", 16, 4), "U": ("0123456789abcdefABCDEF", 16, 8)}.get(kind)
    if digits is None:
        return None
    allowed, base, most = digits
    end = at + 1
    while end < len(text) and end - at - 1 < most and text[end] in allowed:
        end += 1
    if end == at + 1:
        return None
    code = int(text[at + 1:end], base)
    return (code, end) if code <= 0x10FFFF else None


def vim_regex(pattern: str) -> str:
    """A Python regex for a Vim pattern with 'magic' set (the constructs :help patterns use)."""
    return _translate(pattern)[0]


def _translate(pattern: str) -> tuple[str, int]:
    """The Python regex and its number of choices: what a backtracking matcher may have to retry.

    Python's ``re`` cannot be interrupted, so patterns whose work could explode are refused here:
    more than ``MAX_CHOICES`` choices, or a repeated group that itself holds a choice.
    """
    out: list[str] = []
    i, n = 0, len(pattern)
    atom_before = False  # whether a quantifier here has something to apply to
    branch_starts = [0]  # where the current branch begins in out, per open group
    group_varies = [False]  # whether the open group holds a repeat or an alternation, at any depth
    closed_varying_group = False
    choices = 0

    def add_choice() -> None:
        nonlocal choices
        choices += 1
        if choices > MAX_CHOICES:
            raise LookupFailed("pattern too complex")

    def append_repeat(token: str) -> None:
        if repeats_varying_group:
            raise LookupFailed("pattern too complex")
        if not token.startswith("{") or "," in token:  # only "{n}" leaves nothing to try again
            add_choice()
        group_varies[-1] = True
        out.append(token)

    while i < n:
        repeats_varying_group = closed_varying_group
        closed_varying_group = False
        c = pattern[i]
        if c == "\\" and i + 1 < n:
            d = pattern[i + 1]
            i += 2
            if d == "(":
                out.append("(")
                branch_starts.append(len(out))
                group_varies.append(False)
                atom_before = False
            elif d == "%" and pattern[i:i + 1] == "(":
                out.append("(?:")
                branch_starts.append(len(out))
                group_varies.append(False)
                i += 1
                atom_before = False
            elif d == ")":
                if len(branch_starts) > 1:
                    branch_starts.pop()
                    closed_varying_group = group_varies.pop()
                    group_varies[-1] |= closed_varying_group
                out.append(")")
                atom_before = True
            elif d == "|":
                if len(branch_starts) > 1:  # alternatives outside groups are tried once each
                    add_choice()
                    group_varies[-1] = True
                out.append("|")
                branch_starts[-1] = len(out)
                atom_before = False
            elif d in "+=?" and atom_before:
                append_repeat("+" if d == "+" else "?")
                atom_before = False
            elif d == "{" and atom_before:
                end = pattern.find("}", i)
                body = pattern[i:end] if end != -1 else None
                lazy = body is not None and body.startswith("-")
                body = body[1:] if lazy else body
                if body is not None and re.fullmatch(r"\d*(?:,\d*)?", body):
                    i = end + 1
                    if body in ("", ","):
                        quantifier = "*"
                    elif "," not in body:
                        quantifier = "{%s}" % body
                    else:
                        low, high = body.split(",")
                        quantifier = "{%s,%s}" % (low or "0", high)
                    append_repeat(quantifier + ("?" if lazy else ""))
                    atom_before = False
                else:
                    out.append(re.escape("{"))
                    atom_before = True
            elif d in "<>":
                out.append(r"\b")
                atom_before = False
            elif d in _CLASS_ESCAPES:
                out.append(_CLASS_ESCAPES[d])
                atom_before = True
            elif d in _CHAR_ESCAPES:
                out.append(_CHAR_ESCAPES[d])
                atom_before = True
            elif d in "123456789":  # a back reference; a missing group fails to compile, as in Vim (E65)
                out.append("\\" + d)
                atom_before = True
            elif d == "&":  # a branch: every concat before matches at the same position as the last
                start = branch_starts[-1]
                out[start:] = ["(?=" + "".join(out[start:]) + ")"]
                atom_before = False
            else:
                out.append(re.escape(d))
                atom_before = True
            continue
        if c == "[":
            end = i + 1
            if pattern[end:end + 1] == "^":
                end += 1
            if pattern[end:end + 1] == "]":
                end += 1
            while end < n and pattern[end] != "]":
                posix = re.match(r"\[:[a-z]+:\]", pattern[end:])
                end += posix.end() if posix else (2 if pattern[end] == "\\" else 1)
            if end < n:
                body = pattern[i + 1:end]
                cls = []
                j = 0
                while j < len(body):
                    ch = body[j]
                    posix = re.match(r"\[:([a-z]+):\]", body[j:])
                    if posix and posix.group(1) in _POSIX_CLASSES:
                        cls.append(_POSIX_CLASSES[posix.group(1)])
                        j += posix.end()
                        continue
                    if ch == "\\" and j + 1 < len(body):
                        nxt = body[j + 1]
                        code = _number_escape(body, j + 1)
                        if code is not None:
                            cls.append(re.escape(chr(code[0])))
                            j = code[1]
                            continue
                        if nxt in "]^-\\":
                            cls.append("\\" + nxt)
                        elif nxt in _CHAR_ESCAPES:
                            cls.append(_CHAR_ESCAPES[nxt])
                        else:  # "[\xyz]" matches '\', 'x', 'y' and 'z'
                            cls.append("\\\\" + re.escape(nxt))
                        j += 2
                        continue
                    cls.append("\\[" if ch == "[" else ch)
                    j += 1
                out.append("[" + "".join(cls) + "]")
                i = end + 1
                atom_before = True
                continue
            out.append(re.escape("["))
            i += 1
            atom_before = True
            continue
        if c == "*" and atom_before:
            append_repeat("*")
            atom_before = False
        elif c == ".":
            out.append(".")
            atom_before = True
        elif c == "^" and i == 0:
            out.append("^")
            atom_before = False
        elif c == "$" and i == n - 1:
            out.append("$")
            atom_before = False
        elif c == "~":  # the previous substitute string: there is none, so Vim cannot compile it (E33)
            raise re.error("~ needs a previous substitute string")
        else:  # a literal (also a '*' with nothing before it, as in Vim)
            out.append(re.escape(c))
            atom_before = True
        i += 1
    return "".join(out), choices


def help_heuristic(tag: str, offset: int, wrong_case: bool) -> int:
    """Vim's ``help_heuristic``: smaller is better (``src/help.c``)."""
    raw = tag.encode("utf-8")
    letters = sum(1 for b in raw if chr(b).isascii() and chr(b).isalnum())
    if 0 < offset < len(raw) and _isalnum(chr(raw[offset])) and _isalnum(chr(raw[offset - 1])):
        offset += 10_000
    elif offset > 2:
        offset *= 200
    if wrong_case:
        offset += 5_000
    if raw[:1] == b"+" and len(raw) > 1:
        offset += 100
    return 100 * letters + len(raw) + offset


def _help_priority(lang: str) -> int:
    # findtags_in_help_init with an empty 'helplang': English 2, every other language 3.
    return 2 if lang == "en" else 3


@dataclass
class Match:
    tag: Tag
    heuristic: int

    def key(self) -> tuple[str, bytes]:
        return f"{self.heuristic:06d}", f"{self.tag.name}@{self.tag.collection.lang}".encode("utf-8")


def split_lang(query: str) -> tuple[str, str | None]:
    """``:help`` takes a trailing ``@xx`` as the language wanted (``check_help_lang``)."""
    if len(query) >= 3 and query[-3] == "@" and _isalpha(query[-2]) and _isalpha(query[-1]):
        return query[:-3], query[-2:].lower()
    return query, None


def help_argument(text: str) -> str:
    """What ``:help`` takes of *text* (``ex_help``): up to a line break or a '|' followed by more
    text, without trailing blanks (a blank after a backslash stays)."""
    for index, char in enumerate(text):
        if char in "\n\r" or (char == "|" and text[index + 1:index + 2] not in ("", "|")):
            text = text[:index]
            break
    end = len(text)
    while end > 1 and text[end - 1] in " \t" and text[end - 2] != "\\":
        end -= 1
    return text[:end]


def find_help_tags(collections: list[Collection], query: str, problems: list[str]) -> tuple[list[Match], str]:
    """The tags ``:help {query}`` matches, best first (all of them, then Vim keeps 300)."""
    query, lang_wanted = split_lang(query)
    pattern = help_pattern(query)
    try:
        translated, choices = _translate(pattern)
        regex_ic = re.compile(translated, re.IGNORECASE)
        regex_case = re.compile(translated)
    except (re.error, RecursionError):
        return [], pattern  # Vim gives up when the pattern does not compile (tag.c, find_tags)
    raw_pattern = pattern.encode("utf-8")
    # prepare_pats: a pattern starting with '^' or '\<' has a literal head that every tag must start
    # with (compared ignoring case, over at most the tag's length): Vim skips other tags before the regex.
    head = b""
    if pattern.startswith("^") or pattern.startswith("\\<"):
        rest = raw_pattern[1:] if pattern.startswith("^") else raw_pattern[2:]
        length = next((k for k, b in enumerate(rest) if chr(b) in ".[~*\\$"), len(rest))
        head = rest[:length].lower()
    best: dict[tuple[str, str], Match] = {}
    deadline = None
    for collection in collections:
        if lang_wanted and collection.lang != lang_wanted:
            continue
        try:
            tags = load_tags(collection, problems)
        except LookupFailed as exc:
            problems.append(str(exc))
            continue
        for tag in tags:
            raw = tag.name.encode("utf-8")
            if head and raw[:min(len(raw), len(head))].lower() != head[:min(len(raw), len(head))]:
                continue
            if len(raw) == len(raw_pattern) and tag.name.lower() == pattern.lower():
                offset, wrong_case = 0, tag.name != pattern
            else:
                # A match is tried from every character, and each choice can end at every character.
                if math.comb(len(tag.name) + choices + 1, choices + 1) > MAX_TAG_STEPS:
                    raise LookupFailed("pattern too complex")
                now = time.monotonic()
                deadline = deadline or now + TAG_SECONDS
                if now > deadline:
                    raise LookupFailed(f"pattern too complex: not matched within {TAG_SECONDS:g} s")
                found = regex_ic.search(tag.name)
                if not found:
                    continue
                offset = len(tag.name[:found.start()].encode("utf-8"))
                wrong_case = regex_case.search(tag.name) is None
            key = (tag.name, collection.lang)
            if key in best:  # duplicates keep the first tags file, as Vim's match table does
                continue
            heuristic = help_heuristic(tag.name, offset, wrong_case) + _help_priority(collection.lang)
            best[key] = Match(tag, heuristic)
    matches = sorted(best.values(), key=Match.key)
    return matches, pattern


# --- Help text -----------------------------------------------------------------------------------------

def _fold(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    return "".join(c for c in decomposed if not unicodedata.combining(c))


class HelpFile:
    def __init__(self, collection: Collection, name: str):
        if not _safe_name(name):
            raise LookupFailed(f"{name!r}: not a help file name inside {collection.folder}")
        self.collection, self.name = collection, name
        self.lines = _lines(_read_text(collection.folder / name))

    def title(self) -> str:
        first = next((line for line in self.lines if line.strip()), "")
        defined = _tag_definitions(first)
        if defined and first.lstrip().startswith(f"*{defined[0]}*"):
            first = first.lstrip()[len(defined[0]) + 2:]
        return " ".join(first.split())[:160]

    def locate(self, tag: Tag) -> int:
        """The 0-based line the tag's command points at, as Vim's tag jump finds it."""
        number, text = _unescape_command(tag.command)
        if number is not None:
            if not 1 <= number <= len(self.lines):
                raise LookupFailed(f"tag {tag.name!r}: line {number} is past the end of {self.name}")
            return number - 1
        needle = text if text else f"*{tag.name}*"
        for index, line in enumerate(self.lines):
            if needle in line:
                return index
        raise LookupFailed(f"tag {tag.name!r}: its pattern is not in {self.name} (tags file out of date?)")

    def entry_end(self, start: int) -> int:
        """Where the entry starting at *start* ends: a section line, or a new tagged topic."""
        in_example = _starts_example(self.lines[start])
        seen_text = False
        for index in range(start + 1, len(self.lines)):
            line = self.lines[index]
            if in_example:
                if not _ends_example(line):
                    continue
                in_example = False
            if _SECTION.match(line):
                return index
            if seen_text and _tag_definitions(line) and not self.lines[index - 1].strip():
                return index
            if line.strip():
                seen_text = True
            if _starts_example(line):
                in_example = True
        return len(self.lines)

    def section(self, start: int) -> str | None:
        for index in range(start, -1, -1):
            if _SECTION.match(self.lines[index]):
                heading = next((line for line in self.lines[index + 1:start + 1] if line.strip()), "")
                return " ".join(heading.split()) or None
        return None

    def entry_tag(self, line: int) -> str | None:
        """The tag of the entry *line* belongs to: the nearest tag defined at or above it."""
        for index in range(line, -1, -1):
            defined = _tag_definitions(self.lines[index])
            if defined:
                return defined[0]
            if _SECTION.match(self.lines[index]):
                return None
        return None


class Library:
    """Everything one call needs: collections, their tags, and help files read once per call."""

    def __init__(self, collections: list[Collection], problems: list[str]):
        self.collections, self.problems = collections, problems
        self._files: dict[tuple[str, str, str], HelpFile] = {}
        self._tags: dict[tuple[str, str], list[Tag]] = {}

    def tags(self, collection: Collection) -> list[Tag]:
        key = (collection.source, collection.lang)
        if key not in self._tags:
            self._tags[key] = load_tags(collection, self.problems)
        return self._tags[key]

    def file(self, collection: Collection, name: str) -> HelpFile:
        key = (collection.source, collection.lang, name)
        if key not in self._files:
            self._files[key] = HelpFile(collection, name)
        return self._files[key]

    def collection(self, source: str | None, lang: str | None) -> list[Collection]:
        chosen = [c for c in self.collections
                  if (source is None or c.source == source or os.path.realpath(c.source) == os.path.realpath(source))
                  and (lang is None or c.lang == lang)]
        if not chosen:
            what = " ".join(x for x in (source and f"source {source}", lang and f"language {lang}") if x)
            raise LookupFailed(f"no configured help for {what} (see vim_help_list)")
        return chosen


def list_help(library: Library) -> dict[str, Any]:
    sources = []
    for collection in library.collections:
        try:
            tags = library.tags(collection)
        except LookupFailed as exc:
            library.problems.append(str(exc))
            continue
        files = []
        for name in sorted({t.file for t in tags if _safe_name(t.file)} | set(_help_files(collection))):
            try:
                files.append({"file": name, "title": library.file(collection, name).title()})
            except LookupFailed as exc:
                library.problems.append(str(exc))
        sources.append({
            "source": collection.source,
            "lang": collection.lang,
            "tags": len(tags),
            "tags_file": collection.tags_file.name if collection.tags_file else None,
            "files": files,
        })
    payload: dict[str, Any] = {"sources": sources}
    if library.problems:
        payload["problems"] = library.problems
    return payload


def _tag_payload(tag: Tag) -> dict[str, Any]:
    return {"tag": tag.name, "file": tag.file, "source": tag.collection.source, "lang": tag.collection.lang}


def search_tags(library: Library, query: str, source: str | None, lang: str | None, limit: int) -> dict[str, Any]:
    collections = library.collection(source, lang)
    matches, pattern = find_help_tags(collections, query, library.problems)
    kept = matches[:TAG_MANY]
    payload: dict[str, Any] = {
        "query": query,
        "pattern": pattern,
        "total": len(kept),
        "results": [_tag_payload(m.tag) for m in kept[:limit]],
    }
    if len(matches) > TAG_MANY:
        payload["more_than"] = TAG_MANY
    if not matches:
        payload["note"] = "no help for this tag; try scope 'text' to search the help text"
    if library.problems:
        payload["problems"] = library.problems
    return payload


def search_text(library: Library, query: str, source: str | None, lang: str | None, limit: int,
                seconds: float = SEARCH_SECONDS) -> dict[str, Any]:
    words = _fold(query).split()
    collections = library.collection(source, lang)
    results: list[dict[str, Any]] = []
    total = 0
    deadline = time.monotonic() + seconds
    stopped = False
    for collection in collections:
        try:
            names = sorted({t.file for t in library.tags(collection) if _safe_name(t.file)}
                           | set(_help_files(collection)))
        except LookupFailed as exc:
            library.problems.append(str(exc))
            continue
        for name in names:
            if time.monotonic() > deadline:
                stopped = True
                break
            try:
                help_file = library.file(collection, name)
            except LookupFailed as exc:
                library.problems.append(str(exc))
                continue
            for index, line in enumerate(help_file.lines):
                folded = _fold(line)
                if all(word in folded for word in words):
                    total += 1
                    if len(results) < limit:
                        results.append({
                            "file": name, "line": index + 1, "text": " ".join(line.split())[:240],
                            "entry_tag": help_file.entry_tag(index),
                            "source": collection.source, "lang": collection.lang,
                        })
        if stopped:
            break
    payload: dict[str, Any] = {"query": query, "total": total, "results": results}
    if stopped:
        payload["stopped_early"] = f"stopped after {int(seconds)} s; pass source or lang to search less"
    if library.problems:
        payload["problems"] = library.problems
    return payload


def _outside_examples(lines: list[str]) -> str:
    """The lines that are not in an example block: Vim's help syntax does not make links there."""
    kept, in_example = [], False
    for line in lines:
        if in_example:
            if not _ends_example(line):
                continue
            in_example = False
        kept.append(line)
        if _starts_example(line):
            in_example = True
    return "\n".join(kept)


def _links(library: Library, text: str, lang: str) -> list[dict[str, Any]]:
    known: set[str] = set()
    for collection in library.collections:
        if collection.lang == lang:
            try:
                known.update(t.name for t in library.tags(collection))
            except LookupFailed:
                continue
    links, seen = [], set()
    for found in _LINK.finditer(text):
        name = found.group(1)
        if name in seen:
            continue
        seen.add(name)
        links.append({"tag": name, "found": name in known})
        if len(links) >= MAX_LINKS:
            break
    return links


def read(library: Library, tag_query: str | None, file: str | None, line: int | None, source: str | None,
         lang: str | None, limit_chars: int) -> dict[str, Any]:
    collections = library.collection(source, lang)
    matched: Tag | None = None
    if tag_query is not None:
        for collection in collections:
            exact = next((t for t in library.tags(collection) if t.name == tag_query), None)
            if exact:
                matched = exact
                break
        if matched is None:
            matches, _ = find_help_tags(collections, help_argument(tag_query), library.problems)
            if not matches:
                raise LookupFailed(f"no help for {tag_query!r} (vim_help_search with scope 'text' searches the text)")
            matched = matches[0].tag
        help_file = library.file(matched.collection, matched.file)
        start = help_file.locate(matched)
    else:
        if not _safe_name(file or ""):
            raise LookupFailed(f"{file!r}: not a help file name (use a file from vim_help_list)")
        if len(collections) > 1 and source is None:
            owners = [c for c in collections if c.lang == _help_lang(file or "") and (c.folder / (file or "")).is_file()]
            if len(owners) > 1:
                raise LookupFailed(f"{file} is in more than one help folder; pass source (see vim_help_list)")
            collections = owners or collections
        collection = collections[0]
        help_file = library.file(collection, file or "")
        start = (line or 1) - 1
        if not 0 <= start < len(help_file.lines):
            raise LookupFailed(f"{file} has {len(help_file.lines)} lines; line {line} is past its end")
    end = help_file.entry_end(start)
    taken, size = [], 0
    for index in range(start, end):
        text_line = help_file.lines[index]
        if taken and size + len(text_line) + 1 > limit_chars:
            break
        taken.append(text_line[:limit_chars] if not taken else text_line)
        size += len(taken[-1]) + 1
    stop = start + len(taken)
    text = "\n".join(taken).rstrip("\n")
    payload: dict[str, Any] = {
        "source": help_file.collection.source,
        "lang": help_file.collection.lang,
        "file": help_file.name,
        "line": start + 1,
        "end_line": stop,
    }
    if matched is not None:
        payload["tag"] = matched.name
    section = help_file.section(start)
    if section:
        payload["section"] = section
    payload["text"] = text
    payload["links"] = _links(library, _outside_examples(taken), help_file.collection.lang)
    if stop < len(help_file.lines):
        payload["next_line"] = stop + 1
    if stop < end:
        payload["entry_continues"] = True
    if library.problems:
        payload["problems"] = library.problems
    return payload
