# ///////////////////////////////////////////////////////////////
#
# 홈 화면 대시보드
#   인사(이름) / 빠른 검색 · 마감 임박 (오른쪽에 학과 곰두리) / 숫자 요약 /
#   오늘의 맞춤 추천 · 달력 / 오늘 수업 / 메모 / 저장한 공고 / 이번 주 시간표
#
# 모양은 Tabler 대시보드(tabler.io)를 참고했다:
#   옅은 회색 바탕 위에 흰 카드를 놓고, 카드마다 제목 줄을 두고, 목록은 가는 줄로 나눈다.
#   숫자 요약은 색 아이콘이 붙은 칸으로 보여 준다. 색은 themes/ 의 "Home dashboard".
#
# ///////////////////////////////////////////////////////////////

from datetime import date, datetime

from PySide6.QtCore import QRectF, QTimer, Qt
from PySide6.QtGui import QColor, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLineEdit, QVBoxLayout, QWidget

from .app_state import DAYS
from .home_calendar import MonthCalendar
from .home_week import WeekTimetable
from .mascot import MascotView
from .memo import memo_row
from .notice_source import notice_id
from .notice_widgets import (
    ElidedLabel, button, clear_layout, deadline_card, label, notice_row, repolish, set_level, sync_stars,
)
from .recommend import page_scroll
from .theme import tile_colors
from .timetable import class_time

URGENT_LIMIT = 2   # 오른쪽 칸은 학과 곰두리 자리라 마감 임박 공고는 두 건까지 나란히
RECOMMEND_LIMIT = 4
SAVED_LIMIT = 5
MEMO_LIMIT = 3

GAP = 16             # 카드 사이의 틈
CARD_HEADER = 46     # 카드 제목 줄의 높이 (버튼이 없는 카드도 같게)
ICONS = ":/icons/images/icons/"
ICON_BOX = 40        # 숫자 칸 아이콘 상자의 한 변
ICON_SIZE = 18       # 그 안에 그리는 아이콘의 크기


def line(vertical=False):
    """카드 안에서 줄과 줄(또는 칸과 칸)을 나누는 가는 선"""
    w = QFrame()
    w.setObjectName("homeLine")
    if vertical:
        w.setFixedWidth(1)
    else:
        w.setFixedHeight(1)
    return w


def fill(layout, rows, side_by_side=False):
    """카드 본문을 채운다. 행 사이에는 가는 선을 넣는다. side_by_side 면 가로로 나란히 놓는다."""
    for index, row in enumerate(rows):
        if index:
            layout.addWidget(line(side_by_side))
        layout.addWidget(row, 1 if side_by_side else 0)


def placeholder(text):
    w = label(text, "homePlaceholder", wrap=True)
    w.setAlignment(Qt.AlignCenter)
    return w


class Card(QFrame):
    """흰 카드: 제목 줄(제목, 개수, 오른쪽 버튼) + 본문. 내용은 본문(self.body)에 넣는다."""

    def __init__(self, title, action_text=None, on_action=None):
        super().__init__()
        self.setObjectName("homeCard")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        header = QFrame()
        header.setObjectName("homeCardHeader")
        header.setMinimumHeight(CARD_HEADER)
        row = QHBoxLayout(header)
        row.setContentsMargins(16, 0, 12, 0)
        row.setSpacing(8)
        self.title = label(title, "homeSectionTitle")
        row.addWidget(self.title)
        self.count = label("", "homeCount")
        self.count.hide()
        row.addWidget(self.count, 0, Qt.AlignVCenter)   # 제목 줄 높이만큼 늘어나지 않게
        row.addStretch(1)
        if action_text:
            row.addWidget(button(action_text, "homeTextButton", on_action, 28))
        outer.addWidget(header)

        self.body = QVBoxLayout()
        self.body.setContentsMargins(0, 0, 0, 0)
        self.body.setSpacing(0)
        outer.addLayout(self.body, 1)

    def add_list(self):
        """줄로 나뉜 목록이 들어갈 칸. 마지막 줄의 바탕이 카드의 둥근 모서리를 덮지 않게 아래를 조금 띄운다."""
        layout = QVBoxLayout()
        layout.setContentsMargins(0, 0, 0, 4)
        layout.setSpacing(0)
        self.body.addLayout(layout)
        return layout

    def set_count(self, count):
        """제목 옆의 개수. 0 이면 숨긴다."""
        self.count.setText(str(count))
        self.count.setVisible(count > 0)


