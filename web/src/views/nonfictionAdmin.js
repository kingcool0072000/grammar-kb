import { api } from '../api.js'
import { escapeHtml, escAttr } from '../render.js'
import { toast } from '../toast.js'

/** 教师版内容中心 · Non-Fiction 阅读素材管理（增删改 + 预览）。 */
export async function mountNonfictionAdmin(el) {
  let items = []

  async function load() {
    el.innerHTML = '<div class="view-head"><h1>Non-Fiction 内容管理</h1><p>加载中…</p></div>'
    try {
      const d = await api.nonfictionList()
      items = (d && d.items) || []
      render()
    } catch (e) {
      el.innerHTML = `<div class="view-head"><h1>Non-Fiction 内容管理</h1><p style="color:#b42318">加载失败：${escapeHtml(e.message)}</p></div>`
    }
  }

  function render() {
    el.innerHTML = `
      <div class="view-head">
        <h1>Non-Fiction 内容管理</h1>
        <p>共 ${items.length} 篇短文。在「计划表 → 编辑本周」中将文章排入周计划后，学生端才会开放对应篇目。</p>
      </div>
      <div class="chip-row" style="margin-bottom:14px">
        <button type="button" class="btn-primary" id="nfa-add">新增文章</button>
        <a class="chip" href="#/nonfiction">学生视角预览</a>
        <a class="chip" href="#/prep">返回备课中心</a>
      </div>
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
      </div>
    `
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
