# ///////////////////////////////////////////////////////////////
#
# 맞춤 공고 추천: "내 프로필" / "추천 결과" 페이지
# 추천은 recommender.py(로컬 모델 판단), 웹 검색 답변은 web_answer.py, 공고 데이터는 notice_source.py 가 맡는다.
#
# ///////////////////////////////////////////////////////////////

import calendar
from datetime import date

from PySide6.QtCore import Qt
from PySide6.QtGui import QCursor, QIntValidator
from PySide6.QtWidgets import (
    QComboBox, QFrame, QGridLayout, QHBoxLayout, QLineEdit, QPlainTextEdit,
    QPushButton, QScrollArea, QVBoxLayout, QWidget,
)

from . import departments, notice_source, web_answer
from .app_state import CAMPUSES, GRADES, MAX_AGE, age_from_birthday
from .mascot import MascotView
from .notice_source import parse_date, split_by_deadline, split_recommended
from .notice_widgets import (
    button, clear_layout, label, notice_card, open_button, set_level, source_text, sync_stars,
)

INTEREST_TAGS = [
    "공모전", "대외활동", "봉사", "창업",
    "IT·SW", "디자인", "마케팅", "환경",
    "지역사회", "해외연수", "장학금", "취업·인턴",
]
TAG_COLUMNS = 4
CUSTOM_DEPARTMENT = "__custom__"  # 단과대학 목록의 "직접 입력" (목록에 없는 학과를 글로 적는다)
MIN_LOADING_MS = 1200  # [추천 받기] 때 "만드는 중" 표시를 최소 이 시간만큼 보여 준다
NO_RECOMMENDATION_YET = "아직 추천을 받지 않았어요.\n'내 프로필'에서 [추천 받기]를 눌러 주세요."
URL_SHOWN_CHARS = 80
# 프로필에서 추천에 쓰는 값. 이 가운데 하나라도 바뀌어 저장되면 추천을 다시 만든다 (이름·나이·생일은 추천에 안 쓴다)
RECOMMEND_KEYS = ("campus", "college", "department", "major", "grade", "interests", "memo")


def make_menu_button(ui, name, text, icon_file):
    """기존 왼쪽 메뉴 버튼(btn_new)과 같은 모양의 버튼"""
    ref = ui.btn_new
    btn = QPushButton(ui.topMenu)
    btn.setObjectName(name)
    btn.setSizePolicy(ref.sizePolicy())
    btn.setMinimumSize(ref.minimumSize())
    btn.setFont(ref.font())
    btn.setCursor(QCursor(Qt.PointingHandCursor))
    btn.setLayoutDirection(Qt.LeftToRight)
    btn.setStyleSheet(f"background-image: url(:/icons/images/icons/{icon_file});")
    btn.setText(text)
    btn.setToolTip(text)
    return btn


def page_scroll(name):
    """세로 스크롤되는 페이지 본문. (scroll, body_layout)"""
    scroll = QScrollArea()
    scroll.setObjectName(name)
    scroll.setProperty("pageScroll", True)
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QFrame.NoFrame)
    body = QWidget()
    body.setObjectName("pageBody")
    layout = QVBoxLayout(body)
    layout.setContentsMargins(0, 0, 8, 0)
    layout.setSpacing(10)
    scroll.setWidget(body)
    return scroll, layout


class ListCombo(QComboBox):
    """긴 이름이 잘리지 않게, 펼친 목록을 가장 긴 항목에 맞춰 넓히는 드롭다운"""

    def showPopup(self):
        view = self.view()
        view.setMinimumWidth(view.sizeHintForColumn(0) + view.verticalScrollBar().sizeHint().width() + 24)
        super().showPopup()

    def refill(self, first_text, names):
        """목록을 통째로 바꾼다. 맨 위는 '아직 고르지 않음' 항목이고 값은 빈 글이다."""
        self.blockSignals(True)   # 바꾸는 동안에는 '골랐다'는 신호가 나가지 않게
        self.clear()
        self.addItem(first_text, "")
        for name in names:
            self.addItem(name, name)
        self.blockSignals(False)
        self.setToolTip("")


