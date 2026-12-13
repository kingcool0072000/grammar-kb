import { escapeHtml, escAttr } from '../../fmt.js'
import { vocabPaperShort } from '../../fmt.js'
import { estimateWeeklyPlanMinutes } from '../taskBudget.js'
import { PLAN_ADD_TYPES, completionLine } from '../planAdd.js'

export const DAY = ['一', '二', '三', '四', '五', '六', '日']

export function hasPlanItems(tasks) {
  const t = tasks || {}
  return Boolean(
    (t.lectures || []).length || (t.hw_papers || []).length || (t.focus_kps || []).length
    || (t.video_units || []).length
    || (t.nce2_units || []).length || t.micro != null
    || (t.fce || []).length || (t.vocab_papers || []).length
    || (t.nonfiction_ids || []).length
    || (t.micro_listen_ids || []).length
    || (t.uoe_drill_ids || []).length
    || (t.think_ids || []).length
    || t.vocab_goal != null
    || Object.keys(t.reading || {}).length)
}

export function includesNum(arr, n) {
  return (arr || []).map(Number).includes(Number(n))
}

export function boostItemLabel(it, { boostPatterns, boostTopics, boostNodeMap }) {
  if (!it || it.type === 'retell') {
    const p = (boostPatterns || []).find((x) => Number(x.id) === Number(it?.pattern_id))
    return p ? `句型复述 · 第${p.lecture}讲 ${String(p.sentence || '').slice(0, 20)}`
      : `句型复述 #${it?.pattern_id ?? '?'}`
  }
  const t = (boostTopics || []).find((x) => x.topic_id === it.topic_id)
  const nodes = boostNodeMap.get(it.topic_id) || []
  const n = nodes.find((x) => x.key === it.node_key)
  if (t && n) return `背诵口诀卡 · ${t.emoji || '📘'} ${String(t.title).slice(0, 18)} / ${String(n.title || n.key).slice(0, 18)}`
  return `背诵口诀卡 · ${it.topic_id || '?'}/${it.node_key || '?'}`
}

export function renderBoostBodyHtml({
  items, boostType, boostTopic, boostNode, boostPattern,
  boostTopics, boostPatterns, boostNodeMap, readyToAdd,
}) {
  const itemLines = (items || []).map((it, idx) => `
    <div class="pe-boost-item">
      <span>⭐ ${escapeHtml(boostItemLabel(it, { boostPatterns, boostTopics, boostNodeMap }))}</span>
      <button class="chip pe-row-del" type="button" data-boost-del="${idx}">去掉</button>
    </div>`).join('')
  const picker = boostType === 'memory'
    ? `
      <select id="pe-boost-topic">
        <option value="">选择专题…</option>
        ${(boostTopics || []).filter((t) => t.published !== false).map((t) =>
          `<option value="${escAttr(t.topic_id)}" ${t.topic_id === boostTopic ? 'selected' : ''}>${escapeHtml(`${t.emoji || '📘'} ${t.title || t.topic_id}`.slice(0, 34))}</option>`).join('')}
      </select>
      ${boostTopic ? `
      <select id="pe-boost-node">
        <option value="">选择背诵卡节点…</option>
        ${(boostNodeMap.get(boostTopic) || []).map((n) =>
          `<option value="${escAttr(n.key)}" ${n.key === boostNode ? 'selected' : ''}>${escapeHtml(String(n.title || n.key).slice(0, 34))}</option>`).join('')
          || '<option value="" disabled>这个专题还没有带背诵卡的节点</option>'}
      </select>` : ''}`
    : `
      <select id="pe-boost-pattern">
        <option value="">选择句型…</option>
        ${(boostPatterns || []).map((p) =>
          `<option value="${p.id}" ${Number(boostPattern) === Number(p.id) ? 'selected' : ''}>${escapeHtml(`第${p.lecture ?? '?'}讲 ${String(p.sentence || '').slice(0, 20)}`)}</option>`).join('')}
      </select>`
  const loading = boostType === 'memory'
    ? (boostTopics == null ? '<p class="muted">专题列表加载中…</p>' : '')
    : (boostPatterns == null ? '<p class="muted">句型列表加载中…</p>' : '')
  return `
    <p class="pe-wiz-hint">本周的提升任务：背一张口诀卡，或复述一个句型。这一周任意一天做完都算。过了周日夜里再做，记在下一周。</p>
    <div class="pe-boost-items">${itemLines || '<p class="muted pe-empty">还没配提升任务。</p>'}</div>
    <div class="pe-boost-add">
      <label class="pe-speak"><input type="radio" name="pe-boost-type" value="memory" ${boostType === 'memory' ? 'checked' : ''}/> 口诀卡</label>
      <label class="pe-speak"><input type="radio" name="pe-boost-type" value="retell" ${boostType === 'retell' ? 'checked' : ''}/> 句型复述</label>
      ${loading}
      ${picker}
      <button class="btn-primary" id="pe-boost-add" type="button" ${readyToAdd ? '' : 'disabled'}>添加提升任务</button>
    </div>`
}

