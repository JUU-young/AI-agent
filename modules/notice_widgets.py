# ///////////////////////////////////////////////////////////////
#
# 공고 카드·행, 배지, 저장(★) 버튼 등 여러 화면이 같이 쓰는 위젯
#
# ///////////////////////////////////////////////////////////////

from PySide6.QtCore import QSize, QUrl, Qt
from PySide6.QtGui import QCursor, QDesktopServices, QPainter
from PySide6.QtWidgets import (
    QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout,
)

from .notice_source import days_left, exclusion_reason, notice_id, parse_date


def label(text, name=None, wrap=False):
    w = QLabel(text)
    # 공고 제목, 모델 답변 등 밖에서 온 글이 HTML 로 해석되지 않게 항상 글자 그대로 보여 준다
    w.setTextFormat(Qt.PlainText)
    if name:
        w.setObjectName(name)
    w.setWordWrap(wrap)
    return w


def button(text, name, on_click=None, min_height=30):
    b = QPushButton(text)
    b.setObjectName(name)
    b.setCursor(QCursor(Qt.PointingHandCursor))
    b.setMinimumHeight(min_height)
    if on_click:
        b.clicked.connect(lambda _=False: on_click())
    return b


class ElidedLabel(QLabel):
    """칸이 좁으면 글 끝을 … 로 줄여 그린다. 긴 글이 칸을 넓히지 않는다."""

    def __init__(self, text, name, align=Qt.AlignLeft):
        super().__init__(text)
        self.setObjectName(name)
        self.setTextFormat(Qt.PlainText)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self._align = align

    def sizeHint(self):
        self.ensurePolished()   # 글꼴은 QSS 가 정한다
        return QSize(0, self.fontMetrics().height())

    def minimumSizeHint(self):
        return self.sizeHint()

    def paintEvent(self, _event):
        painter = QPainter(self)
        text = self.fontMetrics().elidedText(self.text(), Qt.ElideRight, self.width())
        painter.drawText(self.rect(), self._align | Qt.AlignVCenter, text)


class ClickFrame(QFrame):
    """누르면 on_click() 을 부르는 칸 (메모 한 줄, 달력의 날짜 칸 등)"""

    def __init__(self, on_click):
        super().__init__()
        self._on_click = on_click
        self.setCursor(QCursor(Qt.PointingHandCursor))

    def mousePressEvent(self, event):
        event.accept()  # 창 끌기(메인 창의 mousePressEvent)로 넘어가지 않게

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self.rect().contains(event.position().toPoint()):
            self._on_click()


def clear_layout(layout):
    while layout.count():
        item = layout.takeAt(0)
        if item.widget():
            item.widget().deleteLater()
        elif item.layout():
            clear_layout(item.layout())


def repolish(widget):
    widget.style().unpolish(widget)
    widget.style().polish(widget)


def set_level(widget, level):
    """QSS 의 [level="..."] 선택자용 속성을 바꾸고 다시 칠한다."""
    widget.setProperty("level", level)
    repolish(widget)


# BADGE
# ///////////////////////////////////////////////////////////////
def source_text(source):
    """지금 보이는 공고가 어디서 왔는지 한 줄로. source 는 notice_source.load 의 출처 설명."""
    if not source:
        return ""
    if source.get("kind") == "kit":
        text = f"키트가 수집한 실제 공고 {source.get('count')}건 · 목록을 만든 날 {source.get('built')}"
        if source.get("old"):
            text += f" · 오래된 공고 {source['old']}건은 뺐어요"
        return text
    return f"예시 공고 {source.get('count')}건을 보여 드리고 있어요. 실제 공고가 아닙니다. ({source.get('reason')})"


def badge_info(days):
    """(배지 글자, QSS level)"""
    if days is None:
        return "마감일 미정", "unknown"
    if days < 0:
        return "마감", "expired"
    if days == 0:
        return "D-DAY", "urgent"
    if days <= 3:
        return f"D-{days}", "urgent"
    if days <= 7:
        return f"D-{days}", "soon"
    return f"D-{days}", "normal"


def badge(item):
    text, level = badge_info(days_left(item))
    w = label(text, "recBadge")
    w.setProperty("level", level)
    w.setAlignment(Qt.AlignCenter)
    return w


def meta_text(item):
    parts = []
    if item.get("organizer"):
        parts.append(item["organizer"])
    parts.append(f"마감 {item['deadline']}" if parse_date(item.get("deadline")) else "마감일 미정")
    return "  ·  ".join(parts)


# LINKS / BOOKMARK
# ///////////////////////////////////////////////////////////////
def notice_url(item):
    url = QUrl(str(item.get("url") or ""))
    return url if url.isValid() and url.scheme() in ("http", "https") else None


def open_button(item, text="원문 보기"):
    b = button(text, "recLinkButton")
    url = notice_url(item)
    if url:
        b.setToolTip(url.toString())
        b.clicked.connect(lambda _=False, u=url: QDesktopServices.openUrl(u))
    else:
        b.setEnabled(False)
        b.setToolTip("원문 주소가 없어요")
    return b


def star_button(state, item):
    """저장(북마크) 토글. 같은 공고의 별은 어느 화면에 있든 sync_stars 로 맞춰진다."""
    b = QPushButton()
    b.setObjectName("recStar")
    b.setCheckable(True)
    b.setCursor(QCursor(Qt.PointingHandCursor))
    b.setFixedSize(30, 30)
    b.setProperty("noticeId", notice_id(item))
    _paint_star(b, state.is_bookmarked(item))
    b.clicked.connect(lambda checked: state.set_bookmarked(item, checked))
    return b


def _paint_star(b, on):
    b.setChecked(on)
    b.setText("★" if on else "☆")
    b.setToolTip("저장 취소" if on else "저장하기")


