"""Offline Vim help for Hermes: search and read the Vim help installed on this machine.

Configure ``plugins.entries.offline-vim-help.settings.paths`` with Vim help folders (such as
Vim's runtime ``doc`` folder) or folders to look for them in (see README.md). The plugin registers
three fixed tools, ``vim_help_list``, ``vim_help_search`` and ``vim_help_read``. They are offered to
the model only while at least one path is configured. Everything is read locally with the standard
library; nothing goes over the network.
"""
from __future__ import annotations

import json
import logging

from . import library, schemas

logger = logging.getLogger(__name__)

TOOLSET = "offline_vim_help"


def _json(payload) -> str:
    return json.dumps(payload, ensure_ascii=False)


def _error(message: str) -> str:
    return _json({"error": message})


def _text(args: dict, key: str):
    value = args.get(key)
    if not isinstance(value, str) or not value.strip():
        return None
    return value.strip()


def _optional(args: dict, key: str, what: str):
    if args.get(key) is None:
        return None, None
    value = _text(args, key)
    if value is None:
        return None, _error(f"{key} must be {what}")
    return value, None


def _lang(args: dict):
    value, problem = _optional(args, "lang", "a two-letter language code such as 'en'")
    if problem or value is None:
        return value, problem
    if len(value) != 2 or not value.isascii() or not value.isalpha():
        return None, _error("lang must be a two-letter language code such as 'en'")
    return value.lower(), None


def register(ctx):
    def settings():
        paths = library.configured_paths(ctx.get_config("paths", default=[]))
        if not paths:
            raise library.SettingsError(
                "no Vim help paths are configured (plugins.entries.offline-vim-help.settings.paths)")
        return paths, library.max_chars(ctx.get_config("max_chars", default=None))

    def open_library():
        paths, limit_chars = settings()
        collections, problems = library.discover(paths)
        return library.Library(collections, problems), limit_chars

    def run(name, work):
        try:
            return _json(work())
        except (library.SettingsError, library.LookupFailed) as exc:
            return _error(str(exc))
        except Exception as exc:
            logger.warning("%s failed: %s", name, exc)
            return _error(f"{name} failed: {exc}")

    def list_help(args: dict, **kwargs) -> str:
        return run("vim_help_list", lambda: library.list_help(open_library()[0]))

    def search(args: dict, **kwargs) -> str:
        query = args.get("query")
        if not isinstance(query, str) or not query.strip():
            return _error("query is required")
        query = query.strip()
        if len(query) > library.MAX_QUERY_CHARS:
            return _error(f"query must be at most {library.MAX_QUERY_CHARS} characters")
        scope = args.get("scope") or "tags"
        if scope not in ("tags", "text"):
            return _error("scope must be tags or text")
        source, problem = _optional(args, "source", "a source from vim_help_list")
        if problem:
            return problem
        lang, problem = _lang(args)
        if problem:
            return problem
        limit = args.get("limit", 10)
        if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 50:
            return _error("limit must be an integer from 1 to 50")

        def work():
            help_library, _ = open_library()
            if scope == "tags":
                return library.search_tags(help_library, query, source, lang, limit)
            return library.search_text(help_library, query, source, lang, limit)
        return run("vim_help_search", work)

    def read(args: dict, **kwargs) -> str:
        tag, problem = _optional(args, "tag", "a help tag")
        if problem:
            return problem
        file, problem = _optional(args, "file", "a help file name")
        if problem:
            return problem
        if (tag is None) == (file is None):
            return _error("pass either tag, or file (with an optional line)")
        if tag is not None and len(tag) > library.MAX_QUERY_CHARS:
            return _error(f"tag must be at most {library.MAX_QUERY_CHARS} characters")
        line = args.get("line")
        if line is not None and (not isinstance(line, int) or isinstance(line, bool) or line < 1):
            return _error("line must be an integer of at least 1")
        if line is not None and tag is not None:
            return _error("line goes with file, not with tag")
        source, problem = _optional(args, "source", "a source from vim_help_list")
        if problem:
            return problem
        lang, problem = _lang(args)
        if problem:
            return problem

        def work():
            help_library, limit_chars = open_library()
            return library.read(help_library, tag, file, line, source, lang, limit_chars)
        return run("vim_help_read", work)

    def available() -> bool:
        try:
            return bool(settings()[0])
        except library.SettingsError:
            return False

    for name, schema, handler, description in (
        ("vim_help_list", schemas.VIM_HELP_LIST, list_help, "List offline Vim help"),
        ("vim_help_search", schemas.VIM_HELP_SEARCH, search, "Search offline Vim help like :help"),
        ("vim_help_read", schemas.VIM_HELP_READ, read, "Read an entry of offline Vim help"),
    ):
        ctx.register_tool(name=name, toolset=TOOLSET, schema=schema, handler=handler,
                          check_fn=available, description=description)
