#!/usr/bin/env python3
"""Read acceptance criteria and steps to verify straight out of an issue body.

This is the one place that turns ticket text into criteria. It never rewrites
text and never renumbers: a ticket's own IDs (`AC-1`, `AC-3`, ...) are kept.
"""

from __future__ import annotations

import re
from typing import Any

from _common import FabrikmstaError

DEFAULT_SECTIONS = {"criteria": "Acceptance criteria", "steps": "Steps to verify"}

_HEADING = re.compile(r"^ {0,3}(#{1,6})[ \t]+(.*?)[ \t]*#*[ \t]*$")
_FENCE = re.compile(r"^\s*(`{3,}|~{3,})(.*)$")
_MARKER = re.compile(r"^(\s*)(?:[-*+]|\d{1,9}[.)])[ \t]+(.*)$")
# The ticket's own ID at the start of an item: `AC-1`, `**AC-1**`, `AC-1:`.
_OWN_ID = re.compile(r"^(?:\[[ xX]\][ \t]+)?[*_`]*([A-Za-z][A-Za-z0-9]*-\d+)(?!\w)")


def _fence(line: str, open_fence: tuple[str, int] | None):
    """Track fenced code blocks: return (is_fence_line, fence after this line).

    A fence closes only on the same character, at least as long as the opener,
    with nothing after it (CommonMark), so a ```` block may contain ```.
    """
    m = _FENCE.match(line)
    if not m:
        return False, open_fence
    mark, rest = m.group(1), m.group(2)
    if open_fence is None:
        if mark[0] == "`" and "`" in rest:
            return False, None  # inline code such as ```x```, not a fence
        return True, (mark[0], len(mark))
    if mark[0] == open_fence[0] and len(mark) >= open_fence[1] and not rest.strip():
        return True, None
    return True, open_fence


def _lines(body: str | None) -> list[str]:
    # GitHub bodies often use CRLF; splitlines drops the "\r" along with "\n".
    return (body or "").expandtabs(4).splitlines()


def _section_lines(lines: list[str], name: str) -> list[str] | None:
    """Lines under the first heading (any level) containing `name`, or None.

    The section ends at the next heading of the same or a higher level.
    Headings inside fenced code blocks are not headings.
    """
    needle = name.casefold()
    level = 0
    found = False
    fence = None
    out: list[str] = []
    for line in lines:
        was_open = fence is not None
        is_fence, fence = _fence(line, fence)
        heading = None if was_open or is_fence else _HEADING.match(line)
        if not found:
            if heading and needle in heading.group(2).casefold():
                found, level = True, len(heading.group(1))
        elif heading and len(heading.group(1)) <= level:
            break
        else:
            out.append(line)
    return out if found else None


def _items(section: list[str]) -> list[str]:
    """List items of a section: marker removed, everything else as written.

    Nested bullets, wrapped lines and fenced blocks belong to the item above
    them. Continuation lines are joined with newlines and lose only their
    leading indentation. A paragraph that follows a blank line at the list's
    own indent ends the list.
    """
    items: list[list[str]] = []
    base: int | None = None
    fence = None
    blank = False
    for line in section:
        if fence is not None:
            if items:
                items[-1].append(line.strip())
            _, fence = _fence(line, fence)
            continue
        is_fence, new_fence = _fence(line, None)
        if not line.strip() or _HEADING.match(line):
            # A deeper sub-heading only separates items; it is not item text.
            blank = True
            continue
        indent = len(line) - len(line.lstrip())
        marker = _MARKER.match(line)
        if marker and (base is None or indent <= base):
            base = indent if base is None else base
            items.append([marker.group(2).strip()])
        elif items and not (blank and indent <= (base or 0) and not is_fence):
            items[-1].append(line.strip())
            fence = new_fence
        elif items:
            break
        else:
            fence = new_fence  # fenced example before the first item: skipped
        blank = False
    return ["\n".join(parts).strip() for parts in items]


def _mentions(step: str, cid: str) -> bool:
    return re.search(rf"(?<![\w-]){re.escape(cid)}(?!\w)", step, re.I) is not None


def parse_ticket(
    body: str | None, sections: dict[str, str] | None = None
) -> list[dict[str, Any]]:
    """Return `[{"id", "text", "steps"}, ...]`, one per criterion, in ticket order.

    `sections` may set `criteria` and `steps` heading names (case-insensitive
    substring of a heading of any level). `id` is the ticket's own ID when the
    item starts with one (`**AC-2** ...`), else `AC-<position>`. `text` is the
    item without its list marker. `steps` are the "steps to verify" items that
    name this criterion's ID, plus every item that names none of the ticket's
    criterion IDs (a step section with prose and no list is one step).
    Raises FabrikmstaError when the criteria heading or its list is missing,
    or two criteria end up with the same ID.
    """
    names = {**DEFAULT_SECTIONS, **(sections or {})}
    lines = _lines(body)

    crit_name = names["criteria"]
    section = _section_lines(lines, crit_name)
    if section is None:
        raise FabrikmstaError(
            f"no '{crit_name}' heading in the issue body: add a Markdown heading "
            f"containing '{crit_name}' with one list item per criterion"
        )
    texts = _items(section)
    if not texts:
        raise FabrikmstaError(
            f"the '{crit_name}' section has no list items: write each criterion "
            "as a numbered or bulleted item"
        )

    ids: list[str] = []
    for position, text in enumerate(texts, 1):
        own = _OWN_ID.match(text)
        ids.append(own.group(1) if own else f"AC-{position}")
    dupes = sorted({i for i in ids if ids.count(i) > 1})
    if dupes:
        raise FabrikmstaError(
            f"criterion ID(s) used twice in '{crit_name}': {', '.join(dupes)}. "
            "Give each criterion its own ID or drop the IDs."
        )

    steps: list[str] = []
    step_section = _section_lines(lines, names["steps"])
    if step_section is not None:
        steps = _items(step_section)
        if not steps:
            prose = "\n".join(step_section).strip()
            steps = [prose] if prose else []

    result = []
    for cid, text in zip(ids, texts, strict=True):
        mine = [
            s
            for s in steps
            if _mentions(s, cid) or not any(_mentions(s, other) for other in ids)
        ]
        result.append({"id": cid, "text": text, "steps": mine})
    return result
