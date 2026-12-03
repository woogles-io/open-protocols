"""Parsers for the text SIU puts on the wire: moves, CGP positions, info lines.

Stdlib only, so the harness runs anywhere Python 3.9+ does.
"""

import re
from dataclasses import dataclass, field

BOARD_SIZE = 15
STANDARD_TILE_COUNT = 100  # English distribution; enough for the bundled positions

_TILE = r"(?:[A-Za-z]|\[[A-Za-z]+\])"
_RACK_TILE = r"(?:[A-Za-z?]|\[[A-Za-z]+\])"
_THROUGH = rf"\({_TILE}+\)"
_TILES = rf"(?:{_TILE}|{_THROUGH})+"
_RACK = rf"{_RACK_TILE}+"
_COORD = r"(?:\d+[A-Za-z]+|[A-Za-z]+\d+)"

_TILE_PLAY = re.compile(rf"^(?P<coord>{_COORD})\.(?P<tiles>{_TILES})(?:\.{_RACK}(?:\.\d+(?:\.\d+)?)?)?$")
_EXCHANGE = re.compile(rf"^ex\.(?:\d+|{_RACK}(?:\.{_RACK})?)$")  # rack tiles: a blank thrown in is ?
_PHONY = re.compile(rf"^phony\.(?P<coord>{_COORD})\.(?P<tiles>{_TILES})$")


def _column_index(letters: str) -> int:
    """Excel-style column letters to a 0-based index: A=0, Z=25, AA=26."""
    index = 0
    for ch in letters.upper():
        index = index * 26 + (ord(ch) - ord("A") + 1)
    return index - 1


def coord_on_board(coord: str, size: int = BOARD_SIZE) -> bool:
    """True when a CGP coordinate (8D horizontal, D8 vertical) lies on the board."""
    match = re.fullmatch(r"(\d+)([A-Za-z]+)|([A-Za-z]+)(\d+)", coord)
    if not match:
        return False
    row = int(match.group(1) or match.group(4))
    col = _column_index(match.group(2) or match.group(3))
    return 1 <= row <= size and 0 <= col < size


def places_a_tile(tiles: str) -> bool:
    """True when a move's tiles hold at least one outside the parentheses
    that mark tiles already on the board."""
    return re.sub(_THROUGH, "", tiles) != ""


def is_valid_move(move: str) -> bool:
    """Syntax check for an SIU move token as an engine writes it (spec
    section 2): through tiles in parentheses. Not a legality check."""
    if move == "pass" or _EXCHANGE.match(move):
        return True
    for pattern in (_TILE_PLAY, _PHONY):
        match = pattern.match(move)
        if match:
            return coord_on_board(match.group("coord")) and places_a_tile(match.group("tiles"))
    return False


@dataclass
class Cgp:
    rows: list
    racks: list
    scores: list
    zeros: int
    opcodes: dict = field(default_factory=dict)

    def tiles_on_board(self) -> int:
        return sum(1 for row in self.rows for tok in _row_tokens(row) if not tok.isdigit())

    def tiles_on_racks(self) -> int:
        return sum(len(re.findall(_RACK_TILE, rack)) for rack in self.racks)


def _row_tokens(row: str) -> list:
    return re.findall(r"\d+|\[[^\]]+\]|.", row)


def parse_operations(text: str) -> dict:
    """CGP's operations, in the dash form (`-lex CSW24 -lm 8G.S(CAT)TER 10`)
    or the deprecated semicolon form (`lex CSW24; lm 8G.S(CAT)TER 10;`)."""
    text = text.strip()
    opcodes = {}
    if text.startswith("-"):
        name = None
        for tok in text.split():
            if re.fullmatch(r"-[A-Za-z]\S*", tok):
                name = tok[1:]
                opcodes[name] = ""
            elif name is not None:
                opcodes[name] = (opcodes[name] + " " + tok).strip()
        return opcodes
    for op in text.split(";"):
        op = op.strip()
        if op:
            name, _, value = op.partition(" ")
            opcodes[name] = value.strip()
    return opcodes


