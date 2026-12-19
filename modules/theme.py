# ///////////////////////////////////////////////////////////////
#
# 화면 테마
#   LIGHT = True    NiceGUI(Quasar)의 기본 모양을 참고한 밝은 화면
#                   (파란 머리줄, 옅은 파란 메뉴, 흰 바탕, 테두리 카드)
#   LIGHT = False   PyDracula 템플릿의 어두운 화면 (처음 모습)
#
#   apply_app_theme(ui)   앱의 틀과 기본 위젯에 테마를 건다 (메뉴 버튼을 다 만든 뒤 한 번)
#   page_style()          새로 추가한 페이지에 거는 스타일
#   calendar_colors()     메모 화면 달력처럼 코드에서 직접 칠하는 색
#   week_colors()         홈 화면의 주간 시간표가 코드에서 직접 칠하는 색
#   tile_colors(tone)     홈 화면 숫자 칸의 아이콘 색
#
# 운영체제에 맞추기 (윈도우에서 만든 화면이 맥에서도 같은 모양으로 나오게. 윈도우에서는 달라지는 것이 없다)
#   prepare_platform()      창을 만들기 전에 한 번: 맥이면 그리기 방식·밝기·글꼴 대신하기를 맞춘다
#   use_custom_title_bar()  템플릿이 직접 그린 제목 줄을 쓸지 (윈도우만. 맥·리눅스는 운영체제의 창 틀)
#   platform_fonts(text)    스타일 글의 윈도우 글꼴 이름을 맥에 있는 글꼴 이름으로 바꾼다
#
# 스타일 파일(themes/)
#   밝은 화면   nicegui_light.qss(앱의 틀) + campus_nicegui.qss(페이지) + nicegui_icons/(어두운 아이콘)
#   어두운 화면 ui_main.py 에 들어 있는 스타일(앱의 틀) + campus.qss(페이지)
#   밝은 화면의 홈은 Tabler 대시보드를 참고한 모양이다 (campus_nicegui.qss 의 "Home dashboard")
#
# ///////////////////////////////////////////////////////////////

import os
import re
import sys

from PySide6.QtCore import QDir, Qt
from PySide6.QtGui import QColor, QFont, QGuiApplication
from PySide6.QtWidgets import QApplication, QPushButton

from .app_settings import Settings

LIGHT = True

PLATFORM = sys.platform   # "win32"(윈도우) | "darwin"(맥) | "linux"
# 스타일에 적힌 글꼴 "Segoe UI"·"Consolas"는 윈도우 글꼴이라 맥에 없다. 맥에 늘 있는 글꼴로 바꿔 쓴다 (윈도우 → 맥).
# Apple SD Gothic Neo 는 맥의 기본 한글 글꼴이고 굵기가 여러 가지라, 스타일에 적힌 굵기(600·700·800)가 그대로 나온다.
MAC_FONTS = (
    ("Segoe UI Semibold", "Apple SD Gothic Neo"),
    ("Segoe UI", "Apple SD Gothic Neo"),
    ("Consolas", "Menlo"),
)
# "Segoe UI Semibold"는 글꼴 이름이 곧 굵기라서 스타일에는 굵기가 옛 방식 숫자(63)로만 적혀 있다.
# 다른 글꼴로 바꾸면 그 숫자가 아주 가는 글씨가 되므로 600(조금 굵게)으로 같이 바꾼다.
_SEMIBOLD_WEIGHT = re.compile(r"\b63(\s+\d+pt\s+[\"'])(?=Segoe UI Semibold)")

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
THEMES_DIR = os.path.join(BASE_DIR, "themes")
TEMPLATE_ICONS = ":/icons/images/icons/"   # 템플릿의 흰 아이콘 (어두운 바탕용)
DARK_ICONS = "ngicons"                     # 같은 아이콘을 어둡게 다시 칠한 것 (themes/nicegui_icons). QSS 에서 url(ngicons:이름.png)

# 밝은 메뉴에서 고른 메뉴: 왼쪽 파란 줄 + 흰 바탕 (템플릿의 Settings.MENU_SELECTED_STYLESHEET 와 같은 방식)
LIGHT_MENU_SELECTED = """
    border-left: 22px solid qlineargradient(spread:pad, x1:0.034, y1:0, x2:0.216, y2:0, stop:0.499 rgba(88, 152, 212, 255), stop:0.5 rgba(88, 152, 212, 0));
    background-color: #ffffff;
    """


