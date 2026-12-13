import { api } from '../api.js'
import { escapeHtml, escAttr } from '../render.js'
import { createLookupLayer } from './library/lookup.js'
import { toast } from '../toast.js'
import { createRetellRecorder } from './boostRetell.js'
import { qaMantraHtml, errorTagBarHtml, bindErrorTagBars, bindStrikeouts } from '../components/sopTools.js'

const PART_LABEL = {
  1: 'Part 1 · 短对话抓态度与转折',
  2: 'Part 2 · 独白关键词定位',
  3: 'Part 3 · 独白同义替换（精选 4 选 1）',
  4: 'Part 4 · 访谈细节与干扰项',
}

function fmtSec(sec) {
  const s = Math.max(0, Math.floor(Number(sec || 0)))
  const m = Math.floor(s / 60)
  const r = s % 60
  return `${m}:${String(r).padStart(2, '0')}`
}

/**
 * 将原文中命中的 answer_spans（绿底高亮）与 trap_spans（琥珀虚线）安全标注出来。
 * 先按原文精确子串做非重叠区间标注，再逐段转义 HTML，避免 XSS 或标签嵌套错乱。
 */
function renderAnnotatedTranscript(text, answerSpans = [], trapSpans = []) {
  const raw = String(text || '')
  if (!raw) return ''
  const ranges = []
  const addSpans = (spans, kind) => {
    for (const s of spans || []) {
      const needle = String(s || '').trim()
      if (!needle) continue
      const idx = raw.indexOf(needle)
      if (idx >= 0) {
        ranges.push({ start: idx, end: idx + needle.length, kind })
      }
    }
  }
  addSpans(answerSpans, 'ans')
  addSpans(trapSpans, 'trap')
  ranges.sort((a, b) => a.start - b.start || (a.kind === 'ans' ? -1 : 1))

  const clean = []
  let lastEnd = 0
  for (const r of ranges) {
    if (r.start < lastEnd) continue
    clean.push(r)
    lastEnd = r.end
  }

  let html = ''
  let pos = 0
  for (const r of clean) {
    if (r.start > pos) html += escapeHtml(raw.slice(pos, r.start))
    const seg = escapeHtml(raw.slice(r.start, r.end))
    if (r.kind === 'ans') {
      html += `<mark class="ml-ans-mark" title="答案定位句">${seg}</mark>`
    } else {
      html += `<span class="ml-trap-mark" title="干扰项陷阱">${seg}</span>`
    }
    pos = r.end
  }
  if (pos < raw.length) html += escapeHtml(raw.slice(pos))
  return html
    .split(/\n+/)
    .filter((line) => line.trim())
    .map((line) => `<p>${line}</p>`)
    .join('')
}

/**
 * FCE 听力微精听（零 emoji）：
 * - 每日 1~2 分钟短音频切片（排入周计划 micro_listen_ids 后对学生开放；教师可预览全部）
 * - 三步流程：1. 盲听做题（0.85x/0.95x/1.0x + 倒退 5 秒 + 可选选项关键词提示）
 *           → 2. 原文拆坑（绿底答案句 + 虚线干扰陷阱 + 同义替换对照 + 双击查词）
 *           → 3. 1.0x 脱稿复听打卡
 */
