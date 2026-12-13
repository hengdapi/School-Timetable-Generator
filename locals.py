from __future__ import annotations

import copy
import os.path
import re
import sys
from functools import total_ordering
from typing import Literal,Any

import pandas as pd
from PySide6.QtCore import QTimer,Qt

from style import *
from wr_settings import *

with open("app_version.txt","r",encoding="utf-8") as f:
    app_version=f.read()
logging.basicConfig(format="[%(levelname)s] %(asctime)s %(filename)s %(funcName)s %(lineno)d行:\t%(message)s",
                    level=logging.INFO,
                    # level=logging.DEBUG,
                    filename=None,
                    encoding="utf-8")

if os.path.exists("log.txt"):
    log_file_size=os.path.getsize("log.txt")
else:
    log_file_size=0
file_handler = logging.FileHandler("log.txt", mode="a" if log_file_size<=10*1024*1024 else "w", encoding="utf-8")
file_handler.setLevel(logging.INFO)
file_handler.setFormatter(logging.Formatter("[%(levelname)s] %(asctime)s %(filename)s %(funcName)s %(lineno)d行:\t%(message)s"))
logging.getLogger().addHandler(file_handler)

logging.info("\n\n"+"="*60)
logging.info(f"程序开始启动")
appdata=os.path.join(os.environ["APPDATA"],"School-Timetable-Generator")
gitcode_url="https://gitcode.com/hengdapi/School-Timetable-Generator"
github_url="https://github.com/hengdapi/School-Timetable-Generator"

if os.path.exists("update.exe"):
    os.remove("update.exe")
    logging.info("删除旧版本更新程序")

def lesson2str(lesson):
    """
    根据课程节次生成时间描述

    :param lesson: 课程节次
    :return: 时间描述（如"上午第1节"）
    """
    # 判断课程是在上午还是下午
    if lesson<=cfg.morning_class_num.value:
        time="上午"
    else:
        time="下午"
        # 调整课程节次为下午的相对节次
        lesson-= cfg.morning_class_num.value

    return f"{time}第{lesson}节"

def str2subject(subject_name:str)->Subject:
    """
    去除前缀，查找 Subject 对象
    """
    clean_name=subject_name
    for prefix in ["【连】","【单】","【双】"]:
        if clean_name.startswith(prefix):
            clean_name=clean_name[len(prefix):]
            break
    return lesson_info.subjects[clean_name]

def show_error(page,error:Exception):
    Toast.error("发生错误",str(error)+"\n错误信息已存入日志，可通过首页按钮反馈",duration=-1,parent=page)

def restart_app(delay_ms=100):
    """重启程序"""
    logging.info(f'重启程序，sys.executable:{sys.executable}，sys.argv:{sys.argv}')

    def _restart():
        app=QApplication.instance()
        if app:
            app.quit()
            app.processEvents()
        os.execl(sys.executable,sys.executable,*sys.argv)

    QTimer.singleShot(delay_ms,_restart)

def is_special(subject:str):
    """
    判断给定的课程名称是否为特殊课程

    :param subject: 课程名称
    :return: 如果课程是特殊课程，则返回True；否则返回False
    """
    return subject.endswith("(0.5)") or subject.endswith("（0.5）")

# 定义工作日列表
days = ["","星期一", "星期二", "星期三", "星期四", "星期五"]

def display_df_in_table(table_widget: TableWidget|QTableWidget, df: pd.DataFrame):
    table_widget.clear()
    df.columns=df.columns.astype(str)
    # 设置行数和列数
    table_widget.setRowCount(df.shape[0])
    table_widget.setColumnCount(df.shape[1])

    # 设置表头
    table_widget.setHorizontalHeaderLabels(df.columns)
    table_widget.setVerticalHeaderLabels([str(idx) for idx in df.index])

    # 填充数据
    for i in range(df.shape[0]):
        for j in range(df.shape[1]):
            if str(df.iat[i, j]) in ["nan","None"]:
                continue
            item = QTableWidgetItem(str(df.iat[i, j]))
            item.setTextAlignment(Qt.AlignCenter)
            table_widget.setItem(i, j, item)

def table_style(content=None)->pd.DataFrame:
    table_style={}
    for day in days[1:]:
        table_style[day]={}
        for lesson in range(1,cfg.morning_class_num.value+1):
            table_style[day][f"上午第{lesson}节"]=content
        for lesson in range(1,cfg.afternoon_class_num.value+1):
            table_style[day][f"下午第{lesson}节"]=content
    return pd.DataFrame(table_style)

