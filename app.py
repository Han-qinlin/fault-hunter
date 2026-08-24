# -*- coding: utf-8 -*-
"""
故障猎人 - 学生网页端（最小可运行版本）
项目副标题：AI驱动的高职智能硬件实训减负增效实践

本文件是 Streamlit 单页面应用：
- 不连接飞书
- 不开发教师后台
- 学生点击三级提示按钮时，调用 ai_service.py 生成 AI 个性化提示
- AI 调用失败时由 ai_service 自动兜底为预设提示，网页不崩溃
"""

import datetime  # 用于记录开始时间和计算用时
import streamlit as st  # 导入 Streamlit 库
from faults import faults  # 关卡数据，从 faults.py 读取
from ai_service import generate_hint, generate_feedback  # AI 提示 + AI 复盘评价
from feishu_api import save_record  # 飞书多维表格写入


# =========================================================
# 第一部分：关卡选项
# 说明：关卡的标题、故障描述、三级提示全部存放在 faults.py 中，
#       这里只取所有关卡标题，用于下拉框。
# =========================================================
LEVEL_OPTIONS = list(faults.keys())


# =========================================================
# 第二部分：初始化 session_state
# 说明：st.session_state 用来在页面多次刷新（重新运行）之间
#       保存用户当前的流程状态，例如：选了哪一关、是否已经
#       开始挑战、提示取到第几级、已经生成的 AI 提示文本等。
# =========================================================
def init_state():
    """初始化会话状态，只在第一次进入页面时执行。"""
    if "started" not in st.session_state:
        st.session_state.started = False  # 挑战是否已经开始
    if "current_level" not in st.session_state:
        st.session_state.current_level = ""  # 当前关卡名称
    if "start_time" not in st.session_state:
        st.session_state.start_time = None  # 挑战开始时间
    if "submitted_judgment" not in st.session_state:
        st.session_state.submitted_judgment = False  # 是否提交过初步判断
    if "hint1_used" not in st.session_state:
        st.session_state.hint1_used = 0  # 一级提示使用次数
    if "hint2_used" not in st.session_state:
        st.session_state.hint2_used = 0  # 二级提示使用次数
    if "hint3_used" not in st.session_state:
        st.session_state.hint3_used = 0  # 三级提示使用次数
    if "show_hint1" not in st.session_state:
        st.session_state.show_hint1 = False  # 是否显示过一级提示
    if "show_hint2" not in st.session_state:
        st.session_state.show_hint2 = False  # 是否显示过二级提示
    if "show_hint3" not in st.session_state:
        st.session_state.show_hint3 = False  # 是否显示过三级提示
    # 新增：保存 AI 生成的各级提示文本，避免页面刷新或再次点击后消失
    if "hint1_text" not in st.session_state:
        st.session_state.hint1_text = ""  # 一级 AI 提示文本
    if "hint2_text" not in st.session_state:
        st.session_state.hint2_text = ""  # 二级 AI 提示文本
    if "hint3_text" not in st.session_state:
        st.session_state.hint3_text = ""  # 三级 AI 提示文本
    if "finished" not in st.session_state:
        st.session_state.finished = False  # 是否已经完成最终提交
    if "finish_time" not in st.session_state:
        st.session_state.finish_time = None  # 挑战结束时间
    if "initial_judgment_text" not in st.session_state:
        st.session_state.initial_judgment_text = ""  # 初步判断文本
    if "final_solution_text" not in st.session_state:
        st.session_state.final_solution_text = ""  # 最终方案文本
    if "ai_feedback" not in st.session_state:
        st.session_state.ai_feedback = ""  # AI 过程评价文本（最终提交后由大模型生成）
    # 飞书写入状态：防止学生重复点击「提交闯关结果」导致同一条数据被重复写入飞书
    if "record_saved" not in st.session_state:
        st.session_state.record_saved = False  # 初始默认未保存


