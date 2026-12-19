# hermes-offline-vim-help

A [Hermes Agent](https://github.com/NousResearch/hermes-agent) plugin that lets the agent search and
read the **Vim help** on your own machine, without internet access: Vim's (or Neovim's) own
reference manual, the help of the plugins you have installed, and help translations such as
[vimdoc-ja](https://github.com/vim-jp/vimdoc-ja). It finds tags the way `:help` does, so the agent
gets the same entry you would get by typing `:help {tag}` in your editor, for the versions you have.

Useful when the agent edits your Vim or Neovim configuration, writes Vim script, or answers a
question about a plugin, and needs the documentation of what is actually installed.

This plugin is not affiliated with the Vim or Neovim projects. It reads help files with Python's
standard library only. Tag matching is a port of Vim's `:help` (`src/help.c` and `src/tag.c`), and
its rankings are checked against Vim's own (see "Tested with").

## Tools

| Tool | What it does |
|---|---|
| `vim_help_list` | Lists the configured help: each folder (Vim's runtime documentation, each plugin's `doc` folder), its language, its number of tags, and its help files with their first line. |
| `vim_help_search` | `scope: tags` (default) matches help tags as `:help` does, best match first: `number`, `'nu'`, `:s`, `CTRL-W`, `^W`, `i_CTRL-R`, `expand()`, `buf*` and Vim patterns all work, and a trailing `@ja` asks for that language. `scope: text` searches the help text: every word must be on the line, case and accents ignored, and each result names the tag of the entry the line is in. |
| `vim_help_read` | With `tag`, opens the help where `:help {tag}` would and returns the entry: from the tag's line to the next tagged topic or section line, with the section it is in and the `\|links\|` it contains (each a tag to read next, marked found or not). With `file` and `line` (from a text search), reads from that line. Long entries come back in parts (`next_line`). |

The tools are offered to the model only while at least one path is configured.

## Install

```bash
hermes plugins install offline-vim-help --enable
```

No dependencies: the plugin uses only the Python standard library.

## Configure

```yaml
plugins:
  entries:
    offline-vim-help:
      settings:
        paths:
          - /usr/share/vim/vim91/doc     # Vim's own help (see :echo $VIMRUNTIME)
          - ~/.vim                       # plugins' help: doc folders found below
          - ~/.local/share/nvim          # Neovim plugin managers install here
        max_chars: 12000                 # optional; characters per vim_help_read call (1000-100000)
```

A path can be:
- a help folder: a folder with a `tags` file, or a `doc` folder of help files;
- a tags file (`tags`, `tags-ja`, ...);
- a folder to look for help folders in. It is searched up to six levels down, skipping hidden
  folders, which covers the layouts of Vim packages (`pack/*/start/*/doc`), vim-plug, lazy.nvim and
  packer.

A `doc` folder whose plugin manager never ran `:helptags` has no tags file. Its tags are then made
from the help files by the rules `:helptags` uses.

The first configured folder comes first when the same tag is in two places, as in Vim's
`'runtimepath'`. Missing paths and unreadable files are reported under `problems` and do not hide
the others.

To find Vim's own help folder, run `:echo $VIMRUNTIME` in Vim; the help is in its `doc` folder. On
macOS, the system Vim's is `/usr/share/vim/vim91/doc`. For Neovim, run `:echo $VIMRUNTIME` in
Neovim; with Homebrew it is under `/opt/homebrew/share/nvim/runtime/doc`.

## How the help is read

- **Tags files.** A line is `{tag}<Tab>{file}<Tab>{command}`. The command is a line number or a
  search pattern, which is unescaped as Vim does. `tags-xx` files and `.xxx` help files (`.jax`,
  `.cnx`, ...) are translations into language `xx`.
- **Tags made without a tags file** follow `:helptags` (`helptags_one` in `src/help.c`):
  - A tag is `*name*`, with white space or the line start before it and white space or the line end
    after it. The name has no space, tab or `|`.
  - Example blocks are skipped. A block starts after a line ending in ` >`, or in `>` plus a language
    name (`>vim`, `>lua`, as in Neovim's help and Vim since patch 9.1.1754). It ends at a line
    starting with a non-blank.
  - Help files are found in subfolders too, as `:helptags` does with `**`.
- **Matching** follows `:help` (`find_help_tags` and `help_heuristic` in `src/help.c`, `find_tags`
  in `src/tag.c`):
  - The query is translated first: `^X` and `CTRL-X` forms, `*` and `?` wildcards, quotes, `|` as
    `bar`, and Vim's list of special cases (`:s`, `/\(`, `[count]`, `{char}`, ...).
  - A tag equal to the whole pattern matches before the pattern is used as a regular expression.
  - The pattern is a Vim regular expression, ported to Python's `re`: groups, `\|`, `\&`, `\=`,
    `\{n,m}`, `\<`/`\>`, character classes (which ignore 'ignorecase' as in Vim), collections with
    POSIX classes, and back-references. A pattern Vim cannot compile finds nothing here either.
  - Ranking follows `help_heuristic`: a match at the tag's start beats one inside it, a match inside
    a word ranks last, and a match that only differs in case comes after one that does not. English
    comes before other languages. Vim keeps the best 300 matches; so does `vim_help_search`
    (`more_than` says when there were more).
- **The language suffix** follows `check_help_lang`: `number@ja` searches the Japanese help only.
- **What `vim_help_read` takes** of a tag follows `ex_help`. Trailing blanks are dropped, and the
  text ends at a line break or at a `|` followed by more text.
- **Entries.** An entry runs from its tag's line to the first section line (`===...===` or
  `---...--`), or to the next line that defines a tag after a blank line. Example blocks inside it
  do not end it. Links are `|tag|` outside example blocks.
- **Encoding.** UTF-8 is tried first, then Latin-1.

## What it does on your machine (disclosure)

- **Reads only the help you configure**: tags files and the help files they name. A file name in a
  tags file that is absolute, has `..`, a hidden part or a backslash is refused, so a tags file
  cannot make the plugin read outside its help folder. Folders are only listed, to find help.
- **No network.** Search and reading are local. The test suite checks this by refusing to open any
  socket while all three tools run.
- **Writes nothing.** It does not run `:helptags` or write tags files; tags it needs are made in
  memory. Nothing is kept between calls. The tests check that no file in the configured folders
  changes.
- **No credentials, no shell commands, no background work.** Vim is not needed and never started.
- **Bounded reading.** A file over 32 MB is not read. Looking for help folders stops after 20,000
  folders under one path. A text search stops after 60 seconds and says so (`stopped_early`).
- **Bounded matching.** One query cannot hang a tag search. These answer `pattern too complex`:
  - a pattern with more than six variable repeats (`*`, `\+`, `\=`, `\{n,m}`, ...) and alternatives
    inside groups, counted together;
  - a repeat on a group that holds a repeat or an alternative, such as `\(a\|b\)*`;
  - a pattern with too many ways to match a very long tag, or not matched against every tag within
    5 seconds.
- **Content is third-party text.** Help text is returned to the model as its authors wrote it.

## Limits

- Nothing is indexed or cached: every call reads the files it needs again. Measured on an Apple M4
  with Python 3.14 over the help listed below (8 folders, 618 help files, 39,861 tags):
  - listing takes 0.17 s;
  - a tag search 0.08 s;
  - a text search of everything 1.1 s;
  - reading an entry 0.07 s.

  Pass `source` or `lang` to search less.
- Vim runs some patterns that this plugin refuses as too complex (see "Bounded matching"). No tag of
  Vim's own help, used as a query, has more than one variable repeat.
- `'helplang'` is taken as empty: English first, then other languages in order. Ask for a language
  with `@xx` or `lang`.
- Text search matches plain words on one line, not Vim patterns as `:helpgrep` does.
- Tags made without a tags file follow the current `:helptags` rules. A Vim older than patch
  9.1.1754 would not treat `>vim` as the start of an example, so on the few help files that use it,
  its own tags file can differ.

## Tested with

- **Vim 9.1's runtime help** (macOS system Vim, patches 1-1752), with its own tags file.
- **Neovim's runtime help** (nightly of 2026-12-04), without a tags file: tags made by the plugin.
- **Plugins**, without tags files: ale, fzf.vim, nerdtree, vim-fugitive and vim-surround (current
  `master` of each).
- **vimdoc-ja**, the Japanese translation, with its `tags-ja`.

Results:
- **Rankings.** The test below runs 17,733 queries against Vim's `getcompletion(q, 'help')`: every
  tag of Vim's runtime and the five plugins, and 1,000 fragments of up to three characters. The
  plugin's ranking is the same as Vim's for every query.
- **Tags.** With the tags files removed, the tags the plugin makes are the same, in the same order,
  as those Vim 9.1's `:helptags` writes for Vim's runtime help (11,950), the five plugins and
  vimdoc-ja. On Neovim's help they differ by one tag, `:[vV\x16]`. It sits in a `>vim` example,
  which this Vim, older than patch 9.1.1754, does not recognize.
- **Entries.** All 39,861 tags are found in their files and open an entry.

## Development

```bash
python -m pip install pytest
python -m pytest -c tests/pytest.ini tests
OFFLINE_VIM_HELP_REAL=/usr/share/vim/vim91/doc python -m pytest -c tests/pytest.ini tests -k real_world
OFFLINE_VIM_HELP_VIM=$(command -v vim) OFFLINE_VIM_HELP_REAL=/usr/share/vim/vim91/doc \
  python -m pytest -c tests/pytest.ini tests -k rankings_match
hermes plugins validate .
```

The tests write help folders with and without tags files. They cover:
- Vim's option, highlight and command tags;
- a Japanese translation;
- plugins in subfolders;
- example blocks, including tag-like lines inside them;
- `|links|`, section lines and long entries.

Expected rankings and landing lines come from Vim 9.1 on the same files. Broken inputs: missing
paths, a tags file naming files outside its folder, a tag whose line is gone, and oversized files.

`OFFLINE_VIM_HELP_REAL` (one or more help folders, separated like `PATH`) adds a test against real
help: every tag must be found and open an entry, and a sample of each folder's tags must be read
through the tools. With `OFFLINE_VIM_HELP_VIM` set to a `vim` binary as well, the rankings test
copies each folder, lets that Vim run `:helptags` on the copy, and compares the rankings of every tag
and of 1,000 fragments with Vim's.

## License

MIT
