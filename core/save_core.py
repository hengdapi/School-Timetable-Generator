import openpyxl.worksheet.worksheet
from PySide6.QtCore import QThread

from locals import *
from openpyxl import Workbook
from openpyxl.styles import Font,Alignment,Border,Side,PatternFill
from core.cses_core import export_cses_all, export_cses_all_v1
import copy,os,time

black_side = Side(border_style="thin", color="000000")
border = Border(left=black_side, right=black_side, top=black_side, bottom=black_side)
# 与基准方案有差异的单元格用不同颜色填充：暂时调课黄、永久调课橙、代课绿
diff_fill = PatternFill(fill_type="solid", start_color="FFFF00", end_color="FFFF00")
permanent_fill = PatternFill(fill_type="solid", start_color="FFC000", end_color="FFC000")
substitute_fill = PatternFill(fill_type="solid", start_color="92D050", end_color="92D050")

center_align=Alignment(wrap_text=True,horizontal="center",vertical="center")
title_font=Font(cfg.text_font.value,cfg.text_size.value+6)
font=Font(cfg.text_font.value,cfg.text_size.value)
info_row_height=cfg.text_size.value*3.75
lesson_row_height=cfg.text_size.value*7.5
activity_row_height=cfg.text_size.value*4

grades=list(cfg.grades_info.value.keys())
activities:dict[str,int]={}
last_activities=[]
morning_activity_num=afternoon_activity_num=0
morning_class_num=cfg.morning_class_num.value
afternoon_class_num=cfg.afternoon_class_num.value
lesson_num=morning_class_num+afternoon_class_num
activity_num=0

def refresh_activity_layout():
    """按当前配置计算活动在导出表格中的分布；关闭“显示活动信息”后不再导出活动"""
    global activity_num,morning_activity_num,afternoon_activity_num
    activities.clear()
    last_activities.clear()
    morning_activity_num=afternoon_activity_num=0
    if not cfg.show_activities.value:
        activity_num=0
        return
    activity_num=len(cfg.activity_info.value)
    activity_names=list(cfg.activity_info.value.keys())
    activity_names.sort(key=lambda activity: cfg.activity_info.value[activity][0])
    for activity in activity_names:
        activity_start_time=cfg.activity_info.value[activity][0]
        f=0
        for lesson,(lesson_start_time,_) in cfg.lessons_time.value.items():
            if activity_start_time<lesson_start_time:
                if int(lesson)<=morning_class_num:
                    morning_activity_num+=1
                else:
                    afternoon_activity_num+=1
                activities[activity]=int(lesson)
                f=1
                break
        if not f:
            last_activities.append(activity)
    last_activities.sort(key=lambda activity: cfg.activity_info.value[activity][0])

def lesson_time_text(lesson:int)->str:
    """某节次的起止时间文字，如 08:00~08:45"""
    start,end=cfg.lessons_time.value[str(lesson)]
    return "%02d:%02d~%02d:%02d"%(start[0],start[1],end[0],end[1])

def activity_time_text(activity:str)->str:
    """某活动的起止时间文字，如 09:30~09:50"""
    start,end=cfg.activity_info.value[activity]
    return "%02d:%02d~%02d:%02d"%(start[0],start[1],end[0],end[1])

teachers:dict[str,set[str]]={}
for grade in grades:
    teachers[grade]=set()
    for class_name in cfg.grades_info.value[grade]:
        clas=lesson_info.classes[class_name]
        teachers[grade]|={teacher.name for class_teachers in clas.teachers.values() for teacher in class_teachers}

def column_letter(index):
    """将数字列索引转换为Excel列字母（1->A, 2->B, ..., 27->AA）"""
    result = ""
    while index > 0:
        index -= 1
        result = chr(ord('A') + index % 26) + result
        index //= 26
    return result

