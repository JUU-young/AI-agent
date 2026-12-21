#!/usr/bin/env python3
"""문서·이미지 → 프로그램 이름 / 날짜 / 분야 키워드 / 활동 유형 3개 / 핵심 역량 3개 / 내용 을 뽑아 자동 기록
(무료, 전부 내 컴퓨터에서 실행. 단서 단어 사전 + 문장의 뜻을 숫자로 바꾸는 임베딩 모델로 분류하고 검색합니다)

1) 저장할 때(색인): 활동의 제목·내용을 임베딩 모델(multilingual-e5-small)로 숫자 벡터로 바꿔 activities.json 에
   같이 저장한다. 활동 유형·핵심 역량은 '단어 사전 점수 50% + 분류 설명 문장과의 의미 유사도 50%' 로 상위 3개.
2) 문항으로 찾을 때(--ask): 문항도 벡터로 바꿔 활동들과 비교한다. 연관성 = 의미 유사도 75% + 키워드 일치(BM25) 25%.
3) 판단 루프: 연관성 50% 이상인 활동이 2건 미만이면 스스로 다음 단계를 밟는다
   (문항에서 역량 뽑기 → 비슷한 말로 넓히기 → 그래도 없으면 '관련 활동이 부족해요').

설치:
    pip install kiwipiepy pypdf python-docx easyocr sentence-transformers
    (임베딩 모델은 처음 쓸 때 한 번, 약 500MB 를 자동으로 내려받습니다. 없어도 단어 사전·키워드만으로 동작합니다)

사용법:
    python extract_keywords.py 파일1 [파일2 ...]       읽어서 activities.json 에 자동 저장 → 전체 출력
    python extract_keywords.py --ask "문항"            자기소개서 문항과 연관성 높은 활동 상위 5개 찾기
    python extract_keywords.py                         저장된 전체를 날짜별로 출력
    python extract_keywords.py --by grade              학년·학기별로 묶어 출력 (입학 연도 필요)
    python extract_keywords.py --by type               활동 유형별로 묶어 출력
    python extract_keywords.py --by skill              핵심 역량별로 묶어 출력
    python extract_keywords.py --admission 2023        입학 연도 저장 (한 번만 하면 기억)
    python extract_keywords.py -k AI                   'AI' 가 들어간 것만 출력
    python extract_keywords.py --remove 파일이름        기록에서 빼기
    python extract_keywords.py --clear                 기록 전부 지우기
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import math
import os
import re
import sys
from collections import Counter
from datetime import date
from pathlib import Path

DB = Path(__file__).with_name("activities.json")
SETTINGS = Path(__file__).with_name("settings.json")    # 입학 연도 저장

OCR_LANGS = [s.strip() for s in os.getenv("OCR_LANGS", "ko,en").split(",") if s.strip()]
OCR_MIN_CONFIDENCE = float(os.getenv("OCR_MIN_CONFIDENCE", "0.3"))
OCR_GPU = os.getenv("OCR_GPU", "off").lower() in ("on", "1", "true", "yes")

IMAGE_EXT = {".jpg", ".jpeg", ".png", ".bmp", ".webp", ".tif", ".tiff"}
TEXT_EXT = {".txt", ".md", ".csv"}

# 'OO: ...' 형태라 제목·내용·키워드에서 빼는 줄
LABEL_LINE = re.compile(r"^[\W_]*([가-힣]{1,4}\s*)?(일시|장소|기간|일자|문의|대상|주최|주관|접수|연락처|담당|신청\s*방법)\s*[:：]")

# 검색 키워드로 쓸모없는 흔한 명사들 (결과가 아쉬우면 여기에 추가)
STOPWORDS = {
    "참가", "참가자", "참여", "모집", "신청", "안내", "진행", "예정", "관련", "대상", "내용", "기간", "일시",
    "장소", "문의", "방법", "경우", "이상", "이하", "포함", "가능", "기타", "사항", "다음", "확인",
    "학생", "학년", "학기", "명", "개", "회", "시간", "오전", "오후", "년", "월", "일", "제출",
    "본인", "우리", "저희", "이번", "당일", "교내", "전체", "활동", "프로그램", "때", "것", "수", "등", "및",
}

# ───────── 분류 사전 (단어가 글에 나올 때마다 1점, 제목에 나오면 2점 더. 자유롭게 고치세요) ─────────
ACTIVITY_TYPES = {
    "전공 및 학업": ["전공", "수업", "강의", "과목", "과제", "학점", "성적", "시험", "중간고사", "기말", "교수", "튜터링", "복수전공", "부전공"],
    "프로젝트 및 캡스톤디자인": ["프로젝트", "캡스톤", "졸업작품", "팀프로젝트", "설계", "구현", "시제품", "프로토타입", "개발 과제"],
    "연구 및 학부연구생": ["연구", "학부연구생", "연구실", "랩실", "논문", "학회 발표", "실험", "연구원", "학술"],
    "공모전 및 대외활동": ["공모전", "해커톤", "경진대회", "대회", "챌린지", "서포터즈", "기자단", "홍보대사", "대외활동", "앰배서더", "아이디어톤"],
    "인턴 및 현장실습": ["인턴", "현장실습", "실습생", "체험형", "채용연계", "기업", "회사", "출근", "직무체험"],
    "아르바이트": ["아르바이트", "알바", "시급", "매장", "파트타임", "근로장학", "카페", "편의점"],
    "동아리 및 학생회": ["동아리", "학생회", "학회", "소모임", "스터디", "총학", "과대", "집행부", "운영진", "부원"],
    "봉사활동": ["봉사", "자원봉사", "멘티", "교육봉사", "재능기부", "기부", "나눔", "복지관"],
    "자격증 및 교육": ["자격증", "기사", "산업기사", "토익", "토플", "오픽", "어학", "부트캠프", "교육과정", "수료", "연수", "특강", "취득", "합격"],
    "AI 활용 및 개발 활동": ["ai", "인공지능", "머신러닝", "딥러닝", "챗gpt", "chatgpt", "gpt", "llm", "생성형", "파이썬", "python", "코딩", "개발", "앱", "웹", "서버", "데이터"],
}
OTHER_TYPE = "기타"                                       # 위 어디에도 단서가 없을 때

CORE_SKILLS = {
    "직무 전문성": ["전공", "직무", "전문", "기술", "자격증", "실무", "설계", "구현", "분석", "툴", "프로그램"],
    "문제해결능력": ["문제", "해결", "원인", "개선", "오류", "버그", "최적화", "해결책", "대안", "향상", "단축"],
    "협업능력": ["팀", "협업", "협력", "함께", "공동", "역할 분담", "팀원", "조율", "갈등"],
    "의사소통능력": ["소통", "발표", "설득", "회의", "토론", "피드백", "공유", "인터뷰", "보고", "멘토링"],
    "리더십": ["팀장", "리더", "회장", "대표", "총괄", "이끌", "주도", "운영진", "기획", "의사결정"],
    "책임감 및 성실성": ["책임", "성실", "꾸준", "매주", "매일", "마감", "기한", "출석", "개근", "완수", "지속"],
    "도전정신": ["도전", "처음", "새로운", "시도", "창업", "재도전", "극복", "목표", "수상"],
    "창의성": ["아이디어", "창의", "독창", "참신", "기획", "디자인", "새로운 방식", "아이디어톤"],
    "자기관리능력": ["계획", "일정", "시간 관리", "자기계발", "습관", "루틴", "병행", "학습"],
    "적응력 및 끈기": ["적응", "끈기", "인내", "포기하지", "끝까지", "어려움", "낯선", "버티", "장기간"],
    "AI 활용 능력": ["ai", "인공지능", "챗gpt", "chatgpt", "gpt", "llm", "생성형", "프롬프트", "머신러닝", "딥러닝", "자동화"],
    "데이터 분석 능력": ["데이터", "분석", "통계", "시각화", "엑셀", "sql", "판다스", "pandas", "지표", "대시보드", "크롤링"],
}

# ───────── 분류 설명 문장 (활동의 '뜻' 이 이 문장과 얼마나 비슷한지가 분류 점수의 절반. 자유롭게 고치세요) ─────────
# 단어 사전에 없는 표현도 잡으려는 것: '리더십' 이라는 말이 없어도 "팀장을 맡아 일정을 조율했다" 면 리더십과 뜻이 가깝다
TYPE_HINTS = {
    "전공 및 학업": "전공 수업을 듣고 과제와 시험을 준비하며 학점을 관리한 학업 활동",
    "프로젝트 및 캡스톤디자인": "팀을 이루어 주제를 정하고 설계부터 구현까지 결과물을 만들어 낸 프로젝트나 캡스톤디자인, 졸업작품",
    "연구 및 학부연구생": "연구실에서 학부연구생으로 실험을 하고 논문을 읽거나 쓰며 연구에 참여한 활동",
    "공모전 및 대외활동": "공모전·경진대회·해커톤에 참가하거나 서포터즈·기자단 같은 학교 밖 대외활동을 한 경험",
    "인턴 및 현장실습": "기업이나 기관에 출근해 인턴이나 현장실습으로 실제 업무를 경험한 활동",
    "아르바이트": "매장이나 카페 등에서 시급을 받고 일한 아르바이트나 근로장학 경험",
    "동아리 및 학생회": "동아리나 학생회, 학회, 스터디 모임에서 부원이나 운영진으로 활동한 경험",
    "봉사활동": "대가 없이 다른 사람을 돕는 봉사활동이나 교육봉사, 재능기부, 나눔 활동",
    "자격증 및 교육": "자격증이나 어학 점수를 취득하고, 교육 과정·연수·특강을 듣고 수료한 활동",
    "AI 활용 및 개발 활동": "인공지능이나 생성형 AI를 활용하거나, 코딩으로 프로그램·앱·웹 서비스를 개발한 활동",
}
SKILL_HINTS = {
    "직무 전문성": "전공 지식과 기술을 익혀 실무에 쓸 수 있는 전문성을 쌓은 경험",
    "문제해결능력": "문제의 원인을 찾아 분석하고 해결책을 만들어 상황을 개선한 경험",
    "협업능력": "팀원들과 역할을 나누고 서로 도우며 함께 목표를 이룬 경험",
    "의사소통능력": "발표하거나 회의에서 의견을 나누고, 상대를 설득하거나 피드백을 주고받은 경험",
    "리더십": "팀장이나 대표를 맡아 구성원을 이끌고 일정과 역할을 조율하며 결정을 내린 경험",
    "책임감 및 성실성": "맡은 일을 기한 안에 끝까지 해내고 꾸준히 빠짐없이 참여한 경험",
    "도전정신": "해 보지 않은 새로운 일에 스스로 도전하고 어려움을 이겨 내며 목표를 이룬 경험",
    "창의성": "새로운 아이디어를 내고 남다른 방식으로 기획하거나 만들어 본 경험",
    "자기관리능력": "스스로 계획을 세우고 시간을 관리하며 꾸준히 배우고 자기계발을 한 경험",
    "적응력 및 끈기": "낯선 환경에 적응하고 힘든 상황에서도 포기하지 않고 오랫동안 버텨 낸 경험",
    "AI 활용 능력": "챗GPT 같은 생성형 AI나 인공지능 도구를 써서 일을 더 잘하거나 자동화한 경험",
    "데이터 분석 능력": "데이터를 모으고 통계와 시각화로 분석해 의미 있는 결과를 찾아낸 경험",
}
CLUE_WEIGHT = 0.5                                         # 분류 점수 = 단어 사전 50% + 의미 유사도 50%

# ───────── 임베딩 모델 (문장 → 뜻을 담은 숫자 벡터) ─────────
EMBED_MODEL = os.getenv("EMBED_MODEL", "intfloat/multilingual-e5-small")   # 한국어 지원, 숫자 384개짜리 벡터

# ───────── 문항 검색(--ask) 설정 ─────────
MEANING_WEIGHT = 0.75                                     # 연관성 = 의미 유사도 75% + 키워드 일치(BM25) 25%
# e5 모델의 유사도는 서로 상관없는 글끼리도 0.7~0.8 쯤 나온다. 그래서 이 범위를 0~100% 로 펴서 쓴다.
# 결과의 %가 전체적으로 너무 낮게(높게) 나오면 두 값을 조금 내리면(올리면) 된다
SIM_LOW, SIM_HIGH = 0.75, 0.90
RELEVANT = 50                                             # 연관성이 이 값(%) 이상이면 '관련 있는 활동' 으로 센다
ENOUGH = 2                                                # 관련 있는 활동이 이만큼 있으면 충분하다고 판단한다
TOP_N = 5                                                 # 보여 줄 활동 수
TAG_BONUS = 15                                            # 문항이 묻는 역량이 활동에 붙어 있으면 더하는 점수(%p)
# 문항에 늘 나오는 말이라 키워드 비교에서 빼는 낱말
ASK_STOPWORDS = {"경험", "사례", "서술", "설명", "작성", "구체", "구체적", "본인", "자신", "무엇", "이유"}
# 문항의 낱말 → 비슷한 말 (3단계에서 검색을 넓힐 때 쓴다. 자유롭게 추가하세요)
SYNONYMS = {
    "팀워크": ["협업", "협력", "팀", "공동"],
    "협업": ["협력", "팀워크", "팀", "공동", "함께"],
    "협력": ["협업", "팀워크", "팀", "공동"],
    "갈등": ["조율", "의견", "소통", "중재"],
    "소통": ["의사소통", "발표", "회의", "토론", "공유"],
    "리더": ["팀장", "주도", "총괄", "대표", "운영진"],
    "주도": ["기획", "리더", "자기주도", "팀장"],
    "문제": ["해결", "개선", "원인", "오류"],
    "해결": ["개선", "극복", "대안", "문제"],
    "도전": ["시도", "극복", "목표", "챌린지", "새로운"],
    "실패": ["극복", "어려움", "재도전"],
    "어려움": ["극복", "문제", "한계", "끈기"],
    "창의": ["아이디어", "독창", "참신", "기획"],
    "아이디어": ["창의", "기획", "제안", "독창"],
    "성실": ["꾸준", "책임", "지속", "완수"],
    "책임": ["성실", "완수", "꾸준"],
    "전공": ["직무", "전문", "기술", "지식"],
    "직무": ["전공", "실무", "전문", "현장"],
    "성장": ["학습", "향상", "역량", "교육"],
    "배운": ["학습", "교육", "연수", "수료"],
    "봉사": ["자원봉사", "나눔", "재능기부", "멘토링"],
    "데이터": ["분석", "통계", "시각화"],
    "ai": ["인공지능", "생성형", "챗gpt", "머신러닝"],
    "인공지능": ["ai", "생성형", "머신러닝", "딥러닝"],
    "프로젝트": ["캡스톤", "설계", "구현", "제작"],
    "대회": ["공모전", "경진대회", "챌린지", "해커톤"],
    "공모전": ["대회", "경진대회", "챌린지", "해커톤"],
    "인턴": ["현장실습", "실습", "직무체험", "체험"],
    "글로벌": ["외국어", "어학", "해외", "국제", "한국어"],
}

# 학기 경계: 3/1~6/21 1학기, 6/22~8/31 여름방학, 9/1~12/21 2학기, 12/22~2월 말 겨울방학
TERM_NAMES = ["1학기", "여름방학", "2학기", "겨울방학"]


# ───────── 1) 글자 추출 ─────────
_reader = None


def ocr_image(path_or_bytes) -> str:
    global _reader
    if _reader is None:
        import warnings
        warnings.filterwarnings("ignore")
        try:
            import easyocr
        except ImportError:
            raise RuntimeError("이미지를 읽으려면 EasyOCR 이 필요합니다:  pip install easyocr")
        print(f"  EasyOCR 모델 로드 중 ({','.join(OCR_LANGS)}) ... 처음 한 번은 다운로드로 오래 걸립니다",
              file=sys.stderr)
        _reader = easyocr.Reader(OCR_LANGS, gpu=OCR_GPU, verbose=False)
    results = _reader.readtext(path_or_bytes, detail=1, paragraph=False)
    return "\n".join(text for _box, text, conf in results if conf >= OCR_MIN_CONFIDENCE)


def extract_pdf(path: Path) -> str:
    from pypdf import PdfReader
    text = "\n".join((p.extract_text() or "") for p in PdfReader(str(path)).pages).strip()
    if text:
        return text
    try:
        import pypdfium2 as pdfium
    except ImportError:
        raise RuntimeError("스캔 PDF 입니다. 읽으려면  pip install pypdfium2 easyocr")
    pdf = pdfium.PdfDocument(str(path))
    texts = []
    for i in range(min(len(pdf), 10)):
        buf = io.BytesIO()
        pdf[i].render(scale=2).to_pil().save(buf, format="PNG")
        texts.append(ocr_image(buf.getvalue()))
    return "\n".join(t for t in texts if t)


def extract_docx(path: Path) -> str:
    import docx
    doc = docx.Document(str(path))
    parts = [p.text for p in doc.paragraphs if p.text.strip()]
    for table in doc.tables:
        for row in table.rows:
            parts.append(" | ".join(c.text.strip() for c in row.cells))
    return "\n".join(parts).strip()


def extract_text(path: Path) -> str:
    ext = path.suffix.lower()
    if ext == ".pdf":
        return extract_pdf(path)
    if ext == ".docx":
        return extract_docx(path)
    if ext in IMAGE_EXT:
        return ocr_image(str(path))
    if ext in TEXT_EXT:
        data = path.read_bytes()
        for enc in ("utf-8-sig", "cp949"):
            try:
                return data.decode(enc).strip()
            except UnicodeDecodeError:
                continue
    raise ValueError(f"지원하지 않는 형식입니다: {ext} (PDF, DOCX, TXT, 이미지만 가능)")


# ───────── 2) 정리 (형태소 분석 + 정규식 + 단서 사전) ─────────
_kiwi = None


def nouns(text: str) -> list[str]:
    global _kiwi
    try:
        from kiwipiepy import Kiwi
    except ImportError:
        words = re.findall(r"[가-힣]{2,}|[A-Za-z][A-Za-z0-9+#.]{1,}", text)
        josa = r"(으로|에서|에게|까지|부터|이며|이다|입니다|은|는|이|가|을|를|의|에|와|과|도|로)$"
        return [re.sub(josa, "", w) if re.match("[가-힣]", w) else w for w in words]
    if _kiwi is None:
        _kiwi = Kiwi()
    out, run, last_end = [], [], -1
    for t in _kiwi.tokenize(text):
        is_noun = t.tag in ("NNG", "NNP") or (t.tag == "SL" and len(t.form) >= 2)
        if is_noun and run and t.start == last_end:
            run.append(t.form)
        else:
            if run:
                out.append("".join(run))
            run = [t.form] if is_noun else []
        last_end = t.start + t.len
    if run:
        out.append("".join(run))
    return out


def find_keywords(text: str, n: int = 3) -> list[str]:
    lines = [l for l in text.splitlines() if l.strip() and not LABEL_LINE.match(l)]
    title = " ".join(lines[:2])
    counts, first_pos = Counter(), {}
    for weight, part in ((2, title), (1, "\n".join(lines))):
        for i, w in enumerate(nouns(part)):
            if len(w) < 2 or w in STOPWORDS or w.isdigit():
                continue
            counts[w] += weight
            first_pos.setdefault(w, i)
    picked: list[str] = []
    for w in sorted(counts, key=lambda w: (-counts[w], first_pos[w])):
        if any(w in p or p in w for p in picked):
            continue
        picked.append(w)
        if len(picked) == n:
            break
    return picked


DATE_FULL = re.compile(r"(20\d{2})\s*[.\-/년]\s*(\d{1,2})\s*[.\-/월]\s*(\d{1,2})\s*일?")
DATE_RANGE_TAIL = re.compile(
    r"\.?[^\S\n]*(?:\([월화수목금토일](?:요일)?\))?[^\S\n]*(?:\d{1,2}\s*(?::\s*\d{2}|시(?:\s*\d{1,2}\s*분)?))?"
    r"(?:\s*[~∼]|[^\S\n]*[\-–])\s*(?:(\d{1,2})\s*[.\-/월]\s*)?(\d{1,2})(?!\s*[:시\d])\s*일?")

PROGRAM_LABEL = re.compile(
    r"(운영|연수|활동|교육|행사|진행|프로그램|사업|근무|실습|캠프|대회|개최|체험|봉사|수업|강의|탐방|파견|참여|참가|훈련|실시|시행)"
    r"\s*(기간|일시|일자)"
    r"|^[\W_]*(일시|기간|일자|날짜)\s*(?:[:：)\]】>]|$|(?=20\d{2}))")
RECRUIT_WORD = re.compile(r"모집|접수|신청|발표|공고|마감|선발|면접|서류|등록|지원서|지원\s*기간")


def find_dates(text: str) -> tuple[str | None, str | None]:
    lines = text.split("\n")
    dated: dict[int, list[str]] = {}
    for m in DATE_FULL.finditer(text):
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if not (1 <= mo <= 12 and 1 <= d <= 31):
            continue
        found = dated.setdefault(text.count("\n", 0, m.start()), [])
        found.append(f"{y:04d}-{mo:02d}-{d:02d}")
        tail = DATE_RANGE_TAIL.match(text, m.end())
        if tail:
            mo2 = int(tail.group(1)) if tail.group(1) else mo
            d2 = int(tail.group(2))
            y2 = y + 1 if mo2 < mo else y
            if 1 <= mo2 <= 12 and 1 <= d2 <= 31 and (y2, mo2, d2) >= (y, mo, d):
                found.append(f"{y2:04d}-{mo2:02d}-{d2:02d}")

    program: list[str] = []
    for i, line in enumerate(lines):
        if not PROGRAM_LABEL.search(line):
            continue
        if i in dated:
            program += dated[i]
        elif len(line.strip()) <= 20:
            for j in range(i + 1, min(i + 4, len(lines))):
                if RECRUIT_WORD.search(lines[j]):
                    break
                if j in dated:
                    while j in dated and not RECRUIT_WORD.search(lines[j]):
                        program += dated[j]
                        j += 1
                    break
    if not program:
        program = [d for i, ds in dated.items() if not RECRUIT_WORD.search(lines[i]) for d in ds]
    if not program:
        program = [d for ds in dated.values() for d in ds]
    if not program:
        return None, None
    return min(program), max(program)


LEADING_DATE = re.compile(r"^\s*20\d{2}\s*[.\-/년]\s*\d{1,2}\s*[.\-/월]\s*\d{1,2}\s*일?"
                          r"(\s*[~∼\-]\s*(\d{1,2}\s*[.\-/월]\s*)?\d{1,2}\s*일?)?\s*")


def find_title(text: str) -> str:
    for line in text.splitlines():
        line = LEADING_DATE.sub("", re.sub(r"\s+", " ", line).strip())
        if len(line) < 4 or re.fullmatch(r"[\d\s.:~\-/()년월일]+", line) or LABEL_LINE.match(line):
            continue
        return line[:40]
    return "(제목 없음)"


def find_summary(text: str, keywords: list[str], n: int = 3) -> str:
    sents = [re.sub(r"\s+", " ", s).strip() for s in re.split(r"(?<=[.!?。])\s+|\n+", text)]
    sents = [s for s in sents if len(s) >= 8 and not re.fullmatch(r"[\d\s.:~\-/()]+", s)
             and not LABEL_LINE.match(s)]
    if not sents:
        return text.strip()[:150]
    scored = [(sum(s.count(k) for k in keywords) - i * 0.01, i) for i, s in enumerate(sents)]
    top = sorted(scored, reverse=True)[:n]
    return " ".join(sents[i] for _, i in sorted(top, key=lambda x: x[1]))[:400]


def count_clue(text: str, clue: str) -> int:
    """단서 단어가 나온 횟수. 영문 단서(ai, sql 등)는 다른 영단어 안에 섞인 것은 세지 않음."""
    clue = clue.lower()
    if clue.isascii():
        return len(re.findall(rf"(?<![a-z]){re.escape(clue)}(?![a-z])", text))
    return text.count(clue)


def score_categories(text: str, title: str, table: dict[str, list[str]]) -> dict[str, int]:
    low, low_title = text.lower(), title.lower()
    scores = {}
    for name, clues in table.items():
        s = sum(count_clue(low, c) + 2 * count_clue(low_title, c) for c in clues)
        if s:
            scores[name] = s
    return scores


def top3(scores: dict[str, float], floor: float = 1 / 3) -> list[str]:
    """점수 상위 3개. 1등 점수의 floor 배(기본 1/3)가 안 되는 약한 분류는 뺌."""
    if not scores:
        return []
    best = max(scores.values())
    if best <= 0:
        return []
    ranked = sorted(scores.items(), key=lambda x: -x[1])
    return [name for name, sc in ranked[:3] if sc >= best * floor]


# ───────── 2-1) 의미 벡터 (임베딩) ─────────
_embedder = None
_embed_failed = False                         # 한 번 실패하면(패키지 없음, 모델을 못 받음) 이번 실행에서는 다시 시도하지 않음
_hint_vectors: dict[str, list[float]] = {}    # 분류 설명 문장의 벡터 (한 번 만들면 다시 씀)


def embed(texts: list[str], kind: str) -> list[list[float]] | None:
    """문장들을 뜻을 담은 숫자 벡터로 바꾼다. kind 는 'query'(문항 · 설명 문장) 또는 'passage'(활동 내용).

    e5 모델은 글 앞에 'query: ' 나 'passage: ' 를 붙여 주어야 제 성능이 난다.
    벡터는 길이를 1 로 맞춰서 돌려주므로, 두 벡터의 내적(dot)이 곧 코사인 유사도다.
    모델을 쓸 수 없으면 한 번 알리고 None 을 돌려준다 (그러면 단어 사전 · 키워드만으로 동작).
    """
    global _embedder, _embed_failed
    if _embed_failed or not texts:
        return None
    try:
        if _embedder is None:
            # 발표 화면이 지저분해지지 않게 라이브러리의 경고 · 진행 막대를 끈다
            for key, value in {"TRANSFORMERS_VERBOSITY": "error", "HF_HUB_DISABLE_SYMLINKS_WARNING": "1",
                               "HF_HUB_DISABLE_PROGRESS_BARS": "1", "HF_HUB_VERBOSITY": "error",
                               "TQDM_DISABLE": "1"}.items():
                os.environ.setdefault(key, value)
            from sentence_transformers import SentenceTransformer
            print(f"  임베딩 모델 로드 중 ({EMBED_MODEL}) ... 처음 한 번은 다운로드로 오래 걸립니다", file=sys.stderr)
            _embedder = SentenceTransformer(EMBED_MODEL)
        vectors = _embedder.encode([f"{kind}: {t}" for t in texts], normalize_embeddings=True,
                                   show_progress_bar=False)
        return [[round(float(x), 5) for x in v] for v in vectors]
    except Exception as e:
        _embed_failed = True
        print(f"[알림] 임베딩 모델을 쓸 수 없어 단어 사전 · 키워드만으로 진행합니다: {e}\n"
              f"       설치:  pip install sentence-transformers", file=sys.stderr)
        return None


def dot(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b))


def index_text(it: dict) -> str:
    """활동을 벡터로 바꿀 때 쓰는 글: 제목 + 내용 + 메모 (웹 화면에서 적은 메모도 뜻에 들어간다)"""
    parts = [it.get("title") or "", it.get("program") or "", it.get("memo") or ""]
    return "\n".join(p for p in parts if p).strip()[:1500]


def index_key(it: dict) -> str:
    """벡터가 어떤 글 · 어떤 모델로 만들어졌는지 나타내는 짧은 표식. 글(메모 등)이나 모델이 바뀌면 달라진다"""
    return hashlib.sha1(f"{EMBED_MODEL}\n{index_text(it)}".encode("utf-8")).hexdigest()[:12]


def ensure_vectors(items: list[dict]) -> bool:
    """벡터가 없거나 낡은(메모를 고쳤거나 모델을 바꾼) 기록에 벡터를 새로 붙인다. 하나라도 바뀌었으면 True"""
    stale = [it for it in items if not it.get("vector") or it.get("vector_of") != index_key(it)]
    if not stale:
        return False
    vectors = embed([index_text(it) for it in stale], "passage")
    if vectors is None:
        return False
    for it, v in zip(stale, vectors):
        it["vector"], it["vector_of"] = v, index_key(it)
    return True


def hint_similarities(vector: list[float] | None, table: dict[str, list[str]],
                      hints: dict[str, str]) -> dict[str, float] | None:
    """벡터 하나(활동이나 문항)와 각 분류 설명 문장의 의미 유사도. 모델을 쓸 수 없으면 None"""
    if vector is None:
        return None
    texts = {name: f"{name}: {hints.get(name, name)}" for name in table}
    missing = [t for t in texts.values() if t not in _hint_vectors]
    if missing:
        vectors = embed(missing, "query")
        if vectors is None:
            return None
        _hint_vectors.update(zip(missing, vectors))
    return {name: dot(vector, _hint_vectors[t]) for name, t in texts.items()}


def blend_scores(clue_scores: dict[str, int], vector: list[float] | None,
                 table: dict[str, list[str]], hints: dict[str, str]) -> dict[str, float]:
    """분류 점수(0~100) = 단어 사전 점수 50% + 의미 유사도 50%.

    두 점수를 먼저 0~1 로 맞춘다. 단어 사전은 가장 높은 분류를 1 로 한 비율이고, 의미 유사도는 분류들 가운데
    가장 먼 것을 0 · 가장 가까운 것을 1 로 편 값이다. 모델을 쓸 수 없으면 단어 사전 점수만 쓴다.
    """
    best = max(clue_scores.values(), default=0)
    clue = {name: (clue_scores.get(name, 0) / best if best else 0.0) for name in table}
    sims = hint_similarities(vector, table, hints)
    if sims is None:
        return {name: round(100 * v, 1) for name, v in clue.items() if v > 0}
    low, high = min(sims.values()), max(sims.values())
    spread = high - low
    scores = {}
    for name in table:
        meaning = (sims[name] - low) / spread if spread > 1e-9 else 0.0
        scores[name] = round(100 * (CLUE_WEIGHT * clue[name] + (1 - CLUE_WEIGHT) * meaning), 1)
    return scores


def analyze(path: Path) -> dict:
    text = extract_text(path)
    if not text.strip():
        raise ValueError("읽을 수 있는 글자가 없습니다")
    title = find_title(text)
    keywords = find_keywords(text)
    start, end = find_dates(text)
    body = "\n".join(l for l in text.splitlines() if title not in l) or text
    item = {"file": path.name, "title": title, "start": start, "end": end, "keywords": keywords,
            "types": [], "skills": [], "scores": {}, "program": find_summary(body, keywords)}
    # 색인: 제목 · 내용을 뜻을 담은 숫자 벡터로 바꾼다 (모델을 쓸 수 없으면 벡터 없이 진행)
    vectors = embed([index_text(item)], "passage")
    vector = vectors[0] if vectors else None
    # 분류: 단어 사전 점수 50% + 분류 설명 문장과의 의미 유사도 50% → 상위 3개
    type_scores = blend_scores(score_categories(text, title, ACTIVITY_TYPES), vector, ACTIVITY_TYPES, TYPE_HINTS)
    skill_scores = blend_scores(score_categories(text, title, CORE_SKILLS), vector, CORE_SKILLS, SKILL_HINTS)
    floor = 1 / 3 if vector is None else 0.5   # 의미 점수가 섞이면 모든 분류에 점수가 붙으므로 기준을 높인다
    item.update(types=top3(type_scores, floor) or [OTHER_TYPE], skills=top3(skill_scores, floor),
                scores={"types": type_scores, "skills": skill_scores})
    if vector is not None:
        item["vector"], item["vector_of"] = vector, index_key(item)
    return item


# ───────── 3) 학년·학기 ─────────
def term_of(day: str) -> tuple[int, int]:
    """'2024-07-10' → (학년도, 학기 번호). 1~2월은 전 학년도의 겨울방학."""
    y, m, d = map(int, day.split("-"))
    md = (m, d)
    if md < (3, 1):
        return y - 1, 3
    if md < (6, 22):
        return y, 0
    if md < (9, 1):
        return y, 1
    if md < (12, 22):
        return y, 2
    return y, 3


def grade_label(day: str | None, admission: int | None) -> tuple[tuple, str]:
    if not day:
        return (9999, 9), "날짜 없음"
    year, term = term_of(day)
    if not admission:
        return (year, term), f"{year}년 {TERM_NAMES[term]}"
    grade = year - admission + 1
    if grade < 1:
        return (year, term), f"입학 전 {TERM_NAMES[term]} ({year})"
    return (year, term), f"{grade}학년 {TERM_NAMES[term]} ({year})"


def status_of(it: dict) -> str:
    end = it.get("end") or it.get("start")
    if not end:
        return ""
    return "완료" if end < date.today().isoformat() else "진행 중·예정"


# ───────── 4) 저장 · 출력 ─────────
def load() -> list[dict]:
    return json.loads(DB.read_text(encoding="utf-8")) if DB.exists() else []


def save(items: list[dict]) -> None:
    text = json.dumps(items, ensure_ascii=False, indent=2)
    # 벡터는 숫자가 수백 개라, 한 줄로 접어서 파일이 지나치게 길어지지 않게 한다
    text = re.sub(r'"vector": \[[^\]]*\]', lambda m: '"vector": ' + re.sub(r"\s+", "", m.group(0)[10:]), text)
    DB.write_text(text, encoding="utf-8")


def load_admission() -> int | None:
    if SETTINGS.exists():
        return json.loads(SETTINGS.read_text(encoding="utf-8")).get("admission_year")
    return None


def save_admission(year: int) -> None:
    SETTINGS.write_text(json.dumps({"admission_year": year}, ensure_ascii=False), encoding="utf-8")


def add_files(files: list[str], show_text: bool) -> int:
    items = {it["file"]: it for it in load()}
    failed = 0
    for f in files:
        path = Path(f)
        if not path.is_file():
            print(f"[오류] 파일이 없습니다: {f}", file=sys.stderr)
            failed += 1
            continue
        print(f"▶ {path.name} 읽는 중...", file=sys.stderr)
        try:
            if show_text:
                print(f"----- 추출한 텍스트 -----\n{extract_text(path)}\n------------------------")
            item = analyze(path)
        except Exception as e:
            print(f"[오류] {path.name}: {e}", file=sys.stderr)
            failed += 1
            continue
        items[item["file"]] = item
        print(f"  기록: {item['start'] or '날짜 없음'} | {item['title']}", file=sys.stderr)
    save(list(items.values()))
    print(f"저장됨: {DB.name} (총 {len(items)}건)\n", file=sys.stderr)
    return failed


def print_item(it: dict, admission: int | None) -> None:
    period = f"{it['start']} ~ {it['end']}" if it.get("end") and it["end"] != it["start"] else (it.get("start") or "날짜 없음")
    status = status_of(it)
    print(f"  ● {it['title']}")
    print(f"    기간: {period}  [{grade_label(it.get('start'), admission)[1]}]" + (f"  {status}" if status else ""))
    print(f"    분야: {', '.join(it.get('keywords', [])) or '(없음)'}")
    print(f"    활동 유형: {', '.join(it.get('types', [])) or '(없음)'}")
    print(f"    핵심 역량: {', '.join(it.get('skills', [])) or '(단서 부족)'}")
    print(f"    내용: {it.get('program') or '(없음)'}")
    print(f"    파일: {it['file']}")


def position(seq: list[str], name: str) -> int:
    return seq.index(name) if name in seq else 98


def show(keyword: str | None, by: str, admission: int | None) -> None:
    items = load()
    if keyword:
        k = keyword.lower()
        items = [it for it in items
                 if any(k in w.lower() for w in it.get("keywords", []) + it.get("types", []) + it.get("skills", []))
                 or k in it["title"].lower() or k in it.get("program", "").lower()]
    if not items:
        print("표시할 기록이 없습니다." + ("" if keyword else "  예: python extract_keywords.py 안내문.pdf"))
        return
    if any("types" not in it for it in items):
        print("※ 예전 기록은 활동 유형·역량이 비어 있습니다. 파일을 다시 넣으면 채워집니다.\n")

    groups: dict[str, list[dict]] = {}
    order: dict[str, tuple] = {}
    for it in sorted(items, key=lambda it: (it.get("start") is None, it.get("start") or "", it["title"])):
        if by == "grade":
            key, label = grade_label(it.get("start"), admission)
            names = [(key, label)]
        elif by == "type":
            names = [(position(list(ACTIVITY_TYPES) + [OTHER_TYPE], t), t) for t in it.get("types") or [OTHER_TYPE]]
        elif by == "skill":
            names = [(position(list(CORE_SKILLS), s), s) for s in it.get("skills") or []] or [(99, "(역량 단서 부족)")]
        else:
            names = [((it.get("start") is None, it.get("start") or ""), it.get("start") or "날짜 없음")]
        for key, label in names:
            groups.setdefault(label, []).append(it)
            order[label] = key

    title = {"grade": "학년·학기별", "type": "활동 유형별", "skill": "핵심 역량별"}.get(by, "날짜별")
    if by == "grade" and not admission:
        print("※ 입학 연도가 없어 연도로 묶었습니다.  예: python extract_keywords.py --admission 2023\n")
    print("=" * 60)
    print(f"{f'{keyword} 검색 결과 · ' if keyword else ''}{title} ({len(items)}건)")
    print("=" * 60)
    for label in sorted(groups, key=lambda l: order[l]):
        print(f"\n[{label}] {len(groups[label])}건")
        for it in groups[label]:
            print_item(it, admission)
    print()


# ───────── 5) 문항으로 활동 찾기 (--ask) ─────────
def search_terms(text: str, skip: set[str] = frozenset()) -> list[str]:
    """키워드 비교에 쓸 낱말들 (명사, 영문은 소문자). 숫자와 흔한 말은 뺀다"""
    return [w.lower() for w in nouns(text) if not w.isdigit() and w not in STOPWORDS and w.lower() not in skip]


def match_text(it: dict) -> str:
    """키워드 비교에 쓰는 활동의 글: 제목 · 내용 · 메모 · 분야 · 활동 유형 · 핵심 역량"""
    parts = [it.get("title") or "", it.get("program") or "", it.get("memo") or ""]
    return "\n".join(parts + (it.get("keywords") or []) + (it.get("types") or []) + (it.get("skills") or []))


def bm25(query: list[str], docs: list[list[str]], k1: float = 1.5, b: float = 0.75) -> list[float]:
    """문항의 낱말이 활동마다 얼마나 들어 있는지 (BM25). 0 = 하나도 없음, 1 = 문항의 낱말이 모두 한 번 이상 나옴.

    여러 활동에 다 나오는 흔한 낱말보다 드문 낱말이 맞았을 때 점수가 크다(idf).
    '행정' 과 '행정체험연수' 처럼 한쪽이 다른 쪽에 들어 있는 낱말도 맞은 것으로 센다.
    """
    terms = list(dict.fromkeys(query))
    if not terms or not docs:
        return [0.0] * len(docs)

    def same(term: str, word: str) -> bool:
        return term == word or (len(term) >= 2 and len(word) >= 2 and (term in word or word in term))

    counts = [{t: sum(n for w, n in Counter(d).items() if same(t, w)) for t in terms} for d in docs]
    average = sum(len(d) for d in docs) / len(docs) or 1.0
    idf = {}
    for t in terms:
        found = sum(1 for c in counts if c[t])
        idf[t] = math.log(1 + (len(docs) - found + 0.5) / (found + 0.5))
    full = sum(idf.values())   # 모든 낱말이 보통 길이의 글에 한 번씩 나왔을 때의 점수
    scores = []
    for d, c in zip(docs, counts):
        length = k1 * (1 - b + b * len(d) / average)
        score = sum(idf[t] * c[t] * (k1 + 1) / (c[t] + length) for t in terms if c[t])
        scores.append(min(1.0, score / full) if full else 0.0)
    return scores


def rate(question: str, items: list[dict]) -> list[dict]:
    """문항과 활동마다의 연관성 (items 와 같은 순서).

    base(0~100) = 의미 유사도 75% + 키워드 일치(BM25) 25%. 벡터가 없는 활동은 키워드 점수만 쓴다.
    """
    qv = embed([question], "query")
    keyword = bm25(search_terms(question, ASK_STOPWORDS), [search_terms(match_text(it)) for it in items])
    rows = []
    for it, kw in zip(items, keyword):
        vector = it.get("vector")
        if qv and vector and len(vector) == len(qv[0]):
            # 유사도(SIM_LOW ~ SIM_HIGH)를 0~1 로 편다
            meaning = min(1.0, max(0.0, (dot(qv[0], vector) - SIM_LOW) / (SIM_HIGH - SIM_LOW)))
            base = MEANING_WEIGHT * meaning + (1 - MEANING_WEIGHT) * kw
        else:
            meaning, base = None, kw
        rows.append({"base": 100 * base, "bonus": 0, "meaning": meaning, "keyword": kw, "why": []})
    return rows


def question_skills(question: str) -> list[str]:
    """문항이 묻는 핵심 역량 (많아야 2개). 활동을 분류할 때와 같은 방법(단어 사전 + 의미 유사도)으로 고른다"""
    qv = embed([question], "query")
    scores = blend_scores(score_categories(question, "", CORE_SKILLS), qv[0] if qv else None,
                          CORE_SKILLS, SKILL_HINTS)
    return top3(scores, 0.7)[:2]


def wider_words(question: str, tags: list[str]) -> list[str]:
    """문항의 낱말과 비슷한 말들: 동의어 사전 + 뽑힌 역량의 단서 단어. 문항에 이미 있는 말은 뺀다"""
    low = question.lower()
    words: list[str] = []
    for word, similar in SYNONYMS.items():
        if word in low:
            words += similar
    for tag in tags:
        words += CORE_SKILLS.get(tag, [])
    return [w for w in dict.fromkeys(words) if w.lower() not in low]


def judge(question: str, items: list[dict]) -> dict:
    """판단 루프: 문항과 연관성 높은 활동을 찾고, 충분하지 않으면 스스로 단계를 밟아 더 찾아본다.

    화면에 바로 찍지 않고 결과를 돌려준다 (명령 줄의 --ask 와 웹 화면의 AI 분류기가 함께 쓴다).
      steps   : 단계마다 한 줄씩 [{"stage": "1단계", "text": "..."}]
      enough  : 연관성 RELEVANT% 이상인 활동을 ENOUGH 건 이상 찾았는지
      results : 연관성 높은 순 TOP_N 건 [{"index": items 안의 위치, "score", "meaning", "keyword", "why", "below"}]
    items 에 벡터가 없거나 낡은 기록이 있으면 여기서 채운다 (저장은 부른 쪽에서 한다: "changed" 가 True 일 때).
    """
    question = " ".join(question.split())
    changed = ensure_vectors(items)
    steps: list[dict] = []

    def say(stage: str, text: str) -> None:
        steps.append({"stage": stage, "text": text})

    def score(row: dict) -> float:
        return min(100.0, row["base"] + row["bonus"])

    def count(rows: list[dict]) -> int:
        return sum(1 for r in rows if score(r) >= RELEVANT)

    # 1단계: 의미 + 키워드로 전체 활동과 비교
    rows = rate(question, items)
    with_meaning = any(r["meaning"] is not None for r in rows)
    how = "의미 75% + 키워드 25%" if with_meaning else "키워드만 (임베딩 모델 없음)"
    say("1단계", f"{how} 로 활동 {len(items)}건과 비교 → 연관성 {RELEVANT}% 이상 {count(rows)}건")
    stage, tags = 1, []

    # 2단계: 문항이 묻는 역량을 뽑아, 그 역량이 붙은 활동을 다시 평가
    if count(rows) < ENOUGH:
        stage, tags = 2, question_skills(question)
        if tags:
            tagged = 0
            for it, row in zip(items, rows):
                hit = [t for t in tags if t in (it.get("skills") or [])]
                if hit:
                    tagged += 1
                    row["bonus"] = TAG_BONUS * len(hit)
                    row["why"].append(f"역량 일치({', '.join(hit)}) +{row['bonus']}%p")
            say("2단계", f"{ENOUGH}건 미만 → 문항에서 역량을 뽑음: {', '.join(tags)} "
                        f"→ 이 역량이 붙은 활동 {tagged}건을 다시 평가 → {RELEVANT}% 이상 {count(rows)}건")
        else:
            say("2단계", f"{ENOUGH}건 미만 → 문항에서 뽑을 역량을 찾지 못해 건너뜀")

    # 3단계: 비슷한 말(동의어)로 문항을 넓혀 다시 비교
    if count(rows) < ENOUGH:
        stage, extra = 3, wider_words(question, tags)
        if extra:
            for row, wide in zip(rows, rate(question + " " + " ".join(extra), items)):
                if wide["base"] > row["base"]:
                    row.update(base=wide["base"], meaning=wide["meaning"], keyword=wide["keyword"])
                    row["why"].append("비슷한 말로 넓혀 찾음")
            shown = ", ".join(extra[:8]) + (" ..." if len(extra) > 8 else "")
            say("3단계", f"아직 {ENOUGH}건 미만 → 비슷한 말로 넓혀 다시 찾음: {shown} → {RELEVANT}% 이상 {count(rows)}건")
        else:
            say("3단계", f"아직 {ENOUGH}건 미만 → 넓힐 비슷한 말이 없어 건너뜀")

    # 4단계: 그래도 부족하면 부족하다고 알리고 되묻는다
    enough = count(rows) >= ENOUGH
    if enough:
        say("판단", f"관련 활동을 충분히 찾았습니다 ({stage}단계에서 멈춤)")
    else:
        say("4단계", f"그래도 연관성 {RELEVANT}% 이상인 활동이 {ENOUGH}건 미만입니다")
        say("판단", "관련 활동이 부족해요. 이 문항에 쓸 만한 다른 활동이 있나요? "
                   "있다면 파일을 넣거나 메모에 경험을 적어 주세요. 아래는 그나마 가까운 활동입니다 (참고용).")

    order = sorted(range(len(items)), key=lambda i: -score(rows[i]))[:TOP_N]
    results = []
    for i in order:
        row = rows[i]
        results.append({"index": i, "score": round(score(row)), "below": score(row) < RELEVANT,
                        "meaning": None if row["meaning"] is None else round(row["meaning"] * 100),
                        "keyword": round(row["keyword"] * 100), "why": row["why"]})
    return {"question": question, "steps": steps, "enough": enough, "results": results, "changed": changed}


def ask(question: str) -> int:
    """--ask: 판단 루프(judge)를 돌리고 그 과정과 결과를 한 줄씩 출력한다."""
    question = " ".join(question.split())
    items = load()
    if not question:
        print("문항이 비어 있습니다.  예: python extract_keywords.py --ask \"팀으로 협업한 경험을 서술하시오\"")
        return 1
    if not items:
        print("저장된 활동이 없습니다. 먼저 파일을 넣어 주세요.  예: python extract_keywords.py 안내문.pdf")
        return 1
    result = judge(question, items)
    if result["changed"]:   # 벡터가 없거나 낡은(메모를 고친) 기록은 지금 채운 것을 저장해 둔다
        save(items)

    print("=" * 60)
    print(f"문항: {question}")
    print("=" * 60)
    for step in result["steps"]:
        print(f"[{step['stage']}] {step['text']}")

    found = result["results"]
    print(f"\n연관성 높은 순 (상위 {len(found)}건)" + ("" if result["enough"] else " · 참고용"))
    for rank, r in enumerate(found, 1):
        it = items[r["index"]]
        print(f"{rank:>2}. {r['score']:3d}%  {it['title']}" + ("  (기준 미만)" if r["below"] else ""))
        print(f"      역량: {', '.join(it.get('skills') or []) or '(단서 부족)'}")
        detail = [f"키워드 {r['keyword']}%"] + r["why"]
        if r["meaning"] is not None:
            detail.insert(0, f"의미 {r['meaning']}%")
        print(f"      근거: {' · '.join(detail)}")
        print(f"      파일: {it['file']}")
    print()
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="문서·이미지에서 프로그램 정보·활동 유형·핵심 역량을 뽑아 자동 기록하고 묶어서 출력")
    ap.add_argument("files", nargs="*", help="PDF, DOCX, TXT, 이미지 파일. 없으면 저장된 기록만 출력")
    ap.add_argument("--by", choices=["date", "grade", "type", "skill"], default="date",
                    help="묶는 기준: date(날짜) grade(학년·학기) type(활동 유형) skill(핵심 역량)")
    ap.add_argument("--admission", type=int, metavar="연도", help="입학 연도 (예: 2023). 한 번 넣으면 기억합니다")
    ap.add_argument("-k", "--keyword", help="이 단어가 들어간 기록만 보기 (유형·역량 이름도 검색)")
    ap.add_argument("--ask", metavar="문항", help="자기소개서 문항과 연관성 높은 활동 찾기 (의미 + 키워드, 부족하면 스스로 더 찾아봄)")
    ap.add_argument("--show-text", action="store_true", help="추출한 원문 텍스트도 출력")
    ap.add_argument("--remove", nargs="+", metavar="파일이름", help="기록에서 빼기")
    ap.add_argument("--clear", action="store_true", help="기록 전부 지우기")
    args = ap.parse_args()

    if args.admission:
        save_admission(args.admission)
        print(f"입학 연도 {args.admission}년으로 저장했습니다.\n")
    if args.clear:
        save([])
        print("기록을 전부 지웠습니다.")
        return 0
    if args.remove:
        names = {Path(f).name for f in args.remove}
        items = load()
        save([it for it in items if it["file"] not in names])
        print(f"{len(items) - len(load())}건 삭제\n")
    failed = add_files(args.files, args.show_text) if args.files else 0
    if args.ask is not None:
        return ask(args.ask) or (1 if failed else 0)
    show(args.keyword, args.by, load_admission())
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())