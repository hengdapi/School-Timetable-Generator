# coding: utf-8
"""
    TreeComboBox / MultiSelectionTreeComboBox
    =========================================

    树形下拉单选 / 多选框控件（Fluent 风格）。

    用法示例::

        from qfluentwidgets_pro import TreeComboBox, MultiSelectionTreeComboBox

        # ── 单选树 ──────────────────────────────────────────────
        combo = TreeComboBox(self)
        g1 = combo.addItem("2024 级")
        g1.addChildren(["软件工程", "计算机科学", "人工智能"])
        combo.addItem("2023 级").addChildren(["网络工程", "数据科学"])

        combo.setCurrentText("软件工程")
        combo.currentItemChanged.connect(lambda i: print(i.text() if i else None))
        combo.currentTextChanged.connect(print)

        # ── 多选树 ──────────────────────────────────────────────
        mcombo = MultiSelectionTreeComboBox(self)
        g = mcombo.addItem("2024 级")
        g.addChild("软件工程")
        mcombo.setCheckedTexts(["软件工程"])

        mcombo.checkedItemsChanged.connect(lambda items: print([i.text() for i in items]))
        mcombo.checkedTextsChanged.connect(print)

    实现说明
    --------
    宿主按钮直接继承官方 ``MultiSelectComboBox``（``QPushButton``），因此
    hover / pressed / 下拉箭头 / 深浅主题 QSS 等全部与官方 ComboBox 一致，
    无需手写样式。本文件只负责：

    * 数据模型：多级 ``TreeComboItem``；
    * 弹层：搜索框 + 树，窗口采用与官方 ``RoundMenu`` 相同的
      “半透明底 + 圆角卡片 + 软阴影 + 下拉/上拉展开动画”结构。

    单选（``TreeComboBox``）与多选（``MultiSelectionTreeComboBox``）
    共享宿主逻辑（``_TreeComboBoxBase``），仅“选中语义”不同：

    * 多选：维护叶子勾选集合，父节点显示“部分勾选”三态；
    * 单选：仅维护一个当前项，点击任意一行即选中并立即收起弹层。
"""

from __future__ import annotations

from typing import Any, Iterable, List, Optional, Union

from PySide6.QtCore import (
    QAbstractAnimation,
    QEasingCurve,
    QEvent,
    QPoint,
    QPropertyAnimation,
    QRect,
    QSize,
    Qt,
    Signal,
)
from PySide6.QtGui import QColor, QPainter, QPen, QRegion
from PySide6.QtWidgets import (
    QApplication,
    QGraphicsDropShadowEffect,
    QGridLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QTreeWidgetItem,
    QTreeWidgetItemIterator,
    QVBoxLayout,
    QWidget,
)

from ...common.screen import getCurrentScreenGeometry
from ...common.style_sheet import FluentStyleSheet, isDarkTheme
from .check_box import CheckBox
from .combo_box import CheckBoxMenuItemDelegate, ComboItem, MultiSelectComboBox
from .line_edit import SearchLineEdit
from .scroll_bar import SmoothScrollDelegate
from .tree_view import TreeWidget

# 与官方 RoundMenu 布局一致的边距：给卡片四周留出绘制软阴影的透明区
_POPUP_MARGINS = (12, 8, 12, 20)   # (left, top, right, bottom)


class TreeComboItem:
    """树形下拉框中一个数据节点。

    该类的 API 刻意与 ``QTreeWidgetItem`` 保持相似（``text()``、``child()``、
    ``parent()``、``row()``、``addChild()``……），方便迁移与理解。
    """

    def __init__(
        self,
        text: str = "",
        children: Optional[Iterable[Union["TreeComboItem", str, tuple, dict]]] = None,
        userData: Any = None,
    ):
        self._text = text or ""
        self._userData = userData
        self._parent: Optional["TreeComboItem"] = None
        self._children: List["TreeComboItem"] = []
        if children:
            self.addChildren(children)

    # ---------------------------------------------------------------- 基本
    def text(self) -> str:
        """返回节点文本"""
        return self._text

    def setText(self, text: str):
        self._text = text or ""

    def setText_(self, text: str):  # Qt 兼容别名
        self.setText(text)

    def userData(self) -> Any:
        """返回节点携带的用户数据"""
        return self._userData

    def setUserData(self, data: Any):
        self._userData = data

    def setData(self, role: int, value: Any):
        """兼容接口：仅支持 ``Qt.UserRole``"""
        if role == Qt.UserRole:
            self._userData = value

    def data(self, role: int):
        if role == Qt.UserRole:
            return self._userData
        return None

    # ---------------------------------------------------------------- 层级
    def addChild(self, child: Union["TreeComboItem", str, tuple, dict]) -> "TreeComboItem":
        """追加子节点，返回实际加入的 :class:`TreeComboItem`。

        :param child: 可直接传 ``TreeComboItem``；为方便传字符串或 ``(文本, 子项列表)``
            元组、 ``{文本: 子项}`` 单键字典时会被自动转换。
        """
        child = self._toTreeComboItem(child)
        if child is None:
            raise TypeError("无法将 %r 转换为 TreeComboItem" % (child,))
        child._parent = self
        self._children.append(child)
        return child

    def addChildren(self, children: Union[Iterable[Union["TreeComboItem", str, tuple, dict]], dict, str]):
        """批量追加子节点。

        兼容三种容器形态：
        * ``dict``：每个 ``{键: 值}`` 作为一个子树节点加入（键为文本、值为其
          子项，值可以是列表 / 字典 / 字符串），与 :meth:`addItems` 的字典语义一致；
        * 字符串：包成单元素列表，避免被 ``for`` 逐字符拆散；
        * 其它可迭代对象（list / tuple / 生成器…）：逐项 :meth:`addChild`。
        """
        if isinstance(children, str):
            children = [children]
        if isinstance(children, dict):
            for text, child in children.items():
                # 值为纯字符串时包成单元素列表，避免被逐字符拆散
                if isinstance(child, str):
                    child = [child]
                self.addChild({text: child})
        else:
            for child in children:
                self.addChild(child)

    def child(self, row: int) -> Optional["TreeComboItem"]:
        """返回第 ``row`` 个子节点；越界返回 ``None``（同 ``QTreeWidgetItem.child()``）"""
        return self._children[row] if 0 <= row < len(self._children) else None

    def childCount(self) -> int:
        """子节点数量"""
        return len(self._children)

    def children(self) -> List["TreeComboItem"]:
        """子节点列表拷贝"""
        return list(self._children)

    def parent(self) -> Optional["TreeComboItem"]:
        return self._parent

    def row(self) -> int:
        """在父节点中的序号；根节点返回 0"""
        if self._parent is None:
            return 0
        try:
            return self._parent._children.index(self)
        except ValueError:
            return 0

    def isLeaf(self) -> bool:
        """是否为叶子节点（没有子节点）"""
        return not self._children

    # ---------------------------------------------------------------- 转换
    @staticmethod
    def _toTreeComboItem(data) -> Optional["TreeComboItem"]:
        if isinstance(data, TreeComboItem):
            return data
        if isinstance(data, str):
            return TreeComboItem(text=data)
        if isinstance(data, (tuple, list)) and len(data) >= 1:
            text = data[0]
            children = data[1] if len(data) > 1 else None
            return TreeComboItem(text=str(text), children=children)
        if isinstance(data, dict):
            if not data:
                return TreeComboItem(text="")
            (text, children), = data.items()
            return TreeComboItem(text=str(text), children=children)
        return None

    @classmethod
    def fromData(cls, data: Union["TreeComboItem", str, tuple, list, dict]) -> "TreeComboItem":
        item = cls._toTreeComboItem(data)
        if item is None:
            raise TypeError("不支持的数据类型: %r" % (data,))
        return item

    def __repr__(self):
        return f"<TreeComboItem({self._text!r}, {len(self._children)} children)>"


