"""Tests the claims of a slide against the data.

A title says things no single cell shows: "a maior desde as enchentes", "só
duas linhas". Each one comes with a test over query cells, and a slide whose
test is false doesn't get in.
"""

from __future__ import annotations

import ast
import operator
import re
from collections.abc import Callable, Mapping
from typing import Any

from pydantic import Field

from src.deck.spec import Model
from src.story.results import REFERENCE, Reader, StoryError


class Check(Model):
    """One claim and the test that proves it."""

    claim: str = Field(description='The words being tested, e.g. "a maior desde o 2T24"')
    test: str = Field(
        description="A true/false cell (q4.maior_da_serie) or a comparison between cells: "
        "q3[last].bruta > q4.maximo_anterior, q5[VGBL].var < 0, q2[first].marca == 'Porto', "
        "q3.a > 2 * q3.b. Accepts + - * / and or not abs min max round."
    )


_FUNCTIONS: dict[str, Callable[..., Any]] = {"abs": abs, "min": min, "max": max, "round": round}
_ARITHMETIC: dict[type[ast.operator], Callable[[Any, Any], Any]] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
}
_COMPARISON: dict[type[ast.cmpop], Callable[[Any, Any], Any]] = {
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
}


def run_check(check: Check, reader: Reader) -> bool:
    """True if the claim holds. A false or broken one is added to the problems."""
    cells: dict[str, Any] = {}
    shown: list[str] = []

    def name_cell(match: re.Match[str]) -> str:
        name = f"cell{len(cells)}"
        cells[name] = reader.value(match[0])
        shown.append(f"{match[0]} = {cells[name]!r}")
        return name

    try:
        expression = REFERENCE.sub(name_cell, check.test)
        if not cells:
            raise StoryError("the test doesn't look at any query cell")
        expression = re.sub(r"(?<![<>=!])=(?!=)", "==", expression)
        holds = _evaluate(ast.parse(expression.strip(), mode="eval").body, cells)
        if not isinstance(holds, bool):
            raise StoryError(f"the test gives {holds!r} instead of true or false")
    except StoryError as error:
        reader.problems.append(f'check "{check.claim}": {error}')
        return False
    except (SyntaxError, TypeError, ZeroDivisionError) as error:
        detail = f"{type(error).__name__} in {check.test}"
        reader.problems.append(f'check "{check.claim}": {detail} ({", ".join(shown)})')
        return False
    if not holds:
        reader.problems.append(
            f'check "{check.claim}" is FALSE: {check.test} ({", ".join(shown)}). '
            "Change what the slide says, or fix the test if it doesn't measure the claim"
        )
    return holds


def _evaluate(node: ast.expr, cells: Mapping[str, Any]) -> Any:
    match node:
        case ast.Constant(value=int() | float() | str() as value):
            return value
        case ast.Name(id=name) if name in cells:
            return cells[name]
        case ast.UnaryOp(op=ast.USub(), operand=operand):
            return -_evaluate(operand, cells)
        case ast.UnaryOp(op=ast.Not(), operand=operand):
            return not _evaluate(operand, cells)
        case ast.BinOp(left=left, op=op, right=right) if type(op) in _ARITHMETIC:
            return _ARITHMETIC[type(op)](_evaluate(left, cells), _evaluate(right, cells))
        case ast.BoolOp(op=ast.And(), values=values):
            return all([_evaluate(value, cells) for value in values])
        case ast.BoolOp(op=ast.Or(), values=values):
            return any([_evaluate(value, cells) for value in values])
        case ast.Compare(left=left, ops=ops, comparators=others) if all(
            type(op) in _COMPARISON for op in ops
        ):
            terms = [_evaluate(term, cells) for term in (left, *others)]
            pairs = zip(terms, ops, terms[1:], strict=False)
            return all([_COMPARISON[type(op)](a, b) for a, op, b in pairs])
        case ast.Call(func=ast.Name(id=name), args=args, keywords=[]) if name in _FUNCTIONS:
            return _FUNCTIONS[name](*(_evaluate(arg, cells) for arg in args))
    raise StoryError(f"the test uses something it can't: {ast.unparse(node)}")
