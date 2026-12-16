"""Audited Chinese NLP core derived from HaujetZhao/CapsWriter-Offline (MIT License).

Contains pure offline phoneme hotword matching, regex rule substitution,
idiom-aware Chinese ITN, Chinese-English spacing, and Apache-2.0 OpenCC
Traditional-to-Simplified conversion. Zero networking, zero subprocesses, zero dynamic imports.
"""

from __future__ import annotations

import logging
import threading

from opencc import OpenCC

logger = logging.getLogger("voice_typist.chinese_core")

from .format_tools import adjust_space
from .hot_phoneme import CorrectionResult, PhonemeCorrector
from .hot_rule import RuleCorrector
from .chinese_itn import chinese_to_num

_OPENCC_LOCK = threading.Lock()
_OPENCC_T2S: OpenCC | None = None


def zh_convert(text: str, locale: str = "zh-cn") -> str:
    """Convert Traditional Chinese to Simplified Chinese using Apache-2.0 OpenCC."""
    if not text:
        return text
    if locale.lower() not in ("zh-cn", "zh-hans", "zh-sg"):
        return text
    global _OPENCC_T2S
    if _OPENCC_T2S is None:
        with _OPENCC_LOCK:
            if _OPENCC_T2S is None:
                _OPENCC_T2S = OpenCC("t2s")
    return _OPENCC_T2S.convert(text)


__all__ = [
    "logger",
    "PhonemeCorrector",
    "CorrectionResult",
    "RuleCorrector",
    "adjust_space",
    "chinese_to_num",
    "zh_convert",
]
