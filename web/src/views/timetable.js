import { api } from '../api.js'
import { finishBlessing } from '../birthday.js'
import { escapeHtml, escAttr, todayIso, studyGoalMin, taskWhy, taskWhyShort } from '../render.js'
import { openBoostRetell } from './boostRetell.js'
import {
  boostClickFromRows, boostTasksForDate, openBoostFromClick,
} from './boostNav.js'
import { mountVocabCalendar } from './recite/calendar.js'
import { mountLeaguePanel } from './leaderboard.js'
import {
  buildDailyCandidates, defaultDailyTarget, estimateItemMinutes,
  itemHref, presetsForDate, suggestDailyPick,
} from './taskBudget.js'

// 学生版 · 课程表：教师计划看板-周计划的只读镜像（/plan/my-week，
// week_view 同源数据）。只看自己 + 本周；展示周拆解汇总 + 周一至周日
// 逐日任务（完成态自动勾，来自学习行为的只读同步）。
const WEEK_CN = ['周一', '周二', '周三', '周四', '周五', '周六', '周日']
const TYPE_ICON = {
  lecture: '📚', fce: '🎧', paper: '📝', hw_paper: '🗒', article: '📄',
  reading: '📖', vocab: '🔤', speak: '🎤', wrong_words: '🔤',
  micro_drill: '✏️', video: '🎬', history: '•', plan: '•',
}

