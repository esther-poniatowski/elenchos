"""Locate the Python construct of a finding independently of its line number."""

import ast
from copy import copy
from dataclasses import dataclass
from pathlib import Path
import tokenize

from elenchos_profile import Region


@dataclass(frozen=True)
class Statement:
    """A statement and the declaration in which it occurs."""

    node: ast.stmt
    scope: tuple[str, ...]

    def content(self, position: tuple[int, int] | None) -> str:
        """Normalize the statement without including the bodies of nested statements."""
        header = copy(self.node)
        for field in ("body", "orelse", "finalbody", "handlers", "cases"):
            if isinstance(getattr(header, field, None), list):
                setattr(header, field, [])
        parts = [*self.scope, ast.unparse(header)]
        if position is not None:
            parts.extend(role(header, position))
        return " / ".join(parts)


def contains(node: ast.AST, position: tuple[int, int]) -> bool:
    """Test a byte position against the half-open Python source span."""
    if not isinstance(node, (ast.stmt, ast.expr, ast.arg, ast.keyword, ast.alias)):
        return False
    return (node.lineno, node.col_offset) <= position < (node.end_lineno, node.end_col_offset)


def role(node: ast.AST, position: tuple[int, int]) -> list[str]:
    """Follow named expression slots, never the position of a statement in a block."""
    for field, value in ast.iter_fields(node):
        children = value if isinstance(value, list) else [value]
        for index, child in enumerate(children):
            if not isinstance(child, ast.AST):
                continue
            slot = f"{field}[{index}]" if isinstance(value, list) else field
            if contains(child, position):
                return [slot, *role(child, position)]
            if isinstance(child, (ast.arguments, ast.comprehension, ast.withitem)):
                nested = role(child, position)
                if nested:
                    return [slot, *nested]
    return []


def statements(node: ast.AST, scope: tuple[str, ...] = ()) -> list[Statement]:
    """Index statements by their enclosing declarations, including class methods."""
    result = []
    if isinstance(node, ast.stmt):
        result.append(Statement(node, scope))
    if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
        scope += (node.name,)
    for child in ast.iter_child_nodes(node):
        result.extend(statements(child, scope))
    return result


class Source:
    """A source snapshot shared by all findings of a file in one invocation."""

    def __init__(self, path: Path) -> None:
        """Read the declared Python encoding and parse the source once."""
        with tokenize.open(path) as stream:
            text = stream.read()
        self.lines = text.split("\n")
        self.statements = statements(ast.parse(text, filename=str(path)))

    def ascii_region(self, region: Region) -> Region:
        """Use columns only where byte and character offsets agree and the span fits."""
        line, column = region.start_line, region.start_column
        end_line, end_column = region.end_line, region.end_column
        if not 1 <= line <= len(self.lines):
            raise ValueError(f"line {line} outside the source")
        if column is None or end_line is None or end_column is None:
            return Region(line)
        if not line <= end_line <= len(self.lines) or (end_line, end_column) <= (line, column):
            return Region(line)
        start, end = self.lines[line - 1], self.lines[end_line - 1]
        if not start.isascii() or not end.isascii():
            return Region(line)
        if 1 <= column <= len(start) + 1 and 1 <= end_column <= len(end) + 1:
            return region
        return Region(line)

    def discriminator(self, region: Region) -> str:
        """Identify the innermost statement, rejecting an ambiguous location."""
        line = region.start_line
        if not 1 <= line <= len(self.lines):
            raise ValueError(f"line {line} outside the source")
        candidates = [
            item
            for item in self.statements
            if item.node.lineno <= line <= (item.node.end_lineno or item.node.lineno)
        ]
        position = None
        if region.start_column is not None:
            # Python AST columns count UTF-8 bytes, while SARIF counts code points.
            prefix = self.lines[line - 1][: region.start_column - 1]
            position = (line, len(prefix.encode("utf-8")))
            candidates = [item for item in candidates if contains(item.node, position)]
        if not candidates:
            raise ValueError(f"no statement at line {line}")
        # A parent contains the entire child. Two siblings on one line require a column.
        nearest = candidates[-1]
        if region.start_column is None and any(
            item.node is not nearest.node and nearest.node not in ast.walk(item.node)
            for item in candidates
        ):
            raise ValueError(f"ambiguous statements at line {line}")
        return nearest.content(position)
