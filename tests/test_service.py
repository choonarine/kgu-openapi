import asyncio
import importlib
from dataclasses import asdict
from types import ModuleType, SimpleNamespace
from typing import Any, Self

import pytest
from litestar.testing import TestClient

FAKE_CREDENTIALS = {"studentId": "fake-student", "password": "fake-password"}
LOGIN_URL = "https://lms.kyonggi.ac.kr/login/index.php"
LOGIN_SUCCESS_PREFIX = "https://lms.kyonggi.ac.kr/login/index.php?testsession="
LOGIN_FAILURE_URL = "https://lms.kyonggi.ac.kr/login.php?errorcode=3"
MAIN_URL = "https://lms.kyonggi.ac.kr/"
PROFILE_URL = "https://lms.kyonggi.ac.kr/user/user_edit.php"

PROFILE_HTML = """
<html><body>
  <input id="id_firstname" value="Synthetic Student">
  <input id="id_phone" value="010-0000-0000">
  <input id="id_email" value="synthetic@example.com">
  <input id="id_institution" value="Synthetic College">
  <input id="id_department" value="컴퓨터공학전공">
</body></html>
""".encode()

MALFORMED_PROFILE_HTML = b"""
<html><body>
  <input id="id_firstname" value="Synthetic Student">
  <input id="id_phone" value="010-0000-0000">
  <input id="id_email" value="synthetic@example.com">
  <input id="id_institution">
  <input id="id_department" value="Synthetic Major">
</body></html>
"""


class FakeSession:
    """Provide request ordering and lifecycle behavior used by curl-cffi tests."""

    def __init__(self, responses: list[object]) -> None:
        self.responses = responses
        self.calls: list[tuple[str, str, dict[str, Any]]] = []
        self.closed = False

    async def __aenter__(self) -> Self:
        """Return this request-scoped session."""
        return self

    async def __aexit__(self, *_: object) -> None:
        """Close session when context exits."""
        await self.close()

    async def close(self) -> None:
        """Record session closure without external I/O."""
        self.closed = True

    async def post(self, url: str, **kwargs: Any) -> object:
        """Return next fake POST response."""
        return self._next("POST", url, kwargs)

    async def get(self, url: str, **kwargs: Any) -> object:
        """Return next fake GET response."""
        return self._next("GET", url, kwargs)

    def _next(self, method: str, url: str, kwargs: dict[str, Any]) -> object:
        """Record request and return or raise configured result."""
        self.calls.append((method, url, kwargs))
        result = self.responses.pop(0)
        if isinstance(result, BaseException):
            raise result
        return result


@pytest.fixture
def app_module() -> ModuleType:
    """Import public Litestar application module."""
    return importlib.import_module("kgu_api.app")


@pytest.fixture
def lms_module() -> ModuleType:
    """Import public LMS module."""
    return importlib.import_module("kgu_api.lms")


@pytest.fixture
def parser_module() -> ModuleType:
    """Import public parser module."""
    return importlib.import_module("kgu_api.parser")


def fake_response(
    status_code: int,
    *,
    location: str | None = None,
    content: bytes = b"",
) -> SimpleNamespace:
    """Build minimal curl-cffi response shape."""
    def raise_for_status() -> None:
        if status_code >= 400:
            raise RuntimeError(f"synthetic HTTP {status_code}")

    headers = {} if location is None else {"Location": location}
    return SimpleNamespace(
        status_code=status_code,
        headers=headers,
        content=content,
        raise_for_status=raise_for_status,
    )


def install_fake_session(
    monkeypatch: pytest.MonkeyPatch,
    lms_module: ModuleType,
    responses: list[object],
) -> list[tuple[FakeSession, dict[str, Any]]]:
    """Replace the LMS module's curl-cffi session binding with one fake factory."""
    created: list[tuple[FakeSession, dict[str, Any]]] = []

    def factory(**kwargs: Any) -> FakeSession:
        session = FakeSession(responses.copy())
        created.append((session, kwargs))
        return session

    monkeypatch.setattr(lms_module, "AsyncSession", factory)
    return created


