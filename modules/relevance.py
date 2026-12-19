# ///////////////////////////////////////////////////////////////
#
# 관련도 계산과 메모 읽기 (모델에 맡기지 않고 코드로 한다)
#
#   read_memo(memo)             메모에서 "~빼고"로 적은 낱말, 팀·개인 선호, 그 밖의 낱말을 읽는다 → MemoRules
#   blocked_word(item, rules)   빼 달라고 한 낱말 가운데 이 공고에 해당하는 것. 없으면 None
#   rate(item, profile, rules)  (관련도 점수, [이유 문장]). 점수가 클수록 프로필과 많이 맞는다
#   fit(score)                  점수 → "높음" | "보통" | "낮음"
#
# 관련도 점수
#   관심 분야가 겹침            분야 하나에 3점
#   학과와 관련                 2점 (우리 학과 게시판에 올라왔거나, 글에 학과 이름의 낱말이 있음)
#   단과대학과 관련             1점 (학과 점수가 없을 때만)
#   메모의 팀·개인 선호와 맞음  2점 (공고의 team 항목) / 1점 (글에 팀 활동이 나옴)
#   메모에 적은 낱말이 있음     낱말 하나에 1점, 최대 2점
#
# 메모에서 빼 달라고 읽는 말:  "AI 빼고", "AI, 코딩은 제외", "봉사 말고", "창업 관련은 싫어"
#   - 그 말 바로 앞에 적힌 낱말만 뺀다. "팀활동 위주 AI 관련된것 빼고" → AI 만 뺀다.
#   - 뜻이 같은 낱말 몇 가지는 같이 본다 (SAME_WORDS). 영문 낱말은 낱말 단위로만 맞춘다.
#   - 공고 글(제목·요약·대상·혜택)과 분야 태그에 그 낱말이 없으면 걸러내지 못한다 (포스터 그림뿐인 공고 등).
#
# 화면도 파일도 네트워크도 쓰지 않는다. 받은 값만 계산한다.
#
# ///////////////////////////////////////////////////////////////

import re
from collections import namedtuple

# excluded: [(화면에 보일 낱말, 정규식)]   team: "team" | "individual" | None   words: [(낱말, 정규식)]
MemoRules = namedtuple("MemoRules", "excluded team words")

POINTS_INTEREST = 3
POINTS_DEPARTMENT = 2
POINTS_COLLEGE = 1
POINTS_TEAM_FIELD = 2
POINTS_TEAM_TEXT = 1
POINTS_MEMO_WORD = 1
MEMO_WORD_CAP = 2
FIT_HIGH = 5   # 이 점수부터 "높음" (관심 분야 + 학과, 또는 관심 분야 둘)
FIT_MID = 2    # 이 점수부터 "보통"

# 뜻이 같아서 같이 보는 낱말
SAME_WORDS = (
    ("AI", "인공지능", "에이아이"),
    ("SW", "소프트웨어"),
    ("코딩", "프로그래밍"),
    ("공모전", "경진대회", "콘테스트"),
    ("창업", "스타트업"),
    ("인턴", "인턴십", "현장실습"),
)

_EXCLUDE = re.compile(r"빼\s*(?:고|줘|주|달|면|서)\w*|뺀|빼(?![가-힣])|제외\w*|말고|싫\w*|관심\s*없\w*|필요\s*없\w*")
_KEEP = re.compile(r"(?:빼|제외하|제외시키)지\s*(?:말|마|않)\w*")   # "AI 빼지 말고"는 빼 달라는 말이 아니다
_CLAUSE = re.compile(r"[\n.!?;]+")
_SEPARATORS = re.compile(r"[,·ㆍ・/&+]+")
_PUNCT = " \t,.·ㆍ・/&+()[]{}<>'\"“”‘’~!?:;-"
_JOINERS = ("이랑", "하고", "이나", "와", "과", "랑", "나")                  # "A와 B"처럼 다음 낱말로 잇는 말
_PARTICLES = _JOINERS + ("으로", "에서", "로", "에", "의", "은", "는", "이", "가", "을", "를", "도", "만")
_JOIN_WORDS = {"그리고", "및", "또는", "혹은", "또"}
_TAILS = ("관련", "활동", "분야", "계열", "쪽")                              # "봉사활동" → "봉사"
_WHOLE_WORDS = {"대외활동"}                                                  # 꼬리말을 떼면 안 되는 낱말
_FILLER = re.compile(r"^(?:관련\w*|것|것들|거|건|걸|쪽|분야|계열|종류|내용|같은|들어간|들어있는|있는|하는|되는|"
                     r"위주\w*|전부|모두|다|좀|제발|등|공고|활동|프로그램|행사|과목|수업)$")
