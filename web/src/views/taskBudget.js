// 任务预计耗时估算 + 学生「今日自选清单」挑选逻辑（纯函数，师生两端共用口径）

export const WEEKLY_BUDGET_MIN = 190 // 建议周结构化上限：早 20×5 + 周末 90

export const WEEKDAY_PRESETS = [15, 20, 30]
export const WEEKEND_PRESETS = [20, 45, 90]

/** 判断 YYYY-MM-DD 是否为周六/周日（按日历日期计算，避免时区偏移）。 */
export function isWeekendIso(iso) {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(iso || ''))
  if (!m) return false
  const dt = new Date(Date.UTC(Number(m[1]), Number(m[2]) - 1, Number(m[3])))
  const wd = dt.getUTCDay()
  return wd === 0 || wd === 6
}

export function defaultDailyTarget(iso) {
  return isWeekendIso(iso) ? 45 : 20
}

export function presetsForDate(iso) {
  return isWeekendIso(iso) ? WEEKEND_PRESETS : WEEKDAY_PRESETS
}

/**
 * 估算单次学习卡片的耗时（分钟），用于学生今日自选清单与本周作业标时。
 * 注意：泛读（reading）属于零考核课余输入，单次默认 15 分钟且标记 casual=true，不挤占早间结构化预算。
 */
export function estimateItemMinutes(item) {
  if (!item || typeof item !== 'object') return 10
  const ty = String(item.type || '')
  switch (ty) {
    case 'micro': return 5
    case 'vocab_review': {
      const n = Number(item.count || 0)
      if (n > 0) return Math.max(5, Math.min(12, Math.ceil(n / 4)))
      return 8
    }
    case 'vocab': return 8
    case 'wrong_words': return 8
    case 'micro_listen': return 6
    case 'uoe_drill': return 8
    case 'fce_think': return 12
    case 'boost': return item.boost?.kind === 'retell' ? 6 : 4
    case 'nce2': return item.text && item.text.startsWith('精听') ? 6 : 8
    case 'nonfiction': return 12
    case 'video': return 15
    case 'paper': return 15
    case 'reading': return 15
    case 'fce': return 20
    case 'hw_paper': return 20
    case 'lecture': return 25
    default: return 10
  }
}

/** 从任务项提取专项 ID（优先显式字段，其次 key 前缀如 nf:xxx / ml:xxx / uoe:xxx）。 */
function extractSpecialId(item, field, prefix) {
  const explicit = item && item[field]
  if (explicit != null && String(explicit).trim()) return String(explicit).trim()
  const key = String((item && item.key) || '')
  if (prefix && key.startsWith(prefix)) {
    const rest = key.slice(prefix.length).trim()
    if (rest) return rest
  }
  return ''
}

/** 任务项对应的学生端跳转 hash（boost 走独立回调，不靠 hash）。 */
export function itemHref(item) {
  if (!item || typeof item !== 'object') return ''
  const ty = String(item.type || '')
  if (ty === 'micro' || ty === 'micro_drill') return '#/micro'
  if (ty === 'vocab' || ty === 'vocab_review' || ty === 'wrong_words' || ty === 'paper') return '#/recite'
  if (ty === 'lecture' || ty === 'hw_paper') return '#/topics'
  if (ty === 'nonfiction') {
    const aid = extractSpecialId(item, 'article_id', 'nf:')
    return aid ? `#/nonfiction?id=${encodeURIComponent(aid)}` : '#/nonfiction'
  }
  if (ty === 'micro_listen') {
    const cid = extractSpecialId(item, 'clip_id', 'ml:')
    return cid ? `#/microListen?id=${encodeURIComponent(cid)}` : '#/microListen'
  }
  if (ty === 'uoe_drill') {
    const sid = extractSpecialId(item, 'set_id', 'uoe:')
    return sid ? `#/uoeDrill?id=${encodeURIComponent(sid)}` : '#/uoeDrill'
  }
  if (ty === 'fce_think') {
    const tid = extractSpecialId(item, 'item_id', 'think:')
    return tid ? `#/fceThink?id=${encodeURIComponent(tid)}` : '#/fceThink'
  }
  if (ty === 'fce') return '#/fcePapers'
  if (ty === 'reading') return '#/library'
  if (ty === 'video') {
    const vid = extractSpecialId(item, 'video_id', 'video:')
    return vid ? `#/videoStudy?vid=${encodeURIComponent(vid)}` : '#/videoStudy'
  }
  if (ty === 'nce2') {
    const lid = item.lesson_id != null ? String(item.lesson_id) : extractSpecialId(item, 'lesson_id', 'nce2:')
    return lid ? `#/nce2?lid=${encodeURIComponent(lid)}` : '#/nce2'
  }
  return ''
}

const STRUCTURED_POOL_TYPES = new Set([
  'micro_listen', 'nce2', 'uoe_drill', 'fce_think', 'nonfiction', 'video', 'fce', 'hw_paper', 'lecture', 'paper',
])

