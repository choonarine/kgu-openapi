from curl_cffi.requests import AsyncSession

from kgu_openapi.parser import ProfileParseError, StudentInfo, parse_student_info

LOGIN_URL = "https://lms.kyonggi.ac.kr/login/index.php"
LOGIN_SUCCESS_PREFIX = "https://lms.kyonggi.ac.kr/login/index.php?testsession="
LOGIN_FAILURE_URL = "https://lms.kyonggi.ac.kr/login.php?errorcode=3"
MAIN_URL = "https://lms.kyonggi.ac.kr/"
PROFILE_URL = "https://lms.kyonggi.ac.kr/user/user_edit.php"

# TODO: should I replace UA fetch feature to static UA?
UA_URL = "https://jnrbsn.github.io/user-agents/user-agents.json"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
}

TIMEOUT_SECONDS = 15


class AuthenticationError(Exception):
    """Indicate that LMS credentials were rejected."""


class LMSResponseError(Exception):
    """Indicate that LMS returned an unrecognized authentication state."""


class LMSRequestError(Exception):
    """Indicate that an LMS request failed unexpectedly."""


async def _login(session: AsyncSession, student_id: str, password: str) -> None:
    """Authenticate and verify one request-scoped LMS session."""
    response = await session.post(
        LOGIN_URL,
        data={"username": student_id, "password": password},
        allow_redirects=False,
    )
    if response.status_code != 303:
        raise LMSResponseError

    location = response.headers.get("Location", "")
    if location == LOGIN_FAILURE_URL:
        raise AuthenticationError
    if not location.startswith(LOGIN_SUCCESS_PREFIX):
        raise LMSResponseError

    verification = await session.get(MAIN_URL, allow_redirects=False)
    if verification.status_code == 303:
        raise LMSResponseError


async def authenticate(student_id: str, password: str) -> None:
    """Verify LMS credentials without retaining session state."""
    try:
        async with AsyncSession(timeout=TIMEOUT_SECONDS, headers=HEADERS) as session:
            await _login(session, student_id, password)
    except (AuthenticationError, LMSResponseError):
        raise
    except Exception:  # noqa: BLE001 - convert every client failure to a safe category
        raise LMSRequestError from None


async def fetch_student_info(student_id: str, password: str) -> StudentInfo:
    """Authenticate and return the current LMS student profile."""
    try:
        async with AsyncSession(timeout=TIMEOUT_SECONDS, headers=HEADERS) as session:
            await _login(session, student_id, password)
            response = await session.get(PROFILE_URL, allow_redirects=False)
            if response.status_code == 303:
                raise LMSResponseError
            response.raise_for_status()
            return parse_student_info(response.content)
    except (AuthenticationError, LMSResponseError, ProfileParseError):
        raise
    except Exception:  # noqa: BLE001 - convert every client failure to a safe category
        raise LMSRequestError from None
