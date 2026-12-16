"""Unified Chinese post-processing pipeline powered by audited CapsWriter-Offline core.

Stages (100% offline, deterministic, <2ms typical):
1. Strip any SenseVoice metadata tokens (<|zh|>, <|NEUTRAL|>, <|Speech|>, etc.)
2. Traditional -> Simplified Chinese normalization (OpenCC, Apache-2.0)
3. Idiom-aware Chinese Inverse Text Normalization (chinese_itn)
4. Exact regex rules (RuleCorrector)
5. Phoneme/Pinyin two-stage RAG hotword correction (PhonemeCorrector)
   -> Also extracts medium-confidence `similar_hotwords` hints for optional LLM polishing
6. Offline oral filler & stutter cleaner (0-cost Typeless-lite cleanup even without LLM)
7. Chinese-English spacing & fragmented-letter merging (adjust_space)
8. Optional chat-friendly trailing period trim (`strip_trailing_period`)
"""

from __future__ import annotations

from dataclasses import dataclass, field
import re

from .chinese_core import (
    PhonemeCorrector,
    RuleCorrector,
    adjust_space,
    chinese_to_num,
    zh_convert,
)

_SENSEVOICE_TAG_RE = re.compile(r"<\|[^|>]+\|>")
_MULTISPACE_RE = re.compile(r"[ \t]{2,}")

# Pure hesitation fillers bounded by sentence start or punctuation (preserves meaningful phrases)
_LEADING_FILLER_RE = re.compile(
    r"^(?:(?:呃|额|嗯|啊|噢|哦|那个|就是说|然后呢|怎么说呢)[，,、。\s]*)+"
)
_MID_HESITATION_RE = re.compile(
    r"([，,。！？；;、\s])(?:呃|额|嗯|啊|噢|哦|就是说|怎么说呢|然后呢)(?=[，,。！？；;、\s])"
)
# Inline hesitation fillers sandwiched between Chinese characters (e.g. "顿时就嗯就把他" -> "顿时就就把他")
# Guards rare legitimate words like "打呃/呃逆", "啊哈/啊呀/啊啊/啊哟", and dialogue inside quotes.
_INLINE_HESITATION_RE = re.compile(
    r"(?<=[\u4e00-\u9fa5])(?:(?<!打)呃(?!逆)|嗯)(?=[\u4e00-\u9fa5])"
)
_INLINE_A_FILLER_RE = re.compile(
    r"(?<=[\u4e00-\u9fa5]{2})啊(?=(?:[\u4e00-\u9fa5](?!哈|呀|哟|哦|喔|啊)|[，,。；;]))"
)
# Trailing oral filler "啊" right before comma/period/semicolon (preserves exclamations "天啊！" and questions "是啊？")
_PRE_PUNC_A_RE = re.compile(
    r"(?<=[\u4e00-\u9fa5]{2})啊(?=[，,。；;])"
)
# Classic Chinese oral stutters (safe whitelist so natural reduplications like 看看/想想/试试 stay intact!)
_STUTTER_SINGLE_RE = re.compile(r"(我|你|他|她|它|这|那|就|把|被|在|是|有|会|要|能|的)\1{1,3}")
_STUTTER_PHRASE_RE = re.compile(r"(那个|就是|然后|因为|所以|但是|如果|其实|可能|觉得|应该)\1+")
_DUP_PUNC_RE = re.compile(r"([，,。！？；;、])\1+")
_BAD_LEADING_PUNC_RE = re.compile(r"^[，,、；;。]+")
_COMMA_BEFORE_END_RE = re.compile(r"[，,、]([。！？?!])")


def clean_oral_fillers_offline(text: str) -> str:
    """Conservatively strip pure Chinese oral fillers and stutters without altering intent."""
    if not text:
        return ""
    s = text.strip()
    # Keep tiny intentional interjections untouched (e.g. user literally said "嗯" or "好的" or "天啊！")
    if len(s) <= 4:
        return s

    candidate = _LEADING_FILLER_RE.sub("", s)
    candidate = _MID_HESITATION_RE.sub(r"\1", candidate)
    candidate = _INLINE_HESITATION_RE.sub("", candidate)
    # Only strip inline/pre-comma "啊" outside quoted dialogue so character voices aren't flattened
    if "“" not in candidate and '"' not in candidate:
        candidate = _PRE_PUNC_A_RE.sub("", candidate)
        candidate = _INLINE_A_FILLER_RE.sub("", candidate)
    candidate = _STUTTER_PHRASE_RE.sub(r"\1", candidate)
    candidate = _STUTTER_SINGLE_RE.sub(r"\1", candidate)
    candidate = _DUP_PUNC_RE.sub(r"\1", candidate)
    candidate = _COMMA_BEFORE_END_RE.sub(r"\1", candidate)
    candidate = _BAD_LEADING_PUNC_RE.sub("", candidate).strip()
    return candidate if candidate else s


