# ///////////////////////////////////////////////////////////////
#
# 캠퍼스별 단과대학 · 학과 · 전공 목록 (프로젝트 폴더의 departments.json)
# '내 프로필'의 드롭다운이 이 목록을 쓴다. 학과가 바뀌면 departments.json 만 고치면 된다.
#
#   load()      {캠퍼스: {단과대학: {학과: [전공, ...]}}}  (적힌 순서 그대로)
#   resolve()   프로필에 저장된 소속을 목록과 맞춘다
#
# ///////////////////////////////////////////////////////////////

import json
import os

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEPARTMENTS_PATH = os.path.join(BASE_DIR, "departments.json")

_table = None


def load():
    """목록을 읽는다(처음 한 번만). 파일이 없거나 깨졌으면 빈 목록 → 학과를 직접 입력하게 된다."""
    global _table
    if _table is None:
        try:
            with open(DEPARTMENTS_PATH, encoding="utf-8") as f:
                _table = _clean(json.load(f))
        except (OSError, ValueError):
            _table = {}
    return _table


def _clean(data):
    """형식이 맞는 것만 남긴다. '_'로 시작하는 키는 설명이라 건너뛴다."""
    table = {}
    if not isinstance(data, dict):
        return table
    for campus, colleges in data.items():
        if campus.startswith("_") or not isinstance(colleges, dict):
            continue
        for college, depts in colleges.items():
            if not isinstance(depts, dict):
                continue
            for dept, majors in depts.items():
                majors = [m for m in majors if isinstance(m, str)] if isinstance(majors, list) else []
                table.setdefault(campus, {}).setdefault(college, {})[dept] = majors
    return table


def resolve(campus, college, department, major):
    """프로필에 저장된 소속을 목록과 맞춘다 → (college, department, major, listed)

    listed 가 False 면 목록에서 고른 학과가 아니다(목록이 없는 캠퍼스이거나 목록에 없는 학과).
    그때는 학과를 직접 입력한 글로 다루고 단과대학·전공은 비운다.
    """
    college, department, major = (str(v or "").strip() for v in (college, department, major))
    colleges = load().get(campus) or {}
    if not colleges:
        return "", department, "", False
    if not department:
        return (college if college in colleges else ""), "", "", True
    if department not in colleges.get(college, {}):
        # 단과대학이 없거나 맞지 않으면(예전에 글로 적어 둔 프로필) 학과 이름으로 단과대학을 찾는다
        college = next((name for name, depts in colleges.items() if department in depts), "")
    if not college:
        return "", department, "", False
    majors = colleges[college][department]
    return college, department, (major if major in majors else ""), True