# =========================================================
# 第三部分：重置流程
# 说明：当用户点击“开始挑战”或重新选择关卡时调用，
#       把和上一关相关的所有状态清空。
# =========================================================
def reset_flow():
    """重置和挑战流程相关的全部状态。"""
    st.session_state.started = False
    st.session_state.start_time = None
    st.session_state.submitted_judgment = False
    st.session_state.hint1_used = 0
    st.session_state.hint2_used = 0
    st.session_state.hint3_used = 0
    st.session_state.show_hint1 = False
    st.session_state.show_hint2 = False
    st.session_state.show_hint3 = False
    # 切关卡时也要把上一关生成的 AI 提示文本清空
    st.session_state.hint1_text = ""
    st.session_state.hint2_text = ""
    st.session_state.hint3_text = ""
    st.session_state.finished = False
    st.session_state.finish_time = None
    st.session_state.initial_judgment_text = ""
    st.session_state.final_solution_text = ""
    st.session_state.ai_feedback = ""  # 切关卡时清空上一关的 AI 过程评价
    st.session_state.record_saved = False  # 切关卡时重置飞书写入标记


# =========================================================
# 第四部分：调用 AI 生成提示的辅助函数
# 说明：把 “取关卡数据 + 调 generate_hint + 存 session_state”
#       三个动作封装在一起，三个按钮复用同一段逻辑。
# =========================================================
def call_ai_for_hint(level, hint_level, text_key, used_key, show_key):
    """
    调用 AI 生成对应等级的提示，并把结果保存到 session_state。

    参数：
        level         当前关卡标题，例如 "第一关 温度去哪了"
        hint_level    提示等级，1 / 2 / 3
        text_key      session_state 中保存 AI 提示文本的键名
        used_key      session_state 中提示次数的键名
        show_key      session_state 中是否显示该提示的键名
    """
    # 1. 取当前关卡的数据
    level_data = faults.get(level, {})

    # 2. 从 faults.py 中取出本次调用需要的字段
    fault_title = level
    fault_description = level_data.get("description", "")
    correct_reason = level_data.get("correct_reason", "")
    # 根据 hint_level 选择对应的预设提示（AI 调用失败时由 ai_service 内部使用）
    if hint_level == 1:
        preset_hint = level_data.get("hint1", "")
    elif hint_level == 2:
        preset_hint = level_data.get("hint2", "")
    else:
        preset_hint = level_data.get("hint3", "")

    # 3. 取学生当前已经填写的初步判断
    student_answer = st.session_state.get("initial_judgment_text", "")

    # 4. 调用 ai_service.generate_hint；
    #    即使 AI 失败，它内部也会返回 preset_hint，网页不会崩溃
    ai_text = generate_hint(
        fault_title=fault_title,
        fault_description=fault_description,
        correct_reason=correct_reason,
        hint_level=hint_level,
        preset_hint=preset_hint,
        student_answer=student_answer,
    )

    # 5. 把 AI 返回结果存到 session_state，保证后续操作不会消失
    st.session_state[text_key] = ai_text
    # 6. 次数 +1、显示开关打开
    st.session_state[used_key] += 1
    st.session_state[show_key] = True


# =========================================================
# 第五部分：页面主入口
# 说明：Streamlit 脚本每次刷新都会从上到下重新执行，
#       所以我们必须依靠 st.session_state 保留流程状态。
# =========================================================

# 设置页面基本信息（标题、图标）
st.set_page_config(page_title="故障猎人", page_icon="🛠️")

# 每次都先初始化一次 state（幂等操作，不会覆盖已有值）
init_state()

# ---------- 项目首页 ----------
st.title("故障猎人")
st.caption("AI驱动的高职智能硬件实训减负增效实践")
st.write("观察故障、提出判断、逐步排查，在必要时获取分级提示。")
st.divider()

# ---------- 学生信息 ----------
st.subheader("一、学生信息")

# 使用 form 让三个输入框可以一起提交，避免每次按键都刷新页面
with st.form(key="student_info_form", clear_on_submit=False):
    student_id = st.text_input("学生编号", key="input_student_id")
    student_group = st.text_input("小组", key="input_student_group")
    selected_level = st.selectbox(
        "请选择关卡",
        LEVEL_OPTIONS,
        key="input_selected_level",
    )
    start_clicked = st.form_submit_button("开始挑战")

