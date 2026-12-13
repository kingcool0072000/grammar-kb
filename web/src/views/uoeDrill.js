import { api } from '../api.js'
import { escapeHtml, escAttr } from '../render.js'
import { toast } from '../toast.js'
import { qaMantraHtml, errorTagBarHtml, bindErrorTagBars, bindStrikeouts } from '../components/sopTools.js'

const CAT_LABEL = {
  collocation: '固定搭配与短语动词',
  wordform: '词形变形高频微训练',
}

/**
 * FCE 语用微操学生练习页（固定搭配与短语动词 + 词形变形高频微训练，零 emoji）：
 * - 排入周计划（uoe_drill_ids）后对学生开放；教师可预览全部；
 * - 内置选项划掉（✗）、轻量可选 QA 口诀条、交卷后错题 10 秒 SOP 断点贴标。
 */
export async function mountUoeDrill(el, { role = 'student', defaultCategory = 'all' } = {}) {
  let listData = null
  let curSet = null
  let answers = {}
  let startedAt = 0
  let filterCat = defaultCategory
  let existingTags = new Map()

  async function loadList() {
    curSet = null
    el.innerHTML = '<div class="view-head"><h1>语用微操（搭配与词形）</h1><p>加载中…</p></div>'
    try {
      listData = await api.uoeDrillList()
      renderList()
    } catch (e) {
      el.innerHTML = `<div class="view-head"><h1>语用微操</h1><p style="color:#b42318">加载失败：${escapeHtml(e.message)}</p></div>`
    }
  }

  function renderList() {
    const allItems = (listData && listData.items) || []
    const items = filterCat === 'all' ? allItems : allItems.filter((x) => x.category === filterCat)
    const byCat = new Map()
    for (const it of items) {
      const c = it.category || 'collocation'
      if (!byCat.has(c)) byCat.set(c, [])
      byCat.get(c).push(it)
    }

    const groups = [...byCat.entries()].map(([cat, arr]) => {
      const doneN = arr.filter((x) => x.done).length
      return `
        <section class="nf-week-sec">
          <div class="nf-week-head">
            <h3>${escapeHtml(CAT_LABEL[cat] || cat)}（${doneN}/${arr.length} 组）</h3>
          </div>
          <div class="nf-cards">
            ${arr.map((s) => `
              <button type="button" class="card nf-card ${s.done ? 'done' : ''}" data-sid="${escAttr(s.id)}">
                <div class="nf-card-top">
                  <span class="nf-topic">${escapeHtml(CAT_LABEL[s.category] || s.category)}</span>
                  <span class="nf-meta">${s.question_count} 题</span>
                </div>
                <b class="nf-title">${escapeHtml(s.title)}</b>
                <p class="nf-sub">${escapeHtml(s.subtitle || '')}</p>
                <div class="nf-foot">
                  ${s.done
                    ? `<span class="nf-done-tag">已完成 · ${s.correct_n}/${s.total_n} 正确</span>`
                    : '<span class="nf-todo-tag">开始练习 ›</span>'}
                </div>
              </button>`).join('')}
          </div>
        </section>`
    }).join('')

    const emptyMsg = role === 'teacher'
      ? '<p class="muted">暂无题组，请前往「备课中心」管理固定搭配与词形微训练。</p>'
      : '<div class="card" style="padding:18px 20px"><p class="muted" style="margin:0">本周尚未排入固定搭配或词形变形微训练。老师在周计划中排课后，对应题组将在此自动开放。</p></div>'

    el.innerHTML = `
      <div class="view-head">
        <h1>语用微操（搭配与词形）</h1>
        <p>专攻 FCE Use of English 高频固定搭配、短语动词、否定前缀、词性后缀与单复数变形。${allItems.length ? `已开放 <b>${listData?.total || 0}</b> 组，已完成 <b>${listData?.done_count || 0}</b> 组。` : ''}</p>
      </div>
      ${allItems.length ? `
        <div class="chip-row" style="margin-bottom:14px">
          <button type="button" class="chip ${filterCat === 'all' ? 'ml-spd active' : ''}" data-fcat="all">全部（${allItems.length}）</button>
          <button type="button" class="chip ${filterCat === 'collocation' ? 'ml-spd active' : ''}" data-fcat="collocation">固定搭配与短语动词（${listData?.collocation_count || 0}）</button>
          <button type="button" class="chip ${filterCat === 'wordform' ? 'ml-spd active' : ''}" data-fcat="wordform">词形变形高频微训练（${listData?.wordform_count || 0}）</button>
        </div>` : ''}
      ${groups || emptyMsg}
    `
    el.querySelectorAll('[data-fcat]').forEach((btn) =>
      btn.addEventListener('click', () => {
        filterCat = btn.dataset.fcat
        renderList()
      }))
    el.querySelectorAll('[data-sid]').forEach((btn) =>
      btn.addEventListener('click', () => openSet(btn.dataset.sid)))
  }

  async function openSet(id) {
    el.innerHTML = '<div class="view-head"><h1>加载题组中…</h1></div>'
    try {
      const [s, tags] = await Promise.all([
        api.uoeDrillGet(id),
        api.sopListErrorTags({ source: 'uoe_drill', prefix: `${id}:` }).catch(() => ({ items: [] })),
      ])
      curSet = s
      existingTags = new Map((tags?.items || []).map((t) => [t.item_key, t]))
      answers = (curSet.attempt && curSet.attempt.answers) ? { ...curSet.attempt.answers } : {}
      startedAt = Date.now()
      renderSet()
    } catch (e) {
      alert('打开失败：' + e.message)
      loadList()
    }
  }

  function renderSet(result = null) {
    const s = curSet
    const done = Boolean(result || s.attempt)
    const qs = result ? result.questions : (s.questions || [])
    const correctN = result ? result.correct_n : (s.attempt?.correct_n ?? 0)
    const totalN = result ? result.total_n : (s.attempt?.total_n ?? qs.length)
    const skillId = s.category === 'wordform' ? 'wordform' : 'collocation'

    el.innerHTML = `
      <div class="nf-reader-head">
        <button type="button" class="chip" id="uoe-back">‹ 返回列表</button>
        <span class="nf-topic">${escapeHtml(CAT_LABEL[s.category] || s.category)}</span>
        <span class="muted">共 ${qs.length} 题</span>
      </div>
      <section class="card nf-quiz">
        <div class="nf-quiz-head">
          <div>
            <h2 style="margin:0;font-size:18px">${escapeHtml(s.title)}</h2>
            ${s.subtitle ? `<p class="muted" style="margin:4px 0 0;font-size:13px">${escapeHtml(s.subtitle)}</p>` : ''}
          </div>
          ${done ? `<b class="nf-score">得分：${correctN}/${totalN}</b>` : ''}
        </div>
        ${qs.map((q, i) => {
          const isWf = q.type === 'wordform' || !(q.options && q.options.length)
          const rawVal = String(answers[q.id] ?? q.user_answer ?? '')
          const picked = isWf ? rawVal : rawVal.toUpperCase()
          const isOk = done && (q.correct != null ? q.correct : (!isWf && picked === String(q.answer || '').toUpperCase()))
          const itemKey = `${s.id}:${q.id}`
          return `
            <div class="nf-q ${done ? (isOk ? 'ok' : 'bad') : ''}">
              <p class="nf-q-stem">
                <b>Q${i + 1}.</b>
                ${q.keyword ? `<span class="uoe-kw-badge">${escapeHtml(q.keyword)}</span>` : ''}
                ${escapeHtml(q.stem || '')}
              </p>
              ${isWf ? `
                <div class="ml-gap-row">
                  <input type="text" class="ml-gap-input" data-wf="${escAttr(q.id)}" value="${escAttr(picked)}" placeholder="输入变形后的完整英文单词"/>
                </div>
              ` : `
                <div class="lg-opts">
                  ${(q.options || []).map((opt, oi) => {
                    const letter = 'ABCD'[oi]
                    const ch = picked === letter
                    return `<label class="lg-opt ${ch ? 'picked' : ''}">
                      <input type="radio" name="uoe_${escAttr(q.id)}" value="${letter}" ${ch ? 'checked' : ''}/>
                      <span style="flex:1">${escapeHtml(opt)}</span>
                      <button type="button" class="sop-strike-btn" title="划掉此干扰项">✗</button>
                    </label>`
                  }).join('')}
                </div>
              `}
              ${done && (q.explain || q.answer) ? `<p class="lg-q-exp">${isOk ? '回答正确 · ' : `正确答案 ${escapeHtml(q.answer || '')} · `}${escapeHtml(q.explain || '')}</p>` : ''}
              ${done && !isOk ? errorTagBarHtml({
                source: 'uoe_drill',
                itemKey,
                atomicSkill: skillId,
                promptText: `${q.keyword ? `[${q.keyword}] ` : ''}${q.stem || ''}`,
                existing: existingTags.get(itemKey),
              }) : ''}
            </div>`
        }).join('')}

        ${!done ? qaMantraHtml('uoe') : ''}

        <div class="chip-row" style="margin-top:14px">
          <button type="button" class="btn-primary" id="uoe-submit">${done ? '重新提交核对' : '提交答案'}</button>
          <button type="button" class="chip" id="uoe-back-2">返回列表</button>
        </div>
      </section>
    `

    bindStrikeouts(el)
    bindErrorTagBars(el)

    el.querySelector('#uoe-back')?.addEventListener('click', loadList)
    el.querySelector('#uoe-back-2')?.addEventListener('click', loadList)
    el.querySelectorAll('input[type="radio"]').forEach((r) =>
      r.addEventListener('change', () => {
        const qid = r.name.slice(4)
        answers[qid] = r.value
        r.closest('.lg-opts')?.querySelectorAll('.lg-opt').forEach((l) =>
          l.classList.toggle('picked', l.querySelector('input').checked))
      }))
    el.querySelectorAll('input[data-wf]').forEach((inp) =>
      inp.addEventListener('input', () => {
        answers[inp.dataset.wf] = inp.value
      }))
    el.querySelector('#uoe-submit')?.addEventListener('click', async () => {
      const dur = Math.max(1, Math.round((Date.now() - startedAt) / 1000))
      try {
        const res = await api.uoeDrillSubmit(s.id, { answers, durationSec: dur })
        curSet.attempt = {
          answers: { ...answers },
          correct_n: res.correct_n,
          total_n: res.total_n,
          duration_sec: res.duration_sec,
          submitted_at: res.submitted_at,
        }
        toast(`已完成：对 ${res.correct_n}/${res.total_n} 题`)
        renderSet(res)
      } catch (e) {
        alert('提交失败：' + e.message)
      }
    })
  }

  const deepId = new URLSearchParams((location.hash.split('?')[1] || '')).get('id')
  if (deepId) {
    await openSet(deepId)
  } else {
    await loadList()
  }
}
