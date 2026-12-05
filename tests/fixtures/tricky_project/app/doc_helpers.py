"""문서 도우미.

예시 문서에 create_engine( 과 sessionmaker( 가 글자로만 나옵니다.
"""

EXAMPLE = "engine = create_engine('sqlite://')"  # 문자열일 뿐


def render(text):
    return text.strip()