class _TreeComboBoxBase(MultiSelectComboBox):
    """树形下拉框的公共宿主（单选 / 多选共用）。

    继承官方 ``MultiSelectComboBox``（QPushButton）即可免费获得：
    ``FluentStyleSheet.COMBO_BOX`` QSS / 明暗主题切换 / hover / pressed /
    下拉箭头动画。本类负责两组控件的**共有部分**：

    * 数据模型：``addItem`` / ``addItems`` / ``clearItems`` / ``item`` /
      ``topLevelItemCount`` / ``findItem``；
    * 按钮文本：占位文本、分隔符；
    * 弹窗控制：``showPopup`` / ``hidePopup`` / 外部点击自动收起 / 下拉动画。

    与“选中语义”相关的差异交由子类通过以下钩子实现：

    * :meth:`_displayTexts`：把当前选中状态渲染为按钮上的文本列表；
    * :meth:`_createPopup`：构造自己的弹层；
    * :meth:`_onPopupItemClicked`：用户点击树中某行后的处理；
    * :meth:`_clearSelectionState`：``clearItems()`` 时清空选中状态。
    """

    # ------------------------------------------------------------------ init
    def __init__(
        self,
        items: Optional[Iterable] = None,
        placeholderText: Optional[str] = None,
        parent: Optional[QWidget] = None,
    ):
        # 继承官方 MultiSelectComboBox(QPushButton)：
        # - FluentStyleSheet.COMBO_BOX.apply()   → QSS / 主题切换自动处理
        # - eventFilter                            → hover / pressed 自动维护
        # - paintEvent                             → 下拉箭头（含透明度反馈）
        # - resizeEvent / chips 等
        super().__init__(parent=parent)

        self._rootItems: List[TreeComboItem] = []
        self._placeholderText = placeholderText or ""
        self._textSeparator = ", "
        self._popup: Optional[QWidget] = None
        self._searchEnabled = True

        if items is not None:
            self.addItems(items)

        # 注意：不在此处调用 _updateText() —— 它依赖子类“选中状态”字段，
        # 因此由子类 __init__ 在各自状态就绪后调用。

    # ------------------------------------------------------------------ 数据
    def addItem(self, item: Union[TreeComboItem, str, tuple, list, dict]) -> TreeComboItem:
        """添加一个顶层节点并返回其 :class:`TreeComboItem`。

        注意：该方法与官方 ``MultiSelectComboBox.addItem(text, ...)`` 签名不同，
        本控件使用“树节点”语义，因此这里直接覆盖。
        """
        node = TreeComboItem.fromData(item)
        self._rootItems.append(node)
        return node

    def addItems(self, items: Union[Iterable[Union[TreeComboItem, str, tuple, list, dict]], dict]):
        """批量添加顶层节点。

        除可迭代对象（list/tuple/生成器等）外，也支持直接传入 ``dict``：
        每个键作为顶层节点文本、对应值作为其子节点列表，等价于对该 dict
        中每一项各调用一次 :meth:`addItem`（``{键: 子节点列表}``）。
        """
        if isinstance(items, dict):
            for text, children in items.items():
                # 值为纯字符串时包成单元素列表，避免被逐字符拆散
                if isinstance(children, str):
                    children = [children]
                self.addItem({text: children})
        else:
            for item in items:
                self.addItem(item)

    def clearItems(self):
        """清空所有数据与选中状态。"""
        self._rootItems.clear()
        self._clearSelectionState()
        self._updateText()

    def clear(self):
        """清空所有数据与选中状态（与官方 clear() 语义对齐）。"""
        self.clearItems()

    def topLevelItemCount(self) -> int:
        """顶层节点数量（同 ``QTreeWidget.topLevelItemCount()``）"""
        return len(self._rootItems)

    def item(self, row: int) -> Optional[TreeComboItem]:
        """返回第 ``row`` 个顶层节点。"""
        return self._rootItems[row] if 0 <= row < len(self._rootItems) else None

    def findItem(self, text: str, match: int = Qt.MatchExactly):
        """按文本查找节点。

        :param match: ``Qt.MatchExactly`` 或 ``Qt.MatchContains``（忽略大小写）
        :return: 第一个命中的 :class:`TreeComboItem`，未找到返回 ``None``
        """
        text = (text or "").lower()
        for node in self._iterAllNodes():
            nodeText = (node.text() or "").lower()
            if (match == Qt.MatchContains and text in nodeText) or nodeText == text:
                return node
        return None

    def _iterAllNodes(self):
        def walk(nodes):
            for n in nodes:
                yield n
                yield from walk(n._children)
        yield from walk(self._rootItems)

    # ------------------------------------------------------------------ 文本
    def setPlaceholderText(self, text: str):
        self._placeholderText = text or ""
        self._updateText()

    def placeholderText(self) -> str:
        return self._placeholderText

    def setTextSeparator(self, sep: str):
        """设置按钮上展示多个选中项时的分隔符，默认 ``", "``"""
        self._textSeparator = sep
        self._updateText()

    def _updateText(self):
        text = self._textSeparator.join(t for t in self._displayTexts() if t)
        isPlaceholder = not text
        # QSS 通过 isPlaceholderText 动态属性显示占位色（与官方 MultiSelectComboBox 相同）
        self._updateTextState(isPlaceholder)
        self.setText(text or self._placeholderText or "")

    # ------------------------------------------------------------------ 弹窗
    def setSearchEnabled(self, enable: bool):
        """启用 / 禁用弹窗顶部的搜索框"""
        self._searchEnabled = enable

    def isSearchEnabled(self) -> bool:
        return self._searchEnabled

    def isPopupVisible(self) -> bool:
        return self._popup is not None and self._popup.isVisible()

    def showPopup(self):
        """弹出下拉树（等同调用 setPopupVisible(True)）"""
        self._showComboPopup()

    def hidePopup(self):
        """关闭下拉树"""
        if self._popup is not None:
            self._popup.hide()

    def setPopupVisible(self, visible: bool):
        if visible:
            self._showComboPopup()
        else:
            self.hidePopup()

    # ------------------------------------------------------------------ 事件
    def mousePressEvent(self, e):
        # 仅保留 QPushButton 的默认按下行为（基类会同步 isPressed）
        QPushButton.mousePressEvent(self, e)

    def mouseReleaseEvent(self, e):
        # 复用 QPushButton 的默认行为（基类 MultiSelectComboBox 会在这里打开它的
        # 扁平多选菜单，那套基于扁平 items，与本控件的树模型无关，因此不调用）
        QPushButton.mouseReleaseEvent(self, e)
        self._togglePopup()

    def _togglePopup(self):
        if self.isPopupVisible():
            self.hidePopup()
        else:
            self._showComboPopup()

    def eventFilter(self, obj, event):
        # 自身 hover / pressed 状态由基类 MultiSelectComboBox 维护
        super().eventFilter(obj, event)

        # 应用级事件过滤：模拟 ``Qt.Popup`` 的“点击外部即自动收起”。
        # 注意：基类 __init__ 期间（如 setFont 触发的样式刷新）就可能回调
        # 本方法，此时子类字段尚未建立，因此用 getattr 防御。
        popup = getattr(self, "_popup", None)
        if popup is None or not popup.isVisible():
            return False

        t = event.type()

        # 弹窗内部（含自身）的鼠标/滚轮事件放行，交给树/搜索框正常处理。
        # 注意：顶层窗口的鼠标事件从平台层进入时，receiver 可能是 Qt 内部的
        # QWidgetWindow（不是 QWidget 子类），用 popup.isAncestorOf(obj)
        # 会把“点击弹窗内部”误判为“点击外部”，导致弹窗一闪即消失。
        # 因此改用“事件全局坐标是否落在弹窗范围内”来判断内外，与接收者类型无关。
        if t in (QEvent.MouseButtonPress, QEvent.MouseButtonDblClick, QEvent.Wheel):
            gp = event.globalPosition().toPoint() if hasattr(event, "globalPosition") \
                else event.globalPos()
            if popup.frameGeometry().contains(gp):
                return False
            # 其它任意位置点击/滚动 → 收起并吞掉事件，避免误触下层控件
            popup.hide()
            return True

        # 应用整体失活（例如点击了其它程序窗口）→ 收起
        if t == QEvent.ApplicationDeactivate:
            popup.hide()

        return False

    def _showComboPopup(self):
        if self._popup is not None:
            return
        if not self._hasPopupContent():
            return

        popup = self._createPopup()
        popup.itemClicked.connect(self._onPopupItemClicked)
        popup.popupClosed.connect(self._onPopupClosed)
        self._popup = popup

        # 计算弹出方向与位置（尽量向下，空间不足向上）。
        # 窗口比“圆角卡片”四周大出 (12, 8, 12, 20) 的透明边距用于绘制软阴影，
        # 因此这里以卡片为基准定位，再外扩成窗口。
        screen = getCurrentScreenGeometry(avaliable=True)
        topLeft = self.mapToGlobal(self.rect().topLeft())
        margin = 6   # 卡片与按钮之间的间距（与官方菜单下拉一致）

        cardW = min(popup.popupWidth(), screen.width())
        cardH = popup.popupHeight()

        downSpace = screen.bottom() - topLeft.y() - self.height() - margin
        upSpace = topLeft.y() - screen.top() - margin
        popupUp = downSpace < cardH and upSpace > downSpace
        cardH = min(cardH, max(downSpace, upSpace))

        if popupUp:
            cardY = topLeft.y() - cardH - margin
        else:
            cardY = topLeft.y() + self.height() + margin
        cardX = min(max(topLeft.x(), screen.left()), screen.right() - cardW)

        ml, mt, mr, mb = _POPUP_MARGINS
        popup.setGeometry(QRect(cardX - ml, cardY - mt, cardW + ml + mr, cardH + mt + mb))

        # Qt.Tool 弹窗不会像 Qt.Popup 那样在点击别处时自动收起，
        # 安装应用级过滤器来模拟“点击外部即关闭”；同时在关闭时移除。
        QApplication.instance().installEventFilter(self)

        popup.showWithAnimation(popupUp)

        # 激活弹窗窗口以启用中文输入法（IME）
        popup.activateWindow()
        if popup._searchLineEdit.isVisible():
            popup._searchLineEdit.setFocus()

    def _onPopupClosed(self):
        QApplication.instance().removeEventFilter(self)
        self._popup = None

    # ------------------------------------------------------------------ 钩子
    def _displayTexts(self) -> List[str]:
        """把当前选中状态渲染成按钮文本列表（子类实现）"""
        raise NotImplementedError

    def _createPopup(self):
        """返回弹层实例（子类实现）"""
        raise NotImplementedError

    def _onPopupItemClicked(self, node: TreeComboItem, clickedAllChildren: bool):
        """树中某行被点击（子类实现）"""
        raise NotImplementedError

    def _clearSelectionState(self):
        """clearItems() 时清空选中状态（子类实现）"""
        raise NotImplementedError

    def _hasPopupContent(self) -> bool:
        """弹层是否有内容可展示（默认：树中存在节点）。

        内容并非来自树的子类（例如使用自定义网格面板的控件）可覆写返回
        ``True``，从而在 ``_rootItems`` 为空时仍能弹出面板。
        """
        return bool(self._rootItems)


