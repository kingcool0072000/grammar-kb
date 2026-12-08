import { api } from '../api.js'
import { escapeHtml, escAttr } from '../render.js'
import { fmtDur } from '../fmt.js'
import { speak } from '../tts.js'
import { toast } from '../toast.js'
import { createRetellRecorder } from './boostRetell.js'

const THINK_TAG_LABEL = {
  shallow: '思维展开偏浅',
  clear: '思维清晰',
  deep: '思维有层次',
}
const EXPR_TAG_LABEL = {
  literal: '表达偏直译',
  smooth: '表达较通顺',
  solid: 'B2 表达稳妥',
}

/** 清理 OCR 识别手写英文时的常见硬断行、全角标点与多余空格，保留段落空行。 */
export function cleanOcrText(raw) {
  if (!raw) return ''
  let text = String(raw)
    .replace(/\r\n?/g, '\n')
    .replace(/[\u2018\u2019]/g, "'")
    .replace(/[\u201C\u201D]/g, '"')
    .replace(/，/g, ', ')
    .replace(/。/g, '. ')
    .replace(/？/g, '? ')
    .replace(/！/g, '! ')
    .replace(/；/g, '; ')
    .replace(/：/g, ': ')
  const paras = text
    .split(/\n{2,}/)
    .map((p) =>
      p
        .replace(/-\n\s*/g, '')
        .replace(/\n+/g, ' ')
        .replace(/\s+([,.;:?!])/g, '$1')
        .replace(/([,.;:?!])([A-Za-z])/g, '$1 $2')
        .replace(/[ \t]{2,}/g, ' ')
        .trim(),
    )
    .filter(Boolean)
  return paras.join('\n\n')
}