/**
 * 工作日防堆积推进项：当周池（week_pool）仍有结构化专项未完成时，
 * 为「今日闭环」推荐 1 个耗时最短的待办项（若今日已做完至少 1 个结构化周池项，则视为今日推进已达成）。
 */
export function pickWeekdayPoolStep(weekPool = [], dateIso = '', todayDoneTasks = []) {
  if (!Array.isArray(weekPool) || !weekPool.length || isWeekendIso(dateIso)) return null
  const structured = weekPool.filter((t) => t && STRUCTURED_POOL_TYPES.has(String(t.type || '')))
  if (!structured.length) return null

  const doneToday = Array.isArray(todayDoneTasks)
    && todayDoneTasks.some((t) => t && t.done && STRUCTURED_POOL_TYPES.has(String(t.type || '')))
  const todos = structured.filter((t) => !t.done)
  if (!todos.length) {
    return { allCleared: true, done: true, countLeft: 0, item: null }
  }
  todos.sort((a, b) => estimateItemMinutes(a) - estimateItemMinutes(b))
  const pick = todos[0]
  return {
    allCleared: false,
    done: Boolean(doneToday),
    countLeft: todos.length,
    item: {
      ...pick,
      minutes: estimateItemMinutes(pick),
      href: itemHref(pick),
    },
  }
}

/**
 * 构建学生「今日自选清单」候选池：合并当日必清短项（微练习、到期词汇复习）+ 本周作业池。
 * 去重保序，每项补齐 key / text / minutes / daily / casual / done / href。
 */
export function buildDailyCandidates({ weekPool = [], loop = null, microCheckins = [] } = {}) {
  const out = []
  const seen = new Set()
  const push = (row) => {
    if (!row || !row.key || seen.has(row.key)) return
    seen.add(row.key)
    out.push({
      ...row,
      minutes: row.minutes != null ? row.minutes : estimateItemMinutes(row),
      href: row.href != null ? row.href : itemHref(row),
    })
  }

  // 1) 当日到期/逾期复习（来自 today.loop.recite，按每日封顶口径展示）
  const recite = loop && loop.recite
  if (recite) {
    const due = Number(recite.due || 0)
    const overdue = Number(recite.overdue || 0)
    const totalDue = due + overdue
    const todayRem = recite.today_remaining != null ? Number(recite.today_remaining) : totalDue
    const deferred = Number(recite.deferred || 0)
    if (recite.clear) {
      push({
        key: 'daily:vocab_review',
        type: 'vocab_review',
        text: '今日到期词汇复习',
        count: todayRem,
        minutes: 8,
        daily: true,
        done: true,
        reviewMode: overdue > 0 ? 'overdue' : 'due',
      })
    } else if (todayRem > 0 || totalDue > 0) {
      const showN = todayRem > 0 ? todayRem : totalDue
      push({
        key: 'daily:vocab_review',
        type: 'vocab_review',
        text: deferred > 0
          ? `今日词汇复习（${showN} 词 · 其余已顺延）`
          : `到期词汇复习（${showN} 词）`,
        count: showN,
        daily: true,
        done: false,
        reviewMode: overdue > 0 ? 'overdue' : 'due',
      })
    }
  }

  // 2) 当日微练习打卡（周一至周日当天有效）
  const micro = loop && loop.micro
  const openCheckin = Array.isArray(microCheckins)
    ? microCheckins.find((r) => r && r.status === 'open' && r.required !== false)
    : null
  if (micro && micro.slot !== false && micro.status !== 'missed') {
    push({
      key: 'daily:micro',
      type: 'micro',
      text: '今日微练习打卡（3 题）',
      minutes: 5,
      daily: true,
      done: Boolean(micro.done),
    })
  } else if (!micro && openCheckin) {
    push({
      key: 'daily:micro',
      type: 'micro',
      text: '今日微练习打卡（3 题）',
      minutes: 5,
      daily: true,
      done: Boolean(openCheckin.done),
    })
  }

  // 3) 本周作业池中的各项任务
  for (const t of Array.isArray(weekPool) ? weekPool : []) {
    if (!t || !t.key) continue
    push({
      ...t,
      daily: false,
      casual: t.type === 'reading',
      done: Boolean(t.done),
    })
  }

  return out
}

/**
 * 从候选池中按目标分钟数推荐一套今日组合：
 * - 先保留已经选过且今日已完成的项（fixedKeys）
 * - 优先纳入当日必清短项（daily: true）
 * - 再优先挑短平快的结构化周任务（<=15分钟优先，不主动拉入课余泛读）
 * - 凑到贴近 targetMin（允许上浮 5 分钟以内，至少保底 1 项）
 */