def parse_cgp(text: str, size: int = BOARD_SIZE) -> Cgp:
    """Parse the four required CGP fields plus operations. Raises ValueError."""
    fields = text.split(" ", 4)
    if len(fields) < 4:
        raise ValueError("CGP needs at least 4 space-separated fields")
    rows = fields[0].split("/")
    if len(rows) != size:
        raise ValueError(f"board has {len(rows)} rows, expected {size}")
    for i, row in enumerate(rows, start=1):
        width = sum(int(tok) if tok.isdigit() else 1 for tok in _row_tokens(row))
        if width != size:
            raise ValueError(f"row {i} is {width} squares wide, expected {size}")
    racks = fields[1].split("/")
    scores = fields[2].split("/")
    if len(racks) != len(scores):
        raise ValueError("racks and scores have different player counts")
    opcodes = parse_operations(fields[4]) if len(fields) == 5 else {}
    return Cgp(rows, racks, [int(s) for s in scores], int(fields[3]), opcodes)


@dataclass
class Option:
    name: str
    type: str
    rest: str


def parse_option(line: str):
    """Parse 'option name <Name> type <t> ...'. Returns None if malformed."""
    match = re.fullmatch(r"option\s+name\s+(.+?)\s+type\s+(check|spin|combo|button|string)(\s+.*)?", line.strip())
    if not match:
        return None
    return Option(match.group(1), match.group(2), (match.group(3) or "").strip())


def info_kind(line: str):
    """The second token of an info line ('sim', 'string', 'depth', ...), or None."""
    tokens = line.split()
    if len(tokens) < 2 or tokens[0] != "info":
        return None
    return tokens[1]


@dataclass
class Info:
    kind: str
    values: dict
    line: list


def parse_info(line: str):
    """Split 'info <kind> <key> <value> ... [line|counts <x> ...]' (spec
    section 7). The list, if any, is returned as `line`. A key without a
    value (the line ends) maps to ''. Returns None if the line is not an
    info line."""
    tokens = line.split()
    if len(tokens) < 2 or tokens[0] != "info":
        return None
    values, moves = {}, []
    i = 2
    while i < len(tokens):
        if tokens[i] in ("line", "counts"):
            moves = tokens[i + 1:]
            break
        values[tokens[i]] = tokens[i + 1] if i + 1 < len(tokens) else ""
        i += 2
    return Info(tokens[1], values, moves)


_KEY = re.compile(r"^[a-z][a-z0-9_-]*$")
_LISTS = ("line", "counts")


def info_shape_problem(line: str):
    """Why an info line breaks section 7's shape (a kind, then key/value
    pairs, then at most one list), or None. Free-text `info string` lines
    are exempt; values are not checked."""
    tokens = line.split()
    if len(tokens) < 2 or tokens[0] != "info" or tokens[1] == "string":
        return None
    if not _KEY.match(tokens[1]):
        return f"kind '{tokens[1]}' is not a word"
    i = 2
    while i < len(tokens):
        key = tokens[i]
        if key in _LISTS:
            return None
        if not _KEY.match(key):
            return f"'{key}' where a key belongs"
        if i + 1 == len(tokens):
            return f"key '{key}' has no value"
        i += 2
    return None


def protocol_version(lines: list):
    """The version in the handshake's 'id protocol siu <version>', or None."""
    for line in lines:
        tokens = line.split()
        if tokens[:3] == ["id", "protocol", "siu"] and len(tokens) == 4:
            return tokens[3]
    return None


def is_provenance(line: str) -> bool:
    return line.split()[:3] == ["info", "string", "provenance"]


def is_error(line: str, code=None) -> bool:
    tokens = line.split()
    if tokens[:3] != ["info", "string", "error"]:
        return False
    return code is None or (len(tokens) > 3 and tokens[3] == code)


RESULT_KINDS = {"gen", "sim", "infer", "endgame", "peg"}