export function countEnglishWords(text) {
  if (!text) return 0
  const m = String(text).match(/[A-Za-z0-9]+(?:['’][A-Za-z0-9]+)?/g)
  return m ? m.length : 0
}

function countSentences(text) {
  if (!text || !text.trim()) return 0
  const parts = String(text).split(/[.!?]+/).map((s) => s.trim()).filter(Boolean)
  return parts.length
}

function countParagraphs(text) {
  if (!text || !text.trim()) return 0
  return String(text).split(/\n\s*\n/).map((s) => s.trim()).filter(Boolean).length
}

/** 学生版 · FCE 口写 · 思维表达（5 级爬坡 + 一题两练：录音模拟 + 家长 OCR 文本录入）。 */
export async function mountFceThink(el, { role = 'student' } = {}) {
  let listData = null
  let activeLevel = 0 // 0 = 全部已开放
  let activeId = null
  let recorderHandle = null

  function cleanup() {
    if (recorderHandle) {
      recorderHandle.destroy()
      recorderHandle = null
    }
  }

  async function loadList() {
    cleanup()
    el.innerHTML = '<p class="muted">加载中…</p>'
    try {
      listData = await api.fceThinkList()
    } catch (e) {
      el.innerHTML = `
        <div class="view-head">
          <h1>FCE 口写 · 思维表达</h1>
          <p style="color:#b42318">${escapeHtml(e.message || '加载失败')}</p>
        </div>`
      return
    }
    renderList()
  }

  function renderList() {
    const levels = listData.levels || []
    const items = listData.items || []
    const access = listData.access || { max_level: 5 }
    const maxLv = role === 'teacher' ? 5 : Number(access.max_level || 2)
    const visible = activeLevel ? items.filter((x) => x.level === activeLevel) : items
    const doneSpeak = items.filter((x) => x.submission?.has_audio).length
    const doneEssay = items.filter((x) => x.submission?.has_essay).length

    el.innerHTML = `
      <div class="view-head">
        <h1>FCE 口写 · 思维表达</h1>
        <p>一题两练：先口头说顺逻辑，再手写作文由家长 OCR 录入。按 Lv.1 → Lv.5 循序渐进提升思维与 B2 表达力。</p>
      </div>

      ${role === 'teacher' ? `
        <div class="chip-row" style="margin-bottom:12px">
          <a class="chip" href="#/prep">‹ 返回备课中心</a>
          <a class="chip" href="#/thinkAdmin">⚙️ 内容管理与按孩子开放</a>
          <span class="muted" style="font-size:13px">当前为教师预览视角（展示全部 5 级）</span>
        </div>` : ''}

      <div class="card" style="padding:14px 16px;margin-bottom:14px">
        <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;margin-bottom:10px">
          <b>🎯 难度爬坡阶梯（当前已开放至 Lv.${maxLv}）</b>
          <span class="muted" style="font-size:13px">🎙️ 口语已交 ${doneSpeak}/${items.length} · ✍️ 作文已交 ${doneEssay}/${items.length}</span>
        </div>
        <div class="chip-row" id="tk-lv-bar">
          <button class="chip ${activeLevel === 0 ? 'active' : ''}" data-lv="0" type="button">全部 (${items.length})</button>
          ${levels.map((lv) => {
            const locked = lv.level > maxLv
            const cnt = items.filter((x) => x.level === lv.level).length
            return `
              <button class="chip ${activeLevel === lv.level ? 'active' : ''}"
                data-lv="${lv.level}" type="button" ${locked ? 'disabled style="opacity:.45;cursor:not-allowed"' : ''}
                title="${escAttr(lv.desc)}">
                Lv.${lv.level} ${escapeHtml(lv.short)}${locked ? ' 🔒' : ` (${cnt})`}
              </button>`
          }).join('')}
        </div>
        ${activeLevel ? `
          <p class="muted" style="margin:8px 0 0;font-size:13px">
            <b>${escapeHtml(levels.find((l) => l.level === activeLevel)?.name || '')}</b>：
            ${escapeHtml(levels.find((l) => l.level === activeLevel)?.desc || '')}
          </p>` : ''}
      </div>

      ${visible.length ? `
        <div class="nf-grid">
          ${visible.map((it) => {
            const sub = it.submission
            const hasSpeak = !!sub?.has_audio
            const hasEssay = !!sub?.has_essay
            const graded = !!sub?.graded_at
            return `
              <article class="card nf-card" data-open="${escAttr(it.id)}" style="cursor:pointer">
                <div class="nf-card-top">
                  <span class="nf-topic">Lv.${it.level} · ${escapeHtml(it.topic)}</span>
                  <span class="muted" style="font-size:12px">${escapeHtml(it.write_genre)} · ${it.write_min_words}-${it.write_max_words}词</span>
                </div>
                <h3 style="margin:8px 0 6px;font-size:16px">${escapeHtml(it.title)}</h3>
                <p class="muted" style="font-size:13px;margin:0 0 10px;line-height:1.5">${escapeHtml(it.prompt_zh || it.prompt_en)}</p>
                <div style="display:flex;gap:6px;flex-wrap:wrap;font-size:12px">
                  <span class="pill" style="${hasSpeak ? 'background:#e8f7ee;color:#146c3a' : ''}">
                    🎙️ ${hasSpeak ? `口语已交 (${fmtDur(sub.speak_sec)})` : `口语 ${it.speak_sec}s`}
                  </span>
                  <span class="pill" style="${hasEssay ? 'background:#e8f7ee;color:#146c3a' : ''}">
                    ✍️ ${hasEssay ? `作文已交 (${sub.essay_words}词)` : '手写待录'}
                  </span>
                  ${graded ? `
                    <span class="pill" style="background:#eef2ff;color:#3540a5">
                      ✅ 已批${sub.speak_score != null ? ` 口${sub.speak_score}` : ''}${sub.write_score != null ? ` 写${sub.write_score}` : ''}
                    </span>` : ''}
                </div>
              </article>`
          }).join('')}
        </div>
      ` : `
        <div class="card" style="padding:20px">
          <p class="muted" style="margin:0">当前档位暂无题目。</p>
        </div>
      `}
    `

    el.querySelectorAll('#tk-lv-bar [data-lv]').forEach((btn) => {
      btn.addEventListener('click', () => {
        if (btn.disabled) return
        activeLevel = Number(btn.dataset.lv || 0)
        renderList()
      })
    })
    el.querySelectorAll('[data-open]').forEach((card) => {
      card.addEventListener('click', () => openItem(card.dataset.open))
    })
  }

  async function openItem(id) {
    cleanup()
    activeId = id
    el.innerHTML = '<p class="muted">加载题目中…</p>'
    let item = null
    try {
      item = await api.fceThinkGet(id)
    } catch (e) {
      el.innerHTML = `<p style="color:#b42318">加载失败：${escapeHtml(e.message)}</p><button class="chip" id="tk-back">← 返回列表</button>`
      el.querySelector('#tk-back')?.addEventListener('click', loadList)
      return
    }
    renderDetail(item)
  }

  function renderDetail(item) {
    cleanup()
    const sub = item.submission || {}
    const hints = item.hints || {}
    const showStepsDefault = item.level <= 2
    let openedTier = Number(sub.hint_tier || 0)
    const audioSrc = sub.has_audio && sub.id ? api.fceThinkAudioUrl(sub.id) : ''

    el.innerHTML = `
      <div class="chip-row" style="margin-bottom:12px">
        <button class="chip" id="tk-back" type="button">← 返回题目列表</button>
        <span class="nf-topic">${escapeHtml(item.level_name)}</span>
        <span class="pill">${escapeHtml(item.topic)}</span>
        <span class="pill">${escapeHtml(item.write_genre)} · ${item.write_min_words}–${item.write_max_words} 词</span>
      </div>

      <!-- 题目区 -->
      <section class="card" style="padding:18px;margin-bottom:14px">
        <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:10px;flex-wrap:wrap">
          <h2 style="margin:0;font-size:19px">${escapeHtml(item.title)}</h2>
          <button class="chip" id="tk-read-prompt" type="button">🔊 听英文题目</button>
        </div>
        <p style="font-size:16px;line-height:1.65;margin:10px 0 6px;font-weight:500">${escapeHtml(item.prompt_en)}</p>
        ${item.prompt_zh ? `<p class="muted" style="margin:0;font-size:13.5px;line-height:1.6">${escapeHtml(item.prompt_zh)}</p>` : ''}

        ${(item.compare_cards || []).length ? `
          <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:10px;margin-top:12px">
            ${item.compare_cards.map((c) => `
              <div style="background:var(--bg-soft,#f6f7fb);border:1px solid var(--line,#e4e6ef);border-radius:10px;padding:12px">
                <b style="display:block;margin-bottom:4px">${escapeHtml(c.label || '')}</b>
                <p class="muted" style="margin:0;font-size:13px;line-height:1.55">${escapeHtml(c.desc || '')}</p>
              </div>`).join('')}
          </div>` : ''}

        ${item.partner_line ? `
          <div style="margin-top:12px;background:#f4f7ff;border:1px solid #d7e2ff;border-radius:10px;padding:12px 14px">
            <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:6px">
              <b>💬 模拟搭档观点（先听清再接话回应）</b>
              <button class="chip" id="tk-read-partner" type="button">🔊 播放搭档的话</button>
            </div>
            <p style="margin:0;font-size:14.5px;line-height:1.6;font-style:italic">“${escapeHtml(item.partner_line)}”</p>
          </div>` : ''}

        <!-- 思考步骤 + 三档渐进脚手架 -->
        ${(item.steps || []).length ? `
          <details style="margin-top:12px" ${showStepsDefault ? 'open' : ''}>
            <summary style="cursor:pointer;font-weight:600;font-size:13.5px">🧭 思考步骤（${showStepsDefault ? '本档默认展开' : '卡住时可点开'}）</summary>
            <ul style="margin:8px 0 0;padding-left:20px;font-size:13.5px;line-height:1.65">
              ${item.steps.map((s) => `<li>${escapeHtml(s)}</li>`).join('')}
            </ul>
          </details>` : ''}

        <div style="margin-top:14px;padding-top:12px;border-top:1px dashed var(--line,#e4e6ef)">
          <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">
            <span class="muted" style="font-size:13px">🪜 按需脚手架（默认裸练，卡住再点）：</span>
            <button class="chip" data-tier="1" type="button">1 档 · 思考视角</button>
            <button class="chip" data-tier="2" type="button">2 档 · 骨架句干</button>
            <button class="chip" data-tier="3" type="button">3 档 · B2 降维示范</button>
            <span class="muted" id="tk-tier-note" style="font-size:12px">
              ${openedTier ? `本次已用到 ${openedTier} 档提示` : '当前 0 提示裸练'}
            </span>
          </div>
          <div id="tk-hint-box" style="margin-top:10px;display:none;background:var(--bg-soft,#f8f9fc);border-radius:10px;padding:12px 14px;font-size:13.5px;line-height:1.65"></div>
        </div>

        <div style="margin-top:12px">
          <label style="display:block;font-size:13px;font-weight:600;margin-bottom:4px">
            📝 想法草稿 / 自拟第 3 点笔记（选填，口语与作文共用）
          </label>
          <textarea id="tk-idea-notes" rows="2" placeholder="先用中英文关键词写下你的 2–3 个观点或具体例子，开口和落笔都不容易卡壳…"
            style="width:100%;box-sizing:border-box;padding:8px 10px;border:1px solid var(--line,#d8dbe6);border-radius:8px;font-size:13.5px">${escapeHtml(sub.idea_notes || '')}</textarea>
        </div>
      </section>

      <!-- Step 1: 口语模拟录音 -->
      <section class="card" style="padding:18px;margin-bottom:14px">
        <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px">
          <h3 style="margin:0">Step 1 · 🎙️ 孩子口语模拟录音</h3>
          <span class="pill">建议时长 ${item.speak_sec} 秒</span>
        </div>
        ${item.speak_guide ? `<p class="muted" style="margin:6px 0 12px;font-size:13.5px">${escapeHtml(item.speak_guide)}</p>` : ''}

        <div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap">
          <button class="btn-primary" id="tk-rec-btn" type="button">🎙️ 开始口语录音</button>
          <span id="tk-rec-time" style="font-weight:600;font-variant-numeric:tabular-nums"></span>
          <div style="width:120px;height:8px;background:#e8ebf2;border-radius:99px;overflow:hidden">
            <div id="tk-rec-level" style="height:100%;width:0%;background:#2b7a4b;transition:width .06s"></div>
          </div>
        </div>
        <p id="tk-rec-msg" class="muted" style="margin:8px 0 0;font-size:13px"></p>

        <div id="tk-audio-wrap" style="margin-top:12px;${audioSrc ? '' : 'display:none'}">
          <div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap">
            <span class="pill" style="background:#e8f7ee;color:#146c3a">✅ 已提交录音${sub.speak_sec ? `（${fmtDur(sub.speak_sec)}）` : ''}</span>
            <audio id="tk-audio-el" controls preload="none" src="${escAttr(audioSrc)}" style="height:34px;max-width:100%"></audio>
          </div>
          ${sub.speak_ts ? `<p class="muted" style="margin:4px 0 0;font-size:12px">提交时间：${escapeHtml(sub.speak_ts.replace('T', ' '))}</p>` : ''}
        </div>
      </section>

      <!-- Step 2: 手写作文 · 家长 OCR 文本协助提交 -->
      <section class="card" style="padding:18px;margin-bottom:14px">
        <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px">
          <h3 style="margin:0">Step 2 · ✍️ 手写作文（家长 OCR 文本录入）</h3>
          <span class="pill">目标 ${item.write_min_words}–${item.write_max_words} 词</span>
        </div>
        ${item.write_guide ? `<p class="muted" style="margin:6px 0 10px;font-size:13.5px">${escapeHtml(item.write_guide)}</p>` : ''}

        ${(item.checklist || []).length ? `
          <div style="background:var(--bg-soft,#f8f9fc);border-radius:8px;padding:10px 12px;margin-bottom:12px">
            <b style="font-size:13px;display:block;margin-bottom:6px">📋 交卷前自查（孩子手写完逐条核对）：</b>
            ${item.checklist.map((c, idx) => `
              <label style="display:flex;align-items:center;gap:6px;font-size:13px;margin:4px 0;cursor:pointer">
                <input type="checkbox" class="tk-chk" data-i="${idx}">
                <span>${escapeHtml(c)}</span>
              </label>`).join('')}
          </div>` : ''}

        <div class="chip-row" style="margin-bottom:8px;align-items:center">
          <button class="chip" id="tk-paste-ocr" type="button">📋 粘贴 OCR 文本</button>
          <button class="chip" id="tk-clean-ocr" type="button" title="合并段落内多余硬换行，规范英文标点空格">✨ 整理 OCR 换行</button>
          <span id="tk-word-stat" class="muted" style="font-size:13px;margin-left:auto"></span>
        </div>

        <textarea id="tk-essay-text" rows="8" placeholder="孩子在纸上手写完成后，家长用手机 OCR 识别并粘贴到这里；可点上方「✨ 整理 OCR 换行」自动去掉行尾硬断行，核对错别字后提交…"
          style="width:100%;box-sizing:border-box;padding:12px;border:1px solid var(--line,#d8dbe6);border-radius:10px;font-size:15px;line-height:1.7;font-family:inherit">${escapeHtml(sub.essay_text || '')}</textarea>

        <div style="display:flex;align-items:center;gap:10px;margin-top:10px;flex-wrap:wrap">
          <button class="btn-primary" id="tk-save-essay" type="button">💾 提交手写作文文本</button>
          <span id="tk-essay-msg" class="muted" style="font-size:13px">
            ${sub.essay_ts ? `上次提交：${escapeHtml(sub.essay_ts.replace('T', ' '))}` : '口语和作文各自独立保存，可分次提交'}
          </span>
        </div>
      </section>

      <!-- 家长/教师批改反馈区 -->
      ${sub.graded_at ? `
        <section class="card" style="padding:18px;border-left:4px solid #3540a5">
          <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px">
            <h3 style="margin:0">👩‍🏫 批改反馈</h3>
            <span class="muted" style="font-size:12.5px">批改于 ${escapeHtml(sub.graded_at.replace('T', ' '))}</span>
          </div>
          <div class="chip-row" style="margin:10px 0">
            ${sub.speak_score != null ? `<span class="pill" style="background:#eef2ff;color:#3540a5">🎙️ 口语 ${sub.speak_score} / 10</span>` : ''}
            ${sub.write_score != null ? `<span class="pill" style="background:#eef2ff;color:#3540a5">✍️ 写作 ${sub.write_score} / 10</span>` : ''}
            ${sub.think_tag ? `<span class="pill">${escapeHtml(THINK_TAG_LABEL[sub.think_tag] || sub.think_tag)}</span>` : ''}
            ${sub.expr_tag ? `<span class="pill">${escapeHtml(EXPR_TAG_LABEL[sub.expr_tag] || sub.expr_tag)}</span>` : ''}
          </div>
          ${sub.comment ? `<p style="margin:8px 0;white-space:pre-wrap;line-height:1.65">${escapeHtml(sub.comment)}</p>` : ''}
          ${sub.rewrite_note ? `
            <div style="margin-top:10px;background:#f4fbf7;border:1px solid #c9ebd7;border-radius:8px;padding:10px 12px">
              <b style="font-size:13px;color:#146c3a">✨ B2 降维改写参考</b>
              <p style="margin:6px 0 0;white-space:pre-wrap;line-height:1.65;font-size:14px">${escapeHtml(sub.rewrite_note)}</p>
            </div>` : ''}
        </section>` : ''}
    `

    // 返回
    el.querySelector('#tk-back').addEventListener('click', loadList)

    // TTS 读题 / 读搭档
    el.querySelector('#tk-read-prompt').addEventListener('click', () => {
      if (item.prompt_en) speak(item.prompt_en)
    })
    el.querySelector('#tk-read-partner')?.addEventListener('click', () => {
      if (item.partner_line) speak(item.partner_line)
    })

    // 三档渐进脚手架
    const hintBox = el.querySelector('#tk-hint-box')
    const tierNote = el.querySelector('#tk-tier-note')
    el.querySelectorAll('[data-tier]').forEach((btn) => {
      btn.addEventListener('click', () => {
        const tier = Number(btn.dataset.tier)
        if (tier > openedTier) openedTier = tier
        tierNote.textContent = `本次已用到 ${openedTier} 档提示`
        el.querySelectorAll('[data-tier]').forEach((b) => b.classList.toggle('active', b === btn))
        hintBox.style.display = ''
        if (tier === 1) {
          const list = hints.tier1_angles || []
          hintBox.innerHTML = `<b>1 档 · 思考视角：</b>${list.length
            ? `<ul style="margin:6px 0 0;padding-left:18px">${list.map((x) => `<li>${escapeHtml(x)}</li>`).join('')}</ul>`
            : '<p class="muted" style="margin:4px 0 0">暂无视角提示</p>'}`
        } else if (tier === 2) {
          const list = hints.tier2_frames || []
          hintBox.innerHTML = `<b>2 档 · B2 骨架句干：</b>${list.length
            ? `<ul style="margin:6px 0 0;padding-left:18px">${list.map((x) => `<li><code>${escapeHtml(x)}</code></li>`).join('')}</ul>`
            : '<p class="muted" style="margin:4px 0 0">暂无骨架句干</p>'}`
        } else {
          hintBox.innerHTML = `<b>3 档 · B2 降维示范（看完请合上用自己的话表达）：</b>
            <p style="margin:6px 0 0;white-space:pre-wrap">${escapeHtml(hints.tier3_sample || '暂无示范')}</p>`
        }
      })
    })

    // Step 1: 录音机（复用 boostRetell.js 的 createRetellRecorder）
    const ideaEl = el.querySelector('#tk-idea-notes')
    const audioWrap = el.querySelector('#tk-audio-wrap')
    const audioEl = el.querySelector('#tk-audio-el')
    recorderHandle = createRetellRecorder({
      btn: el.querySelector('#tk-rec-btn'),
      timeEl: el.querySelector('#tk-rec-time'),
      msgEl: el.querySelector('#tk-rec-msg'),
      levelEl: el.querySelector('#tk-rec-level'),
      maxSec: Math.max(120, (item.speak_sec || 60) * 3),
      startLabel: '🎙️ 开始口语录音',
      stopLabel: '⏹ 停止并提交录音',
      doneLabel: '✅ 口语录音已提交！',
      onSubmit: async ({ audioB64, mime, duration }) => {
        const res = await api.fceThinkSubmitSpeak(item.id, {
          audio_b64: audioB64,
          mime,
          duration_sec: duration,
          hint_tier: openedTier,
          idea_notes: ideaEl.value.trim(),
        })
        if (res && res.id) {
          audioEl.src = `${api.fceThinkAudioUrl(res.id)}&t=${Date.now()}`
          audioWrap.style.display = ''
        }
        toast('🎙️ 口语录音已保存')
      },
    })

    // Step 2: OCR 粘贴 + 整理换行 + 实时字数统计
    const essayEl = el.querySelector('#tk-essay-text')
    const statEl = el.querySelector('#tk-word-stat')
    const essayMsg = el.querySelector('#tk-essay-msg')

    function refreshWordStat() {
      const txt = essayEl.value
      const w = countEnglishWords(txt)
      const s = countSentences(txt)
      const p = countParagraphs(txt)
      let badge = ''
      let color = 'var(--ink-soft,#666)'
      if (w === 0) {
        badge = ''
      } else if (w < item.write_min_words) {
        badge = `（还差 ${item.write_min_words - w} 词）`
        color = '#b54708'
      } else if (w > item.write_max_words + 20) {
        badge = '（略偏长，注意精炼）'
        color = '#b54708'
      } else {
        badge = '（字数达标 ✓）'
        color = '#146c3a'
      }
      statEl.style.color = color
      statEl.textContent = `当前 ${w} 词${badge} · ${s} 句 · ${p} 段`
    }
    refreshWordStat()
    essayEl.addEventListener('input', refreshWordStat)

    el.querySelector('#tk-paste-ocr').addEventListener('click', async () => {
      try {
        if (navigator.clipboard && navigator.clipboard.readText) {
          const clip = await navigator.clipboard.readText()
          if (clip) {
            essayEl.value = cleanOcrText(clip)
            refreshWordStat()
            toast('已粘贴并自动整理 OCR 换行')
            return
          }
        }
      } catch { /* 浏览器拒绝对剪贴板直读时退化为聚焦手动粘贴 */ }
      essayEl.focus()
      toast('请直接在下方文本框按 Ctrl/⌘+V 或长按粘贴')
    })

    el.querySelector('#tk-clean-ocr').addEventListener('click', () => {
      const cleaned = cleanOcrText(essayEl.value)
      essayEl.value = cleaned
      refreshWordStat()
      toast('✨ 已合并段落内断行并规范标点')
    })

    el.querySelector('#tk-save-essay').addEventListener('click', async () => {
      const text = essayEl.value.trim()
      if (!text) {
        toast('请先粘贴或输入手写作文文本')
        essayEl.focus()
        return
      }
      const btn = el.querySelector('#tk-save-essay')
      btn.disabled = true
      essayMsg.textContent = '提交中…'
      try {
        const res = await api.fceThinkSubmitEssay(item.id, {
          essay_text: text,
          hint_tier: openedTier,
          idea_notes: ideaEl.value.trim(),
        })
        essayMsg.textContent = `✅ 已提交（${res.essay_words} 词 · ${(res.essay_ts || '').replace('T', ' ')}）`
        toast('✍️ 手写作文已提交，等待批改')
      } catch (e) {
        essayMsg.textContent = `提交失败：${e.message}`
      } finally {
        btn.disabled = false
      }
    })
  }

  await loadList()
  return cleanup
}
