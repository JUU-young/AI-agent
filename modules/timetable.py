# ///////////////////////////////////////////////////////////////
#
# 시간표 페이지: 수업 추가 / 요일별 목록 / 삭제
# 홈 화면에는 오늘 수업(home.py)과 이번 주 시간표(home_week.py)가 보인다.
#
# ///////////////////////////////////////////////////////////////

from PySide6.QtCore import QTime, Qt
from PySide6.QtWidgets import (
    QAbstractSpinBox, QComboBox, QFrame, QGridLayout, QHBoxLayout, QLineEdit,
    QTimeEdit, QVBoxLayout, QWidget,
)

from .app_state import DAYS
from .notice_widgets import button, clear_layout, label, set_level
from .recommend import make_menu_button, page_scroll


def class_time(entry):
    return f"{entry.get('start', '')}–{entry.get('end', '')}"


class TimetableFeature:
    def __init__(self, ui, state):
        self.ui = ui
        self.state = state
        self.btn_timetable = make_menu_button(ui, "btn_timetable", "시간표", "cil-calendar-check.png")
        self.page = self._build_page()
        self._render()
        state.timetable_changed.connect(self._render)

    def _build_page(self):
        page = QWidget()
        page.setObjectName("ttPage")
        outer = QVBoxLayout(page)
        outer.setContentsMargins(20, 20, 20, 20)
        outer.setSpacing(12)

        outer.addWidget(label("시간표", "recPageTitle"))
        outer.addWidget(label("수업을 추가하면 홈 화면에 오늘 수업과 이번 주 시간표가 표시돼요.", "recPageSubtitle", wrap=True))

        # ADD FORM
        section = QFrame()
        section.setObjectName("recSection")
        form = QGridLayout(section)
        form.setContentsMargins(18, 16, 18, 16)
        form.setHorizontalSpacing(12)
        form.setVerticalSpacing(8)

        self.name_input = QLineEdit()
        self.name_input.setPlaceholderText("예: 자료구조")
        self.day_input = QComboBox()
        self.day_input.addItems([f"{d}요일" for d in DAYS])
        self.start_input = self._time_edit(QTime(9, 0))
        self.end_input = self._time_edit(QTime(10, 15))
        self.room_input = QLineEdit()
        self.room_input.setPlaceholderText("예: 공학관 301")
        self.name_input.returnPressed.connect(self._add)
        self.room_input.returnPressed.connect(self._add)

        fields = [("과목명", self.name_input, 3), ("요일", self.day_input, 1),
                  ("시작", self.start_input, 1), ("종료", self.end_input, 1), ("강의실", self.room_input, 2)]
        for col, (title, widget, stretch) in enumerate(fields):
            widget.setMinimumHeight(32)
            form.addWidget(label(title, "recFieldLabel"), 0, col)
            form.addWidget(widget, 1, col)
            form.setColumnStretch(col, stretch)

        self.add_button = button("추가", "recPrimaryButton", self._add, 32)
        self.add_button.setMinimumWidth(90)
        form.addWidget(self.add_button, 1, len(fields))
        self.form_status = label("", "recStatus")
        form.addWidget(self.form_status, 2, 0, 1, len(fields) + 1)
        outer.addWidget(section)

        # LIST
        scroll, body = page_scroll("ttScroll")
        self.list_layout = QVBoxLayout()
        self.list_layout.setSpacing(8)
        body.addLayout(self.list_layout)
        body.addStretch(1)
        outer.addWidget(scroll, 1)
        return page

    @staticmethod
    def _time_edit(default):
        w = QTimeEdit(default)
        w.setDisplayFormat("HH:mm")
        w.setButtonSymbols(QAbstractSpinBox.NoButtons)
        w.setAlignment(Qt.AlignCenter)
        return w

    def _add(self):
        name = self.name_input.text().strip()
        day = self.day_input.currentIndex()
        start = self.start_input.time().toString("HH:mm")
        end = self.end_input.time().toString("HH:mm")
        if not name:
            return self._status("과목명을 입력해 주세요.", "error")
        if end <= start:
            return self._status("종료 시간이 시작 시간보다 늦어야 해요.", "error")
        for c in self.state.classes_on(day):
            if start < c.get("end", "") and c.get("start", "") < end:
                return self._status(f"{DAYS[day]}요일 '{c.get('name')}' ({class_time(c)}) 수업과 시간이 겹쳐요.", "error")

        error = self.state.add_class({
            "name": name, "day": day, "start": start, "end": end,
            "room": self.room_input.text().strip(),
        })
        self._status(error or f"{DAYS[day]}요일 {start} '{name}' 수업을 추가했어요.", "error" if error else "")
        self.name_input.clear()
        self.room_input.clear()
        self.name_input.setFocus()

    def _status(self, text, level):
        set_level(self.form_status, level)
        self.form_status.setText(text)

    def _render(self):
        clear_layout(self.list_layout)
        if not self.state.timetable:
            empty = label("아직 추가한 수업이 없어요.\n위에서 과목명, 요일, 시간을 입력하고 [추가]를 눌러 주세요.",
                          "recEmpty", wrap=True)
            empty.setAlignment(Qt.AlignCenter)
            empty.setMinimumHeight(120)
            self.list_layout.addWidget(empty)
            return
        for day, day_name in enumerate(DAYS):
            classes = self.state.classes_on(day)
            if not classes:
                continue
            self.list_layout.addWidget(label(f"{day_name}요일", "ttDayHeader"))
            for entry in classes:
                self.list_layout.addWidget(self._row(entry))

    def _row(self, entry):
        row = QFrame()
        row.setObjectName("homeRow")
        layout = QHBoxLayout(row)
        layout.setContentsMargins(12, 8, 8, 8)
        layout.setSpacing(12)
        layout.addWidget(label(class_time(entry), "ttTime"))
        layout.addWidget(label(entry.get("name", ""), "homeRowTitle"), 1)
        layout.addWidget(label(entry.get("room", ""), "homeRowSub"))
        layout.addWidget(button("삭제", "ttDeleteButton", lambda e=entry: self.state.remove_class(e)))
        return row
