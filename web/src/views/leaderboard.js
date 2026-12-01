import { api } from '../api.js'
import { escapeHtml, escAttr } from '../render.js'
import { toast } from '../toast.js'

const MEDALS = ['🥇', '🥈', '🥉']
const DIFF_LABELS = {
  gentle: '温和（0.88x）',
  standard: '标准（1.0x）',
  hard: '冲刺（1.10x）',
}

/**
 * 嵌入学生课程表（timetable.js）与教师计划看板（plan.js）的紧凑排位面板。
 * 展示本周排名、分项（作业+周考）、距前一名分差、上两周历史摘要，以及直达完整榜按钮。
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
      ${escapeHtml(tag)} <b>#${w.my_rank}</b> · ${w.my_total}分${w.all_clear ? ' 🏅' : ''}
    </span>`
  }).join('')

  host.innerHTML = `
    <section class="lg-mini card">
      <div class="lg-mini-head">
        <div class="lg-mini-left">
          <span class="lg-rank-badge">#${board.my_rank} / ${board.total_players}</span>
          <div>
            <div class="lg-mini-title">
              🏆 ${role === 'teacher' ? `${escapeHtml(me.name || student)} ` : ''}本周冲刺排位：<b>${me.total || 0}</b> 分
              <small>（作业 ${me.hw_points || 0}/600 · 周考 ${me.exam_score != null ? `${me.exam_points}/400` : '未考'}）</small>
            </div>
            <div class="lg-mini-sub">
              ${escapeHtml(board.chase_text || '')}
              ${!me.all_clear && remN > 0 ? ` · 再清 <b>${remN}</b> 项解锁全清满贯奖 +80 分` : (me.all_clear ? ' · 🏅 已获本周全清满贯奖' : '')}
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
              ${MEDALS[i] || `#${i + 1}`} ${escapeHtml(e.avatar || '')} ${escapeHtml(e.name)} <b>${e.total}</b>
            </span>`).join('')}
        </div>
        <div class="lg-mini-hist">${histChips}</div>
      </div>
    </section>`
}

/** 完整排位榜 + 历史周榜 + 周排位验收考 + 教师调控面板。 */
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

  el.innerHTML = '<div class="view-head"><h1>🏆 周排位榜</h1><p>加载中…</p></div>'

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
      el.innerHTML = `<div class="view-head"><h1>🏆 周排位榜</h1><p style="color:#b42318">加载失败：${escapeHtml(e.message)}</p></div>`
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
    const tg = board.total_goal || {}
    const entries = board.entries || []

    const weekTabs = historyWeeks.map((w) => {
      const active = w.week_start === board.week_start
      const label = w.is_current_week ? `本周（${w.week_start.slice(5)}）` : `${w.week_start.slice(5)} ~ ${w.week_end.slice(5)}`
      return `<button type="button" class="chip ${active ? 'primary' : ''}" data-week="${escAttr(w.week_start)}">
        ${escapeHtml(label)} · #${w.my_rank}
      </button>`
    }).join('')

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
            提前开放本周排位赛
          </label>
          <label class="lg-chk">
            <input type="checkbox" id="lg-enabled" ${settings?.enabled !== false ? 'checked' : ''}/>
            学生端显示排位榜
          </label>
          <button type="button" class="btn-primary" id="lg-save-cfg">保存调控</button>
        </div>
        <p class="muted" style="margin:6px 0 0;font-size:12px">虚拟同学完全隔离于 league_* 独立表，不进入批改中心或真实成绩库；已自动生成过去 2 周历史快照（点上方周次可切换查看）。</p>
      </div>` : ''

    const examBtn = ex.submitted
      ? `<button type="button" class="chip" id="lg-exam-review">查看本周排位赛解析（${ex.score} 分 · ${ex.correct_n}/${ex.total_n}）</button>`
      : (ex.can_start && role !== 'teacher'
        ? `<button type="button" class="btn-primary" id="lg-exam-start">🚀 开始本周排位赛（20 题 / 12 分钟）</button>`
        : `<span class="lg-exam-hint">${escapeHtml(ex.hint || '')}</span>`)

    el.innerHTML = `
      <div class="view-head">
        <h1>🏆 周排位榜与排位验收考</h1>
        <p>周期 ${escapeHtml(board.week_start)} ~ ${escapeHtml(board.week_end)} · 总分 1000 = 平时作业 600（按本周模块等权 520 + 全清满贯奖 80）+ 周排位赛 400</p>
      </div>
      ${teacherBar}
      <div class="chip-row lg-week-tabs">${weekTabs}</div>

      <section class="lg-hero card">
        <div class="lg-hero-main">
          <div class="lg-hero-rank">${MEDALS[board.my_rank - 1] || `#${board.my_rank}`} <span>第 ${board.my_rank} 名</span></div>
          <div class="lg-hero-score">
            <b>${me.total || 0}</b><small> / 1000 分</small>
            <p>${escapeHtml(board.chase_text || '')}</p>
          </div>
        </div>
        <div class="lg-hero-exam">
          <div>
            <b>📝 周末排位验收考（400 分）</b>
            <p class="muted">自动抽本周新词/错词 + FCE 高频短语/语法题，零额外备题；仅首考计榜，错词自动回流错词本。</p>
          </div>
          <div>${examBtn}</div>
        </div>
      </section>

      <div class="lg-grid">
        <section class="card lg-table-card">
          <h3>🏅 本周小组积分榜</h3>
          <div class="lg-list">
            ${entries.map((e, idx) => `
              <div class="lg-row ${e.is_me ? 'is-me' : ''}">
                <span class="lg-pos">${MEDALS[idx] || `#${idx + 1}`}</span>
                <span class="lg-who">
                  <b>${escapeHtml(e.avatar || '')} ${escapeHtml(e.name)}</b>
                  ${e.is_me ? '<em class="lg-me-tag">我</em>' : `<small class="muted">${escapeHtml(e.style || '')}</small>`}
                  ${e.all_clear ? '<span class="lg-ac-tag" title="本周计划全部清零 +80 分">🏅全清</span>' : ''}
                </span>
                <span class="lg-split">
                  <small>作业 <b>${e.hw_points}</b></small>
                  <small>周考 <b>${e.exam_score != null ? `${e.exam_points} (${e.exam_score}分)` : '待考'}</b></small>
                </span>
                <b class="lg-total">${e.total}</b>
              </div>`).join('')}
          </div>
        </section>

        <section class="card lg-detail-card">
          <h3>📊 本周作业模块分（${hw.hw_points || 0} / 600）</h3>
          <p class="muted" style="font-size:12px;margin-top:0">按本周布置的 ${hw.total_modules || 0} 个模块等权计分（词汇按周达标率算 1 模块，不按词数刷分）</p>
          <div class="lg-mods">
            ${(hw.modules || []).map((m) => `
              <div class="lg-mod-row">
                <span>${m.icon} ${escapeHtml(m.name)}</span>
                <div class="lg-mod-bar"><i style="width:${m.pct}%"></i></div>
                <b>${m.points}/${m.max_points}</b>
              </div>`).join('') || '<p class="muted">本周暂未排计划项</p>'}
            <div class="lg-mod-row bonus ${hw.all_clear ? 'ok' : ''}">
              <span>🏅 周计划全清满贯奖</span>
              <small class="muted">${hw.all_clear ? '已解锁' : `还差 ${(hw.remaining_pool || []).length} 项`}</small>
              <b>${hw.all_clear_bonus || 0}/80</b>
            </div>
          </div>

          <h3 style="margin-top:18px">📣 班级近期动态</h3>
          <div class="lg-feed">
            ${(board.feed || []).map((f) => `
              <div class="lg-feed-item ${f.is_me ? 'me' : ''}">
                <span class="lg-feed-time">${escapeHtml(f.at || '')}</span>
                <span class="lg-feed-txt">${escapeHtml(f.avatar || '')} <b>${escapeHtml(f.who)}</b> ${escapeHtml(f.text)}</span>
                ${f.delta ? `<b class="lg-feed-delta">${escapeHtml(f.delta)}</b>` : ''}
              </div>`).join('') || '<p class="muted">暂无动态</p>'}
          </div>
        </section>
      </div>

      ${(tg.dims || []).length ? `
        <section class="card lg-goal-card">
          <div class="lg-goal-head">
            <h3>🎯 冲刺总目标等权进度（截止 ${escapeHtml(String(tg.deadline || '2026-12-31'))}）</h3>
            <b>综合 ${tg.percent}%</b>
          </div>
          <div class="lg-goal-dims">
            ${tg.dims.map((d) => `
              <div class="lg-gdim">
                <span>${d.icon} ${escapeHtml(d.name)}</span>
                <div class="lg-mod-bar"><i style="width:${d.pct}%"></i></div>
                <b>${d.pct}% <small>(${d.done}/${d.total})</small></b>
              </div>`).join('')}
          </div>
        </section>` : ''}
    `

    el.querySelectorAll('[data-week]').forEach((btn) =>
      btn.addEventListener('click', () => {
        selectedWeek = btn.dataset.week
        loadAll()
      }))

    const startBtn = el.querySelector('#lg-exam-start')
    if (startBtn) startBtn.addEventListener('click', openExam)
    const revBtn = el.querySelector('#lg-exam-review')
    if (revBtn) revBtn.addEventListener('click', openExam)

    const stuSel = el.querySelector('#lg-stu-sel')
    if (stuSel) stuSel.addEventListener('change', () => {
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
    const isReview = Boolean(data.submitted)
    const limitSec = data.time_limit_sec || 720

    el.innerHTML = `
      <div class="view-head">
        <h1>📝 本周排位验收考（${escapeHtml(data.week_start)}）</h1>
        <p>${isReview
          ? `得分 <b>${data.score} 分</b>（对 ${data.correct_n}/${data.total_n} 题 · 周榜 +${data.score * 4} 分）`
          : `共 ${qs.length} 题 · 限时 12 分钟 · <b id="lg-timer">12:00</b> · 仅首考计榜`}</p>
      </div>
      <div class="lg-exam-list">
        ${qs.map((q, idx) => {
          const ua = String(examAnswers[q.id] ?? q.user_answer ?? '')
          const okCls = isReview ? (q.correct ? 'ok' : 'bad') : ''
          return `
            <div class="card lg-q ${okCls}">
              <div class="lg-q-head">
                <span class="lg-q-no">第 ${idx + 1} 题</span>
                <span class="lg-q-tag">${escapeHtml(q.tag || '')}</span>
                ${isReview ? `<b class="lg-q-res">${q.correct ? '✓ 正确' : `✗ 正确答案：${escapeHtml(q.answer || '')}`}</b>` : ''}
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
      const doSubmit = async () => {
        clearTimer()
        subBtn.disabled = true
        const dur = Math.max(1, Math.round((Date.now() - examStartedAt) / 1000))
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
          toast(`🎉 交卷完成：${res.score} 分（+${res.exam_points} 排位分）`)
          renderExamView()
        } catch (e) {
          subBtn.disabled = false
          alert('交卷失败：' + e.message)
        }
      }
      subBtn.addEventListener('click', doSubmit)
      const timerEl = el.querySelector('#lg-timer')
      examTimer = setInterval(() => {
        const left = Math.max(0, limitSec - Math.floor((Date.now() - examStartedAt) / 1000))
        if (timerEl) {
          timerEl.textContent = `${String(Math.floor(left / 60)).padStart(2, '0')}:${String(left % 60).padStart(2, '0')}`
        }
        if (left <= 0) doSubmit()
      }, 1000)
    }
  }

  await loadAll()
}
