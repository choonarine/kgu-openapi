from dataclasses import dataclass

from lxml import etree, html


class ProfileParseError(ValueError):
    """Indicate that an LMS profile cannot be parsed safely."""


@dataclass(frozen=True, slots=True)
class StudentInfo:
    """Represent student identity fields returned by the LMS."""

    name: str
    phonenumber: str
    email: str
    college: str
    department: str | None
    major: str | None


DEPARTMENT_GROUPS = {
    "글로벌어문학부": {
        "독어독문전공",
        "프랑스어문전공",
        "일어일문전공",
        "중어중문전공",
        "러시아어문전공",
    },
    "디자인비즈학부": {
        "시각정보디자인전공",
        "산업디자인전공",
        "장신구금속디자인전공",
    },
    "Fine Arts학부": {"한국화전공", "서양화전공", "미술경영전공", "서예전공"},
    "스포츠과학부": {"스포츠건강과학전공", "스포츠레저산업전공"},
    "공공안전학부": {"범죄교정심리학전공", "경찰행정학전공"},
    "휴먼서비스학부": {"사회복지학전공", "청소년학전공"},
    "공공인재학부": {"행정학전공", "정치외교학전공"},
    "경제학부": {"경제학전공", "응용통계학전공", "지식재산학전공"},
    "경영학부": {"경영학전공", "회계세무학전공"},
    "AI컴퓨터공학부": {
        "컴퓨터공학전공",
        "인공지능전공",
        "SW안전보안전공",
        "모빌리티SW전공",

        # NOTE: 26학번부터는 트랙 제도로 변경되어 정시를 제외하고는 제공되지 않음
        # 물론 `_classify_major` 함수에서 None으로 보내주긴 하는데 그래도 명시하는 것이 좋을 것 같아 이렇게 함
        None
    },
    "바이오융합학부": {"생명과학전공", "식품생물공학전공"},
    "전자공학부": {"나노·반도체전공", "정보통신시스템전공"},
    "신소재화학공학부": {"신소재공학전공", "화학공학전공"},
    "스마트시티공학부": {"건축공학전공", "도시·교통공학전공"},
    "호텔외식경영학부": {"호텔경영전공", "외식·조리전공"},
}


def _classify_major(value: str) -> tuple[str | None, str | None]:
    """Classify an LMS department field into department and major."""
    if value.endswith("학부"):
        return value, None
    for department, majors in DEPARTMENT_GROUPS.items():
        if value in majors:
            return department, value
    return None, value


def parse_student_info(content: bytes) -> StudentInfo:
    """Parse required student profile fields from LMS HTML."""
    try:
        document = html.fromstring(content, parser=html.HTMLParser(encoding="utf-8"))
        name = document.get_element_by_id("id_firstname").attrib["value"]
        phonenumber = document.get_element_by_id("id_phone").attrib["value"]
        email = document.get_element_by_id("id_email").attrib["value"]
        college = document.get_element_by_id("id_institution").attrib["value"]
        department, major = _classify_major(
            document.get_element_by_id("id_department").attrib["value"]
        )
    except (KeyError, TypeError, ValueError, etree.ParserError):
        raise ProfileParseError("LMS profile is malformed") from None

    return StudentInfo(name, phonenumber, email, college, department, major)
