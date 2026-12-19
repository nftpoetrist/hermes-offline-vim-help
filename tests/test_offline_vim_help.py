"""End-to-end tests against Vim help folders written the way Vim's own help is.

The ranking expectations below are what Vim 9.1 itself returns for the same help (``RANKING_HELP``):
``getcompletion(query, 'help')`` with that folder as the only help, ``VIMRUNTIME`` pointed at an
empty folder and an empty 'helplang'. Set ``OFFLINE_VIM_HELP_REAL`` to help folders (separated by
the OS path separator) to also check real help, and ``OFFLINE_VIM_HELP_VIM`` to a ``vim`` binary to
compare every ranking with Vim's own on that help.
"""
import hashlib
import importlib
import json
import os
import random
import shutil
import socket
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

RANKING_HELP = (
    "*demo.txt*\tDemo help for tests\n"
    "\n"
    "Numbers\t\t\t\t\t*:nu* *:number* *'nu'* *'number'*\n"
    "x\n"
    "\t\t\t*nu-x* *abcnu* *+nu* *NU* *nuxyz* *+* *star* *gstar* *CTRL-W* *i_CTRL-R* *c_CTRL-R* "
    "*expand()* *bar* *quote* *buf-a* *:buf* *bufadd()* *'tw'*\n"
    "end\n"
)

# getcompletion(query, 'help') in Vim 9.1 for RANKING_HELP.
VIM_RANKINGS = {
    "nu": [":nu", "'nu'", "+nu", "nu-x", "nuxyz", ":number", "'number'", "NU", "abcnu"],
    "number": [":number", "'number'"],
    "'nu'": ["'nu'"],
    "*": ["star", "gstar"],
    "g*": ["gstar"],
    "^W": ["CTRL-W"],
    "i_^R": ["i_CTRL-R"],
    "c_CTRL-R": ["c_CTRL-R"],
    "expand()": ["expand()"],
    "|": ["bar"],
    '"': ["quote"],
    "buf": [":buf", "buf-a", "bufadd()"],
    "\\<buf": ["buf-a", "bufadd()"],
    "'tw'.": ["'tw'"],
    "N": ["NU", ":nu", "'nu'", "+nu", "nu-x", "nuxyz", ":number", "'number'", "abcnu", "expand()"],
    "+": ["+", "+nu"],
    "x": ["nu-x", "nuxyz", "expand()", "demo.txt"],
    "Nu": ["NU", ":nu", "'nu'", "+nu", "nu-x", "nuxyz", ":number", "'number'", "abcnu"],
}

# The tags file Vim 9.1's :helptags writes for RANKING_HELP.
VIM_TAGS_FILE = "".join(f"{t}\tdemo.txt\t/*{t}*\n" for t in [
    "'nu'", "'number'", "'tw'", "+", "+nu", ":buf", ":nu", ":number", "CTRL-W", "NU", "abcnu", "bar",
    "buf-a", "bufadd()", "c_CTRL-R", "demo.txt", "expand()", "gstar", "i_CTRL-R", "nu-x", "nuxyz",
    "quote", "star"])

OPTIONS_HELP = """*options.txt*\tFor Vim version 9.1.  Last change: 2025 Sep 10

\t\t  VIM REFERENCE MANUAL\tby Bram Moolenaar

==============================================================================
1. Setting options\t\t\t\t\t*set-option*

Setting options is done with |:set|.  See |'number'| for one.

==============================================================================
3. Options summary\t\t\t\t*option-summary*

\t\t\t\t*'number'* *'nu'* *'nonumber'* *'nonu'*
'number' 'nu'\t\tboolean\t(default off)
\t\t\tlocal to window
\tPrint the line number in front of each line.  See |hl-LineNr| and
\t|no-such-tag|.  Example: >
\t\t:set number |not-a-link|  *not-a-tag*
<
\tAfter the example.
\t\t\t\t\t\t*number_relativenumber*
\tThe 'relativenumber' option changes the displayed number.

\t\t\t\t*'numberwidth'* *'nuw'*
'numberwidth' 'nuw'\tnumber\t(default 4)
\tMinimal number of columns to use for the line number.  Example: >vim
\t\t:set nuw=6
\t\t\t*hidden-in-example*
<
\tSee |'number'|.
------------------------------------------------------------------------------
\t\t\t\t*hl-LineNr*
LineNr\t\tLine number for ":number" and ":#" commands.
"""

