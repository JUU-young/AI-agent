#!/usr/bin/env python3
"""드래그 앤 드롭 웹 화면 — 파일을 올리면 extract_keywords.py 로 분석해서 저장

실행:
    python app.py        →  브라우저에서 http://127.0.0.1:5000

- 올린 파일은 uploads/ 폴더에 저장
- 분석 결과는 activities.json 에 저장 (터미널 버전과 같은 기록을 같이 씀)
- 기록은 프로그램 진행 날짜순 타임라인(세로선 + 동그라미)으로 '프로그램 이름 - 날짜' 상자를 보여 주고,
  누르면 등록한 파일이 든 상자가 펼쳐지면서 동그라미가 커짐
- 펼치면 활동 유형 · 핵심 역량 · 분야 · 내용도 나오고, 파일마다 '읽기' 로 새 탭에서 열어 보거나
  '저장' 으로 올린 원본을 내려받을 수 있음
- 줄 오른쪽의 '삭제' 로 기록과 올린 파일을 함께 지움
- 상세검색: 기간(언제부터 ~ 언제까지), 활동 유형, 핵심 역량을 골라 맞는 기록만 볼 수 있음
- 이미지는 글자를 읽지 않고(OCR 안 함) 파일만 저장한다. 이미지만 올리면 제목은 파일 이름이 되고,
  문서와 함께 묶으면 문서에서 뽑은 기록에 딸려 저장됨. 기록을 펼치면 사진이 미리보기로 나옴
- '타임라인 이미지로 저장' 으로 지금 보이는 타임라인을 PNG 그림 파일로 내려받을 수 있음
- 파일을 올리면 '올릴 파일' 목록에 모이고, '등록' 을 눌러야 분석·저장한다
- 등록할 때 메모를 함께 적을 수 있다. 메모는 분석에 쓰지 않고 기록의 memo 에 그대로 남는다
- 등록한 뒤에도 기록을 펼쳐 '메모 수정'(없으면 '메모 쓰기')으로 메모를 고치거나 지울 수 있다
- 모은 파일들은 한 묶음(기록 1건)으로 저장 — 화면의 체크를 끄면 파일마다 따로 기록
- 등록할 때 문서에서 신청(모집·접수) 기간도 찾아 apply_start · apply_end 로 남긴다. 화면은 아직 오지 않은
  신청 시작 · 신청 마감 · 프로그램 시작 날짜를 '다가오는 일정' 카드, 종 모양 버튼, 타임라인 딱지,
  등록 직후의 안내 줄로 알려 준다

묶음 기록은 activities.json 에 이렇게 남는다 (file 은 기록을 구분하는 이름, files 는 실제 파일 목록):
    {"file": "공고문.pdf + 포스터.jpg", "files": ["공고문.pdf", "포스터.jpg"], "title": ..., ...}
"""
from __future__ import annotations

import json
import os
import re
import tempfile
import threading
from pathlib import Path

from flask import Flask, Response, jsonify, request, send_from_directory

import extract_keywords as ek

UPLOADS = Path(__file__).with_name("uploads")
ALLOWED = {".pdf", ".docx"} | ek.IMAGE_EXT | ek.TEXT_EXT
MAX_MB = 50
MEMO_MAX = 2000  # 기록에 남기는 메모의 최대 글자 수
# 상세검색에 체크박스로 보여 줄 분류 이름들 (extract_keywords.py 의 사전 순서 그대로).
# 사전이 없는 예전 버전이면 비워 두고, 화면이 기록에 나온 값만으로 체크박스를 만든다
FILTER_OPTIONS = {
    "types": list(getattr(ek, "ACTIVITY_TYPES", {})) + ([ek.OTHER_TYPE] if hasattr(ek, "OTHER_TYPE") else []),
    "skills": list(getattr(ek, "CORE_SKILLS", {})),
}

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = MAX_MB * 1024 * 1024
analyze_lock = threading.Lock()  # OCR·형태소 분석은 한 번에 하나씩
db_lock = threading.Lock()       # activities.json 읽기·쓰기가 겹치지 않게


def safe_name(raw: str) -> str:
    """폴더 경로와 윈도우에서 못 쓰는 글자만 뺀 파일 이름 (한글은 그대로 둠)"""
    name = Path(raw.replace("\\", "/")).name
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .")


@app.get("/")
def index():
    return PAGE


def discard(path: Path) -> None:
    """파일 지우기. 윈도우에서 아직 열려 있어 못 지우면 넘어감 (임시 파일은 다음 실행 때 정리)"""
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass


@app.get("/api/items")
def items():
    with db_lock:
        data = [public(it) for it in ek.load()]
    # 프로그램 진행 날짜(start)가 빠른 순, 날짜를 못 찾은 기록은 맨 뒤
    data.sort(key=lambda it: (it["start"] is None, it["start"] or "", it["title"]))
    for it in data:
        # 화면의 '읽기' 버튼용: uploads/ 에 실제로 있는 파일만 알려 준다 (activities.json 에는 저장하지 않는 값)
        it["readable"] = [f for f in record_files(it) if safe_name(f) == f and (UPLOADS / f).is_file()]
    return jsonify(data)


@app.get("/files/<name>")
def read_file(name: str):
    """'읽기' 버튼: uploads/ 에 저장된 파일을 브라우저에서 보여 준다.

    주소 뒤에 ?download=1 을 붙이면('저장' 버튼) 보여 주는 대신 올린 원본 그대로 내려받게 한다.
    """
    ext = Path(name).suffix.lower()
    if safe_name(name) != name or ext not in ALLOWED or not (UPLOADS / name).is_file():
        return Response("파일을 찾을 수 없습니다", status=404, mimetype="text/plain")
    if request.args.get("download"):
        # 저장: 형식에 상관없이 원본 파일을 같은 이름으로 내려받는다 (DOCX 도 글자가 아니라 DOCX 그대로)
        resp = send_from_directory(UPLOADS, name, as_attachment=True, download_name=name)
    elif ext == ".docx" or ext in ek.TEXT_EXT:
        # 브라우저가 바로 못 여는 DOCX 와, 인코딩이 제각각인 글 파일은 추출한 글자로 보여 준다
        try:
            text = ek.extract_text(UPLOADS / name)
        except Exception as e:
            return Response(f"파일을 읽지 못했습니다: {e}", status=422, mimetype="text/plain")
        resp = Response(text, mimetype="text/plain")
    else:
        resp = send_from_directory(UPLOADS, name)  # PDF·이미지는 원본 그대로
    resp.headers["X-Content-Type-Options"] = "nosniff"  # 내용을 보고 다른 형식으로 해석하지 않게
    return resp


def public(it: dict) -> dict:
    """화면에 보낼 기록. 문항 검색용 임베딩 벡터(숫자 수백 개)처럼 화면이 쓰지 않는 값은 뺀다"""
    return {k: v for k, v in it.items() if k not in ("vector", "vector_of")}


def record_files(it: dict) -> list[str]:
    """기록에 딸린 파일 이름들 (묶음 기록이면 여러 개)"""
    files = it.get("files")
    if not isinstance(files, list) or not files:
        files = [it["file"]]
    return [f for f in files if isinstance(f, str)]


@app.post("/api/delete")
def delete():
    data = request.get_json(silent=True)
    name = data.get("file") if isinstance(data, dict) else None
    if not isinstance(name, str) or not name:
        return jsonify(error="지울 기록을 알 수 없습니다"), 400
    with db_lock:
        records = ek.load()
        kept = [it for it in records if it["file"] != name]
        if len(kept) == len(records):
            return jsonify(error="이미 지워진 기록입니다"), 404
        ek.save(kept)
        in_use = {f for it in kept for f in record_files(it)}
        for it in records:
            if it["file"] != name:
                continue
            for f in record_files(it):
                # uploads/ 안의 파일이고, 남은 다른 기록이 쓰지 않을 때만 같이 지움
                if f not in in_use and safe_name(f) == f:
                    discard(UPLOADS / f)
    return jsonify(ok=True)


def clean_memo(raw: str) -> str:
    """메모를 저장할 모양으로 다듬는다: 줄바꿈을 \\n 으로 맞추고, 앞뒤 빈칸을 떼고, 너무 길면 자른다"""
    return raw.replace("\r\n", "\n").strip()[:MEMO_MAX]


@app.post("/api/memo")
def set_memo():
    """이미 등록한 기록의 메모를 고친다. 빈 메모를 보내면 메모를 지운다."""
    data = request.get_json(silent=True)
    name = data.get("file") if isinstance(data, dict) else None
    memo = data.get("memo") if isinstance(data, dict) else None
    if not isinstance(name, str) or not name or not isinstance(memo, str):
        return jsonify(error="고칠 기록을 알 수 없습니다"), 400
    memo = clean_memo(memo)
    with db_lock:
        records = ek.load()
        target = next((it for it in records if it["file"] == name), None)
        if target is None:
            return jsonify(error="이미 지워진 기록입니다"), 404
        if memo:
            target["memo"] = memo
        else:
            target.pop("memo", None)
        ek.save(records)
    return jsonify(ok=True, memo=memo)


ASK_MAX = 500   # AI 분류기에 넣을 수 있는 프롬프트(문항) 최대 글자 수
ask_lock = threading.Lock()   # AI 분류는 한 번에 하나씩 (모델을 두 번 불러오지 않게)


@app.post("/api/ask")
def ask():
    """AI 분류기: 프롬프트(자기소개서 문항 등)와 연관성 높은 기록을 판단 루프로 찾는다 (extract_keywords --ask 와 같은 방법).

    모델을 처음 불러오는 동안 다른 요청이 멈추지 않도록, 계산은 잠금 밖에서 하고
    새로 만든 벡터만 잠금 안에서 저장한다 (그 사이 메모가 바뀐 기록은 건드리지 않는다).
    """
    data = request.get_json(silent=True)
    question = data.get("question") if isinstance(data, dict) else None
    if not isinstance(question, str) or not question.strip():
        return jsonify(error="프롬프트를 적어 주세요"), 400
    question = question.strip()[:ASK_MAX]
    with db_lock:
        records = ek.load()
    if not records:
        return jsonify(error="저장된 기록이 없습니다. 먼저 파일을 등록해 주세요"), 400
    with ask_lock:
        result = ek.judge(question, records)
    if result["changed"]:
        fresh = {it["file"]: it for it in records if it.get("vector")}
        with db_lock:
            latest = ek.load()
            for it in latest:
                new = fresh.get(it["file"])
                if new and new.get("vector_of") == ek.index_key(it):
                    it["vector"], it["vector_of"] = new["vector"], new["vector_of"]
            ek.save(latest)
    found = []
    for r in result["results"]:
        it = records[r["index"]]
        found.append({"file": it["file"], "title": it.get("title") or it["file"], "start": it.get("start"),
                      "end": it.get("end"), "skills": it.get("skills") or [], "types": it.get("types") or [],
                      "score": r["score"], "below": r["below"], "meaning": r["meaning"],
                      "keyword": r["keyword"], "why": r["why"]})
    return jsonify(question=result["question"], steps=result["steps"], enough=result["enough"],
                   results=found, relevant=ek.RELEVANT)


def read_upload(f, name: str) -> tuple[Path | None, str]:
    """올라온 파일 하나를 uploads/ 에 임시 이름으로 받아 글자를 추출한다.

    이미지는 글자를 읽지 않고(OCR 을 돌리지 않고) 파일만 받는다. 이때 추출한 글자는 빈 문자열.
    성공하면 (임시 경로, 추출한 글자), 실패하면 (None, 오류 메시지).
    임시 이름으로 받는 이유: 기록까지 성공했을 때만 제자리에 두어, 실패한 파일이 기존 파일을 덮지 않게.
    """
    if not name:
        return None, "파일 이름을 알 수 없습니다"
    ext = Path(name).suffix.lower()
    if ext not in ALLOWED:
        return None, f"지원하지 않는 형식입니다: {ext or name} (PDF, DOCX, TXT, 이미지만 가능)"
    fd, tmp_path = tempfile.mkstemp(dir=UPLOADS, prefix=".tmp-", suffix=ext)
    os.close(fd)
    tmp = Path(tmp_path)
    text, error = "", None
    try:
        f.save(tmp)
        if ext not in ek.IMAGE_EXT:  # 이미지는 읽지 않고 저장만 한다
            with analyze_lock:
                text = ek.extract_text(tmp)
    except Exception as e:
        error = str(e) or type(e).__name__
    if error is not None:
        # except 밖에서 지운다: 예외가 살아 있는 동안은 분석기가 파일을 열고 있어 윈도우에서 삭제가 막힘
        discard(tmp)
        return None, error
    return tmp, text


def analyze_joined(text: str) -> dict:
    """이어 붙인 글자를 extract_keywords.analyze 로 분석한다.

    analyze 는 파일 경로를 받으므로 글자를 임시 .txt 로 써서 넘긴다.
    extract_keywords.py 를 통째로 바꿔도 analyze(경로) 만 있으면 그대로 동작하게 하려는 것.
    """
    fd, tmp_path = tempfile.mkstemp(dir=UPLOADS, prefix=".tmp-", suffix=".txt")
    tmp = Path(tmp_path)
    try:
        with os.fdopen(fd, "wb") as out:  # 바이트로 써서 줄바꿈이 \r\n 으로 바뀌지 않게
            out.write(text.encode("utf-8", "replace"))
        with analyze_lock:
            item = ek.analyze(tmp)
    finally:
        discard(tmp)
    item.pop("file", None)  # 임시 파일 이름이 들어 있으므로 뺌. 진짜 이름은 부르는 쪽에서 붙임
    return item


def photo_record(title: str) -> dict:
    """이미지만 올렸을 때의 기록. 제목만 있고 날짜·키워드·내용은 비어 있다."""
    item = {"title": title, "start": None, "end": None, "keywords": []}
    if hasattr(ek, "OTHER_TYPE"):  # 활동 유형·핵심 역량을 쓰는 버전이면 그 칸도 채워 둔다
        item.update(types=[ek.OTHER_TYPE], skills=[])
    item["program"] = ""
    return item


# ── 신청(모집·접수) 기간 찾기 ──
# 날짜 모양은 extract_keywords.py 의 것과 같다. 그 파일을 통째로 바꿔도 되도록 여기에 따로 둔다
DATE_FULL = re.compile(r"(20\d{2})\s*[.\-/년]\s*(\d{1,2})\s*[.\-/월]\s*(\d{1,2})\s*일?")
# '2026. 12. 9.(수) ~ 12. 21.(월)' 의 뒤쪽 날짜. 요일과 시각(09:00, 18시)이 끼어 있어도 된다
DATE_RANGE_TAIL = re.compile(
    r"\.?[^\S\n]*(?:\([월화수목금토일](?:요일)?\))?[^\S\n]*(?:\d{1,2}\s*(?::\s*\d{2}|시(?:\s*\d{1,2}\s*분)?))?"
    r"(?:\s*[~∼]|[^\S\n]*[\-–])\s*(?:(\d{1,2})\s*[.\-/월]\s*)?(\d{1,2})(?!\s*[:시\d])\s*일?")
# 신청 기간을 알리는 이름표: 신청기간 · 모집 일정 · 접수 마감 · 지원서 접수 ...
APPLY_LABEL = re.compile(
    r"(모집|접수|신청서?|지원서?|원서)\s*(접수\s*)?(기간|일정|일시|일자|마감|기한)"
    r"|(지원서|신청서|원서|서류)\s*접수")
DEADLINE_WORD = re.compile(r"까지|마감|기한")


def dates_by_line(text: str) -> dict[int, list[str]]:
    """줄 번호 → 그 줄에서 찾은 날짜들('YYYY-MM-DD'). '~' 로 이어진 범위면 뒤쪽 날짜도 넣는다"""
    found: dict[int, list[str]] = {}
    for m in DATE_FULL.finditer(text):
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if not (1 <= mo <= 12 and 1 <= d <= 31):
            continue
        days = found.setdefault(text.count("\n", 0, m.start()), [])
        days.append(f"{y:04d}-{mo:02d}-{d:02d}")
        tail = DATE_RANGE_TAIL.match(text, m.end())
        if tail:
            mo2 = int(tail.group(1)) if tail.group(1) else mo
            d2 = int(tail.group(2))
            y2 = y + 1 if mo2 < mo else y  # '12. 22 ~ 1. 4' 처럼 해가 넘어가는 경우
            if 1 <= mo2 <= 12 and 1 <= d2 <= 31 and (y2, mo2, d2) >= (y, mo, d):
                days.append(f"{y2:04d}-{mo2:02d}-{d2:02d}")
    return found


