"""Tests for audited CapsWriter Chinese core + unified text pipeline."""

from voice_typist.config import DEFAULT_HOT_RULES_TEXT, DEFAULT_HOTWORDS_TEXT
from voice_typist.text_pipeline import (
    ChineseTextPipeline,
    apply_trailing_period_policy,
    clean_oral_fillers_offline,
)


def test_phoneme_hotwords_and_aliases():
    pipe = ChineseTextPipeline(hotword_threshold=0.80, similar_threshold=0.60)
    count = pipe.update_hotwords(DEFAULT_HOTWORDS_TEXT)
    assert count >= 15
    pipe.update_rules(DEFAULT_HOT_RULES_TEXT)

    # Real misrecognitions from the user's own speech!
    res1 = pipe.process("电话不上面有现成的吗？")
    assert "GitHub" in res1.text

    res2 = pipe.process("生匣模块是不是有一个语音书法转文字的？")
    assert "语音输入法" in res2.text
    assert "千面声匣" in res2.text

    res3 = pipe.process("参考Tabbles做一个类似的软件")
    assert "Typeless" in res3.text

    # Gemini real misrecognitions ("专门来" / "专门奶") + normal phrase blacklist protection
    res4 = pipe.process("我们不是有个专门来的API吗")
    assert "Gemini" in res4.text
    res5 = pipe.process("专门奶又识别错了")
    assert "Gemini" in res5.text
    res6 = pipe.process("我明天专门来看你")
    assert "专门来" in res6.text
    assert "Gemini" not in res6.text


def test_pinyin_fuzzy_correction_and_blacklist():
    pipe = ChineseTextPipeline(hotword_threshold=0.80, similar_threshold=0.60)
    pipe.update_hotwords(
        """
千面人生
千面声匣 | 生匣 ~~~ 龙虾 | 鲜虾
"""
    )
    res = pipe.process("欢迎来到千面人声平台")
    assert "千面人生" in res.text

    # Blacklist prevents false replacement in unrelated context
    res_bl = pipe.process("今晚买了两斤鲜虾和生匣")
    assert "千面声匣" not in res_bl.text


def test_itn_opencc_rules_and_spacing():
    pipe = ChineseTextPipeline()
    pipe.update_rules(DEFAULT_HOT_RULES_TEXT)

    # Traditional -> Simplified + SenseVoice tags stripped
    res_trad = pipe.process("<|zh|><|NEUTRAL|>語音輸入法測試")
    assert res_trad.text == "语音输入法测试"

    # Chinese ITN converts spoken numbers while keeping idioms intact
    res_itn = pipe.process("电池容量五千毫安时，而且做事情要一心一意")
    assert "5000" in res_itn.text
    assert "mAh" in res_itn.text
    assert "一心一意" in res_itn.text

    # Fragmented English letters merge & zh-en spacing
    res_sp = pipe.process("你可以试一下F P 16和hello世界")
    assert "FP16" in res_sp.text
    assert "hello 世界" in res_sp.text


def test_offline_oral_filler_cleaner_and_trailing_period():
    # Strips hesitation fillers & stutters while preserving valid reduplications (看看/试试)
    assert clean_oral_fillers_offline("呃，那个，我我我觉得可以看看试试。") == "我觉得可以看看试试。"
    assert clean_oral_fillers_offline("嗯就是说，呃，明天下午开会。") == "明天下午开会。"
    assert clean_oral_fillers_offline("孙悟空啊一脚就踢飞出去啊，顿时就嗯就把他踢的人然麻烦。") == "孙悟空一脚就踢飞出去，顿时就把他踢的人然麻烦。"
    assert clean_oral_fillers_offline("嗯") == "嗯"  # Tiny intentional interjection kept
    assert clean_oral_fillers_offline("天啊！") == "天啊！"  # Exclamation preserved
    assert clean_oral_fillers_offline("“好啊，你来啊！”") == "“好啊，你来啊！”"  # Quoted dialogue untouched

    # Single sentence trims trailing period; multi-sentence keeps punctuation
    assert apply_trailing_period_policy("你帮我去优化一下。", "single") == "你帮我去优化一下"
    assert apply_trailing_period_policy("你帮我去优化一下。看看还有什么可以改善的。", "single") == "你帮我去优化一下。看看还有什么可以改善的。"
    assert apply_trailing_period_policy("可以吗？", "single") == "可以吗？"
    assert apply_trailing_period_policy("测试一下。", "off") == "测试一下。"
