from __future__ import annotations
from locals import *

class RuleArg:
    def __init__(self,name,arg_type:str):
        """
        :param name: 参数名称
        :param arg_type: 参数类型（single单选，multi多选，int数字，string文字）
        """
        self.name=name
        self.type=arg_type

class Rule:
    type=""
    name=""
    text=""
    desc=""
    args:dict[str,RuleArg]={}
    def __init__(self,scope:list[str]):
        self.scope=[lesson_info.classes[class_name] for class_name in scope]

    def __str__(self):
        ans=self.text.replace("|","").replace("{"," ").replace("}"," ")
        for string in self.__dict__:
            if string=="scope" or self.__dict__[string] is None:
                continue
            if isinstance(self.__dict__[string],list):
                ans=ans.replace(string,", ".join([str(x) for x in self.__dict__[string]]))
            else:
                ans=ans.replace(string,str(self.__dict__[string]))
        return ans

    def to_dict(self)->dict:
        ans:dict[str,list[str]|str]={"type":self.type,"scope":[clas.name for clas in self.scope]}
        for string in self.__dict__:
            if string=="scope" or self.__dict__[string] is None:
                continue
            if self.args[string].type=="multi":
                ans[string]=[str(x) for x in list(self.__dict__[string])]
            elif self.args[string].type=="single":
                ans[string]=str(self.__dict__[string])
            else:
                ans[string]=self.__dict__[string]
        return ans

    def __eq__(self, other):
        if not isinstance(other,Rule):
            return False
        return self.type==other.type and self.__dict__==other.__dict__
    
    def check_conflict(self,other:Rule)->bool:
        """
        检查是否与其他规则冲突
        :param other: 其他规则
        :return: 是否冲突
        """
        return True
    
    def validate(self)->bool:
        """
        检查规则自身是否合法
        :return: 是否合法
        """
        return True

class SetTimeRule(Rule):
    type="set_time"
    name="必须排"
    text="{times}|必须排|{subject}|学科"
    desc="必须在指定时间排指定学科的课程"
    args={"times":RuleArg("times","multi"),"subject":RuleArg("subject","single")}
    def __init__(self,scope:list[str],times:list[str],subject:str):
        super().__init__(scope)
        self.times=[Time(string=time_str) for time_str in times]
        self.subject=lesson_info.subjects.get(subject)

    def check_conflict(self,other:Rule):
        if not set(other.scope)&set(self.scope):
            return True
        if isinstance(other,(SetTimeRule,PriorityTimeRule)) and set(other.times)&set(self.times) or\
                isinstance(other,AvoidTimeRule) and set(other.times)&set(self.times) and self.subject in other.subjects:
            return False
        return True

class TeacherSetTimeRule(Rule):
    type="teacher_set_time"
    name="老师指定时间排课"
    text="{teachers}|老师必须在|{times}|排课"
    desc="指定老师必须在指定时间排课"
    args={"teachers":RuleArg("teachers","multi"),"times":RuleArg("times","multi")}
    def __init__(self,scope:list[str],times: list[str],teachers:list[str]):
        super().__init__(scope)
        self.times=[Time(string=time_str) for time_str in times]
        self.teachers=[lesson_info.teachers.get(teacher_name) for teacher_name in teachers]

    def check_conflict(self,other: Rule):
        if not set(other.scope)&set(self.scope):
            return True
        if isinstance(other,(TeacherAvoidTimeRule,TeacherSetTimeRule)) and set(other.times)&set(self.times) and set(other.teachers)&set(self.teachers):
            return False
        return True

