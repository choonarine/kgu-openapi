from curl_cffi.requests import AsyncSession
from curl_cffi.requests.exceptions import RequestException

from kgu_openapi.barun_parser import ProgramApplication, parse_program_application
from kgu_openapi.lms import AuthenticationError

BASE_URL = "https://barun.kyonggi.ac.kr"
MAIN_URL = f"{BASE_URL}/"
LOGIN_URL = f"{BASE_URL}/ko/process/member/login"
PROGRAM_URL = f"{BASE_URL}/ko/job/program/program/list/view"
TIMEOUT_SECONDS = 15
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
}


class BarunResponseError(Exception):
    """Indicate an unrecognized Barun authentication or application state."""


class BarunRequestError(Exception):
    """Indicate a Barun transport or HTTP failure."""


async def _login(session: AsyncSession, student_id: str, password: str) -> None:
    """Initialize and authenticate one request-scoped Barun session."""
    page = await session.get(MAIN_URL, allow_redirects=False)
    page.raise_for_status()
    if page.status_code != 200:
        raise BarunResponseError

    response = await session.post(
        LOGIN_URL,
        data={"redirect": "", "email": student_id, "password": password},
        headers={"Accept": "application/json", "Referer": MAIN_URL},
        allow_redirects=False,
    )
    response.raise_for_status()
    if response.status_code != 200:
        raise BarunResponseError
    try:
        payload = response.json()
    except ValueError:
        raise BarunResponseError from None
    if not isinstance(payload, dict):
        raise BarunResponseError
    if payload.get("success") is False:
        if payload.get("code"):
            raise BarunResponseError
        raise AuthenticationError
    if payload.get("success") is not True:
        raise BarunResponseError


async def fetch_program_application(
    student_id: str, password: str, program_id: int
) -> ProgramApplication:
    """Log into Barun and return the student's application for a program."""
    try:
        async with AsyncSession(timeout=TIMEOUT_SECONDS, headers=HEADERS) as session:
            await _login(session, student_id, password)
            response = await session.get(f"{PROGRAM_URL}/{program_id}", allow_redirects=False)
            response.raise_for_status()
            if response.status_code != 200:
                raise BarunResponseError
            return parse_program_application(response.content)
    except RequestException:
        raise BarunRequestError from None
