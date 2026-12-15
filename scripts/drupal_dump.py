"""Read selected INSERT data without executing SQL or importing a database."""
from __future__ import annotations

import re
from pathlib import Path

INSERT = re.compile(r"INSERT INTO `([^`]+)` \((.*?)\) VALUES\s*$")
ESCAPES = {"0": "\0", "b": "\b", "n": "\n", "r": "\r", "t": "\t", "Z": "\x1a"}


def values(text):
    """Parse MySQL scalar tuples, including backslash escapes and binary hex."""
    i, size = 0, len(text)
    while i < size:
        if text[i] in " \t\r\n,;":
            i += 1
            continue
        if text[i] != "(":
            raise ValueError(f"Expected tuple at {i}: {text[i:i+40]!r}")
        i += 1
        row = []
        while True:
            while text[i].isspace():
                i += 1
            if text[i] == "'":
                i += 1
                out = []
                while True:
                    c = text[i]
                    i += 1
                    if c == "\\":
                        c = text[i]
                        i += 1
                        out.append(ESCAPES.get(c, c))
                    elif c == "'":
                        if i < size and text[i] == "'":
                            out.append("'")
                            i += 1
                        else:
                            break
                    else:
                        out.append(c)
                value = "".join(out)
            else:
                start = i
                while i < size and text[i] not in ",)":
                    i += 1
                token = text[start:i].strip()
                if token == "NULL":
                    value = None
                elif token.startswith("_binary 0x"):
                    value = bytes.fromhex(token[10:])
                elif token.startswith("0x"):
                    value = bytes.fromhex(token[2:])
                else:
                    value = float(token) if "." in token else int(token)
            row.append(value)
            while text[i].isspace():
                i += 1
            c = text[i]
            i += 1
            if c == ")":
                break
            if c != ",":
                raise ValueError(f"Expected comma at {i}")
        yield row


def read_tables(path: Path, wanted):
    tables = {}
    columns = None
    table = None
    pending = []
    with path.open(encoding="utf-8-sig") as stream:
        for line in stream:
            match = INSERT.match(line)
            if match:
                table = match[1]
                columns = re.findall(r"`([^`]+)`", match[2]) if wanted(table) else None
                continue
            if columns is not None:
                pending.append(line)
                if line.rstrip().endswith(";"):
                    data = tables.setdefault(table, [])
                    for row in values("".join(pending)):
                        if len(row) != len(columns):
                            raise ValueError(f"Wrong column count in {table}")
                        data.append(dict(zip(columns, row)))
                    pending.clear()
                    columns = None
    if pending:
        raise ValueError("Unterminated INSERT")
    return tables
