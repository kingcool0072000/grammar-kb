import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  WEEKLY_BUDGET_MIN,
  buildDailyCandidates,
  defaultDailyTarget,
  estimateItemMinutes,
  estimateWeeklyPlanMinutes,
  isWeekendIso,
  itemHref,
  pickWeekdayPoolStep,
  presetsForDate,
  suggestDailyPick,
} from '../src/views/taskBudget.js'

test('工作日默认 20 分钟，周末默认 45 分钟', () => {
  assert.equal(isWeekendIso('2026-12-07'), false) // 周一
  assert.equal(defaultDailyTarget('2026-12-07'), 20)
  assert.deepEqual(presetsForDate('2026-12-07'), [15, 20, 30])

  assert.equal(isWeekendIso('2026-12-12'), true) // 周六
  assert.equal(isWeekendIso('2026-12-13'), true) // 周日
  assert.equal(defaultDailyTarget('2026-12-12'), 45)
  assert.deepEqual(presetsForDate('2026-12-12'), [20, 45, 90])
})

test('单项耗时与跳转链接映射准确', () => {
  assert.equal(estimateItemMinutes({ type: 'micro' }), 5)
  assert.equal(estimateItemMinutes({ type: 'micro_listen' }), 6)
  assert.equal(estimateItemMinutes({ type: 'uoe_drill' }), 8)
  assert.equal(estimateItemMinutes({ type: 'nonfiction' }), 12)
  assert.equal(estimateItemMinutes({ type: 'fce' }), 20)
  assert.equal(estimateItemMinutes({ type: 'lecture' }), 25)
  assert.equal(estimateItemMinutes({ type: 'boost', boost: { kind: 'retell' } }), 6)
  assert.equal(estimateItemMinutes({ type: 'boost', boost: { kind: 'memory' } }), 4)

  assert.equal(itemHref({ type: 'micro_listen' }), '#/microListen')
  assert.equal(itemHref({ type: 'micro_listen', clip_id: 't1_p1_q1' }), '#/microListen?id=t1_p1_q1')
  assert.equal(itemHref({ type: 'micro_listen', key: 'ml:t1_p1_q2' }), '#/microListen?id=t1_p1_q2')
  assert.equal(itemHref({ type: 'uoe_drill' }), '#/uoeDrill')
  assert.equal(itemHref({ type: 'uoe_drill', set_id: 'col-01' }), '#/uoeDrill?id=col-01')
  assert.equal(itemHref({ type: 'nonfiction' }), '#/nonfiction')
  assert.equal(itemHref({ type: 'nonfiction', article_id: 'nf-w1-02' }), '#/nonfiction?id=nf-w1-02')
  assert.equal(itemHref({ type: 'nonfiction', key: 'nf:nf-w5-01' }), '#/nonfiction?id=nf-w5-01')
  assert.equal(itemHref({ type: 'video', video_id: 'abc123' }), '#/videoStudy?vid=abc123')
  assert.equal(itemHref({ type: 'nce2', lesson_id: 19 }), '#/nce2?lid=19')
  assert.equal(itemHref({ type: 'nce2', key: 'nce2:21' }), '#/nce2?lid=21')
  assert.equal(itemHref({ type: 'lecture' }), '#/topics')
})

test('工作日防堆积推进项：工作日自动选最短待办周池专项，周末或已做则不催', () => {
  const pool = [
    { key: 'nf:nf-w1-01', type: 'nonfiction', text: 'Non-Fiction《Trees》', done: false },
    { key: 'ml:t1_p1_q1', type: 'micro_listen', text: '微精听 Q1', done: false },
  ]
  // 周二（工作日）且今日未做任何周池专项 → 选 6 分钟的微精听并带深链
  const step = pickWeekdayPoolStep(pool, '2026-12-08', [])
  assert.equal(step.done, false)
  assert.equal(step.countLeft, 2)
  assert.equal(step.item.key, 'ml:t1_p1_q1')
  assert.equal(step.item.href, '#/microListen?id=t1_p1_q1')

  // 今日已完成 1 项结构化任务 → 今日推进达成
  const stepDone = pickWeekdayPoolStep(pool, '2026-12-08', [
    { key: 'nce2:19', type: 'nce2', done: true },
  ])
  assert.equal(stepDone.done, true)

  // 周六不触发工作日推进格
  assert.equal(pickWeekdayPoolStep(pool, '2026-12-12', []), null)
})