JAPANESE_HELP = """*options.jax*\tFor Vim バージョン 9.1.

\t\t\t\t*'number'* *'nu'*
'number' 'nu'\t\t切替\t(既定ではオフ)
\t毎行の前に行番号を表示する。
"""


@pytest.fixture(scope="module")
def plugin():
    sys.path.insert(0, str(ROOT.parent))
    try:
        return importlib.import_module(ROOT.name)
    finally:
        sys.path.remove(str(ROOT.parent))


@pytest.fixture
def library(plugin):
    return sys.modules[f"{ROOT.name}.library"]


def _write(path: Path, text: str, encoding="utf-8"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode(encoding))


@pytest.fixture
def help_root(tmp_path):
    return build_help(tmp_path / "vim")


def build_help(root: Path) -> Path:
    """A Vim-like tree: runtime doc with a tags file, a Japanese translation, plugin packs without tags."""
    runtime = root / "runtime" / "doc"
    _write(runtime / "options.txt", OPTIONS_HELP)
    _write(runtime / "demo.txt", RANKING_HELP)
    tags = [
        ("'nonu'", "options.txt"), ("'nonumber'", "options.txt"), ("'nu'", "options.txt"),
        ("'number'", "options.txt"), ("'numberwidth'", "options.txt"), ("'nuw'", "options.txt"),
        ("hl-LineNr", "options.txt"), ("number_relativenumber", "options.txt"),
        ("option-summary", "options.txt"), ("options.txt", "options.txt"), ("set-option", "options.txt"),
    ]
    lines = ["!_TAG_FILE_ENCODING\tutf-8\t//"] + [f"{t}\t{f}\t/*{t}*" for t, f in tags]
    lines += [line for line in VIM_TAGS_FILE.splitlines() if not line.startswith(("'nu'", "'number'"))]
    _write(runtime / "tags", "\n".join(sorted(lines)) + "\n")
    _write(runtime / "options.jax", JAPANESE_HELP)
    _write(runtime / "tags-ja", "'nu'\toptions.jax\t/*'nu'*\n'number'\toptions.jax\t/*'number'*\n")
    plugin_doc = root / "pack" / "tools" / "start" / "surround" / "doc"
    _write(plugin_doc / "surround.txt",
           "*surround.txt*  Plugin for deleting, changing, and adding \"surroundings\"\n\n"
           "INTRODUCTION                                    *surround*\n\n"
           "Deleting surroundings is done with |ds|, changing with |cs|.\n\n"
           "                                                *ds* *ds-example*\n"
           "ds\tDelete a surrounding.  Café au lait.  Example: >\n"
           "\t  ds\" *in-example* removes \"\"\n"
           "<\n"
           "\n"
           "                                                *cs*\n"
           "cs\tChange a surrounding, see |'nu'|.\n"
           "Not a tag: x*y* and *a b* and ** and *c*d.\n")
    _write(plugin_doc / "sub" / "more.txt", "*more.txt*\tA help file in a subfolder\n\n\t\t*more-tag*\nMore.\n")
    _write(root / "pack" / "tools" / "start" / "surround" / "README.txt", "not help")
    _write(root / ".hidden" / "doc" / "hidden.txt", "*hidden.txt*\n\t*hidden-tag*\n")
    return root


class _Ctx:
    """The slice of Hermes's PluginContext this plugin uses."""

    def __init__(self, settings):
        self.settings, self.tools = settings, {}

    def get_config(self, key, default=None):
        return self.settings.get(key, default)

    def register_tool(self, **kw):
        self.tools[kw["name"]] = kw


def _tools(plugin, settings):
    ctx = _Ctx(settings)
    plugin.register(ctx)
    return ctx.tools


def _run(tool, args):
    return json.loads(tool["handler"](args))


@pytest.fixture
def tools(plugin, help_root):
    return _tools(plugin, {"paths": [str(help_root)]})


def _search(tools, **args):
    return _run(tools["vim_help_search"], args)


def _read(tools, **args):
    return _run(tools["vim_help_read"], args)


def test_registers_exactly_the_declared_tools(plugin):
    manifest = (ROOT / "plugin.yaml").read_text()
    registered = _tools(plugin, {})
    declared = [line.strip()[2:] for line in manifest.split("provides_tools:")[1].split("config_schema:")[0].splitlines()
                if line.strip().startswith("- ")]
    assert sorted(registered) == sorted(declared) == ["vim_help_list", "vim_help_read", "vim_help_search"]
    for name, tool in registered.items():
        assert tool["schema"]["name"] == name and tool["toolset"] == "offline_vim_help"


