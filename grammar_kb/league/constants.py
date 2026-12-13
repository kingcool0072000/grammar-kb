"""周排行榜与周排位赛常量、默认虚拟同学与表结构。"""
from __future__ import annotations

# 周总分结构：平时作业 600（模块等权 520 + 全清满贯奖 80）+ 周排位赛 400 = 1000
HOMEWORK_MODULES_MAX = 520
ALL_CLEAR_BONUS = 80
EXAM_MAX = 400

DIFFICULTY_MULT = {
    "gentle": 0.88,
    "standard": 1.00,
    "hard": 1.10,
}

DEFAULT_START_WEEK = "2026-11-30"

DEFAULT_BOTS = [
    {
        "id": "bot_lucas",
        "name": "林子轩",
        "en": "Lucas",
        "grade": "6年级",
        "avatar": "",
        "hw_rate": 0.96,
        "all_clear_p": 0.80,
        "exam_range": [88, 96],
        "pace": "steady",
        "exam_day": 5,
        "exam_hour": 10.5,
    },
    {
        "id": "bot_chloe",
        "name": "陈诺",
        "en": "Chloe",
        "grade": "6年级",
        "avatar": "",
        "hw_rate": 0.89,
        "all_clear_p": 0.55,
        "exam_range": [84, 92],
        "pace": "vocab_fast",
        "exam_day": 5,
        "exam_hour": 19.5,
    },
    {
        "id": "bot_ethan",
        "name": "周一航",
        "en": "Ethan",
        "grade": "5年级",
        "avatar": "",
        "hw_rate": 0.84,
        "all_clear_p": 0.40,
        "exam_range": [86, 95],
        "pace": "grammar_strong",
        "exam_day": 6,
        "exam_hour": 15.0,
    },
    {
        "id": "bot_mia",
        "name": "许知夏",
        "en": "Mia",
        "grade": "5年级",
        "avatar": "",
        "hw_rate": 0.72,
        "all_clear_p": 0.25,
        "exam_range": [76, 86],
        "pace": "weekend_rush",
        "exam_day": 6,
        "exam_hour": 18.5,
    },
    {
        "id": "bot_leo",
        "name": "陆宇辰",
        "en": "Leo",
        "grade": "5年级",
        "avatar": "",
        "hw_rate": 0.68,
        "all_clear_p": 0.12,
        "exam_range": [68, 80],
        "pace": "catching_up",
        "exam_day": 6,
        "exam_hour": 20.5,
    },
]

SCHEMA = """
CREATE TABLE IF NOT EXISTS league_config (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS league_exam_attempts (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    user           TEXT NOT NULL,
    week_start     TEXT NOT NULL,
    questions_json TEXT NOT NULL DEFAULT '[]',
    answers_json   TEXT NOT NULL DEFAULT '{}',
    score          INTEGER,
    correct_n      INTEGER DEFAULT 0,
    total_n        INTEGER DEFAULT 0,
    duration_sec   INTEGER DEFAULT 0,
    started_at     TEXT,
    submitted_at   TEXT,
    UNIQUE(user, week_start)
);
CREATE TABLE IF NOT EXISTS league_week_snapshots (
    week_start   TEXT NOT NULL,
    user         TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    finalized_at TEXT NOT NULL,
    PRIMARY KEY(week_start, user)
);
CREATE TABLE IF NOT EXISTS league_week_schedules (
    week_start   TEXT NOT NULL,
    user         TEXT NOT NULL,
    seed         INTEGER NOT NULL DEFAULT 0,
    plan_json    TEXT NOT NULL,
    created_at   TEXT NOT NULL,
    PRIMARY KEY(week_start, user)
);
"""