class Baseline:
    """导出时的对比基准：以保存的方案为准，找出当前课表中发生变化的单元格

    plan 是方案文件的课表结构：{班级: {"星期一上午第1节": ["学科", ...]}}
    """

    def __init__(self,plan:dict):
        self.plan:dict[str,dict[str,list[str]]]=plan
        self._teacher_timetables:dict[str,dict]|None=None

    def class_changed(self,class_name:str,time:Time,subjects:list|None)->bool:
        """当前班级在 time 的课程是否与基准方案不同"""
        current=[subject.name for subject in subjects or []]
        return self.plan.get(class_name,{}).get(str(time),[])!=current

    def cell_fill(self,class_name:str,time:Time,subjects:list|None):
        """该单元格需要填充的颜色；返回 None 表示不填充"""
        if self.class_changed(class_name,time,subjects):
            return diff_fill
        return None

    def cell_suffix(self,class_name:str,time:Time)->str:
        """单元格文字需要追加的内容（普通对比模式不追加）"""
        return ""

    @property
    def teacher_timetables(self)->dict[str,dict]:
        """按基准方案还原每位老师的课表（时间 -> [(班级,学科), ...]）"""
        if self._teacher_timetables is None:
            self._teacher_timetables=self._build_teacher_timetables()
        return self._teacher_timetables

    def _build_teacher_timetables(self)->dict[str,dict]:
        timetables={}
        for class_name,timetable in self.plan.items():
            clas=lesson_info.classes.get(class_name)
            if clas is None:
                continue
            for time_str,subject_names in timetable.items():
                if not subject_names:
                    continue
                time=Time(string=time_str)
                if not time.all:  # 方案里直接记录了单/双周
                    slots=[(time,subject_names[0])]
                elif len(subject_names)==1:
                    slots=[(time.all_week,subject_names[0])]
                else:
                    slots=[(time.sin_week,subject_names[0]),(time.dou_week,subject_names[1])]
                for slot,subject_name in slots:
                    subject=lesson_info.subjects.get(subject_name)
                    if subject is None:
                        continue
                    for teacher in clas.get_teachers(subject):
                        timetables.setdefault(teacher.name,{}).setdefault(slot,[]).append((clas,subject))
        # 与 Teacher.add_lesson 保持一致：同一格里多个班级按班级顺序排列
        for timetable in timetables.values():
            for lessons in timetable.values():
                lessons.sort(key=lambda lesson: lesson_info.class_lst.index(lesson[0]))
        return timetables

    def teacher_dataframe(self,teacher_name:str):
        """该老师在基准方案下的课表数据帧（格式与当前课表一致，便于逐格比较）"""
        return teacher_timetable_dataframe(self.teacher_timetables.get(teacher_name,{}))

class TempBaseline(Baseline):
    """临时课表的导出基准：差异按调课类型标橙/黄，代课格标绿并追加“XXX代”"""

    def __init__(self,plan:dict,changes:dict|None=None,substitutions:dict|None=None):
        # 导出在子线程进行，配置数据在主线程还可能被修改，这里先深拷贝
        super().__init__(copy.deepcopy(plan))
        self.changes=dict(changes or {})  # {(班级,时间): "temp" | "permanent"}
        self.substitutions={key:dict(value) for key,value in (substitutions or {}).items()}

    def cell_fill(self,class_name:str,time:Time,subjects:list|None):
        if self.substitutions.get((class_name,str(time))):
            return substitute_fill
        if self.class_changed(class_name,time,subjects):
            return permanent_fill if self.changes.get((class_name,str(time)))=="permanent" else diff_fill
        return None

    def cell_suffix(self,class_name:str,time:Time)->str:
        substitution=self.substitutions.get((class_name,str(time)))
        if not substitution:
            return ""
        lines=[]
        if substitution.get("all"):
            lines.append(f"{substitution['all']}代")
        for week,label in (("sin","【单】"),("dou","【双】")):
            if substitution.get(week):
                lines.append(f"{label}{substitution[week]}代")
        return "\n"+"\n".join(lines) if lines else ""


