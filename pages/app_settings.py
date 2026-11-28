# coding=utf-8
"""应用设置页面：卡片式设置界面，集中放置个性化、软件更新与关于/反馈功能。"""
import time
import webbrowser

from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon, QColor
from qframelesswindow.utils import getSystemAccentColor

from core.update_core import check_update
from locals import gitcode_url,github_url,app_version
from style import *
from wr_settings import cfg


class ThemeSettingCard(SettingCard):
    """应用主题：使用 setTheme 切换，确保样式表与 themeChangedFinished 完整刷新。"""

    OPTIONS = [Theme.LIGHT, Theme.DARK, Theme.AUTO]

    def __init__(self, parent=None):
        super().__init__(FluentIcon.BRIGHTNESS, "应用主题", "调整你的应用的外观", parent)
        self.comboBox = ComboBox(self)
        self.comboBox.addItems(["浅色", "深色", "跟随系统"])
        self.comboBox.setCurrentIndex(self.OPTIONS.index(qconfig.themeMode.value))
        self.hBoxLayout.addWidget(self.comboBox, 0, Qt.AlignRight)
        self.hBoxLayout.addSpacing(16)
        self.comboBox.currentIndexChanged.connect(self._on_index_changed)
        qconfig.themeMode.valueChanged.connect(self._on_mode_changed)

    def _on_index_changed(self, index: int):
        theme = self.OPTIONS[index]
        if qconfig.themeMode.value != theme:
            setTheme(theme, save=True)

    def _on_mode_changed(self, value):
        index = self.OPTIONS.index(value)
        if self.comboBox.currentIndex() != index:
            self.comboBox.setCurrentIndex(index)


class ThemeColorSettingCard(SettingCard):
    """主题色：可选择跟随系统主题色，或自定义颜色。"""

    def __init__(self, parent=None):
        super().__init__(FluentIcon.PALETTE, "主题色", "调整你的应用的主题色", parent)
        self.comboBox = ComboBox(self)
        self.comboBox.addItems(["跟随系统", "自定义颜色"])
        self.comboBox.setCurrentIndex(0 if cfg.theme_color_follow_system.value else 1)
        self.colorPicker = ColorPickerButton(qconfig.themeColor.value, "主题色", self)
        self.colorPicker.setEnabled(not cfg.theme_color_follow_system.value)
        self.hBoxLayout.addWidget(self.comboBox, 0, Qt.AlignRight)
        self.hBoxLayout.addSpacing(8)
        self.hBoxLayout.addWidget(self.colorPicker, 0, Qt.AlignRight)
        self.hBoxLayout.addSpacing(16)
        self.comboBox.currentIndexChanged.connect(self._on_mode_changed)
        self.colorPicker.colorChanged.connect(self._on_color_changed)
        cfg.theme_color_follow_system.valueChanged.connect(self._on_follow_changed)

    def _on_mode_changed(self, index: int):
        follow = index == 0
        cfg.theme_color_follow_system.value = follow
        self.colorPicker.setEnabled(not follow)
        if follow:
            color = getSystemAccentColor()
            setThemeColor(color, save=False)
            self.colorPicker.setColor(color)
        else:
            setThemeColor(self.colorPicker.color, save=True)

    def _on_follow_changed(self, value: bool):
        self.comboBox.setCurrentIndex(0 if value else 1)
        self.colorPicker.setEnabled(not value)

    def _on_color_changed(self, color):
        setThemeColor(color, save=True)


