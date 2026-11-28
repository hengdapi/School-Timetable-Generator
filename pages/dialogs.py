"""生成页面用到的各种对话框（前端组件，不含业务逻辑）"""

import time

from PySide6.QtCore import QSize

from pages.ui_widgets import *
from core.timetable_core import save_current_plan, delete_plans


class PlanManagerMsgbox(MessageBoxBase):
    """整合保存/加载/删除课程表方案的操作对话框，模仿并课设置页的列表布局"""

    def __init__(self, curr_plan_name: str = "", parent=None):
        super().__init__(parent=parent)
        self.action_taken = None  # 记录用户执行的操作："save"|"load"|"delete"|None
        self.action_plan_name = None  # 保存/删除的方案名称，供调用方读取结果
        self.action_plan_desc = ""  # 保存的方案描述
        # --- 方案列表 ---
        subheader("课程表方案", self, self.viewLayout)
        write("在下方列表中选择方案，可按住ctrl进行多选：", self, self.viewLayout, 0)
        self.plan_list = RoundListWidget(self)
        self.delegate = RoundListItemDelegate(self.plan_list)
        self.delegate.sizeHint = lambda option, idx: QSize(option.rect.width(), 72)
        self.plan_list.setItemDelegate(self.delegate)
        self.plan_list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.plan_list.currentItemChanged.connect(self.on_list_selected)
        # itemSelectionChanged 覆盖点击、键盘、多选等所有选择变化（clicked 不覆盖程序化选择）
        self.plan_list.itemSelectionChanged.connect(self.refresh_button_states)
        add_widget(self.plan_list, self.viewLayout, 0)

        # --- 方案信息输入 ---
        self.operation_layout = QGridLayout()
        self.operation_layout.setColumnStretch(1, 1)
        self.operation_layout.addWidget(write("方案名称：", self, QVBoxLayout()), 0, 0)
        self.operation_layout.addWidget(write("方案描述：", self, QVBoxLayout()), 1, 0)
        self.name_input = EditableComboBox()
        self.name_input.addItems(cfg.timetable_plans.value.keys())
        self.name_input.setCompleter(QCompleter(list(cfg.timetable_plans.value.keys()), self.name_input))
        self.name_input.setMaximumWidth(400)
        self.name_input.textChanged.connect(self.on_input_name)
        self.operation_layout.addWidget(self.name_input, 0, 1)
        self.desc_input = LineEdit()
        self.desc_input.setMaximumWidth(400)
        self.operation_layout.addWidget(self.desc_input, 1, 1)
        self.viewLayout.addLayout(self.operation_layout)

        # --- 操作按钮 ---
        self.yesButton.setText("保存方案")
        self.yesButton.setIcon(FluentIcon.SAVE)

        self.loadButton = PushButton("加载方案")
        self.loadButton.setIcon(FluentIcon.HISTORY)
        self.loadButton.clicked.connect(self.load_plan)
        self.buttonLayout.insertWidget(1, self.loadButton)

        self.deleteButton = PushButton("删除方案")
        self.deleteButton.setIcon(FluentIcon.DELETE)
        self.deleteButton.clicked.connect(self.del_plan)
        self.buttonLayout.insertWidget(2, self.deleteButton)

        self.cancelButton.setText("关闭")
        self.cancelButton.setIcon(FluentIcon.CLOSE)

        # 初始化当前方案名称
        self.curr_plan_name = curr_plan_name if curr_plan_name not in ("未保存", "无") else ""
        if self.curr_plan_name:
            self.name_input.setText(self.curr_plan_name)
            self.on_input_name()

        self.refresh_plans_list()

    def refresh_button_states(self):
        self.loadButton.setEnabled(bool(self.plan_list.selectedItems()))
        self.deleteButton.setEnabled(bool(self.plan_list.selectedItems()))
        self.loadButton.setEnabled(len(self.plan_list.selectedItems()) == 1)

    def refresh_plans_list(self):
        self.plan_list.clear()
        self.plan_list.setFixedHeight(min(275, len(cfg.timetable_plans.value) * 72)+20)
        for plan_name, plan_info in cfg.timetable_plans.value.items():
            item = QListWidgetItem(f"{plan_name}\n保存时间：{plan_info['time']}\n描述：{plan_info['desc']}")
            item.setData(Qt.UserRole, plan_name)
            self.plan_list.addItem(item)
        # 方案名候选列表同步更新（保存新方案/删除方案后补全与下拉仍可用），并保留已输入的文本
        plan_names = list(cfg.timetable_plans.value.keys())
        if [self.name_input.itemText(i) for i in range(self.name_input.count())] != plan_names:
            curr_text = self.name_input.text()
            self.name_input.clear()
            self.name_input.addItems(plan_names)
            self.name_input.setCompleter(QCompleter(plan_names, self.name_input))
            if curr_text in plan_names:
                self.name_input.setCurrentText(curr_text)
        # addItems 不会触发 textChanged，这里显式同步一次按钮文案（保存方案/覆盖方案）
        self.on_input_name()
        self.refresh_button_states()

    def on_list_selected(self, item):
        if not item:
            return
        plan_name = item.data(Qt.UserRole)
        plan_info = cfg.timetable_plans.value[plan_name]
        self.name_input.setText(plan_name)
        self.desc_input.setText(plan_info["desc"])
        self.refresh_button_states()

    def on_input_name(self):
        if self.name_input.text() in cfg.timetable_plans.value:
            self.desc_input.setText(cfg.timetable_plans.value[self.name_input.text()]["desc"])
            self.yesButton.setText("覆盖方案")
        else:
            self.yesButton.setText("保存方案")

    def check(self):
        if len(self.name_input.text()) < 1:
            Toast.error("请输入方案名称", "", parent=self, duration=2000)
            return False
        return True

    def validate(self) -> bool:
        if not self.check():
            return False
        plan_name = self.name_input.text()
        plan_desc = self.desc_input.text()
        # 覆盖已有方案前提醒，避免误把已保存的课表内容冲掉
        if plan_name in cfg.timetable_plans.value:
            old_plan = cfg.timetable_plans.value[plan_name]
            dialog = MessageBox(
                "确认覆盖方案？",
                f"方案“{plan_name}”已存在（保存时间：{old_plan['time']}）\n"
                f"描述：{old_plan['desc'] or '无'}\n"
                "覆盖后该方案原有的课表将被当前课表替换，是否继续覆盖？",
                self
            )
            if not dialog.exec():
                Toast.info("已取消覆盖方案", f"方案“{plan_name}”保持不变", parent=self, duration=2000)
                return False
        # 保存时间取点击保存的时刻，保证列表中显示的是真实保存时间
        plan_time = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime())
        save_current_plan(plan_name, plan_desc, plan_time)
        self.refresh_plans_list()
        # 刷新会清空选中，按方案名重新选中，便于保存后直接加载/删除
        for row in range(self.plan_list.count()):
            if self.plan_list.item(row).data(Qt.UserRole) == plan_name:
                self.plan_list.setCurrentRow(row)
                break
        self.action_taken = "save"
        self.action_plan_name = plan_name
        self.action_plan_desc = plan_desc
        Toast.success("方案保存成功", f"成功保存方案：{plan_name}", parent=self, duration=3000)
        return False

    def load_plan(self):
        """记录要加载的方案并关闭对话框，由调用方确认后应用（保证撤销栈记录的是加载前的课表）"""
        if not self.plan_list.selectedItems():
            return
        self.action_taken = "load"
        self.action_plan_name = self.plan_list.selectedItems()[0].data(Qt.UserRole)
        self.accept()

    def del_plan(self):
        selected_items = self.plan_list.selectedItems()
        if not selected_items:
            return
        plan_names = [item.data(Qt.UserRole) for item in selected_items]
        dialog = MessageBox("确认删除方案？", f"删除方案将会永久删除方案文件，确定要删除以下方案吗？\n{', '.join(plan_names)}", self)
        if not dialog.exec():
            return
        delete_plans(plan_names)
        self.curr_plan_name = ""
        self.action_taken = "delete"
        self.action_plan_name = plan_names
        # 输入框里可能正显示刚被删掉的方案名，先清空再刷新，避免误覆盖
        self.name_input.setText("")
        self.desc_input.clear()
        self.refresh_plans_list()
        Toast.success("方案删除成功", f"成功删除方案：{', '.join(plan_names)}", parent=self, duration=3000)