# 点击“开始挑战”后的处理逻辑
if start_clicked:
    # 简单校验：学生编号和小组不能为空
    if not student_id.strip() or not student_group.strip():
        st.warning("请先填写学生编号和小组，再开始挑战。")
    else:
        # 保存学生信息到 session_state
        st.session_state.student_id = student_id.strip()
        st.session_state.student_group = student_group.strip()
        st.session_state.current_level = selected_level

        # 重置旧关卡的流程状态
        reset_flow()

        # 重新设置本次挑战的初始状态
        st.session_state.started = True
        st.session_state.start_time = datetime.datetime.now()

        st.success(f"已选择【{selected_level}】，挑战开始！")

# 只有当挑战已经开始时，才显示后续的闯关、提示、提交区域
if st.session_state.started and not st.session_state.finished:
    st.divider()
    current = st.session_state.current_level
    level_data = faults.get(current, {})

    # ---------- 故障闯关 ----------
    st.subheader("二、故障闯关")
    st.write(f"当前关卡：**{current}**")
    st.info(f"故障现象：{level_data.get('description', '')}")

    # 初步判断输入框
    initial_judgment = st.text_area(
        "我的初步判断",
        value=st.session_state.initial_judgment_text,
        key="input_initial_judgment",
        height=120,
    )
    # 同步到 session_state，方便后续步骤读取
    st.session_state.initial_judgment_text = initial_judgment

    # 点击“提交判断”
    if st.button("提交判断", key="btn_submit_judgment"):
        if not initial_judgment.strip():
            st.warning("请先填写初步判断，再提交。")
        else:
            st.session_state.submitted_judgment = True
            st.success("初步判断已提交，可以查看分级提示。")

    # ---------- 分级提示 ----------
    # 只有提交过初步判断，才能进入提示区域
    if st.session_state.submitted_judgment:
        st.divider()
        st.subheader("三、分级提示")

        # 三个按钮：依次解锁，每次点击都调用 AI 生成个性化提示
        col1, col2, col3 = st.columns(3)
        with col1:
            if st.button("获取一级提示", key="btn_hint1", disabled=False):
                call_ai_for_hint(
                    level=current,
                    hint_level=1,
                    text_key="hint1_text",
                    used_key="hint1_used",
                    show_key="show_hint1",
                )
        with col2:
            # 只有取过一级提示，才能取二级
            if st.button(
                "获取二级提示",
                key="btn_hint2",
                disabled=not st.session_state.show_hint1,
            ):
                call_ai_for_hint(
                    level=current,
                    hint_level=2,
                    text_key="hint2_text",
                    used_key="hint2_used",
                    show_key="show_hint2",
                )
        with col3:
            # 只有取过二级提示，才能取三级
            if st.button(
                "获取三级提示",
                key="btn_hint3",
                disabled=not st.session_state.show_hint2,
            ):
                call_ai_for_hint(
                    level=current,
                    hint_level=3,
                    text_key="hint3_text",
                    used_key="hint3_used",
                    show_key="show_hint3",
                )

        # 提示展示后保留显示：优先显示 AI 生成的提示，
        # 如果 AI 文本为空（极端情况），则回退到预设提示
        if st.session_state.show_hint1:
            hint1_display = st.session_state.hint1_text or level_data.get("hint1", "")
            st.success(f"一级提示：{hint1_display}")
        if st.session_state.show_hint2:
            hint2_display = st.session_state.hint2_text or level_data.get("hint2", "")
            st.success(f"二级提示：{hint2_display}")
        if st.session_state.show_hint3:
            hint3_display = st.session_state.hint3_text or level_data.get("hint3", "")
            st.success(f"三级提示：{hint3_display}")

        # ---------- 最终提交 ----------
        st.divider()
        st.subheader("四、最终提交")

        final_solution = st.text_area(
            "我的最终解决方案",
            value=st.session_state.final_solution_text,
            key="input_final_solution",
            height=150,
        )
        st.session_state.final_solution_text = final_solution

        if st.button("提交闯关结果", key="btn_submit_final"):
            if not final_solution.strip():
                st.warning("请先填写最终解决方案，再提交。")
            else:
                # 保存完成时间
                st.session_state.finish_time = datetime.datetime.now()
                st.session_state.finished = True

                # 调用 AI 生成排障过程评价，存到 session_state
                # 即使 AI 失败，generate_feedback() 内部也会返回固定备用评价，页面不崩溃
                feedback_level_data = faults.get(st.session_state.current_level, {})
                st.session_state.ai_feedback = generate_feedback(
                    fault_title=st.session_state.current_level,
                    fault_description=feedback_level_data.get("description", ""),
                    correct_reason=feedback_level_data.get("correct_reason", ""),
                    student_answer=st.session_state.initial_judgment_text,
                    final_solution=st.session_state.final_solution_text,
                    hint1_count=st.session_state.hint1_used,
                    hint2_count=st.session_state.hint2_used,
                    hint3_count=st.session_state.hint3_used,
                )

                # 防止重复点击：record_saved 为 True 时不再调飞书 API
                if st.session_state.record_saved:
                    st.info("本条学习记录已经保存到飞书，无需重复提交。")
                else:
                    # 构造飞书记录（字段类型严格匹配你表里的实际类型）
                    # 「学生编号」是数字字段，必须传 int；空值或非数字时用 0 占位
                    _sid_str = st.session_state.get("student_id", "") or ""
                    try:
                        _student_id_value = int(_sid_str)
                    except ValueError:
                        _student_id_value = 0  # 飞书可能会写入失败，但页面不崩溃

                    # 计算用时（分钟，保留 2 位小数）
                    _duration = st.session_state.finish_time - st.session_state.start_time
                    _minutes_value = round(_duration.total_seconds() / 60.0, 2)

                    _record = {
                        "学生编号": _student_id_value,
                        "小组": st.session_state.get("student_group", "") or "",
                        "关卡名称": st.session_state.current_level or "",
                        "初始判断": st.session_state.initial_judgment_text or "",
                        "一级提示次数": str(st.session_state.hint1_used),
                        "二级提示次数": str(st.session_state.hint2_used),
                        "三级提示次数": str(st.session_state.hint3_used),
                        "最终解决方案": st.session_state.final_solution_text or "",
                        "AI过程评价": st.session_state.ai_feedback or "",
                        "是否完成": "是",
                        "用时": str(_minutes_value),
                    }

                    # 调用飞书接口写入；save_record() 内部已做异常处理，不会抛出
                    _feishu_result = save_record(_record)
                    st.session_state.record_saved = bool(_feishu_result.get("success", False))

                    if _feishu_result.get("success"):
                        st.success("闯关完成，本次学习记录已保存。")
                    else:
                        st.warning("闯关已完成，但学习记录暂未同步，请联系教师。")