def test_tools_are_offered_only_while_paths_are_configured(plugin, help_root):
    assert not _tools(plugin, {})["vim_help_read"]["check_fn"]()
    assert _tools(plugin, {"paths": [str(help_root)]})["vim_help_read"]["check_fn"]()
    assert "no Vim help paths" in _run(_tools(plugin, {})["vim_help_list"], {})["error"]


def test_list_finds_runtime_translation_and_plugin_packs(tools, help_root):
    listed = _run(tools["vim_help_list"], {})
    assert "problems" not in listed
    by = {(Path(s["source"]).relative_to(help_root).as_posix(), s["lang"]): s for s in listed["sources"]}
    assert set(by) == {("runtime/doc", "en"), ("runtime/doc", "ja"), ("pack/tools/start/surround/doc", "en")}
    runtime = by[("runtime/doc", "en")]
    assert runtime["tags_file"] == "tags" and runtime["tags"] == 32
    assert {f["file"]: f["title"] for f in runtime["files"]}["options.txt"] == "For Vim version 9.1. Last change: 2025 Sep 10"
    surround = by[("pack/tools/start/surround/doc", "en")]
    assert surround["tags_file"] is None  # made like :helptags
    assert [f["file"] for f in surround["files"]] == ["sub/more.txt", "surround.txt"]
    assert by[("runtime/doc", "ja")]["tags_file"] == "tags-ja"


def test_tags_are_made_like_helptags(library, help_root, tmp_path):
    folder = tmp_path / "plain" / "doc"
    _write(folder / "demo.txt", RANKING_HELP)
    (collection,) = library.discover([folder])[0]
    made = "".join(f"{t.name}\t{t.file}\t{t.command}\n" for t in library.load_tags(collection))
    assert made == VIM_TAGS_FILE  # byte for byte what :helptags writes
    surround = next(c for c in library.discover([help_root])[0] if c.folder.parent.name == "surround")
    names = {t.name: t.file for t in library.load_tags(surround)}
    # white space before, white space or end after, no blank or bar inside, examples skipped
    assert names == {"surround.txt": "surround.txt", "surround": "surround.txt", "ds": "surround.txt",
                     "ds-example": "surround.txt", "cs": "surround.txt", "more.txt": "sub/more.txt",
                     "more-tag": "sub/more.txt"}


def test_examples_with_a_language_are_skipped_too(library, tmp_path):
    # Vim 9.1.1754 and later: a ">vim" (or any lowercase language) line opens an example as well.
    _write(tmp_path / "doc" / "x.txt", "*x.txt*\nUse it: >vim\n\t*inside*\nback\t*outside*\n")
    (collection,) = library.discover([tmp_path / "doc"])[0]
    assert [t.name for t in library.load_tags(collection)] == ["outside", "x.txt"]


@pytest.mark.parametrize("query, expected", sorted(VIM_RANKINGS.items()))
def test_tag_search_ranks_like_vim(plugin, tmp_path, query, expected):
    _write(tmp_path / "doc" / "demo.txt", RANKING_HELP)
    tools = _tools(plugin, {"paths": [str(tmp_path / "doc")]})
    found = _search(tools, query=query, limit=50)
    assert [r["tag"] for r in found["results"]] == expected
    assert found["total"] == len(expected)


@pytest.mark.parametrize("query, pattern", [
    ("*", "star"), ("g*", "gstar"), ("^W", "CTRL-W"), ("i_^R", "i_CTRL-R"), ("c_^R^W", "c_CTRL-R_CTRL-W"),
    ("CTRL-\\_CTRL-N", "CTRL-\\\\_CTRL-N"), ("|", "bar"), ('"x', "quotex"), ("'tw'.", "'tw'"),
    ("abs({expr})", "abs("), ("`:help`", ":help"), ("`:help`,", ":help"), ("[count]", "\\[count]"),
    ("\\s", "/\\\\s"), ("\\_$", "/\\\\_\\$"), ("expr-==?", "expr-==?"), ("expr-x?", "expr-x."),
    ("buf*", "buf.*"), ("x?y", "x.y"), ("$VIM", "\\$VIM"), ("[:alpha:]", "\\[:alpha:]"),
    ("\x17", "CTRL-W"), ("('nu'", "'nu'"),
])
def test_queries_are_translated_like_help_c(library, query, pattern):
    assert library.help_pattern(query) == pattern


