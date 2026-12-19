# ///////////////////////////////////////////////////////////////
#
# agent-kit 이 수집한 실제 공고 읽기: 키트의 data/index.json → 이 앱의 공고 형식
#
# index.json 은 키트 06단계가 만드는 파일이고 공개 정보만 담는다(공고 목록, 추출 항목, 검색용 벡터).
# 이 앱은 그 파일을 읽기만 한다. 위치는 키트 kit.yaml 의 paths.index 를 따른다.
#
# 읽을 수 있는 모양 (키트 01단계 수집 항목 + schema.json 추출 항목)
#   파일 전체   공고 리스트, 또는 공고 리스트를 담은 객체 ({"items": [...]} 처럼)
#   공고 하나   id, source, url, title, posted, body_text, image_only, duplicate_of
#               + host, eligibility, deadline, schedule, benefit, team, apply, contact
#               (추출 항목은 공고 바로 아래에 있어도 되고 "fields" 같은 묶음 안에 있어도 된다)
#   검색용 벡터는 아직 쓰지 않는다(임베딩 모델이 정해지지 않았다). 대신 글자로 관심 분야를 맞춘다.
#
# 백그라운드 스레드에서 호출된다. 여기서 화면 위젯을 건드리면 안 된다.
#
# ///////////////////////////////////////////////////////////////

import json
import re
from datetime import date

try:
    import yaml
except ImportError:  # PyYAML 이 없으면 키트 설정을 읽지 못하므로 기본 위치만 본다
    yaml = None

from . import web_answer
from .notice_source import days_left, parse_date

DEFAULT_INDEX = "data/index.json"
KIT_FIELDS = ("host", "eligibility", "deadline", "schedule", "benefit", "team", "apply", "contact")
SUMMARY_CHARS = 110        # 본문 앞부분을 한 줄 요약으로 쓸 때의 길이
TEXT_CHARS = 2000          # 낱말을 찾아볼 글(text)의 최대 길이 (저장한 공고 파일이 커지지 않게)
KEEP_EXPIRED_DAYS = 30     # 마감이 지난 지 이보다 오래된 공고는 읽지 않는다
STALE_DAYS = 90            # 마감일을 모르는 공고는 올라온 지 이 날수까지만 보여 준다
IMAGE_ONLY_TEXT = "본문이 포스터 이미지나 첨부파일뿐이라 내용을 읽지 못했어요. 원문에서 확인해 주세요."
EMPTY_WORDS = {"", "null", "none"}

# 관심 분야('내 프로필'의 태그) → 공고 글에 이 낱말이 있으면 그 분야로 본다.
# 예시 공고에는 tags 가 적혀 있지만 실제 공고에는 없어서 글자로 찾는다. 영문 약어는 낱말 단위로만 맞춘다.
TAG_KEYWORDS = {
    "공모전": ["공모전", "경진대회", "대회", "콘테스트", "챌린지", "해커톤"],
    "대외활동": ["대외활동", "서포터즈", "기자단", "홍보대사", "동아리", "캠프", "멘토링"],
    "봉사": ["봉사", "재능기부", "나눔"],
    "창업": ["창업", "스타트업", "기업가정신", "사업화", "아이디어톤"],
    "IT·SW": ["SW", "소프트웨어", "AI", "인공지능", "코딩", "프로그래밍", "해커톤", "데이터", "IT", "ICT", "알고리즘"],
    "디자인": ["디자인", "UX", "UI", "일러스트", "캐릭터", "로고", "영상"],
    "마케팅": ["마케팅", "광고", "브랜딩", "홍보대사", "SNS", "콘텐츠"],
    "환경": ["환경", "탄소", "기후", "ESG", "에너지"],
    "지역사회": ["지역사회", "지역혁신", "지역 문제", "지역문제", "지역 연계", "지역연계", "지자체", "마을", "리빙랩", "로컬"],
    "해외연수": ["해외", "교환학생", "어학연수", "글로벌", "국제교류", "파견"],
    "장학금": ["장학"],
    "취업·인턴": ["취업", "인턴", "채용", "현장실습", "직무", "잡페어", "진로"],
}


def _pattern(words):
    parts = [rf"(?<![A-Za-z]){re.escape(w)}(?![A-Za-z])" if w.isascii() else re.escape(w) for w in words]
    return re.compile("|".join(parts))


_TAG_PATTERNS = {tag: _pattern(words) for tag, words in TAG_KEYWORDS.items()}
_LOOSE_DATE = re.compile(r"^\s*(\d{4})\s*[./-]\s*(\d{1,2})\s*[./-]\s*(\d{1,2})")
# 게시판이 접수를 끝낸 공고의 제목 앞에 붙이는 표시. 예: "(종료)[모집] …", "[마감] …"
_CLOSED_TITLE = re.compile(r"^\s*[\(\[<【]\s*(?:(?:모집|접수|신청)\s*)?(?:종료|마감)\s*[\)\]>】]")


class KitIndexUnavailable(RuntimeError):
    """키트가 수집한 공고를 읽을 수 없음. 메시지가 사용자에게 보여 줄 이유다."""


