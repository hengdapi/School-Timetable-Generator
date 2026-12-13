import os.path

from PySide6 import QtGui
from PySide6.QtCore import QRectF,QByteArray,QEvent,QPoint,QRect
from PySide6.QtGui import QKeySequence,QShortcut,QPainterPath,QTransform,QPen,QColor

from core.generate_core import *
from core.save_core import SaveThread,TempBaseline
from core.system_notification import send_system_notification
from core.taskbar_progress import TaskbarProgress
from core.timetable_core import *
from pages.dialogs import *

# 读取配置文件
cfg=load_settings()

# 课表高亮配色：浅色 / 深色两套
_light_colors={"yes":QColor(150,255,150),"no":QColor(255,150,150),"curr":QColor(255,255,200),"same":QColor(170,170,255),
               "temp":QColor(255,241,118),"perm":QColor(255,192,0),"sub":QColor(146,208,80)}
_dark_colors={"yes":QColor(100,200,100),"no":QColor(200,100,100),"curr":QColor(170,170,100),"same":QColor(170,170,255),
              "temp":QColor(210,190,60),"perm":QColor(200,145,30),"sub":QColor(105,165,65)}
# 模块级 colors 始终是同一个 dict 实例，主题热切换时原地更新，
# 这样各处 `colors[...]` 引用无需重新赋值即可拿到新配色
colors=dict(_light_colors)

def refresh_colors()->dict:
    """按当前实际主题刷新高亮配色（原地更新 colors），并叠加用户自定义配色"""
    colors.clear()
    colors.update(_dark_colors if isDarkTheme() else _light_colors)
    # 自定义配色按 key 覆盖默认色，空字典表示使用默认配色
    for key, value in (cfg.temp_export_colors.value or {}).items():
        if key in colors:
            colors[key] = QColor(value)
    # 预览图例配色区分浅色/深色模式
    custom_legend = cfg.preview_legend_colors.value or {}
    theme_key = "dark" if isDarkTheme() else "light"
    group = custom_legend.get(theme_key) if ("light" in custom_legend or "dark" in custom_legend) else custom_legend
    for key, value in (group or {}).items():
        if key in colors:
            colors[key] = QColor(value)
    return colors

refresh_colors()

class HistoryIcon(FluentIconBase,Enum):
    """撤销/重做图标（FluentIcon 未内置，直接使用组件自带的 svg 资源）"""

    UNDO="ArrowUndo"
    REDO="ArrowRedo"

    def path(self,theme=Theme.AUTO):
        return f":/qfluentwidgets/images/icons/{self.value}_{getIconColor(theme)}.svg"

class ColorSwatch(QWidget):
    """抗锯齿圆角色块（解决 QSS 圆角在高分屏上的锯齿问题）"""

    def __init__(self, color: QColor, size: int = 16, parent=None):
        super().__init__(parent)
        self._color = QColor(color)
        self.setFixedSize(size, size)

    def set_color(self, color: QColor):
        """主题切换后更新色块颜色"""
        self._color = QColor(color)
        self.update()

    def paintEvent(self, event):
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        painter.setPen(QtGui.QPen(QColor(127, 127, 127, 102), 1))
        painter.setBrush(self._color)
        painter.drawRoundedRect(rect, 4, 4)

def make_legend(parent=None) -> QWidget:
    """构建课表高亮配色图例（色块+说明文字），颜色与课表高亮保持一致"""
    legend = QWidget(parent)
    layout = QHBoxLayout(legend)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(16)
    # 记录各色块，主题热切换时按新配色刷新
    legend.swatches = {}
    for key, text in (
        ("yes", "可以调课"),
        ("no", "不可调课"),
        ("curr", "当前选中"),
        ("same", "相同学科"),
    ):
        item = QWidget(legend)
        item_layout = QHBoxLayout(item)
        item_layout.setContentsMargins(0, 0, 0, 0)
        item_layout.setSpacing(6)
        swatch = ColorSwatch(colors[key], parent=item)
        legend.swatches[key] = swatch
        text_label = BodyLabel(text, item)
        text_label.setFont(fonts.button)
        item_layout.addWidget(swatch)
        item_layout.addWidget(text_label)
        layout.addWidget(item)
    return legend

def make_temp_legend(parent=None) -> QWidget:
    """临时课表的导出配色图例：永久调课橙、暂时调课黄、代课绿"""
    legend = QWidget(parent)
    layout = QHBoxLayout(legend)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(16)
    legend.swatches = {}
    for key, text in (("perm", "永久调课"), ("temp", "暂时调课"), ("sub", "代课")):
        item = QWidget(legend)
        item_layout = QHBoxLayout(item)
        item_layout.setContentsMargins(0, 0, 0, 0)
        item_layout.setSpacing(6)
        swatch = ColorSwatch(colors[key], parent=item)
        legend.swatches[key] = swatch
        text_label = BodyLabel(text, item)
        text_label.setFont(fonts.button)
        item_layout.addWidget(swatch)
        item_layout.addWidget(text_label)
        layout.addWidget(item)
    return legend

class _BareRoundTabWidget(RoundTabWidget):
    """只保留页栈；标签栏被 PreviewTabHost 抽到整个 splitter 上方，自身不再绘制外框。"""

    def paintEvent(self, event):
        pass


class PreviewTabHost(QWidget):
    """把标签栏放到整个 splitter 上方，使每个标签看起来都自带一棵对象树。

    功能上右半部分才是多标签的课表页，左半部分是共用的一棵对象树；
    但标签栏横跨整个 splitter，且内容区底色与标签选中色一致，视觉上
    每个标签都像一个"对象树 + 课表"的完整页面。
    """

    def __init__(self, tab_widget, splitter, parent=None):
        super().__init__(parent)
        self.tab_widget = tab_widget
        self.bar = tab_widget.tabBar  # 同一个 tabBar，信号/槽依旧连着同一个 stack
        self.splitter = splitter
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.bar, 0, Qt.AlignTop)
        layout.addWidget(self.splitter, 1)
        # 切换/拖动标签、主题热切换时重画整块轮廓（标签项自身不画选中底色）
        self.bar.currentChanged.connect(lambda *_: self.update())
        self.bar.tabMoved.connect(lambda *_: self.update())
        splitter.splitterMoved.connect(lambda *_: self.update())
        qconfig.themeChangedFinished.connect(self.update)

    def _framePath(self, outline=False):
        edge = .5 if outline else 0
        contentRect = QRectF(self.splitter.geometry()).adjusted(edge, edge, -edge, -edge)
        path = QPainterPath()
        path.addRoundedRect(contentRect, 8, 8)
        item = self.bar.currentTab()
        if item is None or item.isHidden() or self.bar.isHidden():
            return path
        position = item.mapTo(self, QPoint())
        # 与内容框共用同一条基线，合并标签形状和内容框，避免出现接缝
        baseline = contentRect.top() + .001
        tabPath = item._selectedPath(outline, bottom=baseline - position.y())
        tabPath.closeSubpath()
        tabPath = QTransform.fromTranslate(position.x(), position.y()).map(tabPath)
        clip = QPainterPath()
        viewport = self.bar.viewport()
        viewportRect = QRectF(viewport.rect())
        viewportRect.moveTopLeft(viewport.mapTo(self, QPoint()))
        viewportRect.setBottom(baseline)
        clip.addRect(viewportRect)
        return path.united(tabPath.intersected(clip))

    def paintEvent(self, event):
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.Antialiasing)
        color = QColor(self.bar.darkSelectedBackgroundColor if isDarkTheme()
                       else self.bar.lightSelectedBackgroundColor)
        # 页面底色半透明，让窗口背景透出来
        color.setAlpha(150)
        painter.setPen(Qt.NoPen)
        painter.setBrush(color)
        painter.drawPath(self._framePath())
        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(QColor(255, 255, 255, 18) if isDarkTheme() else QColor(0, 0, 0, 15), 1))
        painter.drawPath(self._framePath(outline=True))


class PreviewTab(QWidget):
    """一个独立的课表预览标签页：自带对象树、课表预览、暂存区与教师课表面板。

    Generate 上的同名属性会委托给当前标签页，原有预览 / 调课逻辑无需逐处改写。
    """

    def __init__(self,generate:"Generate",interactive:bool=True):
        super().__init__(generate)
        self.generate=generate
        self.interactive=interactive  # 独立预览窗口中的标签页只读，不接主窗口的调课信号
        # 每个标签页各自维护的预览状态
        self.preview_mode=None
        self.preview_object=None
        self.preview_grade=None
        self.tree_key:tuple|None=None  # 该标签对应的对象树项标识
        self.preview_history:list[tuple]=[]
        self.preview_forward:list[tuple]=[]
        self._restoring_preview=False
        self.stored_lesson_cards:list[DraggableLessonCard]=[]
        self._active_stored_subject=None
        self._last_details_args=None
        self.teacher_pane_teachers:dict[QTableWidget,Teacher]={}

        outer=QVBoxLayout(self)
        outer.setContentsMargins(0,0,0,0)
        # 对象树由 Generate 统一持有、各标签共用，这里只放课表预览区
        self.preview_splitter=Splitter(Qt.Horizontal)
        if self.interactive:
            self.preview_splitter.splitterMoved.connect(generate.on_splitter_moved)
        outer.addWidget(self.preview_splitter)

        self.timetable_pane=QWidget()
        self.timetable_layout=QVBoxLayout(self.timetable_pane)
        self.timetable_header_layout=QHBoxLayout()
        self.timetable_layout.addLayout(self.timetable_header_layout)
        # 前进 / 后退：浏览本标签自己的预览历史（无记录时隐藏）
        self.back_button=TransparentToolButton()
        self.back_button.setIcon(FluentIcon.LEFT_ARROW)
        self.back_button.setToolTip("返回上一个预览")
        self.back_button.hide()
        self.back_button.clicked.connect(generate.back_to_previous_timetable)
        self.timetable_header_layout.addWidget(self.back_button)
        self.forward_button=TransparentToolButton()
        self.forward_button.setIcon(FluentIcon.RIGHT_ARROW)
        self.forward_button.setToolTip("前进到下一个预览")
        self.forward_button.hide()
        self.forward_button.clicked.connect(generate.go_to_next_timetable)
        self.timetable_header_layout.addWidget(self.forward_button)
        self.timetable_subheader=subheader("班级课程表",generate,self.timetable_header_layout,10)
        self.timetable_header_layout.addStretch(1)
        self.timetable_legend=make_legend(self.timetable_pane)
        self.timetable_legend.hide()
        self.preview_class_scope=ClassMultiSelectionCombobox(check_all=True)
        if self.interactive:
            self.preview_class_scope.checkedTextsChanged.connect(generate.refresh_timetable)
        self.preview_class_scope.setMaximumWidth(300)
        self.preview_class_scope.hide()
        self.timetable_header_layout.addWidget(self.preview_class_scope)
        self.timetable_header_layout.addWidget(self.timetable_legend)
        self.timetable_preview=TimeTableWidget(generate)
        self.timetable_preview.setContextMenuPolicy(Qt.CustomContextMenu)
        if self.interactive:
            self.timetable_preview.viewport().installEventFilter(generate)
            self.timetable_preview.currentItemChanged.connect(generate.on_timetable_preview_clicked)
            self.timetable_preview.reclicked.connect(generate.on_timetable_preview_reclicked)
            self.timetable_preview.dropdown.connect(generate.exchange_lessons)
            self.timetable_preview.dragmove.connect(generate.on_drag_move)
            self.timetable_preview.drag_started.connect(generate.on_drag_started)
            self.timetable_preview.stored_lesson_dropped.connect(generate.add_stored_lesson_to_timetable)
            self.timetable_preview.stored_lesson_dragmove.connect(generate.on_stored_lesson_dragmove)
            self.timetable_preview.table_dropped_on_empty.connect(generate.move_lesson_to_empty)
            self.timetable_preview.lesson_storage.connect(generate.store_lesson)
            self.timetable_preview.itemDoubleClicked.connect(generate.jump_to_class_from_cell)
        add_widget(self.timetable_preview,self.timetable_layout,0)
        self.store_lesson_subheader=subheader("课程暂存区",generate,self.timetable_layout,10)
        self.lesson_storage_pane=LessonStoragePane(generate)
        self.timetable_layout.addWidget(self.lesson_storage_pane)
        self.lesson_storage_layout=WaterfallLayout(self.lesson_storage_pane)
        self.lesson_storage_layout.setColumnWidth(110)
        if self.interactive:
            self.lesson_storage_pane.lesson_dropped.connect(generate.on_storage_dropped)
        self.preview_splitter.addWidget(self.timetable_pane)

        self.teacher_timetable_pane=QWidget()
        self.teacher_timetable_pane.hide()
        pane_layout=QVBoxLayout(self.teacher_timetable_pane)
        pane_layout.setContentsMargins(0,0,0,0)
        pane_layout.setSpacing(0)
        self.teacher_scroll=SingleDirectionScrollArea(orient=Qt.Vertical)
        self.teacher_scroll.setWidgetResizable(True)
        self.teacher_scroll.setStyleSheet("QScrollArea{background: transparent; border: none;}")
        teacher_view=QWidget()
        teacher_view.setStyleSheet("QWidget{background: transparent}")
        self.teacher_timetable_layout=QVBoxLayout(teacher_view)
        self.teacher_timetable_layout.setContentsMargins(0,0,0,0)
        self.teacher_timetable_layout.setSpacing(10)
        self.teacher_scroll.setWidget(teacher_view)
        pane_layout.addWidget(self.teacher_scroll)
        self.teacher_panes:list[tuple]=[]
        self.teacher_timetable_subheader,self.teacher_timetable_preview=self.teacher_pane_at(0)
        self.teacher2_timetable_subheader,self.teacher2_timetable_preview=self.teacher_pane_at(1)
        self.preview_splitter.addWidget(self.teacher_timetable_pane)

        if cfg.preview_splitter_state.value:
            byte_array=QByteArray.fromBase64(cfg.preview_splitter_state.value.encode())
            self.preview_splitter.restoreState(byte_array)

    def create_teacher_pane(self)->tuple:
        """新建一组"教师课表"标题与课表（联合授课时每位老师各一张，按需创建）"""
        pane_subheader=subheader("教师课程表",self.generate,self.teacher_timetable_layout,0)
        pane_table=FontTableWidget()
        pane_table.setFont(QFont("Microsoft YaHei",7))
        pane_table.horizontalHeader().setFixedHeight(15)
        pane_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        pane_table.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        pane_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        pane_table.verticalHeader().setVisible(False)
        if self.interactive:
            pane_table.itemDoubleClicked.connect(self.generate.jump_to_class_from_cell)
        self.teacher_timetable_layout.addWidget(pane_table)
        pane_subheader.hide()
        pane_table.hide()
        return pane_subheader,pane_table

    def teacher_pane_at(self,index:int)->tuple:
        """取第 index 组教师课表面板，数量不够时自动新建"""
        while len(self.teacher_panes)<=index:
            self.teacher_panes.append(self.create_teacher_pane())
        return self.teacher_panes[index]