def test_regex_queries_follow_vim_patterns(tools):
    # getcompletion() answers of Vim 9.1 on this help (the runtime folder only)
    tags = lambda q: [(r["tag"], r["lang"]) for r in _search(tools, query=q, limit=50)["results"]]
    assert tags("'nu\\(mberw\\)\\=w") == [("'nuw'", "en")]
    assert tags("hl-\\u\\l") == [("hl-LineNr", "en")]
    assert tags("hl-\\u\\u") == []  # \\u ignores 'ignorecase' (pattern.txt)
    assert tags("'nu") == [("'nu'", "en"), ("'nu'", "ja"), ("'nuw'", "en"), ("'number'", "en"), ("'number'", "ja"),
                           ("'numberwidth'", "en")]
    assert _search(tools, query="\\(nu")["total"] == 0  # does not compile: Vim finds nothing either


@pytest.mark.parametrize("repeat", ["*", r"\+", r"\=", r"\?", r"\{1,2}", r"\{-}"])
def test_refuses_repeating_a_group_that_contains_a_repeat(library, repeat):
    for group in (r"\(.\+\)", r"\%(\(a*\)\)", r"\(a*\|b\)"):
        with pytest.raises(library.LookupFailed, match="pattern too complex"):
            library.vim_regex(group + repeat)


def test_repeat_guard_preserves_independent_atoms_and_literals(library):
    assert library.vim_regex(r"\(a\+\)b*") == "(a+)b*"
    assert library.vim_regex(r"\(a\+\)\(b\)*") == "(a+)(b)*"
    assert library.vim_regex(r"\([*]\)\+") == "([*])+"


def test_nested_repeat_is_reported_by_both_tag_tools(plugin, tmp_path):
    doc = tmp_path / "doc"
    _write(doc / "demo.txt", "*" + "a" * 40 + "*\n")
    tools = _tools(plugin, {"paths": [str(doc)]})
    query = r"\(?\+\)\+"
    assert _search(tools, query=query)["error"] == "pattern too complex"
    assert _read(tools, tag=query)["error"] == "pattern too complex"


@pytest.mark.parametrize("choice", [
    "a*", r"a\+", r"a\{2,}", r"a\{-}",  # unbounded
    r"a\=", r"a\?", r"a\{0,9}", r"a\{,9}", r"a\{-1,3}",  # optional and bounded
    r"\(a\|b\)", r"\%(a\|b\)",
])
def test_every_variable_repeat_and_grouped_alternative_uses_the_budget(library, choice):
    assert library.vim_regex(choice * 6)
    with pytest.raises(library.LookupFailed, match="pattern too complex"):
        library.vim_regex(choice * 7)


def test_the_budget_is_shared_and_leaves_fixed_patterns_alone(library):
    mixed = r"a*b\+c\=d\{0,9}\(e\|f\|g\)"  # 4 repeats and 2 alternatives
    assert library.vim_regex(mixed)
    with pytest.raises(library.LookupFailed, match="pattern too complex"):
        library.vim_regex(mixed + r"h\=")
    assert library.vim_regex(r"a\{3}" * 20) == "a{3}" * 20
    assert library.vim_regex(r"\|".join("abcdefghij")) == "a|b|c|d|e|f|g|h|i|j"  # not in a group


@pytest.mark.parametrize("repeat", ["*", r"\+", r"\=", r"\?", r"\{1,2}", r"\{-}", r"\{30}"])
def test_refuses_repeating_a_group_that_contains_an_alternation(library, repeat):
    for group in (r"\(a\|a\)", r"\%(a\|ab\)", r"\(\(a\|b\)c\)"):
        with pytest.raises(library.LookupFailed, match="pattern too complex"):
            library.vim_regex(group + repeat)
    assert library.vim_regex(r"\(a\|b\)\(c\)" + repeat).startswith("(a|b)(c)")


@pytest.mark.parametrize("query", [r"?\=" * 25 + "#", r"?\{0,9}" * 25 + "#"])
def test_bounded_repeats_are_refused_by_both_tag_tools(plugin, tmp_path, query):
    doc = tmp_path / "doc"
    _write(doc / "demo.txt", "*" + "a" * 40 + "*\n")
    tools = _tools(plugin, {"paths": [str(doc)]})
    assert _search(tools, query=query)["error"] == "pattern too complex"
    assert _read(tools, tag=query)["error"] == "pattern too complex"