def use_custom_title_bar():
    """템플릿이 직접 그린 제목 줄(창 끌기, 최소화·최대화·닫기 버튼)은 윈도우에 맞춰 만든 것이다.
    맥·리눅스에서는 운영체제의 창 틀을 쓴다 (템플릿 main.py 의 안내: USE AS "False" FOR MAC OR LINUX)."""
    return PLATFORM == "win32"


def platform_fonts(text):
    """스타일 글에 적힌 윈도우 글꼴 이름을 맥에 있는 글꼴 이름으로 바꾼다. 맥이 아니면 그대로 돌려준다."""
    if PLATFORM != "darwin":
        return text
    text = _SEMIBOLD_WEIGHT.sub(r"600\1", text)
    for windows_font, mac_font in MAC_FONTS:
        text = text.replace(windows_font, mac_font)
    return text


def prepare_platform():
    """창을 만들기 전에 한 번 부른다. 맥이 아니면 하는 일이 없다."""
    if PLATFORM != "darwin":
        return
    # 맥 기본 방식은 버튼·목록 상자·입력칸을 맥 모양으로 그려서 스타일 파일과 어긋난다(크기, 간격, 파란 테두리).
    # 어느 운영체제에서나 똑같이 그리는 Fusion 을 쓴다.
    QApplication.setStyle("Fusion")
    # 맥이 어두운 모드여도 이 앱의 테마와 같은 밝기로 그린다. 창 제목 줄도 따라간다. (Qt 6.8 부터 있는 기능)
    hints = QGuiApplication.styleHints()
    if hasattr(hints, "setColorScheme"):
        hints.setColorScheme(Qt.ColorScheme.Light if LIGHT else Qt.ColorScheme.Dark)
    # 스타일 파일이 아닌 곳(템플릿 화면 ui_main.py 의 글꼴, 안내 글)에 적힌 글꼴 이름도 맥 글꼴로 대신한다
    for windows_font, mac_font in MAC_FONTS:
        QFont.insertSubstitutions(windows_font, [mac_font])


def _read(name):
    try:
        with open(os.path.join(THEMES_DIR, name), encoding="utf-8") as f:
            return platform_fonts(f.read())
    except OSError:
        return ""


def page_style():
    """새로 추가한 페이지(홈, 프로필, 추천 결과, 시간표, 메모)에 거는 스타일.
    앱 스타일시트가 아니라 각 페이지에 직접 건다:
    stackedWidget 자체의 "background: transparent;" 가 앱 전체 스타일시트보다 우선하기 때문."""
    return _read("campus_nicegui.qss" if LIGHT else "campus.qss")


def calendar_colors():
    """메모 화면의 달력이 코드에서 직접 칠하는 색 (나머지 색은 page_style)"""
    if LIGHT:
        return {"weekday": QColor("#212121"), "saturday": QColor("#3874c8"), "sunday": QColor("#c10015"),
                "today": QColor("#5898d4"), "dot": QColor("#21ba45"), "dot_selected": QColor("#ffffff")}
    return {"weekday": QColor(221, 221, 221), "saturday": QColor(139, 233, 253), "sunday": QColor(255, 85, 85),
            "today": QColor(255, 121, 198), "dot": QColor(80, 250, 123), "dot_selected": QColor(40, 42, 54)}


def week_colors():
    """홈 화면의 주간 시간표(home_week.py)가 코드에서 직접 칠하는 색.
    background 는 시간표를 담는 카드(#homeCard)의 바탕색과 같아야 한다."""
    if LIGHT:
        return {"background": QColor("#ffffff"),
                "line": QColor("#dce1e7"), "half": QColor("#e6e7e9"),
                "text": QColor("#182433"), "muted": QColor("#667382"),
                "saturday": QColor("#3874c8"), "sunday": QColor("#c10015"),
                "today": QColor("#5898d4"), "today_text": QColor("#ffffff"),
                "block": QColor("#002d62"), "block_hover": QColor("#0f478a"),
                "block_text": QColor("#ffffff"), "block_sub": QColor("#c9d8ee"), "now": QColor("#e53935")}
    return {"background": QColor(44, 49, 58),
            "line": QColor(62, 69, 84), "half": QColor(54, 60, 72),
            "text": QColor(221, 221, 221), "muted": QColor(113, 126, 149),
            "saturday": QColor(139, 233, 253), "sunday": QColor(255, 85, 85),
            "today": QColor(255, 121, 198), "today_text": QColor(40, 42, 54),
            "block": QColor(98, 114, 164), "block_hover": QColor(116, 133, 186),
            "block_text": QColor(248, 248, 242), "block_sub": QColor(214, 220, 238), "now": QColor(255, 85, 85)}