_STOP = re.compile(r"^(?:위주\w*|중심\w*|좋\w*|원해\w*|원함|원합\w*|싶\w*|하고|있\w*|없\w*|추천\w*|공고|활동|"
                   r"프로그램|주로|많이|조금|좀|그리고|또는|및|관심\w*|참여\w*|참가\w*|해보\w*|하는|하기|할|수|"
                   r"것|거|등|가능\w*|우선|먼저|위한|대한|관련\w*|경험\w*|보고|찾\w*|해요|합니다|해줘|주세요|"
                   r"부탁\w*|학년|학기|이번|요즘|나는|저는|제가|내가|위해|통해|같은|정도|정말|너무|아주|되는|"
                   r"되면|도움\w*|쌓\w*|준비\w*|중|때|더|잘|꼭|다|안|못)$")
_TEAM = re.compile(r"팀|조별|단체|협업")
_SOLO = re.compile(r"개인|혼자")
# 공고 글에서 팀 활동을 가리키는 말 ("취업지원팀" 같은 부서 이름은 세지 않는다)
_TEAM_TEXT = re.compile(r"팀\s*(?:구성|단위|별|원|당|으로|프로젝트|활동|기반|참가|참여)|"
                        r"\d\s*(?:인|명)\s*(?:이내|이하|이상)?(?:의)?\s*(?:1|한)?\s*팀|(?:1|한)\s*팀|팀플|조별")
_DEPARTMENT_END = re.compile(r"(?:전공|대학|계열|과|부)$")   # "컴퓨터공학과" → "컴퓨터공학"
_NAME_SPLIT = re.compile(r"[\s·ㆍ・,/()]+")


def fit(score):
    return "높음" if score >= FIT_HIGH else "보통" if score >= FIT_MID else "낮음"


# 메모 읽기
# ///////////////////////////////////////////////////////////////
def read_memo(memo):
    targets, rest = [], []
    for clause in _CLAUSE.split(_KEEP.sub(" ", str(memo or ""))):
        start = 0
        for match in _EXCLUDE.finditer(clause):
            words, before = _words_before(clause[start:match.start()])
            targets.extend(words)
            rest.append(before)
            start = match.end()
        rest.append(clause[start:])
    rest = " ".join(rest)

    # "팀 활동 빼고"는 낱말을 거르는 게 아니라 개인 활동을 바란다는 뜻으로 읽는다 (반대도 같다)
    wants_team = bool(_TEAM.search(rest)) or any(_SOLO.search(w) for w in targets)
    wants_solo = bool(_SOLO.search(rest)) or any(_TEAM.search(w) for w in targets)
    team = None if wants_team == wants_solo else "team" if wants_team else "individual"

    excluded = _entries(w for w in targets if not _TEAM.search(w) and not _SOLO.search(w))
    words = []
    for token in rest.split():
        for part in _SEPARATORS.split(token):
            core = part.strip(_PUNCT)
            if len(core) < 2 or _TEAM.search(core) or _SOLO.search(core):
                continue
            if any(_STOP.match(form) or _FILLER.match(form) for form in _bare(core)):
                continue   # "위주", "좋아요" 같은 흔한 말은 낱말로 치지 않는다
            words.append(core)
    return MemoRules(excluded, team, _entries(words))