class MultiSelectionTreeComboBox(_TreeComboBoxBase):
    """树形下拉多选框。

    宿主按钮直接继承官方 ``MultiSelectComboBox``，因此控件外观、hover/pressed、
    下拉箭头动画、深浅主题切换与官方 ComboBox 完全一致。

    信号
    ----
    * ``checkedItemsChanged = Signal(list)``  选中项（按树的深度优先顺序）变化后发出，
      参数为 ``list[TreeComboItem]``
    * ``checkedTextsChanged = Signal(list)``  与上者等价但参数为 ``list[str]``

    数据
    ----
    * 整棵树的顶层节点通过 :meth:`addItem` / :meth:`addItems` 添加，返回/接受
      :class:`TreeComboItem`，可以用其 ``addChild`` 继续构造层级。
    * 勾选行为：点击分组节点会整体勾选/取消勾选其全部叶子后代；父节点自动呈现
      部分选中状态。
    """

    checkedItemsChanged = Signal(list)   # list[TreeComboItem]
    checkedTextsChanged = Signal(list)   # list[str]

    # ------------------------------------------------------------------ init
    def __init__(
        self,
        items: Optional[Iterable] = None,
        placeholderText: Optional[str] = None,
        parent: Optional[QWidget] = None,
    ):
        super().__init__(items=items, placeholderText=placeholderText, parent=parent)

        self._checked: List[TreeComboItem] = []   # 按树顺序记录选中的叶子节点
        self._updateText()

    # ------------------------------------------------------------------ 选择
    def checkedItems(self) -> List[TreeComboItem]:
        """返回当前选中的节点列表（深度优先顺序）。"""
        return list(self._checked)

    def checkedTexts(self) -> List[str]:
        """返回当前选中的节点文本列表。"""
        return [i.text() for i in self._checked]

    def selectedTexts(self) -> List[str]:
        """兼容官方 ``MultiSelectComboBox.selectedTexts()``：返回勾选项文本。"""
        return self.checkedTexts()

    def selectedItems(self) -> List[ComboItem]:
        """兼容官方 ``MultiSelectComboBox.selectedItems()``：返回勾选项。

        返回官方 :class:`ComboItem` 列表（``.text`` 为**字符串属性**、
        ``.userData`` 为节点自带数据、``.item`` 为对应的
        :class:`TreeComboItem`），因此原本针对官方多选框写的
        ``[item.text for item in combo.selectedItems()]`` 可零改动复用；
        返回范围覆盖**任意嵌套层级的全部叶子勾选项**。

        .. note::
           需要直接操作树节点（``parent()`` / ``children()`` / 三态）时，
           请改用 :meth:`checkedItems`。
        """
        result = []
        for node in self._checked:
            item = ComboItem(text=node.text(), userData=node.userData())
            item.item = node          # 额外保留节点引用，便于取回树节点
            result.append(item)
        return result

    def setCheckedItems(self, items: Iterable[TreeComboItem]):
        """按节点引用设置选中项（会先清空再设置）。

        命中**父节点**时自动改选其全部叶子后代（与弹窗里点击分组节点
        “整体勾选”的语义一致）；只传顶层分组名也能生效。
        """
        if isinstance(items, TreeComboItem):
            items = [items]
        wanted = {n for n in items if isinstance(n, TreeComboItem)}

        newChecked = []
        for node in self._iterAllNodes():
            if not node.isLeaf():
                continue
            cur = node
            while cur is not None:
                if cur in wanted:
                    newChecked.append(node)
                    break
                cur = cur.parent()
        self._checked = newChecked
        self._updateText()
        self.checkedItemsChanged.emit(list(self._checked))
        self.checkedTextsChanged.emit(self.checkedTexts())

    def setCheckedTexts(self, texts: Union[Iterable[str], str]):
        """按文本设置选中项。

        * 命中**父节点**文本（如分组名）时自动勾选其全部叶子后代；
        * 也可直接传单个字符串，等价于传 ``[text]``。
        """
        if isinstance(texts, str):
            texts = [texts]
        wanted = set(texts)

        newChecked = []
        for node in self._iterAllNodes():
            if not node.isLeaf():
                continue
            cur = node
            while cur is not None:
                if cur.text() in wanted:
                    newChecked.append(node)
                    break
                cur = cur.parent()
        self._checked = newChecked
        self._updateText()
        self.checkedItemsChanged.emit(list(self._checked))
        self.checkedTextsChanged.emit(self.checkedTexts())

    def setAllItemsChecked(self, checked: bool = True):
        """全选 / 全部取消。"""
        self._checked = [n for n in self._iterAllNodes() if n.isLeaf()] if checked else []
        self._updateText()
        self.checkedItemsChanged.emit(list(self._checked))
        self.checkedTextsChanged.emit(self.checkedTexts())

    def clearChecks(self):
        """清空所有勾选（保留数据）。"""
        self.setAllItemsChecked(False)

    # ------------------------------------------------------------------ 钩子
    def _displayTexts(self) -> List[str]:
        return self.checkedTexts()

    def _createPopup(self):
        return _TreeComboPopup(self, self._rootItems, self._checked)

    def _onPopupItemClicked(self, node: TreeComboItem, clickedAllChildren: bool):
        # 树节点点击（已经由 popup 完成了勾选逻辑），刷新按钮文本并发出信号
        self._updateText()
        self.checkedItemsChanged.emit(list(self._checked))
        self.checkedTextsChanged.emit(self.checkedTexts())

    def _clearSelectionState(self):
        # 与旧版 clearItems() 行为一致：清空但不额外发信号
        self._checked.clear()


