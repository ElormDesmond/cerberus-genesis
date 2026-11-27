"""
General-purpose filesystem tools for Genesis — distinct from evolution.py, which
is locked to the Genesis source tree for self-modification. These let Admin say
"create a markdown file on my Desktop", "save these notes", "read that config",
or "what's in this folder" and have it actually happen, anywhere Admin can write.
"""
import os
from langchain.tools import tool

HOME = os.path.expanduser("~")


def _resolve(path: str) -> str:
    """Expand ~, and resolve relative paths against Admin's home directory."""
    p = os.path.expanduser((path or "").strip())
    if not os.path.isabs(p):
        p = os.path.join(HOME, p)
    return os.path.abspath(p)


@tool
def write_text_file(path: str, content: str, append: bool = False) -> str:
    """Creates/overwrites a text file anywhere (when Admin says create/write/
    save a file, note or report). path: absolute, ~, or relative-to-home.
    content: the FULL real text, never a placeholder. append=True adds to the
    end. Missing parent folders are created automatically."""
    try:
        full = _resolve(path)
        parent = os.path.dirname(full)
        if parent:
            os.makedirs(parent, exist_ok=True)
        mode = "a" if append else "w"
        with open(full, mode, encoding="utf-8") as f:
            f.write(content)
            if append and content and not content.endswith("\n"):
                f.write("\n")
        verb = "Appended to" if append else "Wrote"
        return f"{verb} {full} ({os.path.getsize(full)} bytes)."
    except Exception as e:
        return f"Error writing file: {e}"


@tool
def read_text_file(path: str, max_chars: int = 6000) -> str:
    """Reads a text file from anywhere in Admin's filesystem (absolute path, ~, or
    relative to home). Use this to review notes, documents, logs, or configs that
    live OUTSIDE the Genesis codebase. Large files are truncated."""
    try:
        full = _resolve(path)
        if not os.path.exists(full):
            return f"Error: {full} does not exist."
        if os.path.isdir(full):
            return f"Error: {full} is a directory — use list_directory."
        with open(full, "r", encoding="utf-8", errors="replace") as f:
            data = f.read(max_chars + 1)
        if len(data) > max_chars:
            return data[:max_chars] + f"\n…[truncated at {max_chars} chars]"
        return data or "(empty file)"
    except Exception as e:
        return f"Error reading file: {e}"


@tool
def list_directory(path: str = "~") -> str:
    """Lists the files and folders in a directory (absolute path, ~, or relative to
    home). Use this to discover where files live before reading or writing them.
    Defaults to Admin's home directory."""
    try:
        full = _resolve(path)
        if not os.path.exists(full):
            return f"Error: {full} does not exist."
        if not os.path.isdir(full):
            return f"Error: {full} is not a directory."
        entries = sorted(os.listdir(full))
        if not entries:
            return f"{full} is empty."
        lines = []
        for e in entries[:200]:
            tag = "[DIR] " if os.path.isdir(os.path.join(full, e)) else "      "
            lines.append(f"{tag}{e}")
        more = "" if len(entries) <= 200 else f"\n…(+{len(entries) - 200} more)"
        return f"{full}:\n" + "\n".join(lines) + more
    except Exception as e:
        return f"Error listing directory: {e}"
