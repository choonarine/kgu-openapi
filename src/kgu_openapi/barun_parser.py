from dataclasses import dataclass

from lxml import html
from lxml.etree import ParserError


class BarunParseError(ValueError):
    """Indicate that a Barun program application cannot be parsed safely."""


@dataclass(frozen=True, slots=True)
class ProgramApplication:
    """Represent whether a student applied and the displayed application status."""

    applied: bool
    status: str | None


def parse_program_application(content: bytes) -> ProgramApplication:
    """Read application completion and the status in the student's own history."""
    try:
        document = html.fromstring(content, parser=html.HTMLParser(encoding="utf-8"))
    except (ValueError, ParserError):
        raise BarunParseError("Barun program HTML is malformed") from None

    # A login page or an expired session must never look like an unapplied program.
    contexts = document.xpath(
        '//*[@data-module="eco" and @data-context="program" and @data-view="view"]'
    )
    if len(contexts) != 1 or not contexts[0].get("data-logged", "").isdigit():
        raise BarunParseError("Barun authenticated program context is missing")
    if int(contexts[0].get("data-logged")) <= 0:
        raise BarunParseError("Barun program session is not authenticated")

    forms = contexts[0].xpath('.//form[@id="ModuleEcoProgramTopicForm"]')
    if len(forms) != 1:
        raise BarunParseError("Barun program application form is missing")
    completion = forms[0].xpath(
        './/*[contains(concat(" ", normalize-space(@class), " "), " applicated ")]'
    )
    applied = any("".join(element.itertext()).strip() == "신청완료" for element in completion)
    if not applied:
        return ProgramApplication(applied=False, status=None)

    history = contexts[0].xpath('.//form[@id="ModuleEcoProgramMyTopicForm"]')
    if len(history) != 1:
        raise BarunParseError("Barun application history is missing")
    cells = history[0].xpath(
        './/li[contains(concat(" ", normalize-space(@class), " "), " tbody ")]'
        '/span[contains(concat(" ", normalize-space(@class), " "), " status ")]'
    )
    statuses = {"".join(cell.itertext()).strip() for cell in cells}
    if len(statuses) != 1 or "" in statuses:
        raise BarunParseError("Barun application status is missing or conflicting")
    return ProgramApplication(applied=True, status=statuses.pop())
