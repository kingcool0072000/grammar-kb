import { api } from '../api.js'
import { escapeHtml, escAttr } from '../render.js'
import { fmtDur } from '../fmt.js'
import { toast } from '../toast.js'

const LEVEL_OPTIONS = [
  { v: 1, label: 'Lv.1 说清一件事（30s / 40-60词）' },
  { v: 2, label: 'Lv.2 讲透因果链（45s / 60-85词）' },
  { v: 3, label: 'Lv.3 让步与权衡（55s / 90-115词）' },
  { v: 4, label: 'Lv.4 多视角 + 自拟第 3 点（60s / 120-155词）' },
  { v: 5, label: 'Lv.5 FCE 真题实战（60s / 140-190词）' },
]

const DISCOURSE_RE = /\b(while it is true that|on the one hand|on the other hand|in conclusion|for example|for instance|as a result|in contrast|in addition|in the long run|even though|to sum up|to begin with|first of all|equally important|admittedly|however|although|whereas|therefore|furthermore|nevertheless|overall|moreover|tend to|might|probably)\b/gi

function highlightDiscourse(text) {
  if (!text) return ''
  const escaped = escapeHtml(text)
  return escaped.replace(
    DISCOURSE_RE,
    (m) => `<mark style="background:#e9f2ff;color:#1d4ed8;padding:0 3px;border-radius:4px;font-weight:600">${m}</mark>`,
  )
}

function hintTierBadge(tier) {
  const t = Number(tier || 0)
  if (!t) return '<span class="pill" style="background:#e8f7ee;color:#146c3a">0 提示裸练</span>'
  if (t === 1) return '<span class="pill" style="background:#fff6e5;color:#b54708">用了 1 档（视角）</span>'
  if (t === 2) return '<span class="pill" style="background:#fff0e5;color:#c2410c">用了 2 档（骨架）</span>'
  return '<span class="pill" style="background:#fee2e2;color:#b42318">用了 3 档（看示范）</span>'
}

/**
 * 复用型人工批改队列：既可内嵌在备课中心分区下（pendingOnly=true），
 * 也可在 #/thinkAdmin 的「批改队列」Tab 全量查看与修改。
 */
