# ///////////////////////////////////////////////////////////////
#
# 홈 화면 달력 (한 달 보기)
#   날짜 칸에 그날의 메모와 공고 마감일을 한 줄씩 보여 준다.
#   날짜 칸이나 메모를 누르면 그 날짜의 메모장이, 공고를 누르면 원문이 열린다.
#
# 모양은 NiceGUI 의 FullCalendar 예시(nicegui/examples/fullcalendar)를 따랐다:
#   왼쪽 위 제목 / 오른쪽 위 날짜 숫자 / 오늘 칸 강조 / 점 + 제목으로 적는 일정 /
#   일정이 많은 주만 칸이 높아짐 / 오른쪽 아래 이전·다음·오늘 버튼
# 색은 themes/campus.qss 의 "Home calendar".
#
# ///////////////////////////////////////////////////////////////

import calendar
from datetime import date

from PySide6.QtCore import Qt
from PySide6.QtGui import QDesktopServices, QIcon
from PySide6.QtWidgets import QFrame, QGridLayout, QHBoxLayout, QVBoxLayout

from .memo import day_text
from .notice_source import notice_id, parse_date
from .notice_widgets import ClickFrame, ElidedLabel, button, label, meta_text, notice_url

WEEKDAYS = ["일", "월", "화", "수", "목", "금", "토"]   # 메모 화면의 달력처럼 일요일부터
DAY_COLORS = {0: "sun", 6: "sat"}                       # 칸 번호 → QSS 의 [day="..."]
MAX_EVENTS = 3          # 한 칸에 보여 줄 일정 수. 넘치면 마지막 줄이 "+N개 더"
CELL_MIN_HEIGHT = 46    # 일정이 없는 주의 칸 높이. 일정이 있는 주는 그만큼 높아진다
LEGEND = (("memo", "메모"), ("deadline", "추천 공고 마감"), ("saved", "저장한 공고 마감"))
ICONS = ":/icons/images/icons/"


def collect_events(state):
    """{날짜(date): [일정]}. 한 날짜 안에서는 메모 → 저장한 공고 마감 → 추천 공고 마감 순서.
    일정: {"kind": "memo" | "saved" | "deadline", "title": 글, "item": 공고(공고일 때만)}"""
    events = {}
    for day_str, text in state.memos.items():
        day = parse_date(day_str)
        first_line = next((line.strip() for line in text.splitlines() if line.strip()), "")
        if day and first_line:
            events.setdefault(day, []).append({"kind": "memo", "title": first_line})
    listed = set()
    for kind, items in (("saved", state.bookmarks), ("deadline", state.active_notices())):
        for item in items:
            day = parse_date(item.get("deadline"))
            if day and notice_id(item) not in listed:   # 저장한 공고가 추천에도 있으면 한 번만
                listed.add(notice_id(item))
                events.setdefault(day, []).append(
                    {"kind": kind, "title": str(item.get("title") or "(제목 없음)"), "item": item})
    return events


def _dot(kind):
    dot = QFrame()
    dot.setObjectName("calDot")
    dot.setProperty("kind", kind)
    dot.setFixedSize(8, 8)
    return dot


