# coding=utf-8
"""主页：状态概览 + 快速开始步骤卡片 + 最近方案。"""
import os

from PySide6.QtCore import Qt, QRectF
from PySide6.QtGui import QColor, QPainter, QBrush, QPen, QFont, QLinearGradient
from PySide6.QtWidgets import QFrame, QHBoxLayout, QVBoxLayout, QWidget

from core.timetable_core import read_plan_file, check_plan_compatible, apply_plan
from locals import lesson_info, appdata
from style import *
from wr_settings import cfg, save_settings


def _accent() -> QColor:
    """当前主题色（随主题色变化实时刷新）"""
    return QColor(qconfig.themeColor.value)


class StepBadge(QWidget):
    """圆形步骤徽章：主题色底 + 白色数字"""

    def __init__(self, number: int, parent=None):
        super().__init__(parent=parent)
        self.number = str(number)
        self.setFixedSize(28, 28)
        qconfig.themeColorChanged.connect(self.update)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(_accent()))
        painter.drawEllipse(self.rect().adjusted(1, 1, -1, -1))
        painter.setPen(QPen(Qt.white))
        painter.setFont(QFont("Microsoft YaHei", 12, QFont.Bold))
        painter.drawText(self.rect(), Qt.AlignCenter, self.number)


class QuickStartCard(SimpleCardWidget):
    """快速开始步骤卡片：顶部色条 + 大图标 + 步骤徽章 + 标题 + 说明。"""

    def __init__(self, icon, step: int, heading: str, description: str, target: str, parent=None):
        super().__init__(parent=parent)
        self._target = target
        self.setClickEnabled(True)
        self.setFixedSize(300, 175)
        self.setCursor(Qt.PointingHandCursor)
        qconfig.themeColorChanged.connect(self.update)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        stripe = QWidget(self)
        stripe.setFixedHeight(4)
        stripe.setAttribute(Qt.WA_TranslucentBackground)
        stripe.paintEvent = self._make_stripe_paint(stripe)
        root.addWidget(stripe)

        content = QVBoxLayout()
        content.setContentsMargins(20, 16, 20, 14)
        content.setSpacing(9)
        top_row = QHBoxLayout()
        top_row.setContentsMargins(0, 0, 0, 0)
        icon_widget = IconWidget(icon, self)
        icon_widget.setFixedSize(30, 30)
        top_row.addWidget(icon_widget)
        top_row.addStretch(1)
        top_row.addWidget(StepBadge(step, self))
        content.addLayout(top_row)

        heading_label = SubtitleLabel(heading, self)
        heading_label.setFont(QFont("Microsoft YaHei", 15, QFont.Bold))
        content.addWidget(heading_label)

        desc_label = BodyLabel(description, self)
        desc_label.setFont(QFont("Microsoft YaHei", 11))
        desc_label.setWordWrap(True)
        content.addWidget(desc_label)
        content.addStretch(1)
        root.addLayout(content)

        self.clicked.connect(self._navigate)

    @staticmethod
    def _make_stripe_paint(widget):
        def paint(event):
            painter = QPainter(widget)
            painter.setRenderHint(QPainter.Antialiasing)
            gradient = QLinearGradient(0, 0, widget.width(), 0)
            c = _accent()
            gradient.setColorAt(0, c)
            gradient.setColorAt(1, QColor(c.red(), c.green(), c.blue(), 90))
            painter.fillRect(widget.rect(), QBrush(gradient))
        return paint

    def _navigate(self):
        window = self.window()
        page = getattr(window, self._target, None)
        if page is not None:
            window.switchTo(page)


