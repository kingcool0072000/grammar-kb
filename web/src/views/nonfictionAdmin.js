import { api } from '../api.js'
import { escapeHtml, escAttr } from '../render.js'
import { toast } from '../toast.js'

/** 教师版内容中心 · Non-Fiction 阅读素材管理（增删改 + 预览 + 查词与认真度分析）。 */
export async function mountNonfictionAdmin(el) {
  let items = []
  let tab = new URLSearchParams(location.hash.split('?')[1] || '').get('tab') || 'articles'
  let students = ['malin']
  let activeStudent = 'malin'
  let lookupData = null

  async function load() {
    el.innerHTML = '<div class="view-head"><h1>Non-Fiction 内容管理</h1><p>加载中…</p></div>'
    try {
      const [d, uRes] = await Promise.all([
        api.nonfictionList(),
        api.users().catch(() => null),
      ])
      items = (d && d.items) || []
      const stus = (uRes?.users || []).filter((u) => u.role === 'student').map((u) => u.user)
      if (stus.length) {
        students = stus
        if (!students.includes(activeStudent)) activeStudent = students[0]
      }
      if (tab === 'lookups') {
        lookupData = await api.nonfictionAdminLookups({ user: activeStudent }).catch(() => null)
      }
      render()
    } catch (e) {
      el.innerHTML = `<div class="view-head"><h1>Non-Fiction 内容管理</h1><p style="color:#b42318">加载失败：${escapeHtml(e.message)}</p></div>`
    }
  }

  async function loadLookups() {
    lookupData = await api.nonfictionAdminLookups({ user: activeStudent }).catch(() => null)
    render()
  }

  function render() {
    el.innerHTML = `
      <div class="view-head">
        <h1>Non-Fiction 内容管理</h1>
        <p>共 ${items.length} 篇短文。可管理文章与题目，或查看孩子阅读时的划词查词记录、认真度与高频生词。</p>
      </div>
      <div class="chip-row" style="margin-bottom:14px">
        <a class="chip" href="#/prep">‹ 返回备课中心</a>
        <a class="chip" href="#/nonfiction">学生视角预览</a>
        <button type="button" class="chip ${tab === 'articles' ? 'active' : ''}" data-nfatab="articles">📚 文章管理 (${items.length})</button>
        <button type="button" class="chip ${tab === 'lookups' ? 'active' : ''}" data-nfatab="lookups">🔍 查词与认真度分析</button>
        ${tab === 'articles' ? '<button type="button" class="btn-primary" id="nfa-add">新增文章</button>' : ''}
      </div>
      ${tab === 'lookups' ? renderLookupsHtml() : `
      <div class="nfa-list">
        ${items.map((a) => `
          <div class="card nfa-row">
            <div class="nfa-main">
              <div class="nfa-top">
                <span class="nf-topic">${escapeHtml(a.topic)}</span>
                <span class="muted">第 ${a.week} 组 · ${a.word_count} 词 · ${a.question_count} 题 · ID: ${escapeHtml(a.id)}</span>
              </div>
              <b>${escapeHtml(a.title)}</b>
              ${a.subtitle ? `<p class="muted" style="margin:2px 0 0;font-size:12.5px">${escapeHtml(a.subtitle)}</p>` : ''}
            </div>
            <div class="nfa-ops">
              <button type="button" class="chip" data-edit="${escAttr(a.id)}">编辑</button>
              <button type="button" class="chip st-del" data-del="${escAttr(a.id)}">删除</button>
            </div>
          </div>`).join('') || '<p class="muted">暂无文章，点击上方「新增文章」创建。</p>'}
      </div>`}
    `
    el.querySelectorAll('[data-nfatab]').forEach((b) =>
      b.addEventListener('click', () => {
        tab = b.dataset.nfatab
        if (tab === 'lookups') loadLookups()
        else render()
      }))
    if (tab === 'lookups') {
      bindLookupsEvents()
      return
    }
    el.querySelector('#nfa-add')?.addEventListener('click', () => openEditor(null))
    el.querySelectorAll('[data-edit]').forEach((btn) =>
      btn.addEventListener('click', async () => {
        try {
          const full = await api.nonfictionGet(btn.dataset.edit)
          openEditor(full)
        } catch (e) {
          alert('读取失败：' + e.message)
        }
      }))
    el.querySelectorAll('[data-del]').forEach((btn) =>
      btn.addEventListener('click', async () => {
        const id = btn.dataset.del
        if (!confirm(`确认删除文章 ${id}？`)) return
        try {
          await api.nonfictionAdminDelete(id)
          toast('已删除')
          load()
        } catch (e) {
          alert('删除失败：' + e.message)
        }
      }))
  }

  function renderLookupsHtml() {
    const d = lookupData || { total_lookups: 0, unique_words: 0, articles: [], words: [] }
    const fmtSec = (s) => {
      const n = Math.max(0, Math.round(Number(s || 0)))
      return n >= 60 ? `${Math.floor(n / 60)}分${n % 60}秒` : `${n}秒`
    }
    return `
      <div class="chip-row" style="margin-bottom:12px;align-items:center">
        <label style="font-size:13px">学生
          <select id="nfa-lk-stu" style="margin-left:6px">
            ${students.map((s) => `<option value="${escAttr(s)}" ${s === activeStudent ? 'selected' : ''}>${escapeHtml(s)}</option>`).join('')}
          </select>
        </label>
        <span class="muted" style="font-size:13px">累计查词 ${d.total_lookups} 次 · 去重 ${d.unique_words} 词</span>
        ${d.words.length ? '<button type="button" class="btn-primary" id="nfa-send-all" style="margin-left:auto">一键将选中生词送入错词本</button>' : ''}
      </div>

      <section class="card" style="padding:14px 16px;margin-bottom:14px">
        <h3 style="margin:0 0 10px">📖 按文章看阅读认真度（耗时 · 正确率 · 查词明细）</h3>
        ${d.articles.length ? `
          <div style="display:flex;flex-direction:column;gap:10px">
            ${d.articles.map((a) => `
              <div style="border:1px solid var(--line,#e4e6ef);border-radius:10px;padding:10px 12px">
                <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px">
                  <div>
                    <span class="nf-topic">${escapeHtml(a.topic)}</span>
                    <b style="margin-left:6px">${escapeHtml(a.title)}</b>
                  </div>
                  <div style="display:flex;gap:6px;flex-wrap:wrap;font-size:12px">
                    <span class="pill">⏱ ${a.submitted ? fmtSec(a.duration_sec) : '未交卷'}</span>
                    ${a.submitted ? `<span class="pill" style="background:${a.correct_n === a.total_n ? '#e8f7ee;color:#146c3a' : '#fff6e5;color:#b54708'}">答题 ${a.correct_n}/${a.total_n}</span>` : ''}
                    <span class="pill">🔍 查词 ${a.lookup_unique} 词 (${a.lookup_total}次)</span>
                  </div>
                </div>
                ${a.words.length ? `
                  <div style="display:flex;flex-wrap:wrap;gap:6px;margin-top:8px">
                    ${a.words.map((w) => `
                      <span class="pill" title="${escAttr(w.gloss || '')}" style="font-size:12px">
                        <b>${escapeHtml(w.word)}</b>${w.count > 1 ? ` ×${w.count}` : ''}${w.level != null ? ` · L${w.level}` : ''}
                      </span>`).join('')}
                  </div>
                ` : '<p class="muted" style="margin:6px 0 0;font-size:12.5px">本篇暂无划词查词记录</p>'}
              </div>`).join('')}
          </div>
        ` : '<p class="muted" style="margin:0">该生暂无 Non-Fiction 阅读或查词记录。</p>'}
      </section>

      <section class="card" style="padding:14px 16px;overflow-x:auto">
        <h3 style="margin:0 0 10px">🗂️ 跨文章高频生词汇总</h3>
        ${d.words.length ? `
          <table class="lg-table">
            <thead>
              <tr>
                <th style="width:34px"><input type="checkbox" id="nfa-chk-all" checked></th>
                <th>单词</th>
                <th>词库级别</th>
                <th>释义</th>
                <th>查词次数</th>
                <th>涉及篇数</th>
                <th>操作</th>
              </tr>
            </thead>
            <tbody>
              ${d.words.map((w) => `
                <tr>
                  <td><input type="checkbox" class="nfa-wchk" value="${escAttr(w.word)}" checked></td>
                  <td><b>${escapeHtml(w.word)}</b></td>
                  <td>${w.level != null ? `L${w.level}` : '<span class="muted">词库外</span>'}</td>
                  <td class="muted" style="max-width:260px">${escapeHtml(w.gloss || '—')}</td>
                  <td>${w.count}</td>
                  <td>${w.article_count}</td>
                  <td><button type="button" class="chip nfa-one-rev" data-w="${escAttr(w.word)}">进错词本</button></td>
                </tr>`).join('')}
            </tbody>
          </table>
        ` : '<p class="muted" style="margin:0">孩子在 Non-Fiction 划词查词后，生词会自动汇总到这里。</p>'}
      </section>
    `
  }

  function bindLookupsEvents() {
    el.querySelector('#nfa-lk-stu')?.addEventListener('change', (e) => {
      activeStudent = e.target.value
      loadLookups()
    })
    el.querySelector('#nfa-chk-all')?.addEventListener('change', (e) => {
      el.querySelectorAll('.nfa-wchk').forEach((c) => { c.checked = e.target.checked })
    })
    el.querySelector('#nfa-send-all')?.addEventListener('click', async () => {
      const words = [...el.querySelectorAll('.nfa-wchk:checked')].map((c) => c.value)
      if (!words.length) { toast('请先勾选至少一个单词'); return }
      try {
        const res = await api.nonfictionAdminLookupsToReview({ user: activeStudent, words })
        toast(`✅ 已将 ${res.added} 个生词送入 ${activeStudent} 的错词本复习队列`)
      } catch (e) {
        alert('送入失败：' + e.message)
      }
    })
    el.querySelectorAll('.nfa-one-rev').forEach((btn) =>
      btn.addEventListener('click', async () => {
        const w = btn.dataset.w
        try {
          await api.nonfictionAdminLookupsToReview({ user: activeStudent, words: [w] })
          toast(`✅ 已将「${w}」送入 ${activeStudent} 错词本`)
        } catch (e) {
          alert('送入失败：' + e.message)
        }
      }))
  }

  function openEditor(art) {
    const isEdit = Boolean(art && art.id)
    const qs = (art && Array.isArray(art.questions) && art.questions.length)
      ? art.questions
      : [
          { id: 'q1', stem: '', options: ['A. ', 'B. ', 'C. ', 'D. '], answer: 'A', explain: '' },
          { id: 'q2', stem: '', options: ['A. ', 'B. ', 'C. ', 'D. '], answer: 'A', explain: '' },
        ]
    const dlg = document.createElement('div')
    dlg.className = 'plan-editor'
    dlg.innerHTML = `
      <div class="plan-editor-mask"></div>
      <div class="plan-editor-body card nfa-dlg">
        <h3>${isEdit ? `编辑文章（${escapeHtml(art.id)}）` : '新增 Non-Fiction 文章'}</h3>
        <div class="nfa-form">
          <div class="nfa-grid2">
            <label>标题<input id="nfa-title" value="${escAttr(art?.title || '')}" placeholder="英文标题"/></label>
            <label>主题分类<input id="nfa-topic" value="${escAttr(art?.topic || 'Science & Tech')}" placeholder="如 Nature & Science"/></label>
          </div>
          <div class="nfa-grid2">
            <label>副标题（可选）<input id="nfa-sub" value="${escAttr(art?.subtitle || '')}"/></label>
            <label>分组周次（数字）<input id="nfa-week" type="number" min="1" max="52" value="${Number(art?.week || 1)}"/></label>
          </div>
          <label>英文正文（空行分段，建议 250–400 词）
            <textarea id="nfa-body" rows="8">${escapeHtml(art?.body || '')}</textarea>
          </label>
          ${qs.slice(0, 2).map((q, idx) => `
            <fieldset class="nfa-qbox" data-qidx="${idx}">
              <legend>题目 Q${idx + 1}（FCE 四选一）</legend>
              <label>题干<input class="nfa-q-stem" value="${escAttr(q.stem || '')}"/></label>
              <label>四个选项（每行一个，如 A. ...）
                <textarea class="nfa-q-opts" rows="4">${escapeHtml((q.options || []).join('\n'))}</textarea>
              </label>
              <div class="nfa-grid2">
                <label>正确答案
                  <select class="nfa-q-ans">
                    ${['A', 'B', 'C', 'D'].map((l) => `<option value="${l}" ${(q.answer || 'A').toUpperCase() === l ? 'selected' : ''}>${l}</option>`).join('')}
                  </select>
                </label>
                <label>中文解析<input class="nfa-q-exp" value="${escAttr(q.explain || '')}"/></label>
              </div>
            </fieldset>`).join('')}
        </div>
        <div class="chip-row" style="margin-top:12px">
          <button type="button" class="btn-primary" id="nfa-save">保存</button>
          <button type="button" class="chip" id="nfa-cancel">取消</button>
        </div>
      </div>
    `
    document.body.appendChild(dlg)
    const close = () => dlg.remove()
    dlg.querySelector('.plan-editor-mask').addEventListener('click', close)
    dlg.querySelector('#nfa-cancel').addEventListener('click', close)
    dlg.querySelector('#nfa-save').addEventListener('click', async () => {
      const questions = [...dlg.querySelectorAll('.nfa-qbox')].map((box, i) => ({
        id: `q${i + 1}`,
        stem: box.querySelector('.nfa-q-stem').value.trim(),
        options: box.querySelector('.nfa-q-opts').value.split('\n').map((s) => s.trim()).filter(Boolean),
        answer: box.querySelector('.nfa-q-ans').value,
        explain: box.querySelector('.nfa-q-exp').value.trim(),
      })).filter((q) => q.stem && q.options.length >= 2)
      const payload = {
        title: dlg.querySelector('#nfa-title').value.trim(),
        topic: dlg.querySelector('#nfa-topic').value.trim(),
        subtitle: dlg.querySelector('#nfa-sub').value.trim(),
        week: Number(dlg.querySelector('#nfa-week').value) || 1,
        body: dlg.querySelector('#nfa-body').value.trim(),
        questions,
      }
      if (!payload.title || !payload.body) {
        alert('标题与正文不能为空')
        return
      }
      try {
        if (isEdit) await api.nonfictionAdminUpdate(art.id, payload)
        else await api.nonfictionAdminCreate(payload)
        toast(isEdit ? '已保存修改' : '已新增文章')
        close()
        load()
      } catch (e) {
        alert('保存失败：' + e.message)
      }
    })
  }

  await load()
}
