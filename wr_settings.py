import logging,os
import traceback

from qfluentwidgets_pro import QConfig,RangeConfigItem,OptionsConfigItem,BoolValidator,ConfigItem,qconfig,RangeValidator,Toast

settings_file=f"{os.environ["APPDATA"]}/School-Timetable-Generator/settings.json"
class Settings(QConfig):
    morning_class_num=RangeConfigItem("table_style","morning_class_num",4,RangeValidator(1,10),restart=True)
    afternoon_class_num=RangeConfigItem("table_style","afternoon_class_num",2,RangeValidator(1,10),restart=True)
    show_teachers=OptionsConfigItem("table_style","show_teachers",True,BoolValidator(),restart=True)
    show_activities=OptionsConfigItem("table_style","show_activities",True,BoolValidator())
    show_times=OptionsConfigItem("table_style","show_times",True,BoolValidator())
    text_font=ConfigItem("table_style","text_font","宋体",restart=True)
    text_size=ConfigItem("table_style","text_size",9,restart=True)
    school_name=ConfigItem("table_style","school_name","学校名称",restart=True)
    lessons_time=ConfigItem("table_style","lessons_time",{},restart=True)
    default_duration=ConfigItem("table_style","default_duration",45,restart=True)
    timeline_range=ConfigItem("table_style","timeline_range",[7,18],restart=True)

    subjects_info=ConfigItem("lessons_info","subjects_info",{},restart=True)
    lessons_info=ConfigItem("lessons_info","lessons_info",{},restart=True)
    teachers_info=ConfigItem("lessons_info","teachers_info",{},restart=True)
    grades_info=ConfigItem("lessons_info","grades_info",{},restart=True)

    activity_info=ConfigItem("activity_info","activity_info",{},restart=True)

    rules=ConfigItem("rules","rules",{})
    reduce_continue=OptionsConfigItem("rules","reduce_continue",True,BoolValidator())
    average_subjects=OptionsConfigItem("rules","average_subjects",True,BoolValidator())
    allow_noon_continuous=OptionsConfigItem("rules","allow_noon_continuous",False,BoolValidator())
    count_noon_teacher_continue=OptionsConfigItem("rules","count_noon_teacher_continue",True,BoolValidator())
    pair_teacher_half_lessons=OptionsConfigItem("rules","pair_teacher_half_lessons",True,BoolValidator())
    merged_lessons=OptionsConfigItem("rules","merged_lessons",[])
    max_tries=RangeConfigItem("rules","max_tries",10000,RangeValidator(1000,100000))

    object_splitter_state=ConfigItem("ui","object_splitter_state",None)
    preview_splitter_state=ConfigItem("ui","preview_splitter_state",None)
    window_geometry=ConfigItem("ui","window_geometry",None)
    window_maximized=ConfigItem("ui","window_maximized",False)
    check_update_on_startup=OptionsConfigItem("app","check_update_on_startup",True,BoolValidator())

    # 个性化
    mica_enabled=OptionsConfigItem("personalization","mica_enabled",True,BoolValidator())
    theme_color_follow_system=OptionsConfigItem("personalization","theme_color_follow_system",True,BoolValidator())

    # 自定义配色（空字典表示使用默认配色）
    temp_export_colors=ConfigItem("colors","temp_export_colors",{})
    preview_legend_colors=ConfigItem("colors","preview_legend_colors",{})

    timetable_plans=ConfigItem("timetable","timetable_plans",{})

    @property
    def day_class_num(self):
        return self.morning_class_num.value+self.afternoon_class_num.value

def load_settings():
    cfg=Settings()
    qconfig.load(settings_file, cfg)
    return cfg
cfg=load_settings()

def save_settings():
    try:
        # 将内存配置写入文件
        cfg.save()
    except:
        e=traceback.format_exc()
        logging.error(f"保存设置时出错：\n{e}")

def settings_error(window,error):
    Toast.error(
        title='设置保存失败！',
        content=error,
        duration=-1,
        parent=window
    )