def class_total_dataframe()->pd.DataFrame:
    data={}
    for clas in lesson_info.class_lst:
        data[clas.name]={}
        timetable=clas.timetable_dataframe.to_dict()
        for day,lessons in timetable.items():
            for time,lesson in lessons.items():
                data[clas.name][day+time]=lesson
    return pd.DataFrame(data).transpose()

def teacher_total_dataframe()->pd.DataFrame:
    data={}
    for teacher in lesson_info.teacher_lst:
        data[teacher.name]={}
        timetable=teacher.timetable_dataframe.to_dict()
        for day,lessons in timetable.items():
            for time,lesson in lessons.items():
                data[teacher.name][day+time]=lesson
    dataframe=pd.DataFrame(data).transpose()
    dataframe=dataframe[[str(Time(day,lesson)) for day in range(1,6) for lesson in range(1,cfg.day_class_num+1)]]
    return dataframe

# 联合授课：一个老师单元格里填多个老师时，用这些字符分隔
teacher_name_separators=re.compile(r"[、,，;；/／\\|｜+＋\s]+")

def split_teacher_names(value)->list[str]:
    """把"任课老师"单元格拆成老师姓名列表，支持多位老师联合授课

    多个老师可以用顿号、逗号、分号、斜杠、竖线、加号或空格分隔，
    例如"张三、李四"、"张三/李四"、"张三 李四"都会被拆成两位老师。

    :param value: 单元格内容（可能是 None、NaN、字符串，也可能是列表）
    :return: 去重后的老师姓名列表
    """
    if value is None:
        return []
    if isinstance(value,(list,tuple,set)):
        names=[]
        for item in value:
            names.extend(split_teacher_names(item))
        return names
    try:
        if pd.isna(value):
            return []
    except (TypeError,ValueError):
        pass
    names=[]
    for name in teacher_name_separators.split(str(value)):
        name=name.strip()
        if name and name not in names:
            names.append(name)
    return names

@total_ordering
class Time:
    def __init__(self,day:int=0,lesson:int=0,week:Literal["sin","dou","all"]="all",string:str|None=None):
        if string:
            if "【单】" in string:
                self.week="sin"
                string=string.replace("【单】","")
            elif "【双】" in string:
                self.week="dou"
                string=string.replace("【双】","")
            else:
                self.week="all"
            self.day=days.index(string[:3])
            self.lesson=int(string[6:-1])
            if "下午" in string:
                self.lesson+=cfg.morning_class_num.value
        else:
            self.day=day
            self.lesson=lesson
            self.week=week
        self.sin=(self.week=="sin")
        self.dou=(self.week=="dou")
        self.all=(self.week=="all")
        self.half=not self.all
    def __eq__(self, other):
        if not isinstance(other,Time):
            return False
        return self.day==other.day and self.lesson==other.lesson and self.week==other.week
    def __lt__(self, other):
        if not isinstance(other,Time):
            return False
        if self.day!=other.day:
            return self.day<other.day
        return self.lesson<other.lesson
    def __hash__(self):
        return hash((self.day,self.lesson,self.week))
    def __str__(self):
        return {"sin":"【单】","dou":"【双】","all":""}[self.week]+days[self.day]+lesson2str(self.lesson)

    def to_str(self,day:bool,lesson:bool,week:bool=False):
        string=""
        if week:
            string+={"sin":"【单】","dou":"【双】","all":""}[self.week]
        if day:
            string+=days[self.day]
        if lesson:
            string+=lesson2str(self.lesson)
        return string

    @property
    def sin_week(self):
        return Time(self.day,self.lesson,"sin")
    @property
    def dou_week(self):
        return Time(self.day,self.lesson,"dou")
    @property
    def all_week(self):
        return Time(self.day,self.lesson,"all")

    @property
    def next(self):
        next_time=self.all_week
        if self.lesson==cfg.day_class_num:
            if self.day==5:
                next_time.day=next_time.lesson=1
            else:
                next_time.day+=1
                next_time.lesson=1
        else:
            next_time.lesson+=1
        return next_time

    @property
    def prev(self):
        prev_time=self.all_week
        if self.lesson==1:
            if self.day==1:
                prev_time.day=5
                prev_time.lesson=cfg.day_class_num
            else:
                prev_time.day-=1
                prev_time.lesson=cfg.day_class_num
        else:
            prev_time.lesson-=1
        return prev_time