def find_apply(text: str) -> tuple[str | None, str | None]:
    """신청(모집·접수) 기간을 찾는다: (시작, 마감). 마감 날짜만 적힌 문서면 (None, 마감), 못 찾으면 (None, None).

    '신청기간 : 2026. 12. 1.(화) ~ 12. 14.(월)' 처럼 이름표와 날짜가 한 줄에 있으면 그 날짜를 쓰고,
    포스터처럼 '모집 일정' 만 따로 한 줄이면 바로 아래 세 줄 안에서 처음 나오는 날짜를 쓴다.
    """
    lines = text.split("\n")
    dated = dates_by_line(text)
    found: list[str] = []
    only_deadline = True  # 날짜가 하나뿐이고 '까지 · 마감' 이라고 적혀 있으면 마감 날짜로 본다
    for i, line in enumerate(lines):
        if not APPLY_LABEL.search(line):
            continue
        at = i if i in dated else None
        if at is None and len(line.strip()) <= 20:
            at = next((j for j in range(i + 1, min(i + 4, len(lines))) if j in dated), None)
        if at is None:
            continue
        found += dated[at]
        if len(dated[at]) > 1 or not DEADLINE_WORD.search(line + lines[at]):
            only_deadline = False
    if not found:
        return None, None
    first, last = min(found), max(found)
    return (None, last) if first == last and only_deadline else (first, last)


def text_layer(path: Path) -> str:
    """원본 파일의 글자를 가볍게 읽는다 (예전 기록의 신청 기간을 채울 때 씀).

    글자가 들어 있는 PDF · DOCX · 글 파일만 읽는다. 스캔 PDF 와 이미지는 OCR 이 오래 걸려서 읽지 않는다.
    """
    ext = path.suffix.lower()
    if ext in ek.IMAGE_EXT:
        return ""
    if ext == ".pdf":
        from pypdf import PdfReader
        return "\n".join((p.extract_text() or "") for p in PdfReader(str(path)).pages)
    return ek.extract_text(path)


def backfill_apply() -> None:
    """신청 기간을 찾기 전에 등록한 기록을 한 번 채운다 (서버를 켤 때 실행).

    uploads/ 에 남아 있는 원본을 다시 읽어 apply_start · apply_end 를 넣는다. 못 찾은 기록에도 빈 값(None)을
    넣어 두어, 다음에 켤 때 같은 파일을 또 읽지 않게 한다.
    """
    with db_lock:
        records = ek.load()
        changed = False
        for it in records:
            if "apply_start" in it or "apply_end" in it:
                continue
            texts = []
            for name in record_files(it):
                path = UPLOADS / name
                if safe_name(name) != name or not path.is_file():
                    continue
                try:
                    texts.append(text_layer(path))
                except Exception:
                    pass  # 읽지 못한 파일은 건너뛴다
            it["apply_start"], it["apply_end"] = find_apply("\n".join(texts))
            changed = True
        if changed:
            ek.save(records)


@app.post("/api/upload")
def upload():
    """요청 하나 = 기록 1건. 파일이 여러 개 오면 글자를 이어 붙여 한 묶음으로 기록한다."""
    uploaded = [f for f in request.files.getlist("file") if f.filename]
    if not uploaded:
        return jsonify(error="파일이 없습니다"), 400
    # 등록할 때 함께 적은 메모 (분석에는 쓰지 않고 기록에 그대로 남긴다)
    memo = clean_memo(request.form.get("memo") or "")

    UPLOADS.mkdir(exist_ok=True)
    ready: list[tuple[str, Path, str]] = []  # (파일 이름, 임시 경로, 추출한 글자)
    skipped: list[dict] = []                 # 읽지 못해 묶음에서 빠진 파일
    for f in uploaded:
        name = safe_name(f.filename)
        if any(name == n for n, _, _ in ready):
            tmp, text = None, "같은 이름의 파일이 한 번에 두 개 올라왔습니다"
        else:
            tmp, text = read_upload(f, name)
        if tmp is None:
            skipped.append({"file": name or f.filename, "error": text})
        else:
            ready.append((name, tmp, text))

    item, error = None, None
    try:
        if not ready:
            raise ValueError(skipped[0]["error"] if len(skipped) == 1 else "읽을 수 있는 파일이 없습니다")
        names = [n for n, _, _ in ready]
        text = "\n".join(t for _, _, t in ready)
        if not text.strip() and any(Path(n).suffix.lower() in ek.IMAGE_EXT for n in names):
            # 이미지만 올린 경우(이미지는 글자를 읽지 않음): 분석할 글이 없으니 파일 이름을 제목으로 해서 저장한다
            item = photo_record(Path(names[0]).stem)
        else:
            item = analyze_joined(text)
        # 신청(모집·접수) 기간. 화면이 '신청 마감 D-3' 처럼 다가오는 날짜를 알려 주는 데 쓴다
        item["apply_start"], item["apply_end"] = find_apply(text)
        if len(names) == 1:
            item = {"file": names[0], **item}
        else:
            # 묶음: file 은 기록을 구분하는 이름(터미널 버전도 이걸로 봄), files 는 실제 파일 목록(올린 순서)
            item = {"file": " + ".join(sorted(names)), "files": names, **item}
        with db_lock:
            for name, tmp, _ in ready:
                os.replace(tmp, UPLOADS / name)
            records = {it["file"]: it for it in ek.load()}
            old = records.get(item["file"])
            if memo:
                item["memo"] = memo
            elif old and old.get("memo"):
                item["memo"] = old["memo"]  # 메모 없이 다시 등록해도 전에 적어 둔 메모는 남긴다
            records[item["file"]] = item  # 같은 파일(같은 묶음)을 다시 올리면 기록을 새로 덮어씀
            ek.save(list(records.values()))
    except Exception as e:
        error = str(e) or type(e).__name__
    if error is not None:
        for _, tmp, _ in ready:
            discard(tmp)
        return jsonify(error=error, skipped=skipped), 422
    return jsonify(item=public(item), skipped=skipped)


@app.errorhandler(413)
def too_large(_e):
    return jsonify(error=f"파일이 너무 큽니다 (한 번에 최대 {MAX_MB}MB)"), 413