class PreviewWindow(QWidget):
    """独立预览窗口：以 Qt.Tool 挂在主窗口上，始终高于主窗口但不置顶于其他软件，
    非模态，不会阻塞主窗口的 UI 线程。"""

    def __init__(self,generate:"Generate",title:str):
        super().__init__(generate)
        self.setWindowFlags(Qt.Tool)
        self.setAttribute(Qt.WA_DeleteOnClose,True)
        self.setWindowTitle(f"{title} - 独立预览")
        self.generate=generate
        outer=QVBoxLayout(self)
        outer.setContentsMargins(0,0,0,0)
        self.tab=PreviewTab(generate,interactive=False)
        outer.addWidget(self.tab)
        self.resize(1000,680)

    def resize_tab(self):
        """按窗口自身尺寸重新铺开课表，而不是沿用主窗口当前标签页的尺寸"""
        previous=self.generate._tab_override
        self.generate._tab_override=self.tab
        try:
            self.generate.set_timetables_size()
        finally:
            self.generate._tab_override=previous

    def showEvent(self,event):
        super().showEvent(event)
        # 首次显示前窗口尚未完成布局，此刻算出的列宽会过窄，布局完成后再算一次
        QTimer.singleShot(0,self.resize_tab)

    def resizeEvent(self,event):
        super().resizeEvent(event)
        # 延迟到本次布局结束，避免在 resizeEvent 里 processEvents 造成重入
        QTimer.singleShot(0,self.resize_tab)


