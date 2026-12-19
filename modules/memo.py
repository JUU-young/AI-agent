# ///////////////////////////////////////////////////////////////
#
# 메모 페이지: 달력에서 날짜를 고르고, 그날 메모장에 적는다.
#   - 적는 대로 저장된다(user_memos.json, 날짜마다 메모 하나).
#   - 메모가 있는 날은 달력에 점으로 표시된다.
#   - 홈 화면에는 오늘·다가오는 메모가 보인다(home.py).
# 템플릿의 "New" 메뉴와 페이지 자리를 그대로 쓴다.
#
# ///////////////////////////////////////////////////////////////

from datetime import date, datetime

from PySide6.QtCore import QDate, QLocale, QPointF, QRectF, QSize, QTimer, Qt
from PySide6.QtGui import QPainter, QPen, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import QCalendarWidget, QFrame, QHBoxLayout, QPlainTextEdit, QVBoxLayout

from .app_state import DAYS
from .notice_source import parse_date
from .notice_widgets import ClickFrame, button, clear_layout, label, set_level
from .recommend import page_scroll
from .theme import calendar_colors

SAVE_DELAY_MS = 600     # 글자를 멈춘 뒤 이만큼 지나면 저장
PREVIEW_CHARS = 60
SIDE_WIDTH = 340
CALENDAR_HEIGHT = 250       # 평소 달력 높이
CALENDAR_MIN_HEIGHT = 220   # 창이 아주 작을 때는 여기까지 줄어든다(잘리지 않게)


# 날짜·미리보기 글자 (홈 화면과 같이 쓴다)
# ///////////////////////////////////////////////////////////////
def day_text(day, with_year=False, long=False):
    """date → "12월 24일 (목)" / long 이면 "12월 24일 목요일" """
    weekday = f"{DAYS[day.weekday()]}요일" if long else f"({DAYS[day.weekday()]})"
    year = f"{day.year}년 " if with_year or day.year != date.today().year else ""
    return f"{year}{day.month}월 {day.day}일 {weekday}"


def relative_day(day, today=None):
    """(오늘/내일/D-3/2일 전, QSS level)"""
    diff = (day - (today or date.today())).days
    if diff == 0:
        return "오늘", "today"
    if diff == 1:
        return "내일", "soon"
    if diff > 0:
        return f"D-{diff}", "soon" if diff <= 3 else "later"
    return f"{-diff}일 전", "past"


def memo_preview(text):
    """첫 줄만 짧게. 줄이 더 있으면 '외 N줄'."""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not lines:
        return ""
    first = lines[0] if len(lines[0]) <= PREVIEW_CHARS else lines[0][:PREVIEW_CHARS] + "…"
    return first + (f"  (외 {len(lines) - 1}줄)" if len(lines) > 1 else "")


def memo_row(day_str, text, on_click, current=False):
    """메모 한 줄: [오늘] 12월 24일 (목) / 첫 줄 미리보기. 누르면 그 날짜의 메모장이 열린다."""
    day = parse_date(day_str)
    pill_text, level = relative_day(day)
    row = ClickFrame(on_click)
    row.setObjectName("memoRow")
    row.setProperty("level", level)
    row.setProperty("current", current)
    layout = QHBoxLayout(row)
    layout.setContentsMargins(12, 8, 12, 8)
    layout.setSpacing(10)
    pill = label(pill_text, "memoPill")
    pill.setProperty("level", level)
    pill.setAlignment(Qt.AlignCenter)
    layout.addWidget(pill, 0, Qt.AlignTop)
    texts = QVBoxLayout()
    texts.setSpacing(2)
    texts.addWidget(label(day_text(day), "homeRowSub"))
    texts.addWidget(label(memo_preview(text), "homeRowTitle", wrap=True))
    layout.addLayout(texts, 1)
    return row