class CustomColorsSettingCard(ExpandGroupSettingCard):
    """可展开的配色卡片：每项颜色可自定义，支持恢复默认配色。

    dual_theme=False: color_items 为 [(key, 说明文字, 默认色), ...]
    dual_theme=True : color_items 为 [(key, 说明文字, 浅色默认色, 深色默认色), ...]
    """

    LABEL_FONT = QFont("Microsoft YaHei", 12)

    def __init__(self, icon, title, content, configItem, color_items, dual_theme=False, parent=None):
        super().__init__(icon, title, content, parent)
        self.configItem = configItem
        self.color_items = color_items
        self.dual_theme = dual_theme
        self.pickers = {}  # 单主题: {key: picker}；双主题: {theme: {key: picker}}

        widget = QWidget(self.view)
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(48, 12, 48, 12)
        layout.setSpacing(10)

        if dual_theme:
            header = QWidget(widget)
            header_layout = QHBoxLayout(header)
            header_layout.setContentsMargins(0, 0, 0, 0)
            header_layout.addStretch(1)
            for theme, theme_text in (("light", "浅色模式"), ("dark", "深色模式")):
                label = BodyLabel(theme_text, header)
                label.setFont(self.LABEL_FONT)
                label.setFixedWidth(120)
                label.setAlignment(Qt.AlignHCenter)
                header_layout.addWidget(label)
            layout.addWidget(header)

            for key, label_text, light_default, dark_default in color_items:
                row = QWidget(widget)
                row_layout = QHBoxLayout(row)
                row_layout.setContentsMargins(0, 0, 0, 0)
                name_label = BodyLabel(label_text, row)
                name_label.setFont(self.LABEL_FONT)
                row_layout.addWidget(name_label)
                row_layout.addStretch(1)
                self.pickers.setdefault("light", {})[key] = self._add_picker(row, row_layout, key, "light", light_default, label_text)
                self.pickers.setdefault("dark", {})[key] = self._add_picker(row, row_layout, key, "dark", dark_default, label_text)
                layout.addWidget(row)
        else:
            for key, label_text, default_color in color_items:
                row = QWidget(widget)
                row_layout = QHBoxLayout(row)
                row_layout.setContentsMargins(0, 0, 0, 0)
                name_label = BodyLabel(label_text, row)
                name_label.setFont(self.LABEL_FONT)
                row_layout.addWidget(name_label)
                row_layout.addStretch(1)
                self.pickers[key] = self._add_picker(row, row_layout, key, None, default_color, label_text)
                layout.addWidget(row)

        self.restore_button = PushButton("恢复默认配色", widget)
        self.restore_button.clicked.connect(self.restore_default)
        layout.addWidget(self.restore_button, 0, Qt.AlignRight)
        self.addGroupWidget(widget)

    def _add_picker(self, row, row_layout, key, theme, default_color, label_text):
        picker = ColorPickerButton(self._color(key, default_color, theme), label_text, row)
        picker.setFixedWidth(120)
        row_layout.addWidget(picker)
        picker.colorChanged.connect(lambda color: self._on_color_changed(key, color, theme))
        return picker

    def _color(self, key, default_color, theme=None):
        custom = self.configItem.value or {}
        if self.dual_theme:
            return QColor((custom.get(theme) or {}).get(key, default_color))
        return QColor(custom.get(key, default_color))

    def _on_color_changed(self, key, color, theme=None):
        custom = dict(self.configItem.value or {})
        color_name = QColor(color).name()
        if self.dual_theme:
            group = dict(custom.get(theme) or {})
            group[key] = color_name
            custom[theme] = group
        else:
            custom[key] = color_name
        qconfig.set(self.configItem, custom, save=True)
        self._apply()

    def restore_default(self):
        qconfig.set(self.configItem, {}, save=True)
        if self.dual_theme:
            for key, label_text, light_default, dark_default in self.color_items:
                self.pickers["light"][key].setColor(QColor(light_default))
                self.pickers["dark"][key].setColor(QColor(dark_default))
        else:
            for key, label_text, default_color in self.color_items:
                self.pickers[key].setColor(QColor(default_color))
        self._apply()

    def _apply(self):
        """刷新生成页配色并重绘当前高亮/图例"""
        from pages.generate import refresh_colors
        refresh_colors()
        window = self.window()
        generate = getattr(window, "generate", None)
        if generate is not None:
            generate.on_theme_changed()


class IssueHelp(MessageBoxBase):
    def __init__(self, parent=None):
        super().__init__(parent=parent)
        self.title = subheader("提供反馈", self, self.viewLayout)
        self.image_view = FlipView()
        self.image_view.addImages(["images/issue_help.png", "images/issue_help2.png", "images/issue_help3.png"])
        self.image_view.setFixedSize(820, 300)
        self.image_view.setAspectRatioMode(Qt.AspectRatioMode.KeepAspectRatio)
        add_widget(self.image_view, self.viewLayout, 0)
        self.content_label = write("如果您不熟悉如何为开源项目提交议题，请您详细阅读以上图片，了解如何提交议题。\n“议题”（即图中的issue）可以简单理解为“工单”，您需要在“议题”中尽可能详细地提供已知信息，以便我们更快地解决问题。", self, self.viewLayout)
        self.content_label.setWordWrap(True)
        add_widget(self.content_label, self.viewLayout, 0)
        self.yesButton.setText("打开议题页面")
        self.yesButton.setIcon(FluentIcon.LINK)
        self.cancelButton.setText("关闭")

    def validate(self) -> bool:
        webbrowser.open(f"{gitcode_url}/issues")
        return False