class Teacher:
    """
    教师类，用于管理教师的课程时间
    """
    def __init__(self, name:str):
        """
        初始化教师对象

        :param name: 教师姓名
        """
        self.name = name
        self.subjects:set[Subject]=set()
        self.timetable:dict[Time,list[tuple[Class,Subject]]]={Time(day,lesson,week):[] for day in range(1,6) for lesson in range(1,cfg.day_class_num+1) for week in ["sin","dou","all"]}  # 记录教师已占用的课程时间

    def __str__(self):
        return self.name

    def __eq__(self, other):
        if not isinstance(other, Teacher):
            return False
        return self.name==other.name

    def __hash__(self):
        return hash(self.name)

    def add_lesson(self,time:Time,clas:Class,subject:Subject):
        """
        添加教师的课程时间
        """
        self.timetable[time].append((clas,subject))
        self.timetable[time].sort(key=lambda x:lesson_info.class_lst.index(x[0]))

    def get_lessons(self,time:Time):
        return self.timetable[time]

    def is_busy(self,time:Time):
        """
        检查教师在特定时间是否有课
        :return: 是否有课
        """
        if time.all:
            return self.timetable[time.dou_week] or self.timetable[time.sin_week] or self.timetable[time.all_week]
        elif time.sin:
            return self.timetable[time.sin_week] or self.timetable[time.all_week]
        else:
            return self.timetable[time.dou_week] or self.timetable[time.all_week]

    def day_load(self,day:int)->int:
        """
        统计教师在指定星期几已排的课时数
        :param day: 星期几（1~5）
        :return: 该天的课时数（单双周课程各计 1 节）
        """
        cnt=0
        for lesson in range(1,cfg.day_class_num+1):
            time=Time(day,lesson)
            cnt+=len(self.timetable[time.sin_week])
            cnt+=len(self.timetable[time.dou_week])
            cnt+=len(self.timetable[time.all_week])
        return cnt

    def day_periods(self,day:int)->int:
        """
        统计教师在指定星期几实际占用的课节数

        同一节次上的单双周课程、并课只算 1 节；用于限制老师每天的上课节数
        :param day: 星期几（1~5）
        :return: 该天占用的课节数
        """
        return sum(1 for lesson in range(1,cfg.day_class_num+1) if self.is_busy(Time(day,lesson)))

    def longest_continue(self,day:int,extra_lessons:set[int]|None=None,week:Literal["sin","dou","all"]="all",count_noon:bool|None=None)->tuple[int,int]:
        """
        统计教师在指定星期几的最长连续上课节数

        :param extra_lessons: 尚未写入课表、但要按已占用计算的节次（生成时预判）
        :param week: 单双周场景；all 时单周、双周分别统计并取最大值
        :param count_noon: 是否把上午最后一节和下午第一节视为连续；None 时读取功能设置
        :return: (最长连续节数, 连续段起始节次)，当天无课则返回 (0, 0)
        """
        if count_noon is None:
            count_noon=cfg.count_noon_teacher_continue.value
        extra_lessons=extra_lessons or set()
        best=(0,0)
        for scenario in (("sin","dou") if week=="all" else (week,)):
            run=0
            start=0
            for lesson in range(1,cfg.day_class_num+1):
                busy=self.is_busy(Time(day,lesson,scenario)) or lesson in extra_lessons
                if not busy:
                    run=0
                    continue
                if run==0 or (not count_noon and lesson==cfg.morning_class_num.value+1):
                    run=1
                    start=lesson
                else:
                    run+=1
                if run>best[0]:
                    best=(run,start)
        return best

    def max_continue_periods(self,day:int,extra_lessons:set[int]|None=None,week:Literal["sin","dou","all"]="all",count_noon:bool|None=None)->int:
        """教师在指定星期几的最长连续上课节数"""
        return self.longest_continue(day,extra_lessons,week,count_noon)[0]

    def check(self,time:Time,subject:Subject,failed_reasons:set|None=None,conflict_lessons:set|None=None)->bool:
        if not self.is_busy(time):
            return True
        if failed_reasons is None:
            return False
        for conflict_time in (time.sin_week,time.dou_week,time.all_week) if time.all else (time,time.all_week):
            if not self.get_lessons(conflict_time):
                continue
            for conflict_class,conflict_subject in self.get_lessons(conflict_time):
                failed_reasons.add(f"课程冲突：{subject} 的任课老师 {self} 在 {conflict_time} 有 {conflict_class} 的 {conflict_subject} 课")
                conflict_lessons.add((conflict_class,conflict_time))
        return False

    def remove_lesson(self,time:Time,clas:Class|None=None,subject:Subject|None=None):
        """
        移除教师在特定时间上的课程；clas / subject 为 None 时表示不限
        """
        # 不能用 for 循环里边遍历边 remove，否则相邻的匹配项会被跳过
        self.timetable[time][:]=[
            lesson for lesson in self.timetable[time]
            if not ((clas is None or lesson[0]==clas) and (subject is None or lesson[1]==subject))
        ]

    def clear_lessons(self,clas:Class|None=None):
        """清除教师课表中的全部课程（或只清除某个班级的），用于整体重置时清理残留"""
        for lessons in self.timetable.values():
            if clas is None:
                lessons.clear()
            else:
                lessons[:]=[lesson for lesson in lessons if lesson[0]!=clas]

    @property
    def timetable_dataframe(self)->pd.DataFrame:
        return teacher_timetable_dataframe(self.timetable,self)