def test_repeated_alternation_is_refused_by_the_search_tool(plugin, tmp_path):
    doc = tmp_path / "doc"
    _write(doc / "demo.txt", "*/\\%" + "a" * 40 + "*\n")
    tools = _tools(plugin, {"paths": [str(doc)]})
    # After a leading "\\%", :help passes the rest of the pattern on as it is.
    assert _search(tools, query=r"\%a\(a\|b\)")["total"] == 1
    assert _search(tools, query=r"\%\(a\|a\)*#")["error"] == "pattern too complex"


def test_an_allowed_pattern_is_refused_on_a_tag_too_long_for_it(plugin, tmp_path):
    doc = tmp_path / "doc"
    _write(doc / "demo.txt", "*" + "a" * 200 + "*\n")
    tools = _tools(plugin, {"paths": [str(doc)]})
    for query in ("*" * 6 + "#", r"?\=" * 6 + "#"):
        assert _search(tools, query=query)["error"] == "pattern too complex"
        assert _read(tools, tag=query)["error"] == "pattern too complex"
    assert _search(tools, query="a*a")["total"] == 1


def test_matching_the_tags_stops_after_its_time_budget(plugin, library, tools, monkeypatch):
    monkeypatch.setattr(library, "TAG_SECONDS", -1.0)
    monkeypatch.setattr(library.time, "monotonic", iter(range(1, 10_000)).__next__)
    assert "not matched within" in _search(tools, query="nu")["error"]
    assert "not matched within" in _read(tools, tag="nu*")["error"]


def test_wildcard_budget_is_reported_by_both_tag_tools(tools):
    query = "*" * 7
    assert _search(tools, query=query)["error"] == "pattern too complex"
    assert _read(tools, tag=query)["error"] == "pattern too complex"


def test_a_query_ending_in_a_language_looks_in_that_language(tools):
    english = _search(tools, query="'nu'")["results"]
    assert [(r["tag"], r["lang"]) for r in english] == [("'nu'", "en"), ("'nu'", "ja")]
    assert [(r["tag"], r["lang"]) for r in _search(tools, query="'nu'@ja")["results"]] == [("'nu'", "ja")]
    assert [(r["tag"], r["lang"]) for r in _search(tools, query="'nu'", lang="ja")["results"]] == [("'nu'", "ja")]


def test_the_first_help_folder_wins_a_tag_two_folders_define(plugin, help_root, tmp_path):
    other = tmp_path / "other" / "doc"
    _write(other / "dup.txt", "*dup.txt*\n\t\t*'nu'*\nanother 'nu'\n")
    for paths, folder in (([help_root, other], "runtime"), ([other, help_root], "other")):
        tools = _tools(plugin, {"paths": [str(p) for p in paths]})
        hits = [r for r in _search(tools, query="'nu'")["results"] if r["lang"] == "en"]
        assert len(hits) == 1 and folder in hits[0]["source"]


def test_read_an_option_entry_with_section_and_links(tools):
    page = _read(tools, tag="'nu'")
    assert page["file"] == "options.txt" and page["tag"] == "'nu'" and page["lang"] == "en"
    assert page["section"] == "3. Options summary *option-summary*"
    lines = page["text"].splitlines()
    assert lines[0].strip() == "*'number'* *'nu'* *'nonumber'* *'nonu'*"
    assert lines[-1].strip() == "The 'relativenumber' option changes the displayed number."  # stops at the next topic
    assert page["links"] == [{"tag": "hl-LineNr", "found": True}, {"tag": "no-such-tag", "found": False}]
    assert page["line"] == 13 and page["next_line"] == page["end_line"] + 1


def test_read_stops_at_section_lines_and_pages_on(tools):
    page = _read(tools, tag="'nuw'")
    assert page["text"].splitlines()[-1].strip() == "See |'number'|."
    assert page["links"] == [{"tag": "'number'", "found": True}]
    after = _read(tools, file="options.txt", line=page["next_line"], source=page["source"])
    assert after["line"] == page["end_line"] + 1 and after["text"].startswith("-----")  # the section line it stopped at
    assert "*hl-LineNr*" in after["text"] and "LineNr\t\tLine number" in after["text"]


