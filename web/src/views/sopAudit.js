import { api } from '../api.js'
import { escapeHtml, escAttr } from '../render.js'

const STATUS_LABEL = {
  gap: '覆盖缺口',
  alert: '需打补丁',
  ok: '正常',
}

const BREAK_SHORT = {
  process: '没按步骤（流程违规）',
  knowledge: '词句不认识（知识盲区）',
  trap: '掉进干扰坑（陷阱中招）',
}

const SOURCE_LABEL = {
  fce: 'FCE真题',
  micro_listen: '听力微精听',
  nonfiction: 'Non-Fiction',
  uoe_drill: '语用微操',
}

/**
 * 教师端 · 做题 SOP 覆盖率审计与断点诊断看板（零 emoji）。
 */
export async function mountSopAudit(el) {
  let students = ['malin']
  let user = 'malin'
  let days = 28

  try {
    const r = await api.users()
    const list = (r.users || []).filter((u) => u.role === 'student').map((u) => u.user)
    if (list.length) {
      students = list
      if (!students.includes(user)) user = students[0]
    }
  } catch { /* fallback malin */ }

  async function load() {
    el.innerHTML = '<div class="view-head"><h1>做题 SOP 与 5 大能力体检</h1><p>加载中…</p></div>'
    try {
      const data = await api.sopAudit({ user, days })
      render(data)
    } catch (e) {
      el.innerHTML = `<div class="view-head"><h1>做题 SOP 与 5 大能力体检</h1><p style="color:#b42318">加载失败：${escapeHtml(e.message)}</p></div>`
    }
  }

  function render(d) {
    const skills = d.skills || []
    const bps = d.breakpoints || []
    const trapTags = d.trap_tags || []
    const recent = d.recent_tags || []
    const skillNameMap = new Map(skills.map((s) => [s.id, s.label]))

    el.innerHTML = `
      <div class="view-head">
        <h1>做题 SOP 与 5 大能力体检</h1>
        <p>自动汇总近 ${d.days} 天（${escapeHtml(d.since)} 起）的 FCE 真题、Non-Fiction、听力微精听与语用微操数据，监控 5 大原子能力覆盖率与 3 类错题断点。</p>
      </div>

      <div class="chip-row" style="margin-bottom:14px;align-items:center">
        <a class="chip" href="#/prep">‹ 返回备课中心</a>
        <label class="muted" style="font-size:13px">学生
          <select id="sop-stu" style="margin-left:4px">
            ${students.map((s) => `<option value="${escAttr(s)}" ${s === user ? 'selected' : ''}>${escapeHtml(s)}</option>`).join('')}
          </select>
        </label>
        <div class="chip-row" style="margin-left:auto">
          ${[14, 28, 60].map((w) => `<button type="button" class="chip ${days === w ? 'ml-spd active' : ''}" data-days="${w}">近 ${w} 天</button>`).join('')}
        </div>
      </div>

      <section class="card" style="padding:16px 20px;margin-bottom:14px">
        <h3 style="margin:0 0 10px">一、5 大原子能力覆盖率与失分预警</h3>
        <div style="overflow-x:auto">
          <table class="lg-table">
            <thead>
              <tr>
                <th>底层原子能力</th>
                <th>对应 FCE 题型</th>
                <th>近 ${d.days} 天题量</th>
                <th>正确率</th>
                <th>错题占比</th>
                <th>状态</th>
                <th>定向补丁建议</th>
              </tr>
            </thead>
            <tbody>
              ${skills.map((s) => `
                <tr>
                  <td><b>${escapeHtml(s.label)}</b></td>
                  <td class="muted">${escapeHtml(s.parts)}</td>
                  <td>${s.total_q} 题</td>
                  <td>${s.accuracy != null ? `${s.accuracy}%（${s.correct_q}/${s.total_q}）` : '—'}</td>
                  <td>${s.wrong_q > 0 ? `${s.wrong_share}%（错 ${s.wrong_q} 题）` : '0%'}</td>
                  <td><span class="sop-badge sop-badge-${escAttr(s.status)}">${STATUS_LABEL[s.status] || s.status}</span></td>
                  <td>
                    <div style="font-size:12.5px;line-height:1.5">${escapeHtml(s.advice)}</div>
                    ${s.status !== 'ok' ? `<a class="chip" style="margin-top:4px;display:inline-block" href="#/${escAttr(s.patch_route)}">去备课/排课 ›</a>` : ''}
                  </td>
                </tr>`).join('')}
            </tbody>
          </table>
        </div>
      </section>

      <section class="card" style="padding:16px 20px;margin-bottom:14px">
        <h3 style="margin:0 0 8px">二、错题 SOP 断点分布（已贴标 ${d.tag_total} 题）</h3>
        <div class="sop-diag-box">${escapeHtml(d.top_diagnosis || '')}</div>
        <div class="sop-bp-grid">
          ${bps.map((b) => `
            <div class="sop-bp-card">
              <div class="sop-bp-top">
                <b>${escapeHtml(b.label)}</b>
                <span>${b.count} 题（${b.pct}%）</span>
              </div>
              <div class="sop-bp-bar"><div class="sop-bp-fill" style="width:${b.pct}%"></div></div>
            </div>`).join('')}
        </div>
        ${trapTags.length ? `
          <div style="margin-top:12px;font-size:13px">
            <b>高频干扰坑分布：</b>
            ${trapTags.map((t) => `<span class="chip" style="margin-right:6px">${escapeHtml(t.tag)} × ${t.count}</span>`).join('')}
          </div>` : ''}
      </section>

      <section class="card" style="padding:16px 20px">
        <h3 style="margin:0 0 10px">三、近期错题断点明细</h3>
        ${recent.length ? `
          <div style="overflow-x:auto">
            <table class="lg-table">
              <thead>
                <tr><th>时间</th><th>来源</th><th>原子能力</th><th>断点类型</th><th>坑点</th><th>题目摘要</th></tr>
              </thead>
              <tbody>
                ${recent.map((r) => `
                  <tr>
                    <td class="muted">${escapeHtml((r.created_at || '').slice(5, 16).replace('T', ' '))}</td>
                    <td>${escapeHtml(SOURCE_LABEL[r.source] || r.source)}</td>
                    <td>${escapeHtml(skillNameMap.get(r.atomic_skill) || r.atomic_skill)}</td>
                    <td>${escapeHtml(BREAK_SHORT[r.break_type] || r.break_type)}</td>
                    <td>${escapeHtml(r.trap_tag || '—')}</td>
                    <td style="max-width:320px;font-size:12.5px">${escapeHtml(r.prompt_text || r.item_key)}</td>
                  </tr>`).join('')}
              </tbody>
            </table>
          </div>` : '<p class="muted" style="margin:0">暂无错题贴标记录。学生在练习交卷后点选 10 秒错因即可在此汇总。</p>'}
      </section>
    `

    el.querySelector('#sop-stu')?.addEventListener('change', (e) => {
      user = e.target.value
      load()
    })
    el.querySelectorAll('[data-days]').forEach((btn) =>
      btn.addEventListener('click', () => {
        days = Number(btn.dataset.days) || 28
        load()
      }))
  }

  await load()
}