export async function mountTimetable(el) {
  el.innerHTML = '<div class="view-head"><h1>课程表</h1><p>加载中…</p></div>'
  let d
  try {
    d = await api.planMyWeek()
  } catch (e) {
    el.querySelector('p').innerHTML = `<span style="color:#b42318">加载失败：${escapeHtml(e.message)}</span>`
    return
  }

  const tasks = d.tasks || {}
  const days = d.days || []
  const gp = d.goal_progress || {}
  const dims = gp.dims || []
  const today = todayIso()
  // 今日闭环（v3）：后端 today.loop 聚合了背词/微练习/泛读/提升档当日状态。
  // 契约挂在 today 下；顶层 loop 也兜一手（并行后端落点漂移时不白屏）。
  // 旧后端两个字段都没有时整卡不渲染，不影响页面其它部分。
  const loop = (d.today && d.today.loop) || d.loop || null
  // 「去完成」跟闭环同一天（服务端北京日期）。只用浏览器本地今天时，
  // 时区对不上会找不到行，点击像没反应。
  const loopDate = (d.today && d.today.date) || today
  let boostRows = boostTasksForDate(days, loopDate)
  if (!boostRows.length) {
    const poolBoost = (d.week_pool || []).filter((t) => t && t.boost)
    boostRows = poolBoost.filter((t) => !t.done)
    if (!boostRows.length) boostRows = poolBoost
  }

  // 周拆解摘要（与教师看板同口径）。泛读按书显示章区间
  // （reading_items 由后端带 title/chapter_range——「读完第6–7章」
  // 比笼统的「1 本」信息量大；旧 pct 格式无区间则退回 N 本）
  const summary = []
  if (tasks.lectures?.length) summary.push(`📚 语法 ${tasks.lectures.length} 讲`)
  if (tasks.hw_papers?.length) summary.push(`🗒 作业卷 ${tasks.hw_papers.length} 卷`)
  if (tasks.vocab_new != null) {
    summary.push(tasks.vocab_lv != null
      ? `🔤 本周新掌握 L${tasks.vocab_lv} 词 ${tasks.vocab_new} 个`
      : `🔤 本周新掌握 ${tasks.vocab_new} 个词`)
  } else if (tasks.vocab_goal) summary.push(`🔤 词汇目标 ${tasks.vocab_goal} 词`)
  if (tasks.fce?.length) summary.push(`🎧 FCE真题 ${tasks.fce.length} 项`)
  const vidTitles = (d.video_titles || []).filter((v) => v.title)
  if (vidTitles.length) {
    summary.push(`🎬 视频 ${vidTitles.map((v) => escapeHtml(v.title.slice(0, 16))).join('、')}`)
  } else if (tasks.videos?.length) {
    summary.push(`🎬 视频 ${tasks.videos.length} 个`)
  }
  const rItems = d.breakdown?.reading_items || []
  if (rItems.length) {
    for (const r of rItems) {
      summary.push(r.chapter_range
        ? `📖 ${r.title || '泛读'} 读完${r.chapter_range}`
        : `📖 泛读 ${r.title || ''} ${r.goal_pct != null ? `到${r.goal_pct}%` : ''}`.trim())
    }
  } else {
    const readingBooks = Object.keys(tasks.reading || {}).length
    if (readingBooks) summary.push(`📖 泛读 ${readingBooks} 本`)
  }
  if (tasks.vocab_papers?.length) summary.push(`📝 试卷 ${tasks.vocab_papers.length} 份`)

  const dimRow = (x) => {
    const raw = x.total ? Math.round(x.done / x.total * 100) : null
    const width = raw == null ? 0 : Math.max(0, Math.min(100, raw))
    return `
    <div class="tt-dim ${x.done >= x.total && x.total ? 'done' : ''}">
      <span class="tt-dim-icon">${x.icon}</span>
      <span class="tt-dim-name">${escapeHtml(x.name)}</span>
      <div class="tt-dim-bar"><i style="width:${width}%"></i></div>
      <b class="tt-dim-num">${raw == null ? '—' : `${raw}%`}<small>${round1(x.done)}/${x.total}</small></b>
    </div>`
  }

  const dayCell = (day, i) => {
    const isToday = day.date === today
    // 任务行：精读篇目可点——直达阅读练习（列表里本周任务置顶标 📌）
    const ttTask = (t, ok) => {
      const why = taskWhy(t.why)
      const whyShort = day.future ? '' : taskWhyShort(t.why)
      const tip = [t.detail, why].filter(Boolean).join(' · ')
      // 提升档行（task_key 前缀 boost:）：未配置=灰字；其余点直达
      // （口诀卡→专题页 / 句型复述→复述面板）
      if (t.boost) {
        const b = t.boost
        const inner = `
          <span class="tt-task-ic">⭐</span>
          <span class="tt-task-text">${escapeHtml(t.text || t.label || t.key)}</span>
          ${ok ? '<span class="tt-task-check">✓</span>' : ''}`
        if (!b.configured)
          return `<div class="tt-task boost unconfig" title="本周未配置提升任务">${inner}</div>`
        return `<button type="button" class="tt-task link boost ${ok ? 'ok' : 'plan'}"
          data-boost-ref="${escAttr(b.item_ref || '')}" data-boost-kind="${escAttr(b.kind || '')}"
          data-boost-done="${ok ? '1' : '0'}" title="${escAttr(b.kind === 'retell' ? '打开句型复述' : '打开这张口诀卡')}">${inner}</button>`
      }
      const inner = `
        <span class="tt-task-ic">${TYPE_ICON[t.type] || '•'}</span>
        <span class="tt-task-text">${escapeHtml(t.text || t.key)}</span>
        ${whyShort ? `<small class="tt-why">${escapeHtml(whyShort)}</small>` : ''}
        ${ok ? '<span class="tt-task-check">✓</span>' : ''}`
      if (t.type === 'article')
        return `<div class="tt-task ok" title="${escapeHtml(tip || '精读已结束，这篇记录留在学习日志')}">${inner}</div>`
      if (t.type === 'video' && t.video_id)
        return `<a class="tt-task link ${ok ? 'ok' : 'plan'}" href="#/videoStudy?vid=${encodeURIComponent(t.video_id)}"
          title="${escapeHtml(tip || '看视频并复述')}">${inner}</a>`
      return `<div class="tt-task ${ok ? 'ok' : 'plan'}" title="${escapeHtml(tip)}">${inner}</div>`
    }
    // 已完成的学习（课程表=学习记录视角）：完成计划任务 +
    // 计划外朗读 + 泛读/背单词实录统计（与教师计划看板日卡同口径）
    const shown = (day.tasks || []).filter((t) => t.type !== 'article' || t.done)
    const doneTasks = shown.filter((t) => t.done)
    const items = doneTasks.map((t) => ttTask(t, true)).join('')
    // 未完成项也列出，并带上原因（无记录 / 未达配额），避免 0% 被看成没打卡。
    const planItems = shown.filter((t) => !t.done).map((t) => ttTask(t, false)).join('')
    const acts = day.acts || {}
    const extraRows = (acts.extra_speaks || []).map((x) => `
      <div class="tt-task ok">
        <span class="tt-task-ic">${TYPE_ICON.speak}</span>
        <span class="tt-task-text">${escapeHtml(x.text || '计划外朗读')}</span>
        <span class="tt-task-check">✓</span>
      </div>`).join('')
    // 微练习完成打勾行（后端 acts.micro_done.done）
    const microRow = acts.micro_done?.done ? `
      <div class="tt-task ok">
        <span class="tt-task-ic">${TYPE_ICON.micro_drill}</span>
        <span class="tt-task-text">微练习</span>
        <span class="tt-task-check">✓</span>
      </div>` : ''
    const statRows = []
    for (const r of acts.readings || []) {
      const ch = r.from != null ? ` 第${r.from}${r.to !== r.from ? `–${r.to}` : ''}章` : ''
      statRows.push(`📖 泛读 ${String(r.book).slice(0, 14)}${ch} ${r.min} 分钟${r.words ? `（${r.words} 词）` : ''}`)
    }
    if (acts.vocab_n) statRows.push(`🔤 背单词 ${acts.vocab_n} 个${acts.vocab_min ? `（${acts.vocab_min} 分钟）` : ''}`)
    const statHtml = statRows.length
      ? `<div class="tt-acts">${statRows.map((s) => `<span>${escapeHtml(s)}</span>`).join('')}</div>` : ''
    // 每日有效学习时长 vs 目标：七天都是同一个分钟数
    const goalMin = studyGoalMin(day.date)
    const studyMin = acts.study_min || 0
    const minBadge = day.future ? '' :
      `<i class="tt-min ${studyMin >= goalMin ? 'ok' : ''}" title="每日目标 ${goalMin} 分钟">${studyMin ? `${studyMin}′` : '0′'}/${goalMin}′${studyMin >= goalMin ? ' ✓' : ''}</i>`
    const live = items || planItems || extraRows || microRow || statRows.length
    return `
      <section class="tt-day ${isToday ? 'today' : ''} ${day.future ? 'future' : ''}">
        <header>
          <b>${WEEK_CN[i]}</b>
          <span class="tt-day-date">${day.date.slice(5)}</span>
          ${isToday ? '<i class="tt-today-tag">今天</i>' : ''}
          ${minBadge}
          <span class="tt-day-count" title="${day.future ? '还没到这一天' : '按学习信号计算，不看打卡'}">${dayRateLabel(day)}</span>
        </header>
        ${day.future
          ? (planItems || `<p class="tt-day-empty">无安排</p>`)
          : (live ? items + planItems + extraRows + microRow + statHtml
            : `<p class="tt-day-empty">当天没有计划项</p>`)}
      </section>`
  }

  el.innerHTML = `
    <div class="view-head">
      <h1>课程表</h1>
      <p>本周（${d.week_start || ''} 起）${studentWeekRate(d.completion)} · 这一周哪天做完都算，过了周日夜里就定了；微练习要当天打卡</p>
    </div>
    <div id="tt-league"></div>
    <div id="tt-daily-pick"></div>
    ${loop ? loopCardHtml(loop) : ''}
    <div id="tt-micro"></div>
    <div id="tt-loop"></div>
    ${summary.length ? `<div class="tt-summary">${summary.map((s) => `<span>${s}</span>`).join('')}</div>` : ''}
    ${checkinStripHtml(d.micro_checkins)}
    ${weekPoolHtml(d.week_pool)}
    ${dims.length ? `
      <section class="tt-goalcard card">
        <h3>🎯 本周目标进度</h3>
        ${gp.percent == null ? '' : `<p class="tt-goal-sum">综合 ${gp.percent}% · 以各模块为准</p>`}
        ${dims.map(dimRow).join('')}
      </section>` : ''}
    ${(d.week_pool || []).length ? '<p class="tt-hint">下面按天是建议节奏。做完了就会在上面的本周作业里打勾，不限哪一天。</p>' : ''}
    <div class="tt-grid">
      ${days.map(dayCell).join('')}
    </div>
  `
  // 周计划 notes 仍由接口返回、教师保存时原样写回。学生课程表不再画这一块。
  if (loop) bindLoopCard(el, loop, boostRows)
  bindBoostRows(el, boostRows)
  mountDailyPicker(el.querySelector('#tt-daily-pick'), {
    weekStart: d.week_start || '',
    date: loopDate,
    weekPool: d.week_pool || [],
    loop,
    microCheckins: d.micro_checkins || [],
    boostRows,
    rootEl: el,
  })
  bindPoolLinks(el, boostRows)
  mountLeaguePanel(el.querySelector('#tt-league'), { role: 'student' })
  renderReviewStrip(el.querySelector('#tt-loop'))
  renderMicroCard(el.querySelector('#tt-micro'), d.micro_enabled, d.micro_checkins)
}