export function renderSkillMixHtml(list, tasks, vocabCount) {
  if (!list.length) return ''
  const c = { listen: 0, speak: 0, read: 0, write: 0 }
  for (const r of list) {
    if (r.type === 'micro_listen') c.listen += 1
    else if (r.type === 'nce2') { c.listen += 0.5; c.speak += 0.5 }
    else if (r.type === 'video') { c.listen += 0.5; c.speak += 0.5 }
    else if (r.type === 'fce_think') { c.speak += 0.5; c.write += 0.5 }
    else if (r.type === 'reading' || r.type === 'nonfiction') c.read += 1
    else if (r.type === 'fce') {
      const lb = String(r.label || '').toLowerCase()
      if (lb.includes('listening') || lb.includes('听力')) c.listen += 1
      else if (lb.includes('speaking') || lb.includes('口语')) c.speak += 1
      else if (lb.includes('writing') || lb.includes('写作')) c.write += 1
      else c.read += 1
    } else {
      c.write += 1
    }
  }
  const tot = c.listen + c.speak + c.read + c.write || 1
  const pct = (v) => Math.round((100 * v) / tot)
  const pL = pct(c.listen), pS = pct(c.speak), pR = pct(c.read)
  const pW = Math.max(0, 100 - pL - pS - pR)
  const bud = estimateWeeklyPlanMinutes(tasks, vocabCount)
  const budPct = Math.min(100, Math.round((bud.structuredMin / bud.budgetMin) * 100))
  const overDiff = bud.structuredMin - bud.budgetMin
  return `
    <div class="pe-skill-mix">
      <div class="pe-skill-mix-head">
        <b>本周听说读写比例</b>
        <span>
          <i class="sk-dot sk-l"></i>听 ${pL}% ·
          <i class="sk-dot sk-s"></i>说 ${pS}% ·
          <i class="sk-dot sk-r"></i>读 ${pR}% ·
          <i class="sk-dot sk-w"></i>写/词法 ${pW}%
        </span>
      </div>
      <div class="pe-skill-bar">
        ${pL ? `<span class="sk-seg sk-l" style="width:${pL}%"></span>` : ''}
        ${pS ? `<span class="sk-seg sk-s" style="width:${pS}%"></span>` : ''}
        ${pR ? `<span class="sk-seg sk-r" style="width:${pR}%"></span>` : ''}
        ${pW ? `<span class="sk-seg sk-w" style="width:${pW}%"></span>` : ''}
      </div>
      <div class="pe-budget-row ${bud.overBudget ? 'over' : ''}">
        <div class="pe-budget-head">
          <span>结构化预计耗时 <b>${bud.structuredMin} 分钟</b> / 建议 ≤${bud.budgetMin} 分钟${bud.readingMin ? `（另含课余泛读约 ${bud.readingMin} 分钟）` : ''}</span>
          ${bud.overBudget ? `<i class="pe-budget-warn">超出约 ${overDiff} 分钟，可适当减频</i>` : '<i class="pe-budget-ok">节奏合适（早 20×5 + 周末 90）</i>'}
        </div>
        <div class="pe-budget-bar"><i style="width:${budPct}%"></i></div>
      </div>
    </div>`
}

export function renderLecOptions({ r, lectures, hwPapers, lecTitle, takenOf }) {
  const pool = r.type === 'hw_paper' && hwPapers.length ? hwPapers : lectures
  const cur = Number(r.lecture)
  const opts = []
  if (!pool.some((l) => Number(l.number) === cur)) {
    opts.push(`<option value="${cur}" selected>${escapeHtml(lecTitle(cur))}</option>`)
  }
  for (const l of pool) {
    const n = Number(l.number)
    const taken = takenOf(r.type, n) && n !== cur
    opts.push(`<option value="${n}" ${n === cur ? 'selected' : ''} ${taken ? 'disabled' : ''}>${escapeHtml(lecTitle(n))}${taken ? '（已在清单）' : ''}</option>`)
  }
  return opts.join('')
}

export function renderFceOptions({ cur, fceParts, takenOf }) {
  return fceParts.map((p) => {
    const taken = takenOf('fce', p.label) && p.label !== cur
    return `<option value="${escAttr(p.label)}" ${p.label === cur ? 'selected' : ''} ${taken ? 'disabled' : ''}>${escapeHtml(p.label)}</option>`
  }).join('')
}