# ---------- 结果摘要 ----------
# 一旦完成提交，就把结果摘要显示在页面最下方
if st.session_state.finished:
    st.divider()
    st.subheader("五、本次结果摘要")

    # 计算用时（分钟，保留 2 位小数）
    duration = st.session_state.finish_time - st.session_state.start_time
    minutes = round(duration.total_seconds() / 60.0, 2)

    st.write(f"**学生编号**：{st.session_state.get('student_id', '')}")
    st.write(f"**小组**：{st.session_state.get('student_group', '')}")
    st.write(f"**关卡**：{st.session_state.current_level}")
    st.write(f"**初始判断**：{st.session_state.initial_judgment_text}")
    st.write(
        f"**三级提示使用次数**："
        f"一级 {st.session_state.hint1_used} 次，"
        f"二级 {st.session_state.hint2_used} 次，"
        f"三级 {st.session_state.hint3_used} 次"
    )
    st.write(f"**最终解决方案**：{st.session_state.final_solution_text}")
    st.write(f"**用时**：{minutes} 分钟")

    # ---------- AI 过程评价 ----------
    # 学生最终提交后调用 generate_feedback() 生成的过程评价
    # 用 session_state 保存，页面刷新后不会消失
    st.divider()
    st.subheader("六、AI 过程评价")
    st.info(st.session_state.ai_feedback or "暂无 AI 过程评价。")

    # st.info("提示：当前阶段仅在页面展示结果，不写入飞书或后端。")