// ---------- 今日闭环卡（v3 日闭环：到期背词/微练习/泛读/提升档） ----------
// 数据来自 /plan/my-week 的 today.loop；字段缺失按 falsy 兜底，不白屏。
function loopCardHtml(loop) {
  const recite = loop.recite || {}
  const micro = loop.micro || {}
  const reading = loop.reading || {}
  const boost = loop.boost || null  // null=今天不是提升日，整格不渲染

  const cells = []
  cells.push(recite.clear
    ? { name: '🔁 今日复习', done: true, state: '到期和逾期已清' }
    : {
        name: '🔁 今日复习',
        state: `到期 ${Number(recite.due) || 0} · 逾期 ${Number(recite.overdue) || 0}`,
        go: 'recite', goText: '去复习',
      })
  const fresh = recite.new_words
  if (fresh && fresh.scheduled) {
    const weekBit = Number(fresh.week_target) > 0
      ? `本周 ${Number(fresh.week_gained) || 0}/${Number(fresh.week_target)}`
      : `新掌握 ${Number(fresh.gained) || 0}/${Number(fresh.quota) || 0}`
    cells.push(fresh.done
      ? { name: '🆕 本周新词', done: true, state: weekBit }
      : {
          name: '🆕 本周新词',
          state: weekBit,
          go: 'recite-new', goText: '去背新词',
        })
  } else if (fresh) {
    cells.push({ name: '🆕 本周新词', state: '本周新掌握已在进度里，今天不必按天摊', na: true })
  }
  if (micro.slot === false) {
    cells.push(micro.done
      ? { name: '📝 微练习', done: true, state: '这周没排打卡，这组成绩已留下' }
      : { name: '📝 微练习', state: '这周不用打卡', na: true })
  } else {
    cells.push(micro.done
      ? { name: '📝 今日打卡', done: true }
      : micro.status === 'missed'
        ? { name: '📝 今日打卡', state: '今天已过，不能补', na: true }
        : {
            name: '📝 今日打卡',
            state: `${Number(micro.answered) || 0}/${Number(micro.total) || 3}`,
            go: 'micro', goText: '去打卡',
          })
  }
  cells.push(reading.ok
    ? { name: '📖 泛读', done: true }
    : {
        name: '📖 泛读',
        state: (Number(reading.target_words) || 0) > 0
          ? `今日 ${Number(reading.today_words) || 0}/${Number(reading.target_words)} 词`
          : `今日 ${Number(reading.today_words) || 0} 词`,
        go: 'reading', goText: '去泛读',
      })
  if (boost) {
    // 两态口径（完成 ≠ 过关）：state 由后端给出——passed=已过关；
    // pending=已提交待批改（done，闭环不卡）；graded_low=老师建议再练；
    // 旧后端无 state 时回退 done 单态
    cells.push(boost.configured === false
      ? { name: '⭐ 提升档', state: '本周未配置提升任务', na: true }
      : boost.state === 'graded_low'
        ? { name: '⭐ 提升档', state: '建议再练一次', boost: true }
        : boost.state === 'pending'
          ? { name: '⭐ 提升档', done: true, state: '已提交 · 待批改' }
          : boost.done
            ? { name: '⭐ 提升档', done: true, state: '已过关' }
            : { name: '⭐ 提升档', state: boost.label || '今日提升任务', boost: true })
  }

  // 全绿判定：未配置提升任务（na）不算欠账，不挡闭环达成
  const allGreen = cells.every((c) => c.done || c.na)
  const bday = allGreen ? finishBlessing('loop') : ''
  const streak = Number(loop.streak) || 0
  const nq = loop.next_queue || {}
  const nqBits = [
    (Number(nq.recite_words) || 0) ? `背词 ${Number(nq.recite_words)} 词` : '',
    (Number(nq.micro_questions) || 0) ? `练习 ${Number(nq.micro_questions)} 题` : '',
  ].filter(Boolean)

  return `
    <section class="tt-loopcard card">
      <h3>🔄 今日闭环</h3>
      <div class="tt-loop-grid" style="grid-template-columns:repeat(${cells.length},minmax(0,1fr))">
        ${cells.map((c) => `
          <div class="tt-loop-cell ${c.done ? 'done' : c.na ? 'na' : 'todo'}" ${c.boost ? 'data-boost-cell' : ''}>
            <span class="tt-loop-name">${c.name}</span>
            <b class="tt-loop-state" title="${escAttr(c.state || '')}">${c.done ? (c.state ? `✓ ${escapeHtml(c.state)}` : '✓') : escapeHtml(c.state || '')}</b>
            ${c.go ? `<button type="button" class="tt-loop-go" data-loop-go="${c.go}">${c.goText} →</button>` : ''}
            ${c.boost ? '<button type="button" class="tt-loop-go" data-boost-go>去完成 →</button>' : ''}
          </div>`).join('')}
      </div>
      ${allGreen ? `<p class="tt-loop-alldone">✅ 今日闭环达成${streak > 1 ? ` · 连续 ${streak} 天` : ''}</p>` : ''}
      ${bday ? `<p class="bday-finish">${escapeHtml(bday)}</p>` : ''}
      ${nqBits.length ? `<p class="tt-loop-next">明日回炉：${nqBits.join(' · ')}</p>` : ''}
    </section>`
}

