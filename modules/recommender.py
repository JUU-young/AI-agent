# ///////////////////////////////////////////////////////////////
#
# 맞춤 추천 (agent-kit 06단계의 흐름을 따른다)
#
#   공고 불러오기 (notice_source.load: 키트가 수집한 실제 공고, 없으면 예시 공고)
#     → [코드] 다른 캠퍼스 대상, 마감 지난 공고, 메모에 "~빼고"라고 적은 낱말이 든 공고 거르기
#     → [코드] 관련도 점수 매기기 (relevance.py: 관심 분야·학과·메모) → 관련도가 높은 순으로 줄 세우기
#     → [모델] 앞쪽 max_candidates 건을 키트의 domains/<주제>/prompts/recommend.md 로 판단 (JSON 으로 답함)
#     → [코드] 답 검증 (후보에 없는 id 버리기, 형식 맞추기) → 카드에 붙일 추천 이유
#     → [코드] 추천은 RECOMMEND_COUNT 건까지: 모델이 고른 공고가 앞, 나머지는 관련도가 높은 순
#
#   get_recommendations(profile, progress)    로컬 모델이 판단. 모델을 못 쓰면 간이 추천으로 대신한다.
#   quick_recommendations(profile, progress)  간이 추천(코드로 계산한 관련도 순). 모델을 부르지 않아 바로 끝난다.
#
# 지키는 것 (키트 규칙)
# - 모델 이름·주소는 키트의 kit.yaml, 지시문·항목 이름은 키트의 domains/ 에서만 읽는다.
# - 프로필은 이 컴퓨터 주소(localhost)의 모델에만 보낸다. 이름·나이·생일은 모델에도 보내지 않는다.
# - 모델이 쓴 글은 화면에서 글자로만 보여 준다 (notice_widgets.label).
#
# 돌려주는 값 (dict)
#   items            추천 공고(관련도 높은 순, 최대 RECOMMEND_COUNT 건) 다음에 제외한 공고
#                      추천: item["rec"] = {"fit": 높음|보통|낮음, "reason", "hurdle", "next"}
#                      제외: item["skip_why"] = 제외한 이유 (마감 지난 공고는 skip_why 가 없어도 제외로 본다)
#   summary          전체 요약 문장
#   mode             "model"(로컬 모델이 판단) | "rules"(간이 추천)
#   fallback_reason  모델을 쓰려다 못 써서 간이 추천으로 대신한 이유. 그런 일이 없으면 None
#   model, seconds   쓴 모델 이름, 모델이 답하는 데 걸린 시간(초)
#   candidates       모델에 보낸 후보 수
#   model_picks      추천 가운데 모델이 고른 공고 수 (items 의 맨 앞 이만큼. 간이 추천이면 0)
#   memo_excluded    메모에서 빼 달라고 읽은 낱말들 (없으면 빈 리스트)
#   source           공고가 어디서 왔는지 (notice_source.load 의 출처 설명. kind: "kit" | "sample")
#   log              진행 과정 (한 줄씩)
#
# 백그라운드 스레드에서 호출된다. 여기서 화면 위젯을 건드리면 안 된다.
#
# ///////////////////////////////////////////////////////////////

import json
import re
import time
import urllib.parse
from datetime import date

from . import notice_source, relevance, web_answer
from .notice_source import days_left, notice_id, parse_date

FITS = ("높음", "보통", "낮음")
RECOMMEND_COUNT = 20   # 추천으로 보여 주는 공고 수. 관련도가 높은 순으로 여기까지
MAX_PICKS = 5       # recommend.md: "picks 는 최대 5개"
NO_MATCH_REASON = "프로필(관심 분야·학과·메모)과 겹치는 점은 찾지 못했어요. 접수 중인 공고라 뒤쪽에 보여 드려요."
TEXT_LIMIT = 400    # 모델이 쓴 글 한 항목의 최대 글자 수 (카드가 끝없이 길어지지 않게)
EMPTY_WORDS = {"", "없음", "없습니다", "해당 없음", "해당없음", "null", "none", "-"}
LOCAL_HOSTS = ("localhost", "127.0.0.1", "::1")
# 키트 kit.yaml 에 recommend: 항목이 있으면 그 값이 우선한다
DEFAULTS = {"max_candidates": 12, "max_tokens": 1200, "temperature": 0.1}
# 키트 domain.yaml 의 profile_fields 이름 → (이 앱 프로필의 키, 화면에 쓸 이름)
PROFILE_MAP = {
    "campus": ("campus", "캠퍼스"),
    "department": ("department", "학과"),
    "year": ("grade", "학년"),
    "interests": ("interests", "관심 분야"),
    "goals": ("memo", "메모"),
}


