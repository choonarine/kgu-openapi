from dataclasses import dataclass
from email.errors import HeaderParseError
from email.headerregistry import Address

from lxml import html
from lxml.etree import ParserError


class IntegrationParseError(ValueError):
    """Indicate that cloud integration data cannot be parsed safely."""


@dataclass(frozen=True, slots=True)
class IntegrationInfo:
    """Represent the student's Google and Microsoft account addresses."""

    google: str | None
    microsoft: str | None


def _service_email(document: html.HtmlElement, ids: tuple[str, ...], label: str) -> str:
    """Extract one unambiguous address from the service's known elements."""
    addresses: set[str] = set()
    for element_id in ids:
        for element in document.xpath("//*[@id=$element_id]", element_id=element_id):
            title = element.get("title", "").strip()
            prefix = f"{label}:"
            if not title.startswith(prefix):
                raise IntegrationParseError("Cloud service label is malformed")
            value = title[len(prefix) :].strip()
            try:
                address = Address(addr_spec=value)
            except (ValueError, HeaderParseError):
                raise IntegrationParseError("Cloud service address is malformed") from None
            if (
                not address.username
                or not address.domain
                or address.addr_spec != value
                or any(character.isspace() for character in value)
            ):
                raise IntegrationParseError("Cloud service address is malformed")
            addresses.add(value)
    if len(addresses) != 1:
        # Missing elements alone do not prove that an account is unlinked.
        raise IntegrationParseError("Cloud service address is missing or conflicting")
    return addresses.pop()


def parse_integration_info(payload: object) -> IntegrationInfo:
    """Parse appState JSON and the HTML embedded in its html field."""
    if not isinstance(payload, dict) or payload.get("state") is not True:
        raise IntegrationParseError("Cloud app state is malformed")
    content = payload.get("html")
    if not isinstance(content, str) or not content.strip():
        raise IntegrationParseError("Cloud service HTML is missing")
    try:
        document = html.fromstring(content)
    except (ValueError, ParserError):
        raise IntegrationParseError("Cloud service HTML is malformed") from None
    return IntegrationInfo(
        google=_service_email(document, ("app-gmail", "app-googledrive"), "Google Workspace ID"),
        microsoft=_service_email(document, ("app-onedrive", "app-o365app"), "Microsoft 365 ID"),
    )