function bindLoopCard(el, loop, boostRows) {
  el.querySelectorAll('[data-loop-go]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const which = btn.dataset.loopGo
      if (which === 'recite') {
        const over = Number(loop.recite && loop.recite.overdue) || 0
        sessionStorage.setItem('gkb-recite-review', over > 0 ? 'overdue' : 'due')
        location.hash = '/recite'
      } else if (which === 'recite-new') {
        sessionStorage.removeItem('gkb-recite-review')
        location.hash = '/recite'
      } else if (which === 'micro') {
        location.hash = '/micro'
      } else if (which === 'reading') {
        location.hash = '/library'
      }
    })
  })
  const boostGo = el.querySelector('[data-boost-go]')
  if (boostGo) {
    boostGo.addEventListener('click', () => {
      const picked = boostClickFromRows(boostRows)
      if (picked.missing) {
        toastBoost(picked.message)
        return
      }
      launchBoost(el, boostRows, picked.itemRef, picked.kind)
    })
  }
}

function toastBoost(msg) {
  const t = document.createElement('div')
  t.className = 'plan-toast'
  t.textContent = msg
  document.body.appendChild(t)
  setTimeout(() => t.remove(), 4200)
}

// 今日任务里的提升档行（task_key 前缀 boost:）：口诀卡→专题页指定背诵卡；句型复述→复述面板
function bindBoostRows(el, boostRows) {
  el.querySelectorAll('[data-boost-ref]').forEach((btn) => {
    btn.addEventListener('click', () =>
      launchBoost(el, boostRows, btn.dataset.boostRef, btn.dataset.boostKind))
  })
}