class TreeComboBox(_TreeComboBoxBase):
    """树形下拉单选（只保留一个当前项）。

    与官方 ``ComboBox`` 的单选交互对齐：点击弹层中任意一行即选中该项并立即
    收起弹层；树里任意节点（含分组）均可作为单一选项被选中，分组仅通过左侧
    展开箭头展开/收起，点击展开箭头不会触发选中。

    信号
    ----
    * ``currentItemChanged = Signal(object)``  当前项变化后发出（清空时为 ``None``）
    * ``currentTextChanged = Signal(str)``     与上者等价但参数为 ``str``

    数据 / 选择
    ----------
    * 添加数据方式与多选框完全相同：``addItem()`` / ``addItems()`` /
      ``clearItems()`` / ``item(i)`` / ``findItem(text)``……
    * 读取：``currentItem()`` / ``currentText()``
    * 设置：``setCurrentItem(item)`` / ``setCurrentText(text)``（文本支持
      “命中祖先分组文本 = 选其自身”，即精确匹配整棵树的任意节点）
    * 清除：``clearCurrent()``（仅清除当前选择，保留数据）
    """

    currentItemChanged = Signal(object)   # TreeComboItem | None
    currentTextChanged = Signal(str)

    # ------------------------------------------------------------------ init
    def __init__(
        self,
        items: Optional[Iterable] = None,
        placeholderText: Optional[str] = None,
        parent: Optional[QWidget] = None,
    ):
        super().__init__(items=items, placeholderText=placeholderText, parent=parent)

        self._currentNode: Optional[TreeComboItem] = None
        self._updateText()

    # ------------------------------------------------------------------ 选择
    def currentItem(self) -> Optional[TreeComboItem]:
        """当前选中的节点；未选择时返回 ``None``"""
        return self._currentNode

    def currentText(self) -> str:
        """当前选中节点的文本；未选择时返回 ``""``"""
        return self._currentNode.text() if self._currentNode is not None else ""

    def setCurrentItem(self, item: Union[TreeComboItem, str]) -> bool:
        """把 ``item`` 设为当前项。

        :param item: 传 :class:`TreeComboItem` 直接使用；传 ``str`` 时按精确
            匹配在整棵树中查找（含分组节点文本）。
        :return: 是否设置成功（文本查找未命中 / 类型不支持时返回 ``False``）
        """
        if isinstance(item, str):
            node = self.findItem(item)
            if node is None:
                return False
        elif isinstance(item, TreeComboItem):
            node = item
        else:
            return False
        return self._setCurrent(node)

    def setCurrentText(self, text: str) -> bool:
        """按文本设置当前项（同 :meth:`setCurrentItem` 传入字符串）。"""
        return self.setCurrentItem(text)

    def clearCurrent(self):
        """清除当前选择（保留数据）。"""
        if self._currentNode is None:
            return
        self._currentNode = None
        self._updateText()
        self.currentItemChanged.emit(None)
        self.currentTextChanged.emit("")

    def selectedTexts(self) -> List[str]:
        """兼容官方 ``MultiSelectComboBox.selectedTexts()``。"""
        return [self.currentText()] if self._currentNode is not None else []

    def selectedItems(self) -> List[ComboItem]:
        """兼容官方 ``MultiSelectComboBox.selectedItems()``。

        单选控件同样继承自官方 ``MultiSelectComboBox``，但内部维护的是
        “当前项”而非扁平 items，故基类实现恒为空。这里返回 0 或 1 个
        :class:`ComboItem`（``.text`` / ``.userData`` / ``.item`` 同多选版）。
        """
        if self._currentNode is None:
            return []
        item = ComboItem(
            text=self._currentNode.text(), userData=self._currentNode.userData()
        )
        item.item = self._currentNode
        return [item]

    # ------------------------------------------------------------------ 内部
    def _setCurrent(self, node: TreeComboItem) -> bool:
        if self._currentNode is node:
            return False
        self._currentNode = node
        self._updateText()
        self.currentItemChanged.emit(node)
        self.currentTextChanged.emit(node.text())
        return True

    # ------------------------------------------------------------------ 钩子
    def _displayTexts(self) -> List[str]:
        return [self._currentNode.text()] if self._currentNode is not None else []

    def _createPopup(self):
        return _TreeSelectPopup(self, self._rootItems, self._currentNode)

    def _onPopupItemClicked(self, node: TreeComboItem, clickedAllChildren: bool):
        # 单选：点击即选中并收起弹层（itemClicked 信号由 _TreeSelectPopup 发出）
        self._setCurrent(node)
        self.hidePopup()

    def _clearSelectionState(self):
        # clearItems() 清空数据后，原先指向已被移除节点的当前项也应复位
        self.clearCurrent()