def test_auth_accepts_exact_request_and_returns_compatibility_body(
    monkeypatch: pytest.MonkeyPatch,
    app_module: ModuleType,
) -> None:
    """Catch route, field-name, credential forwarding, or success-body drift."""
    calls: list[tuple[str, str]] = []

    async def fake_authenticate(student_id: str, password: str) -> None:
        calls.append((student_id, password))

    monkeypatch.setattr(app_module, "authenticate", fake_authenticate)

    with TestClient(app=app_module.app) as client:
        response = client.post("/v1/students/auth", json=FAKE_CREDENTIALS)

    assert response.status_code == 200
    assert response.json() == {"detail": "학생 인증에 성공했어요"}
    assert calls == [("fake-student", "fake-password")]


@pytest.mark.parametrize(
    "student_info",
    [
        {
            "name": "Synthetic Student",
            "phonenumber": "010-0000-0000",
            "email": "synthetic@example.com",
            "college": "Synthetic College",
            "department": "AI컴퓨터공학부",
            "major": "컴퓨터공학전공",
        },
        {
            "name": "Synthetic Student",
            "phonenumber": "010-0000-0000",
            "email": "synthetic@example.com",
            "college": "Synthetic College",
            "department": None,
            "major": None,
        },
    ],
    ids=["classified-major", "nullable-department-and-major"],
)
def test_info_returns_exact_six_key_contract_and_allows_nullable_fields(
    monkeypatch: pytest.MonkeyPatch,
    app_module: ModuleType,
    parser_module: ModuleType,
    student_info: dict[str, str | None],
) -> None:
    """Catch response-key drift or rejection of contractually nullable fields."""
    async def fake_fetch_student_info(student_id: str, password: str) -> object:
        assert (student_id, password) == ("fake-student", "fake-password")
        return parser_module.StudentInfo(**student_info)

    monkeypatch.setattr(app_module, "fetch_student_info", fake_fetch_student_info)

    with TestClient(app=app_module.app) as client:
        response = client.post("/v1/students/info", json=FAKE_CREDENTIALS)

    assert response.status_code == 200
    assert response.json() == student_info


@pytest.mark.parametrize(
    ("path", "payload"),
    [
        ("/v1/students/auth", {"studentId": "fake-student"}),
        ("/v1/students/info", {"password": "fake-password"}),
    ],
)
def test_missing_required_fields_are_rejected_before_upstream_call(
    monkeypatch: pytest.MonkeyPatch,
    app_module: ModuleType,
    path: str,
    payload: dict[str, str],
) -> None:
    """Catch request validation running after credential-bearing upstream work."""
    async def unexpected_upstream_call(*_: object, **__: object) -> None:
        raise AssertionError("upstream must not run for invalid request")

    monkeypatch.setattr(app_module, "authenticate", unexpected_upstream_call)
    monkeypatch.setattr(app_module, "fetch_student_info", unexpected_upstream_call)

    with TestClient(app=app_module.app) as client:
        response = client.post(path, json=payload)

    assert response.status_code == 400


