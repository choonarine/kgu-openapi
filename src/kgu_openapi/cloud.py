from urllib.parse import urljoin, urlsplit

from curl_cffi.requests import AsyncSession
from curl_cffi.requests.exceptions import RequestException
from lxml import html
from lxml.etree import ParserError

from kgu_openapi.integration_parser import (
    IntegrationInfo,
    IntegrationParseError,
    parse_integration_info,
)
from kgu_openapi.lms import AuthenticationError

BASE_URL = "https://cloud.kyonggi.ac.kr"
LOGIN_PAGE_URL = f"{BASE_URL}/t/kyonggi.ac.kr"
LOGIN_URL = f"{BASE_URL}/auth/login"
APP_STATE_URL = f"{BASE_URL}/appState"
TIMEOUT_SECONDS = 15
MAX_LOGIN_REDIRECTS = 3
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
}
LOGIN_FIELDS = ("_csrf", "loginDomain", "SAMLRequest", "RelayState", "requestId", "referer")


class CloudResponseError(Exception):
    """Indicate an unrecognized cloud authentication or application state."""


class CloudRequestError(Exception):
    """Indicate a cloud transport or HTTP failure."""


def _document(content: bytes) -> html.HtmlElement:
    """Read cloud HTML without including upstream content in errors."""
    try:
        return html.fromstring(content, parser=html.HTMLParser(encoding="utf-8"))
    except (ValueError, ParserError):
        raise CloudResponseError from None


def _login_fields(document: html.HtmlElement) -> dict[str, str]:
    """Read fresh hidden fields from the expected cloud login form."""
    forms = document.xpath('//form[@action="/auth/login"]')
    if len(forms) != 1 or forms[0].get("method", "").upper() != "POST":
        raise CloudResponseError
    fields: dict[str, str] = {}
    for name in LOGIN_FIELDS:
        inputs = forms[0].xpath(".//input[@name=$name]", name=name)
        if len(inputs) != 1:
            raise CloudResponseError
        fields[name] = inputs[0].get("value", "")
    if not fields["_csrf"] or fields["loginDomain"] != "kyonggi.ac.kr":
        raise CloudResponseError
    return fields


def _redirect_url(location: str) -> str:
    """Allow login redirects only to known pages on the cloud origin."""
    target = urljoin(f"{BASE_URL}/", location)
    parsed = urlsplit(target)
    if (
        not location
        or parsed.scheme != "https"
        or parsed.netloc != "cloud.kyonggi.ac.kr"
        or parsed.path not in ("/", "/t/kyonggi.ac.kr")
        or parsed.query
        or parsed.fragment
    ):
        raise CloudResponseError
    return target


async def _login(session: AsyncSession, student_id: str, password: str) -> None:
    """Authenticate a request-scoped cloud session using its own CSRF token."""
    page = await session.get(LOGIN_PAGE_URL, allow_redirects=False)
    page.raise_for_status()
    if page.status_code != 200:
        raise CloudResponseError
    fields = _login_fields(_document(page.content))
    fields.update(userid=student_id, password=password)
    response = await session.post(LOGIN_URL, data=fields, allow_redirects=False)
    response.raise_for_status()
    if response.status_code != 302:
        raise CloudResponseError

    for _ in range(MAX_LOGIN_REDIRECTS):
        target = _redirect_url(response.headers.get("Location", ""))
        response = await session.get(target, allow_redirects=False)
        response.raise_for_status()
        if response.status_code == 302:
            continue
        if response.status_code != 200:
            raise CloudResponseError
        document = _document(response.content)
        if document.xpath('//form[@action="/auth/login"]'):
            # The HAR's rejected login returns the login form plus this warning.
            warnings = document.xpath(
                '//*[@id="alertMsg" and '
                'contains(concat(" ", normalize-space(@class), " "), " alert-warning ")]'
            )
            if any("".join(warning.itertext()).strip() for warning in warnings):
                raise AuthenticationError
            raise CloudResponseError
        if target != f"{BASE_URL}/":
            raise CloudResponseError
        return
    raise CloudResponseError


async def fetch_integration_info(student_id: str, password: str) -> IntegrationInfo:
    """Log into the cloud portal and return service account email addresses."""
    try:
        async with AsyncSession(timeout=TIMEOUT_SECONDS, headers=HEADERS) as session:
            await _login(session, student_id, password)
            response = await session.get(
                APP_STATE_URL,
                headers={"Accept": "application/json", "Cache-Control": "no-cache"},
                allow_redirects=False,
            )
            response.raise_for_status()
            if response.status_code != 200:
                raise CloudResponseError
            try:
                payload = response.json()
            except ValueError:
                raise IntegrationParseError("Cloud app state is not JSON") from None
            if isinstance(payload, dict) and payload.get("state") is False:
                raise CloudResponseError
            return parse_integration_info(payload)
    except RequestException:
        raise CloudRequestError from None