class AvoidTimeRule(Rule):
    type="avoid_time"
    name="不能排"
    text="{times}|不能排|{subjects}|学科，教师课表中显示为|{fill_text}"
    desc="指定时间不能排指定学科的课程，可用于空出学科教研的时间\n填写的文字会显示在相关教师课表的对应位置"
    args={"times":RuleArg("times","multi"),"subjects":RuleArg("subjects","multi"),"fill_text":RuleArg("填充文字","string")}
    def __init__(self,scope:list[str],times: list[str],subjects:list[str],fill_text:str=""):
        super().__init__(scope)
        self.times=[Time(string=time_str) for time_str in times]
        self.subjects=[lesson_info.subjects.get(subject_name) for subject_name in subjects]
        self.fill_text=fill_text or ""

    def check_conflict(self,other: Rule):
        if not set(other.scope)&set(self.scope):
            return True
        if isinstance(other,SetTimeRule) and other.subject in self.subjects and set(other.times)&set(self.times) or\
                isinstance(other,PriorityTimeRule) and set(other.times)&set(self.times) and set(other.subjects)&set(self.subjects):
            return False
        return True

class TeacherAvoidTimeRule(Rule):
    type="teacher_avoid_time"
    name="老师不能排"
    text="{teachers}|老师不能在|{times}|排课，教师课表中显示为|{fill_text}"
    desc="指定老师不能在指定时间排课\n填写的文字会显示在该教师课表的对应位置"
    args={"teachers":RuleArg("teachers","multi"),"times":RuleArg("times","multi"),"fill_text":RuleArg("填充文字","string")}
    def __init__(self,scope:list[str],times: list[str],teachers:list[str],fill_text:str=""):
        super().__init__(scope)
        self.times=[Time(string=time_str) for time_str in times]
        self.teachers=[lesson_info.teachers.get(teacher_name) for teacher_name in teachers]
        self.fill_text=fill_text or ""

    def check_conflict(self,other: Rule):
        if not set(other.scope)&set(self.scope):
            return True
        if isinstance(other,TeacherSetTimeRule) and set(other.teachers)&set(self.teachers) and set(other.times)&set(self.times):
            return False
        return True

class TeacherMaxDayRule(Rule):
    type="teacher_max_day"
    name="老师每天最多排"
    text="{teachers}|老师每天最多排|{number}|节课"
    desc="指定老师每天最多排的课时数，可用于控制教师每天的工作量"
    args={"teachers":RuleArg("teachers","multi"),"number":RuleArg("number","int")}
    def __init__(self,scope:list[str],number:int,teachers:list[str]):
        super().__init__(scope)
        self.number=number
        self.teachers=[lesson_info.teachers.get(teacher_name) for teacher_name in teachers]

    def check_conflict(self,other: Rule):
        if not set(other.scope)&set(self.scope):
            return True
        if isinstance(other,TeacherMaxDayRule) and set(other.teachers)&set(self.teachers):
            return False
        return True

class TeacherMaxContinueRule(Rule):
    type="teacher_max_continue"
    name="老师每天最多连堂"
    text="{teachers}|老师每天最多连堂|{number}|节"
    desc="指定老师每天最多连续上课的节数（不同学科也计入连续），超过该数量的连堂将不允许\n跨上下午是否算连堂由功能设置中的“教师连堂统计跨上下午”决定"
    args={"teachers":RuleArg("teachers","multi"),"number":RuleArg("number","int")}
    def __init__(self,scope:list[str],number:int,teachers:list[str]):
        super().__init__(scope)
        self.number=number
        self.teachers=[lesson_info.teachers.get(teacher_name) for teacher_name in teachers]

    def check_conflict(self,other: Rule):
        if not set(other.scope)&set(self.scope):
            return True
        if isinstance(other,TeacherMaxContinueRule) and set(other.teachers)&set(self.teachers):
            return False
        return True

class PriorityTimeRule(Rule):
    type="priority_time"
    name="优先排"
    text="{times}|优先排|{subjects}|学科"
    desc="指定时间优先排指定学科的课程"
    args={"times":RuleArg("times","multi"),"subjects":RuleArg("subjects","multi")}
    def __init__(self,scope:list[str],times: list[str],subjects:list[str]):
        super().__init__(scope)
        self.times=[Time(string=time_str) for time_str in times]
        self.subjects=[lesson_info.subjects.get(subject_name) for subject_name in subjects]

    def check_conflict(self,other: Rule):
        if not set(other.scope)&set(self.scope):
            return True
        if isinstance(other,SetTimeRule) and set(other.times)&set(self.times) or\
            isinstance(other,AvoidTimeRule) and set(other.times)&set(self.times) and set(other.subjects)&set(self.subjects):
            return False
        return True

