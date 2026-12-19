# ///////////////////////////////////////////////////////////////
#
# 홈 화면 주간 시간표 (한 주 보기)
#   위에 요일과 날짜, 왼쪽에 시각, 수업은 시작·종료 시각에 맞춘 네모로 그린다.
#   오늘 날짜는 동그라미로, 지금 시각은 빨간 선으로 표시한다.
#   월~금은 늘 보이고, 토·일은 수업이 있거나 오늘이 그 요일이면 그 요일까지 늘어난다.
#   시각도 9시~18시가 기본이고, 더 이르거나 늦은 수업이 있으면 그만큼 늘어난다.
#   수업에 마우스를 올리면 자세한 내용이 나오고, 누르면 시간표 화면으로 간다.
#
# 격자와 수업을 한 위젯이 직접 그린다(QPainter). 색은 modules/theme.py 의 week_colors().
# 홈 화면의 카드(#homeCard) 본문에 놓인다. 제 테두리는 없고 카드의 테두리까지 꽉 채워 그린다.
#
# ///////////////////////////////////////////////////////////////

from datetime import datetime, timedelta

from PySide6.QtCore import QEvent, QPointF, QRect, QRectF, QSize, Qt
from PySide6.QtGui import QFont, QFontMetricsF, QPainter, QPainterPath, QPen, QTextLayout, QTextOption
from PySide6.QtWidgets import QSizePolicy, QToolTip, QWidget

from .app_state import DAYS
from .theme import card_radius, week_colors
from .timetable import class_time

FIRST_HOUR, LAST_HOUR = 9, 18   # 수업이 없어도 보여 주는 시각
WEEKDAYS = 5                    # 월~금
AXIS_WIDTH = 40                 # 왼쪽 시각 칸의 너비
HEADER_HEIGHT = 34              # 요일 줄의 높이
HOUR_HEIGHT = 48                # 한 시간의 높이. 75분 수업에 글이 세 줄 들어가는 높이
LEFT = AXIS_WIDTH               # 첫 요일 칸이 시작하는 x
TOP = HEADER_HEIGHT             # 첫 시각 줄의 y
TODAY_CIRCLE = 22               # 오늘 날짜를 두르는 동그라미의 지름
MIN_COLUMN_WIDTH = 30
EMPTY_TEXT = "시간표를 추가하면 이번 주 수업이 여기에 보여요."
OPEN_TIP = "눌러서 시간표 편집"


def minutes(text):
    """ "09:30" → 570 (자정부터 센 분). 읽을 수 없으면 None"""
    try:
        hour, minute = (int(part) for part in str(text).split(":"))
    except ValueError:
        return None
    total = hour * 60 + minute
    return total if 0 <= minute < 60 and 0 <= total <= 24 * 60 else None


def week_blocks(timetable):
    """시간표 → 그릴 수업 목록 (요일, 시작 시각 순서). 요일이나 시각을 읽을 수 없는 수업은 뺀다.
    수업: {"entry": 시간표의 수업, "day": 0(월)~6(일), "start"·"end": 분, "lane": 몇 번째 줄, "lanes": 줄 수}
    같은 요일에 시간이 겹치는 수업은 칸을 lanes 로 나눠 나란히 놓는다."""
    blocks = []
    for entry in timetable:
        day, start, end = entry.get("day"), minutes(entry.get("start")), minutes(entry.get("end"))
        if type(day) is int and 0 <= day < len(DAYS) and start is not None and end is not None and start < end:
            blocks.append({"entry": entry, "day": day, "start": start, "end": end, "lane": 0, "lanes": 1})
    blocks.sort(key=lambda b: (b["day"], b["start"], b["end"]))

    group, lane_ends = [], []   # 서로 겹치는 수업 묶음, 그 묶음의 줄마다 마지막 수업이 끝나는 시각
    for block in blocks + [None]:
        if group and (block is None or block["day"] != group[0]["day"] or block["start"] >= max(lane_ends)):
            for member in group:
                member["lanes"] = len(lane_ends)
            group, lane_ends = [], []
        if block is None:
            break
        lane = next((i for i, end in enumerate(lane_ends) if end <= block["start"]), len(lane_ends))
        lane_ends[lane:lane + 1] = [block["end"]]
        block["lane"] = lane
        group.append(block)
    return blocks


