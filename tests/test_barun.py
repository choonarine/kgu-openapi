import json

import pytest
from curl_cffi.requests.exceptions import RequestException
from litestar.testing import TestClient
from test_service import FAKE_CREDENTIALS, fake_response, install_fake_session

from kgu_openapi import barun
from kgu_openapi.app import app
from kgu_openapi.barun_parser import BarunParseError, parse_program_application


def program_html(status: str | None = None) -> bytes:
    """Build synthetic markup with the HAR's application and history structure."""
    completion = "<p>모집중</p>"
    history = ""
    if status is not None:
        completion = '<div class="applicated"><b> 신청완료 </b></div>'
        history = f"""
        <form id="ModuleEcoProgramMyTopicForm">
          <h5>나의 신청내역</h5>
          <ul><li class="thead"><span class="status">상태</span></li>
          <li class="tbody"><span class="status">\n{status}\t</span>
            <span class="button"><button>신청취소</button></span></li></ul>
        </form>
        """
    return f"""
    <html><body>
    <div data-module="eco" data-context="program" data-view="view" data-logged="1">
      <div id="ModuleEcoProgramView">
        <p>신청완료라는 일반 설명은 신청 여부에 영향을 주지 않습니다.</p>
        {history}
        <form id="ModuleEcoProgramTopicForm"><input name="pidx" value="15269">
          <ul><li class="tbody"><span class="status">{completion}</span></li></ul>
        </form>
      </div>
    </div>
    </body></html>
    """.encode()


def login_response(payload: object) -> object:
    """Build a successful HTTP response carrying a synthetic login result."""
    response = fake_response(200, content=json.dumps(payload).encode())
    response.json = lambda: json.loads(response.content)
    return response


@pytest.mark.parametrize("status", [None, "참여승인", "승인대기", "이수완료"])
def test_application_endpoint_returns_status_and_reuses_authenticated_session(
    monkeypatch: pytest.MonkeyPatch, status: str | None
) -> None:
    """Verify the public response and credential flow without any live login."""
    created = install_fake_session(
        monkeypatch,
        barun,
        [
            fake_response(200),
            login_response({"success": True}),
            fake_response(200, content=program_html(status)),
        ],
    )

    with TestClient(app=app) as client:
        response = client.post(
            "/v1/students/barun/programs/15269/application", json=FAKE_CREDENTIALS
        )

    assert response.status_code == 200
    assert response.json() == {"applied": status is not None, "status": status}
    session, options = created[0]
    assert len(created) == 1
    assert options["timeout"] == 15
    assert session.closed
    assert [(method, url) for method, url, _ in session.calls] == [
        ("GET", "https://barun.kyonggi.ac.kr/"),
        ("POST", "https://barun.kyonggi.ac.kr/ko/process/member/login"),
        ("GET", "https://barun.kyonggi.ac.kr/ko/job/program/program/list/view/15269"),
    ]
    assert session.calls[1][2]["data"] == {
        "redirect": "",
        "email": "fake-student",
        "password": "fake-password",
    }
    assert all(options["allow_redirects"] is False for _, _, options in session.calls)


@pytest.mark.parametrize(
    ("upstream", "status_code", "code"),
    [
        (login_response({"success": False}), 400, "AUTHENTICATION_FAIL"),
        (login_response({"success": False, "code": "DISABLED_LOGIN"}), 422, "BARUN_ERROR"),
        (login_response({"success": "true"}), 422, "BARUN_ERROR"),
        (login_response([]), 422, "BARUN_ERROR"),
        (fake_response(200, content=b"not JSON"), 422, "BARUN_ERROR"),
        (fake_response(302, location="https://example.com/"), 422, "BARUN_ERROR"),
        (RequestException("synthetic-secret"), 500, "SERVER_ERROR"),
    ],
)
def test_login_failures_do_not_fetch_program_or_leak_upstream_data(
    monkeypatch: pytest.MonkeyPatch, upstream: object, status_code: int, code: str
) -> None:
    """Reject unsuccessful or unrecognized authentication before reading a program."""
    # Attach JSON decoding to the malformed JSON response as a real client would.
    if not isinstance(upstream, Exception) and not hasattr(upstream, "json"):
        upstream.json = lambda: json.loads(upstream.content)
    created = install_fake_session(monkeypatch, barun, [fake_response(200), upstream])
    with TestClient(app=app) as client:
        response = client.post(
            "/v1/students/barun/programs/15269/application", json=FAKE_CREDENTIALS
        )
    assert response.status_code == status_code
    assert response.json()["code"] == code
    assert "synthetic-secret" not in response.text
    assert len(created[0][0].calls) == 2
    assert created[0][0].closed


@pytest.mark.parametrize(
    "content",
    [
        b"",
        b'<html><form id="ModuleKguLoginForm"></form></html>',
        program_html().replace(b'data-logged="1"', b'data-logged="0"'),
        program_html().replace(b"ModuleEcoProgramTopicForm", b"UnexpectedForm"),
        program_html("참여승인").replace(b"ModuleEcoProgramMyTopicForm", b"UnexpectedForm"),
        program_html("참여승인").replace("참여승인".encode(), b" "),
    ],
)
def test_missing_or_unauthenticated_markup_never_becomes_unapplied(content: bytes) -> None:
    """Distinguish unavailable status data from a genuine unapplied program."""
    with pytest.raises(BarunParseError):
        parse_program_application(content)


@pytest.mark.parametrize("program_response", [fake_response(302), fake_response(200)])
def test_program_redirect_or_missing_markup_returns_error(
    monkeypatch: pytest.MonkeyPatch, program_response: object
) -> None:
    """Never report a missing program page as a successful application lookup."""
    install_fake_session(
        monkeypatch,
        barun,
        [fake_response(200), login_response({"success": True}), program_response],
    )
    with TestClient(app=app) as client:
        response = client.post(
            "/v1/students/barun/programs/15269/application", json=FAKE_CREDENTIALS
        )
    assert response.status_code in (422, 500)


def test_missing_credentials_do_not_start_session(monkeypatch: pytest.MonkeyPatch) -> None:
    """Validate the existing credentials contract before starting upstream work."""
    created = install_fake_session(monkeypatch, barun, [])
    with TestClient(app=app) as client:
        response = client.post(
            "/v1/students/barun/programs/15269/application", json={"studentId": "fake"}
        )
    assert response.status_code == 400
    assert created == []