class SetNumRule(Rule):
    type="set_num"
    name="同时最多排"
    text="{subjects}|学科同一时间最多排|{number}|节课"
    desc="指定学科同一时间最多排指定数量的课程，该规则可用于防止专业课教室冲突"
    args={"number":RuleArg("number","int"),"subjects":RuleArg("subjects","multi")}
    def __init__(self,scope:list[str],number:int,subjects:list[str]):
        super().__init__(scope)
        self.number=number
        self.subjects=[lesson_info.subjects.get(subject_name) for subject_name in subjects]

    def check_conflict(self,other: Rule):
        if not set(other.scope)&set(self.scope):
            return True
        if isinstance(other,SetNumRule) and set(other.subjects)&set(self.subjects):
            return False
        return True

class AvoidSubjectRule(Rule):
    type="avoid_subject"
    name="学科不能同时排"
    text="{subjectsA}|学科与|{subjectsB}|学科不能排在同一时间"
    desc="指定的两门学科不能排在同一时间，该规则可用于防止专业课教室冲突"
    args={"subjectsA":RuleArg("subjectsA","multi"),"subjectsB":RuleArg("subjectsB","multi")}
    def __init__(self,scope:list[str],subjectsA:list[str],subjectsB:list[str]):
        super().__init__(scope)
        self.subjectsA=[lesson_info.subjects.get(subject_name) for subject_name in subjectsA]
        self.subjectsB=[lesson_info.subjects.get(subject_name) for subject_name in subjectsB]

    def check_conflict(self,other: Rule):
        if not set(other.scope)&set(self.scope):
            return True
        if isinstance(other,AvoidSubjectRule) and set(self.subjectsA)|set(self.subjectsB)==set(other.subjectsA)|set(other.subjectsB):
            return False
        return True

    def validate(self) ->bool:
        return not set(self.subjectsA)&set(self.subjectsB)

class AvoidTeacherRule(Rule):
    type="avoid_teacher"
    name="老师不能同时排"
    text="{teachersA}|老师与|{teachersB}|老师不能在同一时间排课"
    desc="指定的两位教师不能在同一时间排课"
    args={"teachersA":RuleArg("teachersA","multi"),"teachersB":RuleArg("teachersB","multi")}
    def __init__(self,scope:list[str],teachersA:list[str],teachersB:list[str]):
        super().__init__(scope)
        self.teachersA=[lesson_info.teachers.get(teacher_name) for teacher_name in teachersA]
        self.teachersB=[lesson_info.teachers.get(teacher_name) for teacher_name in teachersB]

    def check_conflict(self,other: Rule):
        if not set(other.scope)&set(self.scope):
            return True
        if isinstance(other,AvoidTeacherRule) and set(self.teachersA)|set(self.teachersB)==set(other.teachersA)|set(other.teachersB):
            return False
        return True

    def validate(self) ->bool:
        return not set(self.teachersA)&set(self.teachersB)

class SetContinueRule(Rule):
    type="set_continue"
    name="学科每周连堂"
    text="{subjects}|学科每周连堂|{number}|次"
    desc="指定学科每周连堂次数，如每周需要1节作文课，可设置语文课每周连堂1次"
    args={"number":RuleArg("number","int"),"subjects":RuleArg("subjects","multi")}
    def __init__(self,scope:list[str],number:int,subjects:list[str]):
        super().__init__(scope)
        self.number=number
        self.subjects=[lesson_info.subjects.get(subject_name) for subject_name in subjects]

    def check_conflict(self,other: Rule):
        if not set(other.scope)&set(self.scope):
            return True
        if isinstance(other,SetContinueRule) and set(self.subjects)&set(other.subjects):
            return False
        if isinstance(other,SubjectOrderRule) and set(self.subjects)&set(other.subjects):
            return False
        return True