class _TreeComboCard(QWidget):
    """半透明窗口里承载内容的圆角卡片（与官方菜单面板视觉一致）。

    只负责绘制浅色/深色圆角底与细边框；子控件（搜索框、树）叠加其上。
    """

    def paintEvent(self, e):
        painter = QPainter(self)
        painter.setRenderHints(QPainter.Antialiasing)
        rect = self.rect().adjusted(0, 0, -1, -1)
        # 与 qfluentwidgets 弹层/menu.qss 一致：
        #   light #F9F9F9 / dark #2B2B2B；边框 10% 透明度；圆角 9px
        color = QColor("#2b2b2b") if isDarkTheme() else QColor("#f9f9f9")
        painter.setBrush(color)
        painter.setPen(QPen(QColor(255, 255, 255, 25) if isDarkTheme()
                            else QColor(0, 0, 0, 25), 1))
        painter.drawRoundedRect(rect, 9, 9)


class _TreeComboPopup(QWidget):
    """下拉弹出的搜索 + 树面板（多选：勾选树）。

    窗口结构沿用官方 ``RoundMenu``：
    半透明白背景 → 四周留 (12, 8, 12, 20) 透明边距 → 圆角卡片 + ``QGraphicsDropShadowEffect``
    软阴影 → 弹出时以下拉 / 上拉的“逐行展开”动画出现。
    """

    itemClicked = Signal(object, bool)   # TreeComboItem, 是否为父节点整体切换
    popupClosed = Signal()

    def __init__(
        self,
        owner: "MultiSelectionTreeComboBox",
        rootItems: List[TreeComboItem],
        checked: List[TreeComboItem],
    ):
        super().__init__(None)
        # 注意：不能使用 Qt.Popup —— 在 Windows 上 Qt.Popup 窗口不会真正
        # “激活”，导致窗口内的 QLineEdit 无法启用中文输入法（IME）。
        # 改用 Qt.Tool + 无边框，由宿主控件负责“点击其它区域即收起”。
        self.setWindowFlags(Qt.Tool | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)

        self._owner = owner

        ml, mt, mr, mb = _POPUP_MARGINS
        self.vBoxLayout = QVBoxLayout(self)
        self.vBoxLayout.setContentsMargins(ml, mt, mr, mb)
        self.vBoxLayout.setSpacing(0)

        # 圆角卡片 + 官方菜单同款软阴影（blur 30、向下偏移 8、透明度 30）
        self._card = _TreeComboCard(self)
        shadow = QGraphicsDropShadowEffect(self._card)
        shadow.setBlurRadius(30)
        shadow.setOffset(0, 8)
        shadow.setColor(QColor(0, 0, 0, 30))
        self._card.setGraphicsEffect(shadow)
        self.vBoxLayout.addWidget(self._card)

        cardLayout = QVBoxLayout(self._card)
        cardLayout.setContentsMargins(6, 6, 6, 6)
        cardLayout.setSpacing(4)

        # 搜索框
        self._searchLineEdit = SearchLineEdit(self._card)
        self._searchLineEdit.setObjectName("treeSearchEdit")
        self._searchLineEdit.setPlaceholderText("搜索...")
        self._searchLineEdit.setClearButtonEnabled(True)
        self._searchLineEdit.textChanged.connect(self._onSearchTextChanged)
        self._searchLineEdit.setVisible(self._owner.isSearchEnabled())
        cardLayout.addWidget(self._searchLineEdit)

        # 树
        self._tree = TreeWidget(self._card)
        self._tree.setObjectName("treeWidget")
        self._tree.setColumnCount(1)
        self._tree.setHeaderHidden(True)
        self._tree.setRootIsDecorated(True)
        self._tree.setAnimated(True)
        self._tree.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self._tree.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self._tree.setFocusPolicy(Qt.NoFocus)
        self._tree.scrollDelegate = SmoothScrollDelegate(self._tree)
        self._tree.viewport().installEventFilter(self)

        FluentStyleSheet.TREE_VIEW.apply(self._tree)
        cardLayout.addWidget(self._tree, 1)

        # 构建树数据
        self._buildItems(rootItems, checked)

        self._dropAni: Optional[QPropertyAnimation] = None
        self._dropEndY = 0

    # ------------------------------------------------------------------ 布局
    def popupHeight(self) -> int:
        """理想卡片高度（搜索框 + 树）"""
        count = sum(1 for _ in self._owner._iterAllNodes())
        rows = max(count, 1)
        return min(56 + rows * 32, 520)

    def popupWidth(self) -> int:
        """理想卡片宽度（默认与宿主按钮同宽，且不小于 200px）"""
        return max(self._owner.width(), 200)

    # ------------------------------------------------------------------ 数据
    def _buildItems(self, rootItems, checked):
        checkedSet = set(checked)
        for node in rootItems:
            self._appendNode(None, node, checkedSet)
        self._tree.expandAll()
        self._tree.doItemsLayout()

    def _appendNode(self, parentTw, node, checkedSet):
        tw = QTreeWidgetItem(parentTw) if parentTw else QTreeWidgetItem(self._tree)
        tw.setText(0, node.text())
        tw.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
        tw.setData(0, Qt.UserRole, node)
        tw.setSizeHint(0, QSize(0, 32))
        for child in node._children:
            self._appendNode(tw, child, checkedSet)
        self._updateCheckState(tw)
        return tw

    # ------------------------------------------------------------------ 状态
    def _subtreeLeaves(self, tw) -> List[QTreeWidgetItem]:
        """返回 tw 子树下所有叶子 QTreeWidgetItem"""
        result = []
        stack = [tw]
        while stack:
            current = stack.pop()
            for i in range(current.childCount()):
                c = current.child(i)
                if c.childCount():
                    stack.append(c)
                else:
                    result.append(c)
        return result

    def _updateCheckState(self, tw):
        """根据 owner 的 checked 集合刷新 tw 的勾选显示（含父节点部分勾选）"""
        node = tw.data(0, Qt.UserRole)
        if node is None:
            return

        if node.isLeaf():
            state = Qt.Checked if node in self._owner._checked else Qt.Unchecked
        else:
            checkedLeaves = 0
            allLeaves = 0
            for leafTw in self._subtreeLeaves(tw):
                allLeaves += 1
                leafNode = leafTw.data(0, Qt.UserRole)
                if leafNode in self._owner._checked:
                    checkedLeaves += 1
            if allLeaves == 0 or checkedLeaves == 0:
                state = Qt.Unchecked
            elif checkedLeaves == allLeaves:
                state = Qt.Checked
            else:
                state = Qt.PartiallyChecked
        tw.setData(0, Qt.CheckStateRole, state.value)

    # ------------------------------------------------------------------ 事件
    def eventFilter(self, obj, event):
        if event.type() == QEvent.MouseButtonRelease:
            viewport = self._tree.viewport()
            if obj is viewport:
                pos = event.pos()
                index = self._tree.indexAt(pos)
                if index.isValid():
                    item = self._tree.itemFromIndex(index)
                    # 只处理“行内主体区域”点击，避免与展开箭头冲突
                    if self._isRowClick(item, pos):
                        self._onTreeItemClicked(item)
                        return True
        return super().eventFilter(obj, event)

    def _isRowClick(self, item, pos) -> bool:
        """点击点是否位于行主体区域而非展开箭头区。

        说明：``TreeWidget`` 用 ``level*indent()+20 ~ +10`` 作为手动展开/收起
        的点击区，这里让出该区间，避免"点箭头展开时又整行勾选"。
        """
        level = 0
        parent = item.parent()
        while parent is not None:
            level += 1
            parent = parent.parent()
        arrowZoneEnd = level * self._tree.indentation() + 20 + 12
        return pos.x() > arrowZoneEnd

    def _onTreeItemClicked(self, tw):
        node = tw.data(0, Qt.UserRole)
        if node is None:
            return

        allChildren = not node.isLeaf()
        # 分组节点：整组勾选/取消；叶子节点：单项切换
        if allChildren:
            leaves = [t.data(0, Qt.UserRole) for t in self._subtreeLeaves(tw)]
            leaves = [n for n in leaves if n is not None]
            checkedSet = set(self._owner._checked)
            if leaves and all(n in checkedSet for n in leaves):
                self._owner._checked = [n for n in self._owner._checked if n not in set(leaves)]
            else:
                checkedSet.update(leaves)
                self._owner._checked = [n for n in self._owner._iterAllNodes()
                                        if n in checkedSet and n.isLeaf()]
        else:
            if node in self._owner._checked:
                self._owner._checked = [n for n in self._owner._checked if n is not node]
            else:
                order = list(self._owner._iterAllNodes())
                self._owner._checked = [n for n in order if (n in self._owner._checked or n is node) and n.isLeaf()]

        # 刷新勾选显示
        def refresh(twItem):
            self._updateCheckState(twItem)
            for i in range(twItem.childCount()):
                refresh(twItem.child(i))
        for i in range(self._tree.topLevelItemCount()):
            refresh(self._tree.topLevelItem(i))

        self.itemClicked.emit(node, allChildren)

    # ------------------------------------------------------------------ 搜索
    def _onSearchTextChanged(self, text: str):
        keyword = (text or "").strip().lower()
        self._applyFilter(keyword)

    def _applyFilter(self, keyword: str):
        if not keyword:
            for tw in self._allTreeItems():
                tw.setHidden(False)
            self._tree.expandAll()
            return

        visible = set()
        for tw in self._allTreeItems():
            node = tw.data(0, Qt.UserRole)
            if node and keyword in (node.text() or "").lower():
                visible.add(tw)
                parent = tw.parent()
                while parent is not None:
                    visible.add(parent)
                    parent = parent.parent()

        for tw in self._allTreeItems():
            tw.setHidden(tw not in visible)
            if tw in visible and tw.childCount():
                self._tree.expandItem(tw)

    def _allTreeItems(self):
        iterator = QTreeWidgetItemIterator(self._tree)
        items = []
        while iterator.value() is not None:
            items.append(iterator.value())
            iterator += 1
        return items

    # ------------------------------------------------------------------ 窗口
    def showWithAnimation(self, pullUp: bool):
        """以官方 ComboBox 下拉/上拉动画弹出（逐行展开，250ms OutQuad）。

        动画方式与 ``RoundMenu`` 的 DropDown / PullUp 动画完全一致：
        先把窗口放到最终位置的上/下方半个窗口高，动画期间通过临时 mask
        只显示“当前应可见”的部分，从而实现从边缘逐行展开的效果。

        时序上严格对齐官方 ``RoundMenu.exec``：**先启动动画再 show()**。
        动画 ``start()`` 会同步把属性推进到首帧（move 到起点 + 应用初始裁剪），
        因此窗口首次绘制时就处于正确的动画起点姿态；
        反过来若先 ``show()`` 再启动动画，窗口会以“完整内容、无裁剪”的
        姿态被渲染至少一帧，造成肉眼可见的闪烁。
        """
        x, y = self.x(), self.y()
        h = self.height()
        startY = y - h // 2 if not pullUp else y + h // 2

        # 预先就位：位置与首帧裁剪与 _onDropValueChanged 的公式保持一致
        self.move(x, startY)
        self.setMask(QRegion(0, y - startY, self.width(), self.height()))

        self._dropEndY = y
        self._dropAni = QPropertyAnimation(self, b"pos", self)
        self._dropAni.setDuration(250)
        self._dropAni.setEasingCurve(QEasingCurve.OutQuad)
        self._dropAni.setStartValue(QPoint(x, startY))
        self._dropAni.setEndValue(QPoint(x, y))
        self._dropAni.valueChanged.connect(self._onDropValueChanged)
        self._dropAni.finished.connect(self._onDropFinished)

        # 先让动画把窗口推进到起点姿态，再显示窗口
        self._dropAni.start()
        self.show()
        self.raise_()

    def _onDropValueChanged(self):
        if self._dropEndY is None:
            return
        y = self._dropEndY - self.pos().y()
        self.setMask(QRegion(0, y, self.width(), self.height()))

    def _onDropFinished(self):
        self.setMask(QRegion())

    def hideEvent(self, e):
        super().hideEvent(e)
        self.popupClosed.emit()
        self.deleteLater()

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Escape:
            self.hide()
            return
        super().keyPressEvent(e)


