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

import sys
import os
import platform

# IMPORT / GUI AND MODULES AND WIDGETS
# ///////////////////////////////////////////////////////////////
from modules import *
from widgets import *
os.environ["QT_FONT_DPI"] = "96" # FIX Problem for High DPI and Scale above 100%

# SET AS GLOBAL WIDGETS
# ///////////////////////////////////////////////////////////////
widgets = None

class MainWindow(QMainWindow):
    def __init__(self):
        # 맥에서는 그리기 방식과 글꼴을 맞춘다 (modules/theme.py). 화면을 만들기 전에 불러야 한다
        prepare_platform()
        QMainWindow.__init__(self)

        # SET AS GLOBAL WIDGETS
        # ///////////////////////////////////////////////////////////////
        self.ui = Ui_MainWindow()
        self.ui.setupUi(self)
        global widgets
        widgets = self.ui

        # USE CUSTOM TITLE BAR | USE AS "False" FOR MAC OR LINUX
        # ///////////////////////////////////////////////////////////////
        Settings.ENABLE_CUSTOM_TITLE_BAR = use_custom_title_bar()  # 윈도우만 True (modules/theme.py)

        # APP NAME
        # ///////////////////////////////////////////////////////////////
        title = "PyDracula - Modern GUI"
        description = "PyDracula APP - Theme with colors based on Dracula for Python."
        # APPLY TEXTS
        self.setWindowTitle(title)
        widgets.titleRightInfo.setText(description)

        # TOGGLE MENU
        # ///////////////////////////////////////////////////////////////
        widgets.toggleButton.clicked.connect(lambda: UIFunctions.toggleMenu(self, True))

        # SET UI DEFINITIONS
        # ///////////////////////////////////////////////////////////////
        UIFunctions.uiDefinitions(self)

        # QTableWidget PARAMETERS
        # ///////////////////////////////////////////////////////////////
        widgets.tableWidget.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)

        # BUTTONS CLICK
        # ///////////////////////////////////////////////////////////////

        # LEFT MENUS
        widgets.btn_home.clicked.connect(self.buttonClick)
        widgets.btn_widgets.clicked.connect(self.buttonClick)
        widgets.btn_new.clicked.connect(self.buttonClick)
        widgets.btn_save.clicked.connect(self.buttonClick)

        # 캠퍼스 기능: 홈 대시보드 / 내 프로필 / 추천 결과 / 시간표 / 메모
        # ///////////////////////////////////////////////////////////////
        self.state = AppState(self)
        self.recommend = RecommendFeature(widgets, self.state, self.navigate)
        self.timetable = TimetableFeature(widgets, self.state)
        self.memo = MemoFeature(widgets, self.state, self.navigate)  # 템플릿의 "New" 메뉴·페이지 자리를 쓴다
        self.dashboard = HomeDashboard(widgets, self.state, self.navigate, self.recommend.search, self.memo.open)
        self.pages = {
            "home": (widgets.home, widgets.btn_home),
            "profile": (self.recommend.profile_page, self.recommend.btn_profile),
            "results": (self.recommend.results_page, self.recommend.btn_results),
            "timetable": (self.timetable.page, self.timetable.btn_timetable),
            "memo": (self.memo.page, self.memo.btn_memo),
        }
        # 새 메뉴 버튼은 Save 위에, 새 페이지는 stackedWidget 에 추가
        menu = widgets.verticalLayout_8
        at = menu.indexOf(widgets.btn_save)
        for i, name in enumerate(["profile", "results", "timetable"]):
            page, btn = self.pages[name]
            menu.insertWidget(at + i, btn)
            widgets.stackedWidget.addWidget(page)
            btn.clicked.connect(self.buttonClick)
        # 테마(modules/theme.py): 앱의 틀에 한 번 걸고, 새 페이지에는 페이지 스타일을 직접 건다
        apply_app_theme(widgets)
        campus_style = page_style()
        for page, _ in self.pages.values():
            page.setStyleSheet(campus_style)
        # 시작하면서 홈 화면용 공고를 불러온다
        self.state.refresh_notices()

        # EXTRA LEFT BOX
        def openCloseLeftBox():
            UIFunctions.toggleLeftBox(self, True)
        widgets.toggleLeftBox.clicked.connect(openCloseLeftBox)
        widgets.extraCloseColumnBtn.clicked.connect(openCloseLeftBox)

        # EXTRA RIGHT BOX
        def openCloseRightBox():
            UIFunctions.toggleRightBox(self, True)
        widgets.settingsTopBtn.clicked.connect(openCloseRightBox)

        # SHOW APP
        # ///////////////////////////////////////////////////////////////
        self.show()

        # SET CUSTOM THEME
        # ///////////////////////////////////////////////////////////////
        useCustomTheme = False
        themeFile = "themes\py_dracula_light.qss"

        # SET THEME AND HACKS
        if useCustomTheme:
            # LOAD AND APPLY STYLE
            UIFunctions.theme(self, themeFile, True)

            # SET HACKS
            AppFunctions.setThemeHack(self)

        # SET HOME PAGE AND SELECT MENU
        # ///////////////////////////////////////////////////////////////
        widgets.stackedWidget.setCurrentWidget(widgets.home)
        widgets.btn_home.setStyleSheet(UIFunctions.selectMenu(widgets.btn_home.styleSheet()))


    # BUTTONS CLICK
    # Post here your functions for clicked buttons
    # ///////////////////////////////////////////////////////////////
    def buttonClick(self):
        # GET BUTTON CLICKED
        btn = self.sender()
        btnName = btn.objectName()

        # SHOW HOME PAGE
        if btnName == "btn_home":
            widgets.stackedWidget.setCurrentWidget(widgets.home)
            UIFunctions.resetStyle(self, btnName)
            btn.setStyleSheet(UIFunctions.selectMenu(btn.styleSheet()))

        # SHOW WIDGETS PAGE
        if btnName == "btn_widgets":
            widgets.stackedWidget.setCurrentWidget(widgets.widgets)
            UIFunctions.resetStyle(self, btnName)
            btn.setStyleSheet(UIFunctions.selectMenu(btn.styleSheet()))

        # SHOW NEW PAGE
        if btnName == "btn_new":
            widgets.stackedWidget.setCurrentWidget(widgets.new_page) # SET PAGE
            UIFunctions.resetStyle(self, btnName) # RESET ANOTHERS BUTTONS SELECTED
            btn.setStyleSheet(UIFunctions.selectMenu(btn.styleSheet())) # SELECT MENU

        # SHOW PROFILE / RECOMMEND RESULTS / TIMETABLE PAGE
        if btnName in ("btn_profile", "btn_results", "btn_timetable"):
            self.navigate(btnName[len("btn_"):])

        if btnName == "btn_save":
            print("Save BTN clicked!")

        # PRINT BTN NAME
        print(f'Button "{btnName}" pressed!')

    # SWITCH PAGE AND HIGHLIGHT ITS MENU BUTTON
    # name: "home" / "profile" / "results" / "timetable" / "memo"
    # ///////////////////////////////////////////////////////////////
    def navigate(self, name):
        page, btn = self.pages[name]
        widgets.stackedWidget.setCurrentWidget(page)
        UIFunctions.resetStyle(self, btn.objectName())
        btn.setStyleSheet(UIFunctions.selectMenu(UIFunctions.deselectMenu(btn.styleSheet())))

    # SAVE PROFILE AND MEMO ON CLOSE
    # ///////////////////////////////////////////////////////////////
    def closeEvent(self, event):
        for error in (self.recommend.save_profile(refresh=False), self.memo.flush()):
            if error:
                print(error)
        super().closeEvent(event)


    # RESIZE EVENTS
    # ///////////////////////////////////////////////////////////////
    def resizeEvent(self, event):
        # Update Size Grips
        UIFunctions.resize_grips(self)

    # MOUSE CLICK EVENTS
    # ///////////////////////////////////////////////////////////////
    def mousePressEvent(self, event):
        # SET DRAG POS WINDOW
        self.dragPos = event.globalPos()

        # PRINT MOUSE EVENTS
        if event.buttons() == Qt.LeftButton:
            print('Mouse click: LEFT CLICK')
        if event.buttons() == Qt.RightButton:
            print('Mouse click: RIGHT CLICK')

if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setWindowIcon(QIcon("icon.ico"))
    window = MainWindow()
    sys.exit(app.exec_())
