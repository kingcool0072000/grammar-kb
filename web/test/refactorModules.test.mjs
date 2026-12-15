import assert from 'node:assert/strict'
import { test } from 'node:test'
import { buildQuiz, makeQuestion, spellHintFor } from '../src/views/recite/engine.js'
import { isSpellMatch, spellDiffHtml } from '../src/views/recite/cards.js'
import {
  hasPlanItems,
  renderSkillMixHtml,
  renderPreviewDaysHtml,
} from '../src/views/planEditor/templates.js'
import { PLAN_ADD_TYPES, appendPlanItem, removePlanItem } from '../src/views/planAdd.js'
import { itemHref, estimateWeeklyPlanMinutes } from '../src/views/taskBudget.js'

test('复习题型配额：conquer 模式精确按 40% 翻面 / 50% 补全 / 10% 整词，优先抽最顽固词', () => {
  const pool = Array.from({ length: 10 }, (_, i) => ({
    word: `word${String.fromCharCode(97 + i)}`,
    gloss: `释义${i}`,
    wrong_count: i === 0 ? 5 : 1,
    stage: i === 0 ? 3 : 0,
  }))
  const quiz = buildQuiz(pool, 10, 'conquer')
  assert.equal(quiz.length, 10)
  const spells = quiz.filter((q) => q.type === 'spell')
  const clozes = quiz.filter((q) => q.type === 'cloze')
  const flips = quiz.filter((q) => q.type === 'zh2en' || q.type === 'en2zh')
  assert.equal(spells.length, 1) // 10% 整词
  assert.equal(clozes.length, 5) // 50% 补全
  assert.equal(flips.length, 4) // 40% 翻面
  // 10% 整词配额优先给最顽固词
  assert.equal(spells[0].answer, 'worda')
  assert.match(spells[0].spellHint, /^w _ _ _ _（共 5 字母）$/)

  // 错词重现不强制整词拼写，避免拼错一字母死循环
  const retryWord = { word: 'curious', gloss: '好奇的', wrong_count: 3, stage: 2 }
  for (let i = 0; i < 20; i++) {
    const rq = makeQuestion(retryWord, { mode: 'conquer', isRetry: true })
    assert.notEqual(rq.type, 'spell')
    assert.ok(rq.type === 'cloze' || rq.type === 'zh2en')
  }

  // 普通新学翻面模式不触发 spell 门禁（50% 补全 + 50% 翻面）
  const flipQuiz = buildQuiz(pool, 10, 'flip')
  assert.equal(flipQuiz.filter((q) => q.type === 'spell').length, 0)
  assert.equal(flipQuiz.filter((q) => q.type === 'cloze').length, 5)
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
