# -*- coding: utf-8 -*-
"""
故障猎人 - 飞书多维表格写入模块

本文件负责把学生最终闯关记录写入飞书多维表格（多维表格 Bitable）。
不依赖飞书官方 SDK，直接使用 requests 调用飞书 OpenAPI。

环境变量 / Secrets：
    FEISHU_APP_ID              飞书自建应用 App ID
    FEISHU_APP_SECRET          飞书自建应用 App Secret
    FEISHU_BITABLE_APP_TOKEN   多维表格的 app_token
                              （多维表格 URL 中 /base/ 后面的那一段）
    FEISHU_TABLE_ID            多维表格中数据表的 table_id
                              （多维表格 URL中 ?table= 后面的那一段）

    本地开发：从系统环境变量读取
    Streamlit Community Cloud：从 .streamlit/secrets.toml 读取
    get_config() 会优先读 st.secrets，读不到再回退到 os.getenv

对外接口：
    get_tenant_access_token()  获取 tenant_access_token 字符串
    save_record(data)          新增一条记录，返回 {"success": bool, "message": str}
"""

import os  # 用于本地开发时读取系统环境变量
import streamlit as st  # 用于 Streamlit Community Cloud 时读取 st.secrets
import requests  # 使用 requests 直接调用飞书 HTTP OpenAPI


# =========================================================
# 第零部分：通用配置读取函数（兼容本地 + Streamlit Cloud）
# =========================================================
def get_config(name):
    """
    安全读取配置项：
        1. 优先从 st.secrets 读取（Streamlit Community Cloud 用）
        2. 读不到再回退到 os.getenv()（本地开发用）
        3. 任何异常都走回退分支，确保脚本在非 Streamlit 上下文也能运行

    参数 name：配置项名称，例如 "FEISHU_APP_ID"
    返回：字符串（可能为空字符串），调用方按原方式继续处理
    """
    try:
        return st.secrets[name]
    except Exception:
        return os.getenv(name)


# =========================================================
# 第一部分：常量配置
# =========================================================
# 飞书开放平台 API 根地址
FEISHU_BASE_URL = "https://open.feishu.cn/open-apis"

# 获取 tenant_access_token 的接口（自建应用）
TENANT_TOKEN_URL = f"{FEISHU_BASE_URL}/auth/v3/tenant_access_token/internal"

# 新增多维表格记录的接口模板
#   调用时填入 app_token 和 table_id 即可
BITABLE_RECORD_URL_TEMPLATE = (
    f"{FEISHU_BASE_URL}/bitable/v1/apps/{{app_token}}/tables/{{table_id}}/records"
)

# 接口超时时间（秒），避免卡死 Streamlit 页面
HTTP_TIMEOUT = 10


# =========================================================
# 第二部分：get_tenant_access_token()
# =========================================================
def get_tenant_access_token():
    """
    使用飞书自建应用的 App ID / App Secret 获取 tenant_access_token。

    返回：
        成功：返回 token 字符串
        失败：抛出异常（异常信息会由 save_record() 捕获并转成返回结果）

    异常类型：
        ValueError   环境变量缺失
        RuntimeError token 接口返回业务错误
        requests.exceptions.RequestException  网络/HTTP 错误
    """
    # 1. 读取配置（兼容 st.secrets 和环境变量）
    _app_id_raw = get_config("FEISHU_APP_ID")
    _app_secret_raw = get_config("FEISHU_APP_SECRET")
    app_id = _app_id_raw.strip() if _app_id_raw else ""
    app_secret = _app_secret_raw.strip() if _app_secret_raw else ""

    # 2. 缺失则明确报错，方便老师排查配置
    if not app_id or not app_secret:
        raise ValueError(
            "未配置 FEISHU_APP_ID 或 FEISHU_APP_SECRET，无法获取 tenant_access_token"
        )

    # 3. 调用飞书开放平台
    #    文档：https://open.feishu.cn/document/server-docs/authentication-management/access-token/tenant_access_token_internal
    resp = requests.post(
        TENANT_TOKEN_URL,
        json={"app_id": app_id, "app_secret": app_secret},
        timeout=HTTP_TIMEOUT,
    )

    # 4. HTTP 层错误（4xx / 5xx）直接抛
    resp.raise_for_status()

    # 5. 业务层错误：code != 0 表示失败
    result = resp.json()
    if result.get("code") != 0:
        raise RuntimeError(
            f"飞书 token 接口业务错误："
            f"code={result.get('code')}，msg={result.get('msg')}"
        )

    # 6. 成功返回 token 字符串
    token = result.get("tenant_access_token", "")
    if not token:
        raise RuntimeError("飞书 token 接口未返回 tenant_access_token")
    return token