class _FlatMultiSelectPopup(_TreeComboPopup):
    """扁平多选弹层：搜索框 + 勾选列表，供 :class:`MultiSelectComboBox` 使用。

    复用基类的窗口外壳（圆角卡片 / 软阴影 / 下拉展开动画 / 点击外部收起 /
    Esc 关闭 / 支持中文输入法的搜索框），只把树换成扁平列表：

    * 每行是一个带复选框的条目，点击即切换勾选，弹层保持打开；
    * 列表顶部固定“全选”行：有搜索词时只全选当前可见的条目；
    * 勾选结果直接写回宿主的 ``_selectedIndices``，由宿主刷新按钮文本并发信号；
    * 搜索只按条目文本过滤显示，不改变已勾选状态。
    """

    itemToggled = Signal(int)   # 被切换的条目在 ``owner.items`` 中的下标

    #: “全选”行在 ``QListWidgetItem`` 的 UserRole 中使用的哨兵下标
    _SELECT_ALL = -1

    def __init__(self, owner: MultiSelectComboBox, items, selectedIndices):
        self._items = list(items)
        self._popupUp = False          # 由宿主在定位后设置
        self._maxCardHeight = 520      # 屏幕可用空间对卡片高度的限制
        super().__init__(owner, [], [])
        self._buildList(selectedIndices)

    def _buildItems(self, rootItems, checked):
        """扁平列表不使用树，覆写基类的建树逻辑。"""
        pass

    def _buildList(self, selectedIndices):
        # 隐藏（而非销毁）树，复用基类已建好的窗口 / 卡片 / 搜索框
        self._tree.hide()

        self._list = QListWidget(self._card)
        self._list.setObjectName("multiSelectComboListWidget")
        self._list.setItemDelegate(CheckBoxMenuItemDelegate(self._list))
        self._list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self._list.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self._list.setFocusPolicy(Qt.NoFocus)
        self._list.setMouseTracking(True)
        self._list.setStyleSheet("background: transparent; border: none;")
        self._list.scrollDelegate = SmoothScrollDelegate(self._list)

        # 第一行固定为“全选”：有搜索词时只对当前可见（过滤后）的条目生效
        self._allRow = QListWidgetItem("全选")
        self._allRow.setData(Qt.UserRole, self._SELECT_ALL)
        self._allRow.setData(Qt.CheckStateRole, Qt.Unchecked)
        self._allRow.setSizeHint(QSize(0, 36))
        self._list.addItem(self._allRow)

        selected = set(selectedIndices)
        for index, item in enumerate(self._items):
            row = QListWidgetItem(item.text)
            row.setData(Qt.UserRole, index)
            row.setData(
                Qt.CheckStateRole,
                Qt.Checked if index in selected else Qt.Unchecked,
            )
            row.setSizeHint(QSize(0, 36))
            if not item.isEnabled:
                row.setFlags(Qt.NoItemFlags)
            self._list.addItem(row)

        self._list.itemClicked.connect(self._onItemClicked)
        self._card.layout().addWidget(self._list, 1)
        self._updateAllRowState()

    # ------------------------------------------------------------------ 事件
    def _visibleItemRows(self) -> List[QListWidgetItem]:
        """当前可见且可操作的候选项行（不含“全选”行）。"""
        rows = []
        for i in range(1, self._list.count()):
            row = self._list.item(i)
            index = row.data(Qt.UserRole)
            if row.isHidden() or not self._items[index].isEnabled:
                continue
            rows.append(row)
        return rows

    def _updateAllRowState(self):
        """按可见条目的勾选情况刷新“全选”行的复选框。"""
        rows = self._visibleItemRows()
        self._allRow.setHidden(not rows)

        owner = self._owner
        allChecked = bool(rows) and all(
            row.data(Qt.UserRole) in owner._selectedIndices for row in rows
        )
        self._allRow.setData(
            Qt.CheckStateRole, Qt.Checked if allChecked else Qt.Unchecked
        )

    def _toggleAllVisible(self):
        """全选 / 取消全选当前可见的条目。"""
        rows = self._visibleItemRows()
        if not rows:
            return

        owner = self._owner
        # 只要还有未勾选的可见条目就全选，否则全部取消
        selectAll = any(
            row.data(Qt.UserRole) not in owner._selectedIndices for row in rows
        )
        for row in rows:
            index = row.data(Qt.UserRole)
            if selectAll:
                owner._selectedIndices.add(index)
            else:
                owner._selectedIndices.discard(index)
            row.setData(Qt.CheckStateRole, Qt.Checked if selectAll else Qt.Unchecked)

        self._updateAllRowState()
        self.itemToggled.emit(self._SELECT_ALL)

    def _onItemClicked(self, row):
        index = row.data(Qt.UserRole)
        if index == self._SELECT_ALL:
            self._toggleAllVisible()
            return
        if index is None or not (0 <= index < len(self._items)):
            return
        if not self._items[index].isEnabled:
            return

        owner = self._owner
        if index in owner._selectedIndices:
            owner._selectedIndices.discard(index)
            checkState = Qt.Unchecked
        else:
            owner._selectedIndices.add(index)
            checkState = Qt.Checked

        # 与复选框的绘制状态保持同步
        row.setData(Qt.CheckStateRole, checkState)
        self._updateAllRowState()
        self.itemToggled.emit(index)

    # ------------------------------------------------------------------ 搜索
    def _applyFilter(self, keyword: str):
        keyword = (keyword or "").strip().lower()
        for i in range(1, self._list.count()):
            row = self._list.item(i)
            row.setHidden(bool(keyword) and keyword not in (row.text() or "").lower())
        self._updateAllRowState()
        self._resizeToContent()

    def _resizeToContent(self):
        """按可见行数收缩 / 展开弹层（上拉弹出时保持底边不动）。"""
        # 展开动画进行中尺寸由动画控制，等动画结束再调整
        if (
            self._dropAni is not None
            and self._dropAni.state() == QAbstractAnimation.Running
        ):
            return
        visible = len(self._visibleItemRows()) + (0 if self._allRow.isHidden() else 1)
        header = 56 if self._owner.isSearchEnabled() else 12
        cardH = min(header + visible * 36, 520, self._maxCardHeight)

        ml, mt, mr, mb = _POPUP_MARGINS
        height = cardH + mt + mb
        if height == self.height():
            return

        bottom = self.y() + self.height()
        self.resize(self.width(), height)
        if self._popupUp:
            # 卡片的布局有最小高度，resize 后以实际高度为准，保持底边不动
            self.move(self.x(), bottom - self.height())

    # ------------------------------------------------------------------ 布局
    def popupHeight(self) -> int:
        # 56 = 卡片上下边距 + 搜索框高度；关闭搜索时只保留边距
        header = 56 if self._owner.isSearchEnabled() else 12
        return min(header + (len(self._items) + 1) * 36, 520)

    def popupWidth(self) -> int:
        return max(self._owner.width(), 200)

    def _onDropFinished(self):
        super()._onDropFinished()
        # 动画期间输入的搜索词可能因尺寸被动画接管而未生效，结束时补一次
        self._resizeToContent()


