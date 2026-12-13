import assert from 'node:assert/strict'
import { test } from 'node:test'
import { makeQuestion, spellHintFor } from '../src/views/recite/engine.js'
import { isSpellMatch, spellDiffHtml } from '../src/views/recite/cards.js'
import {
  hasPlanItems,
  renderSkillMixHtml,
  renderPreviewDaysHtml,
} from '../src/views/planEditor/templates.js'
import { PLAN_ADD_TYPES, appendPlanItem, removePlanItem } from '../src/views/planAdd.js'
import { itemHref, estimateWeeklyPlanMinutes } from '../src/views/taskBudget.js'

test('顽固词拼写门禁：conquer 模式下 wrong_count>=2 / stage>=2 / 重试必考键盘真拼写', () => {
  const stubborn = { word: 'achieve', gloss: '达到；实现', wrong_count: 2, stage: 0 }
  for (let i = 0; i < 10; i++) {
    const q = makeQuestion(stubborn, { mode: 'conquer' })
    assert.equal(q.type, 'spell')
    assert.equal(q.answer, 'achieve')
    assert.match(q.spellHint, /^a _ _ _ _ _ _（共 7 字母）$/)
  }

  const highStage = { word: 'environment', gloss: '环境', wrong_count: 1, stage: 2 }
  assert.equal(makeQuestion(highStage, { mode: 'conquer' }).type, 'spell')

  const retryWord = { word: 'curious', gloss: '好奇的', wrong_count: 1, stage: 0 }
  assert.equal(makeQuestion(retryWord, { mode: 'conquer', isRetry: true }).type, 'spell')

  // 普通新学翻面模式不触发 spell 门禁
  for (let i = 0; i < 10; i++) {
    assert.notEqual(makeQuestion(stubborn, { mode: 'flip' }).type, 'spell')
  }
})

test('顽固词拼写门禁：大小写不敏感、兼容英美双拼并输出逐字母 diff', () => {
  assert.equal(spellHintFor('ice-cream'), 'i _ _ - _ _ _ _ _（共 8 字母）')
  const entry = { word: 'color', special_spellings: ['colour'] }
  assert.equal(isSpellMatch(entry, 'color', 'Color '), true)
  assert.equal(isSpellMatch(entry, 'color', 'COLOUR'), true)
  assert.equal(isSpellMatch(entry, 'color', 'coler'), false)
  assert.equal(isSpellMatch(entry, 'color', '   '), false)

  const diff = spellDiffHtml('achieve', 'acheiv')
  assert.match(diff, /diff-ch wrong/)
  assert.match(diff, /diff-ch missing/)
})

test('排课编辑器模板模块：hasPlanItems / 听说读写比例与预算 / 七天预览渲染', () => {
  assert.equal(hasPlanItems({}), false)
  assert.equal(hasPlanItems({ micro: true }), true)
  assert.equal(hasPlanItems({ nonfiction_ids: ['nf_1'] }), true)

  const mixHtml = renderSkillMixHtml(
    [
      { type: 'micro_listen' },
      { type: 'nce2' },
      { type: 'nonfiction' },
      { type: 'micro' },
    ],
    { micro: true, nonfiction_ids: ['nf_1'], micro_listen_ids: ['ml_1'], nce2_units: [{ lessons: [1] }] },
    40,
  )
  assert.match(mixHtml, /本周听说读写比例/)
  assert.match(mixHtml, /结构化预计耗时/)

  const pvHtml = renderPreviewDaysHtml([
    { future: false, tasks: [{ text: '微练习 3 题' }] },
    { future: true, tasks: [] },
  ])
  assert.match(pvHtml, /周一/)
  assert.match(pvHtml, /微练习 3 题/)
  assert.match(pvHtml, /这天没有摊到任务/)
})

test('FCE 口写 · 思维表达可加入/移除周计划、计入预算并生成深链', () => {
  assert.ok(PLAN_ADD_TYPES.some((t) => t.id === 'fce_think'))
  let tasks = appendPlanItem({}, { type: 'fce_think', item_id: 'think-l1-01' })
  assert.deepEqual(tasks.think_ids, ['think-l1-01'])
  assert.equal(hasPlanItems(tasks), true)
  assert.equal(itemHref({ type: 'fce_think', key: 'think:think-l1-01', item_id: 'think-l1-01' }), '#/fceThink?id=think-l1-01')
  assert.equal(estimateWeeklyPlanMinutes(tasks, 0).structuredMin, 12)
  tasks = removePlanItem(tasks, { type: 'fce_think', item_id: 'think-l1-01' })
  assert.equal(tasks.think_ids, undefined)
  assert.equal(hasPlanItems(tasks), false)
})