# =========================================================
# 第三部分：save_record(data)
# =========================================================
def save_record(data):
    """
    向飞书多维表格新增一条学生闯关记录。

    参数 data：
        Python 字典，键为飞书多维表格里的字段名（中文），值为字段值。
        字段名固定包括：
            学生编号、小组、关卡名称、初始判断、
            一级提示次数、二级提示次数、三级提示次数、
            最终解决方案、AI过程评价、是否完成、
            开始时间、完成时间、用时分钟

    返回：
        dict：{"success": True/False, "message": "..."}
        任何异常都不会抛出，由调用方（Streamlit 页面）自行决定如何提示。
    """
    # 整个函数包在 try/except 里，确保 Streamlit 不会因为飞书故障而崩溃
    try:
        # ---------- 1. 基础参数校验 ----------
        if not isinstance(data, dict) or not data:
            return {"success": False, "message": "data 必须是非空字典"}

        # ---------- 2. 读取多维表格配置（兼容 st.secrets 和环境变量） ----------
        _app_token_raw = get_config("FEISHU_BITABLE_APP_TOKEN")
        _table_id_raw = get_config("FEISHU_TABLE_ID")
        app_token = _app_token_raw.strip() if _app_token_raw else ""
        table_id = _table_id_raw.strip() if _table_id_raw else ""
        if not app_token or not table_id:
            return {
                "success": False,
                "message": (
                    "未配置 FEISHU_BITABLE_APP_TOKEN 或 FEISHU_TABLE_ID，"
                    "无法定位多维表格 / 数据表"
                ),
            }

        # ---------- 3. 获取 tenant_access_token ----------
        try:
            token = get_tenant_access_token()
        except Exception as e:
            return {
                "success": False,
                "message": f"获取飞书 tenant_access_token 失败：{e}",
            }

        # ---------- 4. 构造新增记录请求 ----------
        #    文档：https://open.feishu.cn/document/server-docs/docs/bitable-v1/app-table-record/create
        url = BITABLE_RECORD_URL_TEMPLATE.format(
            app_token=app_token,
            table_id=table_id,
        )
        headers = {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json; charset=utf-8",
        }
        # 飞书多维表格要求：把字段都包在 "fields" 对象里
        body = {"fields": data}

        resp = requests.post(
            url,
            headers=headers,
            json=body,
            timeout=HTTP_TIMEOUT,
        )

        # ---------- 5. HTTP 层错误 ----------
        if resp.status_code != 200:
            return {
                "success": False,
                "message": (
                    f"飞书新增记录 HTTP 错误："
                    f"status={resp.status_code}，响应：{resp.text[:200]}"
                ),
            }

        # ---------- 6. 业务层错误 ----------
        result = resp.json()
        if result.get("code") != 0:
            return {
                "success": False,
                "message": (
                    f"飞书新增记录业务错误："
                    f"code={result.get('code')}，msg={result.get('msg')}"
                ),
            }

        # ---------- 7. 成功 ----------
        record = result.get("data", {}).get("record", {}) or {}
        record_id = record.get("record_id", "")
        return {
            "success": True,
            "message": (
                f"已成功写入飞书多维表格，记录 ID：{record_id}"
                if record_id
                else "已成功写入飞书多维表格"
            ),
        }

    # ---------- 兜底：任何未预期的异常都接住，不抛到 Streamlit ----------
    except Exception as e:
        return {
            "success": False,
            "message": f"调用飞书接口异常：{e}",
        }