class ForceExchangeMsgbox(MessageBoxBase):
    def __init__(self,failed_reasons:dict[str,set[str]],conflict_lessons:set[tuple[Class,Time]], parent=None):
        super().__init__(parent=parent)
        subheader("强制调课",self,self.viewLayout)
        write("由于以下原因，您的调课操作无法完成：",self,self.viewLayout,0)
        self.reason_tree=TreeWidget()
        self.reason_tree.setHeaderHidden(True)
        for lesson,reasons in failed_reasons.items():
            if not reasons:
                continue
            top_item=QTreeWidgetItem()
            top_item.setText(0,lesson)
            for reason in reasons:
                child_item=QTreeWidgetItem()
                child_item.setText(0,reason)
                top_item.addChild(child_item)
            self.reason_tree.addTopLevelItem(top_item)
        self.reason_tree.setFixedSize(700,230)
        self.reason_tree.expandAll()
        add_widget(self.reason_tree,self.viewLayout,0)
        write("是否要强制调课？",self,self.viewLayout,0)
        if conflict_lessons:
            write("强制调课后，以下导致冲突的课程将会自动放在对应班级的暂存区中：",self,self.viewLayout,0)
            self.conflict_list=RoundListWidget()
            self.conflict_list.setFixedSize(700,min(len(conflict_lessons)*50,230))
            for lesson in conflict_lessons:
                self.conflict_list.addItem(f"{lesson[0]} {lesson[1]} {lesson[0].get_lessons(lesson[1])[0 if lesson[1].all or lesson[1].sin else 1]}")
            add_widget(self.conflict_list,self.viewLayout,0)
        write("若原因中包含规则冲突，强制调课后将无视导致冲突的规则",self,self.viewLayout,0)
        self.yesButton.setText("强制调课")
        self.yesButton.setIcon(FluentIcon.SYNC)