def teacher_fill_text(teacher:Teacher,time:Time)->str:
    """规则要求在该教师该时间显示的文字（如“教研”），没有则返回空串"""
    from core.rules import AvoidTimeRule,TeacherAvoidTimeRule  # 延迟导入，避免与 rules.py 循环导入
    for rule in lesson_info.rules:
        text=getattr(rule,"fill_text","")
        if not text:
            continue
        if isinstance(rule,TeacherAvoidTimeRule):
            if teacher not in rule.teachers:
                continue
        elif isinstance(rule,AvoidTimeRule):
            affected=set()
            for clas in rule.scope:
                for subject in rule.subjects:
                    affected.update(clas.get_teachers(subject))
            affected.discard(None)
            if teacher not in affected:
                continue
        else:
            continue
        for rule_time in rule.times:
            if rule_time.day==time.day and rule_time.lesson==time.lesson:
                return text
    return ""

def subject_fill_text(subject:"Subject",time:Time,class_scope:list|None=None)->str:
    """规则要求在该学科该时间显示的文字（如“教研”），没有则返回空串"""
    from core.rules import AvoidTimeRule  # 延迟导入，避免与 rules.py 循环导入
    for rule in lesson_info.rules:
        text=getattr(rule,"fill_text","")
        if not text or not isinstance(rule,AvoidTimeRule):
            continue
        if not any(rule_time.day==time.day and rule_time.lesson==time.lesson for rule_time in rule.times):
            continue
        # 只统计当前学科课表里勾选的班级，未指定班级时按规则作用范围判断
        classes=rule.scope if class_scope is None else [clas for clas in rule.scope if clas in class_scope]
        for clas in classes:
            if subject in clas.expand_subjects(rule.subjects):
                return text
    return ""

def teacher_timetable_dataframe(timetable:dict[Time,list[tuple[Class,Subject]]],teacher:Teacher|None=None)->pd.DataFrame:
    """把"时间 -> 课程列表"的教师课表渲染成数据帧；传入 teacher 时会叠加规则填充文字"""
    data=copy.deepcopy(table_style())
    for time,lessons in timetable.items():
        for lesson in lessons:
            if data.loc[time.to_str(False,True),time.to_str(True,False)]:
                lines=data.loc[time.to_str(False,True),time.to_str(True,False)].split("\n")
                lines[0]+=f"/{time.to_str(False,False,True)}{lesson[0]}"
                lines[1]+=f"/{time.to_str(False,False,True)}{lesson[1]}"
                data.loc[time.to_str(False,True),time.to_str(True,False)]="\n".join(lines)
            else:
                data.loc[time.to_str(False,True),time.to_str(True,False)]=f"{time.to_str(False,False,True)}{lesson[0]}\n{time.to_str(False,False,True)}{lesson[1]}"
    if teacher is not None:
        for day in range(1,6):
            for lesson in range(1,cfg.day_class_num+1):
                time=Time(day,lesson)
                text=teacher_fill_text(teacher,time)
                if not text:
                    continue
                cell=data.loc[time.to_str(False,True),time.to_str(True,False)]
                if pd.isna(cell) or not str(cell).strip():
                    data.loc[time.to_str(False,True),time.to_str(True,False)]=text
                else:
                    data.loc[time.to_str(False,True),time.to_str(True,False)]=f"{cell}\n{text}"
    return data