def test_read_takes_the_best_match_like_help(tools):
    # where Vim 9.1's :help lands for the same help
    assert (lambda p: (p["tag"], p["file"], p["line"]))(_read(tools, tag="hl-linenr")) == ("hl-LineNr", "options.txt", 32)
    assert (lambda p: (p["tag"], p["file"], p["line"]))(_read(tools, tag="'nuw")) == ("'nuw'", "options.txt", 24)
    assert (lambda p: (p["file"], p["line"]))(_read(tools, tag="'nu'@ja")) == ("options.jax", 3)
    assert (lambda p: (p["file"], p["line"]))(_read(tools, tag="number@ja")) == ("options.jax", 3)
    assert _read(tools, tag="'nu'@en")["file"] == "options.txt"
    assert _read(tools, tag="'nuw  ")["tag"] == "'nuw'"  # trailing blanks dropped, as ex_help does
    assert _read(tools, tag="ds")["file"] == "surround.txt"
    assert _read(tools, tag="'nu'", lang="ja")["text"].splitlines()[2].strip() == "毎行の前に行番号を表示する。"
    assert "no help for" in _read(tools, tag="zzzz-nothing")["error"]


def test_long_entries_come_in_parts(plugin, tmp_path):
    body = "\n".join(f"\tline {i} " + "x" * 60 for i in range(100))
    _write(tmp_path / "doc" / "long.txt", f"*long.txt*\n\n\t\t*long-entry*\n{body}\n")
    tools = _tools(plugin, {"paths": [str(tmp_path / "doc")], "max_chars": 1000})
    first = _read(tools, tag="long-entry")
    assert len(first["text"]) <= 1000 and first["entry_continues"]
    text, page = first["text"], first
    while page.get("entry_continues"):
        page = _read(tools, file="long.txt", line=page["next_line"])
        text += "\n" + page["text"]
    assert text.splitlines()[1:] == body.splitlines()


def test_text_search_folds_case_and_accents_and_names_the_entry(tools):
    found = _search(tools, query="CAFE", scope="text")
    assert found["total"] == 1
    (hit,) = found["results"]
    assert hit["file"] == "surround.txt" and hit["entry_tag"] == "ds" and hit["line"] == 8
    numbers = _search(tools, query="line number", scope="text", limit=2)
    assert numbers["total"] == 3 and len(numbers["results"]) == 2
    assert _search(tools, query="行番号", scope="text", lang="ja")["total"] == 1


def test_text_search_stops_after_its_time_budget(library, help_root):
    collections, problems = library.discover([help_root])
    found = library.search_text(library.Library(collections, problems), "number", None, None, 10, seconds=-1)
    assert "stopped_early" in found


def test_tags_files_cannot_lead_outside_their_folder(plugin, tmp_path):
    folder = tmp_path / "doc"
    _write(tmp_path / "secret.txt", "*secret*\nSECRET")
    _write(folder / "ok.txt", "*ok.txt*\n")
    _write(folder / "tags", "".join(f"{n}\t{f}\t/*{n}*\n" for n, f in [
        ("up", "../secret.txt"), ("abs", str(tmp_path / "secret.txt")), ("dot", ".hidden.txt"), ("ok.txt", "ok.txt")]))
    tools = _tools(plugin, {"paths": [str(folder)]})
    for tag in ("up", "abs", "dot"):
        assert "not a help file name" in _read(tools, tag=tag)["error"]
    assert "not a help file name" in _read(tools, file="../secret.txt")["error"]
    assert _read(tools, tag="ok.txt")["file"] == "ok.txt"


@pytest.mark.parametrize("tool, args, message", [
    ("vim_help_search", {}, "query is required"),
    ("vim_help_search", {"query": "x", "scope": "all"}, "scope must be"),
    ("vim_help_search", {"query": "x", "limit": 0}, "limit must be"),
    ("vim_help_search", {"query": "x", "lang": "eng"}, "two-letter"),
    ("vim_help_search", {"query": "x" * 201}, "at most 200"),
    ("vim_help_search", {"query": "x", "source": "/nowhere"}, "no configured help"),
    ("vim_help_read", {}, "either tag, or file"),
    ("vim_help_read", {"tag": "x", "file": "y.txt"}, "either tag, or file"),
    ("vim_help_read", {"tag": "x", "line": 3}, "line goes with file"),
    ("vim_help_read", {"file": "options.txt", "line": 0}, "line must be"),
    ("vim_help_read", {"file": "options.txt", "line": 999}, "past its end"),
    ("vim_help_read", {"file": "missing.txt"}, "No such file"),
])
def test_bad_arguments_are_reported_not_raised(tools, tool, args, message):
    assert message in _run(tools[tool], args)["error"]


@pytest.mark.parametrize("settings, message", [
    ({"paths": [1]}, "settings.paths must be"),
    ({"paths": ["/x"], "max_chars": 10}, "settings.max_chars must be"),
])
def test_invalid_settings_are_reported(plugin, settings, message):
    assert message in _run(_tools(plugin, settings)["vim_help_list"], {})["error"]