# CALENDAR
# ///////////////////////////////////////////////////////////////
class MemoCalendar(QCalendarWidget):
    """메모가 있는 날 아래에 점을 찍고, 오늘에는 테두리를 그린다."""

    def __init__(self):
        super().__init__()
        self.marked = set()  # "YYYY-MM-DD"
        self.setLocale(QLocale(QLocale.Korean, QLocale.SouthKorea))
        self.setFirstDayOfWeek(Qt.Sunday)
        self.setGridVisible(False)
        self.setVerticalHeaderFormat(QCalendarWidget.NoVerticalHeader)
        self.setHorizontalHeaderFormat(QCalendarWidget.ShortDayNames)
        self.setMinimumHeight(CALENDAR_MIN_HEIGHT)
        self.setMaximumHeight(CALENDAR_HEIGHT)

        # 글자 색: 평일 / 토요일(파랑 계열) / 일요일(빨강). 색은 테마(theme.py)를 따르고 배경은 페이지 스타일(themes/)
        self.colors = calendar_colors()
        special = {Qt.Saturday: self.colors["saturday"], Qt.Sunday: self.colors["sunday"]}
        for weekday in (Qt.Monday, Qt.Tuesday, Qt.Wednesday, Qt.Thursday, Qt.Friday, Qt.Saturday, Qt.Sunday):
            fmt = QTextCharFormat()
            fmt.setForeground(special.get(weekday, self.colors["weekday"]))
            self.setWeekdayTextFormat(weekday, fmt)

    def sizeHint(self):
        return QSize(super().sizeHint().width(), CALENDAR_HEIGHT)

    def set_marked(self, days):
        self.marked = set(days)
        self.updateCells()

    def paintCell(self, painter, rect, day):
        super().paintCell(painter, rect, day)
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        if day == QDate.currentDate():
            painter.setPen(QPen(self.colors["today"], 1.5))
            painter.setBrush(Qt.NoBrush)
            painter.drawRoundedRect(QRectF(rect).adjusted(2.5, 2.5, -2.5, -2.5), 6, 6)
        if day.toString(Qt.ISODate) in self.marked:
            selected = day == self.selectedDate()
            painter.setPen(Qt.NoPen)
            painter.setBrush(self.colors["dot_selected" if selected else "dot"])
            painter.drawEllipse(QPointF(rect.center().x() + 0.5, rect.bottom() - 4), 2.5, 2.5)
        painter.restore()