export function suggestDailyPick(candidates, targetMin, { fixedKeys = [], excludeKeys = [] } = {}) {
  const list = Array.isArray(candidates) ? candidates : []
  const byKey = new Map(list.map((c) => [c.key, c]))
  const picked = []
  const pickedSet = new Set()
  const typeCounts = new Map()
  const excluded = new Set(excludeKeys)
  let total = 0

  const add = (c) => {
    if (!c || pickedSet.has(c.key)) return
    pickedSet.add(c.key)
    picked.push(c.key)
    const ty = String(c.type || '')
    typeCounts.set(ty, (typeCounts.get(ty) || 0) + 1)
    total += Number(c.minutes || 0)
  }

  for (const k of fixedKeys) {
    const c = byKey.get(k)
    if (c) add(c)
  }

  const remaining = list.filter((c) => !c.done && !pickedSet.has(c.key) && !excluded.has(c.key))
  const dailyTodo = remaining.filter((c) => c.daily)
  const shortStruct = remaining
    .filter((c) => !c.daily && !c.casual && Number(c.minutes || 0) <= 15)
    .sort((a, b) => Number(a.minutes || 0) - Number(b.minutes || 0))
  const longStruct = remaining
    .filter((c) => !c.daily && !c.casual && Number(c.minutes || 0) > 15)
    .sort((a, b) => Number(a.minutes || 0) - Number(b.minutes || 0))

  // 提升档（boost）每天最多自动推荐 1 个；其余结构化任务也优先不同板块搭配，不把同类堆在同一天
  const cap = Number(targetMin || 20) + 5
  const canAdd = (c, allowRepeatType) => {
    const ty = String(c.type || '')
    if (ty === 'boost' && (typeCounts.get('boost') || 0) >= 1) return false
    if (!allowRepeatType && !c.daily && (typeCounts.get(ty) || 0) >= 1) return false
    return true
  }

  const tryList = (items, allowRepeatType) => {
    for (const c of items) {
      if (pickedSet.has(c.key) || !canAdd(c, allowRepeatType)) continue
      const m = Number(c.minutes || 0)
      if (picked.length > 0 && total >= targetMin) break
      if (picked.length > 0 && total + m > cap) continue
      add(c)
    }
  }

  const ordered = [...dailyTodo, ...shortStruct, ...longStruct]
  tryList(ordered, false)
  if (total < targetMin) {
    tryList(ordered, true)
  }

  // 若目标太紧（例如只剩 20/25 分钟大任务）仍保底选 1 项最贴近的
  if (!picked.length && ordered.length) {
    const firstAllowed = ordered.find((c) => canAdd(c, true)) || ordered[0]
    add(firstAllowed)
  }
  return picked
}

/**
 * 教师周计划编辑器：估算本周所有结构化任务的预计总耗时（分钟，不含课余泛读）。
 * 返回 { structuredMin, readingMin, items }。
 */
export function estimateWeeklyPlanMinutes(tasks, vocabCount = 0) {
  const t = tasks || {}
  let structuredMin = 0

  // 语法课 & 作业卷
  structuredMin += (t.lectures || []).length * 25
  structuredMin += (t.hw_papers || []).length * 20
  structuredMin += (t.focus_kps || []).length * 10

  // 每日微练习（7 天 × 5 分钟）
  if (t.micro != null) structuredMin += 35

  // 单词：按本周新掌握词数估算（约每 3 词 1 分钟，含复习保底 25 分钟）
  if (t.vocab_goal != null || Number(t.vocab_new) > 0) {
    const n = Number(vocabCount || t.vocab_new || 60)
    structuredMin += Math.max(25, Math.min(70, Math.round(n * 0.35)))
  }

  // 视频复述
  const videoCount = Array.isArray(t.video_units)
    ? t.video_units.reduce((s, u) => s + ((u?.vids || []).length || 0), 0)
    : (t.videos || []).length
  structuredMin += videoCount * 15

  // NCE2 听力跟读/精听
  if (Array.isArray(t.nce2_units)) {
    for (const u of t.nce2_units) {
      const cnt = (u?.lessons || []).length
      structuredMin += cnt * (u?.task_mode === 'listen' ? 6 : 8)
    }
  }

  // Non-Fiction / 微精听 / 语用微操 / FCE 真题 / 单词试卷 / 提升档
  structuredMin += (t.nonfiction_ids || []).length * 12
  structuredMin += (t.micro_listen_ids || []).length * 6
  structuredMin += (t.uoe_drill_ids || []).length * 8
  structuredMin += (t.think_ids || []).length * 12
  structuredMin += (t.fce || []).length * 20
  structuredMin += (t.vocab_papers || []).length * 15
  for (const b of t.boost_items || []) {
    if (!b || typeof b !== 'object') continue
    structuredMin += b.type === 'retell' ? 6 : 4
  }

  // 课余泛读单独统计，不计入 190 分钟结构化红线
  let readingMin = 0
  for (const val of Object.values(t.reading || {})) {
    readingMin += Array.isArray(val) ? Math.max(15, val.length * 12) : 25
  }

  return {
    structuredMin,
    readingMin,
    overBudget: structuredMin > WEEKLY_BUDGET_MIN,
    budgetMin: WEEKLY_BUDGET_MIN,
  }
}
