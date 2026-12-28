"""JEV、Noul 和私聊共用的短距离否定与词边界匹配。调用方统一传小写文本。"""

import re
from typing import Optional

_NEGATIONS_CN = (
    "不", "没", "没有", "别", "无", "未", "并非", "不是", "不是个", "不是一个",
    "不会", "不会再", "不能", "不太", "不再", "不想",
)
_NEGATION_EN = re.compile(r"(?<![a-z0-9])(?:not|[a-z]+n't|never|no)(?: an?)? \Z")

_ASCII_RE = re.compile(r"^[a-z0-9' ]+$")


def _is_negated(text: str, index: int) -> bool:
    # 只检查紧接线索的短语，避免上一句的否定吞掉后面的肯定。
    return text.endswith(_NEGATIONS_CN, 0, index) or bool(
        _NEGATION_EN.search(text, max(0, index - 16), index)
    )


def find_cue(text: str, cue: str) -> Optional[int]:
    """返回首个非否定出现位置；英文用词边界避免子串误命中。"""
    # 绝大多数词条都不命中，先做字符串查找，避免每句执行上百次正则。
    start = text.find(cue)
    if start == -1:
        return None
    if _ASCII_RE.match(cue):
        for match in re.finditer(r"(?<![a-z0-9])" + re.escape(cue) + r"(?![a-z0-9])", text):
            if not _is_negated(text, match.start()):
                return match.start()
        return None
    while start != -1:
        # “可爱”已有独立词条，拆出的“爱”会绕开“不可爱”的否定。
        inside_cute = cue.startswith("爱") and start > 0 and text[start - 1] == "可"
        if not inside_cute and not _is_negated(text, start):
            return start
        start = text.find(cue, start + 1)
    return None