function launchBoost(el, boostRows, itemRef, kind) {
  openBoostFromClick({
    itemRef,
    kind,
    rows: boostRows,
    notify: toastBoost,
    navigate: (hash) => { location.hash = hash },
    openRetell: (opts) => openBoostRetell({
      ...opts,
      onSubmitted: () => markBoostDone(el, itemRef),
    }),
  })
}

// 句型复述提交成功后，把本页提升档的格子和今天的任务行就地翻成完成态
// （后端口径「当日有提交即完成」，刷新后与服务器状态一致）
function markBoostDone(el, itemRef = '') {
  el.querySelectorAll('[data-boost-cell]').forEach((c) => {
    c.classList.remove('todo', 'na')
    c.classList.add('done')
    const state = c.querySelector('.tt-loop-state')
    if (state) state.textContent = '✓'
    const go = c.querySelector('[data-boost-go]')
    if (go) go.remove()
  })
  if (el._onDailyBoostDone && itemRef) el._onDailyBoostDone(itemRef)
  // 只翻今天格子里的行：未来提升日的行不受今天提交影响
  const todayCell = el.querySelector('.tt-day.today')
  if (!todayCell) return
  todayCell.querySelectorAll('[data-boost-ref]').forEach((btn) => {
    btn.dataset.boostDone = '1'
    btn.classList.remove('plan')
    btn.classList.add('ok')
    if (!btn.querySelector('.tt-task-check'))
      btn.insertAdjacentHTML('beforeend', '<span class="tt-task-check">✓</span>')
  })
}

// 微练习入口卡：未做 → 去做题；已做 → 点开回看。
// 本周计划未启用微练习（my-week 的 micro_enabled === false）时不渲染卡；
// undefined（旧后端）/true 照常显示。接口失败或今天没题也静默隐藏。
async function renderMicroCard(host, microEnabled, checkins) {
  if (!host) return
  if (microEnabled === false) { host.innerHTML = ''; return }
  const rows = Array.isArray(checkins) ? checkins : []
  const open = rows.find((x) => x && x.status === 'open' && x.required !== false)
  if (rows.length && !open) {
    host.innerHTML = `<div class="tt-micro-card off"><span class="tt-micro-main">今天不用打卡</span><small>周一到周日各一次，过了当天不能补</small></div>`
    return
  }
  let d
  try {
    d = await api.microToday()
  } catch {
    host.innerHTML = ''
    return
  }
  d = d || {}
  const qs = (d.questions || []).length
  if (!d.done && !qs) { host.innerHTML = ''; return }
  let inner
  if (d.done) {
    // correct_n 不在 today 返回里：拿 answered 幂等重放一次提交换回对错数
    let score = ''
    const known = Object.entries(d.answered || {})
      .map(([id, choice]) => ({ id: Number(id), choice }))
    if (known.length) {
      try {
        const res = await api.microSubmit(known)
        if (res && res.correct_n != null) {
          score = `（答对 ${res.correct_n}/${(res.results || []).length || known.length}）`
        }
      } catch { /* 拿不到对错就只报完成 */ }
    }
    inner = `<span class="tt-micro-main">今日打卡已完成 ✓${score}</span><small>点开回看</small>`
  } else if (d.slot === false) {
    inner = `<span class="tt-micro-main">今天不用打卡</span><small>周一到周日各一次</small>`
  } else {
    inner = `<span class="tt-micro-main">今日打卡 · ${qs} 题</span><small>现在打卡 →</small>`
  }
  host.innerHTML = `<button type="button" class="tt-micro-card ${d.done ? 'done' : ''}">${inner}</button>`
  host.querySelector('.tt-micro-card').addEventListener('click', () => {
    location.hash = '/micro'
  })
}