class AppSettings(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent=parent)
        self.setObjectName("AppSettings")

        # 外层滚动区域
        self.scroll = SingleDirectionScrollArea(orient=Qt.Vertical)
        self.scroll.setWidgetResizable(True)
        self.scroll.setStyleSheet("QScrollArea{background: transparent; border: none}")
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        self.view = QWidget()
        self.view.setStyleSheet("QWidget{background: transparent}")
        self.vBoxLayout = QVBoxLayout(self.view)
        self.vBoxLayout.setContentsMargins(36, 20, 36, 20)
        self.vBoxLayout.setSpacing(28)
        self.vBoxLayout.setAlignment(Qt.AlignmentFlag.AlignTop)

        title("应用设置", self.view, self.vBoxLayout)

        # ---- 个性化 ----
        self.personal_group = SettingCardGroup("个性化", self.view)
        self.temp_colors_card = CustomColorsSettingCard(
            FluentIcon.EDIT,
            "临时课表导出配色",
            "自定义永久调课/暂时调课/代课的导出颜色",
            cfg.temp_export_colors,
            [("perm", "永久调课", "#ffc000"), ("temp", "暂时调课", "#fff176"), ("sub", "代课", "#92d050")],
            parent=self.personal_group,
        )
        self.legend_colors_card = CustomColorsSettingCard(
            FluentIcon.PALETTE,
            "预览图例配色",
            "自定义课表预览中高亮色块的颜色（浅色/深色模式分别设置）",
            cfg.preview_legend_colors,
            [("yes", "可以调课", "#96ff96", "#64c864"), ("no", "不可调课", "#ff9696", "#c86464"),
             ("curr", "当前选中", "#ffffc8", "#aaaa64"), ("same", "相同学科", "#aaaaff", "#aaaaff")],
            dual_theme=True,
            parent=self.personal_group,
        )
        self.mica_card = SwitchSettingCard(
            FluentIcon.TRANSPARENT,
            "云母效果",
            "窗口和表面显示半透明",
            cfg.mica_enabled,
            self.personal_group,
        )
        self.mica_card.checkedChanged.connect(self._on_mica_changed)
        self.theme_card = ThemeSettingCard(self.personal_group)
        self.theme_color_card = ThemeColorSettingCard(self.personal_group)
        self.personal_group.addSettingCards([
            self.temp_colors_card,
            self.legend_colors_card,
            self.mica_card,
            self.theme_card,
            self.theme_color_card,
        ])
        self.vBoxLayout.addWidget(self.personal_group)

        # ---- 软件更新 ----
        self.update_group = SettingCardGroup("软件更新", self.view)
        self.auto_check_card = SwitchSettingCard(
            FluentIcon.UPDATE,
            "在应用程序启动时检查更新",
            "新版本将更加稳定并拥有更多功能（建议启用此选项）",
            cfg.check_update_on_startup,
            self.update_group,
        )
        self.check_update_card = PrimaryPushSettingCard(
            "检查更新",
            FluentIcon.UPDATE,
            "检查更新",
            f"当前版本：{app_version}",
            self.update_group,
        )
        self.check_update_card.clicked.connect(lambda: check_update(self, True))
        self.update_group.addSettingCards([self.auto_check_card, self.check_update_card])
        self.vBoxLayout.addWidget(self.update_group)

        # ---- 关于 ----
        self.about_group = SettingCardGroup("关于", self.view)
        self.about_card = SettingCard(
            FluentIcon.INFO,
            "关于 课程表生成器",
            f"基于 GPLv3 协议的免费开源软件 · copyright © 2026-{time.strftime('%Y')} Hengxiaopi · 当前版本 {app_version}",
            self.about_group,
        )
        # 项目页面下拉按钮（GitCode / GitHub）
        self.project_link = DropDownPushButton("打开项目页面", self.about_card)
        self.project_link.setFixedSize(170, 40)
        project_menu = RoundMenu(parent=self.project_link)
        project_menu.addAction(Action(QIcon("images/gitcode.png"), "GitCode", triggered=lambda: webbrowser.open(gitcode_url)))
        project_menu.addAction(Action(FluentIcon.GITHUB, "GitHub", triggered=lambda: webbrowser.open(github_url)))
        self.project_link.setMenu(project_menu)
        self.about_card.hBoxLayout.addWidget(self.project_link, 0, Qt.AlignRight)
        self.about_card.hBoxLayout.addSpacing(16)
        self.copy_log_card = PushSettingCard(
            "复制日志",
            FluentIcon.COPY,
            "复制日志内容",
            "将运行日志复制到剪贴板，便于在反馈中提供",
            self.about_group,
        )
        # 普通 QPushButton 默认左右 padding 36px，比主按钮宽；收紧到与主按钮一致
        self.copy_log_card.button.setStyleSheet("QPushButton{padding: 5px 12px 5px 12px;}")
        self.feedback_card = PrimaryPushSettingCard(
            "提供反馈",
            FluentIcon.FEEDBACK,
            "提供反馈",
            "通过提供反馈帮助我们改进课程表生成器",
            self.about_group,
        )
        self.feedback_card.clicked.connect(self.on_send_issue)
        self.copy_log_card.clicked.connect(self.copy_log)
        self.about_group.addSettingCards([
            self.about_card,
            self.copy_log_card,
            self.feedback_card
        ])
        self.vBoxLayout.addWidget(self.about_group)

        self.vBoxLayout.addStretch(1)
        self.scroll.setWidget(self.view)

        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.addWidget(self.scroll)

    def _on_mica_changed(self, enabled: bool):
        window = self.window()
        if hasattr(window, "setMicaEffectEnabled"):
            window.setMicaEffectEnabled(enabled)

    def on_send_issue(self):
        dialog = IssueHelp(self)
        dialog.exec()

    def copy_log(self):
        with open("log.txt", "r", encoding="utf-8") as f:
            QApplication.clipboard().setText(f.read())
        InfoBar.success("日志内容已复制到剪贴板", "", parent=self, duration=2000)