def save_grades_timetable(filename:str,ext:str,baseline:Baseline|None=None):
    refresh_activity_layout()
    show_times=cfg.show_times.value
    wb=Workbook()
    wb.remove(wb.active)
    for grade in grades:
        ws:openpyxl.worksheet.worksheet.Worksheet=wb.create_sheet(grade+"各班课表")
        ws.column_dimensions["A"].width=cfg.text_size.value-2
        ws.column_dimensions["B"].width=cfg.text_size.value+2
        ws.column_dimensions["C"].width=ws.column_dimensions["D"].width=ws.column_dimensions["E"].width=ws.column_dimensions["F"].width=ws.column_dimensions["G"].width=cfg.text_size.value*1.5
        start_row=1
        for class_name in cfg.grades_info.value[grade]:
            ws.cell(start_row,1).value=cfg.school_name.value
            ws.cell(start_row,1).font=title_font
            ws.cell(start_row,1).border=border
            ws.merge_cells(start_row=start_row,start_column=1,end_row=start_row,end_column=7)
            ws.row_dimensions[start_row].height=ws.row_dimensions[start_row+1].height=ws.row_dimensions[start_row+2].height=info_row_height
            ws.cell(start_row+1,1).value=class_name+"课表"
            ws.cell(start_row+1,1).font=title_font
            ws.cell(start_row+1,1).border=border
            ws.merge_cells(start_row=start_row+1,start_column=1,end_row=start_row+1,end_column=7)
            ws.append(["星期\n节次","","星期一","星期二","星期三","星期四","星期五"])
            for day in range(1,6):
                ws.cell(start_row+2,day+2).border=border
                for row in range(start_row+3,start_row+3+lesson_num+activity_num):
                    ws.row_dimensions[row].height=lesson_row_height

            for lesson in range(1,lesson_num+1):
                ws.cell(start_row+2+lesson,2).border=border
                lesson_label=f"{lesson}节"
                if show_times:
                    lesson_label+=f"\n{lesson_time_text(lesson)}"
                ws.cell(start_row+2+lesson,2).value=lesson_label

            clas=lesson_info.classes[class_name]
            timetable=clas.timetable_dataframe
            for day in range(1,6):
                col=day+2
                for lesson in range(1,lesson_num+1):
                    row=start_row+2+lesson
                    time=Time(day,lesson)
                    subject_name=timetable.loc[time.to_str(False,True),time.to_str(True,False)]
                    cell=ws.cell(row,col)
                    suffix=baseline.cell_suffix(class_name,time) if baseline else ""
                    cell.value=f"{subject_name}{suffix}" if suffix else subject_name
                    cell.border=border
                    if baseline:
                        fill=baseline.cell_fill(class_name,time,clas.get_lessons(time))
                        if fill:
                            cell.fill=fill

            activity_row=0
            for activity in list(activities.keys())+last_activities:
                if activity in activities:
                    lesson=activities[activity]
                else:
                    lesson=lesson_num+1
                curr_row=start_row+2+lesson+activity_row
                ws.insert_rows(curr_row)
                ws.cell(curr_row,2).value=activity+(f" {activity_time_text(activity)}" if show_times else "")
                ws.cell(curr_row,2).border=border
                ws.row_dimensions[curr_row].height=activity_row_height
                ws.merge_cells(start_row=curr_row,start_column=2,end_row=curr_row,end_column=7)
                activity_row+=1

            ws.merge_cells(start_row=start_row+2,start_column=1,end_row=start_row+2,end_column=2)
            ws.cell(start_row+3,1).value="上午"
            ws.cell(start_row+3,1).border=border
            ws.merge_cells(start_row=start_row+3,start_column=1,end_row=start_row+2+morning_class_num+morning_activity_num,end_column=1)
            afternoon_row=start_row+3+morning_class_num+morning_activity_num
            ws.cell(afternoon_row,1).value="下午"
            ws.cell(afternoon_row,1).border=border
            ws.merge_cells(start_row=afternoon_row,start_column=1,end_row=start_row+2+lesson_num+activity_num,end_column=1)

            start_row+=4+lesson_num+activity_num
        for row in ws[ws.dimensions]:
            for cell in row:
                cell.alignment=center_align
                if cell.font!=title_font:
                    cell.font=font

    wb.save(filename+"-各班课表（年级）"+ext)
    logging.info("导出 各班课表（年级） 成功")