def test_profile_fetch_reuses_one_session_and_disables_redirects(
    monkeypatch: pytest.MonkeyPatch,
    lms_module: ModuleType,
) -> None:
    """Catch cookie loss, disabled TLS, redirects, timeout drift, or wrong fixed URLs."""
    created = install_fake_session(
        monkeypatch,
        lms_module,
        [
            fake_response(303, location=f"{LOGIN_SUCCESS_PREFIX}profile-flow"),
            fake_response(200),
            fake_response(200, content=PROFILE_HTML),
        ],
    )

    result = asyncio.run(
        lms_module.fetch_student_info(FAKE_CREDENTIALS["studentId"], FAKE_CREDENTIALS["password"])
    )

    assert asdict(result) == {
        "name": "Synthetic Student",
        "phonenumber": "010-0000-0000",
        "email": "synthetic@example.com",
        "college": "Synthetic College",
        "department": "AI컴퓨터공학부",
        "major": "컴퓨터공학전공",
    }
    assert len(created) == 1
    session, session_kwargs = created[0]
    assert session_kwargs["timeout"] == 15
    assert session_kwargs.get("verify", True) is not False
    assert "User-Agent" in session_kwargs["headers"]
    assert session.closed
    assert [(method, url) for method, url, _ in session.calls] == [
        ("POST", LOGIN_URL),
        ("GET", MAIN_URL),
        ("GET", PROFILE_URL),
    ]
    assert session.calls[0][2]["data"] == {
        "username": "fake-student",
        "password": "fake-password",
    }
    assert all(call_kwargs["allow_redirects"] is False for _, _, call_kwargs in session.calls)


@pytest.mark.parametrize("session_suffix", ["auth-one", "auth-two"])
def test_authenticate_accepts_success_prefix_and_closes_verified_session(
    monkeypatch: pytest.MonkeyPatch,
    lms_module: ModuleType,
    session_suffix: str,
) -> None:
    """Catch full-URL equality, skipped verification, redirect following, or session leaks."""
    created = install_fake_session(
        monkeypatch,
        lms_module,
        [
            fake_response(303, location=f"{LOGIN_SUCCESS_PREFIX}{session_suffix}"),
            fake_response(200),
        ],
    )

    result = asyncio.run(
        lms_module.authenticate(FAKE_CREDENTIALS["studentId"], FAKE_CREDENTIALS["password"])
    )

    assert result is None
    assert len(created) == 1
    session, session_kwargs = created[0]
    assert session_kwargs["timeout"] == 15
    assert session.closed
    assert [(method, url) for method, url, _ in session.calls] == [
        ("POST", LOGIN_URL),
        ("GET", MAIN_URL),
    ]
    assert all(call_kwargs["allow_redirects"] is False for _, _, call_kwargs in session.calls)


def test_recognized_login_failure_maps_exact_public_error(
    monkeypatch: pytest.MonkeyPatch,
    app_module: ModuleType,
    lms_module: ModuleType,
) -> None:
    """Catch invalid credentials being exposed as an upstream or server failure."""
    created = install_fake_session(
        monkeypatch,
        lms_module,
        [fake_response(303, location=LOGIN_FAILURE_URL)],
    )

    with TestClient(app=app_module.app) as client:
        response = client.post("/v1/students/auth", json=FAKE_CREDENTIALS)

    assert response.status_code == 400
    assert response.json() == {
        "code": "AUTHENTICATION_FAIL",
        "detail": "학번 또는 비밀번호를 잘못 입력했어요",
    }
    assert created[0][0].closed
    assert len(created[0][0].calls) == 1


@pytest.mark.parametrize(
    "responses",
    [
        [fake_response(200, location=f"{LOGIN_SUCCESS_PREFIX}wrong-status")],
        [fake_response(303, location="https://lms.kyonggi.ac.kr/unexpected")],
        [
            fake_response(303, location=f"{LOGIN_SUCCESS_PREFIX}verify-redirect"),
            fake_response(303),
        ],
    ],
    ids=["unexpected-status", "unexpected-login-redirect", "verification-redirect"],
)
def test_unexpected_login_response_maps_lms_error(
    monkeypatch: pytest.MonkeyPatch,
    app_module: ModuleType,
    lms_module: ModuleType,
    responses: list[object],
) -> None:
    """Catch unrecognized LMS states being accepted or misclassified."""
    created = install_fake_session(monkeypatch, lms_module, responses)

    with TestClient(app=app_module.app) as client:
        response = client.post("/v1/students/auth", json=FAKE_CREDENTIALS)

    assert response.status_code == 422
    assert response.json() == {
        "code": "LMS_ERROR",
        "detail": "LMS에 문제가 발생해 요청을 처리하지 못했어요",
    }
    assert created[0][0].closed