def apply_trailing_period_policy(text: str, policy: str) -> str:
    """Optionally trim stiff trailing Chinese period `。` for chat/search inputs."""
    if not text or policy == "off":
        return text
    if not text.endswith("。"):
        return text
    if policy == "always":
        return text.rstrip("。").strip()
    if policy == "single":
        body = text[:-1]
        # Only trim when it's a single-line short/medium sentence without internal sentence breaks
        if "\n" not in body and not any(ch in body for ch in ("。", "！", "？", "!", "?")):
            return body.strip()
    return text


@dataclass
class ChinesePipelineResult:
    raw_cleaned: str
    text: str
    matched_hotwords: list[tuple[str, str, float]] = field(default_factory=list)
    similar_hotwords: list[str] = field(default_factory=list)


class ChineseTextPipeline:
    """Thread-safe offline Chinese text normalization & phoneme hotword engine."""

    def __init__(
        self,
        *,
        hotword_threshold: float = 0.85,
        similar_threshold: float = 0.65,
        convert_to_simplified: bool = True,
        enable_chinese_itn: bool = True,
        enable_zh_en_spacing: bool = True,
        enable_phoneme_hotwords: bool = True,
        enable_local_filler_cleanup: bool = True,
        strip_trailing_period: str = "single",
    ) -> None:
        self.convert_to_simplified = convert_to_simplified
        self.enable_chinese_itn = enable_chinese_itn
        self.enable_zh_en_spacing = enable_zh_en_spacing
        self.enable_phoneme_hotwords = enable_phoneme_hotwords
        self.enable_local_filler_cleanup = enable_local_filler_cleanup
        self.strip_trailing_period = strip_trailing_period
        self.phoneme_corrector = PhonemeCorrector(
            threshold=hotword_threshold,
            similar_threshold=similar_threshold,
        )
        self.rule_corrector = RuleCorrector()
        self._hotword_terms: list[str] = []

    def update_hotwords(self, hotword_text: str) -> int:
        """Reload phoneme hotwords from text (CapsWriter format)."""
        terms: list[str] = []
        for raw_line in (hotword_text or "").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            head = line.split("~~~", 1)[0]
            first = head.split("|", 1)[0].strip()
            if first:
                terms.append(first)
        self._hotword_terms = terms
        return self.phoneme_corrector.update_hotwords(hotword_text or "")

    def update_rules(self, rule_text: str) -> int:
        """Reload regex rules from text."""
        return self.rule_corrector.update_rules(rule_text or "")

    def get_all_hotword_terms(self) -> list[str]:
        return list(self._hotword_terms)

    @staticmethod
    def strip_sensevoice_tags(text: str) -> str:
        if not text:
            return ""
        cleaned = _SENSEVOICE_TAG_RE.sub("", text)
        cleaned = _MULTISPACE_RE.sub(" ", cleaned)
        return cleaned.strip()

    def process(self, raw_text: str, *, for_llm: bool = False) -> ChinesePipelineResult:
        cleaned = self.strip_sensevoice_tags(raw_text)
        if not cleaned:
            return ChinesePipelineResult(raw_cleaned="", text="")

        text = cleaned

        if self.convert_to_simplified:
            text = zh_convert(text, "zh-hans")

        if self.enable_chinese_itn:
            text = chinese_to_num(text)

        text = self.rule_corrector.substitute(text)

        matched: list[tuple[str, str, float]] = []
        similars: list[str] = []
        if self.enable_phoneme_hotwords and self.phoneme_corrector.hotwords:
            corr = self.phoneme_corrector.correct(text, k=12)
            text = corr.text
            matched = list(corr.matches)
            seen: set[str] = set()
            for _, hw, _ in corr.similars:
                if hw not in seen:
                    seen.add(hw)
                    similars.append(hw)

        # When handing off to an LLM polisher, keep raw phrasing intact for self-correction reasoning;
        # in pure local mode, apply our deterministic filler & stutter cleaner.
        if self.enable_local_filler_cleanup and not for_llm:
            text = clean_oral_fillers_offline(text)

        if self.enable_zh_en_spacing:
            text = adjust_space(text)

        if not for_llm:
            text = apply_trailing_period_policy(text, self.strip_trailing_period)

        text = text.strip()
        return ChinesePipelineResult(
            raw_cleaned=cleaned,
            text=text,
            matched_hotwords=matched,
            similar_hotwords=similars,
        )