class RecommendUnavailable(RuntimeError):
    """로컬 모델로 추천을 만들 수 없음 (간이 추천으로 대신한다)"""


# 공개 함수
# ///////////////////////////////////////////////////////////////
def quick_recommendations(profile, progress=None):
    log, lines = _logger(progress)
    scored, excluded, found = _prefilter(profile, log)
    return dict(_rules_result(scored, excluded, log, lines), **found)


def get_recommendations(profile, progress=None):
    log, lines = _logger(progress)
    scored, excluded, found = _prefilter(profile, log)
    return dict(_judge(profile, scored, excluded, log, lines), **found)


def _judge(profile, scored, excluded, log, lines):
    """로컬 모델이 판단한다. 모델을 쓸 수 없으면 간이 추천으로 대신한다."""
    if not scored:
        return _rules_result(scored, excluded, log, lines)  # 모델에 물어볼 후보가 없다
    try:
        return _model_result(profile, scored, excluded, log, lines)
    except (RecommendUnavailable, web_answer.WebAnswerUnavailable) as e:
        reason = str(e)
    except Exception as e:  # 예상하지 못한 오류여도 간이 추천으로라도 결과를 보여 준다
        reason = f"{e.__class__.__name__}: {e}"
    log(f"로컬 모델을 쓰지 못했어요: {reason}")
    return _rules_result(scored, excluded, log, lines, fallback_reason=reason)


# [코드] 거르기
# ///////////////////////////////////////////////////////////////
def _logger(progress):
    lines = []

    def log(line):
        lines.append(str(line))
        if progress:
            progress(str(line))
    return log, lines


def _campus_ok(item, campus):
    campuses = item.get("campus") or ["전체"]
    return "전체" in campuses or campus in campuses


def _prefilter(profile, log):
    """([(접수 중인 공고, (관련도 점수, [이유]))], [제외한 공고], 결과에 그대로 실을 값).
    앞쪽이 관련도가 높은 공고다. 점수가 같으면 마감이 가까운 것, 그다음은 새로 올라온 것이 앞."""
    notices, source = notice_source.load()
    if source["kind"] == "kit":
        log(f"키트가 수집한 실제 공고 {source['count']}건을 읽었어요 (목록을 만든 날 {source['built']}"
            + (f", 오래된 공고 {source['old']}건은 뺌" if source["old"] else "") + ")")
    else:
        log(f"예시 공고 {source['count']}건을 씁니다(실제 공고 아님). {source['reason']}")
    campus = profile.get("campus")
    rules = relevance.read_memo(profile.get("memo"))
    scored, other_campus, expired, blocked = [], [], [], []
    for raw in notices:
        item = dict(raw)  # 원본을 건드리지 않게 복사해서 표시를 붙인다
        if not _campus_ok(item, campus):
            item["skip_why"] = f"{'·'.join(item.get('campus') or [])} 캠퍼스 대상이에요."
            other_campus.append(item)
            continue
        if (days_left(item) or 0) < 0:
            expired.append(item)  # 화면이 "마감 지남"으로 표시한다
            continue
        word = relevance.blocked_word(item, rules)
        if word:  # 모델에 맡기지 않고 여기서 뺀다. 모델에는 보내지도 않는다
            item["skip_why"] = f"메모에 빼 달라고 적은 '{word}'에 해당해요."
            blocked.append(item)
        else:
            scored.append((item, relevance.rate(item, profile, rules)))
    scored.sort(key=_rank)
    log(f"공고 {len(notices)}건을 불러와 다른 캠퍼스 대상 {len(other_campus)}건, "
        f"마감 지난 {len(expired)}건을 뺐어요.")
    memo_excluded = [shown for shown, _ in rules.excluded]
    if memo_excluded:
        log(f"메모에서 빼 달라고 읽은 낱말: {', '.join(memo_excluded)} → 해당하는 공고 {len(blocked)}건을 뺐어요.")
    log(f"접수 중인 후보 {len(scored)}건을 관련도가 높은 순서로 줄 세웠어요.")
    return scored, blocked + other_campus + expired, {"source": source, "memo_excluded": memo_excluded}


