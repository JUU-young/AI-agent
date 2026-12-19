# ///////////////////////////////////////////////////////////////
#
# 학과 곰두리 그림 (프로젝트 폴더의 major/)
# 홈 화면과 '내 프로필'이 고른 학과의 곰두리를 보여 준다.
#
#   mascot_path()   소속에 맞는 그림 파일. 없으면 강원대 곰두리
#   MascotView      그림 한 장을 칸 크기에 맞춰 그리는 위젯
#
# 그림을 더하려면 major/ 에 "<학과 이름>.png" 로 넣으면 된다(이름은 departments.json 에 적힌 그대로).
# 이름이 다르게 붙은 파일은 아래 FILE_NAMES 에 적는다.
#
# ///////////////////////////////////////////////////////////////

import os
import unicodedata

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QImage, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import QSizePolicy, QWidget

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MASCOT_DIR = os.path.join(BASE_DIR, "major")
DEFAULT_NAME = "강원대 춘천캠"       # 학과 그림이 없을 때 보여 주는 강원대 곰두리
NO_MASCOT_CAMPUSES = ("삼척", "도계")  # 학과 그림이 없는 캠퍼스. 언제나 강원대 곰두리
IMAGE_TYPES = (".png", ".jpg", ".jpeg", ".webp")

# 목록(departments.json)의 학과·전공 이름 → major/ 의 파일 이름. 이름이 같으면 적지 않아도 된다.
FILE_NAMES = {
    # 학과
    "가정교육과": "가정교육학과",
    "국어교육과": "국어교육학과",
    "수학교육과": "수학교육학과",
    "역사교육과": "역사교육학과",
    "윤리교육과": "윤리교육학과",
    "일반사회교육과": "일반사회교육학과",
    "지리교육과": "지리교육학과",
    "체육교육과": "체육교육학과",
    "과학교육학부": "과학교육학과",
    "경제·정보통계학부": "통계 경제학과",
    "건축학과(5년제)": "건축학과",
    "수의학과(6년제)": "수의학과",
    "약학과(6년제)": "약학과",
    "동물응용과학과": "동물응용과학대학",
    "동물자원과학과": "동물자원학과",
    "분자생명과학과": "분자생명과학대학",
    "디지털밀리터리학과": "디지털밀리터리공학과",
    "영상문화학과": "영상문화확과",
    "일본학과": "일어일문학과",
    # 전공 (학부 안에서 전공을 골랐을 때)
    "경영학전공": "경영학과",
    "회계학전공": "회계학과",
    "바이오환경화학전공": "바이오환경화학전공학과",
    "지질학전공": "지질학과",
    "지구물리학전공": "지구물리학과",
    "화학전공": "화학과",
    "생화학전공": "생화확과",
}

SOURCE_SIZE = 640    # 원본(1200px 안팎)을 이 크기로 줄여서 들고 있는다
CORNER_RADIUS = 14   # 바탕이 흰 그림은 모서리를 둥글게 자른다 (바탕이 투명한 그림은 달라지지 않는다)

_files = None


def _key(name):
    """한글 파일 이름은 풀어 쓴 자모로 저장돼 있기도 해서(맥에서 온 파일) 한 가지 모양으로 맞춘다."""
    return unicodedata.normalize("NFC", str(name or "")).strip()


def _load_files():
    """{그림 이름: 경로}. 처음 한 번만 폴더를 읽는다. 폴더가 없으면 빈 목록 → 그림 없이 빈칸."""
    global _files
    if _files is None:
        _files = {}
        try:
            names = sorted(os.listdir(MASCOT_DIR))
        except OSError:
            names = []
        for name in names:
            stem, ext = os.path.splitext(name)
            if ext.lower() in IMAGE_TYPES:
                _files.setdefault(_key(stem), os.path.join(MASCOT_DIR, name))
    return _files


def mascot_path(campus, department, major=""):
    """소속에 맞는 곰두리 그림 경로. 전공 그림이 있으면 전공, 없으면 학과, 그것도 없으면 강원대 곰두리.
    그림 폴더가 없으면 None."""
    files = _load_files()
    if campus not in NO_MASCOT_CAMPUSES:
        for name in (_key(major), _key(department)):
            path = files.get(_key(FILE_NAMES.get(name, name)))
            if name and path:
                return path
    return files.get(DEFAULT_NAME)


class MascotView(QWidget):
    """곰두리 그림 한 장. 칸에 맞춰 비율을 지키며 그린다.
    그림 파일은 화면에 보일 때 읽으므로, 보이지 않는 페이지에서는 읽지 않는다."""

    def __init__(self, size=140, align=Qt.AlignCenter, parent=None):
        """size: 바라는 크기(정사각형 한 변). align: 칸이 그림보다 클 때 그림을 붙일 쪽"""
        super().__init__(parent)
        self._hint = QSize(size, size)
        self._align = align
        self._path = None       # 보여 줄 그림
        self._loaded = None     # 지금 읽어 둔 그림
        self._image = QImage()
        self._pixmap = None     # 칸 크기에 맞춰 줄인 그림 (크기가 바뀌면 다시 만든다)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)

    def sizeHint(self):
        return self._hint

    def minimumSizeHint(self):
        return QSize(60, 60)

    def show_for(self, campus, department, major=""):
        path = mascot_path(campus, department, major)
        if path != self._path:
            self._path = path
            self.update()

    def _load(self):
        self._loaded = self._path
        self._pixmap = None
        image = QImage(self._path) if self._path else QImage()
        if not image.isNull():
            image = image.scaled(SOURCE_SIZE, SOURCE_SIZE, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        self._image = image

    def paintEvent(self, _event):
        if self._loaded != self._path:
            self._load()
        if self._image.isNull() or self.width() < 2 or self.height() < 2:
            return
        ratio = self.devicePixelRatioF()
        pixels = self._image.size().scaled(self.size() * ratio, Qt.KeepAspectRatio)
        if self._pixmap is None or self._pixmap.size() != pixels:
            self._pixmap = QPixmap.fromImage(
                self._image.scaled(pixels, Qt.IgnoreAspectRatio, Qt.SmoothTransformation))
            self._pixmap.setDevicePixelRatio(ratio)
        w, h = pixels.width() / ratio, pixels.height() / ratio
        x = (0 if self._align & Qt.AlignLeft else self.width() - w if self._align & Qt.AlignRight
             else (self.width() - w) / 2)
        y = (0 if self._align & Qt.AlignTop else self.height() - h if self._align & Qt.AlignBottom
             else (self.height() - h) / 2)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        clip = QPainterPath()
        clip.addRoundedRect(QRectF(x, y, w, h), CORNER_RADIUS, CORNER_RADIUS)
        painter.setClipPath(clip)
        painter.drawPixmap(QPointF(x, y), self._pixmap)