async function renderReviewStrip(host) {
  if (!host) return
  let s
  try {
    s = await api.reviewSummary()
  } catch {
    host.innerHTML = ''
    return
  }
  const due = Number(s.due_today || 0)
  const over = Number(s.overdue || 0)
  const d7 = Number((s.conquered_n && s.conquered_n.d7) || 0)
  const go = (which) => {
    if (which === 'conquered') {
      location.hash = '/conquered'
      return
    }
    if ((which === 'overdue' ? over : due) <= 0) return
    sessionStorage.setItem('gkb-recite-review', which === 'overdue' ? 'overdue' : 'due')
    location.hash = '/recite'
  }
  host.innerHTML = `
    <div class="rc-loop tt-loop">
      <button type="button" class="rc-loop-card due" ${due ? '' : 'disabled'} data-go="due">
        <b>${due}</b><span>到期</span><small>去复习</small>
      </button>
      <button type="button" class="rc-loop-card over" ${over ? '' : 'disabled'} data-go="overdue">
        <b>${over}</b><span>逾期</span><small>去复习</small>
      </button>
      <button type="button" class="rc-loop-card cq" data-go="conquered">
        <b>${d7}</b><span>近7日攻克</span><small>打开词本</small>
      </button>
    </div>
    <div id="tt-cal"></div>`
  host.querySelectorAll('[data-go]').forEach((btn) => {
    btn.addEventListener('click', () => go(btn.dataset.go))
  })
  mountVocabCalendar(host.querySelector('#tt-cal'), s, {
    compact: true,
    onTodayReview: () => go(over > 0 ? 'overdue' : 'due'),
  })
}

const CHECKIN_LABEL = {
  done: '已打卡', missed: '漏打', open: '今天打卡', upcoming: '未到', record: '有记录', off: '不用打卡',
}

function checkinStripHtml(rows) {
  if (!Array.isArray(rows) || !rows.length) return ''
  const cells = rows.map((r) => `
    <div class="tt-checkin ${escapeHtml(r.status || '')}${r.required === false ? ' extra' : ''}">
      <b>${escapeHtml(r.label || '')}</b>
      <span>${escapeHtml(CHECKIN_LABEL[r.status] || r.status || '')}</span>
    </div>`).join('')
  return `
    <section class="tt-checkins card">
      <h3>微练习打卡 <small>周一到周日各一次，过了当天不能补</small></h3>
      <div class="tt-checkin-row">${cells}</div>
    </section>`
}

function weekPoolHtml(pool) {
  if (!Array.isArray(pool) || !pool.length) return ''
  const rows = pool.map((t) => {
    const mins = estimateItemMinutes(t)
    const minTag = t.type === 'reading'
      ? '<i class="tt-min-pill casual">课余泛读</i>'
      : `<i class="tt-min-pill">${mins}分钟</i>`
    const href = itemHref(t)
    const isBoost = Boolean(t.boost && t.boost.configured)
    const status = t.done ? '<b>✓</b>' : '<b class="wait">未完成</b>'
    const inner = `<span>${escapeHtml(t.text || t.key || '')}</span>${minTag}${status}`
    if (isBoost) {
      return `<button type="button" class="tt-pool-item link ${t.done ? 'ok' : ''}" data-boost-ref="${escAttr(t.boost.item_ref || '')}" data-boost-kind="${escAttr(t.boost.kind || '')}">${inner}</button>`
    }
    if (href) {
      return `<a class="tt-pool-item link ${t.done ? 'ok' : ''}" href="${escAttr(href)}">${inner}</a>`
    }
    return `<div class="tt-pool-item ${t.done ? 'ok' : ''}">${inner}</div>`
  }).join('')
  return `
    <section class="tt-pool card">
      <h3>本周作业 <small>这一周哪一天做完都算；过了周日夜里，进度就定了</small></h3>
      <div class="tt-pool-list">${rows}</div>
    </section>`
}

function bindPoolLinks(el, boostRows) {
  if (!el || !el.querySelectorAll) return
  el.querySelectorAll('.tt-pool-item[data-boost-ref]').forEach((btn) => {
    btn.addEventListener('click', () => {
      launchBoost(el, boostRows, btn.dataset.boostRef, btn.dataset.boostKind)
    })
  })
}

// ---------- 今日自选清单（按预计耗时自选今日短任务，做完准点收工） ----------
function readDailyPickState(storageKey, defaultTarget) {
  try {
    const raw = globalThis.localStorage?.getItem(storageKey)
    if (!raw) return null
    const parsed = JSON.parse(raw)
    if (!parsed || !Array.isArray(parsed.keys)) return null
    return {
      target: Number(parsed.target) > 0 ? Number(parsed.target) : defaultTarget,
      keys: parsed.keys.map(String),
      customized: Boolean(parsed.customized),
    }
  } catch {
    return null
  }
}

function writeDailyPickState(storageKey, state) {
  try {
    globalThis.localStorage?.setItem(storageKey, JSON.stringify(state))
  } catch { /* 无痕/测试环境静默忽略 */ }
}