export function renderPaperOptions({ cur, papers, takenOf }) {
  return papers.map((p) => {
    const taken = takenOf('paper', p.paper_id) && p.paper_id !== cur
    const lab = vocabPaperShort(p.paper_id, p.level)
    return `<option value="${escAttr(p.paper_id)}" title="${escAttr(lab.full)}" ${p.paper_id === cur ? 'selected' : ''} ${taken ? 'disabled' : ''}>${escapeHtml(lab.short)}</option>`
  }).join('')
}

export function renderReadingEditHtml({ r, books }) {
  const b = books.find((x) => String(x.id) === String(r.book_id))
  const opts = b?.chapter_opts || []
  const cur = Array.isArray(r.chapters) ? r.chapters : []
  if (!opts.length) return '<p class="muted">这本书没有可选章节。</p>'
  return `<div class="pe-chchips">${opts.map((c) =>
    `<button type="button" class="chip pe-chchip ${cur.includes(c.idx) ? 'primary' : ''}" data-edit-ch="${c.idx}">第${c.no}章</button>`).join('')}</div>
    ${Array.isArray(r.chapters) ? '' : '<p class="pe-wiz-hint">这是以前按百分比排的。点一章，就改成按章选。</p>'}`
}

export function renderVocabFormHtml({ prefix, inList, count, hint }) {
  return `<div class="pe-vocab-row">
      <span>本周新掌握</span>
      <input id="${prefix}-n" type="number" min="1" max="5000" value="${count}">
      <span>个词</span>
      ${inList ? '' : '<button class="btn-primary" id="pe-vocab-add" type="button">放入清单</button>'}
    </div>
    <p class="pe-wiz-hint" id="${prefix}-hint">${escapeHtml(hint)}</p>`
}

export function renderRowHtml(r, { openKey, topicOn, editHtmlStr }) {
  const open = openKey === r.key
  return `<div class="pe-row ${open ? 'open' : ''}" data-row="${escAttr(r.key)}">
    <div class="pe-row-main">
      <div class="pe-row-title" title="${escAttr(r.full || r.title)}">${escapeHtml(r.title)}</div>
      ${r.sub ? `<span class="pe-done-line">${escapeHtml(r.sub)}</span>` : ''}
      <span class="pe-done-line">${escapeHtml(completionLine(r.type, { topicCounts: topicOn, mode: r.mode, count: r.count, taskMode: r.taskMode }))}</span>
      ${open ? `<div class="pe-edit" data-stop>${editHtmlStr}</div>` : ''}
    </div>
    <button class="chip pe-row-del" type="button" data-del="${escAttr(r.key)}">去掉</button>
  </div>`
}

export function renderAddPanelHtml({ addType, pickHtml }) {
  return `<div class="pe-add">
    <div class="pe-add-head"><b>添加</b>
      <button class="chip" id="pe-add-close" type="button">收起</button>
    </div>
    <div class="pe-type-grid">${PLAN_ADD_TYPES.map((t) =>
      `<button type="button" class="pe-type ${addType === t.id ? 'on' : ''}" data-type="${t.id}"><b>${escapeHtml(t.label)} ${t.skill ? `<span class="pe-type-sk">${escapeHtml(t.skill)}</span>` : ''}</b><i>${escapeHtml(t.hint)}</i></button>`).join('')}</div>
    <div id="pe-add-pick">${addType ? pickHtml : '<p class="pe-wiz-hint">先选一种。点具体内容就会进左边的清单，这时还没保存。</p>'}</div>
  </div>`
}

export function renderGenericPickHtml({ items, showAll }) {
  const filtered = showAll ? items : items.filter((it) => it.goalish)
  const use = filtered.length || showAll ? filtered : items
  const note = !showAll && !filtered.length && items.length
    ? '<p class="pe-wiz-hint">总目标里没有还没完成的，下面先列出全部。</p>' : ''
  if (!items.length) return '<p class="muted">没有可选项。先到备课里准备内容。</p>'
  return `${note}
    <label class="pe-speak"><input type="checkbox" id="pe-show-all" ${showAll ? 'checked' : ''}/> 显示全部（含已学、总目标以外）</label>
    <div class="pe-wiz-picks">${use.map((it) => {
      const isDone = Boolean(it.learned || /已学过|卷已考过|已做过|已学/.test(it.mark || ''))
      return `<label class="pe-chk-item ${it.taken ? 'taken' : (isDone ? 'learned' : 'unlearned')}" title="${escAttr(it.title || it.label)}">
        <input type="checkbox" data-pick="${escAttr(it.value)}" ${it.taken ? 'checked disabled' : ''}/>
        <span class="pe-chk-txt">${escapeHtml(it.label)}</span>
        ${it.taken ? '<em class="pe-tag-taken">已在本周</em>' : (isDone ? '<em class="pe-tag-learned">已学</em>' : (it.mark ? `<em class="pe-tag-meta">${escapeHtml(it.mark)}</em>` : '<em class="pe-tag-new">未学</em>'))}
      </label>`
    }).join('')}</div>`
}