class SelectCustomClassesMsgbox(MessageBoxBase):
    def __init__(self,mode:str,parent=None):
        super().__init__(parent=parent)
        if mode=="generate":
            subheader("自定义生成部分课表",self,self.viewLayout)
            write("请选择为哪些班级生成课表：",self,self.viewLayout,0)
            self.yesButton.setText("生成课表")
            self.yesButton.setIcon(FluentIcon.BRUSH)
        elif mode=="check":
            subheader("自定义检查部分课表",self,self.viewLayout)
            write("请选择要检查哪些班级的课表：",self,self.viewLayout,0)
            self.yesButton.setText("检查冲突")
            self.yesButton.setIcon(FluentIcon.SEARCH)
        else:
            subheader("自定义清空部分课表",self,self.viewLayout)
            write("请选择清空哪些班级的课表：",self,self.viewLayout,0)
            self.yesButton.setText("清空课表")
            self.yesButton.setIcon(FluentIcon.DELETE)
        self.class_combo=ClassMultiSelectionCombobox()
        add_widget(self.class_combo,self.viewLayout)

    def validate(self) -> bool:
        if not self.class_combo.checkedTexts():
            Toast.error("请选择班级","",duration=-1,parent=self)
            return False
        return True

class ChooseLessonMsgbox(MessageBoxBase):
    """某个位置有多节课时，选择要跳转到哪一节"""

    def __init__(self,title:str,lessons:list[tuple[Class,Subject,Time]],parent=None):
        """
        :param title: 弹窗标题（说明是谁在该位置有多少节课）
        :param lessons: 多个班级课程组成的列表，每个元素为(班级,学科,Time)
        :param parent: 父窗口
        """
        super().__init__(parent=parent)
        self.lessons=lessons
        self.selected_lesson=None  # 用户选择的结果
        subheader(title,self,self.viewLayout)
        write("双击时可跳转到对应班级的对应课程，请选择要跳转的课程：",self,self.viewLayout,0)
        self.class_list=RoundListWidget(self)
        # 通过自定义 Delegate 设置项高度（不破坏原有 QSS）
        self.delegate=RoundListItemDelegate(self.class_list)
        self.delegate.sizeHint=lambda option,idx:QSize(option.rect.width(),48)
        self.class_list.setItemDelegate(self.delegate)
        self.class_list.setFixedHeight(min(len(lessons)*50,300))
        self.class_list.itemDoubleClicked.connect(self.jump_to_lesson)
        for clas,subject,time in lessons:
            self.class_list.addItem(f"{clas}  {subject}  {time}")
        add_widget(self.class_list,self.viewLayout,0)
        self.yesButton.setText("跳转")
        self.yesButton.setIcon(FluentIcon.SEND)

    def jump_to_lesson(self,item):
        """双击某节课：记录所选课程并关闭对话框（由调用方跳转过去）"""
        if item is None:
            return
        selected_row=self.class_list.indexFromItem(item).row()
        if 0<=selected_row<len(self.lessons):
            self.selected_lesson=self.lessons[selected_row]
            self.accept()

    def validate(self) -> bool:
        if not self.class_list.selectedItems():
            Toast.error("请先选择课程","",duration=-1,parent=self)
            return False
        selected_row=self.class_list.indexFromItem(self.class_list.selectedItems()[0]).row()
        if 0<=selected_row<len(self.lessons):
            self.selected_lesson=self.lessons[selected_row]
        return True

