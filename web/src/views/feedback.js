import { api } from '../api.js'
import { escapeHtml, escAttr } from '../render.js'

/**
 * 老师批改反馈瀑布流（近 7 天新反馈汇总，原路径可看全量反馈；零 emoji）。
 */
export async function mountFeedback(el, { role = 'student' } = {}) {
  let days = 7
  let students = ['malin']
  let targetUser = ''

  if (role === 'teacher') {
    targetUser = 'malin'
    try {
      const r = await api.users()
      const list = (r.users || []).filter((u) => u.role === 'student').map((u) => u.user)
      if (list.length) {
        students = list
        if (!students.includes(targetUser)) targetUser = students[0]
      }
    } catch { /* fallback */ }
  }

  async function load() {
    el.innerHTML = '<div class="view-head"><h1>老师批改反馈</h1><p>加载中…</p></div>'
    try {
      const data = await api.feedbackRecent({
        user: role === 'teacher' ? targetUser : undefined,
        days,
      })
      render(data)
    } catch (e) {
      el.innerHTML = `<div class="view-head"><h1>老师批改反馈</h1><p style="color:#b42318">加载失败：${escapeHtml(e.message)}</p></div>`
    }
  }

  function render(d) {
    const items = (d && d.items) || []
    el.innerHTML = `
      <div class="view-head">
        <h1>老师批改反馈</h1>
        <p>集中展示近 ${d.days} 天（${escapeHtml(d.since)} 起）各板块的最新批改评语与打分，点击卡片右下角可跳回原页面查看全量历史反馈。</p>
      </div>

      <div class="chip-row" style="margin-bottom:14px;align-items:center">
        ${role === 'teacher' ? `
          <a class="chip" href="#/prep">‹ 返回备课中心</a>
          <label class="muted" style="font-size:13px">学生
            <select id="fb-stu" style="margin-left:4px">
              ${students.map((s) => `<option value="${escAttr(s)}" ${s === targetUser ? 'selected' : ''}>${escapeHtml(s)}</option>`).join('')}
            </select>
          </label>` : ''}
        <div class="chip-row" style="margin-left:auto">
          ${[7, 14, 30].map((w) => `<button type="button" class="chip ${days === w ? 'ml-spd active' : ''}" data-days="${w}">近 ${w} 天</button>`).join('')}
        </div>
      </div>

      ${items.length ? `
        <div class="fb-waterfall">
          ${items.map((it) => `
            <article class="card fb-card">
              <div class="fb-card-top">
                <span class="nf-topic">${escapeHtml(it.category || '')}</span>
                <span class="muted" style="font-size:12px">${escapeHtml((it.graded_at || '').slice(5, 16).replace('T', ' '))}</span>
              </div>
              <div class="fb-card-head">
                <b>${escapeHtml(it.title || '')}</b>
                ${it.score != null && it.score !== '' ? `<span class="fb-score">${escapeHtml(String(it.score))}${typeof it.score === 'number' ? ' 分' : ''}</span>` : ''}
              </div>
              ${it.comment
                ? `<div class="fb-comment">${escapeHtml(it.comment)}</div>`
                : '<p class="muted" style="margin:6px 0 0;font-size:13px">老师已批改打分（无额外文字评语）</p>'}
              <div class="fb-card-foot">
                <a class="fb-link" href="${escAttr(it.href || '#/timetable')}">去原页面看全量反馈 ›</a>
              </div>
            </article>`).join('')}
        </div>
      ` : `
        <div class="card" style="padding:20px">
          <p class="muted" style="margin:0">近 ${d.days} 天暂无新的老师批改反馈。你可以切换「近 14 天 / 近 30 天」，或去各学习板块查看历史全量批改记录。</p>
        </div>
      `}
    `

    el.querySelector('#fb-stu')?.addEventListener('change', (e) => {
      targetUser = e.target.value
      load()
    })
    el.querySelectorAll('[data-days]').forEach((btn) =>
      btn.addEventListener('click', () => {
        days = Number(btn.dataset.days) || 7
        load()
      }))
  }

  await load()
}