def _words_before(segment):
    """'빼고' 같은 말 바로 앞에 적힌 낱말들과, 그 앞에 남은 글.
    "팀활동 위주 A, B랑 C 관련된 것" → (["C", "B", "A"], "팀활동 위주")"""
    tokens = segment.split()
    words = []
    i = len(tokens) - 1
    while True:
        while i >= 0 and _is_filler(tokens[i]):   # "관련된 것" 같은 말은 건너뛴다
            i -= 1
        if i < 0:
            break
        words.extend(_split(tokens[i]))
        i -= 1
        j = i
        while j >= 0 and tokens[j].strip(_PUNCT) in _JOIN_WORDS:
            j -= 1
        if j >= 0 and (j < i or _joiner(tokens[j]) is not None):   # "A 그리고 B", "A, B", "A와 B"
            i = j
            continue
        break
    return words, " ".join(tokens[:i + 1])


def _bare(core):
    """조사를 뗀 꼴들(한 글자만 남아도 된다). "것은" → ["것은", "것"]. 군말인지 볼 때만 쓴다."""
    forms = [core]
    for particle in _PARTICLES:
        if core.endswith(particle) and len(core) > len(particle):
            forms.append(core[:-len(particle)])
    return forms


def _is_filler(token):
    core = token.strip(_PUNCT)
    return not core or any(_FILLER.match(form) for form in _bare(core))


def _joiner(token):
    """이 낱말이 다음 낱말과 이어져 있으면 잇는 말("와", "," …). 아니면 None."""
    if token.rstrip()[-1:] in ",·ㆍ・/&+":
        return ""
    core = token.strip(_PUNCT)
    return next((j for j in _JOINERS if core.endswith(j) and len(core) - len(j) >= 2), None)


def _split(token):
    """낱말 하나에 붙여 쓴 여러 낱말을 나눈다. "AI·SW" → ["AI", "SW"]. 잇는 말은 뗀다("AI와" → "AI")."""
    joiner = _joiner(token)
    parts = [p.strip(_PUNCT) for p in _SEPARATORS.split(token)]
    parts = [p for p in parts if p]
    if joiner and parts:
        parts[-1] = parts[-1][:-len(joiner)]
    return [p for p in parts if len(p) >= 2 and not _is_filler(p)]


def _variants(core):
    """(화면에 보일 꼴, 글에서 찾아볼 꼴들). 조사와 꼬리말을 뗀 꼴까지 찾아본다.
    "AI에는" → ("AI", ["AI에는", "AI에", "AI"]),  "봉사활동은" → ("봉사활동", ["봉사활동은", "봉사활동", "봉사"])
    끝 글자가 조사인지 낱말의 일부인지 알 수 없어서 떼기 전 꼴도 같이 본다. 두 글자가 안 되는 꼴은 버린다."""
    forms = [core]
    for _ in range(2):
        last = forms[-1]
        particle = next((p for p in _PARTICLES if last.endswith(p) and len(last) - len(p) >= 2), None)
        if particle is None:
            break
        forms.append(last[:-len(particle)])
    shown = forms[-1]
    if shown not in _WHOLE_WORDS:
        for tail in _TAILS:
            if shown.endswith(tail) and len(shown) - len(tail) >= 2:
                forms.append(shown[:-len(tail)])
    return shown, forms


def _entries(words):
    """[(화면에 보일 낱말, 그 낱말과 뜻이 같은 말까지 찾는 정규식)]. 같은 낱말은 한 번만."""
    entries, seen = [], set()
    for word in words:
        shown, forms = _variants(word)
        if shown.lower() in seen:
            continue
        seen.add(shown.lower())
        for form in list(forms):
            for group in SAME_WORDS:
                if form.lower() in (g.lower() for g in group):
                    forms.extend(g for g in group if g not in forms)
        entries.append((shown, _pattern(forms)))
    return entries