test('今日自选推荐：优先当日必清与短任务，不强塞课余泛读，凑齐约 20 分钟', () => {
  const candidates = buildDailyCandidates({
    loop: {
      recite: { due: 16, overdue: 4, clear: false },
      micro: { slot: true, done: false, answered: 0, total: 3 },
    },
    weekPool: [
      { key: 'reading:1', type: 'reading', text: '泛读 Percy Jackson', done: false },
      { key: 'ml:t1p1q1', type: 'micro_listen', text: '听力微精听 · T1 P1 Q1', done: false },
      { key: 'nf:nf-1', type: 'nonfiction', text: 'Non-Fiction《Robots》', done: false },
      { key: 'lecture:32', type: 'lecture', text: '第32讲 学+测', done: false },
    ],
  })

  const keys = suggestDailyPick(candidates, 20)
  assert.ok(keys.includes('daily:vocab_review'))
  assert.ok(keys.includes('daily:micro'))
  assert.ok(keys.includes('ml:t1p1q1'))
  assert.equal(keys.includes('reading:1'), false)
  assert.equal(keys.includes('lecture:32'), false)

  const pickedMin = keys.reduce((s, k) => s + candidates.find((c) => c.key === k).minutes, 0)
  assert.ok(pickedMin >= 15 && pickedMin <= 25, `pickedMin=${pickedMin}`)
})

test('仅剩大任务时保底选中 1 项，保留已完成 fixedKeys', () => {
  const candidates = buildDailyCandidates({
    weekPool: [
      { key: 'ml:done', type: 'micro_listen', text: '已完成微精听', done: true },
      { key: 'lecture:32', type: 'lecture', text: '第32讲 学+测', done: false },
    ],
  })
  const keys = suggestDailyPick(candidates, 15, { fixedKeys: ['ml:done'] })
  assert.deepEqual(keys, ['ml:done'])

  const fresh = suggestDailyPick([
    { key: 'lecture:32', type: 'lecture', text: '第32讲', minutes: 25, done: false },
  ], 15)
  assert.deepEqual(fresh, ['lecture:32'])
})

test('提升档每天最多自动推荐 1 个，且优先搭配不同板块不扎堆', () => {
  const candidates = buildDailyCandidates({
    weekPool: [
      { key: 'boost:m1', type: 'boost', text: '口诀卡 1', done: false, boost: { kind: 'memory', configured: true } },
      { key: 'boost:m2', type: 'boost', text: '口诀卡 2', done: false, boost: { kind: 'memory', configured: true } },
      { key: 'boost:m3', type: 'boost', text: '口诀卡 3', done: false, boost: { kind: 'memory', configured: true } },
      { key: 'boost:m4', type: 'boost', text: '口诀卡 4', done: false, boost: { kind: 'memory', configured: true } },
      { key: 'nce2:19', type: 'nce2', text: '听力跟读《L19》', done: false },
      { key: 'nce2:20', type: 'nce2', text: '听力跟读《L20》', done: false },
      { key: 'nf:1', type: 'nonfiction', text: 'Non-Fiction《A》', done: false },
    ],
  })
  const keys = suggestDailyPick(candidates, 20)
  const boostCount = keys.filter((k) => k.startsWith('boost:')).length
  assert.equal(boostCount, 1)
  assert.ok(keys.includes('nce2:19'))
  assert.equal(keys.includes('nce2:20'), false)
  assert.ok(keys.includes('nf:1'))

  // 即使只剩提升档，也只自动推荐 1 个，不堆在一起
  const onlyBoost = candidates.filter((c) => c.type === 'boost')
  assert.equal(suggestDailyPick(onlyBoost, 20).length, 1)
})

test('教师周耗时预算条：区分结构化耗时与课余泛读，超过 190 分钟预警', () => {
  const light = estimateWeeklyPlanMinutes({
    micro: 1,
    vocab_goal: 100,
    vocab_new: 100,
    micro_listen_ids: ['c1', 'c2', 'c3'],
    uoe_drill_ids: ['u1', 'u2'],
    nonfiction_ids: ['n1', 'n2'],
    nce2_units: [{ lessons: [1, 2], task_mode: 'shadow' }],
    fce: ['Test 1 · RUE P5'],
    reading: { '1': [20, 21, 22] },
  }, 100)
  assert.equal(light.budgetMin, WEEKLY_BUDGET_MIN)
  assert.equal(light.overBudget, false)
  assert.ok(light.readingMin > 0)

  const heavy = estimateWeeklyPlanMinutes({
    micro: 1,
    vocab_goal: 140,
    vocab_new: 140,
    lectures: [32, 33],
    hw_papers: [32],
    nce2_units: [{ lessons: [1, 2, 3, 4, 5], task_mode: 'shadow' }],
    nonfiction_ids: ['n1', 'n2', 'n3'],
    fce: ['Test 1 · RUE P5', 'Test 1 · RUE P6'],
    video_units: [{ vids: ['v1', 'v2'] }],
  }, 140)
  assert.equal(heavy.overBudget, true)
  assert.ok(heavy.structuredMin > WEEKLY_BUDGET_MIN)
})
