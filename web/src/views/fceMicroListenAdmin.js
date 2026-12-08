import { api } from '../api.js'
import { escapeHtml, escAttr } from '../render.js'
import { toast } from '../toast.js'

/**
 * 教师备课中心 · FCE 听力微精听片段管理（零 emoji）：
 * 列表试听、启用/停用、编辑起止秒数（支持一键重切音频）、原文/答案句/干扰句/同义替换与题目维护。
 */
export async function mountFceMicroListenAdmin(el) {
  let items = []
  let editing = null
  let tab = new URLSearchParams(location.hash.split('?')[1] || '').get('tab') || 'clips'
  let students = []
  let filterStu = ''
  let noteRecs = []

  async function load() {
    el.innerHTML = '<div class="view-head"><h1>FCE 听力微精听管理</h1><p>加载中…</p></div>'
    try {
      const [d, uRes] = await Promise.all([
        api.fceMicroListenList(),
        api.users().catch(() => null),
      ])
      items = (d && d.items) || []
      students = (uRes?.users || []).filter((u) => u.role === 'student').map((u) => u.user)
      if (tab === 'recordings') {
        const rr = await api.fceMicroListenAdminNoteRecordings({ user: filterStu || undefined }).catch(() => null)
        noteRecs = (rr && rr.items) || []
      }
      render()
    } catch (e) {
      el.innerHTML = `<div class="view-head"><h1>FCE 听力微精听管理</h1><p style="color:#b42318">加载失败：${escapeHtml(e.message)}</p></div>`
    }
  }

  async function loadRecordings() {
    const rr = await api.fceMicroListenAdminNoteRecordings({ user: filterStu || undefined }).catch(() => null)
    noteRecs = (rr && rr.items) || []
    render()
  }

  function render() {
    if (editing) {
      renderEditor(editing)
      return
    }
    el.innerHTML = `
      <div class="view-head">
        <h1>FCE 听力微精听管理</h1>
        <p>管理 40~90 秒 FCE 听力切片与原文拆坑解析，并可回听学生朗读「干扰项避坑解析 + 同义替换对照」的录音。</p>
      </div>
      <div class="chip-row" style="margin-bottom:14px">
        <a class="chip" href="#/prep">‹ 返回备课中心</a>
        <a class="chip" href="#/microListen">学生视角预览</a>
        <button type="button" class="chip ${tab === 'clips' ? 'active' : ''}" data-mlatab="clips">🎧 切片管理 (${items.length})</button>
        <button type="button" class="chip ${tab === 'recordings' ? 'active' : ''}" data-mlatab="recordings">🎙️ 学生拆坑朗读记录</button>
        ${tab === 'clips' ? '<button type="button" class="btn-primary" id="mla-new">+ 新增片段</button>' : ''}
      </div>
      ${tab === 'recordings' ? `
        <div class="chip-row" style="margin-bottom:12px;align-items:center">
          <label style="font-size:13px">学生
            <select id="mla-rec-stu" style="margin-left:6px">
              <option value="">全部学生</option>
              ${students.map((s) => `<option value="${escAttr(s)}" ${s === filterStu ? 'selected' : ''}>${escapeHtml(s)}</option>`).join('')}
            </select>
          </label>
          <span class="muted" style="font-size:13px">共 ${noteRecs.length} 条做题记录，其中 ${noteRecs.filter((r) => r.has_note_audio).length} 条已提交拆坑朗读</span>
        </div>
        <div class="card" style="padding:14px 16px;overflow-x:auto">
          <table class="lg-table">
            <thead>
              <tr>
                <th>学生</th>
                <th>片段</th>
                <th>答题</th>
                <th>复听</th>
                <th>拆坑朗读录音</th>
                <th>时间</th>
              </tr>
            </thead>
            <tbody>
              ${noteRecs.map((r) => `
                <tr>
                  <td><b>${escapeHtml(r.user)}</b></td>
                  <td>Test ${r.test_id} · P${r.part} · ${escapeHtml(r.title)}</td>
                  <td>${r.correct_n}/${r.total_n}</td>
                  <td>${r.relistened ? '✅ 已复听' : '<span class="muted">待复听</span>'}</td>
                  <td>${r.has_note_audio
                    ? `<audio controls preload="none" style="height:28px;max-width:220px" src="${escAttr(api.fceMicroListenNoteAudioUrl(r.clip_id, { user: r.user }))}"></audio> <span class="muted" style="font-size:12px">${r.note_sec}s</span>`
                    : '<span class="muted">未朗读</span>'}</td>
                  <td class="muted" style="font-size:12px">${escapeHtml((r.note_recorded_at || r.submitted_at || '').slice(5, 16).replace('T', ' '))}</td>
                </tr>`).join('') || '<tr><td colspan="6" class="muted">暂无记录</td></tr>'}
            </tbody>
          </table>
        </div>
      ` : `
      <div class="card" style="padding:14px 16px;overflow-x:auto">
        <table class="lg-table">
          <thead>
            <tr>
              <th>序号</th>
              <th>来源</th>
              <th>标题</th>
              <th>时长</th>
              <th>题数</th>
              <th>状态</th>
              <th>试听</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            ${items.map((c) => `
              <tr>
                <td>${c.ord}</td>
                <td>Test ${c.test_id} · P${c.part}</td>
                <td><b>${escapeHtml(c.title)}</b></td>
                <td>${c.duration_sec}s</td>
                <td>${c.question_count}</td>
                <td>${c.enabled ? '启用' : '停用'}</td>
                <td>${c.has_audio
                  ? `<audio controls preload="none" style="height:28px;max-width:190px" src="${escAttr(api.fceMicroListenAudioUrl(c.id))}"></audio>`
                  : '<span class="muted">无切片</span>'}</td>
                <td>
                  <button type="button" class="chip" data-edit="${escAttr(c.id)}">编辑</button>
                  <button type="button" class="chip" data-del="${escAttr(c.id)}">删除</button>
                </td>
              </tr>`).join('') || '<tr><td colspan="8" class="muted">暂无片段</td></tr>'}
          </tbody>
        </table>
      </div>`}
    `
    el.querySelectorAll('[data-mlatab]').forEach((b) =>
      b.addEventListener('click', () => {
        tab = b.dataset.mlatab
        if (tab === 'recordings') loadRecordings()
        else render()
      }))
    if (tab === 'recordings') {
      el.querySelector('#mla-rec-stu')?.addEventListener('change', (e) => {
        filterStu = e.target.value
        loadRecordings()
      })
      return
    }
    el.querySelector('#mla-new')?.addEventListener('click', () => {
      editing = {
        _isNew: true,
        id: '',
        test_id: 1,
        part: 1,
        clip_no: items.length + 1,
        ord: items.length + 1,
        title: '',
        source_audio: '1/listening_p1.m4a',
        start_sec: 0,
        end_sec: 40,
        duration_sec: 40,
        enabled: true,
        transcript: '',
        answer_spans: [],
        trap_spans: [],
        trap_note: '',
        paraphrases: [],
        questions: [
          { id: 'q1', qnum: 1, type: 'mcq3', stem: '', options: ['A. ', 'B. ', 'C. '], hints: [], answer: 'A', explain: '' },
        ],
      }
      render()
    })
    el.querySelectorAll('[data-edit]').forEach((btn) =>
      btn.addEventListener('click', async () => {
        try {
          const full = await api.fceMicroListenGet(btn.dataset.edit)
          editing = { ...full, _isNew: false }
          render()
        } catch (e) {
          alert('读取失败：' + e.message)
        }
      }))
    el.querySelectorAll('[data-del]').forEach((btn) =>
      btn.addEventListener('click', async () => {
        const id = btn.dataset.del
        if (!confirm(`确定删除片段 ${id} 吗？`)) return
        try {
          await api.fceMicroListenAdminDelete(id)
          toast('已删除')
          load()
        } catch (e) {
          alert('删除失败：' + e.message)
        }
      }))
  }

  function renderEditor(c) {
    const isEdit = !c._isNew
    el.innerHTML = `
      <div class="view-head">
        <h1>${isEdit ? '编辑听力微片段' : '新增听力微片段'}</h1>
      </div>
      <div class="card" style="padding:18px 20px;max-width:860px">
        <div class="nfa-grid">
          <label><span>Test</span><input id="ml-test" type="number" min="1" max="99" value="${c.test_id || 1}"/></label>
          <label><span>Part</span><input id="ml-part" type="number" min="1" max="4" value="${c.part || 1}"/></label>
          <label><span>排序</span><input id="ml-ord" type="number" min="1" max="999" value="${c.ord || 1}"/></label>
          <label><span>状态</span>
            <select id="ml-enabled">
              <option value="1" ${c.enabled !== false ? 'selected' : ''}>启用</option>
              <option value="0" ${c.enabled === false ? 'selected' : ''}>停用</option>
            </select>
          </label>
        </div>
        <label class="nfa-field"><span>标题</span><input id="ml-title" type="text" value="${escAttr(c.title || '')}"/></label>
        <div class="nfa-grid">
          <label><span>源音频相对路径</span><input id="ml-src" type="text" value="${escAttr(c.source_audio || '')}"/></label>
          <label><span>起点（秒）</span><input id="ml-start" type="number" step="0.1" value="${c.start_sec || 0}"/></label>
          <label><span>终点（秒）</span><input id="ml-end" type="number" step="0.1" value="${c.end_sec || 40}"/></label>
          <label style="justify-content:flex-end"><span style="display:flex;align-items:center;gap:6px"><input id="ml-reslice" type="checkbox"/> 保存时重切音频</span></label>
        </div>
        <label class="nfa-field"><span>录音原文（支持换行）</span><textarea id="ml-transcript" rows="6">${escapeHtml(c.transcript || '')}</textarea></label>
        <label class="nfa-field"><span>答案定位句（每行一条原文精确子串，绿底高亮）</span><textarea id="ml-ans-spans" rows="2">${escapeHtml((c.answer_spans || []).join('\n'))}</textarea></label>
        <label class="nfa-field"><span>干扰项陷阱句（每行一条原文精确子串，虚线标出）</span><textarea id="ml-trap-spans" rows="2">${escapeHtml((c.trap_spans || []).join('\n'))}</textarea></label>
        <label class="nfa-field"><span>避坑解析说明</span><textarea id="ml-trap-note" rows="3">${escapeHtml(c.trap_note || '')}</textarea></label>
        <label class="nfa-field"><span>同义替换 JSON（数组：[{audio, option, note}]）</span><textarea id="ml-para" rows="4">${escapeHtml(JSON.stringify(c.paraphrases || [], null, 2))}</textarea></label>
        <label class="nfa-field"><span>题目 JSON（数组：[{id, qnum, stem, options, hints, answer, explain}]）</span><textarea id="ml-qs" rows="8">${escapeHtml(JSON.stringify(c.questions || [], null, 2))}</textarea></label>

        <div class="chip-row" style="margin-top:16px">
          <button type="button" class="btn-primary" id="mla-save">保存</button>
          <button type="button" class="chip" id="mla-cancel">取消</button>
        </div>
      </div>
    `
    el.querySelector('#mla-cancel')?.addEventListener('click', () => {
      editing = null
      render()
    })
    el.querySelector('#mla-save')?.addEventListener('click', async () => {
      let paraphrases = []
      let questions = []
      try {
        paraphrases = JSON.parse(el.querySelector('#ml-para').value || '[]')
        questions = JSON.parse(el.querySelector('#ml-qs').value || '[]')
      } catch (err) {
        alert('JSON 格式错误：' + err.message)
        return
      }
      const payload = {
        test_id: Number(el.querySelector('#ml-test').value) || 1,
        part: Number(el.querySelector('#ml-part').value) || 1,
        ord: Number(el.querySelector('#ml-ord').value) || 1,
        enabled: el.querySelector('#ml-enabled').value === '1',
        title: el.querySelector('#ml-title').value.trim(),
        source_audio: el.querySelector('#ml-src').value.trim(),
        start_sec: Number(el.querySelector('#ml-start').value) || 0,
        end_sec: Number(el.querySelector('#ml-end').value) || 0,
        reslice: Boolean(el.querySelector('#ml-reslice').checked),
        transcript: el.querySelector('#ml-transcript').value.trim(),
        answer_spans: el.querySelector('#ml-ans-spans').value.split('\n').map((s) => s.trim()).filter(Boolean),
        trap_spans: el.querySelector('#ml-trap-spans').value.split('\n').map((s) => s.trim()).filter(Boolean),
        trap_note: el.querySelector('#ml-trap-note').value.trim(),
        paraphrases,
        questions,
      }
      try {
        if (isEdit) await api.fceMicroListenAdminUpdate(c.id, payload)
        else await api.fceMicroListenAdminCreate(payload)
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