def _pattern(words, ignore_case=True):
    """낱말 가운데 하나라도 있으면 맞는 정규식. 영문 낱말은 낱말 단위로만 맞춘다("AI"가 "MAIN"에 맞지 않게).
    메모에 "ai"라고 적어도 "AI"를 찾도록 대소문자는 가리지 않는다."""
    parts = [rf"(?<![A-Za-z]){re.escape(w)}(?![A-Za-z])" if w.isascii() else re.escape(w) for w in words]
    return re.compile("|".join(parts), re.IGNORECASE if ignore_case else 0)


# 공고에 적용
# ///////////////////////////////////////////////////////////////
def _item_text(item):
    """낱말을 찾아볼 글: 제목 + 공고 글(없으면 요약·대상·혜택) + 주최 + 분야 태그"""
    body = item.get("text") or " ".join(str(item.get(k) or "") for k in ("summary", "eligibility", "benefit"))
    return " ".join([str(item.get("title") or ""), body, str(item.get("organizer") or ""),
                     " ".join(map(str, item.get("tags") or []))])


def blocked_word(item, rules):
    text = _item_text(item)
    return next((shown for shown, pattern in rules.excluded if pattern.search(text)), None)


def rate(item, profile, rules):
    text = _item_text(item)
    score, why = 0, []

    interests = profile.get("interests") or []
    overlap = [tag for tag in item.get("tags") or [] if tag in interests]
    if overlap:
        score += POINTS_INTEREST * len(overlap)
        why.append(f"관심 분야에 해당해요({', '.join(overlap)}).")

    stems = _stems(profile.get("department")) + _stems(profile.get("major"))
    board = str(item.get("board") or "")
    word = _first_in(stems, text)
    if _first_in(stems, board):
        score += POINTS_DEPARTMENT
        why.append("우리 학과 게시판에 올라온 공고예요.")
    elif word:
        score += POINTS_DEPARTMENT
        why.append(f"학과와 관련된 낱말이 있어요({word}).")
    else:
        word = _first_in(_stems(profile.get("college")), text + " " + board)
        if word:
            score += POINTS_COLLEGE
            why.append(f"단과대학과 관련된 낱말이 있어요({word}).")

    if rules.team:
        wanted = ("team", "both") if rules.team == "team" else ("individual", "both")
        how = "팀으로" if rules.team == "team" else "개인으로"
        if item.get("team") in wanted:
            score += POINTS_TEAM_FIELD
            why.append(f"메모에 적은 대로 {how} 참가할 수 있어요.")
        elif rules.team == "team" and item.get("team") != "individual" and _TEAM_TEXT.search(text):
            score += POINTS_TEAM_TEXT
            why.append("글에 팀 활동이 나와요(메모: 팀 활동).")

    found = [shown for shown, pattern in rules.words if pattern.search(text)]
    if found:
        score += min(MEMO_WORD_CAP, POINTS_MEMO_WORD * len(found))
        why.append(f"메모에 적은 낱말이 있어요({', '.join(found[:3])}).")
    return score, why


def _stems(name):
    """학과·단과대학 이름에서 찾아볼 낱말.
    "컴퓨터공학과" → ["컴퓨터공학", "컴퓨터"], "간호학과" → ["간호학", "간호"], "IT대학" → ["IT"]"""
    stems = []
    for part in _NAME_SPLIT.split(str(name or "")):
        stem = _DEPARTMENT_END.sub("", part)
        if len(stem) < 2:
            continue
        stems.append(stem)
        if stem.endswith("과학"):   # "생명과학"에서 "학"을 떼면 낱말이 아니다
            continue
        for tail in ("공학", "학"):
            if stem.endswith(tail) and len(stem) - len(tail) >= 2:
                stems.append(stem[:-len(tail)])
                break
    return stems


def _first_in(words, text):
    return next((w for w in words if _pattern([w], ignore_case=False).search(text)), None)
