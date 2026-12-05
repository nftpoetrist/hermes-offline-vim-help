"""Tool schemas the model reads."""

_SOURCE = {
    "type": "string",
    "description": "Only this help folder (a source from vim_help_list). Default: every configured folder.",
}
_LANG = {
    "type": "string",
    "description": "Only help in this language, a two-letter code such as 'en' or 'ja' (translations are "
                   "only there if installed). Default: every language, English first.",
}

VIM_HELP_LIST = {
    "name": "vim_help_list",
    "description": (
        "List the Vim (or Neovim) help the user has on this machine: each help folder (Vim's own "
        "runtime documentation and installed plugins' doc folders), its language, number of tags, "
        "and its help files with their first line. Works without internet access."
    ),
    "parameters": {"type": "object", "properties": {}},
}

VIM_HELP_SEARCH = {
    "name": "vim_help_search",
    "description": (
        "Search the user's offline Vim help. scope 'tags' (default) matches help tags exactly as "
        "Vim's :help command does, best match first, so 'number', \"'nu'\", ':s', 'CTRL-W', '^W', "
        "'i_CTRL-R', 'expand()' and patterns like 'buf*' all work; a query ending in '@ja' looks in "
        "that language's help. scope 'text' searches every line of the help text, like :helpgrep "
        "with plain words: every word must appear on the line, case and accents ignored; each "
        "result gives the tag of the entry the line is in. Pass a result's tag (or file and line) to "
        "vim_help_read."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "What you would type after :help, or words to look for."},
            "scope": {
                "type": "string",
                "enum": ["tags", "text"],
                "description": "tags (default): help tags as :help matches them; text: the help text.",
            },
            "source": _SOURCE,
            "lang": _LANG,
            "limit": {
                "type": "integer",
                "description": "Maximum number of results (1-50, default 10); total gives the full count.",
                "minimum": 1,
                "maximum": 50,
            },
        },
        "required": ["query"],
    },
}

VIM_HELP_READ = {
    "name": "vim_help_read",
    "description": (
        "Read Vim help as its authors wrote it. With tag, opens the help where :help {tag} would "
        "(an exact tag from vim_help_search, or anything :help accepts, taking its best match) "
        "and returns that entry: from the tag's line to the next tagged topic or section line, "
        "with the section it is in and the |links| it contains (each a tag to read next). With file "
        "and line instead (from a text search), reads the entry starting at that line. Pass "
        "next_line back as line to read on."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "tag": {"type": "string", "description": "A help tag, e.g. \"'number'\", ':substitute' or 'expand()'."},
            "file": {"type": "string", "description": "A help file from vim_help_list or a search result, e.g. 'options.txt'."},
            "line": {"type": "integer", "description": "Line of file to start at (default 1).", "minimum": 1},
            "source": _SOURCE,
            "lang": _LANG,
        },
    },
}