def sync_stars(root, state):
    saved = {notice_id(b) for b in state.bookmarks}
    for b in root.findChildren(QPushButton, "recStar"):
        _paint_star(b, b.property("noticeId") in saved)


# CARDS
# ///////////////////////////////////////////////////////////////
FIT_LEVELS = {"높음": "high", "보통": "mid", "낮음": "low"}
FACT_FIELDS = (("eligibility", "대상"), ("schedule", "일정"), ("benefit", "혜택"))


def why_box(rec):
    """추천 이유 / 확인할 점 / 다음 할 일. 보여 줄 내용이 없으면 None."""
    rows = [(name, rec.get(key)) for key, name in
            (("reason", "추천 이유"), ("hurdle", "확인할 점"), ("next", "다음 할 일")) if rec.get(key)]
    if not rows:
        return None
    box = QFrame()
    box.setObjectName("recWhy")
    grid = QGridLayout(box)
    grid.setContentsMargins(12, 10, 12, 10)
    grid.setHorizontalSpacing(14)
    grid.setVerticalSpacing(6)
    for row, (name, text) in enumerate(rows):
        grid.addWidget(label(name, "recWhyLabel"), row, 0, Qt.AlignTop)
        grid.addWidget(label(str(text), "recWhyText", wrap=True), row, 1)
    grid.setColumnStretch(1, 1)
    return box


def notice_card(state, item):
    """추천 결과 페이지의 큰 카드: 제목, 적합도·마감 배지, 주최·마감일, 한 줄 요약,
    추천 이유(item["rec"]), 대상·일정·혜택, 저장, 원문 보기.
    제외된 공고(마감 지남, item["skip_why"])는 흐리게 그리고 제외한 이유를 적는다."""
    excluded_why = exclusion_reason(item)
    rec = item.get("rec") if not excluded_why else None
    card = QFrame()
    card.setObjectName("recCard")
    card.setProperty("expired", bool(excluded_why))
    card.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Maximum)
    layout = QVBoxLayout(card)
    layout.setContentsMargins(16, 14, 16, 14)
    layout.setSpacing(6)

    top = QHBoxLayout()
    top.setSpacing(8)
    top.addWidget(label(item.get("title") or "(제목 없음)", "recCardTitle", wrap=True), 1)
    if rec and rec.get("fit"):
        fit = label(f"적합도 {rec['fit']}", "recFit")
        fit.setProperty("level", FIT_LEVELS.get(rec["fit"], "mid"))
        fit.setAlignment(Qt.AlignCenter)
        top.addWidget(fit, 0, Qt.AlignTop)
    top.addWidget(badge(item), 0, Qt.AlignTop)
    layout.addLayout(top)
    layout.addWidget(label(meta_text(item), "recCardMeta", wrap=True))
    if item.get("summary"):
        layout.addWidget(label(item["summary"], "recCardSummary", wrap=True))
    if rec:
        box = why_box(rec)
        if box:
            layout.addWidget(box)
        # 모델의 설명을 공고에 적힌 사실과 견주어 볼 수 있게 같이 보여 준다
        facts = "   ·   ".join(f"{name}: {item[key]}" for key, name in FACT_FIELDS if item.get(key))
        if facts:
            layout.addWidget(label(facts, "recCardFacts", wrap=True))
    if excluded_why:
        layout.addWidget(label(f"제외한 이유: {excluded_why}", "recSkipWhy", wrap=True))

    bottom = QHBoxLayout()
    bottom.addStretch(1)
    bottom.addWidget(star_button(state, item))
    bottom.addWidget(open_button(item))
    layout.addLayout(bottom)
    return card


def deadline_card(state, item):
    """홈 '마감 임박' 카드 안의 한 칸: 큰 배지가 먼저 보이는 세로형. 칸이 높으면 원문 버튼이 아래에 붙는다."""
    card = QFrame()
    card.setObjectName("homeUrgentCard")
    card.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
    layout = QVBoxLayout(card)
    layout.setContentsMargins(16, 14, 16, 14)
    layout.setSpacing(6)

    top = QHBoxLayout()
    big = badge(item)
    big.setObjectName("recBadge")
    big.setProperty("size", "big")
    top.addWidget(big, 0, Qt.AlignLeft)
    top.addStretch(1)
    top.addWidget(star_button(state, item))
    layout.addLayout(top)

    title = label(item.get("title") or "(제목 없음)", "recCardTitle", wrap=True)
    layout.addWidget(title)
    layout.addWidget(label(meta_text(item), "recCardMeta", wrap=True))
    layout.addStretch(1)
    bottom = QHBoxLayout()
    bottom.addStretch(1)
    bottom.addWidget(open_button(item))
    layout.addLayout(bottom)
    return card


def notice_row(state, item, show_summary=True):
    """홈 목록용 한 줄 행: 배지, 제목(+요약), 저장, 원문."""
    row = QFrame()
    row.setObjectName("homeRow")
    layout = QHBoxLayout(row)
    layout.setContentsMargins(12, 8, 8, 8)
    layout.setSpacing(10)
    layout.addWidget(badge(item), 0, Qt.AlignVCenter)

    text = QVBoxLayout()
    text.setSpacing(2)
    text.addWidget(label(item.get("title") or "(제목 없음)", "homeRowTitle", wrap=True))
    sub = item.get("summary") if show_summary and item.get("summary") else meta_text(item)
    text.addWidget(label(sub, "homeRowSub", wrap=True))
    layout.addLayout(text, 1)

    layout.addWidget(star_button(state, item), 0, Qt.AlignVCenter)
    layout.addWidget(open_button(item, "원문"), 0, Qt.AlignVCenter)
    return row