def save_total_grades_timetable(filename:str,ext:str,baseline:Baseline|None=None):
    refresh_activity_layout()
    show_times=cfg.show_times.value
    font=Font(cfg.text_font.value,cfg.text_size.value+4)
    total_column=2+(lesson_num+activity_num)*5
    wb=Workbook()
    ws=wb.active
    ws.title=os.path.basename(filename)+"_总表"
    ws["A1"].value=cfg.school_name.value
    ws["A1"].font=title_font
    ws.row_dimensions[1].height=ws.row_dimensions[2].height=info_row_height
    ws.merge_cells(start_row=1,start_column=1,end_row=1,end_column=total_column)

    ws["A2"].value="总课表（班级）"
    ws["A2"].font=title_font
    ws.merge_cells(start_row=2,start_column=1,end_row=2,end_column=total_column)

    ws["A3"].value="班级\n节次\n时间" if show_times else "班级\n节次"
    # 不显示时间时省掉时间行，表头与数据行整体上移一行
    header_last_row=6 if show_times else 5
    first_row=7 if show_times else 6
    ws.merge_cells(start_row=3,start_column=1,end_row=header_last_row,end_column=2)

    for day in range(1,6):
        start_row=first_row
        start_column=(day-1)*(lesson_num+activity_num)+3
        for grade in grades:
            classes=cfg.grades_info.value[grade]
            ws.cell(start_row,1).value=grade
            ws.merge_cells(start_row=start_row,start_column=1,end_row=start_row+len(classes)-1,end_column=1)
            ws.column_dimensions["B"].width=cfg.text_size.value+3
            for i in range(len(classes)):
                class_name=classes[i]
                ws.cell(start_row+i,2).value=class_name
                clas=lesson_info.classes[class_name]
                timetable=clas.timetable_dataframe

                for lesson in range(1,lesson_num+activity_num+1):
                    if lesson<=lesson_num:
                        ws.cell(5,start_column+lesson-1).value=f"{lesson}节"
                        if show_times:
                            ws.cell(6,start_column+lesson-1).value=lesson_time_text(lesson)
                        time=Time(day,lesson)
                        subject_name=timetable.loc[time.to_str(False,True),time.to_str(True,False)]
                        cell=ws.cell(start_row+i,start_column+lesson-1)
                        suffix=baseline.cell_suffix(class_name,time) if baseline else ""
                        cell.value=f"{subject_name}{suffix}" if suffix else subject_name
                        if baseline:
                            fill=baseline.cell_fill(class_name,time,clas.get_lessons(time))
                            if fill:
                                cell.fill=fill
                    ws.column_dimensions[column_letter(start_column+lesson-1)].width=cfg.text_size.value+5
            start_row+=len(classes)

        activity_column=0
        for activity in list(activities.keys())+last_activities:
            if activity in activities:
                lesson=activities[activity]
            else:
                lesson=lesson_num+1
            curr_column=start_column+lesson+activity_column-1
            ws.insert_cols(curr_column)
            if show_times:
                ws.cell(5,curr_column).value=activity_time_text(activity)
                ws.merge_cells(start_row=5,start_column=curr_column,end_row=6,end_column=curr_column)

            ws.cell(first_row,curr_column).value=activity
            ws.merge_cells(start_row=first_row,start_column=curr_column,end_row=first_row-1+len(lesson_info.classes),end_column=curr_column)
            activity_column+=1

        ws.cell(3,start_column).value=days[day]
        ws.merge_cells(start_row=3,start_column=start_column,end_row=3,end_column=start_column+lesson_num+activity_num-1)

        ws.cell(4,start_column).value="上午"
        ws.merge_cells(start_row=4,start_column=start_column,end_row=4,end_column=start_column+morning_activity_num+morning_class_num-1)
        ws.cell(4,start_column+morning_activity_num+morning_class_num).value="下午"
        ws.merge_cells(start_row=4,start_column=start_column+morning_activity_num+morning_class_num,end_row=4,end_column=start_column+lesson_num+activity_num-1)

    for row in ws[ws.dimensions]:
        for cell in row:
            if cell.column>total_column:
                continue
            cell.alignment=center_align
            cell.border=border
            if cell.font!=title_font:
                cell.font=font

    wb.save(filename+"-班级总表（横）"+ext)
    logging.info("导出 班级总表（横） 成功")