class StatPill(QWidget):
    """状态概览中的单个统计项：大数字 + 标签"""

    def __init__(self, value: str, label: str, parent=None):
        super().__init__(parent=parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        value_label = SubtitleLabel(value, self)
        value_label.setFont(QFont("Microsoft YaHei", 19, QFont.Bold))
        layout.addWidget(value_label)
        name_label = CaptionLabel(label, self)
        name_label.setFont(QFont("Microsoft YaHei", 11))
        layout.addWidget(name_label)


class StatusCard(SimpleCardWidget):
    """状态概览卡片：班级/教师/科目数量 + 未保存状态。"""

    def __init__(self, parent=None):
        super().__init__(parent=parent)
        self.setFixedHeight(88)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(22, 12, 22, 12)
        layout.setSpacing(36)

        self.classes_stat = StatPill(str(len(lesson_info.class_lst)), "班级", self)
        self.teachers_stat = StatPill(str(len(lesson_info.teacher_names)), "教师", self)
        self.subjects_stat = StatPill(str(len(lesson_info.subject_names)), "科目", self)
        for stat in (self.classes_stat, self.teachers_stat, self.subjects_stat):
            layout.addWidget(stat)

        layout.addStretch(1)
        self.save_status = CaptionLabel("", self)
        self.save_status.setFont(QFont("Microsoft YaHei", 11))
        layout.addWidget(self.save_status, 0, Qt.AlignRight | Qt.AlignVCenter)
        self.refresh()

    def refresh(self):
        if lesson_info.saved:
            self.save_status.setText("当前方案已保存")
            self.save_status.setStyleSheet("color: #2e9e5b")
        else:
            self.save_status.setText("有未保存的修改")
            self.save_status.setStyleSheet("color: #e0603a")


class PlanCard(SimpleCardWidget):
    """最近方案卡片：名称 + 描述 + 保存时间，点击加载该方案。"""

    def __init__(self, name: str, info: dict, parent=None):
        super().__init__(parent=parent)
        self.plan_name = name
        self.setClickEnabled(True)
        self.setFixedSize(300, 92)
        self.setCursor(Qt.PointingHandCursor)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(12)
        icon_widget = IconWidget(FluentIcon.HISTORY, self)
        icon_widget.setFixedSize(28, 28)
        layout.addWidget(icon_widget)

        text = QVBoxLayout()
        text.setSpacing(3)
        name_label = SubtitleLabel(name, self)
        name_label.setFont(QFont("Microsoft YaHei", 13, QFont.Bold))
        text.addWidget(name_label)
        desc = info.get("desc") or "无描述"
        desc_label = CaptionLabel(desc, self)
        desc_label.setFont(QFont("Microsoft YaHei", 11))
        text.addWidget(desc_label)
        time_label = CaptionLabel(info.get("time", ""), self)
        time_label.setFont(QFont("Microsoft YaHei", 10))
        text.addWidget(time_label)
        layout.addLayout(text, 1)

        self.clicked.connect(self._load_plan)

    def _load_plan(self):
        window = self.window()
        generate = getattr(window, "generate", None)
        if generate is None:
            return
        info = cfg.timetable_plans.value.get(self.plan_name)
        if not info:
            Toast.error("方案不存在", "", parent=window, duration=3000)
            return
        filename = info.get("filename", "")
        if not os.path.exists(filename):
            Toast.error("方案文件已丢失，无法加载", "", parent=window, duration=-1)
            return
        if not lesson_info.saved:
            dialog = MessageBox("确定加载课程表方案？",
                                "加载方案会使当前的所有修改丢失，建议先保存当前课程表方案，是否继续加载方案？", window)
            if not dialog.exec():
                return
        plan = read_plan_file(filename)
        if not check_plan_compatible(plan):
            Toast.error("课程表方案与当前设置不匹配", "加载的课程表方案不是在当前设置下生成的", parent=window, duration=-1)
            return
        generate.push_history()
        apply_plan(plan)
        generate.curr_plan.setText("当前方案：" + self.plan_name)
        lesson_info.saved = True
        generate.show_object_tree()
        generate.refresh_timetable()
        generate.hide_lesson_details()
        window.switchTo(generate)
        Toast.success("课程表方案加载成功", f"成功加载方案：{self.plan_name}", parent=window, duration=3000)


class Home(QFrame):
    def __init__(self,parent=None):
        super().__init__(parent=parent)
        self.setObjectName("Home")
        layout=QVBoxLayout(self)
        layout.setContentsMargins(22, 18, 22, 0)
        layout.setSpacing(0)

        self.title = LargeTitleLabel("主页", self)
        self.title.setFont(QFont("Microsoft YaHei", 24, QFont.Bold))
        layout.addWidget(self.title)
        layout.addSpacing(16)

        # 状态概览
        self.status_card = StatusCard(self)
        layout.addWidget(self.status_card)
        layout.addSpacing(22)

        # 快速开始
        section = SubtitleLabel("快速开始", self)
        section.setFont(QFont("Microsoft YaHei", 16, QFont.Bold))
        layout.addWidget(section)
        layout.addSpacing(12)

        cards_layout=QHBoxLayout()
        cards_layout.setSpacing(14)
        cards_layout.addWidget(QuickStartCard(FluentIcon.EDUCATION,"1","填写课程信息","导入或编辑班级、科目与教师信息", "classes"))
        cards_layout.addWidget(QuickStartCard(FluentIcon.SETTING,"2","设置排课规则","配置排课规则与课时等约束", "settings"))
        cards_layout.addWidget(QuickStartCard(FluentIcon.BRUSH,"3","生成课程表","一键生成并导出你的课程表", "generate"))
        cards_layout.addStretch(1)
        layout.addLayout(cards_layout)
        layout.addSpacing(22)

        # 最近方案
        plans_header = QHBoxLayout()
        plans_title = SubtitleLabel("最近方案", self)
        plans_title.setFont(QFont("Microsoft YaHei", 16, QFont.Bold))
        plans_header.addWidget(plans_title)
        plans_header.addStretch(1)
        self.manage_button = PushButton("管理方案", self)
        self.manage_button.setIcon(FluentIcon.LIBRARY)
        self.manage_button.setFixedSize(150, 36)
        self.manage_button.clicked.connect(self._manage_plans)
        plans_header.addWidget(self.manage_button)
        layout.addLayout(plans_header)
        layout.addSpacing(12)

        self.plans_layout = QHBoxLayout()
        self.plans_layout.setSpacing(14)
        self.plans_layout.setAlignment(Qt.AlignTop)
        self.refresh_plans()
        layout.addLayout(self.plans_layout)

        layout.addStretch(1)
        self.setLayout(layout)

    def refresh_plans(self):
        """刷新最近方案卡片（按保存时间倒序，最多显示 3 个）"""
        while self.plans_layout.count():
            item = self.plans_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        plans = cfg.timetable_plans.value or {}
        ordered = sorted(plans.items(), key=lambda kv: kv[1].get("time", ""), reverse=True)[:3]
        if not ordered:
            empty = BodyLabel("暂无已保存的方案，可在「生成」页面保存课程表。", self)
            empty.setFont(QFont("Microsoft YaHei", 11))
            self.plans_layout.addWidget(empty)
        else:
            for name, info in ordered:
                self.plans_layout.addWidget(PlanCard(name, info, self))
        self.plans_layout.addStretch(1)

    def _manage_plans(self):
        window = self.window()
        generate = getattr(window, "generate", None)
        if generate is not None:
            window.switchTo(generate)
            generate.manage_plan()

    def showEvent(self, event):
        """每次显示主页时刷新状态与方案列表"""
        super().showEvent(event)
        self.status_card.refresh()
        self.refresh_plans()
