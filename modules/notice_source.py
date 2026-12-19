# ///////////////////////////////////////////////////////////////
#
# 공고 데이터 출처
#
#   load()                         (공고 리스트, 출처 설명). 맞춤 추천(recommender.py)이 여기서 후보를 가져간다.
#   load_notices()                 공고 리스트만
#   search_notices(query, profile) 공고 안에서 단어로 찾기 (웹 검색을 못 쓸 때 대신 쓴다)
#
# agent-kit 이 수집한 실제 공고(키트의 data/index.json)가 있으면 그것을 쓴다(읽는 일은 kit_index.py).
# 없거나 읽을 수 없으면 sample_results.json 의 예시 공고(가짜)를 쓰고, 화면에 예시라고 표시한다.
# 출처 설명(dict): kind 가 "kit" 이면 실제 공고, "sample" 이면 예시 공고(reason 에 이유).
#
# 공통 규칙
# - 백그라운드 스레드에서 호출된다. 여기서 화면 위젯을 건드리면 안 된다.
# - 오래 걸려도 된다(화면은 로딩 표시를 유지한다). 실패하면 예외를 던지면 된다.
# - 마감 지난 공고를 걸러낼 필요는 없다. 화면이 "제외된 공고"로 따로 모은다.
# - 돌려줄 값: dict 의 리스트. 각 dict 의 키
#     id         공고를 구별하는 값 (없으면 url, 그것도 없으면 제목을 쓴다)
#     title      공고 제목 (필수)
#     organizer  주최
#     deadline   마감일 "YYYY-MM-DD" (없으면 "마감일 미정"으로 표시)
#     summary    한 줄 요약
#     url        원문 주소 (http/https)
#     tags       분야 태그 리스트 (선택)
#     campus     대상 캠퍼스 리스트 (선택. 없으면 전체)
#     posted     게시일 "YYYY-MM-DD" (선택. 실제 공고에만 있다)
#     closed     True 면 게시판이 제목에 '종료'·'마감'이라고 표시한 공고 (선택. 마감일이 남았어도 마감으로 본다)
#     text       낱말을 찾아볼 글: 제목·요약·대상·혜택을 줄이지 않고 이은 것 (선택. 화면에는 안 보인다. relevance.py 가 쓴다)
#     board      공고가 올라온 게시판 이름 (선택. 실제 공고에만 있다)
#   추천 판단에 쓰는 항목 (agent-kit 의 schema.json 과 같은 이름. 확인되지 않은 것은 null)
#     eligibility 참가 대상·자격 / schedule 일정 / benefit 혜택 /
#     team individual|team|both|unknown / apply 신청 방법 / contact 문의처
#
# ///////////////////////////////////////////////////////////////

import json
import os
from datetime import date, datetime

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SAMPLE_RESULTS_PATH = os.path.join(BASE_DIR, "sample_results.json")


def load():
    """(공고 리스트, 출처 설명). 키트가 수집한 실제 공고가 있으면 그것을, 없으면 예시 공고를 준다."""
    from . import kit_index  # kit_index 가 이 파일의 함수를 쓰므로, 서로 물리지 않게 여기서 불러온다
    try:
        return kit_index.load()
    except kit_index.KitIndexUnavailable as e:
        reason = str(e)
    with open(SAMPLE_RESULTS_PATH, encoding="utf-8") as f:
        items = json.load(f)["items"]
    return items, {"kind": "sample", "count": len(items), "reason": reason}


def load_notices():
    return load()[0]


def search_notices(query, profile):
    """자유 검색. 제목·요약·주최·태그에 검색어 단어가 하나라도 들어간 공고를 찾는다."""
    words = [w.lower() for w in query.split() if w]
    results = []
    for item in load_notices():
        text = " ".join([
            item.get("title", ""), item.get("summary", ""),
            item.get("organizer", ""), " ".join(item.get("tags", [])),
        ]).lower()
        score = sum(1 for w in words if w in text)
        if score:
            results.append((score, item))
    results.sort(key=lambda p: -p[0])
    return [item for _, item in results]


# HELPERS (화면 쪽에서 쓰는 공통 계산)
# ///////////////////////////////////////////////////////////////
def notice_id(item):
    return str(item.get("id") or item.get("url") or item.get("title") or "")


def parse_date(text):
    try:
        return datetime.strptime(str(text), "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return None


def days_left(item, today=None):
    """마감까지 남은 일수. 마감일이 없으면 None, 지났으면 음수.
    게시판이 종료라고 표시한 공고(closed)는 마감일이 남았거나 없어도 지난 것(-1)으로 본다."""
    deadline = parse_date(item.get("deadline"))
    left = None if deadline is None else (deadline - (today or date.today())).days
    if item.get("closed"):
        return -1 if left is None else min(left, -1)
    return left


def exclusion_reason(item):
    """이 공고를 추천에서 뺀 이유. 빼지 않았으면 빈 글.
    skip_why: 추천 단계(recommender.py)가 붙인 이유. 마감 지난 공고는 그 표시가 없어도 뺀다."""
    if item.get("skip_why"):
        return str(item["skip_why"])
    if (days_left(item) or 0) >= 0:
        return ""
    deadline = parse_date(item.get("deadline"))
    if item.get("closed") and (deadline is None or deadline >= date.today()):
        return "게시판에 종료로 표시된 공고예요."
    return "접수 마감이 지났어요."


def split_recommended(items):
    """추천 결과를 (추천 목록, 제외 목록)으로 나눈다. 순서는 받은 그대로(적합도 높은 순)."""
    picks = [i for i in items if not exclusion_reason(i)]
    excluded = [i for i in items if exclusion_reason(i)]
    return picks, excluded


def split_by_deadline(items):
    """(진행 중 목록, 마감 지난 목록). 진행 중은 마감 임박 순, 마감일 미정은 맨 뒤."""
    active, expired = [], []
    for item in items:
        d = days_left(item)
        (expired if d is not None and d < 0 else active).append(item)
    active.sort(key=lambda i: (days_left(i) is None, days_left(i) or 0))
    expired.sort(key=lambda i: -days_left(i))
    return active, expired