class ContinueAliasRule(Rule):
    type="continue_alias"
    name="学科等价"
    text="将|{subjectA}|学科当作|{subjectB}|学科处理"
    desc="统计连堂时把学科A视为学科B，所有应用于学科B的规则同样应用于学科A（仅单向）"
    args={"subjectA":RuleArg("subjectA","single"),"subjectB":RuleArg("subjectB","single")}
    def __init__(self,scope:list[str],subjectA:str,subjectB:str):
        super().__init__(scope)
        self.subjectA=lesson_info.subjects.get(subjectA)
        self.subjectB=lesson_info.subjects.get(subjectB)

    def validate(self)->bool:
        return self.subjectA is not None and self.subjectB is not None and self.subjectA!=self.subjectB

    def check_conflict(self,other: Rule):
        if not set(other.scope)&set(self.scope):
            return True
        if isinstance(other,ContinueAliasRule) and self.subjectA==other.subjectA:
            return False
        return True

class HalfNumRule(Rule):
    type="half_num"
    name="单双周"
    text="{subjects}|学科两周排一次课"
    desc="设置学科为单双周课程，用于缓解学科数量过多，可将优先级较低的学科设置为单双周课程"
    args={"subjects":RuleArg("subjects","multi")}
    def __init__(self,scope:list[str],subjects:list[str]):
        super().__init__(scope)
        self.subjects=[lesson_info.subjects.get(subject_name) for subject_name in subjects]

    def check_conflict(self,other: Rule):
        if not set(other.scope)&set(self.scope):
            return True
        if isinstance(other,HalfNumRule) and set(self.subjects)&set(other.subjects):
            return False
        return True

class SubjectOrderRule(Rule):
    type="subject_order"
    name="保持教学进度"
    text="{subjects}|学科要保持范围内各班周内教学进度一致"
    desc="为指定学科排课时，保证范围内所有班级的第n课时都上完，才可以排第(n+1)课时"
    args={"subjects":RuleArg("subjects","multi")}
    def __init__(self,scope:list[str],subjects:list[str]):
        super().__init__(scope)
        self.subjects=[lesson_info.subjects.get(subject_name) for subject_name in subjects]

    def check_conflict(self,other:Rule) ->bool:
        if not set(other.scope)&set(self.scope):
            return True
        if isinstance(other,SubjectOrderRule) and set(self.subjects)&set(other.subjects):
            return False
        if isinstance(other,SetContinueRule) and set(self.subjects)&set(other.subjects):
            return False
        return True

class EverydaySubjectRule(Rule):
    type="everyday_subject"
    name="每天至少排"
    text="{subjects}|学科每天至少排一次课"
    desc="设置指定学科每天排一次课，一般设置主科每天排一次课"
    args={"subjects":RuleArg("subjects","multi")}
    def __init__(self,scope:list[str],subjects:list[str]):
        super().__init__(scope)
        self.subjects=[lesson_info.subjects.get(subject_name) for subject_name in subjects]

rule_types={
    "set_time": SetTimeRule,
    "avoid_time": AvoidTimeRule,
    "priority_time": PriorityTimeRule,
    "everyday_subject": EverydaySubjectRule,
    "set_num": SetNumRule,
    "avoid_subject": AvoidSubjectRule,
    "set_continue": SetContinueRule,
    "half_num": HalfNumRule,
    "subject_order": SubjectOrderRule,
    "avoid_teacher": AvoidTeacherRule,
    "teacher_avoid_time": TeacherAvoidTimeRule,
    "teacher_max_day": TeacherMaxDayRule,
    "teacher_max_continue": TeacherMaxContinueRule,
    "continue_alias": ContinueAliasRule
}

def get_rule(**kwargs)->Rule:
    rule_type=kwargs["type"]
    del kwargs["type"]
    return rule_types[rule_type](**kwargs)

def _valid_time_value(value:str,day_class_num:int)->bool:
    """判断规则中的时间字符串能否正常解析且在课程节次范围内"""
    if not isinstance(value,str):
        return False
    try:
        time=Time(string=value)
    except Exception:
        return False
    return 1<=time.lesson<=day_class_num