export async function mountThinkGradeQueue(container, { student = '', pendingOnly = true, onCount } = {}) {
  container.innerHTML = '<p class="muted">加载待批队列中…</p>'
  let data = null
  try {
    data = await api.fceThinkAdminSubmissions({ user: student || undefined, pendingOnly })
  } catch (e) {
    container.innerHTML = `<p class="muted">加载失败：${escapeHtml(e.message)}</p>`
    return
  }
  const items = data.items || []
  if (onCount) onCount(data.pending || 0)
  if (!items.length) {
    container.innerHTML = `<p class="muted" style="font-size:13px;margin:8px 0 0">${pendingOnly ? '暂无待批改的口语/作文提交。' : '暂无任何提交记录。'}</p>`
    return
  }

  container.innerHTML = `
    <div style="display:flex;flex-direction:column;gap:12px;margin-top:10px">
      ${items.map((sub) => `
        <article class="card" data-sub-id="${sub.id}" style="padding:14px 16px;border-left:4px solid ${sub.pending ? '#d97706' : '#146c3a'}">
          <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;margin-bottom:8px">
            <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap">
              <b>🎒 ${escapeHtml(sub.user)}</b>
              <span class="nf-topic">Lv.${sub.item_level} · ${escapeHtml(sub.item_topic)}</span>
              <b>${escapeHtml(sub.item_title)}</b>
              ${hintTierBadge(sub.hint_tier)}
            </div>
            <span class="pill" style="${sub.pending ? 'background:#fff6e5;color:#b54708' : 'background:#e8f7ee;color:#146c3a'}">
              ${sub.pending ? '待批改' : `已批 ${escapeHtml((sub.graded_at || '').slice(5, 16).replace('T', ' '))}`}
            </span>
          </div>

          <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:12px;margin-bottom:12px">
            <!-- 左：口语录音 + 想法草稿 -->
            <div style="background:var(--bg-soft,#f8f9fc);border-radius:8px;padding:10px 12px">
              <b style="font-size:13px;display:block;margin-bottom:6px">🎙️ 口语模拟录音</b>
              ${sub.has_audio ? `
                <audio controls preload="none" src="${escAttr(api.fceThinkAudioUrl(sub.id))}" style="width:100%;height:34px"></audio>
                <p class="muted" style="margin:4px 0 0;font-size:12px">时长 ${fmtDur(sub.speak_sec)} · 提交于 ${escapeHtml((sub.speak_ts || '').replace('T', ' '))}</p>
              ` : '<p class="muted" style="margin:0;font-size:13px">暂未提交录音</p>'}
              ${sub.idea_notes ? `
                <div style="margin-top:8px;padding-top:8px;border-top:1px dashed var(--line,#dde1ec)">
                  <span class="muted" style="font-size:12px">📝 孩子提纲/第 3 点草稿：</span>
                  <p style="margin:4px 0 0;font-size:13px;white-space:pre-wrap">${escapeHtml(sub.idea_notes)}</p>
                </div>` : ''}
            </div>

            <!-- 右：手写 OCR 作文正文（自动高亮 B2 连接词） -->
            <div style="background:var(--bg-soft,#f8f9fc);border-radius:8px;padding:10px 12px">
              <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px">
                <b style="font-size:13px">✍️ 手写作文（OCR 文本）</b>
                <span class="muted" style="font-size:12px">${sub.has_essay ? `${sub.essay_words} 词（目标 ${sub.write_min_words}-${sub.write_max_words}）` : '暂未录入'}</span>
              </div>
              ${sub.has_essay ? `
                <div style="font-size:14px;line-height:1.7;white-space:pre-wrap;max-height:240px;overflow:auto">${highlightDiscourse(sub.essay_text)}</div>
              ` : '<p class="muted" style="margin:0;font-size:13px">家长尚未粘贴 OCR 作文文本</p>'}
            </div>
          </div>

          <!-- 人工批改操作区 -->
          <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(130px,1fr));gap:8px;align-items:end">
            <label style="font-size:12.5px">口语分 (0-10)
              <input type="number" min="0" max="10" step="0.5" class="tkg-speak" value="${sub.speak_score ?? ''}" placeholder="如 8" style="width:100%;box-sizing:border-box;padding:6px 8px;margin-top:3px">
            </label>
            <label style="font-size:12.5px">写作分 (0-10)
              <input type="number" min="0" max="10" step="0.5" class="tkg-write" value="${sub.write_score ?? ''}" placeholder="如 8" style="width:100%;box-sizing:border-box;padding:6px 8px;margin-top:3px">
            </label>
            <label style="font-size:12.5px">思维展开诊断
              <select class="tkg-think" style="width:100%;padding:6px 8px;margin-top:3px">
                <option value="">— 选择 —</option>
                <option value="shallow" ${sub.think_tag === 'shallow' ? 'selected' : ''}>偏浅（停在表面）</option>
                <option value="clear" ${sub.think_tag === 'clear' ? 'selected' : ''}>清晰（有例子/因果）</option>
                <option value="deep" ${sub.think_tag === 'deep' ? 'selected' : ''}>有层次（会让步/多视角）</option>
              </select>
            </label>
            <label style="font-size:12.5px">英语承载诊断
              <select class="tkg-expr" style="width:100%;padding:6px 8px;margin-top:3px">
                <option value="">— 选择 —</option>
                <option value="literal" ${sub.expr_tag === 'literal' ? 'selected' : ''}>偏直译/卡顿</option>
                <option value="smooth" ${sub.expr_tag === 'smooth' ? 'selected' : ''}>基本通顺</option>
                <option value="solid" ${sub.expr_tag === 'solid' ? 'selected' : ''}>B2 降维表达稳妥</option>
              </select>
            </label>
          </div>
          <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:8px;margin-top:8px">
            <label style="font-size:12.5px">家长/老师评语
              <textarea rows="2" class="tkg-comment" placeholder="肯定做得好的思维亮点，指出 1–2 个改进点…" style="width:100%;box-sizing:border-box;padding:6px 8px;margin-top:3px">${escapeHtml(sub.comment || '')}</textarea>
            </label>
            <label style="font-size:12.5px">B2 降维改写参考（选填）
              <textarea rows="2" class="tkg-rewrite" placeholder="把孩子写得别扭的一句，示范一句简单准确的 B2 表达…" style="width:100%;box-sizing:border-box;padding:6px 8px;margin-top:3px">${escapeHtml(sub.rewrite_note || '')}</textarea>
            </label>
          </div>
          <div style="margin-top:8px;display:flex;align-items:center;gap:10px">
            <button type="button" class="btn-primary tkg-save" data-id="${sub.id}">保存批改</button>
            <span class="muted tkg-msg" style="font-size:12.5px"></span>
          </div>
        </article>`).join('')}
    </div>
  `

  container.querySelectorAll('.tkg-save').forEach((btn) => {
    btn.addEventListener('click', async () => {
      const card = btn.closest('[data-sub-id]')
      const id = Number(btn.dataset.id)
      const msg = card.querySelector('.tkg-msg')
      btn.disabled = true
      msg.textContent = '保存中…'
      try {
        await api.fceThinkAdminGrade(id, {
          speak_score: card.querySelector('.tkg-speak').value,
          write_score: card.querySelector('.tkg-write').value,
          think_tag: card.querySelector('.tkg-think').value,
          expr_tag: card.querySelector('.tkg-expr').value,
          comment: card.querySelector('.tkg-comment').value,
          rewrite_note: card.querySelector('.tkg-rewrite').value,
        })
        toast('✅ 批改已保存，已同步到学生「批改反馈」')
        await mountThinkGradeQueue(container, { student, pendingOnly, onCount })
      } catch (e) {
        msg.textContent = `保存失败：${e.message}`
      } finally {
        btn.disabled = false
      }
    })
  })
}