export async function mountFceMicroListen(el, { role = 'student' } = {}) {
  let listData = null
  let curClip = null
  let answers = {}
  let startedAt = 0
  let showHints = false
  let hideScriptForRelisten = false
  let filterTest = 0
  let lookup = null
  let activeAudio = null
  let noteRecorder = null
  let existingTags = new Map()

  function cleanup() {
    if (lookup) {
      lookup.destroy()
      lookup = null
    }
    if (activeAudio) {
      try { activeAudio.pause() } catch { /* ignore */ }
      activeAudio = null
    }
    if (noteRecorder) {
      try { noteRecorder.destroy() } catch { /* ignore */ }
      noteRecorder = null
    }
  }

  async function loadList() {
    cleanup()
    curClip = null
    el.innerHTML = '<div class="view-head"><h1>FCE 听力微精听</h1><p>加载中…</p></div>'
    try {
      listData = await api.fceMicroListenList()
      renderList()
    } catch (e) {
      el.innerHTML = `<div class="view-head"><h1>FCE 听力微精听</h1><p style="color:#b42318">加载失败：${escapeHtml(e.message)}</p></div>`
    }
  }

  function renderList() {
    const allItems = (listData && listData.items) || []
    const tests = [...new Set(allItems.map((x) => Number(x.test_id || 1)))].sort((a, b) => a - b)
    const items = filterTest ? allItems.filter((x) => Number(x.test_id || 1) === filterTest) : allItems
    const byPart = new Map()
    for (const it of items) {
      const p = Number(it.part || 1)
      if (!byPart.has(p)) byPart.set(p, [])
      byPart.get(p).push(it)
    }

    const filterBar = tests.length > 1 ? `
      <div class="chip-row" style="margin-bottom:14px">
        <button type="button" class="chip ${filterTest === 0 ? 'ml-spd active' : ''}" data-ftest="0">全部（${allItems.length} 段）</button>
        ${tests.map((t) => {
          const cnt = allItems.filter((x) => Number(x.test_id || 1) === t).length
          return `<button type="button" class="chip ${filterTest === t ? 'ml-spd active' : ''}" data-ftest="${t}">Test ${t}（${cnt}）</button>`
        }).join('')}
      </div>` : ''

    const groups = [...byPart.entries()].sort((a, b) => a[0] - b[0]).map(([part, arr]) => {
      const doneN = arr.filter((x) => x.done).length
      return `
        <section class="nf-week-sec">
          <div class="nf-week-head">
            <h3>${escapeHtml(PART_LABEL[part] || `Part ${part}`)}（${doneN}/${arr.length} 段）</h3>
          </div>
          <div class="nf-cards">
            ${arr.map((c) => {
              const noteBadge = c.has_note_audio ? ' · 拆坑已读' : ''
              const statusHtml = c.done
                ? (c.relistened
                    ? `<span class="nf-done-tag">已打卡 · ${c.correct_n}/${c.total_n} 正确 · 已复听${noteBadge}</span>`
                    : `<span class="ml-pending-tag">已交卷 ${c.correct_n}/${c.total_n} · 待 1.0x 复听${noteBadge}</span>`)
                : '<span class="nf-todo-tag">开始精听 ›</span>'
              return `
                <button type="button" class="card nf-card ${c.done ? 'done' : ''}" data-cid="${escAttr(c.id)}">
                  <div class="nf-card-top">
                    <span class="nf-topic">Test ${c.test_id} · Part ${c.part}</span>
                    <span class="nf-meta">${fmtSec(c.duration_sec)} · ${c.question_count} 题</span>
                  </div>
                  <b class="nf-title">${escapeHtml(c.title)}</b>
                  <div class="nf-foot">${statusHtml}</div>
                </button>`
            }).join('')}
          </div>
        </section>`
    }).join('')

    const emptyMsg = role === 'teacher'
      ? '<p class="muted">暂无听力微片段，请前往「备课中心 → FCE 听力微精听管理」维护。</p>'
      : '<div class="card" style="padding:18px 20px"><p class="muted" style="margin:0">本周尚未排入 FCE 听力微精听片段。老师在周计划中排课后，对应片段将在此自动开放。</p></div>'

    el.innerHTML = `
      <div class="view-head">
        <h1>FCE 听力微精听</h1>
        <p>每段 30~90 秒真题微切片：先盲听做题，再展开原文拆解干扰陷阱与同义替换，最后 1.0x 原速脱稿复听打卡。${allItems.length ? `已开放 <b>${listData?.total || 0}</b> 段，已完成 <b>${listData?.done_count || 0}</b> 段。` : ''}</p>
      </div>
      ${filterBar}
      ${groups || emptyMsg}
    `
    el.querySelectorAll('[data-ftest]').forEach((btn) =>
      btn.addEventListener('click', () => {
        filterTest = Number(btn.dataset.ftest || 0)
        renderList()
      }))
    el.querySelectorAll('[data-cid]').forEach((btn) =>
      btn.addEventListener('click', () => openClip(btn.dataset.cid)))
  }

  async function openClip(id) {
    cleanup()
    showHints = false
    hideScriptForRelisten = false
    el.innerHTML = '<div class="view-head"><h1>加载片段中…</h1></div>'
    try {
      const [clip, tags] = await Promise.all([
        api.fceMicroListenGet(id),
        api.sopListErrorTags({ source: 'micro_listen', prefix: `${id}:` }).catch(() => ({ items: [] })),
      ])
      curClip = clip
      existingTags = new Map((tags?.items || []).map((t) => [t.item_key, t]))
      answers = (curClip.attempt && curClip.attempt.answers) ? { ...curClip.attempt.answers } : {}
      startedAt = Date.now()
      renderClip()
    } catch (e) {
      alert('打开失败：' + e.message)
      loadList()
    }
  }

  function renderClip(result = null) {
    cleanup()
    const c = curClip
    const done = Boolean(result || c.attempt)
    const relistened = Boolean(result ? result.relistened : c.attempt?.relistened)
    const qs = result ? result.questions : (c.questions || [])
    const correctN = result ? result.correct_n : (c.attempt?.correct_n ?? 0)
    const totalN = result ? result.total_n : (c.attempt?.total_n ?? qs.length)
    const transcript = result ? result.transcript : (c.transcript || '')
    const answerSpans = result ? result.answer_spans : (c.answer_spans || [])
    const trapSpans = result ? result.trap_spans : (c.trap_spans || [])
    const trapNote = result ? result.trap_note : (c.trap_note || '')
    const paraphrases = result ? result.paraphrases : (c.paraphrases || [])
    const audioUrl = api.fceMicroListenAudioUrl(c.id)

    el.innerHTML = `
      <div class="nf-reader-head">
        <button type="button" class="chip" id="ml-back">‹ 返回列表</button>
        <span class="nf-topic">Test ${c.test_id} · Part ${c.part}</span>
        <span class="muted">本段时长 ${fmtSec(c.duration_sec)} · 共 ${qs.length} 题</span>
      </div>

      <div class="ml-steps">
        <span class="ml-step ${!done ? 'active' : 'done'}">1. 盲听做题</span>
        <span class="ml-step-sep">›</span>
        <span class="ml-step ${done && !relistened ? 'active' : (relistened ? 'done' : '')}">2. 原文拆坑</span>
        <span class="ml-step-sep">›</span>
        <span class="ml-step ${relistened ? 'done' : (done ? 'active' : '')}">3. 1.0x 复听打卡</span>
      </div>

      <section class="card ml-player-card">
        <h2 class="ml-title">${escapeHtml(c.title)}</h2>
        ${c.has_audio ? `
          <audio id="ml-audio" preload="metadata" src="${escAttr(audioUrl)}"></audio>
          <div class="ml-controls">
            <button type="button" class="btn-primary" id="ml-play">播放</button>
            <button type="button" class="chip" id="ml-rew">倒退 5 秒</button>
            <button type="button" class="chip" id="ml-replay">重播本段</button>
            <div class="ml-speeds" role="group" aria-label="语速切换">
              <button type="button" class="chip ml-spd" data-rate="0.85">0.85x</button>
              <button type="button" class="chip ml-spd" data-rate="0.95">0.95x</button>
              <button type="button" class="chip ml-spd active" data-rate="1">1.0x</button>
            </div>
          </div>
          <div class="ml-progress-row">
            <span class="ml-time" id="ml-cur">0:00</span>
            <input type="range" id="ml-seek" min="0" max="${Math.max(1, c.duration_sec || 40)}" value="0" step="0.1" class="ml-seek"/>
            <span class="ml-time" id="ml-dur">${fmtSec(c.duration_sec)}</span>
          </div>
        ` : '<p class="muted">该片段音频文件暂未就位，请联系老师在后台重新切分。</p>'}
      </section>

      <section class="card nf-quiz">
        <div class="nf-quiz-head">
          <h3>${done ? '答题核对' : '第一步：盲听作答（交卷后展开原文）'}</h3>
          <div class="chip-row">
            <button type="button" class="chip" id="ml-toggle-hints">${showHints ? '隐藏选项关键词提示' : '显示选项关键词提示'}</button>
            ${done ? `<b class="nf-score">得分：${correctN}/${totalN}</b>` : ''}
          </div>
        </div>
        ${qs.map((q, i) => {
          const isGap = q.type === 'gapFill' || !(q.options && q.options.length)
          const rawVal = String(answers[q.id] ?? q.user_answer ?? '')
          const picked = isGap ? rawVal : rawVal.toUpperCase()
          const isOk = done && (q.correct != null ? q.correct : (!isGap && picked === String(q.answer || '').toUpperCase()))
          return `
            <div class="nf-q ${done ? (isOk ? 'ok' : 'bad') : ''}">
              <p class="nf-q-stem"><b>Q${q.qnum || (i + 1)}.</b> ${escapeHtml(q.stem || '')}</p>
              ${isGap ? `
                <div class="ml-gap-row">
                  <input type="text" class="ml-gap-input" data-gap="${escAttr(q.id)}" value="${escAttr(picked)}" placeholder="输入听到的单词或短语（1~3 个词）"/>
                </div>
              ` : `
                <div class="lg-opts">
                  ${(q.options || []).map((opt, oi) => {
                    const letter = 'ABCD'[oi]
                    const ch = picked === letter
                    const hint = (q.hints || [])[oi] || ''
                    return `<label class="lg-opt ${ch ? 'picked' : ''}">
                      <input type="radio" name="ml_${escAttr(q.id)}" value="${letter}" ${ch ? 'checked' : ''}/>
                      <span style="flex:1">${escapeHtml(opt)}${showHints && hint ? `<em class="ml-opt-hint">（${escapeHtml(hint)}）</em>` : ''}</span>
                      <button type="button" class="sop-strike-btn" title="划掉此干扰项">✗</button>
                    </label>`
                  }).join('')}
                </div>
              `}
              ${done && (q.explain || q.answer) ? `<p class="lg-q-exp">${isOk ? '回答正确 · ' : `正确答案 ${escapeHtml(q.answer || '')} · `}${escapeHtml(q.explain || '')}</p>` : ''}
              ${done && !isOk ? errorTagBarHtml({
                source: 'micro_listen',
                itemKey: `${c.id}:${q.id}`,
                atomicSkill: c.part === 2 ? 'listening_spell' : (c.part === 3 ? 'paraphrase' : 'cohesion'),
                promptText: `${c.title} · ${q.stem || ''}`,
                existing: existingTags.get(`${c.id}:${q.id}`),
              }) : ''}
            </div>`
        }).join('')}
        ${!done ? qaMantraHtml('listening') : ''}
        <div class="chip-row" style="margin-top:14px">
          <button type="button" class="btn-primary" id="ml-submit">${done ? '重新提交核对' : '提交答案并展开原文拆坑'}</button>
          <button type="button" class="chip" id="ml-back-2">返回列表</button>
        </div>
      </section>

      ${(done || role === 'teacher') && transcript ? `
        <section class="card ml-breakdown">
          <div class="nf-quiz-head">
            <h3>第二步：原文拆坑与同义替换（双击或划选任意单词可查词）</h3>
            <div class="ml-legend">
              <span class="ml-ans-mark">绿底 = 答案定位句</span>
              <span class="ml-trap-mark">虚线 = 干扰项陷阱</span>
            </div>
          </div>
          ${hideScriptForRelisten ? `
            <div class="ml-hidden-script">
              <p class="muted">当前已收起原文，请专注用 1.0x 原速脱稿复听本段。</p>
              <button type="button" class="chip" id="ml-show-script">重新展开原文</button>
            </div>
          ` : `
            <div class="ml-transcript" id="ml-transcript">
              ${renderAnnotatedTranscript(transcript, answerSpans, trapSpans)}
            </div>
          `}

          ${trapNote ? `
            <div class="ml-trap-box">
              <b>干扰项避坑解析</b>
              <p>${escapeHtml(trapNote)}</p>
            </div>
          ` : ''}

          ${paraphrases.length ? `
            <div class="ml-para-box">
              <b>同义替换对照</b>
              <table class="ml-para-table">
                <thead>
                  <tr><th>原音频表达</th><th>选项同义替换</th><th>拆解提示</th></tr>
                </thead>
                <tbody>
                  ${paraphrases.map((p) => `
                    <tr>
                      <td>${escapeHtml(p.audio || '')}</td>
                      <td>${escapeHtml(p.option || '')}</td>
                      <td>${escapeHtml(p.note || '')}</td>
                    </tr>`).join('')}
                </tbody>
              </table>
            </div>
          ` : ''}

          ${done && (trapNote || paraphrases.length) ? `
            <div style="margin-top:14px;padding:12px 14px;background:#f7f9ff;border:1px solid #d9e2ff;border-radius:10px">
              <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px">
                <div>
                  <b>🎙️ 朗读「干扰项避坑解析」与「同义替换对照」</b>
                  <p class="muted" style="margin:3px 0 0;font-size:12.5px">把上面两块内容大声读一遍并提交录音，确保真正消化、加深记忆。</p>
                </div>
                ${(curClip.attempt?.has_note_audio || result?.has_note_audio)
                  ? `<span class="pill" style="background:#e8f7ee;color:#146c3a">✅ 已朗读提交（${fmtSec(curClip.attempt?.note_sec || result?.note_sec || 0)}）</span>`
                  : '<span class="pill">待朗读</span>'}
              </div>
              <div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap;margin-top:10px">
                <button type="button" class="btn-primary" id="ml-note-rec-btn">
                  ${(curClip.attempt?.has_note_audio || result?.has_note_audio) ? '🎙️ 重新朗读录音' : '🎙️ 开始朗读录音'}
                </button>
                <span id="ml-note-rec-time" style="font-weight:600;font-variant-numeric:tabular-nums"></span>
                <div style="width:110px;height:8px;background:#e4e8f4;border-radius:99px;overflow:hidden">
                  <div id="ml-note-rec-level" style="height:100%;width:0%;background:#2b7a4b;transition:width .06s"></div>
                </div>
              </div>
              <p id="ml-note-rec-msg" class="muted" style="margin:6px 0 0;font-size:12.5px"></p>
              <div id="ml-note-audio-wrap" style="margin-top:8px;${(curClip.attempt?.has_note_audio || result?.has_note_audio) ? '' : 'display:none'}">
                <audio id="ml-note-audio-el" controls preload="none"
                  src="${(curClip.attempt?.has_note_audio || result?.has_note_audio) ? escAttr(api.fceMicroListenNoteAudioUrl(c.id)) : ''}"
                  style="height:32px;max-width:100%"></audio>
              </div>
            </div>
          ` : ''}
        </section>

        ${done ? `
          <section class="card ml-relisten-card">
            <div>
              <h3>第三步：1.0x 原速脱稿复听打卡</h3>
              <p class="muted" style="margin:4px 0 0">看懂原文陷阱后，收起原文按 1.0x 原速再听一遍，把刚才卡壳的连读和同义替换听顺。</p>
            </div>
            <div class="chip-row">
              <button type="button" class="chip" id="ml-blind-relisten">收起原文 · 1.0x 重播</button>
              <button type="button" class="btn-primary" id="ml-checkin" ${relistened ? 'disabled' : ''}>
                ${relistened ? '已完成复听打卡' : '本段已听懂，完成打卡'}
              </button>
            </div>
          </section>
        ` : ''}
      ` : ''}
    `

    // 绑定短音频播放器
    const audio = el.querySelector('#ml-audio')
    if (audio) {
      activeAudio = audio
      const playBtn = el.querySelector('#ml-play')
      const curEl = el.querySelector('#ml-cur')
      const durEl = el.querySelector('#ml-dur')
      const seekEl = el.querySelector('#ml-seek')

      const syncPlayLabel = () => {
        if (playBtn) playBtn.textContent = audio.paused ? '播放' : '暂停'
      }
      audio.addEventListener('loadedmetadata', () => {
        if (Number.isFinite(audio.duration) && audio.duration > 0) {
          if (seekEl) seekEl.max = String(audio.duration)
          if (durEl) durEl.textContent = fmtSec(audio.duration)
        }
      })
      audio.addEventListener('timeupdate', () => {
        if (curEl) curEl.textContent = fmtSec(audio.currentTime)
        if (seekEl) seekEl.value = String(audio.currentTime)
      })
      audio.addEventListener('play', syncPlayLabel)
      audio.addEventListener('pause', syncPlayLabel)
      audio.addEventListener('ended', syncPlayLabel)

      playBtn?.addEventListener('click', () => {
        if (audio.paused) audio.play().catch(() => {})
        else audio.pause()
      })
      el.querySelector('#ml-rew')?.addEventListener('click', () => {
        audio.currentTime = Math.max(0, audio.currentTime - 5)
      })
      el.querySelector('#ml-replay')?.addEventListener('click', () => {
        audio.currentTime = 0
        audio.play().catch(() => {})
      })
      seekEl?.addEventListener('input', () => {
        audio.currentTime = Number(seekEl.value || 0)
      })
      el.querySelectorAll('.ml-spd').forEach((btn) =>
        btn.addEventListener('click', () => {
          const rate = Number(btn.dataset.rate || 1)
          audio.playbackRate = rate
          el.querySelectorAll('.ml-spd').forEach((b) => b.classList.toggle('active', b === btn))
        }))
    }

    // 绑定划词查词（复用全站 ECDICT + 词光插画 + TTS）
    const transcriptEl = el.querySelector('#ml-transcript')
    if (transcriptEl) {
      lookup = createLookupLayer(transcriptEl, { directLookupOnDouble: true, feature: 'fce_micro_listen' })
    }
    // 绑定「朗读干扰项避坑解析 + 同义替换对照」录音机
    const noteRecBtn = el.querySelector('#ml-note-rec-btn')
    if (noteRecBtn) {
      const noteMsgEl = el.querySelector('#ml-note-rec-msg')
      const noteAudioWrap = el.querySelector('#ml-note-audio-wrap')
      const noteAudioEl = el.querySelector('#ml-note-audio-el')
      noteRecorder = createRetellRecorder({
        btn: noteRecBtn,
        timeEl: el.querySelector('#ml-note-rec-time'),
        msgEl: noteMsgEl,
        levelEl: el.querySelector('#ml-note-rec-level'),
        maxSec: 300,
        startLabel: '🎙️ 开始朗读录音',
        stopLabel: '⏹ 停止并提交录音',
        doneLabel: '🎙️ 重新朗读录音',
        onSubmit: async ({ blob, b64, duration }) => {
          const r = await api.fceMicroListenSubmitNoteAudio(c.id, {
            audio_b64: b64,
            mime: (blob && blob.type) || 'audio/webm',
            duration_sec: duration,
          })
          if (curClip.attempt) {
            curClip.attempt.has_note_audio = true
            curClip.attempt.note_sec = r.note_sec || duration
          }
          if (result) {
            result.has_note_audio = true
            result.note_sec = r.note_sec || duration
          }
          if (noteAudioEl && noteAudioWrap) {
            const url = api.fceMicroListenNoteAudioUrl(c.id)
            noteAudioEl.src = `${url}${url.includes('?') ? '&' : '?'}t=${Date.now()}`
            noteAudioWrap.style.display = ''
          }
          if (noteMsgEl) noteMsgEl.textContent = `✅ 拆坑朗读录音已提交（${fmtSec(r.note_sec || duration)}）`
          toast('🎙️ 拆坑与同义替换朗读已保存')
        },
      })
    }
    bindStrikeouts(el)
    bindErrorTagBars(el)

    el.querySelector('#ml-back')?.addEventListener('click', loadList)
    el.querySelector('#ml-back-2')?.addEventListener('click', loadList)
    el.querySelector('#ml-toggle-hints')?.addEventListener('click', () => {
      showHints = !showHints
      renderClip(result)
    })
    el.querySelector('#ml-show-script')?.addEventListener('click', () => {
      hideScriptForRelisten = false
      renderClip(result)
    })
    el.querySelector('#ml-blind-relisten')?.addEventListener('click', () => {
      hideScriptForRelisten = true
      renderClip(result)
      const a = el.querySelector('#ml-audio')
      if (a) {
        a.playbackRate = 1
        a.currentTime = 0
        a.play().catch(() => {})
      }
    })
    el.querySelector('#ml-checkin')?.addEventListener('click', async () => {
      try {
        await api.fceMicroListenRelisten(c.id)
        if (curClip.attempt) curClip.attempt.relistened = true
        if (result) result.relistened = true
        toast('复听打卡完成')
        renderClip(result)
      } catch (e) {
        alert('打卡失败：' + e.message)
      }
    })
    el.querySelectorAll('input[type="radio"]').forEach((r) =>
      r.addEventListener('change', () => {
        const qid = r.name.slice(3)
        answers[qid] = r.value
        r.closest('.lg-opts')?.querySelectorAll('.lg-opt').forEach((l) =>
          l.classList.toggle('picked', l.querySelector('input').checked))
      }))
    el.querySelectorAll('input[data-gap]').forEach((inp) =>
      inp.addEventListener('input', () => {
        answers[inp.dataset.gap] = inp.value
      }))
    el.querySelector('#ml-submit')?.addEventListener('click', async () => {
      const dur = Math.max(1, Math.round((Date.now() - startedAt) / 1000))
      try {
        const res = await api.fceMicroListenSubmit(c.id, { answers, durationSec: dur })
        curClip.attempt = {
          answers: { ...answers },
          correct_n: res.correct_n,
          total_n: res.total_n,
          relistened: res.relistened,
          duration_sec: res.duration_sec,
          submitted_at: res.submitted_at,
        }
        toast(`已交卷：对 ${res.correct_n}/${res.total_n} 题，原文已展开`)
        renderClip(res)
      } catch (e) {
        alert('提交失败：' + e.message)
      }
    })
  }

  const deepId = new URLSearchParams((location.hash.split('?')[1] || '')).get('id')
  if (deepId) {
    await openClip(deepId)
  } else {
    await loadList()
  }
}
