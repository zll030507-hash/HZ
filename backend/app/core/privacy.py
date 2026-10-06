"""个人信息脱敏：家长的话在存储、推送驾驶舱或交给任何模型之前，先把手机号、身份证号、邮箱打码。"""
import re

# 手机号：允许中间有空格或短横线；已经打码的（如 138****0000）不会再匹配
PHONE = re.compile(r"(?<!\d)(1[3-9]\d)[\s-]?(\d{4})[\s-]?(\d{4})(?!\d)")
ID_CARD = re.compile(r"(?<![0-9Xx])\d{6}(?:19|20)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])\d{3}[0-9Xx](?![0-9Xx])")
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")


def mask_pii(text: str) -> tuple[str, bool]:
    """返回（脱敏后的文本，是否含有个人信息）。身份证号要先于手机号处理，避免其中一段被当作手机号。"""
    hit = False

    def sub(pattern: re.Pattern, repl, s: str) -> str:
        nonlocal hit
        out, n = pattern.subn(repl, s)
        hit = hit or n > 0
        return out

    text = sub(ID_CARD, "[身份证号]", text)
    text = sub(EMAIL, "[邮箱]", text)
    text = sub(PHONE, lambda m: f"{m.group(1)}****{m.group(3)}", text)
    return text, hit