/** 教师版内容中心 · FCE 口写 · 思维表达管理（按孩子开放 + 批改队列 + 5 级题库 CRUD）。 */
export async function mountFceThinkAdmin(el) {
  let tab = new URLSearchParams(location.hash.split('?')[1] || '').get('tab') || 'access'
  let filterLv = 0
  let accessList = []
  let itemsData = null
  let diagMap = new Map()
  let editingItem = null

  async function loadAll() {
    el.innerHTML = '<p class="muted">加载中…</p>'
    try {
      const [accRes, itRes] = await Promise.all([
        api.fceThinkAdminAccessList(),
        api.fceThinkList(),
      ])
      accessList = accRes.students || []
      itemsData = itRes
      // 拉取已开放学生的诊断与晋级信号
      diagMap = new Map()
      await Promise.all(
        accessList.filter((s) => s.enabled).map(async (s) => {
          try {
            diagMap.set(s.user, await api.fceThinkAdminDiagnosis({ user: s.user }))
          } catch { /* ignore */ }
        }),
      )
    } catch (e) {
      el.innerHTML = `<p style="color:#b42318">加载失败：${escapeHtml(e.message)}</p>`
      return
    }
    render()
  }

  function render() {
    const items = (itemsData?.items || [])
    const filteredItems = filterLv ? items.filter((x) => x.level === filterLv) : items

    el.innerHTML = `
      <div class="view-head">
        <h1>FCE 口写 · 思维表达管理</h1>
        <p>选择对哪些孩子开放功能与开放档位（Lv.1–Lv.5），批改口语录音与 OCR 手写作文，维护 5 级循序渐进题库。</p>
      </div>
      <div class="chip-row" style="margin-bottom:14px">
        <a class="chip" href="#/prep">‹ 返回备课中心</a>
        <a class="chip" href="#/fceThink">学生视角预览</a>
        <button class="chip ${tab === 'access' ? 'active' : ''}" data-tab="access" type="button">👥 按孩子开放与诊断</button>
        <button class="chip ${tab === 'grade' ? 'active' : ''}" data-tab="grade" type="button">📝 批改队列与历史</button>
        <button class="chip ${tab === 'items' ? 'active' : ''}" data-tab="items" type="button">📚 5 级题库 (${items.length})</button>
      </div>

      <div id="tka-body"></div>
    `

    el.querySelectorAll('[data-tab]').forEach((b) => {
      b.addEventListener('click', () => {
        tab = b.dataset.tab
        editingItem = null
        render()
      })
    })

    const body = el.querySelector('#tka-body')
    if (tab === 'access') renderAccessTab(body)
    else if (tab === 'grade') renderGradeTab(body)
    else renderItemsTab(body, filteredItems, items)
  }

  function renderAccessTab(body) {
    body.innerHTML = `
      <section class="card" style="padding:16px;margin-bottom:14px">
        <h3 style="margin:0 0 6px">👥 选择孩子开放「思维表达」功能</h3>
        <p class="muted" style="margin:0 0 12px;font-size:13px">未勾选的孩子在学生端看不到「思维表达」Tab；开放后可按孩子成熟度逐步调高最高档位（建议从 Lv.1–Lv.2 起步）。</p>
        ${accessList.length ? `
          <div style="display:flex;flex-direction:column;gap:10px">
            ${accessList.map((s) => {
              const diag = diagMap.get(s.user)
              return `
                <div style="border:1px solid var(--line,#e4e6ef);border-radius:10px;padding:12px 14px" data-stu="${escAttr(s.user)}">
                  <div style="display:flex;align-items:center;gap:12px;flex-wrap:wrap">
                    <b style="min-width:90px">🎒 ${escapeHtml(s.user)}</b>
                    <label style="display:flex;align-items:center;gap:6px;cursor:pointer;font-size:13.5px">
                      <input type="checkbox" class="tka-en" ${s.enabled ? 'checked' : ''}>
                      <span>开放该功能</span>
                    </label>
                    <label style="font-size:13px;display:flex;align-items:center;gap:6px">
                      <span>最高开放档位</span>
                      <select class="tka-lv" style="padding:5px 8px">
                        ${LEVEL_OPTIONS.map((o) => `<option value="${o.v}" ${s.max_level === o.v ? 'selected' : ''}>${escapeHtml(o.label)}</option>`).join('')}
                      </select>
                    </label>
                    <button type="button" class="btn-primary tka-save-acc" data-u="${escAttr(s.user)}">保存设置</button>
                  </div>
                  ${diag ? `
                    <div style="margin-top:8px;padding-top:8px;border-top:1px dashed var(--line,#e4e6ef);font-size:12.5px;display:flex;flex-wrap:wrap;gap:10px;align-items:center">
                      <span class="muted">已交 ${diag.total_submitted} 题 · 已批 ${diag.total_graded} 题</span>
                      <span class="muted">提示分布：裸练 ${diag.hint_counts[0] || 0} / 1档 ${diag.hint_counts[1] || 0} / 2档 ${diag.hint_counts[2] || 0} / 3档 ${diag.hint_counts[3] || 0}</span>
                      ${diag.bottleneck ? `<span class="pill">${escapeHtml(diag.bottleneck)}</span>` : ''}
                      ${diag.ready_promote ? `
                        <span class="pill" style="background:#e8f7ee;color:#146c3a">
                          🎉 当前 Lv.${s.max_level} 已稳过 ${diag.passed_at_max_level} 题，建议升级到 ${escapeHtml(diag.next_level_name)}
                        </span>
                        <button type="button" class="chip tka-promote" data-u="${escAttr(s.user)}" data-next="${s.max_level + 1}">一键升至 Lv.${s.max_level + 1}</button>
                      ` : ''}
                    </div>` : ''}
                </div>`
            }).join('')}
          </div>
        ` : '<p class="muted">暂无学生账号，请先在「学生管理」添加学生。</p>'}
      </section>
    `

    body.querySelectorAll('.tka-save-acc').forEach((btn) => {
      btn.addEventListener('click', async () => {
        const u = btn.dataset.u
        const row = btn.closest('[data-stu]')
        const enabled = row.querySelector('.tka-en').checked
        const maxLevel = Number(row.querySelector('.tka-lv').value || 2)
        btn.disabled = true
        try {
          await api.fceThinkAdminAccessSet(u, { enabled, maxLevel })
          toast(enabled ? `✅ 已对 ${u} 开放至 Lv.${maxLevel}` : `已关闭 ${u} 的思维表达入口`)
          await loadAll()
        } catch (e) {
          toast(`保存失败：${e.message}`)
        } finally {
          btn.disabled = false
        }
      })
    })

    body.querySelectorAll('.tka-promote').forEach((btn) => {
      btn.addEventListener('click', async () => {
        const u = btn.dataset.u
        const nextLv = Number(btn.dataset.next)
        btn.disabled = true
        try {
          await api.fceThinkAdminAccessSet(u, { enabled: true, maxLevel: nextLv })
          toast(`🎉 已为 ${u} 开放至 Lv.${nextLv}`)
          await loadAll()
        } catch (e) {
          toast(`升级失败：${e.message}`)
        } finally {
          btn.disabled = false
        }
      })
    })
  }

  function renderGradeTab(body) {
    let pendingOnly = false
    let stu = ''
    body.innerHTML = `
      <div class="chip-row" style="margin-bottom:10px;align-items:center">
        <label style="font-size:13px">学生
          <select id="tkg-stu" style="margin-left:4px">
            <option value="">全部学生</option>
            ${accessList.map((s) => `<option value="${escAttr(s.user)}">${escapeHtml(s.user)}</option>`).join('')}
          </select>
        </label>
        <label style="font-size:13px;display:flex;align-items:center;gap:4px;cursor:pointer">
          <input type="checkbox" id="tkg-pend"> 仅看未批改
        </label>
      </div>
      <div id="tkg-host"></div>
    `
    const host = body.querySelector('#tkg-host')
    const reload = () => mountThinkGradeQueue(host, { student: stu, pendingOnly })
    body.querySelector('#tkg-stu').addEventListener('change', (e) => { stu = e.target.value; reload() })
    body.querySelector('#tkg-pend').addEventListener('change', (e) => { pendingOnly = e.target.checked; reload() })
    reload()
  }

  function renderItemsTab(body, filteredItems, allItems) {
    if (editingItem) {
      renderEditor(body, editingItem)
      return
    }
    body.innerHTML = `
      <div class="chip-row" style="margin-bottom:12px;align-items:center">
        <button class="btn-primary" id="tka-new" type="button">➕ 新增题目</button>
        <button class="chip ${filterLv === 0 ? 'active' : ''}" data-flv="0" type="button">全部 (${allItems.length})</button>
        ${[1, 2, 3, 4, 5].map((lv) => `
          <button class="chip ${filterLv === lv ? 'active' : ''}" data-flv="${lv}" type="button">
            Lv.${lv} (${allItems.filter((x) => x.level === lv).length})
          </button>`).join('')}
      </div>
      <div class="card" style="padding:12px;overflow:auto">
        <table style="width:100%;border-collapse:collapse;font-size:13.5px">
          <thead>
            <tr style="text-align:left;border-bottom:1px solid var(--line,#e4e6ef)">
              <th style="padding:8px 6px">档位</th>
              <th style="padding:8px 6px">母题</th>
              <th style="padding:8px 6px">标题</th>
              <th style="padding:8px 6px">口语 / 写作目标</th>
              <th style="padding:8px 6px">状态</th>
              <th style="padding:8px 6px">操作</th>
            </tr>
          </thead>
          <tbody>
            ${filteredItems.map((it) => `
              <tr style="border-bottom:1px solid var(--line,#f0f1f6)">
                <td style="padding:8px 6px"><b>Lv.${it.level}</b></td>
                <td style="padding:8px 6px">${escapeHtml(it.topic)}</td>
                <td style="padding:8px 6px">${escapeHtml(it.title)}</td>
                <td style="padding:8px 6px" class="muted">${it.speak_sec}s · ${escapeHtml(it.write_genre)} (${it.write_min_words}-${it.write_max_words}词)</td>
                <td style="padding:8px 6px">${it.enabled ? '启用' : '<span class="muted">停用</span>'}</td>
                <td style="padding:8px 6px;white-space:nowrap">
                  <button class="chip" data-edit="${escAttr(it.id)}" type="button">编辑</button>
                  <button class="chip" data-del="${escAttr(it.id)}" type="button">删除</button>
                </td>
              </tr>`).join('')}
          </tbody>
        </table>
      </div>
    `
    body.querySelectorAll('[data-flv]').forEach((b) => {
      b.addEventListener('click', () => { filterLv = Number(b.dataset.flv || 0); render() })
    })
    body.querySelector('#tka-new').addEventListener('click', () => {
      editingItem = {
        _isNew: true, id: '', level: filterLv || 1, topic: '校园与学习', mode: 'opinion',
        ord: allItems.length + 1, title: '', prompt_en: '', prompt_zh: '',
        speak_sec: 45, speak_guide: '', partner_line: '', write_genre: 'PEEL 主体段',
        write_min_words: 60, write_max_words: 85, write_guide: '',
        checklist: [], steps: [], hints: { tier1_angles: [], tier2_frames: [], tier3_sample: '' },
        enabled: true,
      }
      render()
    })
    body.querySelectorAll('[data-edit]').forEach((b) => {
      b.addEventListener('click', () => {
        const found = allItems.find((x) => x.id === b.dataset.edit)
        if (found) { editingItem = { ...found, _isNew: false }; render() }
      })
    })
    body.querySelectorAll('[data-del]').forEach((b) => {
      b.addEventListener('click', async () => {
        const id = b.dataset.del
        if (!confirm(`确定删除题目 ${id}？`)) return
        try {
          await api.fceThinkAdminDelete(id)
          toast('已删除')
          await loadAll()
        } catch (e) { toast(`删除失败：${e.message}`) }
      })
    })
  }

  function renderEditor(body, it) {
    const h = it.hints || {}
    body.innerHTML = `
      <div class="card" style="padding:16px">
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:12px">
          <h3 style="margin:0">${it._isNew ? '➕ 新增思维表达题目' : `✏️ 编辑题目：${escapeHtml(it.id)}`}</h3>
          <button class="chip" id="tke-cancel" type="button">返回列表</button>
        </div>
        <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:10px">
          <label>题目 ID（留空自动生成）<input id="tke-id" value="${escAttr(it.id || '')}" ${it._isNew ? '' : 'disabled'} style="width:100%;box-sizing:border-box;padding:6px 8px"></label>
          <label>难度档位
            <select id="tke-level" style="width:100%;padding:6px 8px">
              ${LEVEL_OPTIONS.map((o) => `<option value="${o.v}" ${it.level === o.v ? 'selected' : ''}>${escapeHtml(o.label)}</option>`).join('')}
            </select>
          </label>
          <label>母题<input id="tke-topic" value="${escAttr(it.topic || '')}" style="width:100%;box-sizing:border-box;padding:6px 8px"></label>
          <label>状态
            <select id="tke-en" style="width:100%;padding:6px 8px">
              <option value="1" ${it.enabled !== false ? 'selected' : ''}>启用</option>
              <option value="0" ${it.enabled === false ? 'selected' : ''}>停用</option>
            </select>
          </label>
        </div>
        <label style="display:block;margin-top:10px">中文标题<input id="tke-title" value="${escAttr(it.title || '')}" style="width:100%;box-sizing:border-box;padding:6px 8px"></label>
        <label style="display:block;margin-top:10px">英文题目（Prompt）<textarea id="tke-pen" rows="2" style="width:100%;box-sizing:border-box;padding:6px 8px">${escapeHtml(it.prompt_en || '')}</textarea></label>
        <label style="display:block;margin-top:10px">中文题目说明<textarea id="tke-pzh" rows="2" style="width:100%;box-sizing:border-box;padding:6px 8px">${escapeHtml(it.prompt_zh || '')}</textarea></label>

        <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px;margin-top:10px">
          <label>建议口语时长（秒）<input id="tke-sec" type="number" value="${it.speak_sec || 45}" style="width:100%;box-sizing:border-box;padding:6px 8px"></label>
          <label>作文文体<input id="tke-genre" value="${escAttr(it.write_genre || '微段落')}" style="width:100%;box-sizing:border-box;padding:6px 8px"></label>
          <label>最少词数<input id="tke-minw" type="number" value="${it.write_min_words || 50}" style="width:100%;box-sizing:border-box;padding:6px 8px"></label>
          <label>最多词数<input id="tke-maxw" type="number" value="${it.write_max_words || 90}" style="width:100%;box-sizing:border-box;padding:6px 8px"></label>
        </div>
        <label style="display:block;margin-top:10px">口语指导<input id="tke-sg" value="${escAttr(it.speak_guide || '')}" style="width:100%;box-sizing:border-box;padding:6px 8px"></label>
        <label style="display:block;margin-top:10px">模拟搭档观点（Lv.5 Part 3/4 选填）<textarea id="tke-partner" rows="2" style="width:100%;box-sizing:border-box;padding:6px 8px">${escapeHtml(it.partner_line || '')}</textarea></label>
        <label style="display:block;margin-top:10px">写作指导<input id="tke-wg" value="${escAttr(it.write_guide || '')}" style="width:100%;box-sizing:border-box;padding:6px 8px"></label>
        <label style="display:block;margin-top:10px">思考步骤（每行一条）<textarea id="tke-steps" rows="3" style="width:100%;box-sizing:border-box;padding:6px 8px">${escapeHtml((it.steps || []).join('\n'))}</textarea></label>
        <label style="display:block;margin-top:10px">交卷前自查（每行一条）<textarea id="tke-chk" rows="3" style="width:100%;box-sizing:border-box;padding:6px 8px">${escapeHtml((it.checklist || []).join('\n'))}</textarea></label>
        <label style="display:block;margin-top:10px">1 档提示 · 思考视角（每行一条）<textarea id="tke-t1" rows="3" style="width:100%;box-sizing:border-box;padding:6px 8px">${escapeHtml((h.tier1_angles || []).join('\n'))}</textarea></label>
        <label style="display:block;margin-top:10px">2 档提示 · 骨架句干（每行一条）<textarea id="tke-t2" rows="3" style="width:100%;box-sizing:border-box;padding:6px 8px">${escapeHtml((h.tier2_frames || []).join('\n'))}</textarea></label>
        <label style="display:block;margin-top:10px">3 档提示 · B2 降维示范<textarea id="tke-t3" rows="4" style="width:100%;box-sizing:border-box;padding:6px 8px">${escapeHtml(h.tier3_sample || '')}</textarea></label>
        <div style="margin-top:12px;display:flex;gap:10px">
          <button class="btn-primary" id="tke-save" type="button">保存题目</button>
        </div>
      </div>
    `
    body.querySelector('#tke-cancel').addEventListener('click', () => { editingItem = null; render() })
    body.querySelector('#tke-save').addEventListener('click', async () => {
      const lines = (sel) => body.querySelector(sel).value.split('\n').map((s) => s.trim()).filter(Boolean)
      const payload = {
        id: body.querySelector('#tke-id').value.trim(),
        level: Number(body.querySelector('#tke-level').value),
        topic: body.querySelector('#tke-topic').value.trim(),
        enabled: body.querySelector('#tke-en').value === '1',
        title: body.querySelector('#tke-title').value.trim(),
        prompt_en: body.querySelector('#tke-pen').value.trim(),
        prompt_zh: body.querySelector('#tke-pzh').value.trim(),
        speak_sec: Number(body.querySelector('#tke-sec').value || 45),
        speak_guide: body.querySelector('#tke-sg').value.trim(),
        partner_line: body.querySelector('#tke-partner').value.trim(),
        write_genre: body.querySelector('#tke-genre').value.trim(),
        write_min_words: Number(body.querySelector('#tke-minw').value || 50),
        write_max_words: Number(body.querySelector('#tke-maxw').value || 90),
        write_guide: body.querySelector('#tke-wg').value.trim(),
        steps: lines('#tke-steps'),
        checklist: lines('#tke-chk'),
        compare_cards: it.compare_cards || [],
        hints: {
          tier1_angles: lines('#tke-t1'),
          tier2_frames: lines('#tke-t2'),
          tier3_sample: body.querySelector('#tke-t3').value.trim(),
        },
      }
      try {
        if (it._isNew) await api.fceThinkAdminCreate(payload)
        else await api.fceThinkAdminUpdate(it.id, payload)
        toast('✅ 题目已保存')
        editingItem = null
        await loadAll()
      } catch (e) {
        toast(`保存失败：${e.message}`)
      }
    })
  }

  await loadAll()
}