class Subject:
    def __init__(self, name:str):
        """
        初始化课程对象

        :param name: 课程名称
        """
        self.name = name
        self.time_list:dict[Time,int]={Time(day,lesson):0 for day in range(1,6) for lesson in range(1,cfg.day_class_num+1)}
        self.timetable:dict[Time,list[Class]]={Time(day,lesson):[] for day in range(1,6) for lesson in range(1,cfg.day_class_num+1)}

    def __str__(self):
        return self.name

    def __eq__(self, other):
        if not isinstance(other,Subject):
            return False
        return self.name == other.name

    def __hash__(self):
        return hash(self.name)

    def get_time_num(self,time:Time):
        return self.time_list[time]

    def add_lesson(self,clas:Class,time:Time):
        self.time_list[time]+=1
        self.timetable[time].append(clas)

    def remove_lesson(self,clas:Class,time:Time):
        # 容忍异常状态下学科侧记录已经缺失的情况，避免重置/加载方案时中断
        self.time_list[time]=max(0,self.time_list[time]-1)
        if clas in self.timetable[time]:
            self.timetable[time].remove(clas)

    def timetable_dataframe(self,class_scope:list[Class]) -> pd.DataFrame:
        data=copy.deepcopy(table_style())
        for time,classes in self.timetable.items():
            for clas in classes:
                if clas not in class_scope:
                    continue
                if data.loc[time.to_str(False,True),time.to_str(True,False)]:
                    lines=data.loc[time.to_str(False,True),time.to_str(True,False)].split("\n")
                    lines[0]+=f"/{time.to_str(False,False,True)}{clas}"
                    lines[1]+=f"/{time.to_str(False,False,True)}{clas.get_teacher_names(self)}"
                    data.loc[time.to_str(False,True),time.to_str(True,False)]="\n".join(lines)
                else:
                    data.loc[time.to_str(False,True),time.to_str(True,False)]=f"{time.to_str(False,False,True)}{clas}\n{time.to_str(False,False,True)}{clas.get_teacher_names(self)}"
        # 与教师课表一致：叠加规则填充文字（如“教研”），已有内容时另起一行
        for day in range(1,6):
            for lesson in range(1,cfg.day_class_num+1):
                time=Time(day,lesson)
                text=subject_fill_text(self,time,class_scope)
                if not text:
                    continue
                cell=data.loc[time.to_str(False,True),time.to_str(True,False)]
                if pd.isna(cell) or not str(cell).strip():
                    data.loc[time.to_str(False,True),time.to_str(True,False)]=text
                else:
                    data.loc[time.to_str(False,True),time.to_str(True,False)]=f"{cell}\n{text}"
        return data