export function renderReadingAddHtml({ books, readBook, readChapters, takenOf }) {
  const avail = books.filter((b) => !takenOf('reading', b.id))
  const b = books.find((x) => String(x.id) === String(readBook))
  const opts = b?.chapter_opts || []
  return `<select id="pe-add-book">
      <option value="">选择书目…</option>
      ${avail.map((book) => `<option value="${book.id}" ${String(readBook) === String(book.id) ? 'selected' : ''}>${escapeHtml(String(book.title || '').slice(0, 36))}</option>`).join('')}
    </select>
    ${b ? `<div class="pe-chchips">${opts.map((c) =>
      `<button type="button" class="chip pe-chchip ${readChapters.includes(c.idx) ? 'primary' : ''}" data-add-ch="${c.idx}">第${c.no}章</button>`).join('') || '<p class="muted">这本书没有可选章节。</p>'}</div>
      <button class="btn-primary" id="pe-read-add" type="button">放入清单</button>` : ''}`
}

export function renderVideoAddHtml({ videos, done, showAll, videoPick, takenOf }) {
  if (!videos.length) return '<p class="muted">还没有上架视频。先到备课里添加。</p>'
  const doneVids = new Set((done.videos || []).map(String))
  const list = showAll ? videos : videos.filter((v) => !takenOf('video', v.vid))
  return `<label class="pe-speak"><input type="checkbox" id="pe-show-all" ${showAll ? 'checked' : ''}/> 连本周已有的视频一起显示</label>
    <p class="pe-wiz-hint">可勾选 1 个或多个视频加入本周（绿底 = 已学过，白底 = 未学）。</p>
    <div class="pe-wiz-picks">${(list.length ? list : videos).map((v) => {
      const on = videoPick.includes(v.vid)
      const taken = takenOf('video', v.vid)
      const learned = doneVids.has(String(v.vid))
      return `<label class="pe-chk-item ${on ? 'on' : ''} ${taken ? 'taken' : (learned ? 'learned' : 'unlearned')}">
        <input type="checkbox" data-vid-pick="${escAttr(v.vid)}" ${on || taken ? 'checked' : ''} ${taken ? 'disabled' : ''}/>
        <span class="pe-chk-txt">${escapeHtml(String(v.title || v.vid).slice(0, 42))}</span>
        ${taken ? '<em class="pe-tag-taken">已在本周</em>' : (learned ? '<em class="pe-tag-learned">已学</em>' : '<em class="pe-tag-new">未学</em>')}
      </label>`
    }).join('')}</div>
    <div><button class="btn-primary" id="pe-vid-add" type="button" ${videoPick.length >= 1 ? '' : 'disabled'}>放入清单（已勾 ${videoPick.length} 个）</button></div>`
}

export function renderNce2AddHtml({ nce2Lessons, done, showAll, nce2Pick, nce2Task, takenOf }) {
  if (!nce2Lessons.length) return '<p class="muted">还没有可布置的 NCE2 听力课（有音频的课才会出现在这里）。</p>'
  const doneNce2 = new Set((done.nce2 || []).map(Number))
  const list = showAll ? nce2Lessons : nce2Lessons.filter((l) => !takenOf('nce2', l.id))
  return `<label class="pe-speak"><input type="checkbox" id="pe-show-all" ${showAll ? 'checked' : ''}/> 连本周已有的课一起显示</label>
    <p class="pe-wiz-hint">可勾选 1 课或多课加入本周（绿底 = 已学过，白底 = 未学）。跟读 = 听一句跟一句读，精听 = 只听不跟读。</p>
    <div class="pe-wiz-picks">${(list.length ? list : nce2Lessons).map((l) => {
      const on = nce2Pick.includes(Number(l.id))
      const taken = takenOf('nce2', l.id)
      const learned = doneNce2.has(Number(l.id))
      const words = Number(l.n_words) > 0 ? ` · ${Number(l.n_words)} 词` : ''
      return `<label class="pe-chk-item ${on ? 'on' : ''} ${taken ? 'taken' : (learned ? 'learned' : 'unlearned')}">
        <input type="checkbox" data-nce2-pick="${Number(l.id)}" ${on || taken ? 'checked' : ''} ${taken ? 'disabled' : ''}/>
        <span class="pe-chk-txt">第${l.id}课 ${escapeHtml(String(l.title || '').slice(0, 30))}${words}</span>
        ${taken ? '<em class="pe-tag-taken">已在本周</em>' : (learned ? '<em class="pe-tag-learned">已学</em>' : '<em class="pe-tag-new">未学</em>')}
      </label>`
    }).join('')}</div>
    <label class="pe-speak"><input type="radio" name="pe-nce2-task" value="shadow" ${nce2Task === 'shadow' ? 'checked' : ''}/> 听力跟读（默认）</label>
    <label class="pe-speak"><input type="radio" name="pe-nce2-task" value="listen" ${nce2Task === 'listen' ? 'checked' : ''}/> 仅精听</label>
    <div><button class="btn-primary" id="pe-nce2-add" type="button" ${nce2Pick.length >= 1 ? '' : 'disabled'}>放入清单（已勾 ${nce2Pick.length} 课）</button></div>`
}

