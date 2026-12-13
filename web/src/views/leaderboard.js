import { api } from '../api.js'
import { escapeHtml, escAttr } from '../render.js'
import { toast } from '../toast.js'

const DIFF_LABELS = {
  gentle: '温和（0.88x）',
  standard: '标准（1.0x）',
  hard: '冲刺（1.10x）',
}

const DAY_COLS = ['周一', '周二', '周三', '周四', '周五', '周六', '周日终值']
const DAY_SHORT = ['周一', '周二', '周三', '周四', '周五', '周六', '周日']
const HW_MOD_MAX = 520
const AC_BONUS = 80

function computeRowPreview(deltas, lockedDays, dailyReserve, oldAllClear = false, oldAcDay = -1) {
  const arr = deltas.map((v) => Math.max(0, Math.round(Number(v) || 0)))
  const modSum = arr.reduce((a, b) => a + b, 0)
  const allClear = modSum === HW_MOD_MAX
  let acDay = -1
  if (allClear) {
    if (oldAllClear && oldAcDay >= 0 && oldAcDay < lockedDays) {
      acDay = oldAcDay
    } else {
      let k = 6
      while (k > lockedDays && arr[k] > 0 && arr[k] <= dailyReserve) k -= 1
      if (k < 6 && arr[k] > dailyReserve) {
        acDay = k
      } else {
        const nz = []
        for (let i = lockedDays; i < 7; i += 1) if (arr[i] > 0) nz.push(i)
        acDay = nz.length ? nz[nz.length - 1] : 6
      }
    }
  }
  const cum = []
  let acc = 0
  for (let i = 0; i < 7; i += 1) {
    acc += arr[i]
    const bonus = allClear && acDay >= 0 && i >= acDay ? AC_BONUS : 0
    cum.push(acc + bonus)
  }
  return { deltas: arr, cum, modSum, allClear, acDay, over: modSum > HW_MOD_MAX }
}

function buildSprintDeltas(oldDeltas, lockedDays, dailyReserve) {
  const past = oldDeltas.slice(0, lockedDays).map((v) => Math.max(0, Math.round(Number(v) || 0)))
  const pastSum = past.reduce((a, b) => a + b, 0)
  const rem = Math.max(0, HW_MOD_MAX - pastSum)
  const futureDays = 6 - lockedDays
  if (futureDays <= 0) return [...past, rem]
  if (rem >= dailyReserve * futureDays) {
    const sprintDelta = rem - dailyReserve * futureDays
    return [...past, sprintDelta, ...Array(futureDays).fill(dailyReserve)]
  }
  const base = Math.floor(rem / futureDays)
  const extra = rem % futureDays
  const fut = Array.from({ length: futureDays }, (_, j) => base + (j < extra ? 1 : 0))
  return [...past, 0, ...fut]
}

/**
 * 嵌入学生课程表（timetable.js）与教师计划看板（plan.js）的紧凑排位面板。
 * 零 emoji / 头像 / 金牌，纯文字清晰展示名次、年级、分项与直达入口。
 */
export async function mountLeaguePanel(host, { role = 'student', student = '' } = {}) {
  if (!host) return
  host.innerHTML = ''
  let board = null
  let hist = []
  try {
    const [b, h] = await Promise.all([
      api.leagueBoard(role === 'teacher' && student ? { user: student } : {}),
      api.leagueHistory({ user: role === 'teacher' ? student : undefined, weeks: 3 }),
    ])
    board = b
    hist = (h && h.weeks) || []
  } catch {
    return
  }
  if (!board || (!board.enabled && role !== 'teacher')) return

  const me = board.me || {}
  const top3 = (board.entries || []).slice(0, 3)
  const remN = (board.homework?.remaining_pool || []).length
  const histChips = hist.map((w) => {
    const tag = w.is_current_week ? '本周' : w.week_start.slice(5)
    return `<span class="lg-hist-pill ${w.is_current_week ? 'cur' : ''}">
      ${escapeHtml(tag)} <b>第${w.my_rank}名</b> · ${w.my_total}分
    </span>`
  }).join('')

  host.innerHTML = `
    <section class="lg-mini card">
      <div class="lg-mini-head">
        <div class="lg-mini-left">
          <span class="lg-rank-badge">第 ${board.my_rank} / ${board.total_players} 名</span>
          <div>
            <div class="lg-mini-title">
              ${role === 'teacher' ? `${escapeHtml(me.name || student)} ` : ''}本周排位：<b>${me.total || 0}</b> 分
              <small>（作业 ${me.hw_points || 0}/600 · 线上周考 ${me.exam_score != null ? `${me.exam_points}/400` : '未考'}）</small>
            </div>
            <div class="lg-mini-sub">
              ${escapeHtml(board.chase_text || '')}
              ${!me.all_clear && remN > 0 ? ` · 再清 <b>${remN}</b> 项解锁全清满贯奖 +80 分` : (me.all_clear ? ' · 已获本周全清满贯奖' : '')}
            </div>
          </div>
        </div>
        <div class="lg-mini-ops">
          <a class="btn-primary" href="#/leaderboard${role === 'teacher' && student ? `?user=${encodeURIComponent(student)}` : ''}">查看完整排位 ›</a>
        </div>
      </div>
      <div class="lg-mini-row">
        <div class="lg-mini-top3">
          ${top3.map((e, i) => `
            <span class="lg-top-chip ${e.is_me ? 'me' : ''}">
              #${i + 1} ${escapeHtml(e.name)}<small>（${escapeHtml(e.grade || '')}）</small> <b>${e.total}</b>
            </span>`).join('')}
        </div>
        <div class="lg-mini-hist">${histChips}</div>
      </div>
    </section>`
}