function mountDailyPicker(host, {
  weekStart, date, weekPool, loop, microCheckins, boostRows, rootEl,
}) {
  if (!host) return
  const candidates = buildDailyCandidates({ weekPool, loop, microCheckins })
  if (!candidates.length) {
    host.innerHTML = ''
    return
  }

  const byKey = new Map(candidates.map((c) => [c.key, c]))
  const storageKey = `gkb-daily-pick:${weekStart || 'w'}:${date || 'd'}`
  const defTarget = defaultDailyTarget(date)
  const presets = presetsForDate(date)

  let state = readDailyPickState(storageKey, defTarget)
  if (!state) {
    state = {
      target: defTarget,
      keys: suggestDailyPick(candidates, defTarget),
      customized: false,
    }
    writeDailyPickState(storageKey, state)
  } else {
    // 清理已从本周计划移除的旧 key；未手动改过且旧推荐里堆了多个提升档时自动重算
    state.keys = state.keys.filter((k) => byKey.has(k))
    const boostCnt = state.keys.filter((k) => byKey.get(k)?.type === 'boost').length
    if (!state.customized && (!state.keys.length || boostCnt > 1)) {
      const doneKeys = state.keys.filter((k) => byKey.get(k)?.done)
      state.keys = suggestDailyPick(candidates, state.target, { fixedKeys: doneKeys })
      writeDailyPickState(storageKey, state)
    }
  }

  let poolOpen = false

  const goItem = (item) => {
    if (!item) return
    if (item.boost && item.boost.configured) {
      launchBoost(rootEl, boostRows, item.boost.item_ref, item.boost.kind)
      return
    }
    if (item.type === 'vocab_review') {
      try {
        sessionStorage.setItem('gkb-recite-review', item.reviewMode || 'due')
      } catch { /* ignore */ }
      location.hash = '/recite'
      return
    }
    if (item.type === 'vocab') {
      try { sessionStorage.removeItem('gkb-recite-review') } catch { /* ignore */ }
      location.hash = '/recite'
      return
    }
    if (item.href) location.hash = item.href.replace(/^#/, '')
  }

  const render = () => {
    const picked = state.keys.map((k) => byKey.get(k)).filter(Boolean)
    const pickedSet = new Set(picked.map((c) => c.key))
    const totalMin = picked.reduce((s, c) => s + Number(c.minutes || 0), 0)
    const doneMin = picked.filter((c) => c.done).reduce((s, c) => s + Number(c.minutes || 0), 0)
    const doneCnt = picked.filter((c) => c.done).length
    const allDone = picked.length > 0 && doneCnt === picked.length
    const pct = totalMin > 0 ? Math.min(100, Math.round((doneMin / totalMin) * 100)) : 0
    const unpickedTodo = candidates
      .filter((c) => !c.done && !pickedSet.has(c.key))
      .sort((a, b) => {
        if (Boolean(a.daily) !== Boolean(b.daily)) return a.daily ? -1 : 1
        if (Boolean(a.casual) !== Boolean(b.casual)) return a.casual ? 1 : -1
        return Number(a.minutes || 0) - Number(b.minutes || 0)
      })

    const presetBtns = presets.map((m) => `
      <button type="button" class="tt-pick-preset ${state.target === m ? 'on' : ''}" data-pick-target="${m}">${m}分钟</button>
    `).join('')

    const pickedRows = picked.length
      ? picked.map((c) => `
          <div class="tt-pick-row ${c.done ? 'done' : ''}">
            <div class="tt-pick-main">
              <span class="tt-pick-title">${escapeHtml(c.text || c.key)}</span>
              <span class="tt-pick-tags">
                ${c.daily ? '<i class="tt-pick-tag daily">今日必清</i>' : ''}
                ${c.casual ? '<i class="tt-pick-tag casual">课余泛读</i>' : `<i class="tt-pick-tag min">${c.minutes}分钟</i>`}
              </span>
            </div>
            <div class="tt-pick-actions">
              ${c.done
                ? '<span class="tt-pick-done">已完成 ✓</span>'
                : `<button type="button" class="tt-pick-go" data-pick-go="${escAttr(c.key)}">去完成 →</button>
                   <button type="button" class="tt-pick-rm" data-pick-rm="${escAttr(c.key)}" title="移出今日清单">移出</button>`}
            </div>
          </div>`).join('')
      : '<p class="tt-pick-empty">今天还没挑任务，点「帮我凑一套」或在下面选 1–2 个短任务开始。</p>'

    const availHtml = unpickedTodo.length
      ? `
        <div class="tt-pick-pool-wrap">
          <button type="button" class="tt-pick-pool-toggle" data-pick-toggle>
            ${poolOpen ? '收起可选任务' : `从本周作业里再挑一项（还有 ${unpickedTodo.length} 项未完成）`}
          </button>
          ${poolOpen ? `
            <div class="tt-pick-pool">
              ${unpickedTodo.map((c) => `
                <button type="button" class="tt-pick-chip" data-pick-add="${escAttr(c.key)}">
                  <span>＋ ${escapeHtml(c.text || c.key)}</span>
                  <i class="tt-min-pill ${c.casual ? 'casual' : ''}">${c.casual ? '课余泛读' : `${c.minutes}分钟`}</i>
                </button>`).join('')}
            </div>` : ''}
        </div>`
      : ''

    host.innerHTML = `
      <section class="tt-pickcard card ${allDone ? 'all-done' : ''}">
        <div class="tt-pick-head">
          <div>
            <h3>今日自选清单</h3>
            <p class="tt-pick-sub">${state.customized ? '按你选的节奏走，做完准点收工' : `已按今日 ${state.target} 分钟预选，可随时增减或换一套`}</p>
          </div>
          <div class="tt-pick-ctrl">
            <div class="tt-pick-presets" role="group" aria-label="今日学习时长">${presetBtns}</div>
            <button type="button" class="tt-pick-auto" data-pick-auto>帮我凑一套</button>
          </div>
        </div>
        <div class="tt-pick-meter">
          <div class="tt-pick-meter-txt">
            <span>已选 <b>${totalMin}</b> 分钟 / 目标 ${state.target} 分钟</span>
            <span>已完成 <b>${doneCnt}/${picked.length}</b> 项（${doneMin} 分钟）</span>
          </div>
          <div class="tt-pick-bar"><i style="width:${pct}%"></i></div>
        </div>
        ${allDone ? `<div class="tt-pick-banner">今日自选已通关 · 已完成 ${doneMin} 分钟</div>` : ''}
        <div class="tt-pick-list">${pickedRows}</div>
        ${availHtml}
      </section>`

    host.querySelectorAll('[data-pick-target]').forEach((btn) => {
      btn.addEventListener('click', () => {
        const nextTarget = Number(btn.dataset.pickTarget) || defTarget
        state.target = nextTarget
        if (!state.customized) {
          const doneKeys = state.keys.filter((k) => byKey.get(k)?.done)
          state.keys = suggestDailyPick(candidates, nextTarget, { fixedKeys: doneKeys })
        }
        writeDailyPickState(storageKey, state)
        render()
      })
    })
    const autoBtn = host.querySelector('[data-pick-auto]')
    if (autoBtn) {
      autoBtn.addEventListener('click', () => {
        const doneKeys = state.keys.filter((k) => byKey.get(k)?.done)
        const prevTodo = state.keys.filter((k) => !byKey.get(k)?.done)
        let nextKeys = suggestDailyPick(candidates, state.target, {
          fixedKeys: doneKeys,
          excludeKeys: prevTodo,
        })
        // 如果排除当前项后挑不出新的，回退到全量重选
        if (nextKeys.length <= doneKeys.length) {
          nextKeys = suggestDailyPick(candidates, state.target, { fixedKeys: doneKeys })
        }
        state.keys = nextKeys
        state.customized = true
        writeDailyPickState(storageKey, state)
        render()
      })
    }
    host.querySelectorAll('[data-pick-go]').forEach((btn) => {
      btn.addEventListener('click', () => goItem(byKey.get(btn.dataset.pickGo)))
    })
    host.querySelectorAll('[data-pick-rm]').forEach((btn) => {
      btn.addEventListener('click', () => {
        const key = btn.dataset.pickRm
        state.keys = state.keys.filter((k) => k !== key)
        state.customized = true
        writeDailyPickState(storageKey, state)
        render()
      })
    })
    host.querySelectorAll('[data-pick-add]').forEach((btn) => {
      btn.addEventListener('click', () => {
        const key = btn.dataset.pickAdd
        if (!state.keys.includes(key)) state.keys.push(key)
        state.customized = true
        writeDailyPickState(storageKey, state)
        render()
      })
    })
    const toggleBtn = host.querySelector('[data-pick-toggle]')
    if (toggleBtn) {
      toggleBtn.addEventListener('click', () => {
        poolOpen = !poolOpen
        render()
      })
    }
  }

  if (rootEl) {
    rootEl._onDailyBoostDone = (itemRef) => {
      const hit = candidates.find((c) => c.boost && c.boost.item_ref === itemRef)
      if (hit) {
        hit.done = true
        render()
      }
    }
  }
  render()
}

function round1(n) {
  return Math.round(Number(n || 0) * 10) / 10
}

function dayRateLabel(day) {
  if (day.future) return day.total ? `${day.total} 项` : '待来'
  if (!day.total) return '—'
  const pct = day.percent != null ? day.percent : Math.round(day.done / day.total * 100)
  return `${pct}%`
}

function studentWeekRate(comp) {
  if (!comp || !comp.total) return '本周已到的日子还没有计划项'
  return `完成率 ${comp.percent}%`
}