def save_teachers_timetable(filename:str,ext:str,baseline:Baseline|None=None):
    refresh_activity_layout()
    show_times=cfg.show_times.value
    wb=Workbook()
    wb.remove(wb.active)
    for grade in grades:
        ws:openpyxl.worksheet.worksheet.Worksheet=wb.create_sheet(grade+"各教师课表")
        ws.column_dimensions["A"].width=cfg.text_size.value-2
        ws.column_dimensions["B"].width=cfg.text_size.value+2
        ws.column_dimensions["C"].width=ws.column_dimensions["D"].width=ws.column_dimensions["E"].width=ws.column_dimensions["F"].width=ws.column_dimensions["G"].width=cfg.text_size.value*1.5
        start_row=1
        for teacher_name in teachers[grade]:
            teacher=lesson_info.teachers[teacher_name]
            ws.cell(start_row,1).value=cfg.school_name.value
            ws.cell(start_row,1).font=title_font
            ws.cell(start_row,1).border=border
            ws.merge_cells(start_row=start_row,start_column=1,end_row=start_row,end_column=7)
            ws.row_dimensions[start_row].height=ws.row_dimensions[start_row+1].height=ws.row_dimensions[start_row+2].height=info_row_height
            ws.cell(start_row+1,1).value=teacher_name+"课表"
            ws.cell(start_row+1,1).font=title_font
            ws.cell(start_row+1,1).border=border
            ws.merge_cells(start_row=start_row+1,start_column=1,end_row=start_row+1,end_column=7)
            ws.append(["星期\n节次","","星期一","星期二","星期三","星期四","星期五"])
            for day in range(1,6):
                ws.cell(start_row+2,day+2).border=border
                for row in range(start_row+3,start_row+3+lesson_num+activity_num):
                    ws.row_dimensions[row].height=lesson_row_height

            for lesson in range(1,lesson_num+1):
                ws.cell(start_row+2+lesson,2).border=border
                lesson_label=f"{lesson}节"
                if show_times:
                    lesson_label+=f"\n{lesson_time_text(lesson)}"
                ws.cell(start_row+2+lesson,2).value=lesson_label

            timetable=teacher.timetable_dataframe
            plan_timetable=baseline.teacher_dataframe(teacher_name) if baseline else None
            for day in range(1,6):
                col=day+2
                for lesson in range(1,lesson_num+1):
                    row=start_row+2+lesson
                    time=Time(day,lesson)
                    subject_name=timetable.loc[time.to_str(False,True),time.to_str(True,False)]
                    cell=ws.cell(row,col)
                    cell.value=subject_name
                    cell.border=border
                    if plan_timetable is not None and subject_name!=plan_timetable.loc[time.to_str(False,True),time.to_str(True,False)]:
                        cell.fill=diff_fill

            activity_row=0
            for activity in list(activities.keys())+last_activities:
                if activity in activities:
                    lesson=activities[activity]
                else:
                    lesson=lesson_num+1
                curr_row=start_row+2+lesson+activity_row
                ws.insert_rows(curr_row)
                ws.cell(curr_row,2).value=activity+(f" {activity_time_text(activity)}" if show_times else "")
                ws.cell(curr_row,2).border=border
                ws.row_dimensions[curr_row].height=activity_row_height
                ws.merge_cells(start_row=curr_row,start_column=2,end_row=curr_row,end_column=7)
                activity_row+=1

            ws.merge_cells(start_row=start_row+2,start_column=1,end_row=start_row+2,end_column=2)
            ws.cell(start_row+3,1).value="上午"
            ws.cell(start_row+3,1).border=border
            ws.merge_cells(start_row=start_row+3,start_column=1,end_row=start_row+2+morning_class_num+morning_activity_num,end_column=1)
            afternoon_row=start_row+3+morning_class_num+morning_activity_num
            ws.cell(afternoon_row,1).value="下午"
            ws.cell(afternoon_row,1).border=border
            ws.merge_cells(start_row=afternoon_row,start_column=1,end_row=start_row+2+lesson_num+activity_num,end_column=1)

            start_row+=4+lesson_num+activity_num
        for row in ws[ws.dimensions]:
            for cell in row:
                cell.alignment=center_align
                if cell.font!=title_font:
                    cell.font=font

    wb.save(filename+"-教师课表（年级）"+ext)
    logging.info("导出 教师课表（年级） 成功")

