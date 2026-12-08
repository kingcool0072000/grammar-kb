"""Tests for FCE 口写 · 思维表达 (FceThinkStore)."""
from __future__ import annotations

import base64
import pytest

from grammar_kb.fce_think import FceThinkStore, count_words


def test_seed_and_per_student_access_gating(tmp_path):
    store = FceThinkStore(str(tmp_path / "fce.db"))

    # Default student has no access
    assert store.get_access("malin")["enabled"] is False
    with pytest.raises(PermissionError):
        store.list_items("malin", role="student")

    # Teacher sees all 20 seeded items across Lv.1–Lv.5
    t_res = store.list_items("teacher", role="teacher")
    assert t_res["total"] == 20
    levels = {x["level"] for x in t_res["items"]}
    assert levels == {1, 2, 3, 4, 5}

    # Enable malin up to Lv.2
    store.set_access("malin", enabled=True, max_level=2)
    s_res = store.list_items("malin", role="student")
    assert s_res["total"] == 8
    assert all(x["level"] <= 2 for x in s_res["items"])

    # Lv.3 item is blocked for malin
    lv3_id = next(x["id"] for x in t_res["items"] if x["level"] == 3)
    with pytest.raises(PermissionError):
        store.get_item("malin", lv3_id, role="student")


def test_speak_and_essay_independent_submit_and_grading_diagnosis(tmp_path):
    store = FceThinkStore(str(tmp_path / "fce.db"))
    store.set_access("malin", enabled=True, max_level=1)
    items = store.list_items("malin", role="student")["items"]
    assert len(items) == 4

    audio_b64 = base64.b64encode(b"fake-mp3-bytes").decode()
    for idx in range(3):
        it_id = items[idx]["id"]
        sub1 = store.submit_speak(
            "malin", it_id,
            audio_b64=audio_b64, mime="audio/mpeg", duration_sec=35,
            hint_tier=1, idea_notes="idea 1 + example",
        )
        assert sub1["has_audio"] is True
        assert sub1["has_essay"] is False

        sub2 = store.submit_essay(
            "malin", it_id,
            essay_text="I prefer spending my weekend outdoors with friends because riding bikes helps me relax.",
            hint_tier=0, idea_notes="",
        )
        assert sub2["id"] == sub1["id"]
        assert sub2["has_audio"] is True
        assert sub2["has_essay"] is True
        assert sub2["essay_words"] == count_words(sub2["essay_text"])
        assert sub2["hint_tier"] == 1  # preserves max tier opened
        assert sub2["idea_notes"] == "idea 1 + example"

        # Audio retrieval ownership check
        raw, mime = store.get_audio(sub2["id"], "malin", role="student")
        assert raw == b"fake-mp3-bytes"
        assert mime == "audio/mpeg"
        with pytest.raises(PermissionError):
            store.get_audio(sub2["id"], "other", role="student")

        # Teacher grades
        graded = store.grade_submission(
            sub2["id"],
            speak_score=8.5, write_score=8.0,
            think_tag="clear", expr_tag="solid",
            rewrite_note="Riding bikes in the park helps me unwind.",
            comment="例子很具体！",
        )
        assert graded["speak_score"] == 8.5
        assert graded["write_score"] == 8.0
        assert graded["graded_at"]

    # After 3 solid items at Lv.1, diagnosis suggests promotion to Lv.2
    diag = store.student_diagnosis("malin")
    assert diag["total_graded"] == 3
    assert diag["passed_at_max_level"] == 3
    assert diag["ready_promote"] is True
    assert "Lv.2" in diag["next_level_name"]