class Class:
    def __init__(self,name,teachers:dict[str,list[Teacher]]):
        """
        初始化班级对象

        :param name: 班级名称
        :param teachers: 班级任课教师列表({学科: [老师, ...]})
                         一个学科对应多位老师即"联合授课"，这些老师要同时到堂
        """
        self.name=name
        self.grade=None
        self.teachers=teachers
        self.timetable:dict[Time,list[Subject]]={Time(day,lesson):[] for day in range(1,6) for lesson in range(1,cfg.day_class_num+1)}
        self.left_subjects:list[Subject]=[]

        self.priority_subjects: dict[Time,list[Subject]]={}
        self.half_subjects: set[Subject]=set()
        self.continue_num: dict[Subject,int]={}
        self.continue_alias: dict[Subject,Subject]={}
        self.set_lessons: dict[Time,Subject]={}
        self.order_subjects_scope: dict[Subject,list[Class]]={}
        self.everyday_subjects: set[Subject]=set()

    def __str__(self):
        return self.name

    def __hash__(self):
        return hash(self.name)

    def __json__(self):
        timetable={}
        for time,subjects in self.timetable.items():
            timetable[str(time)]=[subject.name for subject in subjects]
        return timetable

    def reset(self):
        for day in range(1,6):
            for lesson in range(1,cfg.day_class_num+1):
                time=Time(day,lesson)
                # 异常状态下一个格可能残留超过两门课，循环清到空，避免漏掉教师的旧条目
                for _ in range(len(self.timetable.get(time,[]))+1):
                    if not self.get_lessons(time):
                        break
                    self.remove_lesson(time)

    def get_teachers(self,subject:Subject)->list[Teacher]:
        """获取该学科的全部任课老师（联合授课时可能有多位）"""
        return self.teachers.get(subject.name,[])

    def get_teacher(self,subject:Subject)->Teacher|None:
        """获取该学科的第一位任课老师；需要全部老师时请用 get_teachers"""
        teachers=self.get_teachers(subject)
        return teachers[0] if teachers else None

    def get_teacher_names(self,subject:Subject,separator:str=" ")->str:
        """获取该学科全部任课老师的姓名（联合授课时用空格连接）

        导入时仍支持顿号、逗号、斜杠、加号等多种分隔符，只是界面/导出统一用空格。
        """
        return separator.join([teacher.name for teacher in self.get_teachers(subject)])

    def is_joint_teaching(self,subject:Subject)->bool:
        """该学科是否由多位老师联合授课"""
        return len(self.get_teachers(subject))>1

    def get_subject_left_num(self,subject:Subject)->int:
        return self.left_subjects.count(subject)

    def add_lesson(self,time:Time,subject:Subject):
        if time.all:
            existing=self.get_lessons(time)
            # 格子里已有一门课，说明是单双周配对；即使学科未标记“单双周”，新增的也应是双周
            if subject in self.half_subjects or len(existing)==1:
                time=time.sin_week if not existing else time.dou_week
        logging.debug(f"在 {self.name} 的 {time} 安排 {subject}")
        # 联合授课：这一节课要同时占用所有任课老师的时间
        for teacher in self.get_teachers(subject):
            teacher.add_lesson(time,self,subject)
        time=time.all_week
        if time in self.timetable:
            self.timetable[time].append(subject)
        else:
            self.timetable[time]=[subject]
        subject.add_lesson(self,time)
        if subject in self.left_subjects:
            self.left_subjects.remove(subject)
        else:
            logging.warning(f"{self} 暂存区没有 {subject}，添加课程时跳过移除")

    def remove_lesson(self,time:Time):
        subjects=self.get_lessons(time)
        if subjects:
            if time.all and len(subjects)==2:
                self.remove_lesson(time.dou_week)
                self.remove_lesson(time.sin_week)
                return
            if len(subjects)==1 and subjects[0] in self.half_subjects:
                time=time.sin_week
            if time.sin or time.all:
                subject=subjects[0]
            elif len(subjects)==2:
                subject=subjects[1]
            else:
                return
            logging.debug(f"删除 {self} {time} 的 {subject}")
            # 按 (班级, 学科) 清除该位置的所有周次槽位，避免残留旧条目在下次加载时叠加
            for teacher in self.get_teachers(subject):
                for week_time in (time.all_week,time.sin_week,time.dou_week):
                    teacher.remove_lesson(week_time,self,subject)
            time=time.all_week
            self.timetable[time].remove(subject)
            subject.remove_lesson(self,time)
            self.left_subjects.append(subject)

    def get_lessons(self,time:Time)->list[Subject]|None:
        return copy.copy(self.timetable.get(time.all_week))

    def exchange_lessons(self,time1:Time,time2:Time):
        subjects1=self.get_lessons(time1)
        subjects2=self.get_lessons(time2)
        if not subjects1 or not subjects2:
            return
        if len(subjects1)==1 and subjects1[0] in self.half_subjects and len(subjects2)==1 and subjects2[0] in self.half_subjects:
            self.remove_lesson(time1.sin_week)
            self.add_lesson(time2.dou_week,subjects1[0])
        else:
            # 先从两个位置移除
            self.remove_lesson(time1)
            self.remove_lesson(time2)
            # 把源课程放入目标位置
            if len(subjects1)==1:
                self.add_lesson(time2,subjects1[0])
            else:
                self.add_lesson(time2.sin_week,subjects1[0])
                self.add_lesson(time2.dou_week,subjects1[1])
            # 把目标课程放入源位置（真正的交换）
            if len(subjects2)==1:
                self.add_lesson(time1,subjects2[0])
            else:
                self.add_lesson(time1.sin_week,subjects2[0])
                self.add_lesson(time1.dou_week,subjects2[1])

    def alias_group(self,subject:Subject)->list[Subject]:
        """本班内与 subject 等价的学科组：A 视为 B 时，B 的组包含 A（单向）"""
        group=[subject]
        for alias,target in self.continue_alias.items():
            if target==subject and alias!=subject and alias not in group:
                group.append(alias)
        return group

    def expand_subjects(self,subjects)->list[Subject]:
        """按原顺序把一组学科展开为等价学科组并去重"""
        expanded=[]
        for subject in subjects:
            for alias in self.alias_group(subject):
                if alias not in expanded:
                    expanded.append(alias)
        return expanded

    def count_subject_group(self,subject:Subject,start:Time=Time(1,1),end:Time=Time(5,cfg.day_class_num))->int:
        """统计 subject 及其等价学科在指定时间段内的课时总数"""
        return sum(self.count_subject(alias,start,end) for alias in self.alias_group(subject))

    def get_continue_times(self,subject:Subject) -> int:
        """
        获取本班某学科的连堂次数

        “把 A 当作 B 统计连堂”规则会让本节与上一节的 A 学科都算作 B 学科
        """
        match=set(self.alias_group(subject))
        times=0
        for time,subjects in self.timetable.items():
            if len(subjects)!=1 or subjects[0] not in match:
                continue
            if time.lesson!=1 and (cfg.allow_noon_continuous.value or time.lesson!=cfg.morning_class_num.value+1):
                prev=self.get_lessons(time.prev)
                if prev and len(prev)==1 and prev[0] in match:
                    times+=1
        return times

    def count_subject(self,subject:Subject,start:Time=Time(1,1),end:Time=Time(5,cfg.day_class_num)):
        cnt=0
        time=start
        while time<=end:
            subjects=self.get_lessons(time)
            if subjects:
                cnt+=subjects.count(subject)
            time=time.next
            if time==Time(1,1):
                break
        return cnt

    def last_lesson_distance(self,curr_time:Time)->dict[Subject,int]:
        """
        统计各学科最近一次排课距离当前时间有多少个课时
        :param curr_time: 当前时间
        :return: {学科: 距离}，距离为 0 表示上一节就是该学科，本周未排过的学科不在字典中
        """
        distances:dict[Subject,int]={}
        back_time=curr_time.prev
        distance=0
        while back_time>Time(1,1):
            lessons=self.get_lessons(back_time)
            if lessons:
                for lesson in lessons:
                    if lesson not in distances:
                        distances[lesson]=distance
            back_time=back_time.prev
            distance+=1
        return distances

    @property
    def empty(self)->bool:
        for time,subjects in self.timetable.items():
            if subjects:
                return False
        return True

    @property
    def timetable_dataframe(self)->pd.DataFrame:
        data=copy.deepcopy(table_style())
        for time,subjects in self.timetable.items():
            if len(subjects)==1:
                subject=subjects[0]
                data.loc[time.to_str(False,True),time.to_str(True,False)]=str(subject)
                if cfg.show_teachers.value:
                    data.loc[time.to_str(False,True),time.to_str(True,False)]+=f"\n{self.get_teacher_names(subject)}"
            elif len(subjects)==2:
                data.loc[time.to_str(False,True),time.to_str(True,False)]=f"【单】{subjects[0]}/"
                data.loc[time.to_str(False,True),time.to_str(True,False)]+=f"【双】{subjects[1]}"
                if cfg.show_teachers.value:
                    data.loc[time.to_str(False,True),time.to_str(True,False)]+=f"\n【单】{self.get_teacher_names(subjects[0])}/"
                    data.loc[time.to_str(False,True),time.to_str(True,False)]+=f"【双】{self.get_teacher_names(subjects[1])}"
        return data