def test_missing_paths_and_folders_without_help_are_reported(plugin, help_root, tmp_path):
    (tmp_path / "empty").mkdir()
    listed = _run(_tools(plugin, {"paths": [str(help_root), str(tmp_path / "nope"), str(tmp_path / "empty")]})["vim_help_list"], {})
    assert len(listed["sources"]) == 3
    assert any("nope: not found" in p for p in listed["problems"])
    assert any("empty: no Vim help found" in p for p in listed["problems"])


def test_a_symlink_loop_does_not_hang_discovery(library, help_root):
    (help_root / "pack" / "loop").symlink_to(help_root, target_is_directory=True)
    collections, _ = library.discover([help_root])
    assert len(collections) == 3


def test_a_help_file_over_the_size_limit_is_refused(plugin, help_root, monkeypatch):
    lib = sys.modules[f"{ROOT.name}.library"]
    monkeypatch.setattr(lib, "MAX_FILE_BYTES", 100)
    tools = _tools(plugin, {"paths": [str(help_root)]})
    assert "larger than" in _read(tools, tag="'nu'")["error"]


def _snapshot(folder: Path):
    return {p: (hashlib.sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns)
            for p in sorted(folder.rglob("*")) if p.is_file() and not p.is_symlink()}


def test_nothing_is_written(tools, help_root):
    before = _snapshot(help_root)
    _run(tools["vim_help_list"], {})
    _search(tools, query="nu")
    _search(tools, query="number", scope="text")
    _read(tools, tag="ds")
    assert _snapshot(help_root) == before  # no tags file is written for the plugin without one