def validate_rules(rules,class_names:list[str],subject_names:list[str],teacher_names:list[str],day_class_num:int)->list[str]:
    """校验排课规则能否在给定课程信息下正常加载，返回问题说明列表"""
    if not rules:
        return []
    if not isinstance(rules,list):
        return ["排课规则列表格式不正确"]
    errors=[]
    classes=set(class_names)
    subjects=set(subject_names)
    teachers=set(teacher_names)
    for index,rule_data in enumerate(rules,1):
        if not isinstance(rule_data,dict):
            errors.append(f"第{index}条规则：格式不正确")
            continue
        rule_class=rule_types.get(rule_data.get("type"))
        if rule_class is None:
            errors.append(f"第{index}条规则：未知的规则类型“{rule_data.get('type')}”")
            continue
        title=f"第{index}条规则（{rule_class.name}）"
        scope=rule_data.get("scope")
        if not isinstance(scope,list) or not scope:
            errors.append(f"{title}：未指定适用班级")
        else:
            missing=[name for name in scope if name not in classes]
            if missing:
                errors.append(f"{title}：引用了不存在的班级“{missing[0]}”")
        for arg_name,arg in rule_class.args.items():
            if arg_name not in rule_data:
                if arg.type=="string":
                    continue  # 文字字段可选，兼容未填写该字段的老配置
                errors.append(f"{title}：缺少参数“{arg_name}”")
                continue
            value=rule_data[arg_name]
            if arg.type=="int":
                if not isinstance(value,int) or isinstance(value,bool):
                    errors.append(f"{title}：参数“{arg_name}”应为数字")
                continue
            if arg.type=="string":
                if not isinstance(value,str):
                    errors.append(f"{title}：参数“{arg_name}”应为文字")
                continue
            values=value if arg.type=="multi" else [value]
            if not isinstance(values,list):
                errors.append(f"{title}：参数“{arg_name}”格式不正确")
                continue
            if arg_name=="times":
                bad=[item for item in values if not _valid_time_value(item,day_class_num)]
                if bad:
                    errors.append(f"{title}：时间“{bad[0]}”无效")
            elif arg_name.startswith("subject"):
                bad=[item for item in values if not isinstance(item,str) or item not in subjects]
                if bad:
                    errors.append(f"{title}：学科“{bad[0]}”不存在")
            elif arg_name.startswith("teacher"):
                bad=[item for item in values if not isinstance(item,str) or item not in teachers]
                if bad:
                    errors.append(f"{title}：教师“{bad[0]}”不存在")
        # 与规则自身的 validate() 对应：互斥列表不能重叠，等价学科不能相同
        rule_type=rule_data.get("type")
        if rule_type=="avoid_subject":
            first=rule_data.get("subjectsA") if isinstance(rule_data.get("subjectsA"),list) else []
            second=rule_data.get("subjectsB") if isinstance(rule_data.get("subjectsB"),list) else []
            overlap={name for name in first if isinstance(name,str)}&{name for name in second if isinstance(name,str)}
            if overlap:
                errors.append(f"{title}：两个学科列表都包含“{next(iter(overlap))}”")
        elif rule_type=="avoid_teacher":
            first=rule_data.get("teachersA") if isinstance(rule_data.get("teachersA"),list) else []
            second=rule_data.get("teachersB") if isinstance(rule_data.get("teachersB"),list) else []
            overlap={name for name in first if isinstance(name,str)}&{name for name in second if isinstance(name,str)}
            if overlap:
                errors.append(f"{title}：两个教师列表都包含“{next(iter(overlap))}”")
        elif rule_type=="continue_alias":
            if rule_data.get("subjectA")==rule_data.get("subjectB"):
                errors.append(f"{title}：两个学科不能相同")
    return errors