class Grade:
    def __init__(self,name,classes:list[Class]):
        self.name=name
        self.classes=classes

    def __hash__(self) -> int:
        return hash(self.name)

    def __eq__(self, value: object, /) -> bool:
        if not isinstance(value,Grade):
            return False
        return self.name == value.name

class LessonInfoEncoder(json.JSONEncoder):
    def default(self, o: Any) -> Any:
        if hasattr(o, "__json__"):
            return o.__json__()
        return super().default(o)

# 解析课程信息
class LessonInfo:
    def __init__(self):
        self.teachers: dict[str,Teacher]={}
        # 老师名单里可能残留"张三、李四"这种合并写法（旧版本的配置），这里统一拆开
        self.teacher_names:list[str]=[]
        for raw_teacher_name in (cfg.teachers_info.value or []):
            for teacher_name in split_teacher_names(raw_teacher_name):
                if teacher_name not in self.teacher_names:
                    self.teacher_names.append(teacher_name)
        self.subjects: dict[str,Subject]={}
        self.subject_names:list[str]=cfg.subjects_info.value
        self.classes: dict[str,Class]={}
        self.class_names:list[str]=[]
        self.class_lst:list[Class]=[]
        self.grades:dict[str,Grade]={}
        self.merged_lessons:dict[Subject,list[list[Class]]]={}
        self.saved=True
        logging.info("正在解析课程信息...")
        lessons=cfg.lessons_info.value
        
        logging.debug(f"课程信息：{len(lessons)}个班级，{len(self.subject_names)}个科目，{len(self.teacher_names)}个老师")
        
        for subject in self.subject_names:
            self.subjects[subject]=Subject(subject)
        logging.debug(f"已创建 {len(self.subjects)} 个科目对象")

        for teacher in self.teacher_names:
            self.teachers[teacher]=Teacher(teacher)
        logging.debug(f"已创建 {len(self.teachers)} 个教师对象")
        
        for idx, clas in enumerate(lessons):
            class_name=clas["班级"]
            self.classes[class_name]=Class(class_name,{})
            total_lessons=0
            for subject in self.subject_names:
                # 一个单元格里写了多个老师就是联合授课：该班每节该学科的课都要这几位老师一起上
                subject_teachers=[]
                for teacher_name in split_teacher_names(clas[subject+" - 任课老师"]):
                    teacher=self.teachers.get(teacher_name)
                    if teacher is None:  # 老师名单里没有（如旧配置里合并写的姓名），临时补一位
                        teacher=Teacher(teacher_name)
                        self.teachers[teacher_name]=teacher
                        self.teacher_names.append(teacher_name)
                    teacher.subjects.add(self.subjects[subject])
                    subject_teachers.append(teacher)
                if subject_teachers:
                    self.classes[class_name].teachers[subject]=subject_teachers
                    lesson_count=int(clas[subject+" - 课时"])
                    for i in range(lesson_count):
                        self.classes[class_name].left_subjects.append(self.subjects[subject])
                    self.classes[class_name].continue_num[self.subjects[subject]]=0
                    total_lessons+=lesson_count
            logging.debug(f"解析班级 {idx+1}/{len(lessons)}：{sum([len(teachers) for teachers in self.classes[class_name].teachers.values()])} 位任课老师，{total_lessons} 节课")

        for grade_name,grade_classes in cfg.grades_info.value.items():
            self.grades[grade_name]=Grade(grade_name,[])
            for class_name in grade_classes:
                self.grades[grade_name].classes.append(self.classes[class_name])
                self.classes[class_name].grade=self.grades[grade_name]

        self.parse_merged_lessons()

        self.class_names=list(self.classes.keys())
        self.class_lst=list(self.classes.values())
        self.teacher_lst=list(self.teachers.values())
        self.subject_lst=list(self.subjects.values())
        self.grade_names=list(self.grades.keys())
        self.grade_lst=list(self.grades.values())
        sys.setrecursionlimit(max(len(self.classes)*5*cfg.day_class_num*2,1000))

        # 把拆分后的老师名单写回配置，保证下次启动时名单与班级任课老师一致
        if list(cfg.teachers_info.value or [])!=self.teacher_names:
            cfg.teachers_info.value=self.teacher_names
        save_settings()
        logging.debug("课程信息解析完成")

    def parse_merged_lessons(self):
        """
        按 cfg.merged_lessons 重建并课信息（可重复调用）

        并课信息里存的是班级对象，必须和 self.classes 里的是同一批对象，
        所以设置页改完并课后要重新解析一次，否则生成算法与调课检查用的还是旧的并课信息。
        这里只重建并课信息，不像 __init__ 那样把班级对象整个换掉
        （换掉会让界面上已缓存的班级对象失效，并课也就对不上了）。
        """
        self.merged_lessons={}
        for merged_lesson in cfg.merged_lessons.value:
            merged_subject=self.subjects.get(merged_lesson[0])
            if merged_subject is None:  # 学科已被删除
                continue
            merged_classes=[self.classes[class_name] for class_name in merged_lesson[1] if class_name in self.classes]
            if len(merged_classes)<2:  # 班级已被删除，凑不满一组并课
                continue
            self.merged_lessons.setdefault(merged_subject,[]).append(merged_classes)