class IconBox(QWidget):
    """숫자 칸 왼쪽의 아이콘: 옅은 색 둥근 상자 안에 같은 색 아이콘"""

    def __init__(self, icon, tone):
        super().__init__()
        self.setFixedSize(ICON_BOX, ICON_BOX)
        self._color, self._background = tile_colors(tone)
        # 템플릿의 흰 아이콘을 이 칸의 색으로 다시 칠한다
        self._icon = QPixmap(ICONS + icon)
        if not self._icon.isNull():
            painter = QPainter(self._icon)
            painter.setCompositionMode(QPainter.CompositionMode_SourceIn)
            painter.fillRect(self._icon.rect(), self._color)
            painter.end()

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        edge = QColor(self._color)
        edge.setAlpha(70)
        p.setPen(QPen(edge, 1))
        p.setBrush(self._background)
        p.drawRoundedRect(QRectF(0.5, 0.5, self.width() - 1, self.height() - 1), 6, 6)
        if not self._icon.isNull():
            start = (ICON_BOX - ICON_SIZE) / 2
            p.drawPixmap(QRectF(start, start, ICON_SIZE, ICON_SIZE), self._icon, QRectF(self._icon.rect()))


class HomeDashboard:
    def __init__(self, ui, state, navigate, search, open_memo):
        """navigate(name): 페이지 이동, search(query, on_done): 빠른 검색 실행,
        open_memo(day): 그 날짜("YYYY-MM-DD")의 메모장 열기"""
        self.ui = ui
        self.state = state
        self.navigate = navigate
        self.search = search
        self.open_memo = open_memo
        self._memo_day = None  # 메모 목록을 그린 날짜 (날짜가 넘어가면 다시 그린다)

        # 기존 홈(로고 배경)을 대시보드로 바꾼다. 로고 배경은 자식 위젯에도 번지므로 지운다.
        home = ui.home
        home.setStyleSheet("")
        outer = QVBoxLayout(home)
        outer.setContentsMargins(14, 14, 6, 14)
        scroll, body = page_scroll("homeScroll")
        body.setSpacing(GAP)
        outer.addWidget(scroll)
        self._build(body)

        # 홈 화면이 보이는 동안에는 페이지 둘레까지 옅은 회색 바탕으로 칠한다
        ui.stackedWidget.currentChanged.connect(self._paint_canvas)
        self._paint_canvas()

        state.profile_changed.connect(self._render_profile)
        state.profile_changed.connect(self._render_notices)
        state.notices_loading.connect(self._render_loading)
        state.notices_changed.connect(self._render_notices)
        state.notices_failed.connect(self._render_notices)
        state.seen_changed.connect(self._render_tiles)
        state.bookmarks_changed.connect(self._on_bookmarks_changed)
        state.timetable_changed.connect(self._render_today)
        state.memos_changed.connect(self._render_memos)

        # 시간이 지나면 "진행 중/다음 수업"과 주간 시간표의 지금 시각 선, 날짜가 바뀌면 오늘 요일·메모의 "오늘/내일"을 다시 계산
        self._clock = QTimer(home)
        self._clock.setInterval(60 * 1000)
        self._clock.timeout.connect(self._render_today)
        self._clock.timeout.connect(self._render_profile)
        self._clock.timeout.connect(self._render_memos_if_new_day)
        self._clock.timeout.connect(self.week.refresh_clock)
        self._clock.start()

        self._render_profile()
        self._render_today()
        self._render_memos()
        self._render_saved()
        self._render_notices()

    # LAYOUT
    # ///////////////////////////////////////////////////////////////
    def _build(self, body):
        # 1. 인사 (이름만)
        self.greeting_box = QFrame()
        self.greeting_box.setObjectName("homeGreetingBox")
        g = QHBoxLayout(self.greeting_box)
        g.setContentsMargins(0, 0, 0, 0)
        texts = QVBoxLayout()
        texts.setSpacing(2)
        self.greeting = label("", "homeGreeting", wrap=True)
        self.today_label = label("", "recPageSubtitle")
        texts.addWidget(self.greeting)
        texts.addWidget(self.today_label)
        g.addLayout(texts, 1)
        g.addWidget(button("프로필 수정", "recLinkButton", lambda: self.navigate("profile"), 32), 0, Qt.AlignVCenter)
        body.addWidget(self.greeting_box)

        # 프로필이 없을 때 입력 유도 카드
        self.setup_card = QFrame()
        self.setup_card.setObjectName("homeSetupCard")
        s = QHBoxLayout(self.setup_card)
        s.setContentsMargins(18, 16, 18, 16)
        s_texts = QVBoxLayout()
        s_texts.addWidget(label("프로필을 입력하고 맞춤 공고를 받아 보세요", "homeSetupTitle", wrap=True))
        s_texts.addWidget(label("캠퍼스, 학과, 관심 분야를 알려 주면 딱 맞는 공모전·대외활동을 골라 드려요.",
                                "recPageSubtitle", wrap=True))
        s.addLayout(s_texts, 1)
        start = button("프로필 입력하기", "recPrimaryButton", lambda: self.navigate("profile"), 38)
        start.setMinimumWidth(140)
        s.addWidget(start, 0, Qt.AlignVCenter)
        body.addWidget(self.setup_card)

        # 2~3. 왼쪽 칸에 빠른 검색과 마감 임박, 오른쪽 칸에 학과 곰두리 (검색 줄부터 카드 아래까지 높이를 다 쓴다)
        top = QHBoxLayout()
        top.setSpacing(GAP)
        main = QVBoxLayout()
        main.setSpacing(GAP)
        top.addLayout(main, 3)
        # 곰두리 그림의 절반쯤은 바탕이 흰색이라, 회색 바탕에 바로 놓지 않고 흰 카드에 담는다
        mascot_card = QFrame()
        mascot_card.setObjectName("homeCard")
        mascot_box = QVBoxLayout(mascot_card)
        mascot_box.setContentsMargins(12, 12, 12, 12)
        self.mascot = MascotView(250)
        mascot_box.addWidget(self.mascot)
        top.addWidget(mascot_card, 1)
        body.addLayout(top)

        # 2. 빠른 검색
        search_row = QHBoxLayout()
        search_row.setSpacing(8)
        self.search_input = QLineEdit()
        self.search_input.setObjectName("homeSearch")
        self.search_input.setPlaceholderText("무엇을 찾고 있나요?  예: AI 공모전, 방학 봉사활동")
        self.search_input.setMinimumHeight(40)
        self.search_input.returnPressed.connect(self._submit_search)
        search_row.addWidget(self.search_input, 1)
        self.search_button = button("검색", "recPrimaryButton", self._submit_search, 40)
        self.search_button.setMinimumWidth(90)
        search_row.addWidget(self.search_button)
        main.addLayout(search_row)
        self.search_status = label("", "recStatus", wrap=True)
        self.search_status.hide()
        main.addWidget(self.search_status)

        # 실제 공고가 아직 없어 예시 공고를 보여 줄 때만 보이는 안내
        self.source_note = label("아래 공고는 화면 확인용 예시입니다. 실제 공고가 아니에요.", "recSourceNote", wrap=True)
        self.source_note.setProperty("level", "sample")
        self.source_note.hide()
        main.addWidget(self.source_note)

        # 3. 마감 임박 (가장 눈에 띄는 자리). 곰두리 카드와 아래를 맞춘다
        self.urgent_card = Card("마감 임박", "추천 결과 보기", lambda: self.navigate("results"))
        self.urgent_layout = QHBoxLayout()
        self.urgent_layout.setSpacing(0)
        self.urgent_card.body.addLayout(self.urgent_layout, 1)
        main.addWidget(self.urgent_card, 1)

        # 4. 숫자 요약 칸
        tiles = QHBoxLayout()
        tiles.setSpacing(GAP)
        self.tile_new = self._tile(tiles, "새 공고", "아직 확인하지 않은 공고", "cil-bell.png", "green")
        self.tile_urgent = self._tile(tiles, "마감 임박", "7일 안에 마감", "cil-alarm.png", "red")
        self.tile_saved = self._tile(tiles, "저장한 공고", "★ 로 저장한 공고", "cil-star.png", "yellow")
        body.addLayout(tiles)

        # 5. 두 칸: 맞춤 추천 + 달력 | 오늘 수업 + 메모 + 저장한 공고 + 이번 주 시간표
        columns = QHBoxLayout()
        columns.setSpacing(GAP)

        left = QVBoxLayout()
        left.setSpacing(GAP)
        card = Card("오늘의 맞춤 추천", "전체 보기", lambda: self.navigate("results"))
        self.recommend_layout = card.add_list()
        left.addWidget(card)
        self.calendar = MonthCalendar(self.state, self.open_memo)   # 메모와 공고 마감일을 한 달 달력으로
        left.addWidget(self.calendar)
        left.addStretch(1)
        columns.addLayout(left, 3)

        right = QVBoxLayout()
        right.setSpacing(GAP)
        self.today_card = Card("오늘 수업", "시간표 편집", lambda: self.navigate("timetable"))
        self.today_layout = self.today_card.add_list()
        right.addWidget(self.today_card)
        self.memo_card = Card("메모", "메모장 열기", lambda: self.open_memo(None))
        self.memo_layout = self.memo_card.add_list()
        right.addWidget(self.memo_card)
        self.saved_card = Card("저장한 공고")
        self.saved_layout = self.saved_card.add_list()
        right.addWidget(self.saved_card)
        card = Card("이번 주 시간표")
        self.week = WeekTimetable(self.state, lambda: self.navigate("timetable"))   # 요일·시각 격자에 수업을 네모로
        card.body.addWidget(self.week)   # 격자는 카드의 테두리까지 꽉 채운다
        right.addWidget(card)
        right.addStretch(1)
        columns.addLayout(right, 2)

        body.addLayout(columns)
        body.addStretch(1)

    def _tile(self, parent_layout, title, caption, icon, tone):
        """숫자 요약 한 칸: 색 아이콘 | 이름과 숫자 | 오른쪽에 설명"""
        tile = QFrame()
        tile.setObjectName("homeTile")
        layout = QHBoxLayout(tile)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(12)
        layout.addWidget(IconBox(icon, tone), 0, Qt.AlignVCenter)
        texts = QVBoxLayout()
        texts.setSpacing(0)
        texts.addWidget(label(title, "homeTileTitle"))
        number = label("–", "homeTileNumber")
        texts.addWidget(number)
        layout.addLayout(texts)
        note = ElidedLabel(caption, "homeTileCaption", Qt.AlignRight)   # 칸이 좁으면 설명을 줄인다
        note.setToolTip(caption)
        layout.addWidget(note, 1)
        parent_layout.addWidget(tile, 1)
        return number

    def _paint_canvas(self, *_):
        """페이지를 담는 칸의 바탕: 홈 화면일 때만 canvas="home" (색은 themes/ 의 #pagesContainer[canvas="home"])"""
        box = self.ui.pagesContainer
        box.setProperty("canvas", "home" if self.ui.stackedWidget.currentWidget() is self.ui.home else "")
        repolish(box)

    # RENDER
    # ///////////////////////////////////////////////////////////////
    def _render_profile(self):
        name = str(self.state.profile.get("name") or "").strip()
        self.greeting.setText(f"안녕하세요. {name}님" if name else "안녕하세요.")
        now = datetime.now()
        today = f"{now.month}월 {now.day}일 {DAYS[now.weekday()]}요일"
        if not name:
            today += "  ·  [프로필 수정]에서 이름을 입력하면 인사말에 이름이 나와요"
        self.today_label.setText(today)
        self.setup_card.setVisible(not self.state.has_profile())
        profile = self.state.profile
        self.mascot.show_for(profile.get("campus"), profile.get("department"), profile.get("major"))

    def _render_loading(self):
        for layout in (self.urgent_layout, self.recommend_layout):
            clear_layout(layout)
            layout.addWidget(placeholder("공고를 불러오는 중…"))

    def _render_notices(self):
        clear_layout(self.urgent_layout)
        clear_layout(self.recommend_layout)
        state = self.state
        source = (state.recommendation or {}).get("source") or {}
        self.source_note.setVisible(source.get("kind") == "sample")

        if state.notices is None:
            text = (f"공고를 불러오지 못했어요: {state.notices_error}" if state.notices_error
                    else "공고를 불러오는 중…")
            self.urgent_card.set_count(0)
            self.urgent_layout.addWidget(placeholder(text))
            self.recommend_layout.addWidget(placeholder(text))
            self._render_tiles()
            return

        urgent = state.urgent_notices()[:URGENT_LIMIT]
        self.urgent_card.set_count(len(state.urgent_notices()))
        if urgent:
            fill(self.urgent_layout, [deadline_card(state, item) for item in urgent], side_by_side=True)
        else:
            self.urgent_layout.addWidget(placeholder("7일 안에 마감되는 공고가 없어요."))

        if not state.has_profile():
            self.recommend_layout.addWidget(placeholder("프로필을 입력하면 관심 분야에 맞는 공고를 골라 드려요."))
        else:
            shown = {notice_id(i) for i in urgent}
            active = {notice_id(i) for i in state.active_notices()}
            # 추천 단계(recommender.py)가 준 순서(적합도 높은 순)를 그대로 쓴다
            picks = [i for i in state.notices
                     if notice_id(i) in active and notice_id(i) not in shown][:RECOMMEND_LIMIT]
            fill(self.recommend_layout, [notice_row(state, item) for item in picks])
            if not picks:
                self.recommend_layout.addWidget(placeholder(
                    "위 마감 임박 공고 말고는 추천할 공고가 없어요." if urgent
                    else "지금 추천할 접수 중인 공고가 없어요."))
        self._render_tiles()

    def _render_tiles(self):
        loaded = self.state.notices is not None
        self.tile_new.setText(str(len(self.state.unseen_notices())) if loaded else "–")
        self.tile_urgent.setText(str(len(self.state.urgent_notices())) if loaded else "–")
        self.tile_saved.setText(str(len(self.state.bookmarks)))

    def _render_today(self):
        clear_layout(self.today_layout)
        now = datetime.now()
        hhmm = now.strftime("%H:%M")
        classes = self.state.classes_on(now.weekday())
        self.today_card.title.setText(f"오늘 수업 ({DAYS[now.weekday()]})")
        if not classes:
            text = ("오늘은 수업이 없어요." if self.state.timetable
                    else "시간표를 추가하면 오늘 수업이 여기에 보여요.")
            self.today_layout.addWidget(placeholder(text))
            return

        rows = []
        next_marked = False
        for c in classes:
            if c.get("start", "") <= hhmm < c.get("end", ""):
                status, level = "진행 중", "now"
            elif hhmm < c.get("start", "") and not next_marked:
                status, level, next_marked = "다음", "next", True
            elif c.get("end", "") <= hhmm:
                status, level = "", "done"
            else:
                status, level = "", ""
            rows.append(self._class_row(c, status, level))
        fill(self.today_layout, rows)

    def _class_row(self, entry, status, level):
        row = QFrame()
        row.setObjectName("homeClassRow")
        row.setProperty("level", level)
        layout = QHBoxLayout(row)
        layout.setContentsMargins(14, 10, 16, 10)
        layout.setSpacing(12)
        layout.addWidget(label(class_time(entry), "ttTime"))
        texts = QVBoxLayout()
        texts.setSpacing(2)
        texts.addWidget(label(entry.get("name", ""), "homeRowTitle"))
        if entry.get("room"):
            texts.addWidget(label(entry["room"], "homeRowSub"))
        layout.addLayout(texts, 1)
        if status:
            pill = label(status, "homeClassStatus")
            pill.setProperty("level", level)
            layout.addWidget(pill, 0, Qt.AlignVCenter)
        return row

    def _render_memos(self):
        """오늘과 다가오는 날짜의 메모. 지난 메모는 메모 화면에서만 보인다."""
        clear_layout(self.memo_layout)
        self._memo_day = date.today()
        upcoming = self.state.upcoming_memos()
        self.memo_card.set_count(len(upcoming))
        if not upcoming:
            self.memo_layout.addWidget(placeholder("날짜를 정해 메모해 두면 그날이 다가올 때 여기서 알려 드려요."))
            return
        rows = [memo_row(day, text, lambda d=day: self.open_memo(d)) for day, text in upcoming[:MEMO_LIMIT]]
        if len(upcoming) > MEMO_LIMIT:
            rows.append(label(f"외 {len(upcoming) - MEMO_LIMIT}개", "homeMore"))
        fill(self.memo_layout, rows)

    def _render_memos_if_new_day(self):
        self.calendar.refresh_if_new_day()
        if self._memo_day != date.today():
            self._render_memos()

    def _render_saved(self):
        clear_layout(self.saved_layout)
        saved = self.state.bookmarks
        self.saved_card.set_count(len(saved))
        if not saved:
            self.saved_layout.addWidget(placeholder("공고의 ☆ 를 눌러 저장하면 여기서 바로 볼 수 있어요."))
            return
        rows = [notice_row(self.state, item, show_summary=False) for item in saved[:SAVED_LIMIT]]
        if len(saved) > SAVED_LIMIT:
            rows.append(label(f"외 {len(saved) - SAVED_LIMIT}개", "homeMore"))
        fill(self.saved_layout, rows)

    def _on_bookmarks_changed(self):
        self._render_saved()
        self._render_tiles()
        sync_stars(self.ui.home, self.state)

    # SEARCH
    # ///////////////////////////////////////////////////////////////
    def _submit_search(self):
        query = self.search_input.text().strip()
        if not query or not self.search_button.isEnabled():
            return
        self.search_button.setEnabled(False)
        self.search_button.setText("검색 중…")
        self._search_status(f"'{query}' 웹에서 찾고 있어요… (추천 결과 화면에서 진행 과정을 볼 수 있어요)", "loading")

        def done(error):
            self.search_button.setEnabled(True)
            self.search_button.setText("검색")
            if error:
                self._search_status(f"검색하지 못했어요: {error}", "error")
            else:
                self._search_status("", "")

        self.search(query, done)

    def _search_status(self, text, level):
        set_level(self.search_status, level)
        self.search_status.setText(text)
        self.search_status.setVisible(bool(text))
