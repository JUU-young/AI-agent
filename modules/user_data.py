# ///////////////////////////////////////////////////////////////
#
# 로컬에 저장하는 사용자 데이터 (프로젝트 폴더의 user_*.json)
#   user_profile.json    내 프로필
#   user_timetable.json  시간표
#   user_memos.json      날짜별 메모
#   user_bookmarks.json  저장한 공고
#   user_seen.json       확인한 공고 id ("새 공고" 계산용)
#
# ///////////////////////////////////////////////////////////////

import json
import os

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def data_path(name):
    return os.path.join(BASE_DIR, f"user_{name}.json")


def load_json(name, default):
    """저장된 값을 읽는다. 없거나 깨졌거나 형식이 다르면 default."""
    try:
        with open(data_path(name), encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return default
    return data if isinstance(data, type(default)) else default


def save_json(name, data):
    """쓰는 도중 꺼져도 기존 파일이 깨지지 않게 임시 파일을 거쳐 저장한다."""
    path = data_path(name)
    tmp_path = path + ".tmp"
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp_path, path)