def wrap_text(text, font, width):
    """글을 너비에 맞춰 여러 줄로 나눈다 (한글은 글자 단위로도 나뉜다)"""
    layout = QTextLayout(text, font)
    option = QTextOption()
    option.setWrapMode(QTextOption.WrapAtWordBoundaryOrAnywhere)
    layout.setTextOption(option)
    data = text.encode("utf-16-le")   # QTextLayout 의 위치는 UTF-16 단위
    rows = []
    layout.beginLayout()
    while True:
        line = layout.createLine()
        if not line.isValid():
            break
        line.setLineWidth(width)
        start, length = line.textStart(), line.textLength()
        rows.append(data[2 * start:2 * (start + length)].decode("utf-16-le", "replace"))
    layout.endLayout()
    return rows


class WeekTimetable(QWidget):
    def __init__(self, state, on_open):
        """on_open(): 시간표 화면 열기"""
        super().__init__()
        self.state = state
        self.on_open = on_open
        self.colors = week_colors()
        self._hover = None   # 마우스가 올라가 있는 수업
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setCursor(Qt.PointingHandCursor)
        self.setMouseTracking(True)
        state.timetable_changed.connect(self.render)
        self.render()

    # 무엇을 그릴지
    # ///////////////////////////////////////////////////////////////
    def render(self):
        """시간표나 날짜가 바뀌었을 때: 그릴 수업과, 보여 줄 시각·요일 범위를 다시 정한다"""
        self._today = datetime.now().date()
        self._blocks = week_blocks(self.state.timetable)
        self._first = min([FIRST_HOUR] + [b["start"] // 60 for b in self._blocks])
        self._last = max([LAST_HOUR] + [(b["end"] + 59) // 60 for b in self._blocks])
        self._days = max([WEEKDAYS, self._today.weekday() + 1] + [b["day"] + 1 for b in self._blocks])
        self._hover = None
        self.updateGeometry()
        self.update()

    def refresh_clock(self):
        """1분마다: 지금 시각 선을 옮긴다. 날짜가 넘어갔으면 요일 줄의 날짜와 오늘 표시도 바꾼다."""
        if datetime.now().date() != self._today:
            self.render()
        else:
            self.update()

    # 크기와 자리
    # ///////////////////////////////////////////////////////////////
    def sizeHint(self):
        return QSize(LEFT + self._days * 70, TOP + (self._last - self._first) * HOUR_HEIGHT)

    def minimumSizeHint(self):
        return QSize(LEFT + self._days * MIN_COLUMN_WIDTH, self.sizeHint().height())

    def _column_width(self):
        return max(1.0, (self.width() - LEFT) / self._days)

    def _y(self, minute):
        return TOP + (minute - self._first * 60) * HOUR_HEIGHT / 60

    def _block_rect(self, block):
        """수업 네모. 격자 선과 1px 씩 떨어진다."""
        lane_width = self._column_width() / block["lanes"]
        x = LEFT + block["day"] * self._column_width() + block["lane"] * lane_width
        y = self._y(block["start"])
        return QRectF(x + 2, y + 1, max(lane_width - 3, 2), max(self._y(block["end"]) - y - 2, 10))

    def _block_at(self, pos):
        point = QPointF(pos)
        return next((b for b in reversed(self._blocks) if self._block_rect(b).contains(point)), None)

    # 마우스
    # ///////////////////////////////////////////////////////////////
    def event(self, event):
        if event.type() == QEvent.ToolTip:
            block = self._block_at(event.pos())
            if block:
                QToolTip.showText(event.globalPos(), self._tip(block), self, self._block_rect(block).toAlignedRect())
            else:
                QToolTip.showText(event.globalPos(), OPEN_TIP, self, QRect())
            return True
        return super().event(event)

    @staticmethod
    def _tip(block):
        entry = block["entry"]
        lines = [str(entry.get("name") or "(이름 없음)"), f"{DAYS[block['day']]}요일 {class_time(entry)}"]
        if entry.get("room"):
            lines.append(str(entry["room"]))
        return "\n".join(lines + [OPEN_TIP])

    def mouseMoveEvent(self, event):
        self._set_hover(self._block_at(event.position()))

    def leaveEvent(self, _event):
        self._set_hover(None)

    def _set_hover(self, block):
        if block is not self._hover:
            self._hover = block
            self.update()

    def mousePressEvent(self, event):
        event.accept()  # 창 끌기(메인 창의 mousePressEvent)로 넘어가지 않게

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self.rect().contains(event.position().toPoint()):
            self.on_open()

    # 그리기
    # ///////////////////////////////////////////////////////////////
    def paintEvent(self, _event):
        p = QPainter(self)
        c = self.colors
        width, height = self.width(), self.height()
        column = self._column_width()
        hours = self._last - self._first
        small = QFont(self.font())      # 글꼴 종류는 앱 스타일을 따르고 크기만 줄인다
        small.setPointSizeF(8)
        normal = QFont(self.font())
        normal.setPointSizeF(9)
        strong = QFont(normal)
        strong.setWeight(QFont.DemiBold)

        # 카드의 아래쪽 둥근 모서리 밖으로는 아무것도 나가지 않게 자른다 (위쪽은 카드의 제목 줄과 맞닿아 각지다)
        radius = card_radius() - 1   # 카드 테두리(1px) 안쪽의 모서리
        box = QPainterPath()
        box.setFillRule(Qt.WindingFill)
        box.addRect(QRectF(0, 0, width, height - radius))
        box.addRoundedRect(QRectF(0, height - 2 * radius, width, 2 * radius), radius, radius)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillPath(box, c["background"])
        p.setClipPath(box)

        # 격자: 정시는 실선, 30분은 점선, 요일 사이는 세로선
        p.setRenderHint(QPainter.Antialiasing, False)
        for hour in range(hours):
            y = TOP + hour * HOUR_HEIGHT
            p.setPen(QPen(c["line"], 1))
            p.drawLine(LEFT if hour else 0, y, width, y)   # 맨 윗줄은 요일 줄의 밑줄
            p.setPen(QPen(c["half"], 1, Qt.DotLine))
            p.drawLine(LEFT, y + HOUR_HEIGHT // 2, width, y + HOUR_HEIGHT // 2)
        p.setPen(QPen(c["line"], 1))
        for day in range(self._days):
            x = round(LEFT + day * column)
            p.drawLine(x, 0, x, height)
        p.setRenderHint(QPainter.Antialiasing)

        # 왼쪽 시각
        p.setFont(small)
        p.setPen(c["muted"])
        for hour in range(hours):
            p.drawText(QRectF(0, TOP + hour * HOUR_HEIGHT + 3, LEFT - 6, HOUR_HEIGHT),
                       Qt.AlignRight | Qt.AlignTop, f"{self._first + hour}시")

        self._paint_header(p, column, normal, strong)
        for block in self._blocks:
            self._paint_block(p, block, strong, small)
        if not self._blocks:
            self._paint_empty(p, QRectF(LEFT, TOP, width - LEFT, hours * HOUR_HEIGHT), normal)
        self._paint_now(p, column)

    def _paint_header(self, p, column, normal, strong):
        """요일과 이번 주의 날짜. 오늘 날짜는 동그라미 안에 쓴다."""
        c = self.colors
        metrics = QFontMetricsF(normal)
        monday = self._today - timedelta(days=self._today.weekday())
        for index in range(self._days):
            day = monday + timedelta(days=index)
            today = day == self._today
            name, number = DAYS[index], str(day.day)
            name_color = c["sunday"] if index == 6 else c["saturday"] if index == 5 else c["muted"]
            name_width = metrics.horizontalAdvance(name)
            number_width = TODAY_CIRCLE if today else metrics.horizontalAdvance(number)
            total = name_width + 5 + number_width
            x = LEFT + index * column
            if total > column - 4:   # 칸이 좁으면 요일만 쓴다
                p.setFont(strong if today else normal)
                p.setPen(c["today"] if today else name_color)
                p.drawText(QRectF(x, 0, column, HEADER_HEIGHT), Qt.AlignCenter, name)
                continue
            x += (column - total) / 2
            p.setFont(normal)
            p.setPen(name_color)
            p.drawText(QRectF(x, 0, name_width, HEADER_HEIGHT), Qt.AlignLeft | Qt.AlignVCenter, name)
            number_box = QRectF(x + name_width + 5, (HEADER_HEIGHT - TODAY_CIRCLE) / 2, number_width, TODAY_CIRCLE)
            p.setPen(c["text"])
            if today:
                p.setPen(Qt.NoPen)
                p.setBrush(c["today"])
                p.drawEllipse(number_box)
                p.setFont(strong)
                p.setPen(c["today_text"])
            p.drawText(number_box, Qt.AlignCenter, number)

    def _paint_block(self, p, block, name_font, sub_font):
        """수업 네모: 과목명(두 줄까지) → 강의실 → 시간. 네모가 낮으면 들어가는 만큼만 쓴다."""
        c = self.colors
        rect = self._block_rect(block)
        p.setPen(Qt.NoPen)
        p.setBrush(c["block_hover"] if block is self._hover else c["block"])
        p.drawRoundedRect(rect, 5, 5)

        entry = block["entry"]
        name = str(entry.get("name") or "").strip() or "(이름 없음)"
        extras = [text for text in (str(entry.get("room") or "").strip(), class_time(entry)) if text]
        inner = rect.adjusted(5, 3, -5, -3)
        if inner.width() < 6:
            return
        metrics = QFontMetricsF(name_font)
        line_height = metrics.height()
        count = max(1, int(inner.height() // line_height))
        name_rows = wrap_text(name, name_font, inner.width())
        keep = min(len(name_rows), 2 if count >= 3 else 1)
        shown = name_rows[:keep]
        if len(name_rows) > keep:   # 이름이 잘렸으면 마지막 줄 끝을 … 로
            shown[-1] = metrics.elidedText("".join(name_rows[keep - 1:]), Qt.ElideRight, inner.width())
        rows = [(text, name_font, c["block_text"]) for text in shown]
        rows += [(QFontMetricsF(sub_font).elidedText(text, Qt.ElideRight, inner.width()), sub_font, c["block_sub"])
                 for text in extras[:count - len(shown)]]

        p.save()
        p.setClipRect(rect)
        y = inner.top() if inner.height() >= line_height else rect.top() + (rect.height() - line_height) / 2
        for text, font, color in rows:
            p.setFont(font)
            p.setPen(color)
            p.drawText(QRectF(inner.left(), y, inner.width(), line_height), Qt.AlignLeft | Qt.AlignVCenter, text)
            y += line_height
        p.restore()

    def _paint_empty(self, p, area, font):
        """수업이 하나도 없을 때의 안내 글"""
        flags = Qt.AlignCenter | Qt.TextWordWrap
        p.setFont(font)
        text_box = p.boundingRect(area.adjusted(12, 0, -12, 0), flags, EMPTY_TEXT)
        p.fillRect(text_box.adjusted(-8, -6, 8, 6), self.colors["background"])   # 글 뒤의 격자 선을 가린다
        p.setPen(self.colors["muted"])
        p.drawText(text_box, flags, EMPTY_TEXT)

    def _paint_now(self, p, column):
        """지금 시각: 오늘 칸에 빨간 선, 왼쪽 끝에 점"""
        now = datetime.now()
        minute = now.hour * 60 + now.minute
        day = now.weekday()
        if now.date() != self._today or day >= self._days or not self._first * 60 <= minute <= self._last * 60:
            return
        x, y = LEFT + day * column, self._y(minute)
        p.setPen(QPen(self.colors["now"], 1.5))
        p.drawLine(QPointF(x, y), QPointF(x + column, y))
        p.setPen(Qt.NoPen)
        p.setBrush(self.colors["now"])
        p.drawEllipse(QPointF(x, y), 4, 4)
