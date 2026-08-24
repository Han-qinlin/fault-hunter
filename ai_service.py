# -*- coding: utf-8 -*-
"""
故障猎人 - 阿里云百炼千问大模型调用模块

本文件负责调用阿里云百炼的 OpenAI 兼容接口，使用 qwen-turbo 模型
为学生生成个性化的分级提示和排障复盘评价。
任何异常情况下都返回兜底文本，避免 Streamlit 页面崩溃。

环境变量 / Secrets：
    DASHSCOPE_API_KEY        必须，阿里云百炼 API Key
    DASHSCOPE_WORKSPACE_ID   可选，业务空间 WorkspaceId

    本地开发：从系统环境变量读取
    Streamlit Community Cloud：从 .streamlit/secrets.toml 读取
    get_config() 会优先读 st.secrets，读不到再回退到 os.getenv

对外接口：
    generate_hint(...)       生成个性化分级提示（每次学生点提示按钮时调用）
    generate_feedback(...)   生成排障复盘评价（学生最终提交后调用）
"""

import os  # 用于本地开发时读取系统环境变量
import streamlit as st  # 用于 Streamlit Community Cloud 时读取 st.secrets
from openai import OpenAI  # 使用官方 openai Python SDK（兼容百炼 OpenAI 模式）


# =========================================================
# 第零部分：通用配置读取函数（兼容本地 + Streamlit Cloud）
# =========================================================
def get_config(name):
    """
    安全读取配置项：
        1. 优先从 st.secrets 读取（Streamlit Community Cloud 用）
        2. 读不到再回退到 os.getenv()（本地开发用）
        3. 任何异常都走回退分支，确保脚本在非 Streamlit 上下文也能运行

    参数 name：配置项名称，例如 "DASHSCOPE_API_KEY"
    返回：字符串（可能为空字符串），调用方按原方式继续处理
    """
    try:
        return st.secrets[name]
    except Exception:
        return os.getenv(name)


# =========================================================
# 第一部分：常量配置
# =========================================================
# 阿里云百炼 OpenAI 兼容接口 Base URL（华北2 北京地域）
DASHSCOPE_BASE_URL = "https://dashscope.aliyuncs.com/compatible-mode/v1"

# 选用 qwen-turbo：
# - 通用文本对话
# - 响应速度快
# - 成本低
# - 适合高职实训教学场景
QWEN_MODEL = "qwen-turbo"

# 排障复盘评价失败时的固定备用文本
FALLBACK_FEEDBACK = (
    "已完成本次排障任务。"
    "建议回顾从故障现象、输入数据、判断逻辑到输出执行的排查顺序，"
    "并总结本次最关键的故障定位依据。"
)


# =========================================================
# 第二部分：内部辅助函数（被两个对外接口共用）
# =========================================================
def _get_api_key():
    """从 st.secrets / 环境变量读取 API Key，未配置则返回空字符串。"""
    return get_config("DASHSCOPE_API_KEY").strip() if get_config("DASHSCOPE_API_KEY") else ""


def _get_workspace_id():
    """从 st.secrets / 环境变量读取业务空间 WorkspaceId，未配置则返回空字符串。"""
    _ws = get_config("DASHSCOPE_WORKSPACE_ID")
    return _ws.strip() if _ws else ""


def _build_client():
    """根据 API Key 构造 OpenAI 客户端；缺失 Key 时返回 None。"""
    api_key = _get_api_key()
    if not api_key:
        # 没有 API Key 时直接返回 None，让调用方走兜底分支
        return None
    return OpenAI(api_key=api_key, base_url=DASHSCOPE_BASE_URL)


def _call_chat(messages):
    """
    通用对话调用：构造好 messages 后实际请求大模型并解析返回值。

    返回：
        成功时返回模型输出的字符串；
        任何环节失败（无 Key / 网络错误 / 鉴权失败 / 返回结构异常 / 内容为空）
        都抛回原始异常，由调用方决定如何兜底。
    """
    # 1. 客户端
    client = _build_client()
    if client is None:
        raise RuntimeError("DASHSCOPE_API_KEY 未配置")

    # 2. 公共请求参数
    request_kwargs = {
        "model": QWEN_MODEL,
        "messages": messages,
        "temperature": 0.5,
        "max_tokens": 512,  # 评价允许 100~150 字，留出一些余量
    }

    # 3. 业务空间（可选）
    workspace_id = _get_workspace_id()
    if workspace_id:
        request_kwargs["extra_headers"] = {
            "X-DashScope-Workspace": workspace_id
        }

    # 4. 调用
    completion = client.chat.completions.create(**request_kwargs)

    # 5. 解析
    if not completion or not completion.choices:
        raise RuntimeError("模型返回为空")
    content = completion.choices[0].message.content or ""
    content = content.strip()
    if not content:
        raise RuntimeError("模型返回内容为空")
    return content