def test_transport_failure_maps_safe_server_error(
    monkeypatch: pytest.MonkeyPatch,
    app_module: ModuleType,
    lms_module: ModuleType,
) -> None:
    """Catch raw transport details escaping through public errors."""
    created = install_fake_session(
        monkeypatch,
        lms_module,
        [RuntimeError("raw-upstream-secret")],
    )

    with TestClient(app=app_module.app) as client:
        response = client.post("/v1/students/auth", json=FAKE_CREDENTIALS)

    assert response.status_code == 500
    assert response.json() == {"code": "SERVER_ERROR", "detail": "문제가 발생했어요"}
    assert created[0][0].closed


def test_malformed_profile_maps_safe_server_error(
    monkeypatch: pytest.MonkeyPatch,
    app_module: ModuleType,
    lms_module: ModuleType,
) -> None:
    """Catch malformed profile data leaking through or bypassing HTTP error mapping."""
    created = install_fake_session(
        monkeypatch,
        lms_module,
        [
            fake_response(303, location=f"{LOGIN_SUCCESS_PREFIX}malformed-profile"),
            fake_response(200),
            fake_response(200, content=MALFORMED_PROFILE_HTML),
        ],
    )

    with TestClient(app=app_module.app) as client:
        response = client.post("/v1/students/info", json=FAKE_CREDENTIALS)

    assert response.status_code == 500
    assert response.json() == {"code": "SERVER_ERROR", "detail": "문제가 발생했어요"}
    assert created[0][0].closed


@pytest.mark.parametrize("profile_status", [404, 500], ids=["client-error", "server-error"])
def test_profile_http_error_maps_safe_server_error(
    monkeypatch: pytest.MonkeyPatch,
    app_module: ModuleType,
    lms_module: ModuleType,
    profile_status: int,
) -> None:
    """Catch HTTP error pages with valid-looking profile fields being trusted as student data."""
    created = install_fake_session(
        monkeypatch,
        lms_module,
        [
            fake_response(303, location=f"{LOGIN_SUCCESS_PREFIX}profile-http-error"),
            fake_response(200),
            fake_response(profile_status, content=PROFILE_HTML),
        ],
    )

    with TestClient(app=app_module.app) as client:
        response = client.post("/v1/students/info", json=FAKE_CREDENTIALS)

    assert response.status_code == 500
    assert response.json() == {"code": "SERVER_ERROR", "detail": "문제가 발생했어요"}
    assert created[0][0].closed


@pytest.mark.parametrize(
    ("lms_value", "department", "major"),
    [
        ("컴퓨터공학전공", "AI컴퓨터공학부", "컴퓨터공학전공"),
        ("AI컴퓨터공학부", "AI컴퓨터공학부", None),
        ("Synthetic Major", None, "Synthetic Major"),
    ],
    ids=["mapped-major", "direct-department", "unknown-major"],
)
def test_parser_extracts_complete_profile_and_classifies_major(
    parser_module: ModuleType,
    lms_value: str,
    department: str | None,
    major: str | None,
) -> None:
    """Catch profile input-ID drift or loss of department classification shapes."""
    profile_html = PROFILE_HTML.replace(
        "컴퓨터공학전공".encode(),
        lms_value.encode(),
    )

    assert asdict(parser_module.parse_student_info(profile_html)) == {
        "name": "Synthetic Student",
        "phonenumber": "010-0000-0000",
        "email": "synthetic@example.com",
        "college": "Synthetic College",
        "department": department,
        "major": major,
    }


def test_parser_fails_closed_when_required_profile_value_is_missing(
    parser_module: ModuleType,
) -> None:
    """Catch partial identity data being returned from malformed LMS HTML."""
    with pytest.raises((KeyError, ValueError)):
        parser_module.parse_student_info(MALFORMED_PROFILE_HTML)