def load(today=None):
    """(공고 리스트, 출처 설명 dict). 읽을 수 없으면 KitIndexUnavailable.

    출처 설명: kind "kit", count(읽은 공고 수), total(파일에 있던 수), old(오래돼서 뺀 수),
              duplicates(중복이라 뺀 수), built(목록 파일을 만든 날 "YYYY-MM-DD"), path
    """
    today = today or date.today()
    kit_dir = web_answer.find_kit_dir()
    if kit_dir is None:
        raise KitIndexUnavailable("agent-kit 폴더를 찾지 못했어요.")
    kit = _yaml(kit_dir / "kit.yaml")
    relative = str((kit.get("paths") or {}).get("index") or DEFAULT_INDEX)
    path = kit_dir / relative
    if not path.is_file():
        raise KitIndexUnavailable(f"키트에 수집한 공고 목록({relative})이 아직 없어요.")
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        raise KitIndexUnavailable(f"키트의 공고 목록({relative})을 읽지 못했어요. 파일 형식이 올바르지 않아요.")

    domain = _yaml(kit_dir / "domains" / str(kit.get("domain", "")) / "domain.yaml")
    sources = {str(s.get("id")): str(s.get("name") or "") for s in domain.get("sources") or [] if isinstance(s, dict)}

    docs = _documents(data)
    items, old, duplicates = [], 0, 0
    for doc in docs:
        if doc.get("duplicate_of"):   # 같은 공고가 여러 게시판에 올라온 것. 01단계가 표시해 둔다
            duplicates += 1
            continue
        item = _to_notice(doc, sources)
        if item is None:
            continue
        if _too_old(item, today):
            old += 1
            continue
        items.append(item)
    if not items and not old:
        raise KitIndexUnavailable(f"키트의 공고 목록({relative})에 읽을 수 있는 공고가 없어요.")
    built = date.fromtimestamp(path.stat().st_mtime).isoformat()
    return items, {"kind": "kit", "count": len(items), "total": len(docs), "old": old,
                   "duplicates": duplicates, "built": built, "path": str(path)}


def _yaml(path):
    if yaml is None or not path.is_file():
        return {}
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError):
        return {}
    return data if isinstance(data, dict) else {}


def _documents(data):
    """파일 전체에서 공고 리스트를 찾는다: 리스트 그대로이거나, 객체 안의 첫 번째 '객체들의 리스트'."""
    if isinstance(data, dict):
        data = next((v for v in data.values() if isinstance(v, list) and any(isinstance(d, dict) for d in v)), [])
    return [d for d in data if isinstance(d, dict)] if isinstance(data, list) else []


def _text(value):
    """한 줄 글자로. 비어 있으면 빈 글."""
    if isinstance(value, (list, tuple)):
        value = ", ".join(str(v) for v in value if v is not None)
    text = "" if value is None or isinstance(value, (dict, bool)) else " ".join(str(value).split())
    return "" if text.lower() in EMPTY_WORDS else text


def _field(doc, name):
    """추출 항목 하나. 공고 바로 아래에 없으면 한 단계 안쪽 묶음에서 찾는다. 없으면 None(지어내지 않는다)."""
    if name in doc:
        value = doc[name]
    else:
        value = next((v[name] for v in doc.values() if isinstance(v, dict) and name in v), None)
    return _text(value) or None


def _flag(doc, name):
    """true/false 표시 하나 (공고 바로 아래 또는 한 단계 안쪽 묶음)"""
    if name in doc:
        return doc[name] is True
    return any(v.get(name) is True for v in doc.values() if isinstance(v, dict))


def _date_text(value):
    """날짜를 "YYYY-MM-DD"로. "2026.12.31" 같은 표기도 받는다. 날짜가 아니면 None."""
    match = _LOOSE_DATE.match(str(value or ""))
    if not match:
        return None
    text = "{:04d}-{:02d}-{:02d}".format(*map(int, match.groups()))
    return text if parse_date(text) else None


def _shorten(text, limit):
    return text if len(text) <= limit else text[:limit].rstrip() + "…"


def _to_notice(doc, sources):
    """키트의 공고 하나를 이 앱의 공고 형식(notice_source.py 머리말 참고)으로. 제목이 없으면 None."""
    title = _text(doc.get("title"))
    if not title:
        return None
    fields = {name: _field(doc, name) for name in KIT_FIELDS}
    body = _text(doc.get("body_text"))
    full_summary = _text(doc.get("summary"))
    summary = _shorten(full_summary or body, SUMMARY_CHARS)
    if not summary and _flag(doc, "image_only"):
        summary = IMAGE_ONLY_TEXT
    item = {
        "id": _text(doc.get("id")) or _text(doc.get("url")) or title,
        "title": title,
        "organizer": fields["host"] or sources.get(_text(doc.get("source")), ""),
        "deadline": _date_text(fields["deadline"]),
        "summary": summary,
        "url": _text(doc.get("url")),
        "posted": _date_text(doc.get("posted")),
    }
    for name in ("eligibility", "schedule", "benefit", "team", "apply", "contact"):
        item[name] = fields[name]
    # 관심 분야는 화면에 보이는 짧은 요약이 아니라 줄이기 전의 글에서 찾는다 (뒤쪽에 나오는 단어를 놓치지 않게)
    searchable = " ".join([title, full_summary, body, fields["eligibility"] or "", fields["benefit"] or ""])
    item["tags"] = [tag for tag, pattern in _TAG_PATTERNS.items() if pattern.search(searchable)]
    # 관련도 계산과 메모의 "~빼고" 거르기(relevance.py)가 같은 글에서 낱말을 찾는다. 화면에는 보이지 않는다.
    item["text"] = _shorten(searchable, TEXT_CHARS)
    board = sources.get(_text(doc.get("source")), "")
    if board:
        item["board"] = board
    if isinstance(doc.get("campus"), list) and doc["campus"]:
        item["campus"] = [str(c) for c in doc["campus"]]
    if _CLOSED_TITLE.match(title):
        item["closed"] = True   # 마감일이 남았어도 화면과 추천이 마감으로 다룬다 (notice_source.days_left)
    return item


def _too_old(item, today):
    left = days_left(item, today)
    if left is not None:
        return left < -KEEP_EXPIRED_DAYS
    posted = parse_date(item.get("posted"))
    return posted is not None and (today - posted).days > STALE_DAYS