export function renderMicroAddHtml({ tasks }) {
  const on = tasks.micro != null
  return `<p class="pe-wiz-hint">一组微练习 = 本周周一到周日各打一次卡（每天 3 题）。过了当天不能补。</p>
    <button type="button" class="chip pe-chchip ${on ? 'primary' : ''}" id="pe-micro-toggle" ${on ? 'disabled' : ''}>${on ? '已在本周' : '放入清单（一组）'}</button>`
}

export function renderEditorShellHtml({
  weekLabel, ws, student, skillMixHtmlStr, hasRows, rowsHtmlStr,
  addOpen, addPanelHtmlStr, warn, danger, boostOpen, boostBodyHtmlStr,
}) {
  return `
    <div class="plan-editor-mask"></div>
    <div class="plan-editor-body card pe-body pe-week">
      <h3>编辑本周 <i>· ${escapeHtml(weekLabel || ws)} · ${escapeHtml(student || '')}</i></h3>
      <div class="pe-lead-row">
        <p class="pe-lead">左边是这周要做的事，点一项就能改或去掉。右边是学生周一到周日课表上会看到的样子。</p>
        <button class="chip primary" id="pe-auto-fill" type="button" title="自动补齐：微练习 + 140 词 + 下 5 课 NCE2 + 2周1讲语法交替 + 下1个 FCE Part + 3 篇 Non-Fiction">一键填 FCE 标准周计划</button>
      </div>
      <div class="pe-layout">
        <div class="pe-main">
          ${skillMixHtmlStr}
          <div class="pe-list">
            ${hasRows
              ? rowsHtmlStr
              : '<p class="muted pe-empty">这周还没有安排。点下面的「添加」，把语法课、作业卷、本周要新掌握的词放进来。</p>'}
          </div>
          ${addOpen
            ? addPanelHtmlStr
            : '<button class="chip" id="pe-add-open" type="button">＋ 添加</button>'}
          <div class="pe-warn${danger ? ' pe-warn-danger' : ''}" id="pe-warn" ${warn ? '' : 'hidden'}>${escapeHtml(warn)}</div>
          <details class="pe-boost" id="pe-boost" ${boostOpen ? 'open' : ''}>
            <summary>⭐ 提升档 <i>排进本周即可，学生哪天做完都算</i></summary>
            <div class="pe-boost-body">${boostBodyHtmlStr}</div>
          </details>
          <div class="chip-row">
            <button class="btn-primary" id="pe-save" type="button">保存</button>
            <button class="chip" id="pe-cancel" type="button">取消</button>
          </div>
        </div>
        <aside class="pe-preview-card">
          <b>学生课表预览</b>
          <p class="pe-lead">右边是建议节奏，周一到周日用同一套摊法。这一周哪一天做完都算；过了周日夜里，这一周的进度就定了。</p>
          <div id="pe-preview-body"><p class="muted">正在按课表摊开…</p></div>
        </aside>
      </div>
    </div>`
}

export function renderPreviewDaysHtml(days) {
  return `<div class="pe-pv-grid">${(days || []).map((d, i) => {
    const lines = (d.tasks || []).map((t) => `<span>${escapeHtml(t.text || '')}</span>`).join('')
    return `<div class="pe-pv-day ${d.future ? 'future' : ''}"><b>周${DAY[i] || ''}</b>${lines || '<i>这天没有摊到任务</i>'}</div>`
  }).join('')}</div>`
}
