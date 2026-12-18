"""Which project each line of a receipt is for, when the line says so.

Cloud invoices print tags such as "project=harbor", and API invoices print keys such as
"harbor-prod". A line names a project when it holds the project's whole name, or the first word of
its name when that word is long enough and belongs to no other project. Anything less clear names
nothing, and then nobody guesses.
"""

import re
from collections.abc import Sequence
from uuid import UUID

ENOUGH_LETTERS = 4


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.casefold())


def _holds(words: list[str], name: list[str]) -> bool:
    size = len(name)
    return any(words[place : place + size] == name for place in range(len(words) - size + 1))


def lines_by_project(
    lines: Sequence[tuple[str, int | None]],
    projects: Sequence[tuple[UUID, str]],
    *,
    internal: UUID | None,
) -> list[tuple[UUID, int]] | None:
    """How much of the receipt each project's lines come to, in the order of the projects.

    Lines that name no project go to the internal project, when there is exactly one, which the
    caller passes. None when the lines can't settle it: no line names a project, a line names two,
    a line has no amount, or an untagged line has nowhere to go.
    """
    names = {project: _words(name) for project, name in projects}
    firsts = [words[0] for words in names.values() if words]
    shared = {word for word in firsts if firsts.count(word) > 1}
    weights: dict[UUID, int] = {}
    named_any = False
    for text, amount in lines:
        if amount is None:
            return None
        words = _words(text)
        found = {
            project
            for project, name in names.items()
            if name
            and (
                _holds(words, name)
                or "".join(name) in words
                or (len(name[0]) >= ENOUGH_LETTERS and name[0] not in shared and name[0] in words)
            )
        }
        if len(found) > 1:
            return None
        if found:
            named_any = True
            project = found.pop()
        elif internal is not None:
            project = internal
        else:
            return None
        weights[project] = weights.get(project, 0) + abs(amount)
    if not named_any:
        return None
    return [(project, weights[project]) for project, _ in projects if project in weights]