class MonthCalendar(QFrame):
    def __init__(self, state, open_memo):
        """open_memo(day): 그 날짜("YYYY-MM-DD")의 메모장 열기"""
        super().__init__()
        self.setObjectName("calBox")
        self.state = state
        self.open_memo = open_memo
        self._today = date.today()
        self._month = self._today.replace(day=1)   # 지금 보여 주는 달의 1일
        self._cells = []

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(10)
        self.title = label("", "calTitle")
        layout.addWidget(self.title)

        # 칸 사이의 1px 틈으로 바탕색이 보여 선이 된다
        grid_box = QFrame()
        grid_box.setObjectName("calGrid")
        self.grid = QGridLayout(grid_box)
        self.grid.setContentsMargins(1, 1, 1, 1)
        self.grid.setSpacing(1)
        for column, name in enumerate(WEEKDAYS):
            head = label(name, "calWeekday")
            head.setProperty("day", DAY_COLORS.get(column, ""))
            head.setAlignment(Qt.AlignCenter)
            self.grid.addWidget(head, 0, column)
            self.grid.setColumnStretch(column, 1)
        layout.addWidget(grid_box)

        footer = QHBoxLayout()
        footer.setSpacing(6)
        for kind, name in LEGEND:
            footer.addWidget(_dot(kind), 0, Qt.AlignVCenter)
            footer.addWidget(label(name, "calLegend"))
            footer.addSpacing(8)
        footer.addStretch(1)
        arrows = QHBoxLayout()   # 이전·다음은 한 덩어리로 붙인다
        arrows.setSpacing(1)
        for side, icon, tip, step in (("left", "cil-chevron-left.png", "이전 달", -1),
                                      ("right", "cil-chevron-right.png", "다음 달", 1)):
            arrow = button("", "calNav", lambda step=step: self._move(step), 30)
            arrow.setProperty("side", side)
            arrow.setIcon(QIcon(ICONS + icon))
            arrow.setToolTip(tip)
            arrows.addWidget(arrow)
        footer.addLayout(arrows)
        self.today_button = button("오늘", "calNav", self._go_today, 30)
        footer.addWidget(self.today_button)
        layout.addLayout(footer)

        state.memos_changed.connect(self.render)
        state.bookmarks_changed.connect(self.render)
        state.notices_changed.connect(self.render)
        self.render()

    # 달 바꾸기
    # ///////////////////////////////////////////////////////////////
    def _move(self, months):
        index = self._month.year * 12 + self._month.month - 1 + months
        if 12 <= index < 9999 * 12:   # date 가 다룰 수 있는 연도 안에서만
            self._month = date(index // 12, index % 12 + 1, 1)
            self.render()

    def _go_today(self):
        self._month = date.today().replace(day=1)
        self.render()

    def refresh_if_new_day(self):
        """날짜가 넘어갔으면 '오늘' 칸을 옮긴다. 이번 달을 보고 있었다면 새 달로 따라간다."""
        today = date.today()
        if today != self._today:
            if self._month == self._today.replace(day=1):
                self._month = today.replace(day=1)
            self.render()

    # 그리기
    # ///////////////////////////////////////////////////////////////
    def render(self):
        for cell in self._cells:
            self.grid.removeWidget(cell)
            cell.deleteLater()
        self._cells = []
        self._today = date.today()
        month = self._month
        self.title.setText(f"{month.year}년 {month.month}월")
        self.today_button.setEnabled(month != self._today.replace(day=1))
        events = collect_events(self.state)
        weeks = calendar.Calendar(firstweekday=calendar.SUNDAY).monthdatescalendar(month.year, month.month)
        for row, week in enumerate(weeks, start=1):
            for column, day in enumerate(week):
                cell = self._cell(day, column, events.get(day, []))
                self.grid.addWidget(cell, row, column)
                self._cells.append(cell)

    def _cell(self, day, column, events):
        day_str = day.isoformat()
        cell = ClickFrame(lambda: self.open_memo(day_str))
        cell.setObjectName("calCell")
        cell.setProperty("today", day == self._today)
        cell.setProperty("other", day.month != self._month.month)   # 앞뒤 달의 날짜
        cell.setMinimumHeight(CELL_MIN_HEIGHT)
        cell.setToolTip(f"{day_text(day)} · 눌러서 메모 쓰기")
        layout = QVBoxLayout(cell)
        layout.setContentsMargins(4, 3, 4, 4)
        layout.setSpacing(1)
        number = label(str(day.day), "calDay")
        number.setProperty("day", DAY_COLORS.get(column, ""))
        number.setAlignment(Qt.AlignRight)
        layout.addWidget(number)
        shown = events if len(events) <= MAX_EVENTS else events[:MAX_EVENTS - 1]
        for event in shown:
            layout.addWidget(self._event_row(day_str, event))
        if len(events) > len(shown):
            more = label(f"+{len(events) - len(shown)}개 더", "calMore")
            more.setToolTip("\n".join(e["title"] for e in events))
            layout.addWidget(more)
        layout.addStretch(1)
        return cell

    def _event_row(self, day_str, event):
        """일정 한 줄: 색 점 + 제목"""
        item = event.get("item")
        url = notice_url(item) if item else None
        if url:
            on_click = lambda: QDesktopServices.openUrl(url)
            tip = f"{event['title']}\n{meta_text(item)}\n눌러서 원문 보기"
        else:   # 메모, 또는 원문 주소가 없는 공고: 날짜 칸을 누른 것과 같다
            on_click = lambda: self.open_memo(day_str)
            tip = f"{event['title']}\n{meta_text(item)}" if item else f"메모 · {event['title']}"
        row = ClickFrame(on_click)
        row.setObjectName("calEvent")
        row.setToolTip(tip)
        layout = QHBoxLayout(row)
        layout.setContentsMargins(3, 1, 3, 1)
        layout.setSpacing(5)
        layout.addWidget(_dot(event["kind"]), 0, Qt.AlignVCenter)
        layout.addWidget(ElidedLabel(event["title"], "calEventText"), 1)
        return row
