# ///////////////////////////////////////////////////////////////
#
# agent-kit 07 웹 검색 답변 연결
#
# 키트의 scripts/07_web_answer.py 를 그대로 불러 쓴다(키트 코드는 고치지 않는다).
# 모델 이름, 검색 서버 주소 등 설정은 키트의 kit.yaml 을 따른다.
# load_kit(), kit_config() 는 맞춤 추천(recommender.py)도 같이 쓴다.
#
# 키트 폴더 찾는 순서
#   1. 환경 변수 AGENT_KIT_DIR
#   2. 이 프로젝트 옆 폴더 ../agent-kit_V3
#   3. 내 다운로드 폴더 ~/Downloads/agent-kit_V3
#
# ///////////////////////////////////////////////////////////////

import importlib.util
import json
import os
import threading
import urllib.parse
import urllib.request
from pathlib import Path

from .notice_source import BASE_DIR

KIT_FOLDER_NAME = "agent-kit_V3"
KIT_SCRIPT = Path("scripts") / "07_web_answer.py"
# 질문에 이런 낱말이 있을 때(활동·공고를 찾는 질문)만 검색어에 학과·관심 분야를 참고하게 한다.
# 작은 모델은 "기숙사 신청 기간" 같은 질문의 검색어에도 학과를 넣어 검색을 흐리기 때문이다.
PROFILE_TOPICS = (
    "공모", "대회", "경진", "콘테스트", "챌린지", "해커톤", "활동", "봉사", "서포터즈", "기자단", "홍보대사",
    "동아리", "캠프", "멘토링", "창업", "인턴", "취업", "채용", "현장실습", "장학", "연수", "교환학생",
    "프로그램", "특강", "교육", "모집", "행사", "추천", "학과", "전공",
)


class WebAnswerUnavailable(RuntimeError):
    """키트·모델·검색 서버를 쓸 수 없어 웹 답변을 만들 수 없음"""


def find_kit_dir():
    candidates = []
    if os.environ.get("AGENT_KIT_DIR"):
        candidates.append(Path(os.environ["AGENT_KIT_DIR"]))
    candidates.append(Path(BASE_DIR).parent / KIT_FOLDER_NAME)
    candidates.append(Path.home() / "Downloads" / KIT_FOLDER_NAME)
    for path in candidates:
        if (path / KIT_SCRIPT).is_file() and (path / "kit.yaml").is_file():
            return path
    return None


_lock = threading.Lock()
_kit = None   # (module, kit_dir)


def load_kit():
    """07 스크립트를 모듈로 한 번만 불러온다 (파일 이름이 숫자로 시작해 import 문으로는 못 부른다)."""
    global _kit
    with _lock:
        if _kit is not None:
            return _kit
        kit_dir = find_kit_dir()
        if kit_dir is None:
            raise WebAnswerUnavailable(
                f"agent-kit 폴더를 찾지 못했어요. 환경 변수 AGENT_KIT_DIR 에 {KIT_FOLDER_NAME} 폴더 경로를 적어 주세요.")
        spec = importlib.util.spec_from_file_location("agent_kit_web_answer", kit_dir / KIT_SCRIPT)
        module = importlib.util.module_from_spec(spec)
        try:
            spec.loader.exec_module(module)
        except SystemExit as e:  # 키트는 PyYAML 이 없으면 sys.exit 한다
            raise WebAnswerUnavailable(f"키트를 불러오지 못했어요: {e}")
        _kit = (module, kit_dir)
        return _kit


def _ollama_models(llm_url):
    """Ollama 서버에 받아 둔 모델 이름들. Ollama 가 아니거나 응답이 없으면 빈 리스트."""
    parts = urllib.parse.urlsplit(llm_url)
    tags_url = f"{parts.scheme}://{parts.netloc}/api/tags"
    try:
        with urllib.request.urlopen(tags_url, timeout=3) as r:
            return [m["name"] for m in json.loads(r.read().decode("utf-8")).get("models", [])]
    except Exception:
        return []


def kit_config(module, kit_dir, log):
    cfg = module.load_config(kit_dir / "kit.yaml", {})
    if str(cfg.get("llm_model", "TBD")).upper() == "TBD":
        models = _ollama_models(cfg["llm_url"])
        if len(models) != 1:
            raise WebAnswerUnavailable(
                "kit.yaml 의 web_search.llm_model 이 아직 TBD 예요. 쓸 모델 이름(`ollama list`에 보이는 이름)을 적어 주세요.")
        cfg["llm_model"] = models[0]
        log(f"kit.yaml 에 모델 이름이 없어 Ollama 에 하나뿐인 모델 '{models[0]}' 을 씁니다.")
    return cfg


def search_words(profile):
    """검색어에 넣어도 되는 프로필 낱말만 고른다: 학과(전공)와 관심 분야.
    검색어는 바깥 검색 엔진으로 나가므로 이름·나이·생일·학년·메모는 넣지 않는다."""
    department = " ".join(str(profile.get(k) or "").strip() for k in ("department", "major")).strip()
    interests = [str(tag) for tag in profile.get("interests") or []]
    return {"department": department, "interests": interests}


def ask(question, words=None, progress=None):
    """질문 하나에 웹 검색 답변을 만든다. 백그라운드 스레드에서 부른다.

    words: search_words(profile) 의 값. 주면 활동·공고를 찾는 질문(PROFILE_TOPICS)일 때
           검색어를 만드는 데 학과·관심 분야를 참고한다 (키트 코드는 그대로 두고, 질문 뒤에 한 줄 덧붙여 넘긴다).
    progress(line): 진행 상황 한 줄씩 (검색어, 검색 건수, 읽은 페이지, 경고)
    돌려주는 값 (키트의 answer() 결과 그대로):
        answer, sources[{n, url, title}], cited, bad_citations, queries,
        timings{query_sec, search_sec, fetch_sec, answer_sec, total_sec}, model, backend
    키트·모델에 연결할 수 없으면 WebAnswerUnavailable.
    """
    log = progress or (lambda _line: None)
    module, kit_dir = load_kit()
    cfg = kit_config(module, kit_dir, log)
    log(f"모델 {cfg['llm_model']} · 검색 {cfg['backend']}")
    notes = []
    if (words or {}).get("department"):
        notes.append(f"학과: {words['department']}")
    if (words or {}).get("interests"):
        notes.append(f"관심 분야: {', '.join(words['interests'])}")
    if notes and any(topic in question for topic in PROFILE_TOPICS):
        question = f"{question}\n(질문한 학생의 {' / '.join(notes)}. 질문과 관련이 있으면 검색어에 넣습니다.)"
        log(f"검색어를 만들 때 {' / '.join(notes)} 를 참고합니다. 이름·나이는 넣지 않아요.")
    try:
        rec = module.answer(question, cfg, log=log)
    except RuntimeError as e:  # 키트가 원인을 한 줄로 알려 주는 오류 (모델 서버 꺼짐 등)
        raise WebAnswerUnavailable(str(e))
    rec["not_found_text"] = module.NOT_FOUND
    return rec