class CheckConflictMsgbox(MessageBoxBase):
    """一键检查冲突的结果对话框，双击或点击"跳转"可跳到冲突位置"""

    def __init__(self,conflicts:list,parent=None,scope_name:str="",classes:list|None=None):
        """
        :param conflicts: 冲突列表，元素为 core.timetable_core.Conflict
        :param parent: 父窗口
        :param scope_name: 检查范围的名称（如"高一1班"），显示在标题中
        :param classes: 实际检查的班级列表，用于统计未排课程数；None 表示全部班级
        """
        super().__init__(parent=parent)
        self.conflicts=conflicts
        self.selected_conflict=None  # 用户选择要跳转的冲突
        subheader(f"检查冲突（{scope_name}）" if scope_name else "检查冲突",self,self.viewLayout)
        if classes is None:
            classes=lesson_info.class_lst
        left_num=sum(len(clas.left_subjects) for clas in classes)
        if conflicts:
            write(f"共发现 {len(conflicts)} 处冲突，双击可跳转到对应班级的对应位置：",self,self.viewLayout,0)
        else:
            write("未发现课程冲突或规则冲突",self,self.viewLayout,0)
        if left_num:
            write(f"注意：当前还有 {left_num} 节课没有排入课表（在暂存区中）",self,self.viewLayout,0)
        self.conflict_tree=TreeWidget()
        self.conflict_tree.setHeaderHidden(True)
        groups={}
        for conflict in conflicts:
            groups.setdefault(conflict.category,[]).append(conflict)
        for category,items in groups.items():
            top_item=QTreeWidgetItem()
            top_item.setText(0,f"{category}（{len(items)} 处）")
            for conflict in items:
                child_item=QTreeWidgetItem()
                child_item.setText(0,conflict.message)
                child_item.setData(0,Qt.UserRole,conflict)
                top_item.addChild(child_item)
            self.conflict_tree.addTopLevelItem(top_item)
        self.conflict_tree.expandAll()
        self.conflict_tree.itemDoubleClicked.connect(self.jump_to_conflict)
        if conflicts:
            self.conflict_tree.setFixedSize(820,min(170+len(conflicts)*26,470))
            add_widget(self.conflict_tree,self.viewLayout,0)
        if conflicts:
            self.yesButton.setText("跳转到所选冲突")
            self.yesButton.setIcon(FluentIcon.SEND)
        # else:
        #     self.yesButton.setText("知道了")
        #     self.yesButton.setIcon(FluentIcon.COMPLETED)

    def jump_to_conflict(self,item):
        """双击某处冲突：记录所选冲突并关闭对话框（由调用方跳转过去）"""
        if item is None or item.parent() is None:
            return  # 双击的是分组标题，不处理
        self.selected_conflict=item.data(0,Qt.UserRole)
        self.accept()

    def validate(self) -> bool:
        if not self.conflicts:
            return True  # 没有冲突，直接关闭
        item=self.conflict_tree.currentItem()
        if item is None or item.parent() is None:  # 没有选中具体冲突（或选中的是分组）
            Toast.error("请先选择一处冲突","",duration=2000,parent=self)
            return False
        self.selected_conflict=item.data(0,Qt.UserRole)
        return True