def validate_merged_lessons(merged_lessons,class_names:list[str],subject_names:list[str])->list[str]:
    """校验并课设置能否在给定课程信息下正常加载，返回问题说明列表"""
    if not merged_lessons:
        return []
    if not isinstance(merged_lessons,list):
        return ["并课设置格式不正确"]
    errors=[]
    classes=set(class_names)
    subjects=set(subject_names)
    used={}  # (学科, 班级) -> 已出现的并课组序号
    for index,merged_lesson in enumerate(merged_lessons,1):
        title=f"第{index}组并课"
        if not isinstance(merged_lesson,(list,tuple)) or len(merged_lesson)!=2:
            errors.append(f"{title}：格式不正确")
            continue
        subject,merged_classes=merged_lesson
        if not isinstance(subject,str) or subject not in subjects:
            errors.append(f"{title}：学科“{subject}”不存在")
            continue
        if not isinstance(merged_classes,(list,tuple)) or len(merged_classes)<2:
            errors.append(f"{title}：至少需要选择2个班级")
            continue
        if len(set(merged_classes))!=len(merged_classes):
            errors.append(f"{title}：存在重复班级")
        missing=[name for name in merged_classes if name not in classes]
        if missing:
            errors.append(f"{title}：引用了不存在的班级“{missing[0]}”")
            continue
        for class_name in merged_classes:
            key=(subject,class_name)
            if key in used:
                errors.append(f"{title}：与第{used[key]}组并课的班级“{class_name}”重复")
            else:
                used[key]=index
    return errors

def apply_rules():
    """
    按 cfg.rules 重新应用全部规则到班级对象上（可重复调用）

    每次调用都会先清空上一条规则产生的副作用，再根据配置重新计算，
    所以在设置页增删改规则后直接调用本函数即可立刻生效。
    """
    for clas in lesson_info.classes.values():
        clas.set_lessons.clear()
        clas.priority_subjects.clear()
        clas.half_subjects.clear()
        clas.order_subjects_scope.clear()
        clas.everyday_subjects.clear()
        clas.continue_alias.clear()
        # continue_num 里每个学科都有默认值 0（解析课表时写入），不能清空，只能重置
        for subject in clas.continue_num:
            clas.continue_num[subject]=0
    lesson_info.rules=[]
    for rule_data in cfg.rules.value:
        rule=get_rule(**rule_data)
        lesson_info.rules.append(rule)

    # 先写入学科等价关系，后面展开学科组时才能看到全部别名（与规则先后顺序无关）
    for rule in lesson_info.rules:
        if isinstance(rule,ContinueAliasRule):
            for clas in rule.scope:
                clas.continue_alias[rule.subjectA]=rule.subjectB

    for rule in lesson_info.rules:
        if isinstance(rule,ContinueAliasRule):
            continue
        for clas in rule.scope:
            if isinstance(rule,SetTimeRule):
                for rule_time in rule.times:
                    # 一个时间格只能固定一个学科；A 的兼容在 check() 里按等价学科组判断
                    clas.set_lessons[rule_time]=rule.subject
            elif isinstance(rule,PriorityTimeRule):
                subjects=clas.expand_subjects(rule.subjects)
                for rule_time in rule.times:
                    # 复制一份，避免多个班级共用同一个列表而相互污染
                    if rule_time not in clas.priority_subjects:
                        clas.priority_subjects[rule_time]=list(subjects)
                    else:
                        clas.priority_subjects[rule_time].extend(subjects)
            elif isinstance(rule,HalfNumRule):
                clas.half_subjects.update(clas.expand_subjects(rule.subjects))
            elif isinstance(rule,SetContinueRule):
                # 连堂额度只记在 B 上：get_continue_times(B) 已经把 A 的课算作 B 的连堂
                for subject in rule.subjects:
                    clas.continue_num[subject]=rule.number
            elif isinstance(rule,SubjectOrderRule):
                for subject in clas.expand_subjects(rule.subjects):
                    clas.order_subjects_scope[subject]=rule.scope
            elif isinstance(rule,EverydaySubjectRule):
                # 不把 A 也变成必排；每天至少一节由 count_subject_group 合并判断
                clas.everyday_subjects.update(rule.subjects)
    save_settings()

apply_rules()