def save_total_teachers_timetable(filename:str,ext:str,baseline:Baseline|None=None):
    refresh_activity_layout()
    show_times=cfg.show_times.value
    font=Font(cfg.text_font.value,cfg.text_size.value+4)
    total_column=1+(lesson_num+activity_num)*5
    wb=Workbook()
    ws=wb.active
    ws.title=os.path.basename(filename)+"_总表"
    ws["A1"].value=cfg.school_name.value
    ws["A1"].font=title_font
    ws.row_dimensions[1].height=ws.row_dimensions[2].height=info_row_height
    ws.merge_cells(start_row=1,start_column=1,end_row=1,end_column=total_column)

    ws["A2"].value="总课表（教师）"
    ws["A2"].font=title_font
    ws.merge_cells(start_row=2,start_column=1,end_row=2,end_column=total_column)

    ws["A3"].value="教师\n节次\n时间" if show_times else "教师\n节次"
    # 不显示时间时省掉时间行，表头与数据行整体上移一行
    header_last_row=6 if show_times else 5
    first_row=7 if show_times else 6
    ws.merge_cells(start_row=3,start_column=1,end_row=header_last_row,end_column=1)

    for day in range(1,6):
        start_row=first_row
        start_column=(day-1)*(lesson_num+activity_num)+2
        teachers=lesson_info.teacher_lst
        for i in range(len(teachers)):
            teacher=teachers[i]
            ws.cell(start_row+i,1).value=teacher.name
            timetable=teacher.timetable_dataframe
            plan_timetable=baseline.teacher_dataframe(teacher.name) if baseline else None

            for lesson in range(1,lesson_num+activity_num+1):
                if lesson<=lesson_num:
                    ws.cell(5,start_column+lesson-1).value=f"{lesson}节"
                    if show_times:
                        ws.cell(6,start_column+lesson-1).value=lesson_time_text(lesson)
                    time=Time(day,lesson)
                    subject_name=timetable.loc[time.to_str(False,True),time.to_str(True,False)]
                    cell=ws.cell(start_row+i,start_column+lesson-1)
                    cell.value=subject_name
                    if plan_timetable is not None and subject_name!=plan_timetable.loc[time.to_str(False,True),time.to_str(True,False)]:
                        cell.fill=diff_fill
                ws.column_dimensions[column_letter(start_column+lesson-1)].width=cfg.text_size.value+5


        activity_column=0
        for activity in list(activities.keys())+last_activities:
            if activity in activities:
                lesson=activities[activity]
            else:
                lesson=lesson_num+1
            curr_column=start_column+lesson+activity_column-1
            ws.insert_cols(curr_column)
            if show_times:
                ws.cell(5,curr_column).value=activity_time_text(activity)
                ws.merge_cells(start_row=5,start_column=curr_column,end_row=6,end_column=curr_column)

            ws.cell(first_row,curr_column).value=activity
            ws.merge_cells(start_row=first_row,start_column=curr_column,end_row=first_row-1+len(lesson_info.teachers),end_column=curr_column)
            activity_column+=1

        ws.cell(3,start_column).value=days[day]
        ws.merge_cells(start_row=3,start_column=start_column,end_row=3,end_column=start_column+lesson_num+activity_num-1)

        ws.cell(4,start_column).value="上午"
        ws.merge_cells(start_row=4,start_column=start_column,end_row=4,end_column=start_column+morning_activity_num+morning_class_num-1)
        ws.cell(4,start_column+morning_activity_num+morning_class_num).value="下午"
        ws.merge_cells(start_row=4,start_column=start_column+morning_activity_num+morning_class_num,end_row=4,end_column=start_column+lesson_num+activity_num-1)

    for row in ws[ws.dimensions]:
        for cell in row:
            if cell.column>total_column:
                continue
            cell.alignment=center_align
            cell.border=border
            if cell.font!=title_font:
                cell.font=font

    wb.save(filename+"-教师总表（横）"+ext)
    logging.info("导出 教师总表（横） 成功")

class SaveThread(QThread):
    success=Signal()
    error=Signal(str)

    def __init__(self,filename: str,ext: str,file,parent=None,baseline:Baseline|None=None):
        super().__init__(parent)
        self.filename=filename
        self.ext=ext
        self.file=file
        self.baseline=baseline  # 对比基准方案，不为 None 时差异单元格标黄
        logging.debug(f"创建SaveThread实例")

    def run(self):
        try:
            logging.info("开始导出课程表")
            start_time = time.time()
            if self.file=="all" or self.file=="classes":
                logging.debug("导出各班课表（年级）")
                save_grades_timetable(self.filename,self.ext,self.baseline)
            if self.file=="all" or self.file=="total_classes":
                logging.debug("导出班级总表（横）")
                save_total_grades_timetable(self.filename,self.ext,self.baseline)
            if self.file=="all" or self.file=="teachers":
                logging.debug("导出教师课表（年级）")
                save_teachers_timetable(self.filename,self.ext,self.baseline)
            if self.file=="all" or self.file=="total_teachers":
                logging.debug("导出教师总表（横）")
                save_total_teachers_timetable(self.filename,self.ext,self.baseline)
            if self.file=="cses":
                logging.debug("导出CSES v2课表（YAML）")
                export_cses_all(self.filename)
            if self.file=="cses_v1":
                logging.debug("导出CSES v1课表（YAML）")
                export_cses_all_v1(self.filename)
            
            elapsed_time = time.time() - start_time
            logging.info(f"课程表导出完成，耗时{elapsed_time:.2f}秒")
            self.success.emit()
        except Exception as estr:
            e=traceback.format_exc()
            logging.critical(f"导出课程表出错：\n{e}")
            self.error.emit(str(estr))