class _TreeSelectPopup(_TreeComboPopup):
    """下拉弹出的搜索 + 树面板（单选：点击即选中，无勾选态）。

    复用多选弹层的全部窗口 / 卡片 / 阴影 / 动画 / 搜索逻辑，仅替换两处：
    * 构建时不做勾选态，把“当前项”对应的行高亮为选中；
    * 点击任意行 = 选中该节点（通过 ``itemClicked`` 交给宿主，由宿主收起）。
    """

    def __init__(
        self,
        owner: "TreeComboBox",
        rootItems: List[TreeComboItem],
        current: Optional[TreeComboItem],
    ):
        self._currentNode = current
        self._currentTw: Optional[QTreeWidgetItem] = None
        super().__init__(owner, rootItems, [])

    # ------------------------------------------------------------------ 数据
    def _buildItems(self, rootItems, checked):
        self._currentTw = None
        for node in rootItems:
            self._appendSelectNode(None, node)
        self._tree.expandAll()
        self._tree.doItemsLayout()
        if self._currentTw is not None:
            self._tree.setCurrentItem(self._currentTw)
            self._tree.scrollToItem(self._currentTw)

    def _appendSelectNode(self, parentTw, node):
        tw = QTreeWidgetItem(parentTw) if parentTw else QTreeWidgetItem(self._tree)
        tw.setText(0, node.text())
        tw.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
        tw.setData(0, Qt.UserRole, node)
        tw.setSizeHint(0, QSize(0, 32))
        for child in node._children:
            self._appendSelectNode(tw, child)
        if node is self._currentNode:
            self._currentTw = tw
        return tw

    # ------------------------------------------------------------------ 事件
    def _onTreeItemClicked(self, tw):
        node = tw.data(0, Qt.UserRole)
        if node is None:
            return
        # 单击即选中（行高亮跟随点击），整行点击与点击父节点文本等同：
        # 分组节点也可作为一个“当前项”被选中。
        self._tree.setCurrentItem(tw)
        self.itemClicked.emit(node, False)


