# ///////////////////////////////////////////////////////////////
#
# 화면들이 함께 쓰는 상태: 프로필, 시간표, 메모, 저장한 공고, 추천 결과.
# 값이 바뀌면 시그널로 알리고, 홈 화면 등은 그 시그널로 다시 그린다.
#
# ///////////////////////////////////////////////////////////////

import threading
from datetime import date

from PySide6.QtCore import QElapsedTimer, QObject, QTimer, Qt, Signal

from . import departments, recommender
from .notice_source import notice_id, parse_date, split_by_deadline, days_left
from .user_data import load_json, save_json

CAMPUSES = ["춘천", "삼척", "도계", "강릉", "원주"]
GRADES = ["1학년", "2학년", "3학년", "4학년", "5학년 이상"]
DAYS = ["월", "화", "수", "목", "금", "토", "일"]

MAX_AGE = 120

DEFAULT_PROFILE = {
    "name": "",
    "age": None,        # 숫자. 입력하지 않았으면 None
    "birthday": "",     # "YYYY-MM-DD". 입력하지 않았으면 ""
    "campus": CAMPUSES[0],
    "college": "",      # 단과대학. 학과를 목록에서 골랐을 때만 채워진다
    "department": "",   # 학과(학부). 목록에서 고른 이름이거나 직접 적은 글
    "major": "",        # 전공. 전공이 나뉘는 학부에서 골랐을 때만 채워진다
    "grade": GRADES[0],
    "interests": [],
    "memo": "",
}
URGENT_DAYS = 7  # 마감 임박 기준 (D-7 이내)


def age_from_birthday(birthday, today=None):
    """생일(date)로 계산한 만 나이"""
    today = today or date.today()
    return today.year - birthday.year - ((today.month, today.day) < (birthday.month, birthday.day))


class _Relay(QObject):
    """백그라운드 스레드의 결과를 화면 스레드로 넘기는 통로"""
    succeeded = Signal(object)
    failed = Signal(str)
    progress = Signal(str)


