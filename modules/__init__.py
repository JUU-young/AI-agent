# ///////////////////////////////////////////////////////////////
#
# BY: WANDERSON M.PIMENTA
# PROJECT MADE WITH: Qt Designer and PySide6
# V: 1.0.0
#
# This project can be used freely for all uses, as long as they maintain the
# respective credits only in the Python scripts, any information in the visual
# interface (GUI) can be modified without any implication.
#
# There are limitations on Qt licenses if you want to use your products
# commercially, I recommend reading them on the official website:
# https://doc.qt.io/qtforpython/licenses.html
#
# ///////////////////////////////////////////////////////////////
from PySide6.QtCore import *
from PySide6.QtGui import *
from PySide6.QtWidgets import *

# GUI FILE
from . ui_main import Ui_MainWindow

# APP SETTINGS
from . app_settings import Settings

# IMPORT FUNCTIONS
from . ui_functions import *

# APP FUNCTIONS
from . app_functions import *

# CAMPUS PAGES (홈 대시보드, 내 프로필, 추천 결과, 시간표, 메모)
from . app_state import AppState
from . recommend import RecommendFeature
from . timetable import TimetableFeature
from . memo import MemoFeature
from . home import HomeDashboard
from . theme import apply_app_theme, page_style, prepare_platform, use_custom_title_bar