class RecommendFeature:
    def __init__(self, ui, state, navigate):
        """navigate(name): 'profile' / 'results' 등으로 페이지를 바꾸는 함수"""
        self.ui = ui
        self.state = state
        self.navigate = navigate
        self._loading = False     # 로컬 모델이 추천을 만드는 중
        self._remake_after_loading = False  # 그 사이 프로필이 바뀌어 저장됨 (끝나면 추천을 다시 만든다)
        self._shown_items = []   # 결과 페이지에 지금 보이는 공고 ("새 공고" 확인 처리용)
        self._search_query = None
        self._search_request = 0  # 늦게 도착한 예전 검색 결과를 버리기 위한 번호
        self._last_page = None    # 직전에 보던 페이지 (프로필 화면을 떠날 때 저장하려고)

        self.btn_profile = make_menu_button(ui, "btn_profile", "내 프로필", "cil-user.png")
        self.btn_results = make_menu_button(ui, "btn_results", "추천 결과", "cil-star.png")

        self.profile_page = self._build_profile_page()
        self.results_page = self._build_results_page()

        self.set_profile_form(state.profile)
        self._set_header()
        self._fill_cards([], [], NO_RECOMMENDATION_YET)

        state.notices_changed.connect(self._on_notices_changed)
        state.bookmarks_changed.connect(lambda: sync_stars(self.results_page, state))
        ui.stackedWidget.currentChanged.connect(self._on_page_changed)

    # PROFILE PAGE
    # ///////////////////////////////////////////////////////////////
    def _build_profile_page(self):
        page = QWidget()
        page.setObjectName("recProfilePage")
        outer = QVBoxLayout(page)
        outer.setContentsMargins(20, 20, 20, 20)
        outer.setSpacing(14)

        outer.addWidget(label("내 프로필", "recPageTitle"))
        outer.addWidget(label("입력한 정보로 공모전·대외활동 공고를 추천해 드려요. 다음 실행 때도 그대로 남아 있어요.",
                              "recPageSubtitle", wrap=True))

        section = QFrame()
        section.setObjectName("recSection")
        form = QGridLayout(section)
        form.setContentsMargins(18, 16, 18, 16)
        form.setHorizontalSpacing(14)
        form.setVerticalSpacing(10)

        # 이름 / 생일 / 나이
        self.name_input = QLineEdit()
        self.name_input.setPlaceholderText("예: 홍길동")
        self.name_input.setMaxLength(20)
        this_year = date.today().year
        self.birth_year = QComboBox()
        self.birth_year.addItem("연도", None)
        for year in range(this_year, this_year - MAX_AGE - 1, -1):
            self.birth_year.addItem(f"{year}년", year)
        self.birth_year.setMaxVisibleItems(12)
        self.birth_month = QComboBox()
        self.birth_month.addItem("월", None)
        for month in range(1, 13):
            self.birth_month.addItem(f"{month}월", month)
        self.birth_month.setMaxVisibleItems(13)
        self.birth_day = QComboBox()
        self.birth_day.setMaxVisibleItems(12)
        self._fill_birth_days()
        for w in (self.birth_year, self.birth_month, self.birth_day):
            w.activated.connect(self._on_birthday_picked)  # 사용자가 직접 골랐을 때만
        birthday_box = QWidget()
        birthday_row = QHBoxLayout(birthday_box)
        birthday_row.setContentsMargins(0, 0, 0, 0)
        birthday_row.setSpacing(8)
        birthday_row.addWidget(self.birth_year, 3)
        birthday_row.addWidget(self.birth_month, 2)
        birthday_row.addWidget(self.birth_day, 2)
        self.age_input = QLineEdit()
        self.age_input.setPlaceholderText("예: 21")
        self.age_input.setValidator(QIntValidator(1, MAX_AGE, self.age_input))
        self.age_input.setToolTip("생일을 고르면 만 나이로 채워져요. 직접 고쳐도 돼요.")

        # 캠퍼스 / 단과대학 · 학과 · 전공 / 학년
        self.campus_input = QComboBox()
        self.campus_input.addItems(CAMPUSES)
        self.college_input = ListCombo()
        self.department_combo = ListCombo()
        self.major_input = ListCombo()
        for w in (self.college_input, self.department_combo, self.major_input):
            w.setMaxVisibleItems(12)
            w.currentTextChanged.connect(w.setToolTip)  # 창이 좁아 이름이 잘려도 마우스를 올리면 다 보인다
        self.department_input = QLineEdit()   # 목록이 없는 캠퍼스이거나 "직접 입력"을 골랐을 때만 보인다
        self.department_input.setPlaceholderText("예: 컴퓨터공학과")
        self.department_input.setMaxLength(40)
        # 값이 실제로 바뀔 때만 아래 목록을 바꾼다 (같은 항목을 다시 골라도 아래 칸은 그대로)
        self.campus_input.currentIndexChanged.connect(lambda _index: self._fill_colleges())
        self.college_input.currentIndexChanged.connect(lambda _index: self._fill_departments())
        self.department_combo.currentIndexChanged.connect(lambda _index: self._fill_majors())
        # 고른 학과의 곰두리 (버튼 아래 오른쪽). 저장하기 전에도 고르는 대로 바뀐다
        self.mascot = MascotView(150, Qt.AlignRight | Qt.AlignTop)
        self.mascot.setMinimumHeight(150)   # 창이 낮으면 이 크기로 두고 스크롤한다
        self.mascot.setMaximumHeight(260)   # 창이 높으면 남는 자리만큼 커진다
        self.major_input.currentIndexChanged.connect(lambda _index: self._show_mascot())
        self.department_input.textChanged.connect(lambda _text: self._show_mascot())
        department_box = QWidget()
        department_row = QHBoxLayout(department_box)
        department_row.setContentsMargins(0, 0, 0, 0)
        department_row.setSpacing(8)
        for w in (self.college_input, self.department_combo, self.major_input, self.department_input):
            department_row.addWidget(w, 1)
        self.department_label = label("학과", "recFieldLabel")
        self.grade_input = QComboBox()
        self.grade_input.addItems(GRADES)
        for w in (self.name_input, self.birth_year, self.birth_month, self.birth_day, self.age_input,
                  self.campus_input, self.college_input, self.department_combo, self.major_input,
                  self.department_input, self.grade_input):
            w.setMinimumHeight(32)

        form.addWidget(label("이름", "recFieldLabel"), 0, 0)
        form.addWidget(label("생일", "recFieldLabel"), 0, 1)
        form.addWidget(label("나이", "recFieldLabel"), 0, 2)
        form.addWidget(self.name_input, 1, 0)
        form.addWidget(birthday_box, 1, 1)
        form.addWidget(self.age_input, 1, 2)

        form.addWidget(label("캠퍼스", "recFieldLabel"), 2, 0)
        form.addWidget(self.department_label, 2, 1)
        form.addWidget(label("학년", "recFieldLabel"), 2, 2)
        form.addWidget(self.campus_input, 3, 0)
        form.addWidget(department_box, 3, 1)
        form.addWidget(self.grade_input, 3, 2)
        form.setColumnStretch(0, 1)
        form.setColumnStretch(1, 2)
        form.setColumnStretch(2, 1)

        form.addWidget(label("관심 분야 (여러 개 선택 가능)", "recFieldLabel"), 4, 0, 1, 3)
        tag_box = QWidget()
        tag_grid = QGridLayout(tag_box)
        tag_grid.setContentsMargins(0, 0, 0, 0)
        tag_grid.setSpacing(8)
        self.tag_buttons = {}
        for i, tag in enumerate(INTEREST_TAGS):
            btn = button(tag, "recTag", min_height=32)
            btn.setCheckable(True)
            tag_grid.addWidget(btn, i // TAG_COLUMNS, i % TAG_COLUMNS)
            self.tag_buttons[tag] = btn
        form.addWidget(tag_box, 5, 0, 1, 3)

        form.addWidget(label("메모 (자유 입력)", "recFieldLabel"), 6, 0, 1, 3)
        self.memo_input = QPlainTextEdit()
        self.memo_input.setObjectName("recMemo")
        self.memo_input.setPlaceholderText("예: 방학에 참여할 수 있는 활동이면 좋겠어요. 팀 활동 선호.")
        self.memo_input.setMinimumHeight(90)
        self.memo_input.setMaximumHeight(140)
        form.addWidget(self.memo_input, 7, 0, 1, 3)

        # 창이 작아도 모든 항목에 닿을 수 있게 스크롤 영역에 넣는다
        scroll, body = page_scroll("recProfileScroll")
        body.setSpacing(14)
        body.addWidget(section)

        actions = QHBoxLayout()
        self.status_label = label("", "recStatus", wrap=True)
        actions.addWidget(self.status_label, 1)
        actions.addWidget(button("저장", "recLinkButton", self.save_now, 38))
        self.recommend_button = button("추천 받기", "recPrimaryButton", self.request_recommendations, 38)
        self.recommend_button.setMinimumWidth(140)
        actions.addWidget(self.recommend_button)
        body.addLayout(actions)
        body.addWidget(self.mascot, 100)   # 남는 높이는 곰두리가 먼저 쓰고, 그래도 남으면 아래를 비운다
        body.addStretch(1)
        outer.addWidget(scroll, 1)
        return page

    # 생일: 연도 / 월 / 일 을 각각 고른다. 셋 다 골라야 생일로 저장된다.
    def _fill_birth_days(self):
        """고른 연도·월에 맞게 '일' 목록을 28~31일로 맞춘다."""
        year = self.birth_year.currentData() or 2000  # 연도를 안 골랐으면 2월 29일까지 고를 수 있게
        month = self.birth_month.currentData()
        days = calendar.monthrange(year, month)[1] if month else 31
        picked = self.birth_day.currentData()
        self.birth_day.clear()
        self.birth_day.addItem("일", None)
        for day in range(1, days + 1):
            self.birth_day.addItem(f"{day}일", day)
        self.birth_day.setCurrentIndex(min(picked, days) if picked else 0)

    def _birthday_from_form(self):
        """(date 또는 None, 일부만 골랐는지)"""
        parts = [self.birth_year.currentData(), self.birth_month.currentData(), self.birth_day.currentData()]
        if all(parts):
            return date(*parts), False
        return None, any(parts)

    def _on_birthday_picked(self, _index):
        self._fill_birth_days()
        birthday, _ = self._birthday_from_form()
        if birthday:
            age = age_from_birthday(birthday)
            if 1 <= age <= MAX_AGE:
                self.age_input.setText(str(age))

    def _set_birthday_form(self, text):
        birthday = parse_date(text)
        year_index = self.birth_year.findData(birthday.year) if birthday else 0
        if year_index < 0:  # 목록에 없는 연도(너무 옛날)면 고르지 않은 것으로
            birthday, year_index = None, 0
        self.birth_year.setCurrentIndex(year_index)
        self.birth_month.setCurrentIndex(birthday.month if birthday else 0)
        self.birth_day.setCurrentIndex(0)
        self._fill_birth_days()
        self.birth_day.setCurrentIndex(birthday.day if birthday else 0)

    # 학과: 단과대학 → 학과 → (전공이 있는 학부만) 전공 순서로 고른다.
    # 목록은 departments.json. 목록이 없는 캠퍼스이거나 "직접 입력"을 고르면 학과를 글로 적는다.
    def _colleges(self):
        return departments.load().get(self.campus_input.currentText()) or {}

    def _types_department(self):
        return not self._colleges() or self.college_input.currentData() == CUSTOM_DEPARTMENT

    def _fill_colleges(self):
        """고른 캠퍼스의 단과대학 목록으로 바꾼다."""
        self.college_input.refill("단과대학", self._colleges())
        self.college_input.addItem("직접 입력", CUSTOM_DEPARTMENT)
        self._fill_departments()

    def _fill_departments(self):
        """고른 단과대학의 학과 목록으로 바꾼다."""
        self.department_combo.refill("학과", self._colleges().get(self.college_input.currentData(), {}))
        typed = self._types_department()
        self.department_label.setText("단과대학 · 학과" if self._colleges() else "학과")
        self.college_input.setVisible(bool(self._colleges()))
        self.department_combo.setVisible(not typed)
        self.department_input.setVisible(typed)
        self._fill_majors()

    def _fill_majors(self):
        """고른 학과에 전공이 있으면 전공 목록을 보여 준다. 아직 전공이 없으면 '전공 미정'으로 둔다."""
        college = self._colleges().get(self.college_input.currentData(), {})
        majors = college.get(self.department_combo.currentData(), [])
        self.major_input.refill("전공 미정", majors)
        self.major_input.setVisible(bool(majors) and not self._types_department())
        self._show_mascot()

    def _show_mascot(self):
        """지금 고른 캠퍼스·학과·전공의 곰두리를 보여 준다. 학과 그림이 없으면 강원대 곰두리."""
        _, department, major = self._department_from_form()
        self.mascot.show_for(self.campus_input.currentText(), department, major)

    def _department_from_form(self):
        """(단과대학, 학과, 전공)"""
        if self._types_department():
            return "", self.department_input.text().strip(), ""
        return (self.college_input.currentData() or "", self.department_combo.currentData() or "",
                self.major_input.currentData() or "")

    def _set_department_form(self, profile):
        college, department, major, listed = departments.resolve(
            self.campus_input.currentText(), profile.get("college"), profile.get("department"), profile.get("major"))
        self._fill_colleges()   # 모두 '고르지 않음'으로 되돌린 뒤, 위에서부터 차례로 고른다 (아래 목록이 따라 바뀐다)
        self.college_input.setCurrentIndex(max(0, self.college_input.findData(college if listed else CUSTOM_DEPARTMENT)))
        self.department_combo.setCurrentIndex(max(0, self.department_combo.findData(department)))
        self.major_input.setCurrentIndex(max(0, self.major_input.findData(major)))
        self.department_input.setText("" if listed else department)

    def profile_from_form(self):
        birthday, _ = self._birthday_from_form()
        age = self.age_input.text().strip()
        college, department, major = self._department_from_form()
        return {
            "name": self.name_input.text().strip(),
            "age": int(age) if age.isdigit() and 1 <= int(age) <= MAX_AGE else None,
            "birthday": birthday.isoformat() if birthday else "",
            "campus": self.campus_input.currentText(),
            "college": college,
            "department": department,
            "major": major,
            "grade": self.grade_input.currentText(),
            "interests": [tag for tag, btn in self.tag_buttons.items() if btn.isChecked()],
            "memo": self.memo_input.toPlainText().strip(),
        }

    def set_profile_form(self, profile):
        self.name_input.setText(str(profile.get("name") or ""))
        self._set_birthday_form(profile.get("birthday"))
        self.age_input.setText(str(profile["age"]) if profile.get("age") else "")
        if profile.get("campus") in CAMPUSES:
            self.campus_input.setCurrentText(profile["campus"])
        self._set_department_form(profile)
        if profile.get("grade") in GRADES:
            self.grade_input.setCurrentText(profile["grade"])
        interests = profile.get("interests") or []
        for tag, btn in self.tag_buttons.items():
            btn.setChecked(tag in interests)
        self.memo_input.setPlainText(str(profile.get("memo") or ""))

    def save_profile(self, refresh=True):
        """입력값을 저장한다(바뀐 게 있을 때만). 실패하면 오류 문구.
        추천에 쓰는 값(RECOMMEND_KEYS)이 바뀌었으면 추천도 바로 다시 만든다(모델 없이, 금방 끝난다).
        refresh=False: 저장만 한다 (바로 뒤에 모델 추천을 돌릴 때, 앱을 닫을 때)."""
        profile = self.profile_from_form()
        if profile == self.state.profile:
            return None
        remake = refresh and self._changes_recommendation(profile)
        error = self.state.set_profile(profile)
        if remake and self._loading:
            self._remake_after_loading = True  # 돌고 있는 모델 추천이 끝난 뒤에 새 프로필로 다시 만든다
        elif remake:
            self.state.refresh_notices()
        return error

    def _changes_recommendation(self, profile):
        """추천에 쓰는 값이 저장해 둔 프로필과 다른지"""
        return any(profile.get(key) != self.state.profile.get(key) for key in RECOMMEND_KEYS)

    def save_now(self):
        """[저장] 버튼"""
        remake = self._changes_recommendation(self.profile_from_form()) and not self._loading
        error = self.save_profile()
        if error:
            return self._set_status(error, "error")
        _, partial = self._birthday_from_form()
        if partial:
            return self._set_status("저장했어요. 다만 생일은 연도·월·일을 모두 골라야 저장돼요.", "error")
        self._set_status("프로필을 저장하고 추천을 다시 만들었어요." if remake else "프로필을 저장했어요.", "")

    # [추천 받기]
    # ///////////////////////////////////////////////////////////////
    def request_recommendations(self):
        """프로필을 저장하고 로컬 모델에게 맞춤 추천을 맡긴다. 진행 과정은 추천 결과 화면에 보인다."""
        if self._loading:
            return
        save_error = self.save_profile(refresh=False)  # 바로 아래에서 모델로 다시 만든다
        self._set_status(save_error or "", "error" if save_error else "")
        self._set_loading(True)
        self._search_request += 1   # 돌고 있는 웹 검색이 있으면 그 결과는 버린다
        self._search_query = None
        self._show_recommend_loading()
        self.navigate("results")

        def progress(line):
            if self._search_query is None:  # 그 사이 웹 검색 화면으로 바뀌었으면 기록을 섞지 않는다
                self._append_log(line)

        def done(error):
            self._set_loading(False)
            if error and self._search_query is None:
                self._answer_status(f"추천을 만들지 못했어요: {error}", "error")
                self._fill_cards([], [], "추천을 만들지 못했어요.\n잠시 뒤 [추천 다시 받기]를 눌러 주세요.")
            if self._remake_after_loading:  # 기다리는 동안 프로필을 고쳐 저장했다
                self._remake_after_loading = False
                self.state.refresh_notices()

        self._remake_after_loading = False
        self.state.refresh_notices(MIN_LOADING_MS, done, use_model=True, on_progress=progress)

    def _set_loading(self, on):
        self._loading = on
        self.recommend_button.setEnabled(not on)
        self.recommend_button.setText("추천 만드는 중…" if on else "추천 받기")
        self.again_button.setEnabled(not on)

    def _show_recommend_loading(self):
        self._set_header()
        self.results_summary.setText("로컬 모델이 프로필과 후보 공고를 읽고 판단합니다. 몇 초에서 수십 초 걸려요.")
        self._show_waiting("추천을 만드는 중…")

    def _render_recommendation(self):
        """state 의 맞춤 추천 결과를 카드와 요약 영역에 그린다."""
        rec = self.state.recommendation or {}
        picks, excluded = split_recommended(self.state.notices or [])
        by_model = rec.get("mode") == "model"
        self._set_header()
        empty = "지금 보여 드릴 접수 중인 공고가 없어요.\n아래 '제외된 공고'에서 이유를 볼 수 있어요."
        if by_model:
            summary = (f"추천 {len(picks)}건 · 로컬 모델이 고른 {rec.get('model_picks', 0)}건이 앞에 있고, "
                       "나머지는 관련도가 높은 순서예요. 모델이 쓴 설명은 중요한 내용을 원문에서 확인하세요.")
        else:
            summary = (f"간이 추천 {len(picks)}건 · 관심 분야·학과·메모와 많이 맞는 순서예요. "
                       "[추천 다시 받기]를 누르면 로컬 모델이 프로필을 읽고 판단해요.")
        if rec.get("memo_excluded"):
            summary += f"\n메모에 따라 뺀 낱말: {', '.join(rec['memo_excluded'])}"
        self._fill_cards(picks, excluded, empty)
        self.results_summary.setText(summary)
        self._show_source_note()

        # 요약 영역: 모델의 총평과 걸린 시간 / 모델을 못 썼으면 그 이유 / 간이 추천이면 숨김
        self.answer_warning.hide()
        self.sources_title.hide()
        clear_layout(self.sources_layout)
        self.log_view.setPlainText("\n".join(rec.get("log") or []))
        self.log_toggle.setChecked(False)
        if by_model:
            self.answer_status.hide()
            self.answer_text.setText(rec.get("summary") or "")
            self.answer_text.show()
            self.answer_meta.setText(f"걸린 시간 {rec.get('seconds')}초  ·  모델 {rec.get('model')}  ·  "
                                     f"후보 {rec.get('candidates')}건 가운데 {rec.get('model_picks', 0)}건을 모델이 고름")
            self.answer_meta.show()
            self.answer_panel.show()
        elif rec.get("fallback_reason"):
            self._answer_status("로컬 모델을 쓸 수 없어서, 코드로 계산한 관련도 순서로 대신 보여 드려요.\n"
                                f"이유: {rec['fallback_reason']}", "error")
            self.answer_text.hide()
            self.answer_meta.hide()
            self.answer_panel.show()
        else:
            self.answer_panel.hide()

    def _show_source_note(self):
        """카드로 보이는 공고가 키트가 수집한 실제 공고인지, 예시 공고인지 알린다."""
        source = (self.state.recommendation or {}).get("source")
        set_level(self.source_note, "sample" if source and source.get("kind") != "kit" else "")
        self.source_note.setText(source_text(source))
        self.source_note.setVisible(bool(source))

    def _set_status(self, text, level):
        set_level(self.status_label, level)
        self.status_label.setText(text)

    # SEARCH (홈 빠른 검색창에서 호출)
    # ///////////////////////////////////////////////////////////////
    def search(self, query, on_done=None):
        """질문을 agent-kit 07(로컬 모델 + 웹 검색)에 넘기고, 진행 과정과 답변을 결과 페이지에 보여 준다.
        키트·모델에 연결할 수 없으면 공고 목록에서 단어로 찾는 것으로 대신한다."""
        self._search_request += 1
        request = self._search_request
        current = lambda: request == self._search_request
        finished = on_done or (lambda _error: None)

        self._search_query = query
        self._show_web_loading()
        self.navigate("results")

        def progress(line):
            if current():
                self._append_log(line)

        def done(rec):
            if current():
                self._show_web_answer(rec)
            finished(None)

        def fail(reason):
            def fallback_done(items):
                if current():
                    self._show_fallback(items, reason)
                finished(None)

            self.state.run_async(notice_source.search_notices, (query, dict(self.state.profile)),
                                 fallback_done, finished)

        # 검색어에는 학과와 관심 분야만 넘긴다 (이름·나이·생일·메모는 넘기지 않는다)
        words = web_answer.search_words(self.state.profile)
        self.state.run_async(web_answer.ask, (query, words), done, fail, on_progress=progress)

    def back_to_recommendations(self):
        self._search_request += 1  # 돌고 있는 검색이 있으면 결과를 버린다
        self._search_query = None
        self.answer_panel.hide()
        if self._loading:
            self._show_recommend_loading()
        elif self.state.notices is None:
            self._set_header()
            self.results_summary.setText("")
            self._fill_cards([], [], NO_RECOMMENDATION_YET)
        else:
            self._render_recommendation()

    # 웹 답변 영역의 세 가지 상태: 찾는 중 / 답변 / 연결 실패(공고 목록 검색으로 대신)
    def _show_web_loading(self):
        self._set_header("웹 검색")
        self.results_summary.setText("로컬 모델이 검색어를 만들고, 웹 페이지를 읽어 답합니다. 몇 초에서 수십 초 걸려요.")
        self._show_waiting("답변을 만드는 중…")

    def _show_waiting(self, status):
        """카드를 비우고 요약 영역을 '기다리는 중'으로: 상태 문구와 진행 과정만 보인다."""
        self._fill_cards([], [])
        self.source_note.hide()
        self.answer_panel.show()
        self._answer_status(status, "loading")
        self.answer_text.hide()
        self.answer_warning.hide()
        self.sources_title.hide()
        clear_layout(self.sources_layout)
        self.answer_meta.hide()
        self.log_view.clear()
        self.log_toggle.setChecked(True)  # 기다리는 동안 진행 과정을 펼쳐 보여 준다

    def _show_web_answer(self, rec):
        self._set_header("웹 검색 답변")
        self.results_summary.setText("웹에서 읽은 자료를 근거로 로컬 모델이 만든 답이에요. 중요한 내용은 원문에서 확인하세요.")
        self.answer_status.hide()
        self.answer_text.setText(rec.get("answer") or "")
        self.answer_text.show()

        cited = rec.get("cited") or []
        warnings = []
        if rec.get("bad_citations"):
            warnings.append(f"없는 출처 번호를 인용했어요: {rec['bad_citations']}")
        if rec.get("sources") and not cited and rec.get("not_found_text", "") not in (rec.get("answer") or ""):
            warnings.append("출처 번호 없이 답했어요. 지어낸 내용일 수 있어요.")
        self.answer_warning.setText("주의: " + " / ".join(warnings))
        self.answer_warning.setVisible(bool(warnings))

        clear_layout(self.sources_layout)
        sources = rec.get("sources") or []
        self.sources_title.setVisible(bool(sources))
        for source in sources:
            self.sources_layout.addWidget(self._source_row(source, source.get("n") in cited))

        t = rec.get("timings") or {}
        meta = (f"걸린 시간 {t.get('total_sec', '?')}초 (검색어 {t.get('query_sec', '?')} / 검색 {t.get('search_sec', '?')} / "
                f"페이지 {t.get('fetch_sec', '?')} / 답변 {t.get('answer_sec', '?')})  ·  모델 {rec.get('model', '?')}")
        if rec.get("queries"):
            meta += "\n검색어: " + ", ".join(map(str, rec["queries"]))
        self.answer_meta.setText(meta)
        self.answer_meta.show()
        self.log_toggle.setChecked(False)

    def _show_fallback(self, items, reason):
        active, expired = split_by_deadline(items)
        self._set_header()
        self._fill_cards(active, expired, "검색어에 맞는 공고가 없어요.\n다른 단어로 검색해 보세요.")
        self.results_summary.setText(f"지원할 수 있는 공고 {len(active)}건" + (" · 마감이 가까운 순서예요." if active else ""))
        self._show_source_note()
        self.answer_text.hide()
        self.answer_warning.hide()
        self.sources_title.hide()
        self.answer_meta.hide()
        self.answer_panel.show()
        self._answer_status(f"웹 검색을 쓸 수 없어서, 공고 목록에서 단어로 찾은 결과를 대신 보여 드려요.\n이유: {reason}", "error")
        self.log_toggle.setChecked(False)

    def _source_row(self, source, cited):
        row = QFrame()
        row.setObjectName("homeRow")
        layout = QHBoxLayout(row)
        layout.setContentsMargins(12, 8, 8, 8)
        layout.setSpacing(10)
        layout.addWidget(label(f"[{source.get('n')}]", "ttTime"), 0, Qt.AlignTop)
        url = str(source.get("url") or "")
        texts = QVBoxLayout()
        texts.setSpacing(2)
        texts.addWidget(label(source.get("title") or url, "homeRowTitle", wrap=True))
        shown = url if len(url) <= URL_SHOWN_CHARS else url[:URL_SHOWN_CHARS] + "…"  # 긴 주소는 줄바꿈이 안 돼 화면을 넘친다
        texts.addWidget(label(shown + ("" if cited else "   (답변에 인용 안 됨)"), "homeRowSub"))
        layout.addLayout(texts, 1)
        layout.addWidget(open_button({"url": url}), 0, Qt.AlignVCenter)
        return row

    def _answer_status(self, text, level):
        set_level(self.answer_status, level)
        self.answer_status.setText(text)
        self.answer_status.show()

    def _append_log(self, line):
        self.log_view.appendPlainText(str(line).rstrip())

    def _toggle_log(self, opened):
        self.log_toggle.setText(("▾" if opened else "▸") + "  진행 과정")
        self.log_view.setVisible(opened)

    def _set_header(self, kind=None):
        """kind 가 없으면 맞춤 추천 화면, 있으면 "'검색어' <kind>" 제목과 돌아가기 버튼"""
        searching = self._search_query is not None
        query = self._search_query or ""
        short = query if len(query) <= 30 else query[:30] + "…"
        self.results_title.setText(f"'{short}' {kind or '검색 결과'}" if searching else "추천 결과")
        self.back_button.setVisible(searching)
        self.again_button.setVisible(not searching)

    def _fill_cards(self, picks, excluded, empty_text=""):
        """추천(또는 검색된) 공고 카드와 접힌 '제외된 공고'를 채운다. 카드가 없으면 empty_text 를 보여 준다."""
        clear_layout(self.cards_layout)
        clear_layout(self.excluded_layout)
        self._shown_items = picks
        for item in picks:
            self.cards_layout.addWidget(notice_card(self.state, item))
        for item in excluded:
            self.excluded_layout.addWidget(notice_card(self.state, item))
        self.empty_label.setText(empty_text)
        self.empty_label.setVisible(bool(empty_text) and not picks)
        self._excluded_count = len(excluded)
        self.excluded_toggle.setVisible(bool(excluded))
        self.excluded_toggle.setChecked(False)
        self._toggle_excluded(False)
        if self.ui.stackedWidget.currentWidget() is self.results_page:
            self.state.mark_seen(picks)

    def _on_notices_changed(self):
        if self._search_query is None:
            self._render_recommendation()

    def _on_page_changed(self, _index):
        current = self.ui.stackedWidget.currentWidget()
        if self._last_page is self.profile_page and current is not self.profile_page:
            # 프로필 화면을 떠날 때 저장해서, 홈 인사말 등에 바로 반영되게 한다
            error = self.save_profile()
            if error:
                self._set_status(error, "error")
        self._last_page = current
        if current is self.results_page:
            self.state.mark_seen(self._shown_items)

    # RESULTS PAGE
    # ///////////////////////////////////////////////////////////////
    def _build_results_page(self):
        page = QWidget()
        page.setObjectName("recResultsPage")
        outer = QVBoxLayout(page)
        outer.setContentsMargins(20, 20, 20, 20)
        outer.setSpacing(10)

        header = QHBoxLayout()
        self.results_title = label("추천 결과", "recPageTitle")
        header.addWidget(self.results_title, 1)
        self.back_button = button("맞춤 추천으로 돌아가기", "recLinkButton", self.back_to_recommendations)
        self.back_button.hide()
        header.addWidget(self.back_button)
        self.again_button = button("추천 다시 받기", "recLinkButton", self.request_recommendations)
        self.again_button.setToolTip("로컬 모델이 프로필과 공고를 읽고 다시 골라요")
        header.addWidget(self.again_button)
        outer.addLayout(header)
        self.results_summary = label("", "recPageSubtitle", wrap=True)
        outer.addWidget(self.results_summary)
        self.source_note = label("", "recSourceNote", wrap=True)  # 실제 공고인지 예시 공고인지
        self.source_note.hide()
        outer.addWidget(self.source_note)

        scroll, body = page_scroll("recResultsScroll")

        # 웹 검색 답변 영역 (검색했을 때만 보인다)
        self.answer_panel = QFrame()
        self.answer_panel.setObjectName("recAnswer")
        a = QVBoxLayout(self.answer_panel)
        a.setContentsMargins(18, 16, 18, 16)
        a.setSpacing(8)
        self.answer_status = label("", "recStatus", wrap=True)
        a.addWidget(self.answer_status)
        self.answer_text = label("", "recAnswerText", wrap=True)
        self.answer_text.setTextInteractionFlags(Qt.TextSelectableByMouse)
        a.addWidget(self.answer_text)
        self.answer_warning = label("", "recStatus", wrap=True)
        self.answer_warning.setProperty("level", "error")
        a.addWidget(self.answer_warning)
        self.sources_title = label("출처", "recFieldLabel")
        a.addWidget(self.sources_title)
        self.sources_layout = QVBoxLayout()
        self.sources_layout.setSpacing(6)
        a.addLayout(self.sources_layout)
        self.answer_meta = label("", "homeRowSub", wrap=True)
        a.addWidget(self.answer_meta)
        self.log_toggle = button("", "homeTextButton", min_height=26)
        self.log_toggle.setCheckable(True)
        self.log_toggle.toggled.connect(self._toggle_log)
        a.addWidget(self.log_toggle, 0, Qt.AlignLeft)
        self.log_view = QPlainTextEdit()
        self.log_view.setObjectName("recLog")
        self.log_view.setReadOnly(True)
        self.log_view.setFixedHeight(150)
        a.addWidget(self.log_view)
        self._toggle_log(False)
        self.answer_panel.hide()
        body.addWidget(self.answer_panel)

        self.empty_label = label("", "recEmpty", wrap=True)
        self.empty_label.setAlignment(Qt.AlignCenter)
        self.empty_label.setMinimumHeight(160)
        body.addWidget(self.empty_label)

        self.cards_layout = QVBoxLayout()
        self.cards_layout.setSpacing(10)
        body.addLayout(self.cards_layout)

        self.excluded_toggle = button("", "recExcludedToggle", min_height=34)
        self.excluded_toggle.setCheckable(True)
        self.excluded_toggle.toggled.connect(self._toggle_excluded)
        body.addWidget(self.excluded_toggle)

        self.excluded_box = QWidget()
        self.excluded_layout = QVBoxLayout(self.excluded_box)
        self.excluded_layout.setContentsMargins(0, 0, 0, 0)
        self.excluded_layout.setSpacing(10)
        body.addWidget(self.excluded_box)
        body.addStretch(1)

        outer.addWidget(scroll, 1)
        return page

    def _toggle_excluded(self, opened):
        arrow = "▾" if opened else "▸"
        self.excluded_toggle.setText(f"{arrow}  제외된 공고 {self._excluded_count}건 (이유 보기)")
        self.excluded_box.setVisible(opened)