def card_radius():
    """홈 화면 카드의 둥근 모서리 (직접 그리는 위젯용. campus_nicegui.qss / campus.qss 의 #homeCard 와 같은 값)"""
    return 6 if LIGHT else 10


def tile_colors(tone):
    """홈 화면 숫자 칸의 아이콘: (아이콘 색, 아이콘 상자의 바탕색). tone: "green" | "red" | "yellow" """
    if LIGHT:   # 바탕은 아이콘 색을 흰색에 10% 섞은 색
        colors = {"green": ("#2fb344", "#eaf7ec"), "red": ("#d63939", "#fbebeb"), "yellow": ("#f59f00", "#fef5e6")}
    else:       # 바탕은 아이콘 색을 카드 바탕에 15% 섞은 색
        colors = {"green": ("#50fa7b", "#314f44"), "red": ("#ff5555", "#4c363e"), "yellow": ("#f1fa8c", "#4a4f46")}
    icon, background = colors[tone]
    return QColor(icon), QColor(background)


def apply_app_theme(ui):
    """앱의 틀(머리줄, 왼쪽 메뉴, 옆 상자)과 기본 위젯에 테마를 건다.
    어두운 화면은 ui_main.py 에 들어 있는 스타일 그대로다 (맥에서는 그 안의 글꼴 이름만 바꾼다)."""
    if not LIGHT:
        template_style = ui.styleSheet.styleSheet()
        if platform_fonts(template_style) != template_style:
            ui.styleSheet.setStyleSheet(platform_fonts(template_style))
        return
    icons_dir = os.path.join(THEMES_DIR, "nicegui_icons")
    QDir.addSearchPath(DARK_ICONS, icons_dir)
    ui.styleSheet.setStyleSheet(_read("nicegui_light.qss"))

    # 메뉴를 고르거나 옆 상자를 열 때 템플릿(ui_functions.py)이 버튼에 덧붙이는 스타일
    Settings.MENU_SELECTED_STYLESHEET = LIGHT_MENU_SELECTED
    Settings.BTN_LEFT_BOX_COLOR = "background-color: #b3c9e8;"
    Settings.BTN_RIGHT_BOX_COLOR = "background-color: #3874c8;"

    # 왼쪽 메뉴는 바탕이 밝아 흰 아이콘이 보이지 않는다. 어둡게 칠한 아이콘이 있으면 그것으로 바꾼다
    try:
        dark_icons = os.listdir(icons_dir)
    except OSError:
        dark_icons = []
    for button in ui.leftMenuBg.findChildren(QPushButton):
        style = button.styleSheet()
        for name in dark_icons:
            style = style.replace(TEMPLATE_ICONS + name, f"{DARK_ICONS}:{name}")
        button.setStyleSheet(style)

    # 템플릿의 위젯 예시 페이지: 위젯마다 따로 적혀 있는 어두운 색을 밝은 색으로 바꾼다.
    # (페이지 안에서는 stackedWidget 의 "background: transparent;" 때문에 앱 스타일의 바탕색이 닿지 않아
    #  템플릿처럼 위젯에 직접 적어야 칠해진다)
    for widget in (ui.lineEdit, ui.plainTextEdit, ui.comboBox):
        widget.setStyleSheet("background-color: #ffffff;")
    for widget in (ui.pushButton, ui.commandLinkButton):
        widget.setStyleSheet("background-color: #5898d4;")
    for widget in (ui.verticalScrollBar, ui.horizontalScrollBar, ui.scrollArea, ui.scrollAreaWidgetContents):
        widget.setStyleSheet("")

    # 왼쪽 옆 상자의 안내 글: 템플릿의 분홍·보라 글자는 파란 바탕에서 잘 안 보여 흰색·옅은 파랑으로 바꾼다
    ui.textEdit.setHtml(ui.textEdit.toHtml().replace("#ff79c6", "#ffffff").replace("#bd93f9", "#d7e3f4"))
