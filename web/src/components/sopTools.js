import { api } from '../api.js'
import { escapeHtml, escAttr } from '../render.js'
import { toast } from '../toast.js'

const QA_PRESETS = {
  uoe: {
    title: '交卷前小口诀（语用微操线 · 可选默念）',
    mantra: '先看搭配定词性，词数否定复数清，时态拼写查一遍，再交卷子心不惊。',
    checks: ['查过否定前缀和单复数', '查过时态与拼写'],
  },
  reading: {
    title: '交卷前小口诀（阅读寻证线 · 可选默念）',
    mantra: '先圈题干回文找，依据划线别乱猜，原词重现小心坑，意思对上才算对。',
    checks: ['每题都在原文找到了依据', '没有只看原词复现就盲选'],
  },
  listening: {
    title: '交卷前小口诀（听力抢跑线 · 可选默念）',
    mantra: '听前扫词先预判，转折改口耳朵竖，填空只写听到词，拼写单复读一遍。',
    checks: ['留意了转折词与改口', '填空拼写和单复数能读通'],
  },
}

const TRAP_CHIPS = ['原词坑', '改口坑', '答非所问', '词形漏改']

/** 交卷前轻量可选 QA 口诀条（不拦截交卷，防孩子抵触）。 */
export function qaMantraHtml(pipeline = 'uoe') {
  const p = QA_PRESETS[pipeline] || QA_PRESETS.uoe
  return `
    <div class="sop-qa-box">
      <div class="sop-qa-head">
        <b>${escapeHtml(p.title)}</b>
      </div>
      <p class="sop-mantra">${escapeHtml(p.mantra)}</p>
      <div class="sop-qa-checks">
        ${p.checks.map((c) => `<label class="sop-qa-chk"><input type="checkbox"/><span>${escapeHtml(c)}</span></label>`).join('')}
      </div>
    </div>
  `
}

/** 错题 10 秒 SOP 断点贴标栏（三选一：没按步骤 / 词句不认识 / 掉进干扰坑）。 */
export function errorTagBarHtml({ source, itemKey, atomicSkill, promptText = '', existing = null }) {
  const curBt = existing?.break_type || ''
  const curTrap = existing?.trap_tag || ''
  return `
    <div class="sop-tag-bar"
         data-sop-src="${escAttr(source)}"
         data-sop-key="${escAttr(itemKey)}"
         data-sop-skill="${escAttr(atomicSkill)}"
         data-sop-prompt="${escAttr(String(promptText || '').slice(0, 160))}">
      <span class="sop-tag-lbl">10秒错因定位：</span>
      <button type="button" class="chip sop-bt ${curBt === 'process' ? 'active' : ''}" data-bt="process">没按步骤</button>
      <button type="button" class="chip sop-bt ${curBt === 'knowledge' ? 'active' : ''}" data-bt="knowledge">词句不认识</button>
      <button type="button" class="chip sop-bt ${curBt === 'trap' ? 'active' : ''}" data-bt="trap">掉进干扰坑</button>
      <span class="sop-tag-saved">${curBt ? '已记录' : ''}</span>
      <div class="sop-trap-row" ${curBt === 'trap' ? '' : 'hidden'}>
        <span class="muted">坑点：</span>
        ${TRAP_CHIPS.map((t) => `<button type="button" class="chip sop-tt ${curTrap === t ? 'active' : ''}" data-tt="${escAttr(t)}">${escapeHtml(t)}</button>`).join('')}
      </div>
    </div>
  `
}

/** 绑定容器内所有 10 秒错因贴标栏事件。 */
export function bindErrorTagBars(container) {
  container.querySelectorAll('.sop-tag-bar').forEach((bar) => {
    const save = async (bt, tt = '') => {
      try {
        await api.sopSaveErrorTag({
          source: bar.dataset.sopSrc,
          item_key: bar.dataset.sopKey,
          atomic_skill: bar.dataset.sopSkill,
          break_type: bt,
          trap_tag: tt,
          prompt_text: bar.dataset.sopPrompt || '',
        })
        bar.querySelectorAll('.sop-bt').forEach((b) => b.classList.toggle('active', b.dataset.bt === bt))
        const trapRow = bar.querySelector('.sop-trap-row')
        if (trapRow) trapRow.hidden = bt !== 'trap'
        bar.querySelectorAll('.sop-tt').forEach((b) => b.classList.toggle('active', b.dataset.tt === tt))
        const savedEl = bar.querySelector('.sop-tag-saved')
        if (savedEl) savedEl.textContent = tt ? `已记录 · ${tt}` : '已记录'
        toast('错因已记录')
      } catch (e) {
        alert('记录失败：' + e.message)
      }
    }
    bar.querySelectorAll('.sop-bt').forEach((btn) =>
      btn.addEventListener('click', () => save(btn.dataset.bt, '')))
    bar.querySelectorAll('.sop-tt').forEach((btn) =>
      btn.addEventListener('click', () => save('trap', btn.dataset.tt)))
  })
}

/** 绑定选项旁「划掉（✗）」排除干扰项按钮。 */
export function bindStrikeouts(container) {
  container.querySelectorAll('.sop-strike-btn').forEach((btn) => {
    btn.addEventListener('click', (e) => {
      e.preventDefault()
      e.stopPropagation()
      const opt = btn.closest('.lg-opt')
      if (opt) opt.classList.toggle('struck')
    })
  })
}