#: 网格弹层中复选框的目标边长。
#: :class:`CheckBox` 的指示器恒为 20×20，且绘制在控件左边缘（因样式表带着
#: ``margin-left: 1px``，实际落在 x = 1），所以把控件宽度约束到这个尺寸
#: 再居中摆放，指示器的几何中心便与格子中心重合。
_GRID_CHECKBOX_SIZE = 22


class GridMultiSelectPopup(_TreeComboPopup):
    """网格多选弹层：以“行 × 列”的表格形式勾选项目。

    与树形弹层复用同一套窗口外壳（圆角卡片 / 软阴影 / 下拉展开动画 /
    点击外部收起 / Esc 关闭），仅把内容区替换为一张网格：

    * ``rowLabels``：行标题（如 ``"上午第1节"``）；
    * ``colLabels``：列标题（如 ``"星期一"``）；
    * ``cellTexts``：``{(row, col): 完整文本}``，每个单元格展示的文本；
    * ``selected``：初始勾选的文本集合。

    每个单元格是一个 :class:`CheckBox`（支持多选）。勾选变化时以
    :class:`TreeComboItem` 承载文本同步回宿主的 ``_checked``，因此
    ``checkedTexts()`` / ``selectedItems()`` / ``checkedItemsChanged``
    等既有读取 API 全部直接可用。

    典型用途：以“空课表”形式选择上课时间（列 = 星期，行 = 节次）。
    """

    def __init__(
        self,
        owner: "MultiSelectionTreeComboBox",
        rowLabels: Iterable[str],
        colLabels: Iterable[str],
        cellTexts: dict,
        selected: Optional[Iterable[str]] = None,
    ):
        self._rowLabels = list(rowLabels)
        self._colLabels = list(colLabels)
        self._cellTexts = dict(cellTexts)
        self._selectedTexts = set(selected or ())
        self._boxes: List[tuple] = []
        super().__init__(owner, [], [])
        self._buildGrid()

    # ------------------------------------------------------------------ 构建
    def _buildItems(self, rootItems, checked):
        """网格弹层不使用树，覆写为空实现。"""
        pass

    def _buildGrid(self):
        # 复用基类创建好的窗口 / 卡片 / 搜索框，只把树替换为网格面板。
        # 这里隐藏（而非销毁）树：隐藏项不参与布局、不接收鼠标事件，
        # 同时避免基类 eventFilter / 搜索逻辑引用已删除对象。
        self._tree.hide()

        grid = QWidget(self._card)
        layout = QGridLayout(grid)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setHorizontalSpacing(0)
        layout.setVerticalSpacing(0)

        # 标题与单元格的边框颜色（随主题切换）
        isDark = isDarkTheme()
        lineColor = "rgba(255,255,255,0.15)" if isDark else "rgba(0,0,0,0.12)"
        textColor = "#FFFFFF" if isDark else "#1F1F1F"
        headerStyle = (
            "background-color: transparent; "
            f"color: {textColor}; "
            f"border: 1px solid {lineColor};"
            " padding: 6px 10px; font-weight: 500;"
        )

        # 列标题（第 0 列留给行标题）
        for col, colText in enumerate(self._colLabels):
            label = QLabel(colText, grid)
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            label.setStyleSheet(headerStyle)
            label.setMinimumHeight(28)
            layout.addWidget(label, 0, col + 1)

        # 数据格：每格一个居中的多选框，不再显示完整时间字符串
        for row, rowText in enumerate(self._rowLabels):
            label = QLabel(rowText, grid)
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            label.setStyleSheet(headerStyle)
            label.setMinimumHeight(40)
            layout.addWidget(label, row + 1, 0)
            for col in range(len(self._colLabels)):
                text = self._cellTexts.get((row, col), "")
                cell = QWidget(grid)
                # 用 ID 选择器限定作用域：无选择器的样式表会向下继承到子控件，
                # 导致复选框也被画上一圈边框，因此这里只匹配单元格自身。
                cell.setObjectName("gridCell")
                cell.setStyleSheet(
                    "#gridCell {"
                    " background-color: transparent;"
                    f" border: 1px solid {lineColor};"
                    " }"
                )
                cell.setMinimumSize(40, 44)

                cellLayout = QVBoxLayout(cell)
                cellLayout.setContentsMargins(0, 0, 0, 0)
                cellLayout.setSpacing(0)

                box = CheckBox(cell)
                box.setToolTip(text)
                box.setChecked(text in self._selectedTexts)
                # CheckBox 自带样式表里有 min-width: 28px; min-height: 22px，
                # 会在 polish 时把控件撑到 29px 宽，使左对齐的指示器偏出中心；
                # 这里追加同选择器规则（后声明者胜）压回目标尺寸。
                box.setStyleSheet(
                    box.styleSheet()
                    + "\nCheckBox {"
                    f" min-width: {_GRID_CHECKBOX_SIZE}px;"
                    f" min-height: {_GRID_CHECKBOX_SIZE}px;"
                    " }"
                )
                # 指示器固定 20×20 且绘制在控件左边缘（x=1），
                # 故把控件尺寸限制为 22×22，居中摆放后视觉上正好居中。
                box.setFixedSize(_GRID_CHECKBOX_SIZE, _GRID_CHECKBOX_SIZE)
                box.toggled.connect(self._onBoxToggled)
                # 逐控件指定居中（布局级的 setAlignment 对顶层布局无效）
                cellLayout.addWidget(box, 0, Qt.AlignmentFlag.AlignCenter)

                layout.addWidget(cell, row + 1, col + 1)
                self._boxes.append((text, box, cell))

        self._grid = grid
        self._card.layout().addWidget(grid, 1)

    # ------------------------------------------------------------------ 状态
    def _onBoxToggled(self, _checked: bool):
        texts = [text for text, box, _ in self._boxes if box.isChecked()]
        self._selectedTexts = set(texts)
        # 以 TreeComboItem 承载文本，复用宿主既有的 checked* / selected* API
        self._owner._checked = [TreeComboItem(text=t) for t in texts]
        self.itemClicked.emit(None, False)

    # ------------------------------------------------------------------ 搜索
    def _applyFilter(self, keyword: str):
        keyword = (keyword or "").strip().lower()
        for text, box, cell in self._boxes:
            visible = not keyword or keyword in (text or "").lower()
            cell.setVisible(visible)
            # 复选框本身状态与单元格同步
            box.setVisible(visible)

    # ------------------------------------------------------------------ 布局
    def popupHeight(self) -> int:
        return min(self._grid.sizeHint().height() + 12, 640)

    def popupWidth(self) -> int:
        return max(self._grid.sizeHint().width() + 12, 200)