def _rank(pair):
    item, (score, _) = pair
    left = days_left(item)
    posted = parse_date(item.get("posted"))
    return -score, left is None, left or 0, -(posted.toordinal() if posted else 0)


def _code_rec(item, rating):
    """코드로 계산한 관련도로 만든 추천 설명"""
    score, why = rating
    return {"fit": relevance.fit(score), "reason": " ".join(why) or NO_MATCH_REASON,
            "hurdle": "", "next": _next_from_notice(item)}


def _cut(picks):
    """추천을 앞에서 RECOMMEND_COUNT 건까지만 남긴다. (추천, 넘쳐서 뺀 공고)"""
    over = picks[RECOMMEND_COUNT:]
    for item in over:
        item.pop("rec", None)
        item["skip_why"] = f"관련도가 높은 순서로 {RECOMMEND_COUNT}건까지만 보여 드려요."
    return picks[:RECOMMEND_COUNT], over


# 간이 추천 (모델 없이)
# ///////////////////////////////////////////////////////////////
def _rules_result(scored, excluded, log, lines, fallback_reason=None):
    picks = []
    for item, rating in scored:
        item["rec"] = _code_rec(item, rating)
        picks.append(item)
    picks, over = _cut(picks)
    matched = sum(1 for _, (score, _) in scored[:RECOMMEND_COUNT] if score)
    log(f"간이 추천: 접수 중인 공고 {len(picks)}건을 관련도 순으로 골랐어요 (프로필과 맞는 점이 있는 공고 {matched}건).")
    if not picks:
        summary = "지금 보여 드릴 접수 중인 공고가 없어요."
    elif matched:
        summary = f"접수 중인 공고 {len(picks)}건을 프로필과 많이 맞는 순서로 골랐어요. 자격과 일정은 원문에서 확인하세요."
    else:
        summary = (f"프로필과 겹치는 공고는 찾지 못했어요. 접수 중인 공고 {len(picks)}건을 "
                   "마감이 가까운 순서로 보여 드려요.")
    return {
        "items": picks + over + excluded, "summary": summary, "mode": "rules",
        "fallback_reason": fallback_reason, "model": None, "seconds": None,
        "candidates": len(scored), "model_picks": 0, "log": lines,
    }