class SubstituteLessonMsgbox(MessageBoxBase):
    """临时课表中为某节课设置代课老师"""

    def __init__(self,clas:Class,time:Time,subjects:list[Subject],existing:dict|None=None,parent=None):
        """
        :param clas: 班级
        :param time: 节次时间（整周）
        :param subjects: 该位置的课程（单双周时有两门）
        :param existing: 已有的代课记录 {"all"|"sin"|"dou": 老师名}
        """
        super().__init__(parent=parent)
        self.clas=clas
        self.subjects=subjects
        self.existing=dict(existing or {})
        self.week=None          # 结果：代课的节次 "all"|"sin"|"dou"
        self.teacher_name=""    # 结果：代课老师
        self.remove=False       # 结果：是否取消代课

        subheader("设置代课",self,self.viewLayout)
        write(f"{clas}　{time}",self,self.viewLayout,0)
        self.week_combo=None
        if len(subjects)>=2:
            write("该位置有单双周两门课，请选择要代课的节次：",self,self.viewLayout,0)
            self.week_combo=ComboBox()
            self.week_combo.addItems([f"单周：{subjects[0]}",f"双周：{subjects[1]}"])
            self.week_combo.currentIndexChanged.connect(self.sync_teacher)
            add_widget(self.week_combo,self.viewLayout)
        elif subjects:
            write(f"课程：{subjects[0]}",self,self.viewLayout,0)
        self.weeks=["sin","dou"] if self.week_combo else ["all"]

        write("选择或输入代课老师：",self,self.viewLayout,0)
        self.teacher_combo=EditableComboBox()
        self.teacher_combo.addItems(lesson_info.teacher_names)
        self.teacher_combo.setMaximumWidth(400)
        add_widget(self.teacher_combo,self.viewLayout)
        self.sync_teacher()

        self.yesButton.setText("确定")
        if self.existing:
            self.remove_button=PushButton("取消代课")
            self.remove_button.setIcon(FluentIcon.DELETE)
            self.remove_button.clicked.connect(self.cancel_substitute)
            self.buttonLayout.insertWidget(1,self.remove_button)

    def current_week(self)->str:
        return self.weeks[self.week_combo.currentIndex()] if self.week_combo else "all"

    def sync_teacher(self):
        """切换单双周时，按该节次已有的代课记录或默认值填充老师名"""
        week=self.current_week()
        if week in self.existing:
            self.teacher_combo.setText(self.existing[week])
            return
        index=self.weeks.index(week)
        subject=self.subjects[index] if index<len(self.subjects) else None
        origin={teacher.name for teacher in self.clas.get_teachers(subject)} if subject else set()
        for name in lesson_info.teacher_names:
            if name not in origin:
                self.teacher_combo.setText(name)
                return
        if lesson_info.teacher_names:
            self.teacher_combo.setText(lesson_info.teacher_names[0])
        else:
            self.teacher_combo.setText("")

    def cancel_substitute(self):
        """取消该位置的代课记录"""
        self.remove=True
        self.accept()

    def validate(self) -> bool:
        teacher_name=self.teacher_combo.text().strip()
        if not teacher_name:
            Toast.error("请选择或输入代课老师","",duration=-1,parent=self)
            return False
        self.week=self.current_week()
        self.teacher_name=teacher_name
        return True
