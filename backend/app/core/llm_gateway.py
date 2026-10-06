"""统一大模型网关：全项目只有这个文件可以导入模型 SDK，其他代码一律通过 gateway.complete() 调用。

- 两类任务：EXTRACTION（理解，温度 0，输出 JSON）、CONSULTATION（回复，温度 0.7）
- 密钥只从环境变量 DASHSCOPE_API_KEY 读取；没有密钥时网关不可用，调用方退回剧本
- 小模型通道（可选）：环境变量 SMALL_MODEL_URL（vLLM 服务地址，以 /v1 结尾）、SMALL_MODEL_KEY（服务访问密钥）、
  SMALL_MODEL_NAME、SMALL_MODEL_TIMEOUT（默认 1.5 秒）；只用于理解，调用 complete_small()，失败由调用方退回千问 API
- 超时、熔断（连续失败 3 次后 60 秒内不再调用）、全站每日 token 上限
- 只记录调用次数和 token 数量，不记录对话内容
"""
import asyncio
import logging
import os
import time
from dataclasses import dataclass
from enum import Enum

log = logging.getLogger("llm")


# 账号类错误（欠费、密钥无效等）虽然也是 400，但属于"服务不可用"，照常计入熔断
ACCOUNT_ERRORS = ("Arrearage", "InvalidApiKey", "AccessDenied", "account is in good standing")


class TaskType(str, Enum):
    EXTRACTION = "extraction"         # 家长语句理解：温度 0，输出 JSON
    CONSULTATION = "consultation"     # 顾问回复：温度 0.7，温暖、有引导性
    DATA_GEN = "data_gen"             # 训练数据造句（仅数据脚本使用）：温度 0.8，兼顾多样和自然
    DATA_LABEL = "data_label"         # 训练数据标注（仅数据脚本使用）：温度 0，用最强的老师模型
    KB_OCR = "kb_ocr"                 # 资料导入：识别图片里的文字（视觉模型，只转写不理解）
    KB_EXTRACT = "kb_extract"         # 资料导入：把文件文字整理成资料草稿（温度 0，输出 JSON）


class LLMUnavailable(Exception):
    """模型暂不可用（未配置、熔断、超出预算、超时或出错）。调用方应退回剧本，演示不能中断。"""


@dataclass
class TaskConfig:
    model: str
    temperature: float
    max_tokens: int
    timeout: float | None = None      # 不设置时使用全局超时


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