lesson_info=LessonInfo()

logging.info("课程信息解析完毕，生成初始化完成")

def diff_cfg(new_classes:list,new_teachers:list,new_subjects:list)->tuple[set,set,set]:
    old_classes=set(lesson_info.class_names)
    diff_classes=old_classes-set(new_classes)
    diff_teachers=set(lesson_info.teachers)-set(new_teachers)
    diff_subjects=set(lesson_info.subjects)-set(new_subjects)
    return diff_classes,diff_teachers,diff_subjects

def del_cfg_diff(diff_classes:set,diff_teachers:set,diff_subjects:set)->None:
    for grade,classes in cfg.grades_info.value.items():
        cfg.grades_info.value[grade]=list(set(classes)-diff_classes)
        cfg.grades_info.value[grade].sort(key=lambda clas:lesson_info.class_names.index(clas))
    new_rules=[]
    for rule in cfg.rules.value:
        flag=True
        for arg,value in rule.items():
            if arg=="fill_text":
                continue  # 填充文字不是对班级/教师/学科的引用
            if isinstance(value,list):
                value=list(set(value)-diff_classes-diff_teachers-diff_subjects)
                rule[arg]=value
            elif value in diff_classes or value in diff_teachers or value in diff_subjects:
                flag=False
                break
        if not flag:
            continue
        for class_name in copy.copy(rule["scope"]):
            if class_name in diff_classes:
                rule["scope"].remove(class_name)
        new_rules.append(rule)
    cfg.rules.value=new_rules
    # 并课设置里引用了已删除的班级或学科的，一并清掉，避免重启后残留无效配置
    new_merged_lessons=[]
    for merged_lesson in cfg.merged_lessons.value:
        if merged_lesson[0] in diff_subjects:
            continue
        class_names=[class_name for class_name in merged_lesson[1] if class_name not in diff_classes]
        if len(class_names)>=2:
            new_merged_lessons.append((merged_lesson[0],class_names))
    cfg.merged_lessons.value=new_merged_lessons
