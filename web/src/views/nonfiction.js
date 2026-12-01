import { api } from '../api.js'
import { escapeHtml, escAttr } from '../render.js'
import { createLookupLayer } from './library/lookup.js'
import { toast } from '../toast.js'

/**
 * Non-Fiction FCE 短文精读：
 * - 每周 3 篇（约 320–400 词，NCE 2 倍长度），按周分组；
 * - 正文支持双击/划词即查 ECDICT 释义 + 词光插画 + TTS 发音；
 * - 文末 2 道标准 FCE Part 5 风格四选一理解题，交卷即出分与详解。
 */
export async function mountNonfiction(el, { role = 'student' } = {}) {
  let listData = null
  let curArt = null
  let answers = {}
  let startedAt = 0
  let lookup = null

  function destroyLookup() {
    if (lookup) {
      lookup.destroy()
      lookup = null
    }
  }

  async function loadList() {
    destroyLookup()
    curArt = null
    el.innerHTML = '<div class="view-head"><h1>📰 Non-Fiction 精读</h1><p>加载中…</p></div>'
    try {
      listData = await api.nonfictionList()
      renderList()
    } catch (e) {
      el.innerHTML = `<div class="view-head"><h1>📰 Non-Fiction 精读</h1><p style="color:#b42318">加载失败：${escapeHtml(e.message)}</p></div>`
    }
  }

  function renderList() {
    const items = (listData && listData.items) || []
    const byWeek = new Map()
    for (const it of items) {
      const w = Number(it.week || 1)
      if (!byWeek.has(w)) byWeek.set(w, [])
      byWeek.get(w).push(it)
    }
    const groups = [...byWeek.entries()].sort((a, b) => a[0] - b[0]).map(([w, arr]) => {
      const doneN = arr.filter((x) => x.done).length
      return `
        <section class="nf-week-sec">
          <div class="nf-week-head">
            <h3>第 ${w} 周 · Non-Fiction 精读（${doneN}/${arr.length} 篇）</h3>
          </div>
          <div class="nf-cards">
            ${arr.map((a) => `
              <button type="button" class="card nf-card ${a.done ? 'done' : ''}" data-aid="${escAttr(a.id)}">
                <div class="nf-card-top">
                  <span class="nf-topic">${escapeHtml(a.topic)}</span>
                  <span class="nf-meta">${a.word_count} 词 · ${a.question_count} 题</span>
                </div>
                <b class="nf-title">${escapeHtml(a.title)}</b>
                <p class="nf-sub">${escapeHtml(a.subtitle || '')}</p>
                <div class="nf-foot">
                  ${a.done
                    ? `<span class="nf-done-tag">✓ 已完成 · ${a.correct_n}/${a.total_n} 正确</span>`
                    : '<span class="nf-todo-tag">开始阅读 ›</span>'}
                </div>
              </button>`).join('')}
          </div>
        </section>`
    }).join('')

    el.innerHTML = `
      <div class="view-head">
        <h1>📰 Non-Fiction 精读（FCE 阅读强化）</h1>
        <p>每周 3 篇科普/文化/科技短文（约 NCE 2 倍长度），双击或划选任意单词可直接查词与发音，文末配 2 道 FCE 风格理解题。已完成 <b>${listData?.done_count || 0}/${listData?.total || 0}</b> 篇。</p>
      </div>
      ${groups || '<p class="muted">暂无文章</p>'}
    `
    el.querySelectorAll('[data-aid]').forEach((btn) =>
      btn.addEventListener('click', () => openArticle(btn.dataset.aid)))
  }

  async function openArticle(id) {
    destroyLookup()
    el.innerHTML = '<div class="view-head"><h1>📰 加载文章中…</h1></div>'
    try {
      curArt = await api.nonfictionGet(id)
      answers = (curArt.attempt && curArt.attempt.answers) ? { ...curArt.attempt.answers } : {}
      startedAt = Date.now()
      renderArticle()
    } catch (e) {
      alert('打开失败：' + e.message)
      loadList()
    }
  }

  function renderArticle(result = null) {
    destroyLookup()
    const a = curArt
    const paras = String(a.body || '').split(/\n\s*\n/).filter(Boolean)
    const done = Boolean(result || a.attempt)
    const qs = result ? result.questions : (a.questions || [])
    const correctN = result ? result.correct_n : (a.attempt?.correct_n ?? 0)
    const totalN = result ? result.total_n : (a.attempt?.total_n ?? qs.length)

    el.innerHTML = `
      <div class="nf-reader-head">
        <button type="button" class="chip" id="nf-back">‹ 返回列表</button>
        <span class="nf-topic">${escapeHtml(a.topic)}</span>
        <span class="muted">第 ${a.week} 周 · ${a.word_count} 词 · 双击/划词可查单词</span>
      </div>
      <article class="card nf-article" id="nf-passage">
        <h2>${escapeHtml(a.title)}</h2>
        ${a.subtitle ? `<p class="nf-art-sub">${escapeHtml(a.subtitle)}</p>` : ''}
        <div class="nf-body">
          ${paras.map((p) => `<p>${escapeHtml(p)}</p>`).join('')}
        </div>
      </article>
      <section class="card nf-quiz">
        <div class="nf-quiz-head">
          <h3>📝 FCE 风格阅读理解（${qs.length} 题）</h3>
          ${done ? `<b class="nf-score">得分：${correctN}/${totalN}</b>` : ''}
        </div>
        ${qs.map((q, i) => {
          const picked = String(answers[q.id] ?? q.user_answer ?? '').toUpperCase()
          const isOk = done && (q.correct != null ? q.correct : picked === String(q.answer || '').toUpperCase())
          return `
            <div class="nf-q ${done ? (isOk ? 'ok' : 'bad') : ''}">
              <p class="nf-q-stem"><b>Q${i + 1}.</b> ${escapeHtml(q.stem || '')}</p>
              <div class="lg-opts">
                ${(q.options || []).map((opt, oi) => {
                  const letter = 'ABCD'[oi]
                  const ch = picked === letter
                  return `<label class="lg-opt ${ch ? 'picked' : ''}">
                    <input type="radio" name="nf_${escAttr(q.id)}" value="${letter}" ${ch ? 'checked' : ''}/>
                    <span>${escapeHtml(opt)}</span>
                  </label>`
                }).join('')}
              </div>
              ${done && q.explain ? `<p class="lg-q-exp">${isOk ? '✓ 回答正确 · ' : `✗ 正确答案 ${escapeHtml(q.answer || '')} · `}${escapeHtml(q.explain)}</p>` : ''}
            </div>`
        }).join('')}
        <div class="chip-row" style="margin-top:14px">
          <button type="button" class="btn-primary" id="nf-submit">${done ? '重新提交核对' : '提交答案'}</button>
          <button type="button" class="chip" id="nf-back-2">返回列表</button>
        </div>
      </section>
    `

    // 复用泛读馆划词/双击查词浮层（ECDICT + 词光 + TTS）
    const passageEl = el.querySelector('#nf-passage')
    if (passageEl) {
      lookup = createLookupLayer(passageEl, { directLookupOnDouble: true, feature: 'nonfiction' })
    }

    el.querySelector('#nf-back')?.addEventListener('click', loadList)
    el.querySelector('#nf-back-2')?.addEventListener('click', loadList)
    el.querySelectorAll('input[type="radio"]').forEach((r) =>
      r.addEventListener('change', () => {
        const qid = r.name.slice(3)
        answers[qid] = r.value
        r.closest('.lg-opts')?.querySelectorAll('.lg-opt').forEach((l) =>
          l.classList.toggle('picked', l.querySelector('input').checked))
      }))
    el.querySelector('#nf-submit')?.addEventListener('click', async () => {
      if (role === 'teacher') {
        toast('教师预览模式（不记入学生作答）')
      }
      const dur = Math.max(1, Math.round((Date.now() - startedAt) / 1000))
      try {
        const res = await api.nonfictionSubmit(a.id, { answers, durationSec: dur })
        toast(`已完成：对 ${res.correct_n}/${res.total_n} 题`)
        renderArticle(res)
      } catch (e) {
        alert('提交失败：' + e.message)
      }
    })
  }

  await loadList()
}
