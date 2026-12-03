from dataclasses import dataclass

from litestar import Litestar, Request, Response, post
from litestar.openapi import OpenAPIConfig
from litestar.params import FromPath

from kgu_openapi.barun import BarunRequestError, BarunResponseError, fetch_program_application
from kgu_openapi.barun_parser import BarunParseError, ProgramApplication
from kgu_openapi.cloud import CloudRequestError, CloudResponseError, fetch_integration_info
from kgu_openapi.integration_parser import IntegrationInfo, IntegrationParseError
from kgu_openapi.lms import (
    AuthenticationError,
    LMSRequestError,
    LMSResponseError,
    authenticate,
    fetch_student_info,
)
from kgu_openapi.parser import ProfileParseError, StudentInfo


@dataclass(slots=True)
class Credentials:
    """Represent credentials accepted by student endpoints."""

    studentId: str
    password: str


@dataclass(frozen=True, slots=True)
class MessageResponse:
    """Represent a public success message."""

    detail: str


def _authentication_error(
    _request: Request, _exception: AuthenticationError
) -> Response[dict[str, str]]:
    """Map rejected credentials to the compatible public error."""
    return Response(
        {"code": "AUTHENTICATION_FAIL", "detail": "학번 또는 비밀번호를 잘못 입력했어요."},
        status_code=400,
    )


def _lms_error(_request: Request, _exception: LMSResponseError) -> Response[dict[str, str]]:
    """Map unrecognized LMS states to the compatible public error."""
    return Response(
        {"code": "LMS_ERROR", "detail": "서버에 문제가 발생해 요청을 처리하지 못했어요."},
        status_code=422,
    )


def _cloud_error(_request: Request, _exception: CloudResponseError) -> Response[dict[str, str]]:
    """Map unrecognized cloud states without exposing upstream content."""
    return Response(
        {"code": "CLOUD_ERROR", "detail": "서버에 문제가 발생해 요청을 처리하지 못했어요."},
        status_code=422,
    )


def _server_error(
    _request: Request,
    _exception: (
        LMSRequestError
        | ProfileParseError
        | CloudRequestError
        | IntegrationParseError
        | BarunRequestError
        | BarunParseError
    ),
) -> Response[dict[str, str]]:
    """Map upstream and parsing failures without exposing sensitive details."""
    return Response(
        {
            "code": "SERVER_ERROR",
            "detail": "알 수 없는 문제가 발생했어요. 관리자에게 문의해 주세요.",
        },
        status_code=500,
    )


def _barun_error(_request: Request, _exception: BarunResponseError) -> Response[dict[str, str]]:
    """Map unrecognized Barun states without exposing upstream content."""
    return Response(
        {"code": "BARUN_ERROR", "detail": "서버에 문제가 발생해 요청을 처리하지 못했어요."},
        status_code=422,
    )


@post("/v1/students/auth", description="경기대 학생 계정 인증", status_code=200)
async def authenticate_student(data: Credentials) -> MessageResponse:
    """Authenticate a student against the LMS."""
    await authenticate(data.studentId, data.password)
    return MessageResponse(detail="학생 인증 성공")


@post(
    "/v1/students/info",
    description="경기대 학생 기본 정보 조회 (이름, 전화번호, 전공)",
    status_code=200,
)
async def get_student_info(data: Credentials) -> StudentInfo:
    """Return LMS profile information for an authenticated student."""
    return await fetch_student_info(data.studentId, data.password)


@post(
    "/v1/students/info/integration",
    description="경기대 학생 클라우드 연동 정보 조회 (Google, Microsoft 이메일)",
    status_code=200,
)
async def get_student_integration_info(data: Credentials) -> IntegrationInfo:
    """Return cloud service email addresses for an authenticated student."""
    return await fetch_integration_info(data.studentId, data.password)


@post(
    "/v1/students/barun/programs/{programId:int}/application",
    description="경기대 바른시스템 프로그램 신청 여부 및 상태 조회",
    status_code=200,
)
async def get_student_program_application(
    data: Credentials, programId: FromPath[int]
) -> ProgramApplication:
    """Return whether the student applied and the original Barun status text."""
    return await fetch_program_application(data.studentId, data.password, programId)


app = Litestar(
    route_handlers=[
        authenticate_student,
        get_student_info,
        get_student_integration_info,
        get_student_program_application,
    ],
    openapi_config=OpenAPIConfig(
        title="KGU OpenAPI",
        version="1.0.0",
    ),
    exception_handlers={
        AuthenticationError: _authentication_error,
        LMSResponseError: _lms_error,
        LMSRequestError: _server_error,
        ProfileParseError: _server_error,
        CloudResponseError: _cloud_error,
        CloudRequestError: _server_error,
        IntegrationParseError: _server_error,
        BarunResponseError: _barun_error,
        BarunRequestError: _server_error,
        BarunParseError: _server_error,
    },
)