def test_nothing_goes_over_the_network(tools, monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("network access attempted")

    monkeypatch.setattr(socket, "socket", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    assert _run(tools["vim_help_list"], {})["sources"]
    assert _search(tools, query="nu")["results"]
    assert _search(tools, query="number", scope="text")["results"]
    assert _read(tools, tag="'nu'")["text"]


def _real_paths():
    return [p for p in os.environ.get("OFFLINE_VIM_HELP_REAL", "").split(os.pathsep) if p]


def test_real_world_help(plugin, library):
    paths = _real_paths()
    if not paths:
        pytest.skip("set OFFLINE_VIM_HELP_REAL to Vim help folders to run against real help")
    collections, problems = library.discover([Path(p) for p in paths])
    assert collections and not problems, problems
    help_library = library.Library(collections, problems)
    for collection in collections:
        for tag in help_library.tags(collection):
            help_file = help_library.file(collection, tag.file)
            start = help_file.locate(tag)
            assert help_file.entry_end(start) > start
    tools = _tools(plugin, {"paths": paths})
    assert "problems" not in _run(tools["vim_help_list"], {})
    for collection in collections:
        sample = help_library.tags(collection)[:: max(len(help_library.tags(collection)) // 40, 1)]
        for tag in sample:
            page = _read(tools, tag=tag.name, source=collection.source, lang=collection.lang)
            assert "error" not in page, (tag, page)


def _copy_contents(source: Path, target: Path):
    """Copy a folder's files without their metadata (system folders carry flags a copy may not set)."""
    for path in source.rglob("*"):
        if path.is_file():
            (target / path.relative_to(source)).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, target / path.relative_to(source))


def test_rankings_match_vim(library, tmp_path):
    vim, paths = os.environ.get("OFFLINE_VIM_HELP_VIM"), _real_paths()
    if not vim or not paths:
        pytest.skip("set OFFLINE_VIM_HELP_VIM to a vim binary and OFFLINE_VIM_HELP_REAL to help folders")
    collections, problems = library.discover([Path(p) for p in paths])
    help_library = library.Library(collections, problems)
    names = sorted({t.name for c in collections for t in help_library.tags(c)})
    random.seed(1)
    queries = names + [n[a:a + 3] for n in random.sample(names, min(500, len(names))) for a in (0, 1)]
    queries = [q for q in queries if q and "\n" not in q]
    # Vim needs tags files: copy each folder and let :helptags write them there.
    rtp = []
    for number, collection in enumerate(c for c in collections if c.lang == "en"):
        target = tmp_path / f"rt{number}" / "doc"
        _copy_contents(collection.folder, target)
        if collection.tags_file is None:
            subprocess.run([vim, "-u", "NONE", "-i", "NONE", "-N", "-es", "-c", f"helptags {target}", "-c", "qa!"], check=False)
        rtp.append(str(target.parent))
    (tmp_path / "q.txt").write_text("\n".join(queries) + "\n")
    script = tmp_path / "oracle.vim"
    script.write_text("set nocompatible\nlet &rtp = $RTP\nset helplang=\nlet s:out = []\n"
                      "for q in readfile($QFILE)\n  call add(s:out, json_encode([q, getcompletion(q, 'help')]))\nendfor\n"
                      "call writefile(s:out, $OUTFILE)\nqa!\n")
    (tmp_path / "empty").mkdir()
    env = dict(os.environ, RTP=",".join(rtp), QFILE=str(tmp_path / "q.txt"), OUTFILE=str(tmp_path / "o.txt"),
               VIMRUNTIME=str(tmp_path / "empty"))
    subprocess.run([vim, "-u", "NONE", "-i", "NONE", "-N", "-es", "-S", str(script)], env=env, check=False)
    ours = library.discover([Path(r) / "doc" for r in rtp])[0]
    differences = []
    for line in (tmp_path / "o.txt").read_text().splitlines():
        query, expected = json.loads(line)
        got = [m.tag.name for m in library.find_help_tags(ours, query, [])[0][:library.TAG_MANY]]
        if got != expected:
            differences.append((query, expected[:3], got[:3]))
    assert not differences, differences[:10]


def test_tags_that_are_not_patterns_still_match_themselves(plugin, tmp_path):
    # Vim compares the whole tag first; as patterns these would match nothing (Vim 9.1 runtime tags)
    _write(tmp_path / "doc" / "change.txt", "*change.txt*\n\n\t\t*expr-[:]*  *s/\\n*  */[\\n]*\nText.\n")
    tools = _tools(plugin, {"paths": [str(tmp_path / "doc")]})
    for tag in ("expr-[:]", "s/\\n", "/[\\n]"):
        assert [r["tag"] for r in _search(tools, query=tag)["results"]][:1] == [tag]


def test_tag_search_keeps_the_best_300_like_help(plugin, tmp_path):
    tags = " ".join(f"*many-{n:03d}*" for n in range(320))
    _write(tmp_path / "doc" / "many.txt", f"*many.txt*\n\n{tags}\nText.\n")
    found = _search(_tools(plugin, {"paths": [str(tmp_path / "doc")]}), query="many-", limit=50)
    assert found["total"] == 300 and found["more_than"] == 300 and len(found["results"]) == 50


EXAMPLES_HELP = ("*ex.txt*\tExamples\n\n\t\t\t\t*after-arrow*\nArrow ->\n\t\t\t\t*not-hidden*\nText.\n\n"
                 "\t\t\t\t*with-example*\nExample: >\n\tcode\n\n\t*inside-example*\n\tmore\n<\nBack to text.\n")


def test_examples_follow_helptags(plugin, library, tmp_path):
    # :helptags of Vim 9.1 on this file writes exactly these tags
    _write(tmp_path / "doc" / "ex.txt", EXAMPLES_HELP)
    (collection,), _ = library.discover([tmp_path / "doc"])
    assert sorted(t.name for t in library.load_tags(collection, [])) == [
        "after-arrow", "ex.txt", "not-hidden", "with-example"]  # '->' opens no example: ' >' does
    page = _read(_tools(plugin, {"paths": [str(tmp_path / "doc")]}), tag="with-example")
    assert page["text"].splitlines()[-1] == "Back to text."  # a tag-like line in an example ends nothing


def test_help_argument_follows_ex_help(library):
    assert library.help_argument("'nuw  ") == "'nuw"
    assert library.help_argument("a\\ ") == "a\\ "  # a blank after a backslash stays
    assert library.help_argument("x|y") == "x" and library.help_argument("x|") == "x|"
    assert library.help_argument("x||y") == "x|"  # a "|" before another "|" does not end it
    assert library.help_argument("one\ntwo") == "one"


def test_a_tag_whose_line_is_gone_is_reported(plugin, tmp_path):
    _write(tmp_path / "doc" / "a.txt", "*a.txt*\n\t\t*kept*\nText.\n")
    _write(tmp_path / "doc" / "tags", "gone\ta.txt\t/*gone*\nfar\ta.txt\t99\nkept\ta.txt\t/*kept*\n")
    tools = _tools(plugin, {"paths": [str(tmp_path / "doc")]})
    assert "out of date" in _read(tools, tag="gone")["error"]
    assert "past the end" in _read(tools, tag="far")["error"]
    assert _read(tools, tag="kept")["line"] == 2