class Gateway:
    BREAK_AFTER = 3          # 连续失败次数
    BREAK_SECONDS = 60       # 熔断时长（秒）

    def __init__(self):
        api_key = os.environ.get("DASHSCOPE_API_KEY", "").strip()
        self.base_url = os.environ.get("LLM_BASE_URL", "https://dashscope.aliyuncs.com/compatible-mode/v1")
        self.timeout = float(os.environ.get("LLM_TIMEOUT", "8"))
        self.daily_budget = _env_int("LLM_DAILY_TOKENS", 100_000)      # 暂定，看过百炼价格后再定
        self.tasks = {
            TaskType.EXTRACTION: TaskConfig(os.environ.get("LLM_MODEL_EXTRACTION", "qwen-turbo"), 0.0, 160),
            TaskType.CONSULTATION: TaskConfig(os.environ.get("LLM_MODEL_CONSULTATION", "qwen-plus"), 0.7, 200),
            TaskType.DATA_GEN: TaskConfig(os.environ.get("LLM_MODEL_DATA_GEN", "qwen-plus"), 0.8, 2500, 90),
            TaskType.DATA_LABEL: TaskConfig(os.environ.get("LLM_MODEL_DATA_LABEL", "qwen-max"), 0.0, 4000, 120),
            TaskType.KB_OCR: TaskConfig(os.environ.get("LLM_MODEL_KB_OCR", "qwen-vl-ocr"), 0.0, 4000, 60),
            TaskType.KB_EXTRACT: TaskConfig(os.environ.get("LLM_MODEL_KB_EXTRACT", "qwen-plus"), 0.0, 4000, 90),
        }
        self.client = None
        if api_key and os.environ.get("LLM_ENABLED", "1") != "0":
            from openai import AsyncOpenAI             # 唯一导入模型 SDK 的地方
            self.client = AsyncOpenAI(api_key=api_key, base_url=self.base_url, timeout=120, max_retries=0)   # 实际超时按任务由 wait_for 控制
        self.failures = 0
        self.open_until = 0.0
        self.day = time.strftime("%Y-%m-%d")
        self.usage = {"calls": 0, "failures": 0, "prompt_tokens": 0, "completion_tokens": 0}

        # 小模型通道（自训练的理解模型，vLLM 推理服务，OpenAI 兼容接口）：只用于家长语句理解，
        # 失败时由调用方退回千问 API。与千问通道各自独立：单独的超时、熔断和用量，不占每日 token 上限（不按 token 计费）
        self.small_url = os.environ.get("SMALL_MODEL_URL", "").strip().rstrip("/")
        self.small_model = os.environ.get("SMALL_MODEL_NAME", "eduvision-understand")
        self.small_timeout = float(os.environ.get("SMALL_MODEL_TIMEOUT", "1.5"))
        self.small_client = None
        if self.small_url and os.environ.get("SMALL_MODEL_ENABLED", "1") != "0":
            from openai import AsyncOpenAI
            self.small_client = AsyncOpenAI(api_key=os.environ.get("SMALL_MODEL_KEY", "EMPTY"), base_url=self.small_url,
                                            timeout=30, max_retries=0)
        self.small_failures = 0
        self.small_open_until = 0.0
        self.small_usage = {"calls": 0, "failures": 0, "prompt_tokens": 0, "completion_tokens": 0}

    # ---------- 状态 ----------
    def _roll_day(self) -> None:
        today = time.strftime("%Y-%m-%d")
        if today != self.day:
            self.day = today
            self.usage = {k: 0 for k in self.usage}

    def tokens_today(self) -> int:
        self._roll_day()
        return self.usage["prompt_tokens"] + self.usage["completion_tokens"]

    def status(self) -> dict:
        """供 /api/llm/status 查看，不包含任何密钥或对话内容。"""
        reason = None
        if self.client is None:
            reason = "未配置 API Key"
        elif time.monotonic() < self.open_until:
            reason = "熔断中"
        elif self.tokens_today() >= self.daily_budget:
            reason = "今日预算已用完"
        return {
            "enabled": reason is None,
            "reason": reason,
            "models": {t.value: c.model for t, c in self.tasks.items()},
            "day": self.day,
            "usage": dict(self.usage),
            "dailyBudget": self.daily_budget,
            "small": self.small_status(),
        }

    def small_status(self) -> dict:
        """小模型通道的状态（不含地址和密钥）。"""
        reason = None
        if self.small_client is None:
            reason = "未配置小模型"
        elif time.monotonic() < self.small_open_until:
            reason = "熔断中"
        return {"enabled": reason is None, "reason": reason, "model": self.small_model,
                "timeout": self.small_timeout, "usage": dict(self.small_usage)}

    def small_ready(self) -> bool:
        return self.small_status()["enabled"]

    async def complete_small(self, messages: list[dict], max_tokens: int = 160) -> str:
        """调用小模型（贪心解码、不思考）。失败抛 LLMUnavailable，由调用方退回千问 API。"""
        reason = self.small_status()["reason"]
        if reason:
            raise LLMUnavailable(f"小模型{reason}")
        try:
            resp = await asyncio.wait_for(
                self.small_client.chat.completions.create(
                    model=self.small_model,
                    messages=messages,
                    temperature=0.0,
                    max_tokens=max_tokens,
                    extra_body={"chat_template_kwargs": {"enable_thinking": False}},   # 与训练时一致：不输出思考过程
                ),
                timeout=self.small_timeout,
            )
        except Exception as e:
            self.small_usage["failures"] += 1
            self.small_failures += 1
            if self.small_failures >= self.BREAK_AFTER:          # 连续失败：一段时间内直接走千问，不再每句都等超时
                self.small_open_until = time.monotonic() + self.BREAK_SECONDS
                self.small_failures = 0
            log.warning("小模型调用失败：%s", type(e).__name__)   # 不记录内容
            raise LLMUnavailable(f"小模型{type(e).__name__}") from e
        self.small_failures = 0
        self.small_usage["calls"] += 1
        usage = getattr(resp, "usage", None)
        if usage:
            self.small_usage["prompt_tokens"] += getattr(usage, "prompt_tokens", 0) or 0
            self.small_usage["completion_tokens"] += getattr(usage, "completion_tokens", 0) or 0
        return resp.choices[0].message.content or ""

    # ---------- 调用 ----------
    async def complete(self, task: TaskType, messages: list[dict], max_tokens: int | None = None) -> str:
        reason = self.status()["reason"]
        if reason:
            raise LLMUnavailable(reason)
        cfg = self.tasks[task]
        timeout = cfg.timeout or self.timeout
        try:
            resp = await asyncio.wait_for(
                self.client.chat.completions.create(
                    model=cfg.model,
                    messages=messages,
                    temperature=cfg.temperature,
                    max_tokens=max_tokens or cfg.max_tokens,
                ),
                timeout=timeout,
            )
        except Exception as e:
            self.usage["failures"] += 1
            account_problem = any(code in str(e) for code in ACCOUNT_ERRORS)
            if type(e).__name__ == "BadRequestError" and not account_problem:
                # 请求内容被拒（如平台内容审核）：不是服务故障，不计入熔断，否则一句坏话会让所有人的调用暂停
                log.warning("模型拒绝了这次请求（%s）：BadRequestError", task.value)
                raise LLMUnavailable("BadRequestError") from e
            if account_problem:
                log.error("模型账号异常（%s）：%s，请检查百炼账号状态", task.value, type(e).__name__)
            self.failures += 1
            if self.failures >= self.BREAK_AFTER:
                self.open_until = time.monotonic() + self.BREAK_SECONDS
                self.failures = 0
            log.warning("模型调用失败（%s）：%s", task.value, type(e).__name__)   # 不记录内容
            raise LLMUnavailable(type(e).__name__) from e
        self.failures = 0
        self.usage["calls"] += 1
        usage = getattr(resp, "usage", None)
        if usage:
            self.usage["prompt_tokens"] += getattr(usage, "prompt_tokens", 0) or 0
            self.usage["completion_tokens"] += getattr(usage, "completion_tokens", 0) or 0
        return resp.choices[0].message.content or ""


gateway = Gateway()
