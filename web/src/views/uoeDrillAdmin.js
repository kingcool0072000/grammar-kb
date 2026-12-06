import { api } from '../api.js'
import { escapeHtml, escAttr } from '../render.js'
import { toast } from '../toast.js'

const CAT_LABEL = {
  collocation: '固定搭配与短语动词',
  wordform: '词形变形高频微训练',
}

/**
 * 教师备课中心 · 固定搭配 & 词形变形微训练管理页（零 emoji）。
 */
export async function mountUoeDrillAdmin(el, { defaultCategory = 'all' } = {}) {
  let items = []
  let filterCat = defaultCategory
  let editing = null

  async function load() {
    el.innerHTML = '<div class="view-head"><h1>语用微操内容管理</h1><p>加载中…</p></div>'
    try {
      const d = await api.uoeDrillList()
      items = (d && d.items) || []
      render()
    } catch (e) {
      el.innerHTML = `<div class="view-head"><h1>语用微操内容管理</h1><p style="color:#b42318">加载失败：${escapeHtml(e.message)}</p></div>`
    }
  }

  function render() {
    if (editing) {
      renderEditor(editing)
      return
    }
    const visible = filterCat === 'all' ? items : items.filter((x) => x.category === filterCat)
    el.innerHTML = `
      <div class="view-head">
        <h1>固定搭配与词形变形管理</h1>
        <p>维护「固定搭配与短语动词」和「词形变形高频微训练」题组；排入学生周计划（计划表 → 编辑本周）后对学生开放。</p>
      </div>
      <div class="chip-row" style="margin-bottom:14px">
        <a class="chip" href="#/prep">‹ 返回备课中心</a>
        <a class="chip" href="#/uoeDrill">学生视角预览</a>
        <button type="button" class="chip ${filterCat === 'all' ? 'ml-spd active' : ''}" data-fcat="all">全部（${items.length}）</button>
        <button type="button" class="chip ${filterCat === 'collocation' ? 'ml-spd active' : ''}" data-fcat="collocation">固定搭配（${items.filter((x) => x.category === 'collocation').length}）</button>
        <button type="button" class="chip ${filterCat === 'wordform' ? 'ml-spd active' : ''}" data-fcat="wordform">词形变形（${items.filter((x) => x.category === 'wordform').length}）</button>
        <button type="button" class="btn-primary" style="margin-left:auto" id="uoa-new">+ 新增题组</button>
      </div>
      <div class="card" style="padding:14px 16px;overflow-x:auto">
        <table class="lg-table">
          <thead>
            <tr><th>板块</th><th>序号</th><th>标题</th><th>题数</th><th>状态</th><th>操作</th></tr>
          </thead>
          <tbody>
            ${visible.map((s) => `
              <tr>
                <td>${escapeHtml(CAT_LABEL[s.category] || s.category)}</td>
                <td>${s.ord}</td>
                <td><b>${escapeHtml(s.title)}</b><div class="muted" style="font-size:12px">${escapeHtml(s.subtitle || '')}</div></td>
                <td>${s.question_count}</td>
                <td>${s.enabled ? '启用' : '停用'}</td>
                <td>
                  <button type="button" class="chip" data-edit="${escAttr(s.id)}">编辑</button>
                  <button type="button" class="chip" data-del="${escAttr(s.id)}">删除</button>
                </td>
              </tr>`).join('') || '<tr><td colspan="6" class="muted">暂无题组</td></tr>'}
          </tbody>
        </table>
      </div>
    `
    el.querySelectorAll('[data-fcat]').forEach((btn) =>
      btn.addEventListener('click', () => {
        filterCat = btn.dataset.fcat
        render()
      }))
    el.querySelector('#uoa-new')?.addEventListener('click', () => {
      const cat = filterCat === 'wordform' ? 'wordform' : 'collocation'
      editing = {
        _isNew: true,
        id: '',
        category: cat,
        ord: items.length + 1,
        title: '',
        subtitle: '',
        enabled: true,
        questions: cat === 'wordform'
          ? [{ id: 'q1', type: 'wordform', keyword: 'USUAL', stem: 'It is (_____) to see snow in July.', options: [], answer: 'unusual', explain: '' }]
          : [{ id: 'q1', type: 'mcq4', stem: 'We should _______ advantage of the sunny day.', options: ['A. make', 'B. take', 'C. do', 'D. get'], answer: 'B', explain: '' }],
      }
      render()
    })
    el.querySelectorAll('[data-edit]').forEach((btn) =>
      btn.addEventListener('click', async () => {
        try {
          const full = await api.uoeDrillGet(btn.dataset.edit)
          editing = { ...full, _isNew: false }
          render()
        } catch (e) {
          alert('读取失败：' + e.message)
        }
      }))
    el.querySelectorAll('[data-del]').forEach((btn) =>
      btn.addEventListener('click', async () => {
        const id = btn.dataset.del
        if (!confirm(`确定删除题组 ${id} 吗？`)) return
        try {
          await api.uoeDrillAdminDelete(id)
          toast('已删除')
          load()
        } catch (e) {
          alert('删除失败：' + e.message)
        }
      }))
  }

  function renderEditor(s) {
    const isEdit = !s._isNew
    el.innerHTML = `
      <div class="view-head">
        <h1>${isEdit ? '编辑语用微操题组' : '新增语用微操题组'}</h1>
      </div>
      <div class="card" style="padding:18px 20px;max-width:860px">
        <div class="nfa-grid">
          <label><span>板块分类</span>
            <select id="uoa-cat">
              <option value="collocation" ${s.category === 'collocation' ? 'selected' : ''}>固定搭配与短语动词</option>
              <option value="wordform" ${s.category === 'wordform' ? 'selected' : ''}>词形变形高频微训练</option>
            </select>
          </label>
          <label><span>排序</span><input id="uoa-ord" type="number" min="1" max="999" value="${s.ord || 1}"/></label>
          <label><span>状态</span>
            <select id="uoa-enabled">
              <option value="1" ${s.enabled !== false ? 'selected' : ''}>启用</option>
              <option value="0" ${s.enabled === false ? 'selected' : ''}>停用</option>
            </select>
          </label>
        </div>
        <label class="nfa-field"><span>标题</span><input id="uoa-title" type="text" value="${escAttr(s.title || '')}"/></label>
        <label class="nfa-field"><span>副标题 / 考点说明</span><input id="uoa-sub" type="text" value="${escAttr(s.subtitle || '')}"/></label>
        <label class="nfa-field"><span>题目 JSON（collocation 用 type:"mcq4" + options；wordform 用 type:"wordform" + keyword）</span>
          <textarea id="uoa-qs" rows="12">${escapeHtml(JSON.stringify(s.questions || [], null, 2))}</textarea>
        </label>
        <div class="chip-row" style="margin-top:16px">
          <button type="button" class="btn-primary" id="uoa-save">保存</button>
          <button type="button" class="chip" id="uoa-cancel">取消</button>
        </div>
      </div>
    `
    el.querySelector('#uoa-cancel')?.addEventListener('click', () => {
      editing = null
      render()
    })
    el.querySelector('#uoa-save')?.addEventListener('click', async () => {
      let questions = []
      try {
        questions = JSON.parse(el.querySelector('#uoa-qs').value || '[]')
      } catch (err) {
        alert('题目 JSON 格式错误：' + err.message)
        return
      }
      const payload = {
        category: el.querySelector('#uoa-cat').value,
        ord: Number(el.querySelector('#uoa-ord').value) || 1,
        enabled: el.querySelector('#uoa-enabled').value === '1',
        title: el.querySelector('#uoa-title').value.trim(),
        subtitle: el.querySelector('#uoa-sub').value.trim(),
        questions,
      }
      try {
        if (isEdit) await api.uoeDrillAdminUpdate(s.id, payload)
        else await api.uoeDrillAdminCreate(payload)
        toast('已保存')
        editing = null
        load()
      } catch (e) {
        alert('保存失败：' + e.message)
      }
    })
  }

  await load()
}