# [모델] 판단
# ///////////////////////////////////////////////////////////////
def _model_result(profile, scored, excluded, log, lines):
    module, kit_dir = web_answer.load_kit()
    cfg = web_answer.kit_config(module, kit_dir, log)
    host = urllib.parse.urlsplit(cfg["llm_url"]).hostname or ""
    if host not in LOCAL_HOSTS:
        raise RecommendUnavailable(
            f"모델 주소({cfg['llm_url']})가 이 컴퓨터(localhost)가 아니에요. 프로필은 이 컴퓨터 밖으로 보내지 않습니다.")

    # 주제에 따라 달라지는 것(지시문, 항목 이름)은 키트의 domains/<주제>/ 에서 읽는다
    kit = module.yaml.safe_load((kit_dir / "kit.yaml").read_text(encoding="utf-8")) or {}
    settings = dict(DEFAULTS)
    settings.update(kit.get("recommend") or {})
    domain_dir = kit_dir / "domains" / str(kit.get("domain", ""))
    template = _domain_file(kit_dir, domain_dir, "prompts/recommend.md", "추천 지시문")
    schema = json.loads(_domain_file(kit_dir, domain_dir, "schema.json", "항목 정의"))
    fields = list(schema.get("fields") or {})
    domain = module.yaml.safe_load(_domain_file(kit_dir, domain_dir, "domain.yaml", "주제 설정")) or {}
    profile_fields = [f for f in domain.get("profile_fields") or PROFILE_MAP if f in PROFILE_MAP]

    limit = max(1, int(settings["max_candidates"]))
    sent = scored[:limit]  # 관련도가 높은 순으로 앞쪽만 모델에 보낸다
    values = {
        "today": date.today().isoformat(),
        "profile": json.dumps({f: _profile_value(profile, PROFILE_MAP[f][0]) or None for f in profile_fields},
                              ensure_ascii=False),
        "candidates": "\n".join(_candidate_line(item, fields) for item, _ in sent),
    }
    # 지시문 안의 JSON 예시에도 중괄호가 있어 str.format 은 쓸 수 없다. 자리표시자만 한 번에 바꾼다.
    prompt = re.sub(r"\{(today|profile|candidates)\}", lambda m: values[m.group(1)], template)

    cfg = dict(cfg, max_tokens=int(settings["max_tokens"]), temperature=settings["temperature"])
    shown = "·".join(PROFILE_MAP[f][1] for f in profile_fields)
    log(f"후보 {len(sent)}건과 프로필({shown})을 모델 {cfg['llm_model']} 에 보냅니다. 이름·나이·생일은 보내지 않아요.")
    started = time.time()
    answer = _ask_model(module, cfg, prompt, {notice_id(item) for item, _ in sent}, log)
    seconds = round(time.time() - started, 1)

    # 여기부터는 실패할 일이 없다. 공고에 표시를 붙인다.
    # 순서: 모델이 고른 공고(최대 MAX_PICKS 건) → 나머지 후보 모두, 코드로 계산한 관련도가 높은 순
    by_id = {notice_id(item): item for item, _ in sent}
    picks = []
    for pick in answer["picks"]:
        item = by_id[pick["id"]]
        item["rec"] = {k: pick[k] for k in ("fit", "reason", "hurdle", "next")}
        if not item["rec"]["next"]:  # 모델이 다음 할 일을 비워 두면 공고에 적힌 신청 방법을 보여 준다
            item["rec"]["next"] = _next_from_notice(item)
        picks.append(item)
    model_picks = len(picks)
    # 모델은 5건까지만 고르므로, 고르지 않은 후보도 감추지 않고 뒤에 잇는다. 모델이 적은 이유는 '확인할 점'에 보인다.
    opinions = {skip["id"]: skip["why"] for skip in answer["skipped"]}
    for item, rating in scored:
        if "rec" in item:
            continue  # 모델이 고른 공고
        item["rec"] = _code_rec(item, rating)
        if opinions.get(notice_id(item)):
            item["rec"]["hurdle"] = f"모델 의견: {opinions[notice_id(item)]}"
        picks.append(item)
    picks, over = _cut(picks)
    if answer["unknown_ids"]:
        log(f"모델이 후보에 없는 공고 {answer['unknown_ids']}건을 적어서 버렸어요.")
    log(f"모델이 고른 {model_picks}건을 앞에, 나머지 {len(picks) - model_picks}건은 관련도 순으로 뒤에 두었어요"
        f" · 모델이 답하는 데 {seconds}초")
    return {
        "items": picks + over + excluded,
        "summary": answer["summary"] or f"후보 {len(sent)}건 가운데 {model_picks}건을 골랐어요.",
        "mode": "model", "fallback_reason": None, "model": cfg["llm_model"], "seconds": seconds,
        "candidates": len(sent), "model_picks": model_picks, "log": lines,
    }


def _next_from_notice(item):
    return f"신청 방법: {item['apply']}" if item.get("apply") else "원문에서 신청 방법을 확인하세요."


def _domain_file(kit_dir, domain_dir, name, what):
    """domains/<주제>/<name>. 없으면 키트의 _template 것을 쓴다."""
    for folder in (domain_dir, kit_dir / "domains" / "_template"):
        path = folder / name
        if path.is_file():
            return path.read_text(encoding="utf-8")
    raise RecommendUnavailable(f"키트에서 {what}({name})을 찾지 못했어요.")


def _profile_value(profile, key):
    """모델에 보낼 프로필 값. 학과는 단과대학·학과·전공을 한 줄로 잇는다 ("IT대학 컴퓨터공학과")."""
    if key != "department":
        return profile.get(key)
    parts = (str(profile.get(k) or "").strip() for k in ("college", "department", "major"))
    return " ".join(p for p in parts if p)


def _candidate_line(item, fields):
    """모델에 보여 줄 후보 한 줄(JSON). 확인되지 않은 항목은 null 로 둔다(지어내지 않게)."""
    candidate = {"id": notice_id(item), "title": item.get("title")}
    for field in fields:
        candidate[field] = item.get(field)
    if "host" in candidate and candidate["host"] is None:
        candidate["host"] = item.get("organizer")  # 이 앱의 공고는 주최를 organizer 로 적는다
    for extra in ("summary", "tags", "campus"):
        if item.get(extra):
            candidate[extra] = item[extra]
    return json.dumps(candidate, ensure_ascii=False)