class AppState(QObject):
    profile_changed = Signal()
    timetable_changed = Signal()
    memos_changed = Signal()
    bookmarks_changed = Signal()
    seen_changed = Signal()
    notices_loading = Signal()
    notices_changed = Signal()      # 추천 결과가 새로 들어옴
    notices_failed = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        profile = dict(DEFAULT_PROFILE)
        stored = load_json("profile", {})
        profile.update({k: stored[k] for k in DEFAULT_PROFILE if k in stored})
        # 손으로 고친 파일 등 형식이 다른 값은 "입력 안 함"으로 되돌린다
        profile["name"] = str(profile["name"] or "").strip()
        age = profile["age"]
        profile["age"] = age if type(age) is int and 1 <= age <= MAX_AGE else None
        profile["birthday"] = profile["birthday"] if parse_date(profile["birthday"]) else ""
        # 학과를 글로 적어 두던 예전 프로필도 목록에 있는 학과면 단과대학을 찾아 채운다
        profile["college"], profile["department"], profile["major"], _ = departments.resolve(
            profile["campus"], profile["college"], profile["department"], profile["major"])
        self.profile = profile
        self.timetable = [c for c in load_json("timetable", []) if isinstance(c, dict)]
        # 날짜별 메모 {"YYYY-MM-DD": "글"}
        self.memos = {day: text for day, text in load_json("memos", {}).items()
                      if parse_date(day) and isinstance(text, str) and text.strip()}
        self.bookmarks = [b for b in load_json("bookmarks", []) if isinstance(b, dict)]
        self.seen = set(map(str, load_json("seen", [])))
        self.notices = None          # 아직 불러오지 않음. 추천 공고(적합도 순) + 제외한 공고
        self.recommendation = None   # recommender 가 돌려준 결과 전체 (summary, mode, log ...)
        self.notices_error = None
        self._relays = set()
        self._notice_request = 0

    # PROFILE
    # ///////////////////////////////////////////////////////////////
    def has_profile(self):
        """학과나 관심 분야 중 하나라도 입력했으면 프로필이 있는 것으로 본다."""
        return bool(self.profile.get("department") or self.profile.get("interests"))

    def set_profile(self, profile):
        """저장하고 알린다. 저장 실패 시 오류 문구를 돌려준다."""
        self.profile = dict(profile)
        self.profile_changed.emit()
        return self._save("profile", self.profile)

    # TIMETABLE
    # ///////////////////////////////////////////////////////////////
    def add_class(self, entry):
        self.timetable.append(entry)
        self.timetable.sort(key=lambda c: (c.get("day", 0), c.get("start", "")))
        self.timetable_changed.emit()
        return self._save("timetable", self.timetable)

    def remove_class(self, entry):
        self.timetable = [c for c in self.timetable if c is not entry]
        self.timetable_changed.emit()
        return self._save("timetable", self.timetable)

    def classes_on(self, weekday):
        return sorted((c for c in self.timetable if c.get("day") == weekday),
                      key=lambda c: c.get("start", ""))

    # MEMOS (날짜마다 메모 하나)
    # ///////////////////////////////////////////////////////////////
    def memo_on(self, day):
        """day: "YYYY-MM-DD". 그날 메모가 없으면 빈 글."""
        return self.memos.get(day, "")

    def set_memo(self, day, text):
        """그날 메모를 저장한다. 빈 글이면 그날 메모를 지운다. 저장 실패 시 오류 문구."""
        if text.strip():
            if self.memos.get(day) == text:
                return None
            self.memos[day] = text
        elif day in self.memos:
            del self.memos[day]
        else:
            return None
        self.memos_changed.emit()
        return self._save("memos", self.memos)

    def upcoming_memos(self):
        """오늘과 그 뒤 날짜의 메모를 가까운 날부터. [(날짜, 글)]"""
        today = date.today().isoformat()
        return sorted((day, text) for day, text in self.memos.items() if day >= today)

    # BOOKMARKS
    # ///////////////////////////////////////////////////////////////
    def is_bookmarked(self, item):
        nid = notice_id(item)
        return any(notice_id(b) == nid for b in self.bookmarks)

    def set_bookmarked(self, item, on):
        nid = notice_id(item)
        self.bookmarks = [b for b in self.bookmarks if notice_id(b) != nid]
        if on:
            self.bookmarks.insert(0, dict(item))  # 공고 내용을 통째로 저장해 목록에서 빠져도 남게
        self.bookmarks_changed.emit()
        return self._save("bookmarks", self.bookmarks)

    # SEEN ("새 공고")
    # ///////////////////////////////////////////////////////////////
    def mark_seen(self, items):
        new_ids = {notice_id(i) for i in items} - self.seen
        if not new_ids:
            return
        self.seen |= new_ids
        self.seen_changed.emit()
        self._save("seen", sorted(self.seen))

    # NOTICE SUMMARY (홈 화면용)
    # ///////////////////////////////////////////////////////////////
    def active_notices(self):
        """추천된 공고 가운데 접수 중인 것. 마감이 가까운 순."""
        return split_by_deadline([i for i in self.notices or [] if not i.get("skip_why")])[0]

    def urgent_notices(self):
        return [i for i in self.active_notices()
                if days_left(i) is not None and days_left(i) <= URGENT_DAYS]

    def unseen_notices(self):
        return [i for i in self.active_notices() if notice_id(i) not in self.seen]

    # LOADING
    # ///////////////////////////////////////////////////////////////
    def refresh_notices(self, min_ms=0, on_done=None, use_model=False, on_progress=None):
        """프로필 맞춤 추천을 새로 만든다. 겹쳐 부르면 마지막 요청 결과만 반영한다.
        use_model: 로컬 모델이 판단한다(몇 초~수십 초). 아니면 간이 추천이라 바로 끝난다.
        on_progress(line): 진행 과정 한 줄씩"""
        self._notice_request += 1
        request = self._notice_request
        self.notices_loading.emit()

        def done(result):
            if request != self._notice_request:
                return
            self.recommendation = result
            self.notices = result["items"]
            self.notices_error = None
            self.notices_changed.emit()
            if on_done:
                on_done(None)

        def fail(message):
            if request != self._notice_request:
                return
            self.notices_error = message
            self.notices_failed.emit(message)
            if on_done:
                on_done(message)

        def progress(line):
            if request == self._notice_request:
                on_progress(line)

        fn = recommender.get_recommendations if use_model else recommender.quick_recommendations
        self.run_async(fn, (dict(self.profile),), done, fail, min_ms,
                       on_progress=progress if on_progress else None)

    def run_async(self, fn, args, on_done, on_fail, min_ms=0, on_progress=None):
        """fn(*args) 를 백그라운드에서 실행. 결과는 화면 스레드에서 on_done/on_fail 로 받는다.
        min_ms: 로딩 표시를 최소 이 시간만큼 보여 준다.
        on_progress: 주면 fn(*args, progress=...) 로 부르고, fn 이 progress("한 줄") 로 알린 진행 상황을 받는다.
        데몬 스레드라서 작업 도중 앱을 닫아도 종료를 막지 않는다."""
        elapsed = QElapsedTimer()
        elapsed.start()
        relay = _Relay(self)
        self._relays.add(relay)

        def finish(callback, value):
            self._relays.discard(relay)
            relay.deleteLater()
            QTimer.singleShot(max(0, min_ms - elapsed.elapsed()), lambda: callback(value))

        relay.succeeded.connect(lambda value: finish(on_done, value), Qt.QueuedConnection)
        relay.failed.connect(lambda message: finish(on_fail, message), Qt.QueuedConnection)
        if on_progress:
            relay.progress.connect(on_progress, Qt.QueuedConnection)

        def work():
            try:
                kwargs = {"progress": relay.progress.emit} if on_progress else {}
                result = fn(*args, **kwargs)
            except Exception as e:  # 어떤 실패든 화면에 알리고 로딩을 끝낸다
                self._emit(relay.failed, str(e) or e.__class__.__name__)
            else:
                self._emit(relay.succeeded, result)

        threading.Thread(target=work, daemon=True).start()

    @staticmethod
    def _emit(signal, value):
        try:
            signal.emit(value)
        except RuntimeError:
            pass  # 앱이 이미 닫혀 받을 화면이 없음

    def _save(self, name, data):
        try:
            save_json(name, data)
        except OSError as e:
            return f"저장하지 못했어요: {e}"
        return None
