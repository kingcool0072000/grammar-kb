"""FCE 真题自动判分与 OCR 答案清洗测试。"""
from __future__ import annotations

from grammar_kb.fce_query import clean_ocr_answer_key, grade_answer, grade_answer_detail


def test_clean_ocr_transform_keys_preserves_pronoun_i():
    assert clean_ocr_answer_key(
        "transform", "GET the brakes I checked OR GET a l brake check"
    ) == "GET the brakes | checked OR GET a | brake check"
    assert clean_ocr_answer_key(
        "transform", "lent me l her car UNTIL"
    ) == "lent me | her car UNTIL"
    assert clean_ocr_answer_key(
        "transform", "would have / would've / 'd have been / arrived I on / in TIME"
    ) == "would have / would've / 'd have been / arrived | on / in TIME"
    assert clean_ocr_answer_key(
        "transform", "WISH I had / 'd / paid (more) OR WISH I had / 'd | been paying"
    ) == "WISH I had / 'd | paid (more) OR WISH I had / 'd | been paying"
    assert clean_ocr_answer_key(
        "transform", "WISH I'd / I had / I could have / I could've I seen"
    ) == "WISH I'd / I had / I could have / I could've | seen"
    assert clean_ocr_answer_key(
        "transform", "I would / I'd l have CAUGHT OR I would've I CAUGHT"
    ) == "I would / I'd | have CAUGHT OR I would've | CAUGHT"
    # 真代词 I 不被误伤
    assert clean_ocr_answer_key("transform", "time | I GOT to the") == "time | I GOT to the"


def test_part2_part3_gapfill_optional_parens_and_slashes():
    # Part 3 括号复数可选：单复数均算对
    assert grade_answer("wordFormation", "recording(s)", "recording") is True
    assert grade_answer("wordFormation", "recording(s)", "recordings") is True
    assert grade_answer("wordFormation", "recording(s)", "recorded") is False

    # Listening Part 2 括号可选词与括号内斜杠
    assert grade_answer("gapFill", "(tour) guide", "guide") is True
    assert grade_answer("gapFill", "(tour) guide", "tour guide") is True
    assert grade_answer("gapFill", "steam (power)", "steam") is True
    assert grade_answer("gapFill", "steam (power)", "steam power") is True
    assert grade_answer("gapFill", "black(-)back(s) / blackback(s)", "black-back") is True
    assert grade_answer("gapFill", "lecturer at (a/the) university", "lecturer at university") is True
    assert grade_answer("gapFill", "lecturer at (a/the) university", "lecturer at a university") is True
    assert grade_answer("gapFill", "lecturer at (a/the) university", "lecturer at the university") is True


def test_part4_transform_full_vs_partial_credit():
    # 多斜杠组合展开：以前拼接后相似度仅 0.70 被误判错，现在满分通过
    key_q27 = "would have / would've / 'd have been / arrived I on / in TIME"
    assert grade_answer("transform", key_q27, "would have arrived on time") is True
    assert grade_answer("transform", key_q27, "would've been in time") is True
    assert grade_answer("transform", key_q27, "'d have arrived on time") is True

    # OCR 修复后，全对得 2/2 分，只对半句得 1/2 分且 correct=False（不再半句冒充全对）
    key_q25 = "GET the brakes I checked OR GET a l brake check"
    full = grade_answer_detail("transform", key_q25, "get the brakes checked")
    assert full["correct"] is True and full["points"] == 2 and full["max_points"] == 2
    full2 = grade_answer_detail("transform", key_q25, "get a brake check")
    assert full2["correct"] is True and full2["points"] == 2

    half = grade_answer_detail(
        "transform",
        "from Nicky | NOBODY has put / written OR from Nicky | NOBODY (else) put / wrote",
        "from Nicky nobody has write",
    )
    assert half["correct"] is False
    assert half["points"] == 1 and half["max_points"] == 2

    full_opt = grade_answer_detail(
        "transform",
        "from Nicky | NOBODY has put / written OR from Nicky | NOBODY (else) put / wrote",
        "from Nicky nobody put",
    )
    assert full_opt["correct"] is True and full_opt["points"] == 2