PAGE = """<!doctype html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>활동 기록 대시보드</title>
<!-- 글꼴: 영문·숫자는 Nunito, 한글은 나눔고딕 (인터넷이 안 되면 맑은 고딕으로 보인다) -->
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Nunito:wght@400;600;700;800&family=Nanum+Gothic:wght@400;700;800&display=swap">
<style>
  /* 색과 모양은 파란 왼쪽 메뉴 · 흰 카드 · 연한 회색 바탕의 대시보드를 따른다 */
  :root {
    color-scheme: light;
    --primary: #4e73df; --primary-dark: #2e59d9;
    --ink: #3f414c; --text: #50525f; --muted: #686a78;   /* 글씨: 제목 · 본문 · 보조 (예전보다 한 단계 진하게) */
    --line: #e3e6f0; --line-strong: #d1d3e2; --soft: #eaecf4; --page: #f8f9fc;
    --ok: #13855c; --bad: #c8372a;
    --shadow: 0 .15rem 1.75rem 0 rgba(58, 59, 69, .15);
    /* 그래프 색: 값이 한 가지면 파랑 하나, 도넛은 색을 잘 구별하지 못해도 헷갈리지 않는 세 가지 + 회색 */
    --series-1: #257de0; --series-2: #f47230; --series-3: #00b894; --series-none: #b7b9cc; --series-track: #cce3fd;
  }
  * { box-sizing: border-box; }
  [hidden] { display: none !important; }
  html { scroll-behavior: smooth; }
  body { margin: 0; display: flex; min-height: 100vh; background: var(--page); color: var(--text);
         font-family: Nunito, "Nanum Gothic", "Malgun Gothic", -apple-system, "Segoe UI", sans-serif;
         font-size: 1rem; line-height: 1.5; }
  button, input, textarea { font: inherit; }
  :focus-visible { outline: 2px solid var(--primary); outline-offset: 2px; }
  input[type=checkbox] { accent-color: var(--primary); }
  /* 선으로 그린 아이콘. 크기는 글자 크기를 따른다 */
  .i { flex: none; width: 1em; height: 1em; fill: none; stroke: currentColor; stroke-width: 2;
       stroke-linecap: round; stroke-linejoin: round; }

  /* ── 왼쪽 메뉴 ──
     처음에는 화면 왼쪽 밖에 숨어 있다가(margin-left 를 자기 너비만큼 음수로), 위쪽 줄의 메뉴 버튼을 누르면
     미끄러져 들어오고 본문이 그만큼 옆으로 밀린다. 숨어 있는 동안에는 탭 키가 가지 않게 visibility 도 끈다 */
  #side { flex: none; width: 14rem; margin-left: -14rem; visibility: hidden; color: #fff;
          background: linear-gradient(180deg, #4e73df 10%, #224abe 100%);
          transition: margin-left .35s ease, visibility 0s .35s; }
  body.menu #side { margin-left: 0; visibility: visible; transition: margin-left .35s ease, visibility 0s; }
  #side :focus-visible { outline-color: #fff; outline-offset: -2px; }
  .side-in { position: sticky; top: 0; padding-bottom: 1rem; }
  .brand { display: flex; align-items: center; justify-content: center; gap: .6rem; height: 4.375rem; padding: 0 1rem;
           color: #fff; text-decoration: none; font-size: 1.1rem; font-weight: 800; letter-spacing: .05rem; }
  .brand .i { font-size: 2rem; transform: rotate(-12deg); }
  #side hr { margin: 0 1rem 1rem; border: 0; border-top: 1px solid rgba(255, 255, 255, .15); }
  #side hr.tight { margin-bottom: 0; }
  .side-head { padding: 0 1rem; margin-bottom: .15rem; font-size: .7rem; font-weight: 800; color: rgba(255, 255, 255, .78); }
  .nav-link { display: flex; align-items: center; gap: .6rem; width: 100%; padding: .75rem 1rem; cursor: pointer;
              color: rgba(255, 255, 255, .93); font-size: .85rem; text-align: left; text-decoration: none;
              background: none; border: 0; }
  .nav-link .i { font-size: 1.05rem; color: rgba(255, 255, 255, .6); }
  .nav-link:hover:not(:disabled), .nav-link.on { color: #fff; }
  .nav-link:hover:not(:disabled) .i, .nav-link.on .i { color: #fff; }
  .nav-link.on { font-weight: 700; }
  .nav-link:disabled { opacity: .5; cursor: default; }
  .side-foot { display: flex; justify-content: center; }
  #side-toggle { display: grid; place-items: center; width: 2.5rem; height: 2.5rem; cursor: pointer;
                 color: rgba(255, 255, 255, .75); background: rgba(255, 255, 255, .2); border: 0; border-radius: 50%; }
  #side-toggle:hover { background: rgba(255, 255, 255, .3); }
  /* 좁은 화면에서는 메뉴가 본문을 밀지 않고 그 위로 미끄러져 나온다 */
  @media (max-width: 767px) {
    #side { position: fixed; z-index: 20; top: 0; bottom: 0; left: 0; margin-left: 0; overflow-y: auto;
            transform: translateX(-100%); box-shadow: var(--shadow);
            transition: transform .35s ease, visibility 0s .35s; }
    body.menu #side { transform: none; transition: transform .35s ease, visibility 0s; }
  }

  /* ── 위쪽 줄과 본문 틀 ── */
  #main { flex: 1; min-width: 0; display: flex; flex-direction: column; }
  /* 위쪽 줄(메뉴 버튼 · 검색창 · 알림 · 날짜)은 화면을 아래로 내려도 맨 위에 붙어 있다 */
  .topbar { position: sticky; top: 0; z-index: 10; display: flex; align-items: center; gap: 1rem; height: 4.375rem;
            padding: 0 1.5rem; margin-bottom: 1.5rem; background: #fff; box-shadow: var(--shadow); }
  /* 왼쪽 위의 메뉴 버튼: 누르면 왼쪽 메뉴가 나오고, 다시 누르면 들어간다 */
  #menu-btn { flex: none; display: grid; place-items: center; width: 2.5rem; height: 2.5rem; cursor: pointer;
              font-size: 1.25rem; color: var(--primary); background: none; border: 0; border-radius: 50%;
              transition: background-color .15s ease; }
  #menu-btn:hover, body.menu #menu-btn { background: var(--soft); }
  .q { display: flex; flex: 1; max-width: 26rem; }
  .q input { flex: 1; min-width: 0; height: 2.4rem; padding: .375rem .75rem; font-size: .85rem; color: var(--text);
             background: var(--page); border: 0; border-radius: .35rem 0 0 .35rem; }
  .q input::placeholder { color: var(--muted); }
  .q input:focus { outline: none; box-shadow: 0 0 0 .2rem rgba(78, 115, 223, .25); }
  .q button { display: grid; place-items: center; width: 2.4rem; height: 2.4rem; cursor: pointer; color: #fff;
              background: var(--primary); border: 0; border-radius: 0 .35rem .35rem 0; }
  .q button:hover { background: var(--primary-dark); }
  .top-right { font-size: .85rem; white-space: nowrap; }
  /* 종 모양 알림 버튼: 7일 안으로 다가온 일정 수를 빨간 딱지로 보여 준다. 누르면 '다가오는 일정' 카드로 간다 */
  #bell { position: relative; flex: none; display: grid; place-items: center; width: 2.5rem; height: 2.5rem;
          margin-left: auto; cursor: pointer; font-size: 1.2rem; color: var(--muted); background: none; border: 0;
          border-radius: 50%; transition: background-color .15s ease; }
  #bell:hover { color: var(--text); background: var(--soft); }
  #bell-count { position: absolute; top: .1rem; right: 0; min-width: 1.15rem; padding: 0 .25rem; font-size: .65rem;
                font-weight: 800; line-height: 1.15rem; text-align: center; color: #fff; background: var(--bad);
                border-radius: 99px; }
  .page { flex: 1; padding: 0 1.5rem; }
  .page-head { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: .75rem;
               margin-bottom: 1.5rem; }
  h1 { margin: 0; font-size: 1.75rem; font-weight: 400; line-height: 1.2; color: var(--ink); }
  .foot { margin-top: 1.5rem; padding: 1.5rem; text-align: center; font-size: .8rem; background: #fff; }

  .btn { display: inline-flex; align-items: center; gap: .4rem; padding: .375rem .75rem; cursor: pointer;
         font-size: .875rem; color: #fff; white-space: nowrap; background: var(--primary);
         border: 1px solid var(--primary); border-radius: .35rem; box-shadow: 0 .125rem .25rem 0 rgba(58, 59, 69, .2); }
  .btn:hover:not(:disabled) { background: var(--primary-dark); border-color: var(--primary-dark); }
  .btn .i { color: rgba(255, 255, 255, .6); }
  .plain { display: inline-block; padding: .2rem .6rem; cursor: pointer; font-size: .8rem; line-height: 1.5;
           color: var(--text); white-space: nowrap; text-decoration: none; background: #fff;
           border: 1px solid var(--line-strong); border-radius: .35rem; }
  .plain:hover:not(:disabled), a.plain:focus-visible { color: var(--primary); border-color: var(--primary); }
  .btn:disabled, .plain:disabled { opacity: .5; cursor: default; }

  /* 카드를 놓는 12칸 격자 */
  .grid { display: grid; grid-template-columns: repeat(12, minmax(0, 1fr)); gap: 1.5rem; margin-bottom: 1.5rem; }
  .c3 { grid-column: span 3; }
  .c4 { grid-column: span 4; }
  .c6 { grid-column: span 6; }
  .c8 { grid-column: span 8; }
  .c12 { grid-column: span 12; }
  .stack { display: flex; flex-direction: column; gap: 1.5rem; min-width: 0; }
  .stack > .card { flex: 1; }
  @media (max-width: 1199px) {
    .c3 { grid-column: span 6; }
    .c4, .c8 { grid-column: span 12; }
  }
  @media (max-width: 991px) { .c6 { grid-column: span 12; } }
  @media (max-width: 575px) {
    .c3 { grid-column: span 12; }
    .page, .topbar { padding-left: 1rem; padding-right: 1rem; }
    .top-right { display: none; }
  }

  /* ── 카드 ── */
  .card { display: flex; flex-direction: column; min-width: 0; background: #fff; border: 1px solid var(--line);
          border-radius: .35rem; box-shadow: var(--shadow);
          scroll-margin-top: 5.4rem; }   /* 메뉴로 건너올 때 붙어 있는 위쪽 줄에 가리지 않게 */
  .card-head { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: .5rem .75rem;
               padding: .75rem 1.25rem; background: var(--page); border-bottom: 1px solid var(--line);
               border-radius: calc(.35rem - 1px) calc(.35rem - 1px) 0 0; }
  .card-head h2 { margin: 0; font-size: 1rem; font-weight: 700; color: var(--primary); }
  .card-head h2 span { font-size: .8rem; font-weight: 400; color: var(--text); }
  .card-body { flex: 1; min-width: 0; padding: 1.25rem; }
  .card-body.flush { padding: 0; }
  .sub { margin: 0 0 .9rem; font-size: .8rem; }
  .more { margin: .9rem 0 0; font-size: .8rem; }
  .more:empty { display: none; }
  .empty { margin: 0; font-size: .9rem; }

  /* 숫자 카드: 왼쪽에 색 띠, 작은 이름표와 큰 숫자, 오른쪽에 흐린 아이콘 */
  .stat { flex-direction: row; align-items: center; gap: .75rem; padding: 1.1rem 1.25rem;
          border-left: .25rem solid var(--tone); }
  .stat-main { flex: 1; min-width: 0; }
  .stat-label { margin-bottom: .25rem; font-size: .75rem; font-weight: 800; color: var(--tone-text); }
  .stat-value { font-size: 1.25rem; font-weight: 700; line-height: 1.2; color: var(--ink); }
  .stat-line { display: flex; align-items: center; gap: .75rem; }
  .stat-bar { flex: 1; height: .5rem; overflow: hidden; border-radius: 99px; background: var(--tone-track); }
  .stat-bar i { display: block; width: 0; height: 100%; border-radius: 99px; background: var(--tone);
                transition: width .4s ease; }
  .stat-note { margin-top: .25rem; font-size: .75rem; overflow-wrap: anywhere; }
  .stat > .i { font-size: 2rem; color: #dddfeb; stroke-width: 1.75; }
  .t-primary { --tone: #4e73df; --tone-text: #2e59d9; }
  .t-success { --tone: #1cc88a; --tone-text: #13855c; }
  .t-info { --tone: #36b9cc; --tone-text: #1f7785; --tone-track: #d7f1f5; }
  .t-warning { --tone: #f6c23e; --tone-text: #9a6b00; }

  /* ── 그래프 ── */
  .viz { position: relative; }
  .viz svg { display: block; width: 100%; overflow: visible; }
  .viz svg:focus-visible { outline: 2px solid var(--primary); outline-offset: 4px; border-radius: 4px; }
  .viz text { font-size: 12px; fill: var(--text); }
  .viz .val { font-weight: 700; fill: var(--ink); }
  .viz .gl { stroke: var(--soft); stroke-width: 1; shape-rendering: crispEdges; }
  .viz .axis { stroke: var(--line-strong); stroke-width: 1; shape-rendering: crispEdges; }
  .viz .area { fill: var(--series-1); fill-opacity: .1; stroke: none; }
  .viz .line { fill: none; stroke: var(--series-1); stroke-width: 2; stroke-linecap: round; stroke-linejoin: round; }
  .viz .pt { fill: var(--series-1); stroke: #fff; stroke-width: 2; }
  .viz .cross { stroke: var(--muted); stroke-width: 1; shape-rendering: crispEdges; }
  .viz .ring { fill: none; stroke: var(--soft); stroke-width: 22; }
  .viz .arc { fill: none; stroke-width: 22; transition: stroke-width .15s ease; }
  .viz .arc:hover, .viz .arc:focus-visible { stroke-width: 28; outline: none; }
  .viz .donut-total { font-size: 30px; font-weight: 700; fill: var(--ink); }
  /* 그래프 위에 뜨는 설명 상자 */
  .tip { position: absolute; z-index: 5; top: 0; left: 0; max-width: 16rem; padding: .5rem .7rem; pointer-events: none;
         font-size: .8rem; line-height: 1.45; background: #fff; border: 1px solid var(--line-strong);
         border-radius: .35rem; box-shadow: 0 .25rem .75rem rgba(58, 59, 69, .18); }
  .tip b { display: block; font-size: .95rem; color: var(--ink); }
  .tip span { display: block; overflow-wrap: anywhere; }
  .viz-table { width: 100%; border-collapse: collapse; font-size: .85rem; }
  .viz-table th, .viz-table td { padding: .4rem .5rem; text-align: left; vertical-align: top;
                                 border-bottom: 1px solid var(--line); }
  .viz-table th { font-weight: 700; color: var(--ink); white-space: nowrap; }
  .viz-table .num { font-variant-numeric: tabular-nums; white-space: nowrap; }
  .donut-wrap { display: flex; flex-direction: column; align-items: center; gap: 1rem; }
  #donut { max-width: 13rem; }
  .legend { display: flex; flex-wrap: wrap; justify-content: center; gap: .35rem 1rem; margin: 0; padding: 0;
            list-style: none; font-size: .8rem; }
  .legend li { display: flex; align-items: center; gap: .35rem; white-space: nowrap; }
  .legend i { width: .65rem; height: .65rem; border-radius: 50%; }
  .legend b { font-weight: 700; color: var(--ink); }
  /* 분류별 막대: 이름과 건수, 그 아래에 가는 막대. 누르면 타임라인에서 그 분류만 본다 */
  .meters { margin: 0; padding: 0; list-style: none; }
  .meters li + li { margin-top: .9rem; }
  .meter { display: block; width: 100%; padding: 0; cursor: pointer; color: inherit; text-align: left;
           background: none; border: 0; border-radius: .2rem; }
  .meter-top { display: flex; justify-content: space-between; align-items: baseline; gap: .75rem; margin-bottom: .3rem;
               font-size: .8rem; font-weight: 700; }
  .meter-top span:first-child { min-width: 0; overflow-wrap: anywhere; }
  .meter-top span:last-child { color: var(--ink); white-space: nowrap; }
  .meter:hover .meter-top span:first-child { color: var(--primary); }
  .meter-bar { display: block; height: .5rem; overflow: hidden; border-radius: 99px; background: var(--series-track); }
  .meter-bar i { display: block; height: 100%; border-radius: 99px; background: var(--series-1); }

  /* 다가오는 일정: 왼쪽에 남은 날 수(D-3), 오른쪽에 무슨 날인지와 프로그램 이름. 누르면 타임라인의 그 기록으로 간다 */
  .soon { margin: 0; padding: 0; list-style: none; }
  .soon li + li { border-top: 1px solid var(--line); }
  .soon-row { display: flex; align-items: center; gap: .75rem; width: 100%; padding: .6rem 0; cursor: pointer;
              color: inherit; text-align: left; background: none; border: 0; border-radius: .2rem; }
  .soon-main { display: block; min-width: 0; }
  .soon-what { display: block; font-size: .8rem; font-weight: 700; color: var(--ink); }
  .soon-title { display: block; font-size: .85rem; overflow-wrap: anywhere; }
  .soon-row:hover .soon-title { color: var(--primary); }
  /* 남은 날 수 딱지. 7일 안이면(near) 빨갛게 */
  .dday, .due { font-weight: 800; white-space: nowrap; color: var(--primary-dark); background: #4e73df1f; }
  .dday.near, .due.near { color: #fff; background: var(--bad); }
  .dday { flex: none; min-width: 3.4rem; padding: .15rem .4rem; font-size: .8rem; text-align: center;
          border-radius: .35rem; }
  .due { display: inline-block; margin-left: .5rem; padding: 0 .55rem; font-size: .75rem; border-radius: 99px; }

  /* ── 파일 등록 ── */
  #drop { display: block; padding: 2rem 1.25rem; text-align: center; cursor: pointer; background: var(--page);
          border: 2px dashed var(--line-strong); border-radius: .35rem;
          transition: border-color .15s ease, background-color .15s ease; }
  #drop * { pointer-events: none; }
  #drop .i { display: block; margin: 0 auto .35rem; font-size: 2rem; color: #b7b9cc; }
  #drop strong { display: block; font-size: 1rem; color: var(--ink); }
  #drop span { font-size: .85rem; }
  #drop.over, #drop:hover, #drop:focus-within { border-color: var(--primary); background: #4e73df14; }
  #view-upload .grid { align-items: start; }   /* 파일 등록 화면: 등록 카드와 타임라인이 서로 높이를 맞추지 않게 */
  @media (min-width: 1200px) { #card-upload { position: sticky; top: 5.5rem; } }   /* 넓은 화면에서는 등록 카드가 따라 내려온다 */
  /* 새 기록이 들어올 때: 아래 기록들이 한 칸씩 내려가 자리를 비우면(JS), 그 자리에 오른쪽에서 왼쪽으로 미끄러져 들어온다 */
  .tl > .arrive { animation: rec-arrive .5s cubic-bezier(.15, .7, .3, 1) .22s both; }
  @keyframes rec-arrive { from { opacity: 0; transform: translateX(90px); } to { opacity: 1; transform: none; } }
  .rec.fresh .row { border-color: var(--primary); box-shadow: 0 0 0 3px #4e73df26; }   /* 방금 등록한 기록 */
  #card-upload { --ink: #5a5c69; --text: #6e707e; --muted: #858796; color: var(--text); }   /* 파일 등록 카드만 예전 글씨 색 */
  #pick { position: absolute; opacity: 0; width: 1px; height: 1px; }

  #pending { list-style: none; margin: 12px 0 0; padding: 0; font-size: .9rem; }
  #pending li { display: flex; justify-content: space-between; align-items: center; gap: 12px;
                padding: 6px 10px; margin-bottom: 6px; border: 1px solid var(--line); border-radius: .35rem; }
  #pending span { overflow-wrap: anywhere; }
  #note { margin: 10px 0 0; font-size: .85rem; }
  .actions { display: flex; flex-wrap: wrap; align-items: center; gap: 10px 14px; margin-top: 12px; }
  .memo { display: block; margin-top: 12px; font-size: .9rem; }
  .memo span { display: block; margin-bottom: 4px; font-weight: 700; color: var(--ink); }
  .memo i { font-style: normal; font-weight: 400; color: var(--text); }
  .memo textarea, .memo-box textarea, .period input {
    color: var(--text); background: #fff; border: 1px solid var(--line-strong); border-radius: .35rem; }
  .memo textarea, .memo-box textarea { display: block; width: 100%; padding: 8px 10px; line-height: 1.5; resize: vertical; }
  .opt { display: inline-flex; align-items: center; gap: 6px; font-size: .9rem; cursor: pointer; }
  #register { padding: .45rem 1.5rem; font-weight: 700; }

  #log { list-style: none; margin: 12px 0 0; padding: 0; font-size: .9rem; }
  #log li { padding: 3px 0; overflow-wrap: anywhere; }
  #log .ok { color: var(--ok); }
  #log .err { color: var(--bad); }
  #log .soon-note { color: var(--primary-dark); }   /* 등록 직후 알려 주는 다가오는 날짜 */

  /* ── 상세검색: 왼쪽에 항목 이름, 오른쪽에 날짜 칸이나 체크박스들 ── */
  .srow { display: flex; border-bottom: 1px solid var(--line); }
  .shead { flex: none; width: 7.5rem; padding: .75rem 1.25rem; font-size: .85rem; font-weight: 700; color: var(--ink);
           background: var(--page); }
  .sbody { flex: 1; min-width: 0; padding: .65rem 1.25rem; font-size: .85rem; }
  .period { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
  .period input { padding: 4px 8px; }
  .checks { display: grid; grid-template-columns: repeat(auto-fill, minmax(170px, 1fr)); gap: 8px 12px; }
  .checks label { display: flex; align-items: center; gap: 6px; min-width: 0; cursor: pointer; }
  .search i { font-style: normal; }
  .sfoot { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 8px 12px;
           padding: .6rem 1.25rem; font-size: .8rem; }
  .sfoot-btns { display: flex; flex-wrap: wrap; align-items: center; gap: 8px 10px; }
  #s-dirty { color: var(--primary-dark); font-weight: 700; }   /* 조건을 바꿨지만 아직 검색을 누르지 않았을 때 */
  #run-search { padding: .4rem 1.4rem; font-weight: 700; }

  /* 검색 결과 바꾸기: 위에서부터 차례로 오른쪽으로 미끄러지며 사라지고, 다 사라지면 새 결과가 왼쪽에서 차례로 들어온다 */
  .rec.leave { animation: rec-out .32s cubic-bezier(.55, 0, .9, .45) both; pointer-events: none; }
  .tl > .enter { animation: rec-in .42s cubic-bezier(.15, .7, .3, 1) both; }
  @keyframes rec-out { from { opacity: 1; transform: none; } to { opacity: 0; transform: translateX(60px); } }
  @keyframes rec-in { from { opacity: 0; transform: translateX(-60px); } to { opacity: 1; transform: none; } }
  .tl::before, .tl::after { transition: opacity .3s ease; }
  .tl.swapping::before, .tl.swapping::after { opacity: 0; }   /* 바뀌는 동안 세로선도 잠깐 감춘다 */
  @media (max-width: 575px) {
    .srow { display: block; }
    .shead { width: auto; padding: .5rem 1.25rem; }
  }

  /* ── 저장된 기록: 왼쪽 세로선(타임라인)에 기록마다 동그라미, 그 오른쪽에 '프로그램 이름 - 날짜' 상자.
     상자를 누르면 아래에 내용 상자가 오른쪽으로 어긋나게 펼쳐지고, 동그라미도 함께 커진다 ── */
  .tl.timeline { position: relative; padding: 0 0 36px 34px; }
  .tl.timeline::before { content: ''; position: absolute; left: 11px; top: 28px; bottom: 5px; width: 2px;
                           background: var(--line-strong); }
  .tl.timeline::after { content: ''; position: absolute; left: 7px; bottom: 0; width: 10px; height: 10px;
                          border-radius: 50%; background: #b7b9cc; }
  .rec { position: relative; margin-bottom: 14px; }
  .dot { position: absolute; left: -29px; top: 21px; width: 14px; height: 14px; border-radius: 50%;
         background: var(--primary); box-shadow: 0 0 0 3px #fff;
         transition: transform .4s cubic-bezier(.3, 1.5, .5, 1), box-shadow .3s ease; }  /* 살짝 튀듯이 커진다 */
  .rec.open .dot { transform: scale(1.5); box-shadow: 0 0 0 2px #fff, 0 0 0 4px var(--primary); }
  .row { position: relative; z-index: 1; display: flex; align-items: center; gap: 6px; margin-right: 44px;
         background: #fff; border: 1px solid var(--line); border-radius: .35rem; transition: border-color .3s ease; }
  .row:hover, .row:focus-within, .rec.open .row { border-color: var(--primary); }
  .toggle { flex: 1; min-width: 0; display: flex; align-items: center; gap: 10px; padding: 8px 10px;
            color: var(--ink); text-align: left; cursor: pointer;
            background: none; border: 0; border-radius: .35rem; }
  .toggle .ico { flex: none; display: inline-flex; color: var(--muted); }
  /* 한 줄 상자: 프로그램 이름은 굵게, 그 아래에 진행 날짜를 옅게 */
  .toggle .label { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 2px; overflow-wrap: anywhere; }
  .toggle .name { font-size: 1rem; font-weight: 800; color: var(--ink); }
  .toggle .sub-line { display: flex; flex-wrap: wrap; align-items: center; gap: 2px 0; }
  .toggle .when { font-size: .8rem; color: var(--muted); }
  .del { margin-right: 8px; color: var(--bad); }
  .del:hover:not(:disabled), .del:focus-visible { color: var(--bad); border-color: var(--bad); background: #e74a3b14; }
  /* 내용 상자를 부드럽게 펼치는 틀: 높이를 0 에서 내용 높이까지(grid 의 0fr → 1fr) 늘리면서 서서히 나타낸다.
     접혀 있을 때는 안쪽을 숨겨서(visibility) 보이지 않는 '읽기' 링크에 탭 키가 가지 않게 한다 */
  .fold { display: grid; grid-template-rows: 0fr; margin: 0 0 0 44px; opacity: 0;
          transition: grid-template-rows .35s ease, margin-top .35s ease, opacity .3s ease; }
  .rec.open .fold { grid-template-rows: 1fr; margin-top: -10px; opacity: 1; }
  .clip { min-height: 0; overflow: hidden; visibility: hidden; transition: visibility 0s .35s; }
  .rec.open .clip { visibility: visible; transition-delay: 0s; }
  .kids { padding: 22px 14px 12px; background: #fff; border: 1px solid var(--line); border-radius: .35rem; }
  @media (max-width: 575px) {
    .row { margin-right: 20px; }
    .fold { margin-left: 20px; }
  }
  /* 컴퓨터에서 '애니메이션 줄이기' 를 켜 둔 경우: 튀는 효과 없이 짧게만 움직인다 */
  @media (prefers-reduced-motion: reduce) {
    html { scroll-behavior: auto; }
    #side, body.menu #side { transition: none; }
    .dot, .row, .fold, .stat-bar i, .viz .arc { transition-duration: .15s; transition-timing-function: ease; }
    .clip { transition-delay: .15s; }
  }
  .kids ul { list-style: none; margin: 0 0 4px; padding: 0; }
  .kids li { display: flex; justify-content: space-between; align-items: center; gap: 12px;
             padding: 5px 8px 5px 0; font-size: .95rem; }
  .kids li span { min-width: 0; overflow-wrap: anywhere; }
  .file-acts { flex: none; display: flex; gap: 6px; }   /* 파일 이름 오른쪽의 '읽기' · '저장' 버튼 */
  .kids i { font-style: normal; font-size: .85rem; }
  .thumbs { display: flex; flex-wrap: wrap; gap: 8px; margin: 6px 0 4px; }
  .thumbs img { display: block; height: 110px; max-width: 100%; object-fit: cover;
                border: 1px solid var(--line); border-radius: .35rem; }
  .kids p { margin: 8px 0 0; font-size: .85rem; overflow-wrap: anywhere; }
  .kids .memo-text { padding: 8px 10px; border-radius: .35rem; background: var(--page); }
  .memo-box { margin-top: 8px; }
  .memo-box .memo-text { margin: 0 0 6px; }
  .memo-box textarea { font-size: .85rem; }
  .memo-bar { display: flex; gap: 8px; margin-top: 6px; }
  .memo-text b { display: block; margin-bottom: 2px; color: var(--ink); }
  .memo-text span { white-space: pre-wrap; }
  .tags b { display: inline-block; min-width: 4.5em; margin-right: 8px; font-weight: 700; color: var(--ink); }
  .tags span { display: inline-block; margin: 0 6px 4px 0; padding: 1px 10px; border-radius: 99px;
               background: #4e73df1f; color: var(--primary-dark); font-size: .85rem; }

  /* ── 화면 두 개: 홈(대시보드 · 타임라인)과 상세검색. 바뀔 때 살짝 떠오르며 나타난다 ── */
  .view:not([hidden]) { animation: view-in .35s ease both; }
  @keyframes view-in { from { opacity: 0; transform: translateY(8px); } to { opacity: 1; transform: none; } }

  /* ── AI 분류기: 프롬프트 칸, 판단 과정(단계마다 한 줄), 연관성 높은 활동 ── */
  #ai-q { display: block; width: 100%; padding: 10px 12px; font: inherit; font-size: .95rem; line-height: 1.5;
          resize: vertical; color: var(--text); background: #fff; border: 1px solid var(--line-strong); border-radius: .35rem; }
  #ai-q:focus { outline: 2px solid #4e73df40; border-color: var(--primary); }
  .examples { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; margin-top: 8px; font-size: .8rem; }
  #ai-state { font-size: .85rem; }
  .ai-steps { list-style: none; margin: 16px 0 0; padding: 10px 14px; font-size: .85rem;
              background: var(--page); border: 1px solid var(--line); border-radius: .35rem; }
  .ai-steps li { display: flex; gap: 10px; padding: 4px 0; opacity: 0; animation: step-in .35s ease forwards; }
  .ai-steps b { flex: none; min-width: 3.4em; font-weight: 800; color: var(--primary-dark); }
  .ai-steps span { min-width: 0; overflow-wrap: anywhere; }
  .ai-steps li.final span { font-weight: 700; color: var(--ink); }
  .ai-steps li.short b { color: var(--bad); }
  @keyframes step-in { from { opacity: 0; transform: translateX(-6px); } to { opacity: 1; transform: none; } }
  .ai-head { margin: 18px 0 0; font-size: .85rem; font-weight: 700; color: var(--ink); }
  .ai-results { list-style: none; margin: 6px 0 0; padding: 0; }
  .ai-results li { display: grid; grid-template-columns: 4.5rem minmax(0, 1fr) auto; align-items: center; gap: 4px 16px;
                   padding: 12px 0; border-top: 1px solid var(--line); }
  .ai-results li.below { opacity: .6; }
  .ai-score b { display: block; font-size: 1.15rem; font-weight: 800; color: var(--ink); }
  .ai-score .meter-bar { margin-top: 4px; }
  .ai-main .name { display: block; font-weight: 800; color: var(--ink); overflow-wrap: anywhere; }
  .ai-main .when, .ai-main .why { display: block; font-size: .8rem; color: var(--muted); }
  .ai-main .why { margin-top: 4px; color: var(--text); overflow-wrap: anywhere; }
  .ai-main p { margin: 6px 0 0; font-size: .85rem; }
  @media (max-width: 575px) {
    .ai-results li { grid-template-columns: 4rem minmax(0, 1fr); }
    .ai-results li > button { grid-column: 2; justify-self: start; }
  }
  @media (prefers-reduced-motion: reduce) {
    .view:not([hidden]), .ai-steps li { animation-duration: .01s; }
  }
</style>
</head>
<body>
<nav id="side" aria-label="주 메뉴">
  <div class="side-in">
    <a class="brand" id="brand" href="#page-top" aria-label="활동 기록 홈 화면으로">
      <svg class="i" viewBox="0 0 24 24" aria-hidden="true"><rect x="5" y="3" width="14" height="18" rx="2"/><path d="M9 8h6M9 12h6M9 16h3"/></svg>
      <span class="brand-text">활동 기록</span>
    </a>
    <hr class="tight">
    <a class="nav-link on" id="go-home" href="#page-top" aria-current="page">
      <svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M4 11l8-7 8 7"/><path d="M6 10v10h12V10"/><path d="M10 20v-6h4v6"/></svg>
      <span>홈 화면</span>
    </a>
    <hr>
    <div class="side-head">기록</div>
    <a class="nav-link" href="#card-soon">
      <svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M6 17V11a6 6 0 0 1 12 0v6l2 2H4z"/><path d="M10 22h4"/></svg>
      <span>다가오는 일정</span>
    </a>
    <a class="nav-link" id="nav-upload" href="#upload">
      <svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 16V5M7 10l5-5 5 5M5 19h14"/></svg>
      <span>파일 등록</span>
    </a>
    <a class="nav-link" id="nav-search" href="#search">
      <svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M4 6h16M7 12h10M10 18h4"/></svg>
      <span>상세검색 · AI 분류기</span>
    </a>
    <a class="nav-link" href="#card-timeline">
      <svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M6 3v18M11 7h9M11 16h9"/><circle cx="6" cy="7" r="2" fill="currentColor"/><circle cx="6" cy="16" r="2" fill="currentColor"/></svg>
      <span>활동 타임라인</span>
    </a>
    <hr>
    <div class="side-head">내보내기</div>
    <button type="button" class="nav-link" id="side-save" disabled>
      <svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 4v11M7 11l5 5 5-5M5 20h14"/></svg>
      <span>이미지로 저장</span>
    </button>
    <hr>
    <div class="side-foot">
      <button type="button" id="side-toggle" aria-label="메뉴 닫기">
        <svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M14 7l-5 5 5 5"/></svg>
      </button>
    </div>
  </div>
</nav>

<div id="main">
  <header class="topbar" id="page-top">
    <button type="button" id="menu-btn" aria-label="메뉴 열기" aria-expanded="false" aria-controls="side">
      <svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M4 6h16M4 12h16M4 18h16"/></svg>
    </button>
    <form class="q" id="q-form" role="search">
      <input type="search" id="q" autocomplete="off" aria-label="기록 검색"
             placeholder="기록 검색 (제목 · 분류 · 메모 · 파일 이름)">
      <button type="submit" aria-label="검색 결과를 타임라인에서 보기">
        <svg class="i" viewBox="0 0 24 24" aria-hidden="true"><circle cx="11" cy="11" r="6"/><path d="M20 20l-4.5-4.5"/></svg>
      </button>
    </form>
    <button type="button" id="bell" aria-label="다가오는 일정 보기">
      <svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M6 17V11a6 6 0 0 1 12 0v6l2 2H4z"/><path d="M10 22h4"/></svg>
      <span id="bell-count" hidden></span>
    </button>
    <div class="top-right" id="today"></div>
  </header>

  <main class="page">
   <div class="view" id="view-home">
    <div class="page-head">
      <h1>대시보드</h1>
      <button type="button" id="save-image" class="btn" disabled>
        <svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 4v11M7 11l5 5 5-5M5 20h14"/></svg>
        타임라인 이미지로 저장
      </button>
    </div>

    <!-- 숫자 카드 4개 -->
    <section class="grid" aria-label="요약">
      <div class="card stat t-primary c3">
        <div class="stat-main">
          <div class="stat-label">전체 기록</div>
          <div class="stat-value" id="s-total">–</div>
          <div class="stat-note" id="s-total-note"></div>
        </div>
        <svg class="i" viewBox="0 0 24 24" aria-hidden="true"><rect x="4" y="5" width="16" height="15" rx="2"/><path d="M4 10h16M9 3v4M15 3v4"/></svg>
      </div>
      <div class="card stat t-success c3">
        <div class="stat-main">
          <div class="stat-label">진행 중 · 예정</div>
          <div class="stat-value" id="s-active">–</div>
          <div class="stat-note" id="s-active-note"></div>
        </div>
        <svg class="i" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="8"/><path d="M12 8v4l3 2"/></svg>
      </div>
      <div class="card stat t-info c3">
        <div class="stat-main">
          <div class="stat-label">완료율</div>
          <div class="stat-line">
            <div class="stat-value" id="s-done">–</div>
            <div class="stat-bar" aria-hidden="true"><i id="s-done-bar"></i></div>
          </div>
          <div class="stat-note" id="s-done-note"></div>
        </div>
        <svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M4 7l2 2 3-4M4 16l2 2 3-4M13 7h7M13 16h7"/></svg>
      </div>
      <div class="card stat t-warning c3">
        <div class="stat-main">
          <div class="stat-label">등록한 파일</div>
          <div class="stat-value" id="s-files">–</div>
          <div class="stat-note" id="s-files-note"></div>
        </div>
        <svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M7 3h7l4 4v14H7z"/><path d="M14 3v4h4"/></svg>
      </div>
    </section>

    <!-- 그래프 두 개 -->
    <div class="grid">
      <section class="card c8" aria-labelledby="h-trend">
        <div class="card-head">
          <h2 id="h-trend">월별 활동</h2>
          <button type="button" id="trend-view" class="plain">표로 보기</button>
        </div>
        <div class="card-body">
          <p class="sub" id="trend-sub"></p>
          <div class="viz" id="trend-box">
            <div id="trend-chart"><svg id="trend" tabindex="0" role="img" aria-label="월별 활동 그래프"></svg></div>
            <div class="tip" id="trend-tip" aria-live="polite" hidden></div>
            <div id="trend-table" hidden></div>
          </div>
        </div>
      </section>
      <section class="card c4" aria-labelledby="h-donut">
        <div class="card-head"><h2 id="h-donut">진행 상태</h2></div>
        <div class="card-body">
          <p class="sub">오늘 날짜를 기준으로 나눈 전체 기록</p>
          <div class="viz donut-wrap" id="donut-box">
            <svg id="donut" viewBox="0 0 200 200" role="group" aria-label="진행 상태 도넛 그래프"></svg>
            <div class="tip" id="donut-tip" hidden></div>
            <ul class="legend" id="donut-legend" aria-label="진행 상태별 기록 수"></ul>
          </div>
        </div>
      </section>
    </div>

    <!-- 분류별 막대와 다가오는 일정 -->
    <div class="grid">
      <div class="stack c6">
        <section class="card" aria-labelledby="h-m-types">
          <div class="card-head"><h2 id="h-m-types">활동 유형</h2></div>
          <div class="card-body">
            <p class="sub">전체 기록 가운데 그 유형이 붙은 기록 수 (한 기록에 여러 유형이 붙을 수 있습니다)</p>
            <ul class="meters" id="m-types"></ul>
            <p class="more" id="m-types-more"></p>
          </div>
        </section>
        <section class="card" aria-labelledby="h-m-skills">
          <div class="card-head"><h2 id="h-m-skills">핵심 역량</h2></div>
          <div class="card-body">
            <p class="sub">전체 기록 가운데 그 역량이 붙은 기록 수</p>
            <ul class="meters" id="m-skills"></ul>
            <p class="more" id="m-skills-more"></p>
          </div>
        </section>
      </div>
      <div class="stack c6">
      <section class="card" id="card-soon" aria-labelledby="h-soon">
        <div class="card-head"><h2 id="h-soon">다가오는 일정 <span id="soon-count"></span></h2></div>
        <div class="card-body">
          <p class="sub">아직 오지 않은 신청 시작 · 신청 마감 · 프로그램 시작 날짜 (가까운 순, 전체 기록 기준)</p>
          <ul class="soon" id="soon"></ul>
          <p class="more" id="soon-more"></p>
        </div>
      </section>
      </div>
    </div>

    <div class="grid">
      <section class="card c12" id="card-timeline" aria-labelledby="h-timeline">
        <div class="card-head">
          <h2 id="h-timeline">활동 타임라인 <span id="count"></span></h2>
          <button type="button" id="save-image-2" class="plain" disabled>이미지로 저장</button>
        </div>
        <div class="card-body">
          <div class="tl" id="list"></div>
        </div>
      </section>
    </div>
   </div>

   <!-- 파일 등록 화면: 왼쪽에 등록 카드, 오른쪽에 활동 타임라인 (등록하면 바로 보인다) -->
   <div class="view" id="view-upload" hidden>
    <div class="page-head">
      <h1>파일 등록</h1>
      <button type="button" class="btn back-home">
        <svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M4 11l8-7 8 7"/><path d="M6 10v10h12V10"/><path d="M10 20v-6h4v6"/></svg>
        홈 화면으로
      </button>
    </div>
    <div class="grid">
      <section class="card c4" id="card-upload" aria-labelledby="h-upload">
        <div class="card-head"><h2 id="h-upload">파일 등록</h2></div>
        <div class="card-body">
          <p class="sub">파일을 올리고 등록을 누르면 프로그램 이름 · 날짜 · 분야 키워드 · 내용을 뽑아서 저장합니다.</p>
          <label id="drop">
            <input type="file" id="pick" multiple accept=".pdf,.docx,.txt,.md,.csv,image/*">
            <svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 16V5M7 10l5-5 5 5M5 19h14"/></svg>
            <strong>여기에 파일을 끌어다 놓으세요</strong>
            <span>또는 눌러서 선택 · PDF, DOCX, TXT는 분석, 이미지는 저장만 · 여러 번 나눠서 올려도 됩니다</span>
          </label>

          <ul id="pending" aria-label="올릴 파일"></ul>
          <p id="note"></p>
          <label class="memo">
            <span>메모 <i>(선택)</i></span>
            <textarea id="memo" rows="3" maxlength="__MEMO_MAX__"
                      placeholder="이 기록에 남길 메모를 적어 두세요. 예: 내가 맡은 역할, 배운 점, 나중에 자기소개서에 쓸 내용"></textarea>
          </label>
          <div class="actions">
            <button type="button" id="register" class="btn" disabled>등록</button>
            <button type="button" id="clear" class="plain" disabled>모두 빼기</button>
            <label class="opt"><input type="checkbox" id="bundle" checked> 한 묶음(기록 1건)으로 등록</label>
          </div>
          <ul id="log"></ul>
        </div>
      </section>
      <section class="card c8" id="card-u-timeline" aria-labelledby="h-u-timeline">
        <div class="card-head">
          <h2 id="h-u-timeline">활동 타임라인 <span id="u-count"></span></h2>
          <button type="button" id="save-image-4" class="plain" disabled>이미지로 저장</button>
        </div>
        <div class="card-body">
          <div class="tl" id="u-list"></div>
        </div>
      </section>
    </div>
   </div>

   <!-- 상세검색 화면: AI 분류기 + 조건으로 고르기 + 검색 결과 -->
   <div class="view" id="view-search" hidden>
    <div class="page-head">
      <h1>상세검색</h1>
      <button type="button" class="btn back-home">
        <svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M4 11l8-7 8 7"/><path d="M6 10v10h12V10"/><path d="M10 20v-6h4v6"/></svg>
        홈 화면으로
      </button>
    </div>

    <div class="grid">
      <section class="card c12" id="card-ai" aria-labelledby="h-ai">
        <div class="card-head">
          <h2 id="h-ai">AI 분류기 <span>의미 75% + 키워드 25% · 연관성 __RELEVANT__% 이상을 '관련 있음' 으로 봅니다</span></h2>
        </div>
        <div class="card-body">
          <p class="sub">자기소개서 문항이나 찾고 싶은 경험을 적으면, 저장한 기록 가운데 연관성 높은 활동을 골라 줍니다.
            관련 활동이 부족하면 AI 가 스스로 단계를 밟아(역량 태그 → 비슷한 말) 더 찾아보고, 그 판단 과정을 한 줄씩 보여 줍니다.</p>
          <form id="ai-form">
            <textarea id="ai-q" rows="3" maxlength="__ASK_MAX__" aria-label="AI 분류기 프롬프트"
                      placeholder="예: 팀원과 협업하여 문제를 해결한 경험을 서술하시오"></textarea>
            <div class="examples">
              <i>예시</i>
              <button type="button" class="plain example">팀원과 협업하여 문제를 해결한 경험</button>
              <button type="button" class="plain example">창의적인 아이디어로 결과물을 만든 경험</button>
              <button type="button" class="plain example">리더십을 발휘한 경험</button>
            </div>
            <div class="actions">
              <button type="submit" id="ai-run" class="btn">분류하기</button>
              <span id="ai-state" role="status"></span>
            </div>
          </form>
          <ol class="ai-steps" id="ai-steps" aria-label="AI 판단 과정" hidden></ol>
          <p class="ai-head" id="ai-head" hidden></p>
          <ol class="ai-results" id="ai-results" hidden></ol>
        </div>
      </section>
    </div>

    <!-- 상세검색: 아래 '검색 결과' 에 보일 기록을 고른다 -->
    <div class="grid">
      <section class="card c12" id="card-search" aria-labelledby="h-search">
        <div class="card-head"><h2 id="h-search">상세검색</h2></div>
        <div class="card-body flush search">
          <div class="srow">
            <div class="shead">기간별</div>
            <div class="sbody period">
              <input type="date" id="from" aria-label="기간 시작 날짜">
              <span>~</span>
              <input type="date" id="to" aria-label="기간 끝 날짜">
              <i>이 기간에 하루라도 진행한 프로그램</i>
            </div>
          </div>
          <div class="srow">
            <div class="shead" id="h-types">활동 유형</div>
            <div class="sbody checks" id="f-types" role="group" aria-labelledby="h-types"></div>
          </div>
          <div class="srow">
            <div class="shead" id="h-skills">핵심 역량</div>
            <div class="sbody checks" id="f-skills" role="group" aria-labelledby="h-skills"></div>
          </div>
          <div class="sfoot">
            <i>같은 줄에서는 하나라도 맞으면, 줄끼리는 모두 맞아야 보입니다 · 위쪽 검색창의 낱말도 함께 적용됩니다</i>
            <div class="sfoot-btns">
              <span id="s-dirty" role="status"></span>
              <button type="button" id="reset" class="plain" disabled>검색 조건 지우기</button>
              <button type="button" id="run-search" class="btn">
                <svg class="i" viewBox="0 0 24 24" aria-hidden="true"><circle cx="11" cy="11" r="6"/><path d="M20 20l-4.5-4.5"/></svg>
                검색
              </button>
            </div>
          </div>
        </div>
      </section>
    </div>

    <div class="grid">
      <section class="card c12" id="card-results" aria-labelledby="h-results">
        <div class="card-head">
          <h2 id="h-results">검색 결과 <span id="s-count"></span></h2>
          <button type="button" id="save-image-3" class="plain" disabled>이미지로 저장</button>
        </div>
        <div class="card-body">
          <div class="tl" id="s-list"></div>
        </div>
      </section>
    </div>
   </div>
  </main>

  <footer class="foot">기록은 이 컴퓨터의 activities.json 파일과 uploads 폴더에 저장됩니다</footer>
</div>

<script>
const MAX_MB = __MAX_MB__;
const MEMO_MAX = __MEMO_MAX__;   // 메모 최대 글자 수
const $ = id => document.getElementById(id);
const drop = $('drop'), pick = $('pick'), log = $('log'), list = $('list');
// 타임라인 그림 저장 버튼들: 제목 옆 · 타임라인 카드 · 파일 등록 화면의 타임라인 · 왼쪽 메뉴
const SAVE_BUTTONS = ['save-image', 'save-image-2', 'save-image-4', 'side-save'];
const calm = window.matchMedia('(prefers-reduced-motion: reduce)');   // '애니메이션 줄이기' 를 켰는지
const goTo = id => $(id).scrollIntoView({ behavior: calm.matches ? 'auto' : 'smooth', block: 'start' });

// 놓는 곳이 빗나가도 브라우저가 파일을 열어 버리지 않게
['dragover', 'drop'].forEach(ev => window.addEventListener(ev, e => e.preventDefault()));
drop.addEventListener('dragover', () => drop.classList.add('over'));
drop.addEventListener('dragleave', () => drop.classList.remove('over'));
drop.addEventListener('drop', e => { drop.classList.remove('over'); stage([...e.dataTransfer.files]); });
pick.addEventListener('change', () => { stage([...pick.files]); pick.value = ''; });
$('register').addEventListener('click', register);
$('clear').addEventListener('click', () => { pending = []; renderPending(); });
$('bundle').addEventListener('change', renderPending);

let pending = [];   // 올렸지만 아직 등록을 누르지 않은 파일들
let busy = false;   // 등록(분석·저장)이 진행 중인지

// 올린 파일을 바로 보내지 않고 목록에 모아 둔다. 같은 이름을 또 올리면 새 파일로 바꿔 넣는다
function stage(files) {
  for (const f of files) {
    const i = pending.findIndex(p => p.name === f.name);
    if (i >= 0) pending[i] = f; else pending.push(f);
  }
  renderPending();
}

const sizeText = n => (n < 1024 * 1024 ? `${Math.max(1, Math.round(n / 1024))}KB` : `${(n / 1024 / 1024).toFixed(1)}MB`);

function renderPending() {
  const ul = $('pending');
  ul.replaceChildren();
  pending.forEach((f, i) => {
    const li = add(ul, 'li');
    add(li, 'span', `${f.name} (${sizeText(f.size)})`);
    const out = add(li, 'button', '빼기');
    out.type = 'button';
    out.className = 'plain';
    out.setAttribute('aria-label', `${f.name} 빼기`);
    out.addEventListener('click', () => { pending.splice(i, 1); renderPending(); });
  });
  const n = pending.length, together = $('bundle').checked;
  $('register').disabled = busy || !n;
  $('register').textContent = busy ? '등록 중…' : n ? `등록 (${n}개)` : '등록';
  $('clear').disabled = !n;
  $('note').textContent =
    !n ? (busy ? '' : '파일을 올리면 여기에 모입니다. 다 모은 뒤 등록을 누르세요.')
    : n === 1 ? '등록을 누르면 저장됩니다. 파일을 더 올려서 묶을 수도 있습니다.'
    : together ? `등록을 누르면 파일 ${n}개가 기록 1건으로 저장됩니다. 제목은 맨 위 파일에서 가져옵니다.`
    : `등록을 누르면 파일 ${n}개가 각각 따로 기록됩니다.`;
}

// 등록 버튼: 모아 둔 파일을 서버로 보낸다. 서버는 요청 하나를 기록 1건으로 저장하므로
// 묶음이면 전부 한 요청으로, 아니면 파일마다 따로 보낸다
async function register() {
  if (busy || !pending.length) return;
  const files = pending;
  pending = [];
  busy = true;
  renderPending();
  const groups = $('bundle').checked && files.length > 1 ? [files] : files.map(f => [f]);
  const memo = $('memo').value.trim();   // 따로 기록할 때는 같은 메모가 기록마다 들어간다
  const failed = [];
  for (const group of groups) {
    if (!(await send(group, memo))) failed.push(...group);
  }
  busy = false;
  // 실패한 파일은 목록으로 되돌려, 문제 파일을 빼고 다시 등록할 수 있게 한다
  pending = [...failed.filter(f => !pending.some(p => p.name === f.name)), ...pending];
  // 전부 등록됐으면 메모 칸을 비운다 (실패가 있으면 다시 등록할 때 쓰도록 남겨 둔다)
  if (!failed.length && $('memo').value.trim() === memo) $('memo').value = '';
  renderPending();
}

// 파일 묶음 하나를 메모와 함께 보내 기록 1건으로 저장. 성공하면 true
async function send(group, memo) {
  const label = group.length > 1 ? `${group[0].name} 외 ${group.length - 1}개 (묶음)` : group[0].name;
  const li = document.createElement('li');
  li.textContent = `${label} — 분석 중…`;
  log.prepend(li);
  try {
    const size = group.reduce((sum, f) => sum + f.size, 0);
    if (size > MAX_MB * 1024 * 1024) throw new Error(`파일이 너무 큽니다 (한 번에 최대 ${MAX_MB}MB)`);
    const body = new FormData();
    group.forEach(f => body.append('file', f));
    if (memo) body.append('memo', memo);
    const res = await fetch('/api/upload', { method: 'POST', body });
    const data = await res.json();
    if (group.length > 1) {
      // 묶음 가운데 읽지 못해 빠진 파일을 바로 아래 줄에 알려 준다
      for (const s of data.skipped || []) {
        const sub = document.createElement('li');
        sub.textContent = `└ ${s.file} — 묶음에서 빠짐: ${s.error}`;
        sub.className = 'err';
        li.after(sub);
      }
    }
    if (!res.ok) throw new Error(data.error);
    li.textContent = `${label} — 등록 완료: ${data.item.title}`;
    li.className = 'ok';
    // 아직 오지 않은 날짜(신청 시작 · 신청 마감 · 프로그램 시작)를 바로 아래 줄에 알려 준다
    for (const e of upcomingOf(data.item, todayText()).reverse()) {
      const sub = document.createElement('li');
      sub.textContent = `└ ${e.kind} ${e.day} (${dday(e.left)})`;
      sub.className = 'soon-note';
      li.after(sub);
    }
    fresh.add(data.item.file);
    const before = positions($('u-list'));   // 다시 그리기 전 기록들의 자리
    const beforeHeight = $('u-list').offsetHeight;   // 다시 그리기 전 타임라인 높이 (세로선 길이)
    await refresh();
    playInsert($('u-list'), before, data.item.file, beforeHeight);
    showFresh(data.item.file);
    return true;
  } catch (e) {
    li.textContent = `${label} — 실패: ${e.message}`;
    li.className = 'err';
    return false;
  }
}

// 기록에 딸린 파일 이름들 (묶음 기록이면 여러 개)
const filesOf = it => (Array.isArray(it.files) && it.files.length ? it.files : [it.file]);

async function remove(it) {
  const names = filesOf(it);
  const what = names.length > 1 ? `파일 ${names.length}개` : `파일(${names[0]})`;
  if (!confirm(`"${it.title}" 기록을 삭제할까요?\\nuploads 폴더에 저장된 ${what}도 함께 지워집니다.`)) return;
  try {
    const res = await fetch('/api/delete', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ file: it.file }),
    });
    if (!res.ok && res.status !== 404) throw new Error((await res.json()).error);
  } catch (e) {
    alert(`삭제하지 못했습니다: ${e.message}`);
  }
  await refresh();
}

function add(parent, tag, text) {
  const el = parent.appendChild(document.createElement(tag));
  if (text) el.textContent = text;
  return el;
}

// 펼친 내용의 한 줄: '활동 유형  [봉사활동] [자격증 및 교육]' 처럼 이름과 꼬리표들. 값이 없으면 안내 글
function tagRow(parent, title, values, emptyText) {
  const p = add(parent, 'p');
  p.className = 'tags';
  add(p, 'b', title);
  if (Array.isArray(values) && values.length) values.forEach(v => add(p, 'span', v));
  else add(p, 'i', emptyText);
}

// 펼친 내용 안의 메모 칸. '보기'(메모 + 수정 버튼)와 '고치기'(입력 칸 + 저장·취소)를 오간다
function memoBox(parent, it) {
  const box = add(parent, 'div');
  box.className = 'memo-box';

  // 보기: 메모가 있으면 보여 주고(줄바꿈은 적은 그대로), 아래에 '메모 수정' 또는 '메모 쓰기' 버튼
  const view = focus => {
    box.replaceChildren();
    if (it.memo) {
      const text = add(box, 'p');
      text.className = 'memo-text';
      add(text, 'b', '메모');
      add(text, 'span', it.memo);
    }
    const edit = add(box, 'button', it.memo ? '메모 수정' : '메모 쓰기');
    edit.type = 'button';
    edit.className = 'plain';
    edit.addEventListener('click', form);
    if (focus) edit.focus();
  };

  // 고치기: 입력 칸에 지금 메모를 넣어 두고, 저장하면 서버에 보낸다. 다 지우고 저장하면 메모가 지워진다
  const form = () => {
    box.replaceChildren();
    const area = add(box, 'textarea');
    area.rows = 3;
    area.maxLength = MEMO_MAX;
    area.value = it.memo || '';
    area.setAttribute('aria-label', `${it.title} 메모`);
    const bar = add(box, 'div');
    bar.className = 'memo-bar';
    const save = add(bar, 'button', '저장');
    save.type = 'button';
    save.className = 'plain';
    const cancel = add(bar, 'button', '취소');
    cancel.type = 'button';
    cancel.className = 'plain';
    cancel.addEventListener('click', () => view(true));
    save.addEventListener('click', async () => {
      save.disabled = cancel.disabled = true;
      try {
        const res = await fetch('/api/memo', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ file: it.file, memo: area.value }),
        });
        const data = await res.json();
        if (!res.ok) throw new Error(data.error);
        it.memo = data.memo;   // 목록 전체를 다시 그리지 않고 이 기록의 메모만 바꾼다
        view(true);
      } catch (e) {
        alert(`메모를 저장하지 못했습니다: ${e.message}`);
        save.disabled = cancel.disabled = false;
      }
    });
    area.focus();
  };

  view(false);
}

// 기록 줄 앞에 붙는 아이콘 (고정된 그림이라 innerHTML 로 넣어도 안전)
const ICON = '<svg viewBox="0 0 20 20" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.5" '
  + 'stroke-linecap="round" aria-hidden="true"><path d="M6 3.5h8M4.5 6.5h11"/><rect x="3.5" y="9.5" width="13" height="7" rx="2"/></svg>';
const opened = new Set();   // 펼쳐 둔 기록. 목록을 다시 그려도 펼친 상태를 유지한다
const fresh = new Set();    // 이번에 등록한 기록 (파일 등록 화면의 타임라인에서 표시한다)

// 파일 등록 화면에서 방금 등록한 기록이 보이는 곳으로 내려간다
function showFresh(file) {
  const rec = [...$('u-list').children].find(el => el.dataset.key === file);
  if (!rec || $('view-upload').hidden) return;
  rec.scrollIntoView({ behavior: calm.matches ? 'auto' : 'smooth', block: 'nearest' });
}

// 타임라인(box) 안 기록마다 세로 자리 (box 위쪽에서 얼마나 아래인지). 기록 이름으로 찾는다
function positions(box) {
  const top = box.getBoundingClientRect().top;
  const at = new Map();
  for (const el of box.children) if (el.dataset.key) at.set(el.dataset.key, el.getBoundingClientRect().top - top);
  return at;
}

// 새 기록이 날짜순 자리에 끼어드는 움직임.
// 다시 그린 뒤, 원래 있던 기록은 예전 자리에서 새 자리로 부드럽게 내려가고(한 칸씩 밀림),
// 새 기록은 비워진 자리에 오른쪽에서 왼쪽으로 미끄러져 들어온다
function playInsert(box, before, newKey, beforeHeight) {
  if (calm.matches || box.offsetParent === null) return;   // 애니메이션 줄이기를 켰거나 화면에 안 보이면 그냥 둔다
  const now = positions(box);
  // 세로선은 타임라인 상자 높이를 따라 그려지므로, 상자 높이를 예전 높이에서 새 높이로 늘려 선도 함께 늘어나게 한다
  const height = box.offsetHeight;
  if (beforeHeight && Math.abs(height - beforeHeight) >= 1) {
    box.style.transition = 'none';
    box.style.height = `${beforeHeight}px`;
    requestAnimationFrame(() => requestAnimationFrame(() => {
      box.style.transition = 'height .45s cubic-bezier(.2, .7, .3, 1)';   // 기록들이 내려가는 움직임과 같은 속도
      box.style.height = `${height}px`;
      setTimeout(() => { box.style.height = ''; box.style.transition = ''; }, 500);
    }));
  }
  for (const el of box.children) {
    const key = el.dataset.key;
    if (!key) continue;
    if (key === newKey || !before.has(key)) {
      el.classList.add('arrive');
      el.addEventListener('animationend', () => el.classList.remove('arrive'), { once: true });
      continue;
    }
    const dy = before.get(key) - now.get(key);
    if (Math.abs(dy) < 1) continue;
    el.style.transition = 'none';
    el.style.transform = `translateY(${dy}px)`;   // 일단 예전 자리에 그려 두고
    requestAnimationFrame(() => requestAnimationFrame(() => {
      el.style.transition = 'transform .45s cubic-bezier(.2, .7, .3, 1)';
      el.style.transform = '';                     // 새 자리로 미끄러져 내려간다
      setTimeout(() => { el.style.transition = ''; }, 500);
    }));
  }
}

// 브라우저가 바로 그릴 수 있는 사진 파일인지 (미리보기에 씀)
const PHOTO_EXT = new Set(['jpg', 'jpeg', 'png', 'bmp', 'webp']);
const isPhoto = name => PHOTO_EXT.has(name.split('.').pop().toLowerCase());

// ── 검색: 위쪽 검색창(낱말) + 상세검색(기간 · 활동 유형 · 핵심 역량). 타임라인에 보일 기록을 고른다 ──
const OPTIONS = __OPTIONS__;   // 체크박스로 보여 줄 분류 이름 (extract_keywords.py 의 사전)
const FACETS = ['types', 'skills'];   // 체크박스 줄: 활동 유형, 핵심 역량
let records = [];              // 서버에서 받은 전체 기록 (진행 날짜순)
const picked = { types: new Set(), skills: new Set() };   // 체크해 둔 분류

const valuesOf = (it, key) => (Array.isArray(it[key]) ? it[key] : []);

// 지금 칸에 적혀 있거나 체크된 조건 (아직 적용 전일 수 있다)
function conditionsNow() {
  return {
    words: $('q').value.toLowerCase().split(' ').filter(Boolean),   // 띄어 쓴 낱말이 모두 들어 있는 기록을 찾는다
    from: $('from').value,
    to: $('to').value,
    types: [...picked.types].sort(),
    skills: [...picked.skills].sort(),
  };
}
const hasAny = c => !!(c.words.length || c.from || c.to || c.types.length || c.skills.length);
let applied = conditionsNow();   // '검색' 을 눌러 실제로 적용한 조건. 검색 결과는 이것으로 고른다
const searching = () => hasAny(applied);

// 조건을 바꾸면 '검색을 눌러 주세요' 를 띄운다 (결과는 아직 그대로)
function markDirty() {
  const now = conditionsNow();
  const dirty = JSON.stringify(now) !== JSON.stringify(applied);
  $('s-dirty').textContent = dirty ? '조건이 바뀌었습니다. 검색을 눌러 주세요' : '';
  $('reset').disabled = !hasAny(now) && !hasAny(applied);
}

// 지금 조건을 적용하고, 검색 결과를 미끄러지듯 바꾼다
function runSearch() {
  applied = conditionsNow();
  markDirty();
  swapResults();
}

$('run-search').addEventListener('click', runSearch);
$('q').addEventListener('input', markDirty);
$('q-form').addEventListener('submit', e => {
  e.preventDefault();
  setView('search');
  goTo('card-results');
  runSearch();
});
$('from').addEventListener('change', markDirty);
$('to').addEventListener('change', markDirty);
// 날짜 칸에서 Enter 를 누르면 바로 검색한다
for (const id of ['from', 'to']) {
  $(id).addEventListener('keydown', e => { if (e.key === 'Enter') { e.preventDefault(); runSearch(); } });
}
$('reset').addEventListener('click', () => {
  $('q').value = '';
  $('from').value = '';
  $('to').value = '';
  FACETS.forEach(key => picked[key].clear());
  renderFilters();
  runSearch();
});

// ── 검색 결과 바꾸기 ──
// 1) 지금 결과를 위에서부터 차례로 오른쪽으로 밀어 내보내고  2) 다 사라지면 새 결과를 그려
// 3) 위에서부터 차례로 왼쪽에서 미끄러져 들어오게 한다. '애니메이션 줄이기' 를 켰으면 바로 바꾼다
const STAGGER = 70;   // 줄마다 늦추는 시간(ms)
const STAGGER_MAX = 8;   // 이 줄 수까지만 늦춘다 (기록이 많아도 너무 오래 걸리지 않게)
let swapToken = 0;    // 바꾸는 도중에 또 누르면 앞의 것은 그만둔다
const wait = ms => new Promise(done => setTimeout(done, ms));

async function swapResults() {
  const box = $('s-list');
  const token = ++swapToken;
  const old = [...box.children];
  if (!calm.matches && old.length && !$('view-search').hidden) {
    box.classList.add('swapping');
    old.forEach((el, i) => {
      el.style.animationDelay = `${Math.min(i, STAGGER_MAX) * STAGGER}ms`;
      el.classList.remove('enter');
      el.classList.add('leave');
    });
    await wait(320 + Math.min(old.length - 1, STAGGER_MAX) * STAGGER + 60);
    if (token !== swapToken) return;
  }
  renderList();
  box.classList.remove('swapping');
  if (calm.matches) return;
  [...box.children].forEach((el, i) => {
    el.style.animationDelay = `${Math.min(i, STAGGER_MAX) * STAGGER}ms`;
    el.classList.add('enter');
    el.addEventListener('animationend', () => {   // 끝나면 움직임 표시를 지운다 (펼치기 등에 방해되지 않게)
      el.classList.remove('enter');
      el.style.animationDelay = '';
    }, { once: true });
  });
}

// 체크박스 줄을 그린다. 사전에 있는 분류에, 기록에만 남아 있는 분류를 더하고 옆에 해당 기록 수를 붙인다
function renderFilters() {
  for (const key of FACETS) {
    const box = $('f-' + key);
    box.replaceChildren();
    const count = new Map();
    for (const it of records) for (const v of valuesOf(it, key)) count.set(v, (count.get(v) || 0) + 1);
    const names = [...new Set([...(OPTIONS[key] || []), ...count.keys()])];
    for (const v of [...picked[key]]) if (!names.includes(v)) picked[key].delete(v);   // 없어진 분류의 체크는 푼다
    if (!names.length) { add(box, 'i', '분류가 붙은 기록이 아직 없습니다'); continue; }
    for (const name of names) {
      const label = add(box, 'label');
      const check = add(label, 'input');
      check.type = 'checkbox';
      check.checked = picked[key].has(name);
      check.addEventListener('change', () => {
        if (check.checked) picked[key].add(name); else picked[key].delete(name);
        markDirty();
      });
      add(label, 'span', name);
      add(label, 'i', `(${count.get(name) || 0})`);
    }
  }
}

// 검색 조건에 맞는 기록인지. 같은 줄의 체크는 하나라도 맞으면 되고, 줄끼리는 모두 맞아야 한다
function matches(it) {
  const words = applied.words;
  if (words.length) {
    // 제목 · 내용 · 메모 · 파일 이름 · 분야 · 활동 유형 · 핵심 역량 어디에든 낱말이 모두 들어 있어야 한다
    const hay = [it.title, it.program, it.memo, ...filesOf(it),
                 ...valuesOf(it, 'keywords'), ...valuesOf(it, 'types'), ...valuesOf(it, 'skills')]
      .filter(Boolean).join(' ').toLowerCase();
    if (!words.every(w => hay.includes(w))) return false;
  }
  const { from, to } = applied;
  if (from || to) {
    // 진행 기간이 검색 기간과 하루라도 겹치면 맞는 것으로 본다. 날짜를 못 찾은 기록은 뺀다
    if (!it.start) return false;
    if (from && (it.end || it.start) < from) return false;
    if (to && it.start > to) return false;
  }
  return FACETS.every(key => !applied[key].length || valuesOf(it, key).some(v => applied[key].includes(v)));
}

async function refresh() {
  records = await (await fetch('/api/items')).json();
  renderDashboard();
  renderFilters();
  renderList();
}

// 홈 화면의 타임라인에는 전체 기록을, 상세검색 화면의 '검색 결과' 에는 조건에 맞는 기록만 그린다
function renderList() {
  const found = records.filter(matches);
  markDirty();
  for (const id of SAVE_BUTTONS) $(id).disabled = !records.length;
  $('save-image-3').disabled = !found.length;
  $('count').textContent = `(${records.length}건 · 프로그램 진행 날짜순)`;
  $('u-count').textContent = $('count').textContent;
  $('s-count').textContent = searching()
    ? `(전체 ${records.length}건 중 ${found.length}건 · 프로그램 진행 날짜순)`
    : `(조건 없음 · 전체 ${records.length}건)`;
  drawRecords(list, records, '아직 기록이 없습니다.');
  drawRecords($('u-list'), records, '아직 기록이 없습니다. 왼쪽에서 파일을 등록해 보세요.');
  drawRecords($('s-list'), found, records.length ? '검색 조건에 맞는 기록이 없습니다.' : '아직 기록이 없습니다.');
}

// 기록들을 세로 타임라인으로 그린다 (box: 그릴 자리)
function drawRecords(box, items, emptyText) {
  box.replaceChildren();
  box.classList.toggle('timeline', items.length > 0);   // 보여 줄 기록이 있을 때만 세로선을 그린다
  if (!items.length) { add(box, 'p', emptyText).className = 'empty'; return; }
  const today = todayText();
  for (const it of items) {
    const rec = add(box, 'div');
    rec.className = 'rec';
    rec.dataset.key = it.file;   // '다가오는 일정' 에서 이 기록을 찾아올 때 쓴다
    if (box.id === 'u-list' && fresh.has(it.file)) rec.classList.add('fresh');
    add(rec, 'span').className = 'dot';   // 세로선 위의 동그라미. 펼치면 커진다
    const row = add(rec, 'div');
    row.className = 'row';

    // 상자: 굵은 프로그램 이름, 그 아래에 옅은 진행 날짜. 누르면 아래에 등록한 파일이 펼쳐진다
    const toggle = add(row, 'button');
    toggle.type = 'button';
    toggle.className = 'toggle';
    const ico = add(toggle, 'span');
    ico.className = 'ico';
    ico.innerHTML = ICON;
    const label = add(toggle, 'span');
    label.className = 'label';
    add(label, 'span', it.title).className = 'name';
    const line = add(label, 'span');
    line.className = 'sub-line';
    const period = it.end && it.end !== it.start ? ` ~ ${it.end}` : '';
    add(line, 'span', (it.start || '날짜 없음') + period).className = 'when';
    // 아직 오지 않은 날짜가 있으면 가장 가까운 것 하나를 딱지로 붙인다: '신청 마감 D-3', '프로그램 시작 D-21'
    const next = upcomingOf(it, today).sort((a, b) => a.left - b.left)[0];
    if (next) {
      add(line, 'span', `${next.kind} ${dday(next.left)}`).className = next.left <= NEAR_DAYS ? 'due near' : 'due';
    }

    const del = add(row, 'button', '삭제');
    del.type = 'button';
    del.className = 'plain del';
    del.setAttribute('aria-label', `${it.title} 기록 삭제`);
    del.addEventListener('click', () => remove(it));

    // 펼친 내용: 등록한 파일 목록(파일마다 '읽기'), 그 아래에 활동 유형 · 핵심 역량 · 분야 · 내용
    // (fold · clip 은 내용 상자를 부드럽게 펼치고 접기 위한 틀)
    const fold = add(rec, 'div');
    fold.className = 'fold';
    const clip = add(fold, 'div');
    clip.className = 'clip';
    const kids = add(clip, 'div');
    kids.className = 'kids';
    const files = add(kids, 'ul');
    files.setAttribute('aria-label', '등록한 파일');
    const readable = new Set(it.readable || []);
    filesOf(it).forEach(name => {
      const li = add(files, 'li');
      add(li, 'span', name);
      if (readable.has(name)) {
        const acts = add(li, 'div');
        acts.className = 'file-acts';
        // 읽기: 새 탭에서 연다 (PDF·이미지는 원본, DOCX·글 파일은 추출한 글자)
        const read = add(acts, 'a', '읽기');
        read.className = 'plain';
        read.href = '/files/' + encodeURIComponent(name);
        read.target = '_blank';
        read.rel = 'noopener';
        read.setAttribute('aria-label', `${name} 읽기 (새 탭)`);
        // 저장: 올린 원본 파일을 같은 이름으로 내 컴퓨터에 내려받는다
        const keep = add(acts, 'a', '저장');
        keep.className = 'plain';
        keep.href = '/files/' + encodeURIComponent(name) + '?download=1';
        keep.download = name;
        keep.setAttribute('aria-label', `${name} 저장 (내려받기)`);
      } else {
        add(li, 'i', '원본 없음');   // 터미널로 넣은 기록처럼 uploads 폴더에 파일이 없는 경우
      }
    });
    // 사진 미리보기: uploads 폴더에 있는 이미지 파일을 작게 보여 준다 (누르면 새 탭에서 크게)
    const photos = filesOf(it).filter(name => readable.has(name) && isPhoto(name));
    if (photos.length) {
      const thumbs = add(kids, 'div');
      thumbs.className = 'thumbs';
      for (const name of photos) {
        const link = add(thumbs, 'a');
        link.href = '/files/' + encodeURIComponent(name);
        link.target = '_blank';
        link.rel = 'noopener';
        const img = add(link, 'img');
        img.loading = 'lazy';   // 펼쳐서 화면에 보일 때 불러온다
        img.alt = name;
        img.src = link.href;
      }
    }
    // 메모: 적어 둔 메모를 보여 주고, 그 자리에서 고치거나 새로 쓸 수 있다
    memoBox(kids, it);
    // 신청 기간: 문서에서 찾았을 때만 보여 준다
    if (it.apply_start || it.apply_end) {
      const p = add(kids, 'p');
      p.className = 'tags';
      add(p, 'b', '신청 기간');
      add(p, 'i', applyText(it));
    }
    const old = '예전 기록이라 비어 있습니다 (다시 등록하면 채워집니다)';
    tagRow(kids, '활동 유형', it.types, it.types ? '없음' : old);
    tagRow(kids, '핵심 역량', it.skills, it.skills ? '단서 부족' : old);
    tagRow(kids, '분야', it.keywords, '없음');
    if (it.program) add(kids, 'p', it.program).className = 'meta';

    // open 클래스만 바꾸면 CSS 가 내용 상자를 부드럽게 펼치고 동그라미를 키운다
    const show = on => {
      rec.classList.toggle('open', on);
      toggle.setAttribute('aria-expanded', String(on));
    };
    show(opened.has(it.file));
    toggle.addEventListener('click', () => {
      const on = !rec.classList.contains('open');
      if (on) opened.add(it.file); else opened.delete(it.file);
      show(on);
    });
  }
}

// ── 대시보드: 숫자 카드와 그래프. 검색 조건과 상관없이 항상 전체 기록으로 그린다 ──
const SVG_NS = 'http://www.w3.org/2000/svg';
const METER_ROWS = 5;   // 분류별 막대 카드에 보여 줄 줄 수
const SOON_ROWS = 6;    // '다가오는 일정' 카드에 보여 줄 줄 수
const NEAR_DAYS = 7;    // 이 날 수 안으로 다가온 일정은 빨갛게 강조하고, 종 모양 버튼에 그 수를 띄운다
// 진행 상태. 색은 상태마다 정해 두어서 기록이 바뀌어도 같은 상태는 늘 같은 색이다
const STATES = [
  { key: 'done', name: '완료', color: 'var(--series-1)' },
  { key: 'now', name: '진행 중', color: 'var(--series-2)' },
  { key: 'soon', name: '예정', color: 'var(--series-3)' },
  { key: 'none', name: '날짜 없음', color: 'var(--series-none)' },
];
let trendTable = false;   // 월별 활동을 그래프 대신 표로 보고 있는지
let trendWidth = 0;       // 월별 활동 그래프를 마지막으로 그린 너비

$('trend-view').addEventListener('click', () => { trendTable = !trendTable; renderTrend(); });
// 위쪽 줄의 메뉴 버튼은 왼쪽 메뉴를 열고 닫고, 메뉴 맨 아래의 둥근 버튼은 닫는다
$('menu-btn').addEventListener('click', () => setMenu(!document.body.classList.contains('menu')));
$('side-toggle').addEventListener('click', () => {
  setMenu(false);
  $('menu-btn').focus();   // 닫히면서 사라지는 버튼 대신 메뉴 버튼으로 초점을 옮긴다
});
// '홈 화면'(과 메뉴 맨 위의 이름)을 누르면 처음 화면으로 돌아간다: 맨 위로 올라가고 왼쪽 메뉴는 다시 숨는다
for (const id of ['go-home', 'brand']) {
  $(id).addEventListener('click', e => {
    e.preventDefault();
    setMenu(false);
    setView('home');
    window.scrollTo({ top: 0, behavior: calm.matches ? 'auto' : 'smooth' });
    $('menu-btn').focus({ preventScroll: true });   // 초점을 옮기느라 화면이 덜컥 움직이지 않게
  });
}
// 그래프 상자의 너비가 바뀌면(창 크기 조절, 왼쪽 메뉴가 미끄러져 나오고 들어가는 동안) 그 너비에 맞춰 다시 그린다
new ResizeObserver(() => {
  const w = $('trend-box').clientWidth;
  if (w && w !== trendWidth) renderTrend();
}).observe($('trend-box'));

// ── 화면 바꾸기: 주소 끝이 #upload 이면 파일 등록, #search 이면 상세검색, 아니면 홈 화면.
//    뒤로 가기 · 앞으로 가기도 따라간다 ──
const VIEWS = { home: ['view-home', 'go-home'], upload: ['view-upload', 'nav-upload'], search: ['view-search', 'nav-search'] };
for (const btn of document.querySelectorAll('.back-home')) {
  btn.addEventListener('click', () => {
    setView('home');
    window.scrollTo({ top: 0, behavior: calm.matches ? 'auto' : 'smooth' });
  });
}
window.addEventListener('popstate', route);
window.addEventListener('hashchange', route);

// 화면만 바꾼다 (주소는 그대로)
function showView(name) {
  for (const key in VIEWS) {
    const [view, link] = VIEWS[key], on = key === name;
    $(view).hidden = !on;
    $(link).classList.toggle('on', on);
    if (on) $(link).setAttribute('aria-current', 'page'); else $(link).removeAttribute('aria-current');
  }
}

// 화면을 바꾸고 주소도 맞춘다 (뒤로 가기를 누르면 앞 화면으로 돌아간다)
function setView(name) {
  const hash = name === 'home' ? '' : '#' + name;
  if (location.hash !== hash) history.pushState(null, '', hash || location.pathname + location.search);
  showView(name);
}

// 주소를 보고 화면을 고른다: #upload · #search, 또는 왼쪽 메뉴의 '#card-soon' 같은 카드 주소
function route() {
  const id = decodeURIComponent(location.hash.slice(1));
  if (Object.prototype.hasOwnProperty.call(VIEWS, id)) { showView(id); window.scrollTo(0, 0); return; }
  const target = id ? $(id) : null;
  const name = Object.keys(VIEWS).find(key => target && $(VIEWS[key][0]).contains(target)) || 'home';
  showView(name);
  if (target) goTo(id); else window.scrollTo(0, 0);
}

// 왼쪽 메뉴를 열거나 닫는다. 미끄러지는 움직임은 CSS 가 맡는다 (body 의 menu 클래스만 바꾼다)
function setMenu(on) {
  document.body.classList.toggle('menu', on);
  $('menu-btn').setAttribute('aria-expanded', String(on));
  $('menu-btn').setAttribute('aria-label', on ? '메뉴 닫기' : '메뉴 열기');
}

function svgAdd(parent, tag, attrs, text) {
  const el = parent.appendChild(document.createElementNS(SVG_NS, tag));
  for (const key in attrs) el.setAttribute(key, attrs[key]);
  if (text !== undefined) el.textContent = text;
  return el;
}

// 그래프 위에 뜨는 설명 상자: 값을 굵게 먼저, 그 아래에 이름과 딸린 줄들
function fillTip(tip, value, label, lines) {
  tip.replaceChildren();
  add(tip, 'b', value);
  add(tip, 'span', label);
  for (const line of lines || []) add(tip, 'span', line);
}

// 상자(box) 안의 (x, y) 지점 위쪽에 설명 상자를 놓는다. 오른쪽 자리가 모자라면 왼쪽에 놓는다
function placeTip(tip, box, x, y) {
  tip.hidden = false;
  tip.style.left = '0px';   // 너비를 제대로 재려고 먼저 왼쪽 끝에 둔다
  const w = tip.offsetWidth, h = tip.offsetHeight;
  let left = x + 12;
  if (left + w > box.clientWidth) left = x - w - 12;
  tip.style.left = `${Math.max(0, left)}px`;
  tip.style.top = `${Math.max(0, y - h - 10)}px`;
}

// 오늘 날짜로 본 기록의 진행 상태
function stateOf(it, today) {
  if (!it.start) return 'none';
  if ((it.end || it.start) < today) return 'done';
  return it.start > today ? 'soon' : 'now';
}

// ── 다가오는 일정: 아직 오지 않은 신청 시작 · 신청 마감 · 프로그램 시작 날짜를 알려 준다 ──
$('bell').addEventListener('click', () => { setView('home'); goTo('card-soon'); });

// 'YYYY-MM-DD' 날짜가 오늘(today)부터 며칠 뒤인지. 오늘이면 0
function daysUntil(day, today) {
  const at = text => { const [y, m, d] = text.split('-').map(Number); return Date.UTC(y, m - 1, d); };
  return Math.round((at(day) - at(today)) / 86400000);
}

// 남은 날 수를 'D-3' 이나 '오늘' 로
function dday(left) {
  return left > 0 ? `D-${left}` : '오늘';
}

// 기록 하나에서 아직 오지 않은(오늘 포함) 날짜들을 날짜순으로
function upcomingOf(it, today) {
  const out = [];
  const push = (kind, day) => out.push({ kind, day, left: daysUntil(day, today), it });
  if (it.apply_start && it.apply_start >= today) push('신청 시작', it.apply_start);
  if (it.apply_end && it.apply_end >= today) push('신청 마감', it.apply_end);
  if (it.start && it.start >= today) push('프로그램 시작', it.start);
  return out.sort((a, b) => a.left - b.left);
}

// 신청 기간을 글로: '2026-12-01 ~ 2026-12-14'. 마감 날짜만 알면 '2026-12-11 까지'
function applyText(it) {
  if (it.apply_start && it.apply_end) {
    return it.apply_start === it.apply_end ? it.apply_start : `${it.apply_start} ~ ${it.apply_end}`;
  }
  return it.apply_end ? `${it.apply_end} 까지` : `${it.apply_start} 부터`;
}

// 타임라인에서 그 기록을 펼치고 그 자리로 내려간다 (검색 조건에 가려져 있으면 타임라인 카드까지만)
function showRecord(it) {
  opened.add(it.file);
  renderList();
  setView('home');
  const rec = [...list.children].find(el => el.dataset.key === it.file);
  (rec || $('card-timeline')).scrollIntoView({ behavior: calm.matches ? 'auto' : 'smooth', block: rec ? 'center' : 'start' });
}

// '다가오는 일정' 카드와 종 모양 버튼의 숫자를 채운다
function renderSoon() {
  const today = todayText();
  const events = records.flatMap(it => upcomingOf(it, today)).sort((a, b) => a.left - b.left);
  const near = events.filter(e => e.left <= NEAR_DAYS).length;
  $('bell-count').hidden = !near;
  $('bell-count').textContent = String(near);
  $('bell').setAttribute('aria-label',
    `다가오는 일정 ${events.length}건 보기` + (near ? ` (${NEAR_DAYS}일 안 ${near}건)` : ''));
  $('soon-count').textContent = events.length ? `(${events.length}건)` : '';
  $('soon-more').textContent = events.length > SOON_ROWS
    ? `그 뒤의 일정 ${events.length - SOON_ROWS}건은 타임라인의 딱지로 볼 수 있습니다.` : '';
  const ul = $('soon');
  ul.replaceChildren();
  if (!events.length) {
    add(ul, 'li', '다가오는 일정이 없습니다. 날짜가 아직 오지 않은 프로그램을 등록하면 여기에 알려 드립니다.').className = 'empty';
    return;
  }
  for (const e of events.slice(0, SOON_ROWS)) {
    const btn = add(add(ul, 'li'), 'button');
    btn.type = 'button';
    btn.className = 'soon-row';
    btn.title = '누르면 타임라인에서 이 기록을 펼쳐 봅니다';
    add(btn, 'span', dday(e.left)).className = e.left <= NEAR_DAYS ? 'dday near' : 'dday';
    const main = add(btn, 'span');
    main.className = 'soon-main';
    add(main, 'span', `${e.kind} · ${e.day}`).className = 'soon-what';
    add(main, 'span', e.it.title).className = 'soon-title';
    btn.addEventListener('click', () => showRecord(e.it));
  }
}

// 숫자 카드 4개를 채우고, 상태별 기록 수를 돌려준다
function renderStats() {
  const today = todayText();
  const tally = { done: 0, now: 0, soon: 0, none: 0 };
  for (const it of records) tally[stateOf(it, today)]++;
  const dated = records.length - tally.none;

  const starts = records.map(it => it.start).filter(Boolean).sort();
  const ends = records.map(it => it.end || it.start).filter(Boolean).sort();
  $('s-total').textContent = `${records.length}건`;
  $('s-total-note').textContent = !records.length ? '아직 기록이 없습니다'
    : !dated ? '날짜를 찾은 기록이 없습니다'
    : `${starts[0]} ~ ${ends[ends.length - 1]}`;

  $('s-active').textContent = `${tally.now + tally.soon}건`;
  $('s-active-note').textContent = `진행 중 ${tally.now}건 · 예정 ${tally.soon}건`;

  const rate = dated ? Math.round(tally.done / dated * 100) : 0;
  $('s-done').textContent = dated ? `${rate}%` : '–';
  $('s-done-bar').style.width = `${rate}%`;
  $('s-done-note').textContent = dated ? `날짜 있는 ${dated}건 중 ${tally.done}건 완료` : '날짜 있는 기록이 없습니다';

  let docs = 0, photos = 0;
  for (const it of records) {
    for (const name of filesOf(it)) { if (isPhoto(name)) photos++; else docs++; }
  }
  $('s-files').textContent = `${docs + photos}개`;
  $('s-files-note').textContent = `문서 ${docs}개 · 사진 ${photos}개`;
  return tally;
}

// 진행 상태 도넛: 전체 기록을 완료 · 진행 중 · 예정 · 날짜 없음으로 나눈다
function renderDonut(tally) {
  const box = $('donut-box'), svg = $('donut'), tip = $('donut-tip'), legend = $('donut-legend');
  svg.replaceChildren();
  legend.replaceChildren();
  tip.hidden = true;
  const total = records.length;
  const C = 100, R = 78;   // 중심, 고리 반지름
  if (!total) svgAdd(svg, 'circle', { class: 'ring', cx: C, cy: C, r: R });   // 기록이 없으면 빈 고리

  const parts = STATES.filter(s => tally[s.key] > 0);
  let angle = -Math.PI / 2;   // 12시 방향에서 시작해 시계 방향으로
  for (const s of parts) {
    const n = tally[s.key], share = n / total;
    const span = share * Math.PI * 2;
    const gap = parts.length > 1 ? Math.min(1 / R, span / 4) : 0;   // 조각 사이를 2px 쯤 띄운다
    const a0 = angle + gap, a1 = angle + span - gap;
    angle += span;
    let arc;
    if (parts.length === 1) {
      arc = svgAdd(svg, 'circle', { class: 'arc', cx: C, cy: C, r: R });
    } else {
      const x0 = (C + R * Math.cos(a0)).toFixed(2), y0 = (C + R * Math.sin(a0)).toFixed(2);
      const x1 = (C + R * Math.cos(a1)).toFixed(2), y1 = (C + R * Math.sin(a1)).toFixed(2);
      const big = a1 - a0 > Math.PI ? 1 : 0;
      arc = svgAdd(svg, 'path', { class: 'arc', d: `M${x0} ${y0}A${R} ${R} 0 ${big} 1 ${x1} ${y1}` });
    }
    arc.style.stroke = s.color;
    const figure = `${n}건 (${Math.round(share * 100)}%)`;
    arc.setAttribute('tabindex', '0');
    arc.setAttribute('role', 'img');
    arc.setAttribute('aria-label', `${s.name} ${figure}`);
    // 조각에 마우스를 올리거나 탭 키로 가면 이름과 값을 보여 준다
    const tell = (x, y) => { fillTip(tip, figure, s.name); placeTip(tip, box, x, y); };
    arc.addEventListener('pointermove', e => {
      const r = box.getBoundingClientRect();
      tell(e.clientX - r.left, e.clientY - r.top);
    });
    arc.addEventListener('pointerleave', () => { tip.hidden = true; });
    arc.addEventListener('focus', () => {
      const r = box.getBoundingClientRect(), a = arc.getBoundingClientRect();
      tell(a.left + a.width / 2 - r.left, a.top + a.height / 2 - r.top);
    });
    arc.addEventListener('blur', () => { tip.hidden = true; });
  }
  svgAdd(svg, 'text', { class: 'donut-total', x: C, y: C - 2, 'text-anchor': 'middle' }, String(total));
  svgAdd(svg, 'text', { x: C, y: C + 18, 'text-anchor': 'middle' }, '전체 기록(건)');

  // 범례: 상태 이름과 건수 (그림을 보지 않아도 값을 읽을 수 있다)
  for (const s of STATES) {
    if (s.key === 'none' && !tally.none) continue;
    const li = add(legend, 'li');
    add(li, 'i').style.background = s.color;
    add(li, 'span', s.name);
    add(li, 'b', `${tally[s.key]}건`);
  }
}

// 'YYYY-MM-DD' → 달 번호(연 × 12 + 월 - 1), 그리고 그 반대
const monthOf = text => { const [y, m] = String(text).split('-'); return Number(y) * 12 + Number(m) - 1; };
const monthName = n => `${Math.floor(n / 12)}년 ${n % 12 + 1}월`;

// 월별 활동 자료: 달마다 그 달에 하루라도 진행한 프로그램들. 적어도 6달, 많아도 가장 최근 12달
function trendData() {
  const spans = [];
  for (const it of records) {
    if (!it.start) continue;
    const a = monthOf(it.start), b = monthOf(it.end || it.start);
    if (!Number.isFinite(a)) continue;
    spans.push({ a, b: Number.isFinite(b) && b >= a ? b : a, title: it.title });
  }
  let first = monthOf(todayText()), last = first;
  for (const s of spans) { first = Math.min(first, s.a); last = Math.max(last, s.b); }
  first = Math.max(Math.min(first, last - 5), last - 11);
  const rows = [];
  for (let m = first; m <= last; m++) {
    rows.push({ month: m, titles: spans.filter(s => s.a <= m && s.b >= m).map(s => s.title) });
  }
  return { rows, dated: spans.length, older: spans.filter(s => s.b < first).length };
}

// 월별 활동: 꺾은선 그래프(또는 같은 내용의 표)
function renderTrend() {
  const box = $('trend-box'), svg = $('trend'), tip = $('trend-tip'), table = $('trend-table');
  const { rows, dated, older } = trendData();
  const n = rows.length, lastI = n - 1;
  $('trend-sub').textContent = !dated ? '날짜를 찾은 기록이 아직 없어서 그래프가 비어 있습니다.'
    : '달마다 진행한 프로그램 수 · 전체 기록 기준' + (older ? ` (그보다 앞선 기록 ${older}건은 그래프 밖)` : '');
  $('trend-view').textContent = trendTable ? '그래프로 보기' : '표로 보기';
  $('trend-chart').hidden = trendTable;
  table.hidden = !trendTable;
  tip.hidden = true;

  // 표: 그래프와 같은 내용을 글자로
  table.replaceChildren();
  const sheet = add(table, 'table');
  sheet.className = 'viz-table';
  const headRow = add(add(sheet, 'thead'), 'tr');
  for (const h of ['달', '프로그램 수', '프로그램']) add(headRow, 'th', h).scope = 'col';
  const tbody = add(sheet, 'tbody');
  for (const r of rows) {
    const tr = add(tbody, 'tr');
    add(tr, 'td', monthName(r.month)).className = 'num';
    add(tr, 'td', `${r.titles.length}건`).className = 'num';
    add(tr, 'td', r.titles.join(', ') || '–');
  }

  // 그래프: 화면 너비에 맞춰 그린다
  trendWidth = box.clientWidth;
  const W = Math.max(280, trendWidth || 600), H = 300;
  const L = 36, R = 20, T = 26, B = 30;   // 여백: 왼쪽(눈금 숫자), 오른쪽, 위(값 글자), 아래(달 이름)
  svg.replaceChildren();
  svg.setAttribute('viewBox', `0 0 ${W} ${H}`);
  svg.setAttribute('height', H);

  const most = Math.max(1, ...rows.map(r => r.titles.length));
  const step = Math.max(1, Math.ceil(most / 4));
  const yMax = Math.ceil(most / step) * step;
  const gapX = (W - L - R) / Math.max(1, n - 1);
  const x = i => L + i * gapX;
  const y = v => T + (H - T - B) * (1 - v / yMax);

  // 가로 눈금선과 왼쪽 숫자
  for (let v = 0; v <= yMax; v += step) {
    svgAdd(svg, 'line', { class: v ? 'gl' : 'axis', x1: L, x2: W - R, y1: y(v), y2: y(v) });
    svgAdd(svg, 'text', { x: L - 8, y: y(v) + 4, 'text-anchor': 'end' }, String(v));
  }
  // 아래 달 이름. 좁으면 건너뛰며 적고, 처음 적는 달과 1월에는 연도를 붙인다
  const every = Math.max(1, Math.ceil(n / Math.max(1, Math.floor((W - L - R) / 60))));
  let named = false;
  rows.forEach((r, i) => {
    if ((lastI - i) % every) return;
    const m = r.month % 12 + 1;
    const name = !named || m === 1 ? `${String(Math.floor(r.month / 12)).slice(2)}년 ${m}월` : `${m}월`;
    named = true;
    svgAdd(svg, 'text', { x: x(i), y: H - 8, 'text-anchor': 'middle' }, name);
  });

  // 선과 그 아래 옅은 면. 점 사이를 부드럽게 잇되, 두 점의 값 범위를 벗어나지 않게 한다
  const pts = rows.map((r, i) => [x(i), y(r.titles.length)]);
  let d = `M${pts[0][0].toFixed(1)} ${pts[0][1].toFixed(1)}`;
  for (let i = 0; i < lastI; i++) {
    const p0 = pts[Math.max(0, i - 1)], p1 = pts[i], p2 = pts[i + 1], p3 = pts[Math.min(lastI, i + 2)];
    const lo = Math.min(p1[1], p2[1]), hi = Math.max(p1[1], p2[1]);
    const clamp = v => Math.min(hi, Math.max(lo, v));
    const c1x = p1[0] + (p2[0] - p0[0]) / 6, c1y = clamp(p1[1] + (p2[1] - p0[1]) / 6);
    const c2x = p2[0] - (p3[0] - p1[0]) / 6, c2y = clamp(p2[1] - (p3[1] - p1[1]) / 6);
    d += `C${c1x.toFixed(1)} ${c1y.toFixed(1)} ${c2x.toFixed(1)} ${c2y.toFixed(1)} ${p2[0].toFixed(1)} ${p2[1].toFixed(1)}`;
  }
  svgAdd(svg, 'path', { class: 'area', d: `${d}L${pts[lastI][0].toFixed(1)} ${y(0)}L${pts[0][0].toFixed(1)} ${y(0)}Z` });
  svgAdd(svg, 'path', { class: 'line', d });
  const cross = svgAdd(svg, 'line', { class: 'cross', y1: T, y2: H - B, visibility: 'hidden' });
  const dots = pts.map(p => svgAdd(svg, 'circle', { class: 'pt', cx: p[0], cy: p[1], r: 4 }));

  // 값 글자는 마지막 달과 가장 많은 달에만 적는다 (나머지는 눈금 · 설명 상자 · 표로 읽는다)
  let peak = 0;
  rows.forEach((r, i) => { if (r.titles.length > rows[peak].titles.length) peak = i; });
  svgAdd(svg, 'text', { class: 'val', x: pts[lastI][0] + 6, y: pts[lastI][1] - 10, 'text-anchor': 'end' },
    `${rows[lastI].titles.length}건`);
  if (peak !== lastI && rows[peak].titles.length && pts[lastI][0] - pts[peak][0] >= 48) {
    svgAdd(svg, 'text', { class: 'val', x: pts[peak][0], y: pts[peak][1] - 10, 'text-anchor': 'middle' },
      `${rows[peak].titles.length}건`);
  }
  svg.setAttribute('aria-label', `월별 활동 그래프. ${monthName(rows[0].month)}부터 ${monthName(rows[lastI].month)}까지. `
    + (rows[peak].titles.length
      ? `가장 많은 달은 ${monthName(rows[peak].month)} ${rows[peak].titles.length}건. `
      : '진행한 프로그램이 없습니다. ')
    + '좌우 화살표 키로 달마다 값을 볼 수 있습니다.');

  // 마우스를 올리면 가장 가까운 달에 세로선을 긋고 그 달의 값과 프로그램 이름을 보여 준다.
  // 그래프에 탭 키로 가서 좌우 화살표 키를 눌러도 똑같이 볼 수 있다
  let hot = -1;
  const aim = i => {
    hot = i;
    dots.forEach((dot, k) => dot.setAttribute('r', k === i ? 6 : 4));
    if (i < 0) { cross.setAttribute('visibility', 'hidden'); tip.hidden = true; return; }
    cross.setAttribute('x1', pts[i][0]);
    cross.setAttribute('x2', pts[i][0]);
    cross.setAttribute('visibility', 'visible');
    const titles = rows[i].titles;
    const lines = titles.slice(0, 4).map(t => `· ${t}`);
    if (titles.length > 4) lines.push(`외 ${titles.length - 4}건`);
    fillTip(tip, `${titles.length}건`, monthName(rows[i].month), lines);
    const k = (svg.getBoundingClientRect().width || W) / W;
    placeTip(tip, box, pts[i][0] * k, pts[i][1] * k);
  };
  const near = i => Math.max(0, Math.min(lastI, i));
  svg.onpointermove = e => {
    const rect = svg.getBoundingClientRect();
    const px = (e.clientX - rect.left) * W / (rect.width || W);
    aim(near(Math.round((px - L) / gapX)));
  };
  svg.onpointerleave = () => aim(-1);
  svg.onfocus = () => { if (hot < 0) aim(lastI); };
  svg.onblur = () => aim(-1);
  svg.onkeydown = e => {
    if (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight') return;
    e.preventDefault();
    aim(near((hot < 0 ? lastI : hot) + (e.key === 'ArrowRight' ? 1 : -1)));
  };
}

// 활동 유형 · 핵심 역량 카드: 기록이 많은 분류부터 막대로. 막대 길이는 전체 기록 가운데 차지하는 비율
function renderMeters() {
  for (const key of FACETS) {
    const ul = $('m-' + key);
    ul.replaceChildren();
    const count = new Map();
    for (const it of records) for (const v of valuesOf(it, key)) count.set(v, (count.get(v) || 0) + 1);
    // 건수가 같으면 사전에 적힌 순서대로
    const ranked = [...new Set([...(OPTIONS[key] || []), ...count.keys()])]
      .filter(name => count.get(name))
      .sort((a, b) => count.get(b) - count.get(a));
    $('m-' + key + '-more').textContent = ranked.length > METER_ROWS
      ? `그 밖의 분류 ${ranked.length - METER_ROWS}개는 아래 상세검색에서 볼 수 있습니다.` : '';
    if (!ranked.length) { add(ul, 'li', '분류가 붙은 기록이 아직 없습니다.').className = 'empty'; continue; }
    for (const name of ranked.slice(0, METER_ROWS)) {
      const n = count.get(name), share = n / records.length * 100;
      const btn = add(add(ul, 'li'), 'button');
      btn.type = 'button';
      btn.className = 'meter';
      btn.title = `전체 ${records.length}건 중 ${n}건 (${Math.round(share)}%) · 누르면 상세검색에서 이 분류만 봅니다`;
      const line = add(btn, 'span');
      line.className = 'meter-top';
      add(line, 'span', name);
      add(line, 'span', `${n}건`);
      const bar = add(btn, 'span');
      bar.className = 'meter-bar';
      add(bar, 'i').style.width = `${share}%`;
      // 누르면 상세검색 화면에서 이 분류만 체크하고 검색 결과로 내려간다
      btn.addEventListener('click', () => {
        FACETS.forEach(k => picked[k].clear());
        picked[key].add(name);
        renderFilters();
        setView('search');
        goTo('card-results');
        runSearch();
      });
    }
  }
}

function renderDashboard() {
  renderDonut(renderStats());
  renderTrend();
  renderMeters();
  renderSoon();
}

// ── 타임라인을 PNG 그림으로 저장 ──
// 화면을 찍는 것이 아니라 기록을 캔버스에 다시 그려서 내려받는다 (홈 화면 버튼은 전체, '검색 결과' 의 버튼은 조건에 맞는 기록).
// 펼쳐 둔 기록은 그림에서도 분야·파일·내용까지 넣고 동그라미를 크게 그린다. 배경은 항상 흰색
SAVE_BUTTONS.forEach(id => $(id).addEventListener('click', () => saveImage(records, false)));
$('save-image-3').addEventListener('click', () => saveImage(records.filter(matches), searching()));

// 글을 칸 너비에 맞춰 여러 줄로 나눈다. 한글은 띄어쓰기 없이도 줄이 바뀌어야 하므로 글자 단위로 자른다
function wrapLines(ctx, text, maxWidth) {
  const lines = [];
  let line = '';
  for (const ch of String(text)) {
    if (line && ctx.measureText(line + ch).width > maxWidth) {
      lines.push(line);
      line = ch.trim();   // 줄 첫머리의 빈칸은 버린다
    } else {
      line += ch;
    }
  }
  lines.push(line);
  return lines;
}

// 모서리가 둥근 상자 모양의 길을 만든다
function roundBox(ctx, x, y, w, h, r) {
  ctx.beginPath();
  ctx.moveTo(x + r, y);
  ctx.arcTo(x + w, y, x + w, y + h, r);
  ctx.arcTo(x + w, y + h, x, y + h, r);
  ctx.arcTo(x, y + h, x, y, r);
  ctx.arcTo(x, y, x + w, y, r);
  ctx.closePath();
}

function disc(ctx, x, y, r) {
  ctx.beginPath();
  ctx.arc(x, y, r, 0, Math.PI * 2);
}

function todayText() {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
}

function saveImage(items, filtered) {
  if (!items.length) return;

  const W = 760, PAD = 32, HEAD = 92;   // 그림 너비, 바깥 여백, 머리글 높이
  const LX = 44;                        // 세로선의 가로 위치
  const BX = 78, BW = W - BX - PAD;     // 상자의 왼쪽 위치와 너비
  const TW = BW - 32, GAP = 14;         // 상자 안 글 너비, 상자 사이 간격
  const INK = '#3a3b45', SUB = '#6e707e', ACCENT = '#4e73df';
  const FONT = 'Nunito, "Nanum Gothic", "Malgun Gothic", system-ui, sans-serif';
  const font = (px, bold) => `${bold ? '700 ' : ''}${px}px ${FONT}`;
  const canvas = document.createElement('canvas');
  const ctx = canvas.getContext('2d');

  // 1) 기록마다 넣을 글줄을 정하고, 줄바꿈해서 상자 높이를 잰다
  const cards = items.map(it => {
    const isOpen = opened.has(it.file);
    const period = it.end && it.end !== it.start ? ` ~ ${it.end}` : '';
    const parts = [
      { text: it.title, px: 17, bold: true, color: INK, lh: 25 },
      { text: (it.start || '날짜 없음') + period, px: 14, color: SUB, lh: 22 },
    ];
    const extra = (name, values) => {
      if (!Array.isArray(values) || !values.length) return;
      parts.push({ text: `${name}  ${values.join(' · ')}`, px: 14, color: INK, lh: 22, gap: parts.length === 2 ? 8 : 0 });
    };
    extra('활동 유형', it.types);
    extra('핵심 역량', it.skills);
    if (isOpen) {
      if (it.apply_start || it.apply_end) extra('신청 기간', [applyText(it)]);
      extra('분야', it.keywords);
      extra('파일', filesOf(it));
      if (it.memo) extra('메모', [it.memo]);
      if (it.program) parts.push({ text: it.program, px: 13, color: SUB, lh: 20, gap: 8 });
    }
    let h = 28;   // 상자 위아래 여백
    for (const p of parts) {
      ctx.font = font(p.px, p.bold);
      p.lines = wrapLines(ctx, p.text, TW);
      h += (p.gap || 0) + p.lines.length * p.lh;
    }
    return { parts, h, isOpen };
  });

  // 2) 전체 높이에 맞춰 캔버스를 만든다. 보통은 2배로 선명하게, 아주 길면 1배
  const H = HEAD + cards.reduce((sum, c) => sum + c.h + GAP, 0) + 30 + PAD;
  const scale = H * 2 > 30000 ? 1 : 2;
  canvas.width = W * scale;
  canvas.height = H * scale;
  ctx.scale(scale, scale);
  ctx.textBaseline = 'top';
  ctx.fillStyle = '#ffffff';
  ctx.fillRect(0, 0, W, H);

  // 3) 머리글
  ctx.fillStyle = INK;
  ctx.font = font(22, true);
  ctx.fillText('활동 타임라인', PAD, PAD);
  ctx.fillStyle = SUB;
  ctx.font = font(13);
  ctx.fillText(`${todayText()} 기준 · ${items.length}건${filtered ? ' (검색 조건에 맞는 기록만)' : ''}`, PAD, PAD + 36);

  // 4) 세로선: 첫 동그라미에서 마지막 상자 아래의 끝점까지
  const yEnd = H - PAD - 5;
  ctx.strokeStyle = '#d1d3e2';
  ctx.lineWidth = 2;
  ctx.beginPath();
  ctx.moveTo(LX, HEAD + 26);
  ctx.lineTo(LX, yEnd);
  ctx.stroke();
  ctx.fillStyle = '#b7b9cc';
  disc(ctx, LX, yEnd, 5);
  ctx.fill();

  // 5) 기록마다 동그라미와 상자, 그 안의 글
  let y = HEAD;
  for (const c of cards) {
    roundBox(ctx, BX + 0.5, y + 0.5, BW - 1, c.h - 1, 6);
    ctx.fillStyle = '#ffffff';
    ctx.fill();
    ctx.strokeStyle = c.isOpen ? ACCENT : '#e3e6f0';
    ctx.lineWidth = 1;
    ctx.stroke();

    const r = c.isOpen ? 10 : 7;   // 펼쳐 둔 기록은 동그라미를 크게, 바깥에 테를 두른다
    ctx.fillStyle = '#ffffff';
    disc(ctx, LX, y + 26, r + 3);
    ctx.fill();
    if (c.isOpen) {
      ctx.strokeStyle = ACCENT;
      ctx.lineWidth = 2;
      ctx.stroke();
    }
    ctx.fillStyle = ACCENT;
    disc(ctx, LX, y + 26, r);
    ctx.fill();

    let ty = y + 14;
    for (const p of c.parts) {
      ty += p.gap || 0;
      ctx.font = font(p.px, p.bold);
      ctx.fillStyle = p.color;
      for (const line of p.lines) {
        ctx.fillText(line, BX + 16, ty + (p.lh - p.px) / 2);
        ty += p.lh;
      }
    }
    y += c.h + GAP;
  }

  // 6) PNG 로 내려받기
  canvas.toBlob(blob => {
    if (!blob) { alert('이미지를 만들지 못했습니다. 기록이 너무 많으면 상세검색으로 줄여서 다시 해 보세요.'); return; }
    const link = document.createElement('a');
    link.href = URL.createObjectURL(blob);
    link.download = `활동-타임라인-${todayText()}.png`;
    document.body.appendChild(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(link.href), 1000);
  }, 'image/png');
}

// ── AI 분류기: 프롬프트와 연관성 높은 기록을 서버의 판단 루프(extract_keywords.judge)로 찾는다 ──
let aiBusy = false;
let aiFirst = true;   // 서버를 켠 뒤 처음 물어볼 때는 AI 모델을 불러오느라 오래 걸린다

$('ai-form').addEventListener('submit', e => { e.preventDefault(); runAi(); });
$('ai-q').addEventListener('keydown', e => {   // Ctrl + Enter 로도 분류한다
  if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); runAi(); }
});
for (const chip of document.querySelectorAll('.example')) {
  chip.addEventListener('click', () => { $('ai-q').value = chip.textContent; runAi(); });
}

async function runAi() {
  if (aiBusy) return;
  const question = $('ai-q').value.trim();
  if (!question) { $('ai-state').textContent = '프롬프트를 적어 주세요.'; $('ai-q').focus(); return; }
  aiBusy = true;
  $('ai-run').disabled = true;
  $('ai-state').textContent = aiFirst
    ? '분류하는 중... (처음 한 번은 AI 모델을 불러오느라 1분쯤 걸릴 수 있어요)' : '분류하는 중...';
  try {
    const res = await fetch('/api/ask', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ question }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.error || `서버 오류 (${res.status})`);
    aiFirst = false;
    renderAi(data);
    $('ai-state').textContent = data.enough ? '연관성 높은 활동을 찾았습니다.' : '관련 활동이 부족합니다.';
  } catch (err) {
    $('ai-state').textContent = '분류하지 못했습니다: ' + err.message;
  } finally {
    aiBusy = false;
    $('ai-run').disabled = false;
  }
}

// 판단 과정을 한 줄씩 차례로 띄우고, 그 아래에 연관성 높은 순으로 활동을 보여 준다
function renderAi(data) {
  const steps = $('ai-steps'), out = $('ai-results'), head = $('ai-head');
  steps.replaceChildren();
  data.steps.forEach((step, i) => {
    const li = add(steps, 'li');
    if (step.stage === '판단') li.className = data.enough ? 'final' : 'final short';
    li.style.animationDelay = `${calm.matches ? 0 : i * 0.35}s`;
    add(li, 'b', step.stage);
    add(li, 'span', step.text);
  });
  steps.hidden = false;

  out.replaceChildren();
  head.textContent = `연관성 높은 순 (상위 ${data.results.length}건${data.enough ? '' : ' · 참고용'})`;
  head.hidden = out.hidden = !data.results.length;
  for (const r of data.results) {
    const li = add(out, 'li');
    if (r.below) li.className = 'below';
    const score = add(li, 'div');
    score.className = 'ai-score';
    add(score, 'b', `${r.score}%`);
    const bar = add(score, 'span');
    bar.className = 'meter-bar';
    add(bar, 'i').style.width = `${Math.max(0, Math.min(100, r.score))}%`;

    const main = add(li, 'div');
    main.className = 'ai-main';
    add(main, 'span', r.title).className = 'name';
    const period = r.end && r.end !== r.start ? ` ~ ${r.end}` : '';
    add(main, 'span', (r.start || '날짜 없음') + period + (r.below ? ` · 기준(${data.relevant}%) 미만` : '')).className = 'when';
    if (r.skills.length) {
      const tags = add(main, 'p');
      tags.className = 'tags';
      add(tags, 'b', '핵심 역량');
      for (const name of r.skills) add(tags, 'span', name);
    }
    const why = (r.meaning === null ? [] : [`의미 ${r.meaning}%`]).concat([`키워드 ${r.keyword}%`], r.why);
    add(main, 'span', '근거: ' + why.join(' · ')).className = 'why';

    const go = add(li, 'button', '타임라인에서 보기');
    go.type = 'button';
    go.className = 'plain';
    const it = records.find(x => x.file === r.file);
    if (it) go.addEventListener('click', () => showRecord(it)); else go.disabled = true;
  }
}

// 위쪽 줄 오른쪽에 오늘 날짜를 적는다
function showToday() {
  const d = new Date();
  $('today').textContent = `${d.getFullYear()}년 ${d.getMonth() + 1}월 ${d.getDate()}일 ${'일월화수목금토'[d.getDay()]}요일`;
}

showToday();
renderPending();
route();
refresh();
</script>
</body>
</html>
""".replace("__MAX_MB__", str(MAX_MB)).replace("__MEMO_MAX__", str(MEMO_MAX)).replace(
    "__ASK_MAX__", str(ASK_MAX)).replace("__RELEVANT__", str(getattr(ek, "RELEVANT", 50))).replace(
    # 스크립트 안에 그대로 넣으므로 '<' 는 풀어 써서 분류 이름이 태그로 읽히지 않게 한다
    "__OPTIONS__", json.dumps(FILTER_OPTIONS, ensure_ascii=False).replace("<", "\\u003c"))


if __name__ == "__main__":
    for stale in UPLOADS.glob(".tmp-*"):  # 지난번에 분석 도중 꺼져서 남은 임시 파일 정리
        discard(stale)
    try:
        backfill_apply()  # 예전에 등록한 기록에 신청 기간 채우기
    except Exception as e:
        print(f"예전 기록의 신청 기간을 채우지 못했습니다 (건너뜀): {e}")
    app.run(host="127.0.0.1", port=5000)