class Generate(QFrame):
    def current_tab(self)->"PreviewTab":
        """当前预览标签页；所有预览相关的 self.xxx 都委托到它"""
        override=getattr(self,"_tab_override",None)
        if override is not None:
            return override
        tab=self.tab_widget.currentWidget()
        if tab is None:
            raise RuntimeError("没有可用的课表预览标签页")
        return tab

    def preview_key(self,item:QTreeWidgetItem|None)->tuple|None:
        """把对象树项转成稳定的预览标识（班级/教师/学科/总表/年级）"""
        if item is None:
            return None
        parent=item.parent()
        if item.text(0)=="班级总表":
            return ("total_classes",)
        if item.text(0)=="教师总表":
            return ("total_teachers",)
        if parent is not None and parent.text(0)=="教师课表":
            return ("teacher",item.text(0))
        if parent is not None and parent.text(0)=="学科课表":
            return ("subject",item.text(0))
        if parent is not None and parent.data(0,Qt.UserRole)=="班级课表":
            return ("grade",item.data(0,Qt.UserRole))
        if parent is not None and parent.parent() is not None and parent.parent().data(0,Qt.UserRole)=="班级课表":
            return ("class",item.data(0,Qt.UserRole))
        return None

    def find_preview_item(self,key:tuple|None)->QTreeWidgetItem|None:
        """在共用对象树中按标识找回对应项"""
        if not key:
            return None
        kind=key[0]
        if kind=="total_classes":
            return self.class_total_item
        if kind=="total_teachers":
            return self.teacher_total_item
        if kind in ("teacher","subject"):
            top=self.teachers_top_item if kind=="teacher" else self.subjects_top_item
            for i in range(top.childCount()):
                item=top.child(i)
                if item.text(0)==key[1]:
                    return item
        elif kind=="grade":
            for grade_item in self.class_items:
                if grade_item.data(0,Qt.UserRole)==key[1]:
                    return grade_item
        elif kind=="class":
            return self.find_class_item(key[1])[1]
        return None

    @staticmethod
    def preview_icon(key:tuple|None):
        """按预览类型返回标签页图标，与课程信息页各页签保持一致"""
        kind=key[0] if key else None
        if kind in ("teacher","total_teachers"):
            return FluentIcon.PEOPLE
        if kind=="subject":
            return FluentIcon.EDUCATION
        if kind=="grade":
            return FluentIcon.FLAG
        if kind in ("class","total_classes"):
            return FluentIcon.BOOK_SHELF
        return FluentIcon.CALENDAR

    def new_preview_tab(self,key:tuple|None=None,title:str="预览")->"PreviewTab":
        """新建一个课表预览标签页（共用左侧对象树）"""
        tab=PreviewTab(self)
        tab.tree_key=key
        index=self.tab_widget.addTab(tab,title,self.preview_icon(key))
        # 首个标签在窗口首次布局前创建，RoundTabBar 的自定义布局会沿用标签项的
        # 初始几何（宽 100、y=0），导致标题与新建按钮之间出现空隙；先规范化几何。
        bar=self.tab_widget.tabBar
        item=bar.tabItem(index)
        if item is not None:
            # 中键点击标签项关闭对应标签页
            item.installEventFilter(self)
        if item is not None and not bar.isScrollable():
            item.setGeometry(QRect(item.geometry().x(),
                                   bar.itemLayout.contentsMargins().top(),
                                   item.sizeHint().width(), item.height()))
        if key is not None:
            self._preview_tabs[key]=tab
        self.tab_widget.setCurrentIndex(index)
        return tab

    def on_tree_selection_changed(self,item:QTreeWidgetItem|None):
        """左键点对象树项：直接在当前标签页预览"""
        if item is None or self._syncing_tree:
            return
        self.change_timetable()

    def open_preview_in_new_tab(self,item:QTreeWidgetItem):
        """右键菜单：在新标签页预览该项"""
        key=self.preview_key(item)
        if key is None:
            return
        self._syncing_tree=True
        try:
            self.object_tree.setCurrentItem(item)
        finally:
            self._syncing_tree=False
        self.new_preview_tab(key,item.text(0) or str(key[-1]))
        self.change_timetable()

    def on_object_tree_context_menu(self,pos):
        """右键对象树项：可选择在新标签页或独立窗口预览"""
        item=self.object_tree.itemAt(pos)
        if item is None or self.preview_key(item) is None:
            return
        menu=RoundMenu(parent=self)
        menu.addAction(Action(FluentIcon.TILES,"在新标签页预览",triggered=lambda:self.open_preview_in_new_tab(item)))
        menu.addAction(Action(FluentIcon.LINK,"在新窗口预览",triggered=lambda:self.open_preview_in_new_window(item)))
        menu.exec(self.object_tree.viewport().mapToGlobal(pos))

    def open_preview_in_new_window(self,item:QTreeWidgetItem):
        """右键菜单：在独立窗口预览该项（非模态，不阻塞主窗口）"""
        key=self.preview_key(item)
        if key is None:
            return
        window=PreviewWindow(self,item.text(0) or str(key[-1]))
        window.tab.tree_key=key
        self._syncing_tree=True
        try:
            self.object_tree.setCurrentItem(item)
        finally:
            self._syncing_tree=False
        self._tab_override=window.tab
        try:
            self.change_timetable()
        finally:
            self._tab_override=None
        window.show()
        window.raise_()
        window.activateWindow()

    def _update_preview_nav_buttons(self):
        """按当前标签的历史 / 前进栈显示或隐藏按钮"""
        tab=self.current_tab()
        tab.back_button.setVisible(bool(tab.preview_history))
        tab.forward_button.setVisible(bool(tab.preview_forward))

    def back_to_previous_timetable(self):
        """返回当前标签的上一个预览"""
        tab=self.current_tab()
        current=tab.tree_key
        while tab.preview_history:
            key=tab.preview_history.pop()
            item=self.find_preview_item(key)
            if item is None:
                continue
            if current is not None and current!=key:
                tab.preview_forward.append(current)
            self._syncing_tree=True
            try:
                self.object_tree.setCurrentItem(item)
            finally:
                self._syncing_tree=False
            tab._restoring_preview=True
            try:
                self.change_timetable()
            finally:
                tab._restoring_preview=False
            break
        self._update_preview_nav_buttons()

    def go_to_next_timetable(self):
        """前进到当前标签的下一个预览"""
        tab=self.current_tab()
        current=tab.tree_key
        while tab.preview_forward:
            key=tab.preview_forward.pop()
            item=self.find_preview_item(key)
            if item is None:
                continue
            if current is not None and current!=key:
                tab.preview_history.append(current)
            self._syncing_tree=True
            try:
                self.object_tree.setCurrentItem(item)
            finally:
                self._syncing_tree=False
            tab._restoring_preview=True
            try:
                self.change_timetable()
            finally:
                tab._restoring_preview=False
            break
        self._update_preview_nav_buttons()

    def close_current_preview_tab(self):
        """Ctrl+W：关闭当前标签页"""
        index=self.tab_widget.currentIndex()
        if index>=0:
            self.close_preview_tab(index)

    def close_preview_tab(self,index:int):
        if self.tab_widget.count()<=1:
            Toast.warning("至少保留一个课表预览标签页","",parent=self,duration=2000)
            return
        tab=self.tab_widget.widget(index)
        if isinstance(tab,PreviewTab) and tab.tree_key is not None:
            self._preview_tabs.pop(tab.tree_key,None)
        self.tab_widget.removeTab(index)
        if tab is not None:
            tab.deleteLater()

    def on_preview_tab_changed(self,index:int):
        if index<0:
            return
        tab=self.tab_widget.widget(index)
        if not isinstance(tab,PreviewTab):
            return
        # 切换标签时让共用对象树高亮当前标签对应的项
        if tab.tree_key is not None:
            item=self.find_preview_item(tab.tree_key)
            if item is not None and item is not self.object_tree.currentItem():
                self._syncing_tree=True
                try:
                    self.object_tree.setCurrentItem(item)
                finally:
                    self._syncing_tree=False
        try:
            self.refresh_timetable()
            self.hide_lesson_details()
        except Exception as error:
            logging.debug(f"切换课表预览标签页出错：{error}")

    def __init__(self,parent=None):
        super().__init__(parent=parent)
        # 模块加载时主窗口可能还没应用系统主题，这里按当前实际主题再校正一次配色
        refresh_colors()
        self.setObjectName("Generate")
        main_layout = QVBoxLayout(self)
        self.check_result:dict[Time,bool]={}
        self.failed_reasons:dict[Time,dict[str,set[str]]]={}
        self.conflict_lessons:dict[Time,set[tuple[Class,Time]]]={}
        self.history=TimetableHistory()  # 课表修改历史（撤销/重做）
        self._preview_tabs:dict[tuple,"PreviewTab"]={}  # 预览标识 -> 标签页
        self._syncing_tree=False  # 同步对象树选中态时避免重复开标签
        self._tab_override:PreviewTab|None=None  # 渲染独立预览窗口时临时指定目标标签页

        # === 创建内容容器 ===
        view=QWidget()
        view.setStyleSheet("QWidget{background: transparent}")
        self.layout = QVBoxLayout(view)

        self.operation_layout=QHBoxLayout()
        self.layout.addLayout(self.operation_layout)
        # 新增控件统一放在顶部按钮的下一行，避免第一行过于拥挤
        # 用固定高度的容器包住，防止布局把多余空间分配到这一行
        self.temp_operation_widget=QWidget(view)
        self.temp_operation_widget.setFixedHeight(40)
        self.temp_operation_layout=QHBoxLayout(self.temp_operation_widget)
        self.temp_operation_layout.setContentsMargins(0,0,0,0)
        self.layout.addWidget(self.temp_operation_widget)
        # 生成课程表按钮
        self.generate_button=PrimaryDropDownPushButton()
        self.generate_button.setText("生成课程表")
        self.generate_button.setIcon(FluentIcon.BRUSH)
        self.generate_button.setFixedSize(160,40)
        self.generate_menu=RoundMenu()
        self.generate_school_action=Action("生成全校课表",triggered=lambda :self.generate_timetables("school"))
        self.generate_grade_action=Action("生成本年段课表",triggered=lambda :self.generate_timetables("grade"))
        self.generate_class_action=Action("生成本班课表",triggered=lambda :self.generate_timetables("class"))
        self.generate_custom_action=Action("生成自定义部分课表",triggered=lambda :self.generate_timetables("custom"))
        self.generate_grade_action.setEnabled(False)
        self.generate_class_action.setEnabled(False)
        self.generate_menu.addActions([self.generate_school_action,self.generate_grade_action,self.generate_class_action,self.generate_custom_action])
        self.generate_button.setMenu(self.generate_menu)
        add_widget(self.generate_button,self.operation_layout,0)

        self.clear_button=DropDownPushButton()
        self.clear_button.setText("清空课程表")
        self.clear_button.setIcon(FluentIcon.DELETE)
        self.clear_button.setFixedSize(160,40)
        self.clear_menu=RoundMenu()
        self.clear_school_action=Action("清空全校课表",triggered=lambda:self.clear_timetables("school"))
        self.clear_grade_action=Action("清空本年段课表",triggered=lambda:self.clear_timetables("grade"))
        self.clear_class_action=Action("清空本班课表",triggered=lambda:self.clear_timetables("class"))
        self.clear_custom_action=Action("清空自定义部分课表",triggered=lambda:self.clear_timetables("custom"))
        self.clear_grade_action.setEnabled(False)
        self.clear_class_action.setEnabled(False)
        self.clear_menu.addActions([self.clear_school_action,self.clear_grade_action,self.clear_class_action,self.clear_custom_action])
        self.clear_button.setMenu(self.clear_menu)
        add_widget(self.clear_button,self.operation_layout,0)

        self.save_button=DropDownPushButton()
        self.save_button.setText("导出课程表")
        self.save_button.setToolTip("直接导出最终的Excel课程表表格")
        self.save_button.setIcon(FluentIcon.SAVE)
        self.save_button.setFixedSize(160,40)
        self.save_menu=RoundMenu()
        self.save_menu.addAction(Action("全部导出",triggered=lambda :self.save_timetable("all")))
        self.save_menu.addAction(Action("导出班级课表",triggered=lambda :self.save_timetable("classes")))
        self.save_menu.addAction(Action("导出教师课表",triggered=lambda :self.save_timetable("teachers")))
        self.save_menu.addAction(Action("导出班级总表",triggered=lambda :self.save_timetable("total_classes")))
        self.save_menu.addAction(Action("导出教师总表",triggered=lambda :self.save_timetable("total_teachers")))
        self.save_menu.addSeparator()
        self.save_menu.addAction(Action(QtGui.QIcon("images/cses.png"),"导出CSES课表v1",triggered=lambda :self.save_timetable("cses_v1"),toolTip="可直接导入Class Island、Class Widgets等班级大屏课表软件"))
        self.save_menu.addAction(Action(QtGui.QIcon("images/cses.png"),"导出CSES课表v2",triggered=lambda :self.save_timetable("cses"),toolTip="当前部分软件尚未支持，如课表软件提示导入失败请尝试v1版本导入"))
        self.save_button.setMenu(self.save_menu)
        add_widget(self.save_button,self.operation_layout,0)

        # 检查冲突按钮（与生成/清空一致，支持选择检查范围）
        self.check_conflict_button=DropDownPushButton()
        self.check_conflict_button.setText("检查冲突")
        self.check_conflict_button.setIcon(FluentIcon.SEARCH)
        self.check_conflict_button.setFixedSize(160,40)
        self.check_conflict_menu=RoundMenu()
        self.check_school_action=Action("检查全校课表",triggered=lambda :self.check_conflicts("school"))
        self.check_grade_action=Action("检查本年段课表",triggered=lambda :self.check_conflicts("grade"))
        self.check_class_action=Action("检查本班课表",triggered=lambda :self.check_conflicts("class"))
        self.check_custom_action=Action("检查自定义部分课表",triggered=lambda :self.check_conflicts("custom"))
        self.check_grade_action.setEnabled(False)
        self.check_class_action.setEnabled(False)
        self.check_conflict_menu.addActions([self.check_school_action,self.check_grade_action,self.check_class_action,self.check_custom_action])
        self.check_conflict_button.setMenu(self.check_conflict_menu)
        add_widget(self.check_conflict_button,self.operation_layout)

        # 撤销 / 重做
        self.undo_button=TransparentToolButton()
        self.undo_button.setIcon(FluentIcon.CANCEL)
        self.undo_button.setToolTip("撤销")
        self.undo_button.clicked.connect(self.undo)
        add_widget(self.undo_button,self.operation_layout)

        self.redo_button=TransparentToolButton()
        self.redo_button.setIcon(HistoryIcon.REDO)
        self.redo_button.setToolTip("重做")
        self.redo_button.clicked.connect(self.redo)
        add_widget(self.redo_button,self.operation_layout)

        # 快捷键：Ctrl+Z 撤销，Ctrl+Y / Ctrl+Shift+Z 重做
        for shortcut in (QShortcut(QKeySequence(QKeySequence.Undo),self),):
            shortcut.setContext(Qt.WidgetWithChildrenShortcut)
            shortcut.activated.connect(self.undo)
        for shortcut in (QShortcut(QKeySequence(QKeySequence.Redo),self),QShortcut(QKeySequence("Ctrl+Shift+Z"),self)):
            shortcut.setContext(Qt.WidgetWithChildrenShortcut)
            shortcut.activated.connect(self.redo)
        self.refresh_history_actions()

        add_widget(SeparatorWidget(orient=Qt.Vertical),self.operation_layout)
        self.manage_plan_button=PushButton()
        self.manage_plan_button.setText("管理课程表方案")
        self.manage_plan_button.setToolTip("管理已保存的课程表方案（保存、加载、删除、导入、导出）")
        self.manage_plan_button.setIcon(FluentIcon.LIBRARY)
        self.manage_plan_button.setFixedSize(160,40)
        self.manage_plan_button.clicked.connect(self.manage_plan)
        add_widget(self.manage_plan_button,self.operation_layout)

        # 临时课表模式：以保存的方案为基准微调，导出时按调整类型标色
        self.temp_mode=False
        self.temp_plan_name=""
        self.temp_baseline_plan={}
        self.temp_changes={}        # {(班级, 时间): "temp" | "permanent"}
        self.substitutions={}       # {(班级, 时间): {"all"|"sin"|"dou": 代课老师}}
        self.temp_change_kind="temp"
        self.temp_menu=None
        # 第二行：临时课表入口、调课类型、导出配色说明
        self.temp_button=DropDownPushButton()
        self.temp_button.setText("临时课表")
        self.temp_button.setToolTip("以保存的课程表方案为基准临时调课：左键拖动=暂时调课，右键拖动=永久调课，双击课程=代课")
        self.temp_button.setIcon(FluentIcon.CALENDAR)
        self.temp_button.setFixedSize(160,40)
        self.temp_button.pressed.connect(self.rebuild_temp_menu)
        self.rebuild_temp_menu()
        add_widget(self.temp_button,self.temp_operation_layout,10)

        self.temp_legend_label=BodyLabel("导出配色：",self)
        self.temp_legend=make_temp_legend(self)
        self.temp_legend_label.hide()
        self.temp_legend.hide()
        add_widget(self.temp_legend_label,self.temp_operation_layout,0)
        self.temp_operation_layout.addWidget(self.temp_legend)
        self.temp_operation_layout.addStretch(1)

        self.curr_plan=write("当前方案：无",self,self.operation_layout,0)
        self.curr_plan.setFixedHeight(40)
        self.operation_layout.addStretch(1)

        # 课表预览：左侧共用一棵对象树，右侧多标签页各放一张课表（类似资源管理器）
        self.object_splitter=Splitter(Qt.Horizontal)
        self.object_splitter.splitterMoved.connect(self.on_splitter_moved)

        self.object_pane=QWidget()
        self.object_layout=QVBoxLayout(self.object_pane)
        self.object_search=SearchLineEdit()
        self.object_search.textChanged.connect(self.filter_object_tree)
        add_widget(self.object_search,self.object_layout)
        self.object_tree=TreeWidget(self)
        self.object_tree.setHeaderHidden(True)
        self.object_tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.object_tree.currentItemChanged.connect(self.on_tree_selection_changed)
        self.object_tree.customContextMenuRequested.connect(self.on_object_tree_context_menu)
        # 右键只弹菜单，不改变对象树的当前项/选中态
        self.object_tree.viewport().installEventFilter(self)
        add_widget(self.object_tree,self.object_layout,0)
        self.object_splitter.addWidget(self.object_pane)
        self.show_object_tree()

        self.tab_widget=_BareRoundTabWidget(self)
        self.tab_widget.setTabsClosable(True)
        self.tab_widget.setMovable(True)
        self.tab_widget.tabCloseRequested.connect(self.close_preview_tab)
        self.tab_widget.currentChanged.connect(self.on_preview_tab_changed)
        # RoundTabWidget 自带新建标签按钮，无需再放到角标位置
        self.tab_widget.tabBar.setAddButtonVisible(True)
        self.tab_widget.tabAddRequested.connect(lambda:self.new_preview_tab())
        # 标签页快捷键：Ctrl+T 新建、Ctrl+W 关闭（Ctrl+Tab / Ctrl+Shift+Tab 切换由 RoundTabWidget 内置）
        for sequence,slot in (("Ctrl+T",lambda:self.new_preview_tab()),("Ctrl+W",self.close_current_preview_tab)):
            shortcut=QShortcut(QKeySequence(sequence),self)
            shortcut.setContext(Qt.WidgetWithChildrenShortcut)
            shortcut.activated.connect(slot)
        self.object_splitter.addWidget(self.tab_widget)

        # 标签栏横跨整个 splitter：tab_widget 实际只装右侧课表页，
        # 但视觉上每个标签都像一个"对象树 + 课表"的完整页面
        self.preview_host=PreviewTabHost(self.tab_widget,self.object_splitter,self)
        add_widget(self.preview_host,self.layout,0)
        self.new_preview_tab()

        # splitter 必须在两块窗格都加入、且宿主完成首次布局后再恢复上次比例，
        # 否则只有 object_pane 时保存的状态无法应用。
        if cfg.object_splitter_state.value:
            byte_array=QByteArray.fromBase64(cfg.object_splitter_state.value.encode())
            QTimer.singleShot(0,lambda: self.object_splitter.restoreState(byte_array))

        # === 设置滚动区域内容 ===
        main_layout.addWidget(view)
        # 检查是否已配置课程信息
        if not cfg.lessons_info.value:
            Toast.error("请先在设置页面配置课程信息","",duration=-1,parent=self)
            self.setEnabled(False)

        self.progress_toast=Toast.info("正在生成课程表","",duration=-1,parent=self,position=ToastPosition.BOTTOM,isClosable=False)
        self.progress_bar=ProgressBar()
        self.progress_bar.setFixedWidth(400)
        self.progress_bar.setMaximum(100)
        self.progress_toast.addWidget(self.progress_bar,alignment=Qt.AlignCenter)

        self.log_label:BodyLabel=BodyLabel()
        self.progress_toast.addWidget(self.log_label,alignment=Qt.AlignCenter)
        self.taskbar_progress=TaskbarProgress()  # Windows 任务栏进度条
        self.stop_generate=PushButton()
        self.stop_generate.setText("停止生成")
        self.progress_toast.addWidget(self.stop_generate,alignment=Qt.AlignCenter)
        self.stop_generate.clicked.connect(lambda :setattr(self.generate_thread,"finish",True))
        self.progress_toast.hide()

        # 系统颜色模式热切换后刷新硬编码的高亮配色与图例
        qconfig.themeChangedFinished.connect(self.on_theme_changed)

    def resizeEvent(self, event: QtGui.QResizeEvent, /) -> None:
        # 延迟到下一事件循环，等窗口完成最小化/最大化/还原的状态切换后再重算课表尺寸，
        # 避免在状态转换中间拿到错误的内部尺寸。
        # QTimer.singleShot(50, self.set_timetables_size)
        self.set_timetables_size()
        super().resizeEvent(event)

    def show_object_tree(self):
        self.object_tree.clear()
        self.classes_top_item=QTreeWidgetItem()
        self.classes_top_item.setData(0,Qt.UserRole,"班级课表")
        self.total_left_subjects=0
        self.class_items:dict[QTreeWidgetItem,list[QTreeWidgetItem]]={}
        for grade,classes in cfg.grades_info.value.items():
            grade_item=QTreeWidgetItem()
            grade_item.setData(0,Qt.UserRole,grade)
            self.class_items[grade_item]=[]
            grade_left_subjects=0
            for class_name in classes:
                class_item=QTreeWidgetItem()
                class_item.setData(0,Qt.UserRole,class_name)
                grade_item.addChild(class_item)
                self.class_items[grade_item].append(class_item)
                clas=lesson_info.classes[class_name]
                self.object_tree.setItemWidget(class_item,0,widget_with_badge(class_name,len(clas.left_subjects),self.object_tree.font()))

                grade_left_subjects+=len(clas.left_subjects)
                self.total_left_subjects+=len(clas.left_subjects)
            self.classes_top_item.addChild(grade_item)
            self.object_tree.setItemWidget(grade_item,0,widget_with_badge(grade,grade_left_subjects,self.object_tree.font()))
        self.object_tree.addTopLevelItem(self.classes_top_item)
        self.object_tree.setItemWidget(self.classes_top_item,0,widget_with_badge("班级课表",self.total_left_subjects,self.object_tree.font()))

        self.teachers_top_item=QTreeWidgetItem(["教师课表"])
        for teacher in lesson_info.teacher_names:
            self.teachers_top_item.addChild(QTreeWidgetItem([teacher]))
        self.object_tree.addTopLevelItem(self.teachers_top_item)

        self.subjects_top_item=QTreeWidgetItem(["学科课表"])
        for subject in lesson_info.subject_names:
            self.subjects_top_item.addChild(QTreeWidgetItem([subject]))
        self.object_tree.addTopLevelItem(self.subjects_top_item)

        self.class_total_item=QTreeWidgetItem(["班级总表"])
        self.teacher_total_item=QTreeWidgetItem(["教师总表"])
        self.object_tree.addTopLevelItems([self.class_total_item,self.teacher_total_item])
        self.refresh_object_tree()

    def refresh_object_tree(self,class_names=None):
        """刷新对象树上的剩余课程数徽标；class_names 不为 None 时只重建这些班级的徽标"""
        badge_font=InfoBadge.info(1).font()
        class_names=None if class_names is None else set(class_names)
        self.total_left_subjects=sum(len(clas.left_subjects) for clas in lesson_info.class_lst)
        for grade_item,class_items in self.class_items.items():
            grade_name=grade_item.data(0,Qt.UserRole)
            if class_names is not None and not any(class_item.data(0,Qt.UserRole) in class_names for class_item in class_items):
                continue  # 该年段没有变化的班级，整段都不用重建
            grade_left_subjects=0
            for class_item in class_items:
                class_name=class_item.data(0,Qt.UserRole)
                clas=lesson_info.classes[class_name]
                grade_left_subjects+=len(clas.left_subjects)
                if class_names is not None and class_name not in class_names:
                    continue
                self.object_tree.setItemWidget(class_item,0,widget_with_badge(class_name,len(clas.left_subjects),self.object_tree.font(),badge_font))
            self.object_tree.setItemWidget(grade_item,0,widget_with_badge(grade_name,grade_left_subjects,self.object_tree.font(),badge_font))
        self.object_tree.setItemWidget(self.classes_top_item,0,widget_with_badge("班级课表",self.total_left_subjects,self.object_tree.font(),badge_font))

    def filter_object_tree(self,keyword:str):
        keyword=str(keyword).strip().lower()
        # 班级课表：匹配班级或年级名称
        grade_matches_any=False
        for g in range(self.classes_top_item.childCount()):
            grade_item=self.classes_top_item.child(g)
            grade_match=keyword in grade_item.data(0,Qt.UserRole).lower()
            class_any_match=False
            for c in range(grade_item.childCount()):
                class_item=grade_item.child(c)
                class_match=keyword in class_item.data(0,Qt.UserRole).lower() or grade_match
                class_item.setHidden(not class_match)
                if class_match:
                    class_any_match=True
            grade_item.setHidden(not class_any_match and not grade_match)
            if not grade_item.isHidden():
                grade_matches_any=True
        self.classes_top_item.setHidden(False)

        # 教师课表：匹配教师姓名
        teacher_matches_any=False
        for t in range(self.teachers_top_item.childCount()):
            teacher_item=self.teachers_top_item.child(t)
            match=keyword in teacher_item.text(0).lower()
            teacher_item.setHidden(not match)
            if match:
                teacher_matches_any=True

        # 学科课表：匹配学科名称
        subject_matches_any=False
        for s in range(self.subjects_top_item.childCount()):
            subject_item=self.subjects_top_item.child(s)
            match=keyword in subject_item.text(0).lower()
            subject_item.setHidden(not match)
            if match:
                subject_matches_any=True

        # 总表项目：在搜索时总是显示，便于快速查看
        self.class_total_item.setHidden(False)
        self.teacher_total_item.setHidden(False)

        # 如果有关键字，自动展开匹配项，否则保持默认
        if keyword:
            self.classes_top_item.setExpanded(grade_matches_any)
            for g in range(self.classes_top_item.childCount()):
                grade_item=self.classes_top_item.child(g)
                if not grade_item.isHidden():
                    grade_item.setExpanded(True)
            self.teachers_top_item.setExpanded(teacher_matches_any)
            self.subjects_top_item.setExpanded(subject_matches_any)
        else:
            self.classes_top_item.setExpanded(False)
            for g in range(self.classes_top_item.childCount()):
                self.classes_top_item.child(g).setExpanded(False)
            self.teachers_top_item.setExpanded(False)
            self.subjects_top_item.setExpanded(False)

    def set_timetables_size(self):
        if not hasattr(self,"preview_mode"):
            return
        QApplication.processEvents()
        if self.preview_mode in ["class","teacher","subject"]:
            for row in range(self.timetable_preview.rowCount()):
                self.timetable_preview.setRowHeight(row,(self.timetable_preview.height()-40)//self.timetable_preview.rowCount())
            for col in range(self.timetable_preview.columnCount()):
                self.timetable_preview.setColumnWidth(col,(self.timetable_preview.width()-90)//self.timetable_preview.columnCount())

            self.update_teacher_pane_sizes()
        else:
            for row in range(self.timetable_preview.rowCount()):
                self.timetable_preview.setRowHeight(row,60)
            for col in range(self.timetable_preview.columnCount()):
                self.timetable_preview.setColumnWidth(col,110)

    def update_teacher_pane_sizes(self):
        """教师课表尺寸：
        - 1~2 位老师：每张课表占窗格的一半高度（1 位时下半部分留空）
        - 3 位及以上：固定 40px 行高，整体滚动

        半格模式下标题不参与拉伸、表格高度按半格精确计算，行高随表格自动均分；
        老师多到放不下时才切成滚动模式，保证每张课表都能完整看到、又不会被压扁。
        """
        visible_panes=[(pane_subheader,pane_table) for pane_subheader,pane_table in self.teacher_panes
                       if not pane_table.isHidden()]
        half_mode=len(visible_panes)<=2
        layout=self.teacher_timetable_layout
        for pane_subheader,pane_table in self.teacher_panes:
            # 标题只占自身高度，不要把多出来的空间都吸走（否则表格上方会有一大片空白）
            pane_subheader.setSizePolicy(QSizePolicy.Preferred,QSizePolicy.Fixed)
            pane_table.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Fixed)
        if half_mode:
            # 每位老师占窗格的一半高度：1 位时另外半格由 stretch 占着，
            # 2 位时两格之间还有一条间距，要先把间距扣掉才能正好铺满
            pane_height=self.teacher_scroll.viewport().height() or self.teacher_timetable_pane.height()
            label_height=visible_panes[0][0].sizeHint().height() if visible_panes else 27
            pane_count=max(1,len(visible_panes))
            if pane_count==1:
                block_height=pane_height//2
            else:
                block_height=(pane_height-layout.spacing()*(pane_count-1))//pane_count
            table_height=max(60,block_height-label_height-layout.spacing())
            for pane_subheader,pane_table in visible_panes:
                pane_table.setMinimumHeight(0)
                pane_table.setMaximumHeight(16777215)
                # 行高随表格高度均分
                pane_table.verticalHeader().setSectionResizeMode(QHeaderView.Stretch)
                pane_table.setFixedHeight(table_height)
        else:
            for pane_subheader,pane_table in visible_panes:
                pane_table.verticalHeader().setSectionResizeMode(QHeaderView.Fixed)
                for row in range(pane_table.rowCount()):
                    pane_table.setRowHeight(row,40)
                pane_table.setFixedHeight(max(pane_table.horizontalHeader().height(),15)+pane_table.rowCount()*40+4)
        # 末尾的 stretch：只有 1 位老师时才要（占住另一半窗格，课表贴顶），其余情况去掉
        last_index=layout.count()-1
        if last_index>=0 and layout.itemAt(last_index).spacerItem() is not None:
            layout.takeAt(last_index)
        if half_mode and len(visible_panes)==1:
            layout.addStretch(1)
        # 半格模式内容高度跟随视口，滚动模式把内容撑到实际需要的高度，滚动条才会出现
        content=self.teacher_scroll.widget()
        if half_mode:
            content.setMinimumHeight(0)
        else:
            layout.activate()
            content.setMinimumHeight(layout.minimumSize().height())

    def on_splitter_moved(self):
        cfg.preview_splitter_state.value=bytes(self.preview_splitter.saveState().toBase64()).decode()
        cfg.object_splitter_state.value=bytes(self.object_splitter.saveState().toBase64()).decode()
        save_settings()
        self.set_timetables_size()

    # ==================== 撤销 / 重做 ====================
    def history_extra(self)->dict:
        """随历史快照一起保存的界面状态"""
        return {"saved":lesson_info.saved,"plan_text":self.curr_plan.text(),
                "temp_changes":dict(self.temp_changes),
                "substitutions":{key:dict(value) for key,value in self.substitutions.items()}}

    def push_history(self,snapshot:tuple|None=None):
        """记录一步可撤销的操作，应在修改课表之前调用"""
        if snapshot is None:
            snapshot=self.history.snapshot(self.history_extra())
        self.history.push(snapshot)
        self.refresh_history_actions()

    def apply_history_extra(self,snapshot:tuple)->bool:
        """恢复随快照保存的界面状态（课表数据由 TimetableHistory 恢复）

        :return: 临时调课记录是否发生变化（仅代课变化时课表 diff 为空，需要额外刷新）
        """
        if "plan_text" in snapshot[1]:
            self.curr_plan.setText(snapshot[1]["plan_text"])
        metadata_changed=False
        if self.temp_mode and "temp_changes" in snapshot[1]:
            new_changes=dict(snapshot[1]["temp_changes"])
            new_substitutions={key:dict(value) for key,value in snapshot[1]["substitutions"].items()}
            metadata_changed=new_changes!=self.temp_changes or new_substitutions!=self.substitutions
            self.temp_changes=new_changes
            self.substitutions=new_substitutions
        return metadata_changed

    def refresh_history_actions(self):
        """根据撤销/重做栈刷新按钮状态"""
        self.undo_button.setEnabled(self.history.can_undo)
        self.redo_button.setEnabled(self.history.can_redo)

    def update_timetable_cells(self,clas:Class,times):
        """只更新课表中发生变化的格子，不重绘整张表"""
        for curr_time in times:
            row,column=curr_time.lesson-1,curr_time.day-1
            subjects=clas.get_lessons(curr_time)
            if not subjects:  # 变成空位：与整体重绘保持一致，不保留单元格
                if self.timetable_preview.cellWidget(row,column) is not None:
                    self.timetable_preview.removeCellWidget(row,column)
                if self.timetable_preview.item(row,column) is not None:
                    self.timetable_preview.takeItem(row,column)
                continue
            item=self.timetable_preview.item(row,column)
            if item is None:  # 该位置原本是空位，没有 item
                item=QTableWidgetItem("")
                item.setTextAlignment(Qt.AlignCenter)
                self.timetable_preview.setItem(row,column,item)
            if len(subjects)>=2:  # 单双周两节课：用上下分隔的控件显示
                sin_text=subjects[0].name+("\n"+clas.get_teacher_names(subjects[0]) if cfg.show_teachers.value else "")
                dou_text=subjects[1].name+("\n"+clas.get_teacher_names(subjects[1]) if cfg.show_teachers.value else "")
                substitute_texts=self.substitution_texts(clas,curr_time)
                if substitute_texts.get("sin"):
                    sin_text+="\n"+substitute_texts["sin"]
                if substitute_texts.get("dou"):
                    dou_text+="\n"+substitute_texts["dou"]
                widget=sindou_widget(sin_text,dou_text,self.timetable_preview.font())
                # 临时模式下让鼠标事件穿透到表格，双击才能设置代课
                widget.setAttribute(Qt.WA_TransparentForMouseEvents,self.temp_mode)
                self.timetable_preview.setCellWidget(row,column,widget)
                item.setText("")
            else:
                if self.timetable_preview.cellWidget(row,column) is not None:
                    self.timetable_preview.removeCellWidget(row,column)
                cell_text=str(subjects[0])+("\n"+clas.get_teacher_names(subjects[0]) if cfg.show_teachers.value else "")
                substitute_texts=self.substitution_texts(clas,curr_time)
                if substitute_texts.get("all"):
                    cell_text+="\n"+substitute_texts["all"]
                item.setText(cell_text)
            item.setData(Qt.UserRole,item.text())
        self.apply_temp_cell_styles()

    def on_history_restored(self,changed:dict[str,set[Time]]|None=None,metadata_changed=False):
        """撤销/重做后刷新界面：只更新发生变化的部分"""
        self.hide_lesson_details()
        self.refresh_history_actions()
        if not changed:  # 不知道变化范围时才整体刷新
            self.refresh_object_tree()
            self.refresh_timetable()
            return
        changed={class_name:times for class_name,times in changed.items() if times}
        if not changed:
            if metadata_changed:  # 仅代课等临时记录变化，课表内容没变
                self.refresh_timetable(False)
            return
        self.refresh_object_tree(changed.keys())  # 只重建受影响班级的徽标
        if getattr(self,"preview_mode",None)=="class":
            times=changed.get(self.preview_object.name)
            if times:
                self.update_timetable_cells(self.preview_object,times)  # 只改变化的格子
                self.show_stored_lesson_cards()  # 暂存区剩余数量可能变化
        else:
            self.refresh_timetable()  # 教师/学科/总表预览无法按格更新

    def undo(self):
        """撤销上一步对课表的修改"""
        if not self.history.can_undo or not self.generate_button.isEnabled():
            return  # 没有可撤销的操作或正在生成课程表
        result=self.history.undo(self.history.snapshot(self.history_extra()))
        if result is None:
            return
        metadata_changed=self.apply_history_extra(result[0])
        self.on_history_restored(result[1],metadata_changed)
        logging.info(f"已撤销上一步操作，还可撤销 {len(self.history.undo_stack)} 步")

    def redo(self):
        """重做被撤销的修改"""
        if not self.history.can_redo or not self.generate_button.isEnabled():
            return  # 没有可重做的操作或正在生成课程表
        result=self.history.redo(self.history.snapshot(self.history_extra()))
        if result is None:
            return
        metadata_changed=self.apply_history_extra(result[0])
        self.on_history_restored(result[1],metadata_changed)
        logging.info(f"已重做一步操作，还可重做 {len(self.history.redo_stack)} 步")

    def clear_timetables(self,clear_object):
        if not lesson_info.saved:
            msgbox=MessageBox("确定清空课程表？","这会使所选范围内班级课表的所有修改丢失，建议先保存当前课程表方案，是否继续清空？",self)
            if not msgbox.exec():
                return

        if clear_object=="school":
            logging.info("清空全校课表")
            class_lst=lesson_info.class_lst
        elif clear_object=="grade":
            logging.info("清空年段课表")
            if self.preview_mode=="grade":
                class_lst=[lesson_info.classes[class_name] for class_name in cfg.grades_info.value[self.preview_object]]
            else:
                for grade,class_names in cfg.grades_info.value.items():
                    if self.preview_object.name in class_names:
                        class_lst=[lesson_info.classes[class_name] for class_name in class_names]
                        break
        elif clear_object=="class":
            logging.info("清空班级课表")
            class_lst=[self.preview_object]
        elif clear_object=="custom":
            logging.info("自定义清空课表")
            custom_msgbox=SelectCustomClassesMsgbox("clear",self)
            if not custom_msgbox.exec():
                return
            class_lst=[]
            for item in custom_msgbox.class_combo.selectedItems():
                class_lst.append(lesson_info.classes[item.text])

        before=self.history.snapshot(self.history_extra())
        self.push_history(before)
        for clas in class_lst:
            clas.reset()
        self.record_temp_changes(before)
        self.refresh_timetable()
        self.refresh_object_tree()

    def generate_timetables(self,generate_object):
        if self.temp_mode:
            Toast.warning("临时课表模式下不能生成课表","请先退出临时课表模式",parent=self,duration=2000)
            return
        try:
            logging.debug(f"当前配置：{len(lesson_info.class_names)}个班级，{len(lesson_info.subjects)}个科目，{len(lesson_info.teachers)}个老师")

            if not lesson_info.saved:
                msgbox=MessageBox("确定重新生成课程表？","重新生成会使所选范围内班级课表的所有修改丢失，建议先保存当前课程表方案，是否继续重新生成？",self)
                if not msgbox.exec():
                    return

            if generate_object=="school":
                logging.info("生成全校课表")
                class_lst=lesson_info.class_lst
            elif generate_object=="grade":
                logging.info("生成年段课表")
                class_lst=self.preview_grade.classes
            elif generate_object=="class":
                logging.info("生成班级课表")
                class_lst=[self.preview_object]
            elif generate_object=="custom":
                logging.info("自定义生成课表")
                custom_msgbox=SelectCustomClassesMsgbox("generate",self)
                if not custom_msgbox.exec():
                    return
                class_lst=custom_msgbox.class_combo.checkedClasses()

            self.push_history()
            # 禁用生成按钮防止重复点击
            self.generate_button.setEnabled(False)
            self.manage_plan_button.setEnabled(False)
            self.check_conflict_button.setEnabled(False)
            self.progress_toast.show()
            self.progress_bar.setValue(0)
            # 任务栏图标上同步显示进度（绑定主窗口，先滚动，拿到具体进度后切百分比）
            self.taskbar_progress.bind(self.window())
            self.taskbar_progress.set_indeterminate()

            # 创建并启动线程
            self.generate_start_time=time.time()
            self.generate_thread=GenerateThread(class_lst)
            self.generate_thread.finished_signal.connect(self.on_generation_finished)
            self.generate_thread.progress_signal.connect(self.on_progress_update)
            QTimer.singleShot(500,self.generate_thread.start)
            logging.info("课程表生成线程已启动")
        except Exception as error:
            e=traceback.format_exc()
            logging.critical(f"生成课程表出错：\n{e}")
            self.taskbar_progress.clear()
            show_error(self,error)

    def is_window_in_background(self) -> bool:
        """判断应用窗口是否处于后台（最小化/隐藏/被其他程序遮挡），用于决定是否需要系统通知"""
        try:
            app=QApplication.instance()
            # 应用整体未处于激活状态：用户切到其他程序，或窗口已最小化到任务栏
            if app is not None and app.applicationState()!=Qt.ApplicationActive:
                return True
            main_window=self.window()
            # 主窗口被最小化或隐藏（兼容无边框窗口最小化后激活状态未同步的情况）
            return bool(main_window.isMinimized()
                        or (main_window.windowState() & Qt.WindowMinimized)
                        or not main_window.isVisible())
        except Exception as error:
            logging.warning(f"判断窗口状态失败：{error}")
            return False

    def on_generation_finished(self,skipped_lessons:set[tuple[Class,Time]]):
        logging.info("排课已完成")
        # 仅在应用窗口处于后台（最小化/被其他程序遮挡/隐藏）时才发送系统通知，聚焦时用应用内 Toast 提示即可
        if self.is_window_in_background():
            if skipped_lessons:
                skipped_text="、".join(f"{clas} {time}" for clas,time in list(skipped_lessons)[:3])
                notify_message=f"课表生成完成，有 {len(skipped_lessons)} 节课未自动安排"
                notify_message+=f"：{skipped_text}" if len(skipped_lessons)<=3 else f"，如 {skipped_text}"
                notify_message+="，请手动调整"
            else:
                notify_message="所有课程均已安排完成"
            send_system_notification("排课完成",notify_message)

        Toast.success("自动排课完成","跳过了以下课程：\n"+"\n".join([f"{clas} {time}" for clas,time in skipped_lessons]) if skipped_lessons else "没有跳过课程",duration=-1 if skipped_lessons else 4000,parent=self)
        lesson_info.saved=False
        self.generate_button.setEnabled(True)
        self.check_conflict_button.setEnabled(True)
        self.manage_plan_button.setEnabled(True)
        self.curr_plan.setText("当前方案：未保存")
        self.progress_toast.hide()
        self.taskbar_progress.clear()
        self.refresh_object_tree()
        self.refresh_timetable()

    def check_conflicts(self,check_object):
        """一键检查课表冲突，支持选择检查范围，可跳转到冲突位置"""
        try:
            if check_object=="school":
                logging.info("检查全校课表冲突")
                classes=lesson_info.class_lst
                scope_name="全校"
            elif check_object=="grade":
                logging.info("检查本年段课表冲突")
                classes=self.preview_grade.classes
                scope_name=self.preview_grade.name
            elif check_object=="class":
                logging.info("检查本班课表冲突")
                classes=[self.preview_object]
                scope_name=str(self.preview_object)
            else:
                logging.info("自定义检查部分课表冲突")
                custom_msgbox=SelectCustomClassesMsgbox("check",self)
                if not custom_msgbox.exec():
                    return
                classes=custom_msgbox.class_combo.checkedClasses()
                scope_name="自定义部分班级"
            conflicts=check_all_conflicts(classes)
            logging.info(f"冲突检查完成，共发现 {len(conflicts)} 处冲突")
            dialog=CheckConflictMsgbox(conflicts,self,scope_name,classes)
            if dialog.exec() and dialog.selected_conflict is not None:
                conflict=dialog.selected_conflict
                logging.info(f"跳转到冲突位置：{conflict.clas} {conflict.time}")
                self.goto_class_lesson(conflict.clas,conflict.time)
        except Exception as error:
            e=traceback.format_exc()
            logging.critical(f"检查冲突出错：{e}")
            show_error(self,error)

    def show_check_result(self,source_subjects:list[Subject],source_time:Time|None,exchange:bool=True):
        clas=self.preview_object
        rows=self.timetable_preview.rowCount()
        cols=self.timetable_preview.columnCount()
        # 由后端计算每个位置能否放置，这里只负责染色
        self.check_result,self.failed_reasons,self.conflict_lessons=check_placement(clas,source_subjects,source_time,exchange)
        for j in range(cols):
            for i in range(rows):
                target_time=Time(j+1,i+1)
                target_subjects=clas.get_lessons(target_time)
                can_place=self.check_result[target_time]
                # 获取或创建 item，然后设置背景色
                item=self.timetable_preview.item(i,j)
                if not item:
                    item=QTableWidgetItem("")
                    item.setTextAlignment(Qt.AlignCenter)
                    self.timetable_preview.setItem(i,j,item)
                if target_subjects==source_subjects:
                    item.setBackground(colors["same"])
                    self.check_result[target_time]=False
                    item.setToolTip("相同学科")
                elif can_place:
                    item.setBackground(colors["yes"])
                    item.setToolTip("可以调课")
                else:
                    item.setBackground(colors["no"])
                    reason_str=""
                    for lesson,reasons in self.failed_reasons[target_time].items():
                        if not reasons:
                            continue
                        reason_str+=lesson+"：\n - "+"\n - ".join(reasons)+"\n\n"
                    item.setToolTip("不可调课，原因：\n"+reason_str[:-2])
        if exchange and source_time:
            source_item=self.timetable_preview.item(source_time.lesson-1,source_time.day-1)
            if source_item:
                source_item.setBackground(colors["curr"])
                source_item.setToolTip("当前选中（再次点击可取消）")
        self.timetable_legend.show()

    def on_drag_move(self,curr_item:QTableWidgetItem):
        if not curr_item:
            return
        curr_time=Time(curr_item.column()+1,curr_item.row()+1)
        self.show_lesson_details(self.preview_object.get_lessons(curr_time),curr_time)

    def on_stored_lesson_dragmove(self,target_subject:Subject):
        """暂存区卡片在课表上移动时，检查每个位置能否放入"""
        try:
            if self.preview_mode!="class":
                return
            self.show_check_result([target_subject],None,exchange=False)
        except Exception as error:
            logging.debug(f"暂存课程拖拽预览出错：{error}")

    def create_teacher_pane(self)->tuple:
        """新建一组"教师课表"标题与课表（联合授课时每位老师各一张，按需创建）"""
        pane_subheader=subheader("教师课程表",self,self.teacher_timetable_layout,0)
        pane_table=FontTableWidget()
        pane_table.setFont(QFont("Microsoft YaHei",7))
        pane_table.horizontalHeader().setFixedHeight(15)
        # 列宽随面板宽度均分，避免出现横向滚动条；表格高度由内容决定（见 set_timetables_size）
        pane_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        pane_table.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        pane_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        pane_table.verticalHeader().setVisible(False)
        pane_table.itemDoubleClicked.connect(self.jump_to_class_from_cell)
        # 间距由布局统一设置，隐藏的面板就不会留下多余的空白
        self.teacher_timetable_layout.addWidget(pane_table)
        pane_subheader.hide()
        pane_table.hide()
        return pane_subheader,pane_table

    def teacher_pane_at(self,index:int)->tuple:
        """取第 index 组教师课表面板，数量不够时自动新建"""
        while len(self.teacher_panes)<=index:
            self.teacher_panes.append(self.create_teacher_pane())
        return self.teacher_panes[index]

    def show_lesson_details(self,source_subjects:list[Subject],curr_time:Time|None,exchange:bool=True):
        try:
            if self.preview_mode!="class" or not source_subjects:
                return
            clas=self.preview_object
            # 记录本次高亮的参数，主题切换时用新配色重绘
            self._last_details_args=(source_subjects,curr_time,exchange)
            self.show_check_result(source_subjects,curr_time,exchange)

            # 右侧预览：每位任课老师各显示一张课表，联合授课时可以看到所有老师的安排
            week_labels=["单周","双周"] if len(source_subjects)==2 else [""]
            teacher_panes=[]
            for week_label,source_subject in zip(week_labels,source_subjects):
                for subject_teacher in clas.get_teachers(source_subject):
                    title=f"{week_label} {subject_teacher.name} 课程表" if week_label else f"{subject_teacher.name} 课程表"
                    teacher_panes.append((title,subject_teacher))
            for index,(title,subject_teacher) in enumerate(teacher_panes):
                pane_subheader,pane_table=self.teacher_pane_at(index)
                pane_subheader.setText(title)
                pane_subheader.show()
                pane_table.show()
                display_teachers_timetable(subject_teacher,pane_table,False)
                self.teacher_pane_teachers[pane_table]=subject_teacher
                if curr_time:
                    pane_item=pane_table.item(curr_time.lesson-1,curr_time.day-1)
                    if pane_item:
                        pane_item.setBackground(colors["curr"])
            # 多余的课表面板（上次显示联合授课留下的）隐藏掉
            for pane_subheader,pane_table in self.teacher_panes[len(teacher_panes):]:
                pane_subheader.hide()
                pane_table.hide()
                self.teacher_pane_teachers.pop(pane_table,None)
            if not teacher_panes:
                self.teacher_timetable_pane.hide()
                return
            self.teacher_timetable_pane.show()
            self.set_timetables_size()
        except Exception as error:
            e=traceback.format_exc()
            logging.critical(f"点击课程表出错：\n{e}")
            show_error(self,error)

    def hide_lesson_details(self):
        """清除课表所有高亮颜色"""
        try:
            for j in range(self.timetable_preview.columnCount()):
                for i in range(self.timetable_preview.rowCount()):
                    item=self.timetable_preview.item(i,j)
                    if item:
                        item.setBackground(QtGui.QBrush(Qt.NoBrush))
                        item.setToolTip("")
            self._active_stored_subject=None
            self._last_details_args=None
            self.timetable_legend.hide()
            self.teacher_timetable_pane.hide()
            self.apply_temp_cell_styles()  # 恢复调课/代课的导出配色
        except Exception as error:
            logging.debug(f"清除课表高亮出错：{error}")

    def on_theme_changed(self):
        """系统颜色模式热切换后：刷新高亮配色、图例色块，并用新配色重绘当前高亮"""
        try:
            refresh_colors()
            for legend in (self.timetable_legend,getattr(self,"temp_legend",None)):
                for key, swatch in getattr(legend, "swatches", {}).items():
                    swatch.set_color(colors[key])
            args = getattr(self, "_last_details_args", None)
            if args and getattr(self, "preview_mode", None) == "class":
                self.show_lesson_details(*args)
            else:
                self.apply_temp_cell_styles()
        except Exception as error:
            logging.debug(f"主题切换后刷新课表高亮失败：{error}")

    def on_timetable_preview_clicked(self):
        """选中项变化时显示课程详情（同一格上再次点击不会触发该信号）"""
        if self.preview_mode!="class":
            return
        curr_item=self.timetable_preview.currentItem()
        if not curr_item:
            return
        if curr_item.background()==colors["curr"]:
            self.hide_lesson_details()
            return
        curr_time=Time(curr_item.column()+1,curr_item.row()+1)
        self.show_lesson_details(self.preview_object.get_lessons(curr_time),curr_time)

    def on_timetable_preview_reclicked(self,item:QTableWidgetItem):
        """再次单击当前单元格：在"选中"与"取消选中"之间切换"""
        try:
            if self.preview_mode!="class" or item is None:
                return
            curr_item=self.timetable_preview.currentItem()
            if curr_item is not item:
                return
            curr_time=Time(item.column()+1,item.row()+1)
            if curr_item.background()==colors["curr"]:  # 已选中 -> 取消选中
                self.hide_lesson_details()
                logging.debug(f"取消选中 {curr_time}")
                return
            self.show_lesson_details(self.preview_object.get_lessons(curr_time),curr_time)  # 未选中 -> 重新选中
        except Exception as error:
            logging.debug(f"取消选中课程出错：{error}")

    def collect_double_clicked_lessons(self,item:QTableWidgetItem)->tuple[str,list[tuple[Class,Subject,Time]]]:
        """收集双击位置上可跳转的课程，返回(弹窗标题,课程列表)"""
        try:
            table=self.sender()
            if table is self.timetable_preview:  # 主预览区
                if self.preview_mode=="teacher" and isinstance(self.preview_object,Teacher):
                    lessons=get_teacher_lessons_at_cell(self.preview_object,item.row(),item.column())
                    return f"{self.preview_object.name}老师在该位置共有{len(lessons)}节课",lessons
                if self.preview_mode=="subject" and isinstance(self.preview_object,Subject):
                    lessons=get_subject_lessons_at_cell(self.preview_object,item.row(),item.column(),self.preview_class_scope.checkedClasses())
                    return f"{self.preview_object.name}在该位置共有{len(lessons)}节课",lessons
                return "",[]
            teacher=self.teacher_pane_teachers.get(table) if isinstance(table,QTableWidget) else None  # 右侧任课教师课程表
            if teacher is None:
                return "",[]
            lessons=get_teacher_lessons_at_cell(teacher,item.row(),item.column())
            return f"{teacher.name}老师在该位置共有{len(lessons)}节课",lessons
        except Exception as error:
            logging.debug(f"收集双击位置的课程出错：{error}")
        return "",[]

    def jump_to_class_from_cell(self,item:QTableWidgetItem):
        """双击课程表上的课程时，跳转到对应班级的对应课程"""
        try:
            if item is None:
                return
            if self.temp_mode and self.sender() is self.timetable_preview and getattr(self,"preview_mode",None)=="class":
                return  # 临时模式下双击用于设置代课（由 viewport 的事件过滤器处理）
            title,lessons=self.collect_double_clicked_lessons(item)
            if not lessons:
                if self.sender() is not self.timetable_preview or self.preview_mode not in ("teacher","subject"):
                    return  # 班级课表/未知来源：不需要跳转，也不提示
                logging.info("双击的位置没有课程，无需跳转")
                return
            if len(lessons)>1:  # 该位置有多节课，让用户选择跳转到哪一节
                dialog=ChooseLessonMsgbox(title,lessons,self)
                if not dialog.exec() or dialog.selected_lesson is None:
                    logging.info("用户取消了跳转到班级课程")
                    return
                clas,subject,curr_time=dialog.selected_lesson
            else:
                clas,subject,curr_time=lessons[0]
            logging.info(f"跳转到 {clas} 在 {curr_time} 的 {subject} 课")
            self.goto_class_lesson(clas,curr_time)
        except Exception as error:
            e=traceback.format_exc()
            logging.critical(f"跳转到班级课程出错：\n{e}")
            show_error(self,error)

    def find_class_item(self,class_name:str)->tuple[QTreeWidgetItem|None,QTreeWidgetItem|None]:
        """在对象树中查找班级所在项，返回(年级项,班级项)"""
        for grade_item,class_items in self.class_items.items():
            for class_item in class_items:
                if class_item.data(0,Qt.UserRole)==class_name:
                    return grade_item,class_item
        return None,None

    def goto_class_lesson(self,clas:Class,curr_time:Time):
        """切换到指定班级的课程表并选中指定位置"""
        try:
            grade_item,class_item=self.find_class_item(clas.name)
            if class_item is None:
                logging.warning(f"对象树中未找到班级 {clas.name}，无法跳转")
                return
            if class_item.isHidden():  # 被搜索关键字隐藏时清空搜索
                self.object_search.clear()
            if grade_item is not None:
                grade_item.setExpanded(True)
            self.classes_top_item.setExpanded(True)
            if self.object_tree.currentItem() is class_item:
                self.change_timetable()
            else:
                self.object_tree.setCurrentItem(class_item)
            self.object_tree.scrollToItem(class_item)
            target_time=curr_time.all_week
            self.timetable_preview.setCurrentCell(target_time.lesson-1,target_time.day-1)
            self.timetable_preview.setFocus()
        except Exception as error:
            logging.debug(f"跳转到班级 {clas.name} 出错：{error}")
            raise

    def on_storage_dropped(self):
        if self.preview_mode!="class":
            return
        dragged_item=self.timetable_preview.get_dragged_item()
        if dragged_item:
            self.store_lesson(dragged_item)

    def show_stored_lesson_cards(self):
        self.store_lesson_subheader.show()
        self.lesson_storage_pane.show()
        for card in self.stored_lesson_cards:
            self.lesson_storage_layout.removeWidget(card)
            card.deleteLater()
        self.stored_lesson_cards.clear()
        # 相同科目整合为一张卡片（按名称去重，保持原顺序），badge 标注剩余数量
        unique_subjects=list(dict.fromkeys(self.preview_object.left_subjects))
        for subject in unique_subjects:
            remain_num=self.preview_object.get_subject_left_num(subject)
            card=DraggableLessonCard(subject,self.preview_object.get_teacher_names(subject),remain_num=remain_num)
            # 点击或开始拖拽卡片时在课表立刻高亮能否放入
            card.card_activated.connect(self.on_stored_card_activated)
            card.drag_started.connect(self.on_drag_started)
            self.lesson_storage_layout.addWidget(card)
            self.stored_lesson_cards.append(card)

    def on_stored_card_activated(self,mode:str,target_subject:Subject):
        """用户点击或开始拖拽暂存卡片时：立刻在课表上染色显示能否放入"""
        try:
            if self.preview_mode!="class":
                return
            if mode=="click" and self._active_stored_subject==target_subject:
                self.hide_lesson_details()
                return
            # 记录当前激活的课程
            self._active_stored_subject=target_subject
            # 用 exchange=False 遍历高亮（只看每个目标位置能否放入）
            self.show_lesson_details([target_subject],None,exchange=False)
            logging.debug(f"激活暂存卡片：{target_subject}，已更新课表高亮")
        except Exception as error:
            logging.debug(f"激活暂存卡片高亮出错：{error}")

    def add_stored_lesson_to_timetable(self,target_pos:tuple):
        """将暂存区的一张课程卡片添加到课程表目标位置 (row,col)"""
        try:
            if self.preview_mode!="class":
                return
            dragged_card=TimeTableWidget._dragged_card
            if not dragged_card:
                return
            row,col=target_pos
            clas=self.preview_object
            target_time=Time(col+1,row+1)
            source_subject=dragged_card.subject
            logging.info(f"将暂存课程拖入课表位置：{target_time}")
            
            # 先检查新课程能否放入（不管目标位置是否已有课程）
            force=False
            before=self.history.snapshot(self.history_extra())
            if not self.check_result[target_time]:
                if not self.ask_force(target_time):
                    return
                else:
                    force=True
            self.push_history(before)
            # 目标位置已有课程：先把原课程移入暂存区
            target_subjects=clas.get_lessons(target_time)
            if len(target_subjects)==1 and target_subjects[0] in self.preview_object.half_subjects and not force and check(clas,target_time.dou_week,source_subject):
                clas.add_lesson(target_time.dou_week,source_subject)
            elif not target_subjects and source_subject in self.preview_object.half_subjects:
                clas.add_lesson(target_time.sin_week,source_subject)
            else:
                logging.debug(f"目标位置已有课程，先将其移入暂存区")
                clas.remove_lesson(target_time)
                self.show_stored_lesson_cards()
                # 添加新课程
                clas.add_lesson(target_time,source_subject)
            # 并课课程：并课班级也放入对应课程（并课班级要在同一时间上这门课）
            add_merged_lesson(clas,target_time,source_subject)
            self.record_temp_changes(before)
            self.refresh_object_tree()
            self.refresh_timetable(False)
            self.show_lesson_details(clas.get_lessons(target_time),target_time)
            self.set_timetables_size()
            lesson_info.saved=False
            logging.info(f"暂存课程成功放入课表")
        except Exception as error:
            e=traceback.format_exc()
            logging.critical(f"添加暂存课程出错：\n{e}")
            show_error(self,error)

    def move_lesson_to_empty(self,target_pos:tuple):
        """表格内：将被拖的课程移动到空位 (row,col)"""
        try:
            if self.preview_mode!="class":
                return
            source_item=TimeTableWidget._drag_source_item
            if not source_item:
                return
            row,col=target_pos
            clas=self.preview_object
            target_time=Time(col+1,row+1)
            source_time=Time(source_item.column()+1,source_item.row()+1)
            logging.info(f"移动课程：{source_time} 到 {target_time}")
            
            # 目标位置已有课程：不应走此分支（已有课程走 exchange_lesson）
            if clas.get_lessons(target_time):
                return
            source_subjects=clas.get_lessons(source_time)
            if not source_subjects:
                return
            before=self.history.snapshot(self.history_extra())
            # 检查能否放下
            if not self.check_result[target_time]:
                logging.info(f"课程不能移动到目标位置")
                if not self.ask_force(target_time):
                    return
            self.push_history(before)
            # 先移除源位置，再添加到目标位置
            clas.remove_lesson(source_time)
            for s in source_subjects:
                clas.add_lesson(target_time,s)
            # 并课课程：并课班级的对应课程跟着一起移动
            adjust_merged_lessons(clas,source_time,target_time,source_subjects)
            self.record_temp_changes(before)
            self.refresh_timetable()
            self.show_lesson_details(source_subjects,target_time)
            lesson_info.saved=False
            logging.info(f"课程移动成功")
        except Exception as error:
            e=traceback.format_exc()
            logging.critical(f"移动课程出错：\n{e}")
            show_error(self,error)

    def store_lesson(self,lesson_item:QTableWidgetItem):
        try:
            curr_time=Time(lesson_item.column()+1,lesson_item.row()+1)
            subjects=self.preview_object.get_lessons(curr_time)
            if not subjects or (curr_time,subjects[0]) in self.preview_object.set_lessons.items():
                return
            before=self.history.snapshot(self.history_extra())
            self.push_history(before)
            self.preview_object.remove_lesson(curr_time)
            # 并课课程：并课班级的对应课程跟着一起收回暂存区
            store_merged_lessons(self.preview_object,curr_time,subjects)
            self.record_temp_changes(before)
            self.refresh_timetable()
            lesson_info.saved=False
            self.refresh_object_tree()
        except RuntimeError:
            pass

    def exchange_lessons(self,target_item:QTableWidgetItem):
        try:
            if self.preview_mode!="class":
                return
            curr_item=self.timetable_preview.currentItem()
            if not curr_item:
                return
            clas=self.preview_object
            curr_time=Time(curr_item.column()+1,curr_item.row()+1)
            curr_subjects=clas.get_lessons(curr_time)
            target_time=Time(target_item.column()+1,target_item.row()+1)
            target_subjects=clas.get_lessons(target_time)
            
            logging.info(f"交换课程：{curr_time} 与 {target_time}")
            
            before=self.history.snapshot(self.history_extra())
            if not self.check_result[target_time]:
                if curr_subjects==target_subjects or not self.ask_force(target_time):
                    return
            self.push_history(before)
            clas.exchange_lessons(curr_time,target_time)
            # 并课课程：并课班级的对应课程跟着一起调整（两个方向上的课程都要跟）
            adjust_merged_lessons(clas,curr_time,target_time,curr_subjects)
            adjust_merged_lessons(clas,target_time,curr_time,target_subjects)
            self.record_temp_changes(before)

            self.refresh_timetable(False)
            self.refresh_object_tree()
            self.timetable_preview.setCurrentCell(target_time.lesson-1,target_time.day-1)
            self.show_lesson_details(curr_subjects,target_time)
            self.set_timetables_size()
            lesson_info.saved=False
            logging.info(f"课程交换成功")
        except Exception as error:
            e=traceback.format_exc()
            logging.critical(f"交换课程出错：\n{e}")
            show_error(self,error)

    def refresh_timetable(self,set_size=True):
        if not hasattr(self,"preview_mode"):
            return
        if self.preview_mode=="total_classes":
            display_df_in_table(self.timetable_preview,class_total_dataframe())
            self.store_lesson_subheader.hide()
            self.lesson_storage_pane.hide()
            self.timetable_legend.hide()
            if set_size:
                self.set_timetables_size()
        elif self.preview_mode=="total_teachers":
            display_df_in_table(self.timetable_preview,teacher_total_dataframe())
            self.store_lesson_subheader.hide()
            self.lesson_storage_pane.hide()
            self.timetable_legend.hide()
            if set_size:
                self.set_timetables_size()
        elif self.preview_mode=="teacher":
            self.store_lesson_subheader.hide()
            self.lesson_storage_pane.hide()
            display_teachers_timetable(self.preview_object,self.timetable_preview)
            self.timetable_legend.hide()
            if set_size:
                self.set_timetables_size()
        elif self.preview_mode=="class":
            display_df_in_table(self.timetable_preview,self.preview_object.timetable_dataframe)
            for day in range(1,6):
                for lesson in range(1,cfg.day_class_num+1):
                    curr_time=Time(day,lesson)
                    curr_item=self.timetable_preview.item(lesson-1,day-1)
                    if not curr_item:
                        continue
                    curr_subjects=self.preview_object.get_lessons(curr_time)
                    substitute_texts=self.substitution_texts(self.preview_object,curr_time)
                    if len(curr_subjects)<2:
                        if substitute_texts.get("all"):
                            curr_item.setText(curr_item.text()+"\n"+substitute_texts["all"])
                        curr_item.setData(Qt.UserRole,curr_item.text())
                        continue
                    sin_text=curr_subjects[0].name+("\n"+self.preview_object.get_teacher_names(curr_subjects[0]) if cfg.show_teachers.value else "")
                    dou_text=curr_subjects[1].name+("\n"+self.preview_object.get_teacher_names(curr_subjects[1]) if cfg.show_teachers.value else "")
                    if substitute_texts.get("sin"):
                        sin_text+="\n"+substitute_texts["sin"]
                    if substitute_texts.get("dou"):
                        dou_text+="\n"+substitute_texts["dou"]
                    widget=sindou_widget(sin_text,dou_text,self.timetable_preview.font())
                    widget.setAttribute(Qt.WA_TransparentForMouseEvents,self.temp_mode)
                    self.timetable_preview.setCellWidget(lesson-1,day-1,widget)
                    curr_item.setText("")
                    curr_item.setData(Qt.UserRole,curr_item.text())
            self.timetable_legend.hide()
            self.show_stored_lesson_cards()
            self.apply_temp_cell_styles()
            if set_size:
                self.set_timetables_size()
        elif self.preview_mode=="subject":
            display_df_in_table(self.timetable_preview,self.preview_object.timetable_dataframe(self.preview_class_scope.checkedClasses()))
            self.store_lesson_subheader.hide()
            self.lesson_storage_pane.hide()
            self.timetable_legend.hide()
            if set_size:
                self.set_timetables_size()

    def change_timetable(self,set_size=True):
        object_item=self.object_tree.currentItem()
        if not object_item:
            return
        # 每个标签各自记录预览历史，供前进 / 后退按钮使用
        tab=self.current_tab()
        key=self.preview_key(object_item)
        if key is not None:
            if not tab._restoring_preview and key!=tab.tree_key:
                if tab.tree_key is not None:
                    tab.preview_history.append(tab.tree_key)
                tab.preview_forward.clear()
            tab.tree_key=key
        self._update_preview_nav_buttons()
        try:
            self.generate_grade_action.setEnabled(False)
            self.generate_class_action.setEnabled(False)
            self.clear_grade_action.setEnabled(False)
            self.clear_class_action.setEnabled(False)
            self.check_grade_action.setEnabled(False)
            self.check_class_action.setEnabled(False)
            if object_item.text(0)=="班级总表":
                self.preview_mode="total_classes"
                self.timetable_preview.setDragEnabled(False)
                self.timetable_subheader.setText("班级总表")
                display_df_in_table(self.timetable_preview,class_total_dataframe())
                self.store_lesson_subheader.hide()
                self.lesson_storage_pane.hide()
                self.timetable_legend.hide()
                if set_size:
                    self.set_timetables_size()
            elif object_item.text(0)=="教师总表":
                self.preview_mode="total_teachers"
                self.timetable_preview.setDragEnabled(False)
                self.timetable_subheader.setText("教师总表")
                display_df_in_table(self.timetable_preview,teacher_total_dataframe())
                self.store_lesson_subheader.hide()
                self.lesson_storage_pane.hide()
                self.timetable_legend.hide()
                self.preview_class_scope.hide()
                if set_size:
                    self.set_timetables_size()
            elif object_item.parent() is not None and object_item.parent().text(0) =="教师课表":
                self.preview_mode="teacher"
                self.timetable_preview.setDragEnabled(False)
                self.store_lesson_subheader.hide()
                self.lesson_storage_pane.hide()
                self.preview_object=lesson_info.teachers[object_item.text(0)]
                self.timetable_subheader.setText(f"{self.preview_object.name} 课程表")
                display_teachers_timetable(self.preview_object,self.timetable_preview)
                self.timetable_legend.hide()
                self.preview_class_scope.hide()
                if set_size:
                    self.set_timetables_size()
            elif object_item.parent() is not None and object_item.parent().data(0,Qt.UserRole) =="班级课表":
                self.preview_grade=lesson_info.grades[object_item.data(0,Qt.UserRole)]
                self.generate_grade_action.setEnabled(True)
                self.clear_grade_action.setEnabled(True)
                self.check_grade_action.setEnabled(True)
            elif object_item.parent().parent() is not None and object_item.parent().parent().data(0,Qt.UserRole) =="班级课表":
                self.preview_mode="class"
                self.generate_grade_action.setEnabled(True)
                self.generate_class_action.setEnabled(True)
                self.clear_grade_action.setEnabled(True)
                self.clear_class_action.setEnabled(True)
                self.check_grade_action.setEnabled(True)
                self.check_class_action.setEnabled(True)
                self.timetable_preview.setDragEnabled(True)
                self.preview_object=lesson_info.classes[object_item.data(0,Qt.UserRole)]
                self.preview_grade=self.preview_object.grade
                self.timetable_subheader.setText(f"{self.preview_object} 课程表")
                display_df_in_table(self.timetable_preview,self.preview_object.timetable_dataframe)
                for day in range(1,6):
                    for lesson in range(1,cfg.day_class_num+1):
                        curr_time=Time(day,lesson)
                        curr_item=self.timetable_preview.item(lesson-1,day-1)
                        if not curr_item:
                            continue
                        curr_subjects=self.preview_object.get_lessons(curr_time)
                        substitute_texts=self.substitution_texts(self.preview_object,curr_time)
                        if len(curr_subjects)<2:
                            if substitute_texts.get("all"):
                                curr_item.setText(curr_item.text()+"\n"+substitute_texts["all"])
                            curr_item.setData(Qt.UserRole,curr_item.text())
                            continue
                        sin_text=curr_subjects[0].name+("\n"+self.preview_object.get_teacher_names(curr_subjects[0]) if cfg.show_teachers.value else "")
                        dou_text=curr_subjects[1].name+("\n"+self.preview_object.get_teacher_names(curr_subjects[1]) if cfg.show_teachers.value else "")
                        if substitute_texts.get("sin"):
                            sin_text+="\n"+substitute_texts["sin"]
                        if substitute_texts.get("dou"):
                            dou_text+="\n"+substitute_texts["dou"]
                        widget=sindou_widget(sin_text,dou_text,self.timetable_preview.font())
                        widget.setAttribute(Qt.WA_TransparentForMouseEvents,self.temp_mode)
                        self.timetable_preview.setCellWidget(lesson-1,day-1,widget)
                        curr_item.setText("")
                        curr_item.setData(Qt.UserRole,curr_item.text())
                self.timetable_legend.hide()
                self.preview_class_scope.hide()
                self.show_stored_lesson_cards()
                self.apply_temp_cell_styles()
                if set_size:
                    self.set_timetables_size()
            elif object_item.parent() is not None and object_item.parent().text(0) =="学科课表":
                self.preview_mode="subject"
                self.timetable_preview.setDragEnabled(False)
                self.store_lesson_subheader.hide()
                self.lesson_storage_pane.hide()
                self.preview_object=lesson_info.subjects[object_item.text(0)]
                self.timetable_subheader.setText(f"{self.preview_object.name} 课程表")
                display_df_in_table(self.timetable_preview,self.preview_object.timetable_dataframe(self.preview_class_scope.checkedClasses()))
                self.preview_class_scope.show()
                self.timetable_legend.hide()
                if set_size:
                    self.set_timetables_size()
            else:
                raise ValueError("未知的课程表类型")
            # 标签标题与图标跟随当前预览，便于在多个课表间快速切换
            index=self.tab_widget.indexOf(self.current_tab())
            if index>=0:
                self.tab_widget.setTabText(index,self.timetable_subheader.text())
                self.tab_widget.setTabIcon(index,self.preview_icon(tab.tree_key))
            self.teacher_timetable_pane.hide()
            # 只有班级课表支持右键拖拽调课，教师/学科/总表模式禁用
            self.timetable_preview.setRightDragEnabled(getattr(self,"preview_mode",None)=="class")
            if self.temp_mode:
                self.update_temp_actions()
        except:
            return

    def on_progress_update(self,progress:tuple[Class,Time,int]):
        try:
            used_time=round(time.time()-self.generate_start_time)
            self.log_label.setText(f"当前进度：{progress[2]}%%，班级：{progress[0].name}，课时：{progress[1]}，已用时间：%02d:%02d"%(used_time//60,used_time%60))
            self.progress_bar.setValue(progress[2])
            self.taskbar_progress.set_value(progress[2])
        except Exception as error:
            e=traceback.format_exc()
            logging.critical(f"生成课程表出错：\n{e}")
            show_error(self,error)

    # ==================== 临时课表模式 ====================
    def on_drag_started(self,button):
        """拖拽开始时按鼠标键切换调课类型：左键临时调课、右键永久调课"""
        if not self.temp_mode:
            return
        self.set_temp_kind("permanent" if button==Qt.RightButton else "temp")

    def set_temp_kind(self,kind:str):
        """切换本次调整的调课类型（暂时/永久），影响之后的每次手动调课"""
        self.temp_change_kind=kind
        logging.debug(f"临时课表调课类型：{'永久' if kind=='permanent' else '暂时'}调课")

    def rebuild_temp_menu(self):
        """按当前状态重建"临时课表"菜单（整个替换，避免分隔线累积）"""
        try:
            menu=RoundMenu("",self)
            if self.temp_mode:
                current=Action(f"基准方案：{self.temp_plan_name}")
                current.setEnabled(False)
                menu.addAction(current)
                menu.addSeparator()
                menu.addAction(Action("退出临时课表模式",triggered=self.exit_temp_mode))
            else:
                plan_names=list(cfg.timetable_plans.value.keys())
                if not plan_names:
                    hint=Action("暂无已保存的课程表方案")
                    hint.setEnabled(False)
                    menu.addAction(hint)
                else:
                    hint=Action("选择基准方案，开启临时课表")
                    hint.setEnabled(False)
                    menu.addAction(hint)
                    menu.addSeparator()
                    for plan_name in plan_names:
                        menu.addAction(Action(plan_name,triggered=lambda checked=False,name=plan_name:self.enter_temp_mode(name)))
            old_menu=self.temp_menu
            self.temp_menu=menu
            self.temp_button.setMenu(menu)
            if old_menu is not None:
                old_menu.deleteLater()
        except Exception as error:
            logging.debug(f"重建临时课表菜单出错：{error}")

    def update_temp_actions(self):
        """临时模式下禁用会破坏基准的操作（生成、清空、管理方案）"""
        if not hasattr(self,"generate_school_action"):
            return
        if self.temp_mode:
            self.generate_button.setEnabled(False)
            self.clear_button.setEnabled(False)
            self.manage_plan_button.setEnabled(False)
        else:
            self.generate_button.setEnabled(True)
            self.clear_button.setEnabled(True)
            self.manage_plan_button.setEnabled(True)

    def enter_temp_mode(self,plan_name:str):
        """载入所选方案并开启临时课表模式"""
        try:
            plan_info=cfg.timetable_plans.value.get(plan_name)
            if not plan_info:
                Toast.error("方案不存在","请先在“管理课程表方案”中保存课表",parent=self,duration=3000)
                return
            filename=plan_info["filename"]
            if not os.path.exists(filename):
                Toast.error("方案文件已丢失","无法开启临时课表",duration=-1,parent=self)
                return
            plan=read_plan_file(filename)
            if not check_plan_compatible(plan):
                Toast.error("方案与当前设置不匹配","该方案不是在当前设置下生成的，无法开启临时课表",duration=-1,parent=self)
                return
            if not lesson_info.saved:
                dialog=MessageBox("开启临时课表？","当前课表有尚未保存的修改，开启临时课表会载入所选方案并覆盖当前课表，是否继续？",self)
                if not dialog.exec():
                    return
            self.push_history()
            apply_plan(plan)
            self.temp_mode=True
            self.temp_plan_name=plan_name
            self.temp_baseline_plan=plan
            self.temp_changes.clear()
            self.substitutions.clear()
            self.set_temp_kind("temp")
            Toast.info(
                "临时课表已开启",
                "左键拖动=暂时调课，右键拖动=永久调课，双击课程=代课；导出时按类型标色",
                parent=self, duration=-1
            )
            self.temp_legend_label.show()
            self.temp_legend.show()
            self.temp_button.setText("临时课表（开）")
            self.temp_button.setToolTip(f"临时课表进行中，基准方案：{plan_name}，点击可退出")
            self.curr_plan.setText("当前方案："+plan_name)
            lesson_info.saved=True
            self.update_temp_actions()
            # 只刷新剩余课程徽标，保留用户当前查看的班级/教师/总表，不强制切到第一个班级
            self.refresh_object_tree()
            self.refresh_timetable()
            self.hide_lesson_details()
            self.rebuild_temp_menu()
            logging.info(f"开启临时课表模式，基准方案：{plan_name}")
        except Exception as error:
            e=traceback.format_exc()
            logging.critical(f"开启临时课表出错：\n{e}")
            show_error(self,error)

    def exit_temp_mode(self):
        """退出临时课表模式：保留当前课表，清除调课/代课标记"""
        if not self.temp_mode:
            return
        dialog=MessageBox("退出临时课表模式？","退出后永久调课会保留，但调课/临时代课的导出标记和更改会被清除",self)
        if not dialog.exec():
            return
        had_changes=bool(self.temp_changes or self.substitutions)
        self.temp_mode=False
        self.temp_plan_name=""
        self.temp_baseline_plan={}
        self.temp_changes.clear()
        self.substitutions.clear()
        self.temp_legend_label.hide()
        self.temp_legend.hide()
        self.temp_button.setText("临时课表")
        self.temp_button.setToolTip("以保存的课程表方案为基准临时调课：左键拖动=暂时调课，右键拖动=永久调课，双击课程=代课")
        if had_changes:
            lesson_info.saved=False
        self.update_temp_actions()
        self.rebuild_temp_menu()
        self.change_timetable()
        self.refresh_timetable()
        self.hide_lesson_details()
        logging.info("退出临时课表模式")
        Toast.info("已退出临时课表模式","当前课表已保留；如需长期保存请使用“管理课程表方案”",parent=self,duration=3000)

    def record_temp_changes(self,before:tuple|None):
        """把本次操作改动的格子按当前调课类型记录下来，并清掉被改动格子的代课标记"""
        if not self.temp_mode or not before:
            return
        for class_name,timetable in before[0].items():
            clas=lesson_info.classes.get(class_name)
            if clas is None:
                continue
            current=clas.__json__()
            for time_str,old_subjects in timetable.items():
                new_subjects=current.get(time_str,[])
                if old_subjects==new_subjects:
                    continue
                self.temp_changes[(class_name,time_str)]=self.temp_change_kind
                self.clear_substitution_for_change(class_name,time_str,old_subjects,new_subjects)
        logging.debug(f"记录临时调课，当前共 {len(self.temp_changes)} 个变化格子")

    def clear_substitution_for_change(self,class_name:str,time_str:str,old_subjects:list,new_subjects:list):
        """课表内容变化后，按周清除不再成立的代课记录"""
        key=(class_name,time_str)
        substitution=self.substitutions.get(key)
        if not substitution:
            return
        if substitution.get("all") or len(old_subjects)!=len(new_subjects):
            self.substitutions.pop(key,None)
            return
        for week,index in (("sin",0),("dou",1)):
            if week not in substitution:
                continue
            old=old_subjects[index] if index<len(old_subjects) else None
            new=new_subjects[index] if index<len(new_subjects) else None
            if old!=new:
                substitution.pop(week,None)
        if not substitution:
            self.substitutions.pop(key,None)

    def substitution_texts(self,clas:Class,time:Time)->dict[str,str]:
        """该格需要追加的代课文字（不含换行），按 all/sin/dou 返回"""
        if not self.temp_mode:
            return {}
        substitution=self.substitutions.get((clas.name,str(time)))
        if not substitution:
            return {}
        texts={}
        if substitution.get("all"):
            texts["all"]=f"{substitution['all']}代"
        if substitution.get("sin"):
            texts["sin"]=f"{substitution['sin']}代"
        if substitution.get("dou"):
            texts["dou"]=f"{substitution['dou']}代"
        return texts

    def temp_cell_color(self,clas:Class,time:Time):
        """临时课表模式下该格在预览中的底色（与导出配色一致）"""
        if not self.temp_mode:
            return None
        key=(clas.name,str(time))
        if self.substitutions.get(key):
            return colors["sub"]
        current=[subject.name for subject in clas.get_lessons(time) or []]
        if self.temp_baseline_plan.get(clas.name,{}).get(str(time),[])!=current:
            return colors["perm"] if self.temp_changes.get(key)=="permanent" else colors["temp"]
        return None

    def apply_temp_cell_styles(self):
        """把调课/代课按导出配色画到预览表上；点击课程时会被可调课高亮覆盖"""
        if not (self.temp_mode and getattr(self,"preview_mode",None)=="class"):
            return
        clas=self.preview_object
        for day in range(1,6):
            for lesson in range(1,cfg.day_class_num+1):
                curr_time=Time(day,lesson)
                item=self.timetable_preview.item(lesson-1,day-1)
                if item is None:
                    continue
                color=self.temp_cell_color(clas,curr_time)
                if color is None:
                    item.setBackground(QtGui.QBrush(Qt.NoBrush))
                    item.setToolTip("")
                    continue
                item.setBackground(color)
                substitution=self.substitutions.get((clas.name,str(curr_time)))
                if substitution:
                    item.setToolTip("代课："+"、".join(substitution.values()))
                elif color==colors["perm"]:
                    item.setToolTip("永久调课")
                else:
                    item.setToolTip("暂时调课")

    def edit_substitution(self,row:int,col:int):
        """双击班级课表的课程：设置/取消代课老师"""
        try:
            if not self.temp_mode or getattr(self,"preview_mode",None)!="class":
                return
            clas=self.preview_object
            time=Time(col+1,row+1)
            subjects=clas.get_lessons(time)
            if not subjects:
                Toast.warning("该位置没有课程","请双击有课程的位置设置代课",parent=self,duration=2000)
                return
            key=(clas.name,str(time))
            existing=self.substitutions.get(key,{})
            dialog=SubstituteLessonMsgbox(clas,time,list(subjects),existing,self)
            if not dialog.exec():
                return
            before=self.history.snapshot(self.history_extra())
            if dialog.remove:
                if not existing:
                    return
                self.push_history(before)
                self.substitutions.pop(key,None)
                logging.info(f"取消代课：{clas.name} {time}")
            else:
                new_substitution=dict(existing)
                new_substitution[dialog.week]=dialog.teacher_name
                self.push_history(before)
                self.substitutions[key]=new_substitution
                logging.info(f"设置代课：{clas.name} {time} 第{dialog.week}周/整周 -> {dialog.teacher_name}")
            self.hide_lesson_details()
            self.refresh_timetable(False)
            self.set_timetables_size()
        except Exception as error:
            e=traceback.format_exc()
            logging.critical(f"设置代课出错：\n{e}")
            show_error(self,error)

    def eventFilter(self,obj,event):
        """临时模式下双击课程表（含单双周的单元格控件）设置代课；右键对象树不选中"""
        try:
            # 中键点击标签项关闭对应标签页
            if (event.type() in (QEvent.MouseButtonPress,QEvent.MouseButtonRelease)
                    and event.button()==Qt.MiddleButton):
                bar=self.tab_widget.tabBar
                if obj in bar.items:
                    if event.type()==QEvent.MouseButtonRelease:
                        self.close_preview_tab(bar.items.index(obj))
                    return True
            # 右键按下/抬起默认会让 TreeWidget 切换当前项并触发预览，
            # 这里直接吞掉，CustomContextMenu 仍由平台单独派发
            if (obj is self.object_tree.viewport()
                    and event.type() in (QEvent.MouseButtonPress,QEvent.MouseButtonRelease,QEvent.MouseButtonDblClick)
                    and event.button()==Qt.RightButton):
                return True
            if (self.temp_mode and getattr(self,"preview_mode",None)=="class"
                    and event.type()==QEvent.Type.MouseButtonDblClick
                    and obj is self.timetable_preview.viewport()):
                pos=event.position().toPoint()
                row=self.timetable_preview.rowAt(pos.y())
                col=self.timetable_preview.columnAt(pos.x())
                if row>=0 and col>=0:
                    self.edit_substitution(row,col)
                    return True
        except Exception as error:
            logging.debug(f"临时课表双击处理出错：{error}")
        return super().eventFilter(obj,event)

    def save_timetable(self,file):
        logging.info("导出按钮被点击")
        if self.total_left_subjects:
            logging.warning(f"暂存区还有{self.total_left_subjects}门课程")
            dialog=MessageBox("确认导出课程表吗？",f"班级课表中还有{self.total_left_subjects}门课程位于暂存区中，是否确认导出？",self)
            if not dialog.exec():
                logging.info("用户取消导出（暂存区有课程）")
                return
        baseline=None
        if self.temp_mode and file not in ("cses","cses_v1"):
            # 临时课表：以进入模式时的方案快照为基准，按调课类型标色
            baseline=TempBaseline(self.temp_baseline_plan,self.temp_changes,self.substitutions)
        if file in ("cses","cses_v1"):
            # CSES 导出为每个班级一个 YAML 文件，需选择保存目录
            filename=QFileDialog.getExistingDirectory(self,"导出CSES课表（每个班级一个YAML文件）","")
            if not filename:
                logging.info("用户取消导出")
                return
            logging.info(f"导出CSES课表目录：{filename}")
        else:
            filename,_=QFileDialog.getSaveFileName(self,"导出课程表","","Microsoft Excel 工作表(*.xlsx);;Microsoft Excel 97-2003 工作表(*.xls)")
            if not filename:
                logging.info("用户取消导出")
                return
            logging.info(f"导出课程表文件名：{filename}")

        self.save_Toast=Toast.info("正在导出课程表，请稍候...","",parent=self,duration=-1)
        self.save_progress=IndeterminateProgressBar()
        self.save_Toast.addWidget(self.save_progress, alignment=Qt.AlignmentFlag.AlignCenter)

        name,ext=os.path.splitext(filename)
        if file in ("cses","cses_v1"):
            name,ext=filename,""
        save_thread=SaveThread(name,ext,file,self,baseline=baseline)
        save_thread.success.connect(self.on_save_success)
        save_thread.error.connect(self.on_save_error)
        save_thread.start()
        logging.info("导出线程已启动")

    def on_save_success(self):
        self.save_Toast.close()
        Toast.success("课程表导出成功！","",parent=self,duration=-1)

    def on_save_error(self,error):
        self.save_Toast.close()
        Toast.error("课程表导出失败！",error,parent=self,duration=-1)

    def manage_plan(self):
        """统一管理课程表方案（保存、加载、删除）"""
        if self.temp_mode:
            Toast.warning("临时课表模式下不能管理方案","请先退出临时课表模式",parent=self,duration=2000)
            return
        manage_msg = PlanManagerMsgbox(curr_plan_name=self.curr_plan.text()[5:], parent=self)
        # 保存/删除不会关闭对话框（exec 返回 False），不能再用 exec 的返回值判断是否有操作
        manage_msg.exec()
        action = manage_msg.action_taken
        if action == "save":
            # 保存已在对话框内完成，这里只同步界面状态
            self.curr_plan.setText("当前方案：" + manage_msg.action_plan_name)
            lesson_info.saved = True
            logging.info(f"课程表方案保存成功：{manage_msg.action_plan_name}")
        elif action == "load":
            plan_name = manage_msg.action_plan_name
            if not os.path.exists(os.path.join(appdata, cfg.timetable_plans.value[plan_name]["filename"])):
                Toast.error("方案文件已丢失，无法加载", "", duration=-1, parent=self)
                return
            if not lesson_info.saved:
                msgbox = MessageBox("确定加载课程表方案？", "加载方案会使当前的所有修改丢失，建议先保存当前课程表方案，是否继续加载方案？", self)
                if not msgbox.exec():
                    return
            plan = read_plan_file(cfg.timetable_plans.value[plan_name]["filename"])
            if not check_plan_compatible(plan):
                Toast.error("课程表方案与当前设置不匹配", "加载的课程表方案不是在当前设置下生成的", duration=-1, parent=self)
                logging.error("课程表方案加载失败")
                return
            self.push_history()
            apply_plan(plan)
            self.curr_plan.setText("当前方案：" + plan_name)
            logging.info(f"课程表方案加载成功：{plan_name}")
            Toast.success("课程表方案加载成功", f"成功加载方案：{plan_name}", parent=self, duration=3000)
            self.show_object_tree()  # 共用对象树同步新方案
            self.refresh_timetable()
            self.hide_lesson_details()
            lesson_info.saved = True
        elif action == "delete":
            # 删除已在对话框内完成，这里只同步界面状态
            plan_names = manage_msg.action_plan_name
            if self.curr_plan.text()[5:] in plan_names:
                self.curr_plan.setText("当前方案：未保存")
                lesson_info.saved = False
            logging.info(f"课程表方案删除成功：{', '.join(plan_names)}")

    def ask_force(self,target_time:Time)->bool:
        logging.info("询问是否强制调课")
        if not ForceExchangeMsgbox(self.failed_reasons[target_time],self.conflict_lessons[target_time],self).exec():
            logging.info("用户取消强制调课")
            return False
        else:
            logging.info("用户确认强制调课")
            for lesson in self.conflict_lessons[target_time]:
                lesson[0].remove_lesson(lesson[1])
            self.refresh_object_tree()
            return True


def _preview_delegate(name:str):
    """Generate 上的预览相关属性统一委托给当前标签页"""
    def getter(self):
        return getattr(self.current_tab(),name)
    def setter(self,value):
        setattr(self.current_tab(),name,value)
    return property(getter,setter)

# 生成页原有逻辑按 self.object_tree / self.preview_mode 等单一实例编写，
# 这里把它们委托给当前标签页，使多标签结构无需逐处改写既有逻辑。
for _name in (
    "back_button","forward_button",
    "preview_splitter","timetable_pane","timetable_layout","timetable_header_layout",
    "timetable_subheader","timetable_legend","timetable_preview","preview_class_scope",
    "store_lesson_subheader","lesson_storage_pane","lesson_storage_layout",
    "stored_lesson_cards","_active_stored_subject","_last_details_args",
    "teacher_timetable_pane","teacher_scroll","teacher_timetable_layout","teacher_panes",
    "teacher_timetable_subheader","teacher2_timetable_subheader",
    "teacher_timetable_preview","teacher2_timetable_preview","teacher_pane_teachers",
    "preview_mode","preview_object","preview_grade",
):
    setattr(Generate,_name,_preview_delegate(_name))