def _ask_model(module, cfg, prompt, valid_ids, log):
    """모델에 묻고 답을 읽는다. 형식이 깨졌으면 한 번만 다시 요청한다."""
    problem = None
    for attempt in (1, 2):
        if attempt == 2:
            log(f"모델 답을 읽지 못해서({problem}) 한 번 더 요청합니다.")
            prompt += "\n\n다시 요청합니다. 설명이나 코드 블록 없이 JSON 객체 하나만 출력하세요."
            cfg = dict(cfg, max_tokens=int(cfg["max_tokens"] * 1.5))  # 답이 중간에 잘렸을 수 있다
        started = time.time()
        try:
            text, usage = module.chat(cfg, prompt)
        except RuntimeError as e:  # 키트가 원인을 한 줄로 알려 주는 오류 (모델 서버 꺼짐 등)
            raise RecommendUnavailable(str(e))
        log(f"모델 응답 {time.time() - started:.1f}초 (입력 {usage.get('prompt_tokens', '?')}토큰, "
            f"출력 {usage.get('completion_tokens', '?')}토큰)")
        try:
            return _read_answer(text, valid_ids)
        except ValueError as e:
            problem = str(e)
    raise RecommendUnavailable(f"모델이 정해진 형식(JSON)으로 답하지 못했어요: {problem}")


# 작은 모델은 "1 학년", "2026 년 12 월"처럼 숫자와 단위를 띄어 쓰는 버릇이 있어 붙여 준다
_UNIT_GAP = re.compile(r"(?<=\d) (?=(?:학년|학기|개월|시간|년|월|일|시|분|명|개|회|주|건|원|만|세|팀|위|차|기|번|점))")


def _clean(value):
    """모델이 쓴 값을 한 줄 글자로. 비었다는 뜻의 말은 빈 글로."""
    text = "" if value is None else _UNIT_GAP.sub("", " ".join(str(value).split()))
    if text.strip(" .").lower() in EMPTY_WORDS:
        return ""
    return text if len(text) <= TEXT_LIMIT else text[:TEXT_LIMIT] + "…"


def _read_answer(text, valid_ids):
    """모델 답(JSON)을 읽어 형식을 맞춘다. 읽을 수 없으면 ValueError.
    후보에 없는 id 는 버린다: 모델이 없는 공고를 지어내도 화면에 나오지 않는다."""
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("답에 JSON 이 없음")
    try:
        data = json.loads(text[start:end + 1])
    except ValueError:
        raise ValueError("JSON 이 깨졌거나 중간에 끊김")
    if not isinstance(data, dict):
        raise ValueError("JSON 객체가 아님")

    def rows(key):
        value = data.get(key)
        return [row for row in value if isinstance(row, dict)] if isinstance(value, list) else []

    used, unknown = set(), 0
    picks = []
    for row in rows("picks"):
        pid = str(row.get("id") or "").strip()
        if pid not in valid_ids:
            unknown += 1
            continue
        if pid in used:
            continue
        used.add(pid)
        fit = _clean(row.get("fit"))
        picks.append({"id": pid, "fit": fit if fit in FITS else "보통", "reason": _clean(row.get("reason")),
                      "hurdle": _clean(row.get("hurdle")), "next": _clean(row.get("next"))})
    for extra in picks[MAX_PICKS:]:
        used.discard(extra["id"])
    picks = sorted(picks[:MAX_PICKS], key=lambda p: FITS.index(p["fit"]))  # 적합도 높은 순 (같으면 모델 순서)

    skipped = []
    for row in rows("skipped"):
        sid = str(row.get("id") or "").strip()
        if sid not in valid_ids:
            unknown += 1
            continue
        if sid in used:
            continue
        used.add(sid)
        skipped.append({"id": sid, "why": _clean(row.get("why"))})

    if not picks and not skipped:
        raise ValueError("추천도 제외도 비어 있음")
    return {"summary": _clean(data.get("summary")), "picks": picks, "skipped": skipped, "unknown_ids": unknown}