/** 完整排位榜 + 线上周考作答/教师预览 + 教师调控面板（无 emoji/头像/金牌）。 */
export async function mountLeaderboard(el, { role = 'student' } = {}) {
  const params = new URLSearchParams(location.hash.split('?')[1] || '')
  let targetUser = role === 'teacher' ? (params.get('user') || 'malin') : ''
  let selectedWeek = params.get('week') || ''
  let historyWeeks = []
  let board = null
  let settings = null
  let students = ['malin']
  let activeExam = null
  let examAnswers = {}
  let examTimer = 0
  let examStartedAt = 0
  let schedEditing = false
  let schedDraft = null

  el.innerHTML = '<div class="view-head"><h1>周排位榜</h1><p>加载中…</p></div>'

  if (role === 'teacher') {
    try {
      const ur = await api.users()
      const studs = (ur.users || []).filter((u) => u.role === 'student').map((u) => u.user)
      if (studs.length) students = studs
      if (!students.includes(targetUser)) targetUser = students[0]
    } catch { /* ignore */ }
  }

  async function loadAll() {
    try {
      const reqs = [
        api.leagueHistory({ user: role === 'teacher' ? targetUser : undefined, weeks: 4 }),
        api.leagueBoard({
          weekStart: selectedWeek || undefined,
          user: role === 'teacher' ? targetUser : undefined,
        }),
      ]
      if (role === 'teacher') reqs.push(api.leagueSettings().catch(() => null))
      const [h, b, s] = await Promise.all(reqs)
      historyWeeks = (h && h.weeks) || []
      board = b
      if (!selectedWeek && board) selectedWeek = board.week_start
      if (role === 'teacher' && s) settings = s
      render()
    } catch (e) {
      el.innerHTML = `<div class="view-head"><h1>周排位榜</h1><p style="color:#b42318">加载失败：${escapeHtml(e.message)}</p></div>`
    }
  }

  function clearTimer() {
    if (examTimer) {
      clearInterval(examTimer)
      examTimer = 0
    }
  }

  function render() {
    clearTimer()
    if (activeExam) {
      renderExamView()
      return
    }
    if (!board) return
    const me = board.me || {}
    const hw = board.homework || {}
    const ex = board.exam || {}
    const entries = board.entries || []
    const dailySched = (role === 'teacher' && Array.isArray(board.daily_schedule)) ? board.daily_schedule : []
    const schedMeta = (role === 'teacher' && board.schedule_meta) ? board.schedule_meta : {}
    const lockedDays = Number.isFinite(schedMeta.locked_days) ? schedMeta.locked_days : (board.is_past ? 7 : 0)
    const todayIdx = Number.isFinite(schedMeta.today_idx) ? schedMeta.today_idx : -1
    const dailyReserve = Number(schedMeta.daily_reserve) || 12
    const canEditSched = role === 'teacher' && !board.is_past && lockedDays < 7
    if (!canEditSched) {
      schedEditing = false
      schedDraft = null
    }
    const lockedRangeTxt = lockedDays > 0
      ? `已过日期（${lockedDays === 1 ? DAY_SHORT[0] : `${DAY_SHORT[0]}～${DAY_SHORT[lockedDays - 1]}`}）锁定不可改；`
      : ''
    const schedHint = board.is_past
      ? '历史周已封板，7 天预置轨迹仅供回看。'
      : `${lockedRangeTxt}${todayIdx >= 0 ? `今日（${DAY_SHORT[todayIdx]}）及剩余日期` : '本周 7 天'}可手动改分或一键冲刺完成；冲刺时自动为后续每天预留约 +${dailyReserve} 分每日学习${schedMeta.has_daily_module ? '（微练习打卡）' : ''}，周日收口满 600 分。`

    const nextWs = board.next_week_start || ''
    const hasNextTab = role === 'teacher' && Boolean(nextWs)
    const weekTabs = (historyWeeks.length > 1 || hasNextTab)
      ? `<div class="chip-row lg-week-tabs">${historyWeeks.map((w) => {
          const active = w.week_start === board.week_start
          const label = w.is_current_week ? `本周（${w.week_start.slice(5)}）` : `${w.week_start.slice(5)} ~ ${w.week_end.slice(5)}`
          return `<button type="button" class="chip ${active ? 'primary' : ''}" data-week="${escAttr(w.week_start)}">
            ${escapeHtml(label)} · 第${w.my_rank}名
          </button>`
        }).join('')}${hasNextTab ? `
          <button type="button" class="chip ${board.is_future ? 'primary' : ''}" data-week="${escAttr(nextWs)}">
            下一周预演（${escapeHtml(nextWs.slice(5))}）
          </button>` : ''}</div>`
      : ''

    const teacherBar = role === 'teacher' ? `
      <div class="lg-teacher-bar card">
        <div class="lg-t-row">
          <label>学生
            <select id="lg-stu-sel">
              ${students.map((u) => `<option value="${escAttr(u)}" ${u === targetUser ? 'selected' : ''}>${escapeHtml(u)}</option>`).join('')}
            </select>
          </label>
          <label>竞争压力
            <select id="lg-diff-sel">
              ${Object.entries(DIFF_LABELS).map(([k, v]) => `<option value="${k}" ${(settings?.difficulty || board.difficulty) === k ? 'selected' : ''}>${v}</option>`).join('')}
            </select>
          </label>
          <label class="lg-chk">
            <input type="checkbox" id="lg-exam-open" ${settings?.exam_open_override ? 'checked' : ''}/>
            提前开放本周线上周考
          </label>
          <label class="lg-chk">
            <input type="checkbox" id="lg-enabled" ${settings?.enabled !== false ? 'checked' : ''}/>
            学生端显示排位榜
          </label>
          <button type="button" class="btn-primary" id="lg-save-cfg">保存调控</button>
        </div>
        <p class="muted" style="margin:6px 0 0;font-size:12px">虚拟同学完全隔离于 league_* 独立表，不进入批改中心或真实成绩库。</p>
      </div>` : ''

    let examBtn = ''
    if (role === 'teacher') {
      examBtn = `<button type="button" class="btn-primary" id="lg-exam-preview">预览本周线上周考题目（20 题）</button>`
    } else if (ex.submitted) {
      examBtn = `<button type="button" class="chip" id="lg-exam-review">查看本周周考解析（${ex.score} 分 · ${ex.correct_n}/${ex.total_n}）</button>`
    } else if (ex.can_start) {
      examBtn = `<button type="button" class="btn-primary" id="lg-exam-start">开始本周线上周考（20 题 / 12 分钟）</button>`
    } else {
      examBtn = `<span class="lg-exam-hint">${escapeHtml(ex.hint || '')}</span>`
    }

    el.innerHTML = `
      <div class="view-head">
        <h1>周排位榜${board.is_future ? '（下一周模拟预演）' : ''}</h1>
        <p>周期 ${escapeHtml(board.week_start)} ~ ${escapeHtml(board.week_end)}${board.is_future ? ' · 教师提前预演下一周 7 天推进与周日预计终值，点击下方「重新随机生成」可微调，下周一零点将沿用此预置轨迹' : ' · 总分 1000 = 平时作业 600（按本周模块等权 520 + 全清满贯奖 80）+ 线上周考 400'}</p>
      </div>
      ${teacherBar}
      ${weekTabs}

      <section class="lg-hero card">
        <div class="lg-hero-main">
          <div class="lg-hero-rank"><b>#${board.my_rank}</b><span>第 ${board.my_rank} 名</span></div>
          <div class="lg-hero-score">
            <b>${me.total || 0}</b><small> / 1000 分</small>
            <p>${escapeHtml(board.chase_text || '')}</p>
          </div>
        </div>
        <div class="lg-hero-exam">
          <div>
            <b>线上周末周考（400 分 · 限时 12 分钟）</b>
            <p class="muted">系统自动出 20 题（10 道错词/新词辨析与拼写 + 10 道 FCE 语法与短语题），学生在线作答自动判分，错词回流错词本。</p>
          </div>
          <div>${examBtn}</div>
        </div>
      </section>

      <div class="lg-grid">
        <section class="card lg-table-card">
          <h3>本周小组积分榜</h3>
          <div class="lg-list">
            ${entries.map((e, idx) => `
              <div class="lg-row ${e.is_me ? 'is-me' : ''}">
                <span class="lg-pos">${idx + 1}</span>
                <span class="lg-who">
                  <b>${escapeHtml(e.name)}</b>
                  <span class="lg-grade">${escapeHtml(e.grade || '')}</span>
                  ${e.is_me ? '<em class="lg-me-tag">我</em>' : ''}
                  ${e.all_clear ? '<span class="lg-ac-tag" title="本周计划全部清零 +80 分">全清</span>' : ''}
                </span>
                <span class="lg-split">
                  <small>作业 <b>${e.hw_points}</b></small>
                  <small>周考 <b>${e.exam_score != null ? `${e.exam_points}（${e.exam_score}分）` : '待考'}</b></small>
                </span>
                <b class="lg-total">${e.total}</b>
              </div>`).join('')}
          </div>
        </section>

        <section class="card lg-detail-card">
          <h3>本周作业模块分（${hw.hw_points || 0} / 600）</h3>
          <p class="muted" style="font-size:12px;margin-top:0">按本周布置的 ${hw.total_modules || 0} 个模块等权计分（词汇按周达标率算 1 模块，不按词数计分）</p>
          <div class="lg-mods">
            ${(hw.modules || []).map((m) => `
              <div class="lg-mod-row">
                <span>${escapeHtml(m.name)}</span>
                <div class="lg-mod-bar"><i style="width:${m.pct}%"></i></div>
                <b>${m.points}/${m.max_points}</b>
              </div>`).join('') || '<p class="muted">本周暂未排计划项</p>'}
            <div class="lg-mod-row bonus ${hw.all_clear ? 'ok' : ''}">
              <span>周计划全清满贯奖</span>
              <small class="muted">${hw.all_clear ? '已解锁' : `还差 ${(hw.remaining_pool || []).length} 项`}</small>
              <b>${hw.all_clear_bonus || 0}/80</b>
            </div>
          </div>

          <h3 style="margin-top:18px">班级近期动态</h3>
          <div class="lg-feed">
            ${(board.feed || []).map((f) => `
              <div class="lg-feed-item ${f.is_me ? 'me' : ''}">
                <span class="lg-feed-time">${escapeHtml(f.at || '')}</span>
                <span class="lg-feed-txt"><b>${escapeHtml(f.who)}</b> ${escapeHtml(f.text)}</span>
                ${f.delta ? `<b class="lg-feed-delta">${escapeHtml(f.delta)}</b>` : ''}
              </div>`).join('') || '<p class="muted">暂无动态</p>'}
          </div>
        </section>
      </div>

      ${dailySched.length ? `
        <section class="card lg-sched-card">
          <div class="lg-goal-head lg-sched-head">
            <h3>${board.is_future ? '下一周' : '本周'} 7 天预置作业推进表（教师专属 · 每日自动更新）</h3>
            <div class="lg-sched-ops">
              ${canEditSched ? (schedEditing ? `
                <button type="button" class="btn-primary" id="lg-save-sched">保存分数</button>
                <button type="button" class="chip" id="lg-sprint-all-draft">全员填入冲刺</button>
                <button type="button" class="chip" id="lg-cancel-sched">取消</button>
              ` : `
                <button type="button" class="btn-primary" id="lg-edit-sched">改分数</button>
                <button type="button" class="chip" id="lg-sprint-all">全员冲刺完成</button>
                <button type="button" class="chip" id="lg-regen-sched">重新随机生成${board.is_future ? '下一周' : '本周'}预置</button>
              `) : ''}
            </div>
          </div>
          <p class="muted" style="font-size:12px;margin:0 0 10px">${escapeHtml(schedHint)}</p>
          <div class="lg-sched-wrap">
            <table class="lg-sched-tbl ${schedEditing ? 'is-editing' : ''}">
              <thead>
                <tr>
                  <th>同学</th>
                  ${DAY_COLS.map((label, i) => {
                    const isLocked = i < lockedDays
                    const isToday = i === todayIdx
                    const sub = isLocked ? '<small class="lg-th-sub">已过</small>'
                      : (isToday ? '<small class="lg-th-sub today">今天</small>' : '')
                    return `<th class="${isLocked ? 'locked' : (isToday ? 'today' : '')}">${label}${sub}</th>`
                  }).join('')}
                  <th>周末周考</th>
                  ${canEditSched ? '<th>操作</th>' : ''}
                </tr>
              </thead>
              <tbody>
                ${dailySched.map((b) => {
                  const dr = (schedEditing && schedDraft && schedDraft[b.id]) ? schedDraft[b.id] : null
                  if (schedEditing && dr) {
                    const pv = computeRowPreview(dr.daily_deltas, lockedDays, dailyReserve, b.all_clear, b.all_clear_day)
                    const exVal = Number.isFinite(Number(dr.exam_score)) ? Math.round(Number(dr.exam_score)) : (b.exam_score || 0)
                    return `
                      <tr data-bot-row="${escAttr(b.id)}">
                        <td><b>${escapeHtml(b.name)}</b> <small class="muted">${escapeHtml(b.grade || '')}</small></td>
                        ${pv.deltas.map((dv, i) => {
                          if (i < lockedDays) {
                            return `<td class="locked"><b>${pv.cum[i]}</b><small>+${dv} 已锁</small></td>`
                          }
                          return `<td class="ed-cell ${i === todayIdx ? 'today' : ''}">
                            <b class="lg-ed-cum" data-cum="${escAttr(b.id)}:${i}">${pv.cum[i]}</b>
                            <input type="number" class="lg-ed-in" min="0" max="520" step="1"
                              data-bot="${escAttr(b.id)}" data-day="${i}" value="${dv}" title="当日新增作业分"/>
                          </td>`
                        }).join('')}
                        <td class="ed-cell">
                          <input type="number" class="lg-ed-exam" min="0" max="100" step="1"
                            data-bot="${escAttr(b.id)}" value="${exVal}" title="周末周考百分制分数"/>
                          <small class="lg-ed-expts" data-expts="${escAttr(b.id)}">+${exVal * 4}</small>
                        </td>
                        <td class="ed-ops">
                          <small class="lg-ed-sum ${pv.over ? 'over' : (pv.allClear ? 'full' : '')}" data-sum="${escAttr(b.id)}">${pv.modSum}/520</small>
                          <button type="button" class="chip lg-sprint-row-draft" data-bot="${escAttr(b.id)}">冲刺</button>
                        </td>
                      </tr>`
                  }
                  const alreadySprinted = Boolean(b.all_clear) && b.all_clear_day >= 0 && b.all_clear_day <= lockedDays
                  return `
                    <tr>
                      <td><b>${escapeHtml(b.name)}</b> <small class="muted">${escapeHtml(b.grade || '')}</small></td>
                      ${(b.cum_hw || []).map((v, i) => {
                        const dv = (b.daily_deltas || [])[i] || 0
                        const tag = (b.daily_tags || [])[i] || ''
                        const tagCls = tag === '赶工' ? 'crunch'
                          : (tag === '拖拉' ? 'slack'
                            : (tag === '全清' ? 'ac'
                              : (tag === '每日' ? 'daily' : '')))
                        const dayCls = i < lockedDays ? 'locked' : (i === todayIdx ? 'today' : '')
                        return `<td class="${tagCls} ${dayCls}"><b>${v}</b><small>+${dv}${tag && tag !== '常规' ? ` ${tag}` : ''}</small></td>`
                      }).join('')}
                      <td><b>${b.exam_score}分</b><small>（+${b.exam_score * 4}）</small></td>
                      ${canEditSched ? `
                        <td>
                          <button type="button" class="chip lg-sprint-one" data-bot="${escAttr(b.id)}"
                            ${alreadySprinted ? 'title="该同学已于今日或之前完成全部周作业"' : ''}>
                            ${alreadySprinted ? '已冲刺' : '冲刺完成'}
                          </button>
                        </td>` : ''}
                    </tr>`
                }).join('')}
              </tbody>
            </table>
          </div>
        </section>` : ''}
    `

    el.querySelectorAll('[data-week]').forEach((btn) =>
      btn.addEventListener('click', () => {
        schedEditing = false
        schedDraft = null
        selectedWeek = btn.dataset.week
        loadAll()
      }))

    const startBtn = el.querySelector('#lg-exam-start')
    if (startBtn) startBtn.addEventListener('click', openExam)
    const revBtn = el.querySelector('#lg-exam-review')
    if (revBtn) revBtn.addEventListener('click', openExam)
    const pvBtn = el.querySelector('#lg-exam-preview')
    if (pvBtn) pvBtn.addEventListener('click', openTeacherPreview)
    const regenBtn = el.querySelector('#lg-regen-sched')
    if (regenBtn) regenBtn.addEventListener('click', async () => {
      regenBtn.disabled = true
      try {
        board = await api.leagueScheduleRegenerate({ user: targetUser, weekStart: board.week_start })
        schedEditing = false
        schedDraft = null
        toast('已重新随机生成本周 7 天预置轨迹')
        render()
      } catch (e) {
        regenBtn.disabled = false
        alert('生成失败：' + e.message)
      }
    })

    const editSchedBtn = el.querySelector('#lg-edit-sched')
    if (editSchedBtn) editSchedBtn.addEventListener('click', () => {
      schedDraft = {}
      for (const b of dailySched) {
        schedDraft[b.id] = {
          daily_deltas: [...(b.daily_deltas || [0, 0, 0, 0, 0, 0, 0])],
          exam_score: b.exam_score || 0,
        }
      }
      schedEditing = true
      render()
    })

    const cancelSchedBtn = el.querySelector('#lg-cancel-sched')
    if (cancelSchedBtn) cancelSchedBtn.addEventListener('click', () => {
      schedEditing = false
      schedDraft = null
      render()
    })

    function refreshDraftRowDom(botId) {
      const b = dailySched.find((x) => x.id === botId)
      const dr = schedDraft && schedDraft[botId]
      if (!b || !dr) return
      const pv = computeRowPreview(dr.daily_deltas, lockedDays, dailyReserve, b.all_clear, b.all_clear_day)
      for (let i = lockedDays; i < 7; i += 1) {
        const cumEl = el.querySelector(`[data-cum="${CSS.escape(`${botId}:${i}`)}"]`)
        if (cumEl) cumEl.textContent = String(pv.cum[i])
      }
      const sumEl = el.querySelector(`[data-sum="${CSS.escape(botId)}"]`)
      if (sumEl) {
        sumEl.textContent = `${pv.modSum}/520`
        sumEl.classList.toggle('over', pv.over)
        sumEl.classList.toggle('full', pv.allClear)
      }
    }

    el.querySelectorAll('.lg-ed-in').forEach((inp) => {
      inp.addEventListener('input', () => {
        const botId = inp.dataset.bot
        const dayIdx = Number(inp.dataset.day)
        if (!schedDraft || !schedDraft[botId]) return
        const val = Math.max(0, Math.round(Number(inp.value) || 0))
        schedDraft[botId].daily_deltas[dayIdx] = val
        refreshDraftRowDom(botId)
      })
    })

    el.querySelectorAll('.lg-ed-exam').forEach((inp) => {
      inp.addEventListener('input', () => {
        const botId = inp.dataset.bot
        if (!schedDraft || !schedDraft[botId]) return
        const val = Math.max(0, Math.min(100, Math.round(Number(inp.value) || 0)))
        schedDraft[botId].exam_score = val
        const ptsEl = el.querySelector(`[data-expts="${CSS.escape(botId)}"]`)
        if (ptsEl) ptsEl.textContent = `+${val * 4}`
      })
    })

    el.querySelectorAll('.lg-sprint-row-draft').forEach((btn) => {
      btn.addEventListener('click', () => {
        const botId = btn.dataset.bot
        if (!schedDraft || !schedDraft[botId]) return
        schedDraft[botId].daily_deltas = buildSprintDeltas(
          schedDraft[botId].daily_deltas, lockedDays, dailyReserve,
        )
        render()
      })
    })

    const sprintAllDraftBtn = el.querySelector('#lg-sprint-all-draft')
    if (sprintAllDraftBtn) sprintAllDraftBtn.addEventListener('click', () => {
      if (!schedDraft) return
      for (const b of dailySched) {
        if (!schedDraft[b.id]) continue
        schedDraft[b.id].daily_deltas = buildSprintDeltas(
          schedDraft[b.id].daily_deltas, lockedDays, dailyReserve,
        )
      }
      render()
    })

    const saveSchedBtn = el.querySelector('#lg-save-sched')
    if (saveSchedBtn) saveSchedBtn.addEventListener('click', async () => {
      if (!schedDraft) return
      const botsPayload = []
      for (const b of dailySched) {
        const dr = schedDraft[b.id]
        if (!dr) continue
        const modSum = dr.daily_deltas.reduce((a, v) => a + Math.max(0, Math.round(Number(v) || 0)), 0)
        if (modSum > HW_MOD_MAX) {
          alert(`${b.name} 7 天作业模块分合计 ${modSum} 超过上限 ${HW_MOD_MAX}，请先调小待完成日期的分值`)
          return
        }
        botsPayload.push({
          id: b.id,
          daily_deltas: dr.daily_deltas.map((v) => Math.max(0, Math.round(Number(v) || 0))),
          exam_score: Math.max(0, Math.min(100, Math.round(Number(dr.exam_score) || 0))),
        })
      }
      saveSchedBtn.disabled = true
      try {
        board = await api.leagueSchedulePut({
          user: targetUser,
          weekStart: board.week_start,
          bots: botsPayload,
        })
        schedEditing = false
        schedDraft = null
        toast('已保存 7 天预置分数，排行榜已同步更新')
        render()
      } catch (e) {
        saveSchedBtn.disabled = false
        alert('保存失败：' + e.message)
      }
    })

    const sprintAllBtn = el.querySelector('#lg-sprint-all')
    if (sprintAllBtn) sprintAllBtn.addEventListener('click', async () => {
      sprintAllBtn.disabled = true
      try {
        board = await api.leagueScheduleSprint({
          user: targetUser,
          weekStart: board.week_start,
        })
        toast('已为全员安排冲刺完成（已过日期不变，后续已预留每日学习分）')
        render()
      } catch (e) {
        sprintAllBtn.disabled = false
        alert('冲刺设置失败：' + e.message)
      }
    })

    el.querySelectorAll('.lg-sprint-one').forEach((btn) => {
      btn.addEventListener('click', async () => {
        const botId = btn.dataset.bot
        btn.disabled = true
        try {
          board = await api.leagueScheduleSprint({
            user: targetUser,
            weekStart: board.week_start,
            botIds: [botId],
          })
          const b = (board.daily_schedule || []).find((x) => x.id === botId)
          toast(`已为 ${b ? b.name : botId} 安排冲刺完成（后续已预留每日学习分）`)
          render()
        } catch (e) {
          btn.disabled = false
          alert('冲刺设置失败：' + e.message)
        }
      })
    })

    const stuSel = el.querySelector('#lg-stu-sel')
    if (stuSel) stuSel.addEventListener('change', () => {
      schedEditing = false
      schedDraft = null
      targetUser = stuSel.value
      selectedWeek = ''
      loadAll()
    })
    const saveCfg = el.querySelector('#lg-save-cfg')
    if (saveCfg) saveCfg.addEventListener('click', async () => {
      try {
        settings = await api.leagueSettingsPut({
          difficulty: el.querySelector('#lg-diff-sel').value,
          exam_open_override: el.querySelector('#lg-exam-open').checked,
          enabled: el.querySelector('#lg-enabled').checked,
        })
        toast('排位调控已保存')
        loadAll()
      } catch (e) {
        alert('保存失败：' + e.message)
      }
    })
  }

  async function openTeacherPreview() {
    try {
      const data = await api.leagueExamPreview({ user: targetUser, weekStart: board.week_start })
      activeExam = { ...data, isTeacherPreview: true, submitted: true }
      examAnswers = {}
      renderExamView()
    } catch (e) {
      alert('加载周考预览失败：' + e.message)
    }
  }

  async function openExam() {
    try {
      const data = await api.leagueExamStart(board.week_start)
      activeExam = data
      examAnswers = data.answers || {}
      examStartedAt = Date.now()
      renderExamView()
    } catch (e) {
      alert(e.message)
    }
  }

  function renderExamView() {
    const data = activeExam
    const qs = data.questions || []
    const isPreview = Boolean(data.isTeacherPreview)
    const isReview = Boolean(data.submitted)
    const limitSec = data.time_limit_sec || 720

    el.innerHTML = `
      <div class="view-head">
        <h1>${isPreview ? '本周线上周考题目预览' : '本周线上周考'}（${escapeHtml(data.week_start)}）</h1>
        <p>${isPreview
          ? `共 ${qs.length} 题 · 学生在线作答（限时 12 分钟，自动判分，错词回流错词本）· 下方含标准答案与解析`
          : (isReview
            ? `得分 <b>${data.score} 分</b>（对 ${data.correct_n}/${data.total_n} 题 · 周榜 +${data.score * 4} 分）`
            : `共 ${qs.length} 题 · 限时 12 分钟 · <b id="lg-timer">12:00</b> · 仅首考计榜`)}</p>
      </div>
      <div class="lg-exam-list">
        ${qs.map((q, idx) => {
          const ua = String(examAnswers[q.id] ?? q.user_answer ?? '')
          const okCls = isReview && !isPreview ? (q.correct ? 'ok' : 'bad') : ''
          return `
            <div class="card lg-q ${okCls}">
              <div class="lg-q-head">
                <span class="lg-q-no">第 ${idx + 1} 题</span>
                <span class="lg-q-tag">${escapeHtml(q.tag || '')}</span>
                ${isPreview
                  ? `<b class="lg-q-res">标准答案：${escapeHtml(q.answer || '')}</b>`
                  : (isReview ? `<b class="lg-q-res">${q.correct ? '正确' : `正确答案：${escapeHtml(q.answer || '')}`}</b>` : '')}
              </div>
              <p class="lg-q-stem">${escapeHtml(q.stem || '')}</p>
              ${q.kind === 'vocab_spell'
                ? `<input class="lg-spell-in" data-qid="${escAttr(q.id)}" value="${escAttr(ua)}" placeholder="输入完整英文单词" ${isReview ? 'disabled' : ''}/>`
                : `<div class="lg-opts">${(q.options || []).map((opt, oi) => {
                    const letter = 'ABCD'[oi]
                    const checked = ua.toUpperCase() === letter
                    return `<label class="lg-opt ${checked ? 'picked' : ''}">
                      <input type="radio" name="q_${escAttr(q.id)}" value="${letter}" ${checked ? 'checked' : ''} ${isReview ? 'disabled' : ''}/>
                      <span>${escapeHtml(opt)}</span>
                    </label>`
                  }).join('')}</div>`}
              ${isReview && q.explain ? `<p class="lg-q-exp">解析：${escapeHtml(q.explain)}</p>` : ''}
            </div>`
        }).join('')}
      </div>
      <div class="chip-row" style="margin-top:16px">
        ${isReview
          ? '<button type="button" class="btn-primary" id="lg-exam-back">返回周排位榜</button>'
          : '<button type="button" class="btn-primary" id="lg-exam-submit">交卷并刷新排名</button><button type="button" class="chip" id="lg-exam-back">暂离返回</button>'}
      </div>
    `

    el.querySelectorAll('.lg-spell-in').forEach((inp) =>
      inp.addEventListener('input', () => { examAnswers[inp.dataset.qid] = inp.value.trim() }))
    el.querySelectorAll('input[type="radio"]').forEach((r) =>
      r.addEventListener('change', () => {
        const qid = r.name.slice(2)
        examAnswers[qid] = r.value
        r.closest('.lg-opts')?.querySelectorAll('.lg-opt').forEach((l) =>
          l.classList.toggle('picked', l.querySelector('input').checked))
      }))

    const backBtn = el.querySelector('#lg-exam-back')
    if (backBtn) backBtn.addEventListener('click', () => {
      clearTimer()
      activeExam = null
      loadAll()
    })

    const subBtn = el.querySelector('#lg-exam-submit')
    if (subBtn) {
      const doSubmit = async (isTimeout = false) => {
        const dur = Math.max(1, Math.round((Date.now() - examStartedAt) / 1000))
        if (!isTimeout) {
          const unanswered = qs.filter((q) => !String(examAnswers[q.id] ?? '').trim()).length
          const leftSec = Math.max(0, limitSec - dur)
          if (unanswered > 0 && leftSec > 15) {
            if (!confirm(`还有 ${unanswered} 道题未作答（剩余约 ${Math.ceil(leftSec / 60)} 分钟），确定现在交卷吗？`)) {
              return
            }
          } else if (dur < 240 && leftSec > 180 && qs.length >= 10) {
            if (!confirm(`目前仅用时 ${Math.floor(dur / 60)}分${dur % 60}秒（还剩约 ${Math.ceil(leftSec / 60)} 分钟），建议先检查一遍单词拼写与语法题。确定现在交卷吗？`)) {
              return
            }
          }
        }
        clearTimer()
        subBtn.disabled = true
        try {
          const res = await api.leagueExamSubmit({
            weekStart: data.week_start,
            answers: examAnswers,
            durationSec: dur,
          })
          activeExam = {
            ...data,
            submitted: true,
            score: res.score,
            correct_n: res.correct_n,
            total_n: res.total_n,
            questions: res.questions,
          }
          if (res.board) board = res.board
          toast(`交卷完成：${res.score} 分（+${res.exam_points} 排位分）`)
          renderExamView()
        } catch (e) {
          subBtn.disabled = false
          alert('交卷失败：' + e.message)
        }
      }
      subBtn.addEventListener('click', () => doSubmit(false))
      const timerEl = el.querySelector('#lg-timer')
      examTimer = setInterval(() => {
        const left = Math.max(0, limitSec - Math.floor((Date.now() - examStartedAt) / 1000))
        if (timerEl) {
          timerEl.textContent = `${String(Math.floor(left / 60)).padStart(2, '0')}:${String(left % 60).padStart(2, '0')}`
        }
        if (left <= 0) doSubmit(true)
      }, 1000)
    }
  }

  await loadAll()
}