# =========================================================
# 第三部分：generate_hint() 相关实现（保持原有逻辑不变）
# =========================================================
def _build_hint_messages(
    fault_title,
    fault_description,
    correct_reason,
    hint_level,
    preset_hint,
    student_answer,
):
    """
    构造发给大模型的消息列表。
    只用单轮 system + user，不保留多轮历史记忆。
    """
    # 用中文描述当前提示等级，方便模型理解任务
    level_map = {
        1: "一级（只提示排查方向）",
        2: "二级（告诉学生应该检查什么）",
        3: "三级（指出关键检查位置，但仍要求学生自己完成判断）",
    }
    level_text = level_map.get(hint_level, level_map[1])

    # system 提示：设定角色、关卡信息、回答规则
    system_prompt = (
        "你是面向高职一年级学生的实训助教，正在协助学生排查智能硬件故障。\n"
        f"当前关卡：{fault_title}\n"
        f"故障现象：{fault_description}\n"
        f"正确原因（你自己心里知道，绝不能直接告诉学生）：{correct_reason}\n"
        f"当前提示等级：{level_text}\n"
        f"预设提示（仅作为你编写回答时的参考，不要求逐字照搬）：{preset_hint}\n"
        "\n"
        "回答规则：\n"
        "1. 不能直接告诉学生正确答案；\n"
        "2. 一级提示只提示排查方向；\n"
        "3. 二级提示告诉学生应该检查什么；\n"
        "4. 三级提示指出关键检查位置，但仍要求学生自己完成判断；\n"
        "5. 必须结合学生当前回答进行回应；\n"
        "6. 如果学生判断方向错误，要用引导性语言纠正，不批评；\n"
        "7. 不替学生完成任务；\n"
        "8. 输出控制在 100 字以内；\n"
        "9. 使用简洁中文。"
    )

    # user 提示：把学生当前判断传进去
    user_prompt = (
        f"学生当前的判断是：{student_answer or '（学生尚未填写）'}"
    )

    return [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]


def generate_hint(
    fault_title,
    fault_description,
    correct_reason,
    hint_level,
    preset_hint,
    student_answer,
):
    """
    生成一段适合高职一年级学生的个性化分级提示。

    参数：
        fault_title       当前关卡标题，例如 "第一关 温度去哪了"
        fault_description 当前关卡的故障现象
        correct_reason    当前关卡的正确原因（绝不直接告诉学生）
        hint_level        提示等级，取值 1 / 2 / 3
        preset_hint       预设提示，作为兜底文本
        student_answer    学生当前填写的初步判断文本

    返回：
        一段中文提示字符串。
        任何异常（无 API Key、网络失败、接口报错、模型返回异常等）
        都会返回 preset_hint，确保调用方不会因为异常而崩溃。
    """
    # 统一使用 try/except 包裹所有可能抛错的逻辑
    try:
        messages = _build_hint_messages(
            fault_title=fault_title,
            fault_description=fault_description,
            correct_reason=correct_reason,
            hint_level=hint_level,
            preset_hint=preset_hint,
            student_answer=student_answer,
        )
        return _call_chat(messages)
    except Exception:
        # 任何异常（鉴权失败、网络失败、超时、返回结构异常、解析失败等）
        # 都用预设提示兜底，确保网页不会因为 AI 故障而崩溃
        return preset_hint


# =========================================================
# 第四部分：generate_feedback() 相关实现（新增）
# =========================================================
def _build_feedback_messages(
    fault_title,
    fault_description,
    correct_reason,
    student_answer,
    final_solution,
    hint1_count,
    hint2_count,
    hint3_count,
):
    """
    构造生成排障复盘评价的消息列表。
    同样只使用单轮 system + user，不保留多轮历史。
    """
    system_prompt = (
        "你是面向高职一年级学生的实训助教，正在对学生的排障过程做一次简短的复盘评价。\n"
        f"【当前关卡】{fault_title}\n"
        f"【故障现象】{fault_description}\n"
        f"【标准故障原因】（你心里知道，不要直接复述给学生）：{correct_reason}\n"
        f"【学生最初判断】{student_answer or '（未填写）'}\n"
        f"【学生最终方案】{final_solution or '（未填写）'}\n"
        f"【提示使用情况】一级 {hint1_count} 次，二级 {hint2_count} 次，三级 {hint3_count} 次\n"
        "\n"
        "评价要求：\n"
        "1. 重点评价学生的「排障思路」，不是只判断最终答案对错；\n"
        "2. 必须先指出学生做得好的地方；\n"
        "3. 如果学生前期判断方向有偏差，要温和地指出，不要直接批评；\n"
        "4. 给出一个小建议：下一次排障时可以如何改进；\n"
        "5. 不批评、不讽刺学生；\n"
        "6. 不要写成教师论文语言；\n"
        "7. 控制在 100～150 字以内；\n"
        "8. 使用简洁中文；\n"
        "9. 不需要输出分数；\n"
        "10. 不要直接复述「标准故障原因」原文给学生。"
    )

    user_prompt = "请根据以上信息，给出一段简短的排障复盘评价。"

    return [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]


def generate_feedback(
    fault_title,
    fault_description,
    correct_reason,
    student_answer,
    final_solution,
    hint1_count,
    hint2_count,
    hint3_count,
):
    """
    生成一段面向高职一年级学生的排障复盘评价。

    参数：
        fault_title       当前关卡标题
        fault_description 当前关卡的故障现象
        correct_reason    当前关卡的正确原因（绝不直接复述给学生）
        student_answer    学生最初的判断
        final_solution    学生的最终解决方案
        hint1_count       一级提示使用次数
        hint2_count       二级提示使用次数
        hint3_count       三级提示使用次数

    返回：
        一段 100~150 字的简短中文评价。
        任何异常（无 API Key、网络失败、接口报错、模型返回异常等）
        都会返回 FALLBACK_FEEDBACK 作为备用评价，
        确保 Streamlit 页面不会因为 AI 故障而崩溃。
    """
    try:
        messages = _build_feedback_messages(
            fault_title=fault_title,
            fault_description=fault_description,
            correct_reason=correct_reason,
            student_answer=student_answer,
            final_solution=final_solution,
            hint1_count=hint1_count,
            hint2_count=hint2_count,
            hint3_count=hint3_count,
        )
        return _call_chat(messages)
    except Exception:
        # 任何异常都返回固定备用评价，页面不崩溃
        return FALLBACK_FEEDBACK