# PAGE
# ///////////////////////////////////////////////////////////////
class MemoFeature:
    def __init__(self, ui, state, navigate):
        """navigate(name): 페이지를 바꾸는 함수"""
        self.ui = ui
        self.state = state
        self.navigate = navigate
        self.page = ui.new_page
        self.btn_memo = ui.btn_new
        self.btn_memo.setText("메모")
        self.btn_memo.setToolTip("메모")

        self._day = date.today().isoformat()  # 지금 메모장에 열려 있는 날짜
        self._loading_text = False             # 날짜를 바꿔 글을 채우는 중(저장하지 않는다)
        self._dirty = False                    # 아직 저장하지 않은 글이 있음

        self._save_timer = QTimer(self.page)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(SAVE_DELAY_MS)
        self._save_timer.timeout.connect(self.flush)

        self._build()
        self._load_day(self._day)
        self._render_marks()

        state.memos_changed.connect(self._render_marks)
        ui.stackedWidget.currentChanged.connect(self._on_page_changed)

    # LAYOUT
    # ///////////////////////////////////////////////////////////////
    def _build(self):
        # 템플릿의 "NEW PAGE" 글자를 치우고 그 자리에 만든다
        outer = self.ui.verticalLayout_20
        outer.removeWidget(self.ui.label)
        self.ui.label.hide()
        outer.setContentsMargins(20, 20, 20, 20)
        outer.setSpacing(12)

        outer.addWidget(label("메모", "recPageTitle"))
        outer.addWidget(label("달력에서 날짜를 고르고 잊지 말아야 할 일을 적어 두세요. 적는 대로 저장되고, "
                              "오늘·다가오는 메모는 홈 화면에 보여요.", "recPageSubtitle", wrap=True))

        columns = QHBoxLayout()
        columns.setSpacing(14)

        # 왼쪽: 달력 + 메모 목록
        side = QVBoxLayout()
        side.setSpacing(10)
        calendar_box = QFrame()
        calendar_box.setObjectName("memoBox")
        c = QVBoxLayout(calendar_box)
        c.setContentsMargins(8, 8, 8, 8)
        self.calendar = MemoCalendar()
        self.calendar.selectionChanged.connect(self._on_date_selected)
        c.addWidget(self.calendar)
        calendar_box.setFixedWidth(SIDE_WIDTH)
        side.addWidget(calendar_box)

        self.list_title = label("메모 목록", "homeSectionTitle")
        side.addWidget(self.list_title)
        scroll, body = page_scroll("memoListScroll")
        scroll.setFixedWidth(SIDE_WIDTH)
        scroll.setMinimumHeight(40)
        body.setSpacing(6)
        self.list_layout = QVBoxLayout()
        self.list_layout.setSpacing(6)
        body.addLayout(self.list_layout)
        body.addStretch(1)
        side.addWidget(scroll, 1)
        columns.addLayout(side)

        # 오른쪽: 고른 날짜의 메모장
        editor_box = QFrame()
        editor_box.setObjectName("memoBox")
        e = QVBoxLayout(editor_box)
        e.setContentsMargins(18, 16, 18, 14)
        e.setSpacing(10)
        header = QHBoxLayout()
        header.setSpacing(10)
        self.day_title = label("", "memoDayTitle")
        header.addWidget(self.day_title)
        self.day_pill = label("", "memoPill")
        self.day_pill.setAlignment(Qt.AlignCenter)
        header.addWidget(self.day_pill, 0, Qt.AlignVCenter)
        header.addStretch(1)
        header.addWidget(button("오늘", "recLinkButton", self._go_today))
        self.clear_button = button("이 날 메모 지우기", "ttDeleteButton", self._clear_day)
        header.addWidget(self.clear_button)
        e.addLayout(header)

        self.editor = QPlainTextEdit()
        self.editor.setObjectName("memoEditor")
        self.editor.setPlaceholderText("이 날 잊지 말아야 할 일을 적어 보세요.\n예: 장학금 서류 제출 (오후 5시까지)\n     동아리 모임 7시, 학생회관")
        self.editor.textChanged.connect(self._on_text_changed)
        e.addWidget(self.editor, 1)
        self.status = label("", "recStatus")
        e.addWidget(self.status)
        columns.addWidget(editor_box, 1)

        outer.addLayout(columns, 1)

    # 날짜 고르기
    # ///////////////////////////////////////////////////////////////
    def open(self, day_str=None):
        """메모 페이지로 이동. day_str("YYYY-MM-DD")을 주면 그 날짜의 메모장을 연다."""
        target = QDate.fromString(day_str or "", Qt.ISODate)
        if target.isValid():
            self.calendar.setSelectedDate(target)
        self.navigate("memo")
        self.editor.setFocus()

    def _go_today(self):
        self.calendar.setSelectedDate(QDate.currentDate())
        self.editor.setFocus()

    def _on_date_selected(self):
        day = self.calendar.selectedDate().toString(Qt.ISODate)
        if day == self._day:
            return
        self.flush()  # 쓰던 날짜의 글을 먼저 저장
        self._load_day(day)
        self._render_list()

    def _load_day(self, day):
        self._day = day
        self._loading_text = True
        self.editor.setPlainText(self.state.memo_on(day))
        self._loading_text = False
        self._dirty = False
        self._render_header()
        self._set_status("", "")

    def _render_header(self):
        day = parse_date(self._day)
        self.day_title.setText(day_text(day, with_year=True, long=True))
        text, level = relative_day(day)
        self.day_pill.setText(text)
        set_level(self.day_pill, level)
        self.clear_button.setEnabled(bool(self.editor.toPlainText().strip()))

    # 저장
    # ///////////////////////////////////////////////////////////////
    def _on_text_changed(self):
        if self._loading_text:
            return
        self._dirty = True
        self._save_timer.start()
        self.clear_button.setEnabled(bool(self.editor.toPlainText().strip()))
        self._set_status("적는 중…", "loading")

    def flush(self):
        """아직 저장하지 않은 글을 지금 저장한다. 실패하면 오류 문구."""
        self._save_timer.stop()
        if not self._dirty:
            return None
        self._dirty = False
        error = self.state.set_memo(self._day, self.editor.toPlainText())
        if error:
            self._set_status(error, "error")
        else:
            self._set_status(f"저장됨 · {datetime.now().strftime('%H:%M')}", "")
        return error

    def _clear_day(self):
        # 글 전체를 지우되 Ctrl+Z 로 되돌릴 수 있게 편집 동작으로 지운다
        cursor = self.editor.textCursor()
        cursor.select(QTextCursor.Document)
        cursor.removeSelectedText()
        error = self.flush()
        if not error:
            self._set_status("이 날 메모를 지웠어요. 되돌리려면 메모장에서 Ctrl+Z 를 누르세요.", "")

    def _set_status(self, text, level):
        set_level(self.status, level)
        self.status.setText(text)

    # 달력 표시 / 목록
    # ///////////////////////////////////////////////////////////////
    def _render_marks(self):
        self.calendar.set_marked(self.state.memos.keys())
        self._render_list()

    def _render_list(self):
        clear_layout(self.list_layout)
        today = date.today().isoformat()
        days = sorted(self.state.memos)
        upcoming = [d for d in days if d >= today]
        past = [d for d in reversed(days) if d < today]
        self.list_title.setText(f"메모 목록  {len(days)}" if days else "메모 목록")
        if not days:
            empty = label("아직 메모가 없어요.\n달력에서 날짜를 고르고 오른쪽에 적어 보세요.", "homePlaceholder", wrap=True)
            empty.setAlignment(Qt.AlignCenter)
            self.list_layout.addWidget(empty)
            return
        for group, title in ((upcoming, None), (past, "지난 메모")):
            if group and title:
                self.list_layout.addWidget(label(title, "homeRowSub"))
            for d in group:
                self.list_layout.addWidget(memo_row(
                    d, self.state.memos[d],
                    lambda d=d: self.calendar.setSelectedDate(QDate.fromString(d, Qt.ISODate)),
                    current=(d == self._day)))

    def _on_page_changed(self, _index):
        if self.ui.stackedWidget.currentWidget() is self.page:
            self._render_header()   # 날짜가 넘어갔으면 "오늘/내일" 표시를 맞춘다
            self._render_list()
        else:
            self.flush()
