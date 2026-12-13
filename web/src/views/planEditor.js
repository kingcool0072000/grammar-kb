import { api } from '../api.js'
import { escapeHtml } from '../render.js'
import { vocabPaperShort } from '../fmt.js'
import {
  appendPlanItem, removePlanItem, applyVocabTarget,
  vocabRowTitle, hwMismatchWarning, copyTasks,
  defaultVocabLevel, vocabLevelWarning,
  migrateLegacyUnits, tasksForSave, appendVideoUnit,
  appendNce2Unit, removeVideoUnit, removeNce2Unit,
  toggleMicroGroup,
  videoUnitLine, nce2UnitLine,
  videoUnitVids, nce2UnitLessons,
  boostDetailsToggle, boostReady,
  buildStandardFceWeekTasks,
} from './planAdd.js'
import {
  hasPlanItems, includesNum,
  renderBoostBodyHtml, renderSkillMixHtml,
  renderLecOptions, renderFceOptions, renderPaperOptions,
  renderReadingEditHtml, renderVocabFormHtml, renderRowHtml,
  renderAddPanelHtml, renderGenericPickHtml,
  renderReadingAddHtml, renderVideoAddHtml, renderNce2AddHtml, renderMicroAddHtml,
  renderEditorShellHtml, renderPreviewDaysHtml,
} from './planEditor/templates.js'

/** 教师周编辑器：一份清单 + 添加，右边是学生课表预览。 */
export async function openWeekEditor({
  ws, student, week, ed, recentWeeks, weekLabel, onSaved,
}) {
  let topicOn = true
  try {
    const rules = (await api.planRules({ user: student })).rules || []
    const row = rules.find((r) => r.id === 'topic_counts_lecture')
    if (row) topicOn = Boolean(row.value)
  } catch { /* 读不到规则时按默认：专题学完算这讲完成 */ }

  // 装载转换：旧周的扁平 articles/videos 先转成一组 *_units（历史精读仍留在 JSON，
  // 带 legacy 小标）。编辑器不再列出、也不再新增精读。旧的 mode 原样留在 JSON 里。
  let tasks = copyTasks(migrateLegacyUnits(week?.tasks || {}))
  delete tasks.speak
  let openKey = null
  let addOpen = !hasPlanItems(tasks)
  let addType = ''
  let showAll = false
  let videoPick = []
  let nce2Pick = []
  let nce2Task = 'shadow'
  let readBook = ''
  let readChapters = []
  let previewTimer = 0
  let previewSeq = 0
  // ⭐ 提升档：boost_items（口诀卡/句型复述）。旧的 boost_days 保存时原样留下，界面不再让人选周几。
  let boostOpen = false
  let boostType = 'memory'
  let boostTopic = ''
  let boostNode = ''
  let boostPattern = ''
  let boostTopics = null
  let boostPatterns = null
  let boostLoadSeq = 0
  const boostNodeMap = new Map()  // topic_id → 带 memory 字段的节点列表

  const books = ed.books || []
  const lectures = ed.lectures || []
  const videos = ed.videos || []
  const nce2Lessons = ed.nce2 || []
  const nonfictionList = ed.nonfiction || []
  const nfTitles = new Map(nonfictionList.map((a) => [String(a.id), String(a.title || a.id)]))
  const microListenList = ed.micro_listen || []
  const mlTitles = new Map(microListenList.map((c) => [String(c.id), String(c.title || c.id)]))
  const uoeDrillList = ed.uoe_drills || []
  const uoeTitles = new Map(uoeDrillList.map((u) => [String(u.id), String(u.title || u.id)]))
  const fceThinkList = ed.fce_think || []
  const thinkTitles = new Map(fceThinkList.map((x) => [String(x.id), String(x.title || x.id)]))
  const videoTitles = new Map(videos.map((v) => [String(v.vid), String(v.title || v.vid)]))
  const nce2Titles = new Map(nce2Lessons.map((l) => [String(l.id), l.title || ('#' + l.id)]))
  const fceParts = ed.fce_parts || []
  const papers = ed.goal_assets?.vocab_papers || []
  const hwPapers = (ed.goal_assets?.lectures || []).filter((l) => l.has_paper)
  const vLevels = ed.goal_assets?.vocab_levels || []
  const vocabWeek = ed.vocab_week || {}
  const goals = ed.goals || {}
  const done = ed.done || {}

  const dlg = document.createElement('div')
  dlg.className = 'plan-editor'
  document.body.appendChild(dlg)
  const close = () => dlg.remove()

  function lecTitle(n) {
    const l = lectures.find((x) => x.number === Number(n))
      || hwPapers.find((x) => x.number === Number(n))
    return l?.title ? `第${n}讲 ${l.title}` : `第${n}讲`
  }

  function levelStat(level) {
    const row = (vocabWeek.levels || []).find((x) => x.level === Number(level))
    const asset = vLevels.find((x) => x.level === Number(level))
    return {
      words: asset?.words || row?.words || 0,
      base: Number(row?.base) || 0,
      gained: Number(row?.gained) || 0,
    }
  }

  function defaultLevel() {
    return defaultVocabLevel(tasks, vocabWeek, vLevels)
  }

  function warnText() {
    return [hwMismatchWarning(tasks, recentWeeks, ws), vocabLevelWarning(tasks, vocabWeek)]
      .filter(Boolean).join(' ')
  }

  function currentVocabLevel() {
    const practicing = vocabWeek.practicing_level
    if (practicing != null && practicing !== '') return Number(practicing)
    const stats = vocabWeek.levels?.length ? vocabWeek.levels : vLevels
    const open = stats.find((x) => {
      const w = Number(x.words) || 0
      const doneCnt = (Number(x.base) || 0) + (Number(x.gained) || 0)
      return w > 0 && doneCnt < w
    })
    if (open) return Number(open.level)
    const withWords = [...stats].reverse().find((x) => Number(x.words) > 0)
    return withWords ? Number(withWords.level) : defaultLevel()
  }

  function vocabCountFor() {
    if (Number(tasks.vocab_new) > 0) return Number(tasks.vocab_new)
    if (tasks.vocab_goal == null) return 40
    const base = tasks.vocab_lv == null
      ? (Number(vocabWeek.base_all) || 0)
      : levelStat(Number(tasks.vocab_lv)).base
    const n = Number(tasks.vocab_goal) - base
    return n > 0 ? n : 40
  }

  function vocabHint(count) {
    const shown = Math.max(0, Math.round(Number(count) || 0))
    const baseAll = Number(vocabWeek.base_all) || 0
    const gainedAll = Number(vocabWeek.gained_all) || 0
    const totalLearned = baseAll + gainedAll
    const curLv = currentVocabLevel()
    const s = levelStat(curLv)
    const lvDone = s.base + s.gained
    const lvPart = s.words > 0
      ? `当前已到 L${curLv}（${lvDone}/${s.words} 词）`
      : `当前已到 L${curLv}`
    const bits = [
      `已学 ${totalLearned} 词（本周已新掌握 ${gainedAll} 词），${lvPart}。`,
      `本周进度按不限级别新掌握计：${Math.min(gainedAll, shown)}/${shown}。`,
    ]
    if (tasks.vocab_lv != null) {
      bits.push(`（原先按 L${tasks.vocab_lv} 单独计数；修改词数后将自动改为不限级别。）`)
    }
    return bits.join('')
  }

  function readingTitle(bookId, value) {
    const b = books.find((x) => String(x.id) === String(bookId))
    const name = String(b?.title || bookId).slice(0, 18)
    if (!Array.isArray(value)) return `泛读《${name}》· 旧目标 ${Number(value) || 0}%`
    const optMap = new Map((b?.chapter_opts || []).map((c) => [c.idx, c]))
    const nos = value.map((i) => optMap.get(i)?.no).filter((n) => n != null)
    const rng = !nos.length ? `${value.length} 章`
      : nos.length > 2 ? `第${Math.min(...nos)}–${Math.max(...nos)}章`
      : nos.map((n) => `第${n}章`).join('、')
    return `泛读《${name}》${rng}`
  }

  function rows() {
    const out = []
    for (const n of [...(tasks.lectures || [])].sort((a, b) => a - b)) {
      out.push({ key: `lecture:${n}`, type: 'lecture', lecture: n, title: `语法课 · ${lecTitle(n)}` })
    }
    for (const n of [...(tasks.hw_papers || [])].sort((a, b) => a - b)) {
      out.push({ key: `hw:${n}`, type: 'hw_paper', lecture: n, title: `作业卷 · ${lecTitle(n)}` })
    }
    for (const n of [...(tasks.focus_kps || [])].sort((a, b) => a - b)) {
      out.push({ key: `focus:${n}`, type: 'focus_kp', lecture: n, title: `微练习 · ${lecTitle(n)}` })
    }
    if (tasks.micro != null) {
      out.push({ key: 'micro', type: 'micro', title: '✏️ 微练习（本周每日 3 题）' })
    }
    if (tasks.vocab_goal != null) {
      out.push({ key: 'vocab', type: 'vocab', title: `🔤 ${vocabRowTitle(tasks, vocabWeek)}` })
    }
    ;(tasks.video_units || []).forEach((u, idx) => {
      const line = videoUnitLine(u, videoTitles)
      out.push({
        key: `video-unit:${idx}`, type: 'video', unitIdx: idx, mode: u.mode,
        title: line.head, sub: line.sub,
      })
    })
    ;(tasks.nce2_units || []).forEach((u, idx) => {
      const line = nce2UnitLine(u, nce2Titles)
      out.push({
        key: `nce2-unit:${idx}`, type: 'nce2', unitIdx: idx, mode: u.mode,
        taskMode: u.task_mode, title: line.head, sub: line.sub,
        count: (u.lessons || []).length,
      })
    })
    for (const [id, val] of Object.entries(tasks.reading || {})) {
      out.push({
        key: `reading:${id}`, type: 'reading', book_id: id, chapters: val,
        title: `📖 ${readingTitle(id, val)}`,
      })
    }
    for (const label of tasks.fce || []) {
      out.push({ key: `fce:${label}`, type: 'fce', label, title: `FCE · ${label}` })
    }
    for (const id of tasks.vocab_papers || []) {
      const p = papers.find((x) => x.paper_id === id)
      const lab = vocabPaperShort(id, p && p.level)
      out.push({
        key: `paper:${id}`, type: 'paper', paper_id: id,
        title: `单词试卷 · ${lab.short}`, full: lab.full,
      })
    }
    for (const id of tasks.nonfiction_ids || []) {
      const title = nfTitles.get(String(id)) || String(id)
      out.push({
        key: `nf:${id}`, type: 'nonfiction', article_id: String(id),
        title: `Non-Fiction · ${title}`,
      })
    }
    for (const id of tasks.micro_listen_ids || []) {
      const title = mlTitles.get(String(id)) || String(id)
      out.push({
        key: `ml:${id}`, type: 'micro_listen', clip_id: String(id),
        title: `听力微精听 · ${title}`,
      })
    }
    for (const id of tasks.uoe_drill_ids || []) {
      const title = uoeTitles.get(String(id)) || String(id)
      out.push({
        key: `uoe:${id}`, type: 'uoe_drill', set_id: String(id),
        title: `语用微操 · ${title}`,
      })
    }
    for (const id of tasks.think_ids || []) {
      const title = thinkTitles.get(String(id)) || String(id)
      out.push({
        key: `think:${id}`, type: 'fce_think', item_id: String(id),
        title: `FCE 口写 · ${title}`,
      })
    }
    return out
  }

  function goalish(type, id) {
    if (type === 'lecture' || type === 'focus_kp') {
      return includesNum(goals.lectures, id) && !includesNum(done.lectures, id)
    }
    if (type === 'hw_paper') return !includesNum(done.hw_papers, id)
    if (type === 'fce') {
      return (goals.fce_parts || []).includes(id) && !(done.fce_parts || []).includes(id)
    }
    if (type === 'paper') return (goals.vocab_papers || []).includes(id)
    if (type === 'reading') {
      return includesNum(goals.reading, id) && !includesNum(done.books, id)
    }
    return true
  }

  function takenOf(type, value) {
    if (type === 'lecture') return includesNum(tasks.lectures, value)
    if (type === 'hw_paper') return includesNum(tasks.hw_papers, value)
    if (type === 'focus_kp') return includesNum(tasks.focus_kps, value)
    if (type === 'fce') return (tasks.fce || []).includes(value)
    if (type === 'paper') return (tasks.vocab_papers || []).includes(value)
    if (type === 'video') return videoUnitVids(tasks).includes(String(value))
    if (type === 'nce2') return nce2UnitLessons(tasks).includes(Number(value))
    if (type === 'micro') return tasks.micro != null
    if (type === 'nonfiction') return (tasks.nonfiction_ids || []).map(String).includes(String(value))
    if (type === 'micro_listen') return (tasks.micro_listen_ids || []).map(String).includes(String(value))
    if (type === 'uoe_drill') return (tasks.uoe_drill_ids || []).map(String).includes(String(value))
    if (type === 'fce_think') return (tasks.think_ids || []).map(String).includes(String(value))
    if (type === 'reading') return Object.prototype.hasOwnProperty.call(tasks.reading || {}, String(value))
    return false
  }

  function pickItems(type) {
    if (type === 'lecture' || type === 'focus_kp') {
      return lectures.map((l) => ({
        value: String(l.number),
        label: lecTitle(l.number),
        taken: takenOf(type, l.number),
        goalish: goalish(type, l.number),
        mark: includesNum(done.lectures, l.number) ? '已学过' : '',
      }))
    }
    if (type === 'hw_paper') {
      const pool = hwPapers.length ? hwPapers : lectures
      return pool.map((l) => ({
        value: String(l.number),
        label: lecTitle(l.number),
        taken: takenOf(type, l.number),
        goalish: goalish(type, l.number),
        mark: includesNum(done.hw_papers, l.number) ? '卷已考过' : '',
      }))
    }
    if (type === 'fce') {
      return fceParts.map((p) => ({
        value: p.label,
        label: p.label,
        taken: takenOf(type, p.label),
        goalish: goalish(type, p.label),
        mark: (done.fce_parts || []).includes(p.label) ? '已做过' : '',
      }))
    }
    if (type === 'paper') {
      return papers.map((p) => {
        const lab = vocabPaperShort(p.paper_id, p.level)
        return {
          value: p.paper_id,
          label: lab.short,
          title: lab.full,
          taken: takenOf(type, p.paper_id),
          goalish: goalish(type, p.paper_id),
          mark: '',
        }
      })
    }
    if (type === 'nonfiction') {
      const doneNf = new Set((done.nonfiction || []).map(String))
      return nonfictionList.map((a) => ({
        value: String(a.id),
        label: `第${a.week}组 · ${a.title}（${a.word_count}词）`,
        title: `${a.topic} · ${a.title}`,
        taken: takenOf('nonfiction', a.id),
        learned: doneNf.has(String(a.id)),
        goalish: !doneNf.has(String(a.id)),
        mark: doneNf.has(String(a.id)) ? '已学' : a.topic,
      }))
    }
    if (type === 'micro_listen') {
      const doneMl = new Set((done.micro_listen || []).map(String))
      return microListenList.map((c) => ({
        value: String(c.id),
        label: `${c.title}（${c.duration_sec}s）`,
        title: c.title,
        taken: takenOf('micro_listen', c.id),
        learned: doneMl.has(String(c.id)),
        goalish: !doneMl.has(String(c.id)),
        mark: doneMl.has(String(c.id)) ? '已学' : `T${c.test_id} P${c.part}`,
      }))
    }
    if (type === 'uoe_drill') {
      const doneUoe = new Set((done.uoe_drills || []).map(String))
      return uoeDrillList.map((u) => ({
        value: String(u.id),
        label: u.title,
        title: `${u.title} ${u.subtitle || ''}`,
        taken: takenOf('uoe_drill', u.id),
        learned: doneUoe.has(String(u.id)),
        goalish: !doneUoe.has(String(u.id)),
        mark: doneUoe.has(String(u.id)) ? '已学' : (u.category === 'wordform' ? '词形' : '搭配'),
      }))
    }
    if (type === 'fce_think') {
      const doneTk = new Set((done.fce_think || []).map(String))
      return fceThinkList.map((x) => ({
        value: String(x.id),
        label: `Lv.${x.level} · ${x.title}`,
        title: `${x.topic ? `${x.topic} · ` : ''}${x.title}`,
        taken: takenOf('fce_think', x.id),
        learned: doneTk.has(String(x.id)),
        goalish: !doneTk.has(String(x.id)),
        mark: doneTk.has(String(x.id)) ? '已学' : (x.topic || `Lv.${x.level}`),
      }))
    }
    return []
  }

  // ---- ⭐ 提升档编辑：口诀卡/句型复述列表增删 ----
  function ensureBoost() {
    if (!Array.isArray(tasks.boost_items)) tasks.boost_items = []
  }

  function boostReadyToAdd() {
    return boostReady({
      type: boostType, topic: boostTopic, node: boostNode, pattern: boostPattern,
    })
  }

  async function ensureBoostNodes(topicId) {
    if (!topicId || boostNodeMap.has(topicId)) return
    try {
      const t = await api.topicsAdminGet(topicId)
      const memNodes = []
      const walk = (ns) => (ns || []).forEach((n) => {
        if (n.memory && (n.memory.front || n.memory.back)) memNodes.push(n)
        walk(n.children)
      })
      walk(t.nodes || [])
      boostNodeMap.set(topicId, memNodes)
    } catch { boostNodeMap.set(topicId, []) }
  }

  async function loadBoostData() {
    const seq = ++boostLoadSeq
    const jobs = []
    if (boostTopics == null) {
      jobs.push(api.topicsAdminList().then((rowsList) => { boostTopics = rowsList || [] }).catch(() => { boostTopics = [] }))
    }
    if (boostPatterns == null) {
      jobs.push(api.patternsList().then((rowsList) => { boostPatterns = Array.isArray(rowsList) ? rowsList : [] }).catch(() => { boostPatterns = [] }))
    }
    await Promise.all(jobs)
    await Promise.all([...new Set([
      boostTopic,
      ...((tasks.boost_items || []).filter((it) => it && it.type === 'memory').map((it) => it.topic_id)),
    ])].map((id) => ensureBoostNodes(id)))
    if (seq !== boostLoadSeq || !dlg.isConnected || !boostOpen) return
    paint()
  }

  function vocabFormHtml(prefix, inList) {
    const count = inList ? vocabCountFor() : 40
    return renderVocabFormHtml({ prefix, inList, count, hint: vocabHint(count) })
  }

  function editHtml(r) {
    if (r.type === 'vocab') return vocabFormHtml('pe-v', true)
    if (r.type === 'lecture' || r.type === 'hw_paper' || r.type === 'focus_kp') {
      return `<label class="pe-speak">改成 <select id="pe-swap-lec">${renderLecOptions({ r, lectures, hwPapers, lecTitle, takenOf })}</select></label>`
    }
    if (r.type === 'reading') return renderReadingEditHtml({ r, books })
    if (r.type === 'video') {
      return '<p class="pe-wiz-hint">现在是 2 个一组：要换内容就点「去掉」删整组，再重新加一组。</p>'
    }
    if (r.type === 'nce2') {
      return '<p class="pe-wiz-hint">NCE2 听力一组 1–5 课：要换课或换完成方式就点「去掉」删整组，再重新加一组。</p>'
    }
    if (r.type === 'micro') {
      return '<p class="pe-wiz-hint">本周已启用微练习：周一到周日各打一次卡（每天 3 题）。过了当天不能补，漏打留在进度里。不要了点「去掉」。</p>'
    }
    if (r.type === 'fce') {
      return `<label class="pe-speak">改成 <select id="pe-swap-fce">${renderFceOptions({ cur: r.label, fceParts, takenOf })}</select></label>`
    }
    if (r.type === 'paper') {
      return `<label class="pe-speak">改成 <select id="pe-swap-paper">${renderPaperOptions({ cur: r.paper_id, papers, takenOf })}</select></label>`
    }
    return ''
  }

  function addPickHtml() {
    if (addType === 'vocab') {
      if (tasks.vocab_goal != null) {
        return '<p class="pe-wiz-hint">这周已经有词汇这一行。点它就能改「本周新掌握」的个数。</p>'
      }
      return vocabFormHtml('pe-add', false)
    }
    if (addType === 'reading') return renderReadingAddHtml({ books, readBook, readChapters, takenOf })
    if (addType === 'video') return renderVideoAddHtml({ videos, done, showAll, videoPick, takenOf })
    if (addType === 'nce2') return renderNce2AddHtml({ nce2Lessons, done, showAll, nce2Pick, nce2Task, takenOf })
    if (addType === 'micro') return renderMicroAddHtml({ tasks })
    return renderGenericPickHtml({ items: pickItems(addType), showAll })
  }

  function paint() {
    const prev = dlg.querySelector('.plan-editor-body')
    const sc = prev?.scrollTop || 0
    const prevPicks = dlg.querySelector('.pe-wiz-picks')
    const picksSc = prevPicks?.scrollTop || 0
    const list = rows()
    const warn = warnText()
    const danger = !!vocabLevelWarning(tasks, vocabWeek)
    dlg.innerHTML = renderEditorShellHtml({
      weekLabel, ws, student,
      skillMixHtmlStr: renderSkillMixHtml(list, tasks, vocabCountFor()),
      hasRows: list.length > 0,
      rowsHtmlStr: list.map((r) => renderRowHtml(r, {
        openKey, topicOn, editHtmlStr: openKey === r.key ? editHtml(r) : '',
      })).join(''),
      addOpen,
      addPanelHtmlStr: addOpen ? renderAddPanelHtml({ addType, pickHtml: addType ? addPickHtml() : '' }) : '',
      warn, danger, boostOpen,
      boostBodyHtmlStr: renderBoostBodyHtml({
        items: tasks.boost_items || [],
        boostType, boostTopic, boostNode, boostPattern,
        boostTopics, boostPatterns, boostNodeMap,
        readyToAdd: boostReadyToAdd(),
      }),
    })
    const next = dlg.querySelector('.plan-editor-body')
    if (next) next.scrollTop = sc
    const nextPicks = dlg.querySelector('.pe-wiz-picks')
    if (nextPicks) nextPicks.scrollTop = picksSc
    bind()
    schedulePreview()
  }

  function placeVocab(count) {
    tasks = applyVocabTarget(tasks, {
      level: null, count, base: Number(vocabWeek.base_all) || 0, words: 0,
    })
    openKey = tasks.vocab_goal != null ? 'vocab' : null
    addOpen = false
    paint()
  }

  function bind() {
    dlg.querySelector('.plan-editor-mask').addEventListener('click', close)
    dlg.querySelector('#pe-cancel').addEventListener('click', close)
    dlg.querySelector('#pe-save').addEventListener('click', save)
    const autoBtn = dlg.querySelector('#pe-auto-fill')
    if (autoBtn) autoBtn.addEventListener('click', () => {
      tasks = buildStandardFceWeekTasks({ tasks, ed, recentWeeks, ws })
      addOpen = false
      openKey = null
      paint()
    })
    const addBtn = dlg.querySelector('#pe-add-open')
    if (addBtn) addBtn.addEventListener('click', () => {
      addOpen = true
      openKey = null
      paint()
    })
    const addClose = dlg.querySelector('#pe-add-close')
    if (addClose) addClose.addEventListener('click', () => { addOpen = false; paint() })

    dlg.querySelectorAll('[data-row]').forEach((el) => {
      el.addEventListener('click', (e) => {
        if (e.target.closest('[data-del]') || e.target.closest('[data-stop]')) return
        const key = el.dataset.row
        openKey = openKey === key ? null : key
        addOpen = false
        paint()
      })
    })
    dlg.querySelectorAll('[data-del]').forEach((btn) => {
      btn.addEventListener('click', (e) => {
        e.stopPropagation()
        removeKey(btn.dataset.del)
      })
    })
    dlg.querySelectorAll('[data-type]').forEach((btn) => {
      btn.addEventListener('click', () => {
        addType = btn.dataset.type
        showAll = false
        videoPick = []
        nce2Pick = []
        nce2Task = 'shadow'
        readBook = ''
        readChapters = []
        paint()
      })
    })
    const show = dlg.querySelector('#pe-show-all')
    if (show) show.addEventListener('change', () => { showAll = show.checked; paint() })
    dlg.querySelectorAll('[data-pick]').forEach((inp) => {
      inp.addEventListener('change', () => {
        if (!inp.disabled && inp.checked) applyPick(inp.dataset.pick)
      })
    })
    bindVocab('pe-v', true)
    bindVocab('pe-add', false)
    const vocabAdd = dlg.querySelector('#pe-vocab-add')
    if (vocabAdd) vocabAdd.addEventListener('click', () => {
      const form = readVocab('pe-add')
      if (form) placeVocab(form.count)
    })
    const swapLec = dlg.querySelector('#pe-swap-lec')
    if (swapLec) swapLec.addEventListener('change', () => swapScalar('lec', Number(swapLec.value)))
    const swapFce = dlg.querySelector('#pe-swap-fce')
    if (swapFce) swapFce.addEventListener('change', () => swapScalar('fce', swapFce.value))
    const swapPaper = dlg.querySelector('#pe-swap-paper')
    if (swapPaper) swapPaper.addEventListener('change', () => swapScalar('paper', swapPaper.value))
    dlg.querySelectorAll('[data-edit-ch]').forEach((chip) => {
      chip.addEventListener('click', (e) => { e.stopPropagation(); toggleChapter(Number(chip.dataset.editCh)) })
    })
    const bookSel = dlg.querySelector('#pe-add-book')
    if (bookSel) bookSel.addEventListener('change', () => {
      readBook = bookSel.value
      const b = books.find((x) => String(x.id) === String(readBook))
      readChapters = (b?.chapter_opts || []).map((c) => c.idx)
      paint()
    })
    dlg.querySelectorAll('[data-add-ch]').forEach((chip) => {
      chip.addEventListener('click', () => {
        const idx = Number(chip.dataset.addCh)
        const i = readChapters.indexOf(idx)
        if (i >= 0) readChapters.splice(i, 1)
        else readChapters.push(idx)
        readChapters.sort((a, b) => a - b)
        paint()
      })
    })
    const readAdd = dlg.querySelector('#pe-read-add')
    if (readAdd) readAdd.addEventListener('click', () => {
      if (!readBook || !readChapters.length) return
      tasks = appendPlanItem(tasks, { type: 'reading', book_id: readBook, chapters: [...readChapters] })
      openKey = `reading:${readBook}`
      addOpen = false
      paint()
    })
    const vidAdd = dlg.querySelector('#pe-vid-add')
    dlg.querySelectorAll('[data-vid-pick]').forEach((inp) => {
      inp.addEventListener('change', () => {
        const vid = inp.dataset.vidPick
        const i = videoPick.indexOf(vid)
        if (inp.checked && i < 0) videoPick.push(vid)
        else if (!inp.checked && i >= 0) videoPick.splice(i, 1)
        inp.closest('.pe-chk-item')?.classList.toggle('on', inp.checked)
        if (vidAdd) {
          vidAdd.disabled = videoPick.length < 1
          vidAdd.textContent = `放入清单（已勾 ${videoPick.length} 个）`
        }
      })
    })
    if (vidAdd) vidAdd.addEventListener('click', () => {
      if (videoPick.length < 1) return
      tasks = appendVideoUnit(tasks, videoPick)
      openKey = `video-unit:${(tasks.video_units || []).length - 1}`
      videoPick = []
      addOpen = false
      paint()
    })
    const nce2Add = dlg.querySelector('#pe-nce2-add')
    dlg.querySelectorAll('[data-nce2-pick]').forEach((inp) => {
      inp.addEventListener('change', () => {
        const no = Number(inp.dataset.nce2Pick)
        const i = nce2Pick.indexOf(no)
        if (inp.checked && i < 0) nce2Pick.push(no)
        else if (!inp.checked && i >= 0) nce2Pick.splice(i, 1)
        inp.closest('.pe-chk-item')?.classList.toggle('on', inp.checked)
        if (nce2Add) {
          nce2Add.disabled = nce2Pick.length < 1
          nce2Add.textContent = `放入清单（已勾 ${nce2Pick.length} 课）`
        }
      })
    })
    if (nce2Add) nce2Add.addEventListener('click', () => {
      if (nce2Pick.length < 1) return
      tasks = appendNce2Unit(tasks, nce2Pick, undefined, nce2Task)
      openKey = `nce2-unit:${(tasks.nce2_units || []).length - 1}`
      nce2Pick = []
      addOpen = false
      paint()
    })
    const microBtn = dlg.querySelector('#pe-micro-toggle')
    if (microBtn && !microBtn.disabled) {
      microBtn.addEventListener('click', () => {
        tasks = toggleMicroGroup(tasks)
        openKey = 'micro'
        addOpen = false
        paint()
      })
    }
    dlg.querySelectorAll('input[name="pe-nce2-task"]').forEach((r) => {
      r.addEventListener('change', () => { nce2Task = r.value })
    })
    // ---- ⭐ 提升档编辑区 ----
    const boostBox = dlg.querySelector('#pe-boost')
    if (boostBox) {
      boostBox.addEventListener('toggle', () => {
        const action = boostDetailsToggle(boostOpen, boostBox.open)
        if (action === 'ignore') return
        boostOpen = boostBox.open
        if (action === 'load') loadBoostData()
      })
    }
    dlg.querySelectorAll('[data-boost-del]').forEach((btn) => {
      btn.addEventListener('click', () => {
        ensureBoost()
        tasks.boost_items.splice(Number(btn.dataset.boostDel), 1)
        if (!tasks.boost_items.length) delete tasks.boost_items
        paint()
      })
    })
    dlg.querySelectorAll('input[name="pe-boost-type"]').forEach((r) => {
      r.addEventListener('change', () => {
        boostType = r.value
        boostNode = ''
        boostPattern = ''
        paint()
      })
    })
    const topicSel = dlg.querySelector('#pe-boost-topic')
    if (topicSel) topicSel.addEventListener('change', () => {
      boostTopic = topicSel.value
      boostNode = ''
      if (boostTopic) ensureBoostNodes(boostTopic).then(() => { if (dlg.isConnected) paint() })
      else paint()
    })
    const nodeSel = dlg.querySelector('#pe-boost-node')
    if (nodeSel) nodeSel.addEventListener('change', () => {
      boostNode = nodeSel.value
      paint()
    })
    const patSel = dlg.querySelector('#pe-boost-pattern')
    if (patSel) patSel.addEventListener('change', () => {
      boostPattern = patSel.value
      paint()
    })
    const boostAdd = dlg.querySelector('#pe-boost-add')
    if (boostAdd) boostAdd.addEventListener('click', () => {
      if (!boostReadyToAdd()) return
      ensureBoost()
      const item = boostType === 'memory'
        ? { type: 'memory', topic_id: boostTopic, node_key: boostNode }
        : { type: 'retell', pattern_id: Number(boostPattern) }
      const dup = (tasks.boost_items || []).some((it) => it.type === item.type
        && (item.type === 'memory'
          ? it.topic_id === item.topic_id && it.node_key === item.node_key
          : Number(it.pattern_id) === item.pattern_id))
      if (!dup) tasks.boost_items.push(item)
      boostNode = ''
      boostPattern = ''
      paint()
    })
  }

  function bindVocab(prefix, live) {
    const n = dlg.querySelector(`#${prefix}-n`)
    const hint = dlg.querySelector(`#${prefix}-hint`)
    if (!n) return
    const refreshHint = () => {
      if (hint) hint.textContent = vocabHint(Number(n.value))
    }
    n.addEventListener('input', () => {
      refreshHint()
      if (live) commitLiveVocab()
    })
  }

  function readVocab(prefix) {
    const n = dlg.querySelector(`#${prefix}-n`)
    if (!n) return null
    return {
      count: Math.min(5000, Math.max(1, Math.round(Number(n.value) || 1))),
    }
  }

  function commitLiveVocab() {
    const form = readVocab('pe-v')
    if (!form) return
    tasks = applyVocabTarget(tasks, {
      level: null, count: form.count, base: Number(vocabWeek.base_all) || 0, words: 0,
    })
    const title = dlg.querySelector('[data-row="vocab"] .pe-row-title')
    if (title) title.textContent = `🔤 ${vocabRowTitle(tasks, vocabWeek)}`
    const warn = warnText()
    const box = dlg.querySelector('#pe-warn')
    if (box) {
      box.textContent = warn
      box.hidden = !warn
      box.classList.toggle('pe-warn-danger', !!vocabLevelWarning(tasks, vocabWeek))
    }
    schedulePreview()
  }

  function applyPick(value) {
    if (addType === 'lecture' || addType === 'hw_paper' || addType === 'focus_kp') {
      tasks = appendPlanItem(tasks, { type: addType, lecture: Number(value) })
    } else if (addType === 'fce') {
      tasks = appendPlanItem(tasks, { type: 'fce', label: value })
    } else if (addType === 'paper') {
      tasks = appendPlanItem(tasks, { type: 'paper', paper_id: value })
    } else if (addType === 'nonfiction') {
      tasks = appendPlanItem(tasks, { type: 'nonfiction', article_id: value })
    } else if (addType === 'micro_listen') {
      tasks = appendPlanItem(tasks, { type: 'micro_listen', clip_id: value })
    } else if (addType === 'uoe_drill') {
      tasks = appendPlanItem(tasks, { type: 'uoe_drill', set_id: value })
    } else if (addType === 'fce_think') {
      tasks = appendPlanItem(tasks, { type: 'fce_think', item_id: value })
    }
    paint()
  }

  function removeKey(key) {
    if (key === 'micro') {
      tasks = toggleMicroGroup(tasks)
      if (openKey === key) openKey = null
      paint()
      return
    }
    const um = /^(video-unit|nce2-unit):(\d+)$/.exec(key)
    if (um) {
      tasks = um[1] === 'video-unit'
        ? removeVideoUnit(tasks, Number(um[2]))
        : removeNce2Unit(tasks, Number(um[2]))
      if (openKey === key) openKey = null
      paint()
      return
    }
    const row = rows().find((r) => r.key === key)
    if (!row) return
    const item = { type: row.type }
    if (row.lecture != null) item.lecture = row.lecture
    if (row.label) item.label = row.label
    if (row.paper_id) item.paper_id = row.paper_id
    if (row.article_id) item.article_id = row.article_id
    if (row.clip_id) item.clip_id = row.clip_id
    if (row.set_id) item.set_id = row.set_id
    if (row.item_id) item.item_id = row.item_id
    if (row.book_id != null) item.book_id = row.book_id
    tasks = removePlanItem(tasks, item)
    if (openKey === key) openKey = null
    paint()
  }

  function swapScalar(kind, value) {
    const row = rows().find((r) => r.key === openKey)
    if (!row) return
    if (kind === 'lec') {
      tasks = removePlanItem(tasks, { type: row.type, lecture: row.lecture })
      tasks = appendPlanItem(tasks, { type: row.type, lecture: value })
      const prefix = row.type === 'hw_paper' ? 'hw' : row.type === 'focus_kp' ? 'focus' : 'lecture'
      openKey = `${prefix}:${value}`
    } else if (kind === 'fce') {
      tasks = removePlanItem(tasks, { type: 'fce', label: row.label })
      tasks = appendPlanItem(tasks, { type: 'fce', label: value })
      openKey = `fce:${value}`
    } else if (kind === 'paper') {
      tasks = removePlanItem(tasks, { type: 'paper', paper_id: row.paper_id })
      tasks = appendPlanItem(tasks, { type: 'paper', paper_id: value })
      openKey = `paper:${value}`
    }
    paint()
  }

  function toggleChapter(idx) {
    const row = rows().find((r) => r.key === openKey)
    if (!row || row.type !== 'reading') return
    const b = books.find((x) => String(x.id) === String(row.book_id))
    const cur = tasks.reading?.[row.book_id]
    const arr = Array.isArray(cur) ? [...cur] : (b?.chapter_opts || []).map((c) => c.idx)
    const i = arr.indexOf(idx)
    if (i >= 0) arr.splice(i, 1)
    else arr.push(idx)
    arr.sort((a, c) => a - c)
    if (!arr.length) {
      tasks = removePlanItem(tasks, { type: 'reading', book_id: row.book_id })
      openKey = null
    } else {
      tasks = appendPlanItem(tasks, { type: 'reading', book_id: row.book_id, chapters: arr })
    }
    paint()
  }

  function schedulePreview() {
    clearTimeout(previewTimer)
    previewTimer = setTimeout(loadPreview, 220)
  }

  async function loadPreview() {
    const seq = ++previewSeq
    const host = dlg.querySelector('#pe-preview-body')
    if (!host) return
    try {
      const data = await api.planWeekPreview({ week_start: ws, user: student, tasks: tasksForSave(tasks) })
      if (seq !== previewSeq || !dlg.isConnected) return
      host.innerHTML = renderPreviewDaysHtml(data.days || [])
    } catch (e) {
      if (seq !== previewSeq || !dlg.isConnected) return
      host.innerHTML = `<p class="muted">课表预览没加载出来：${escapeHtml(e.message || '')}</p>`
    }
  }

  async function save() {
    const danger = vocabLevelWarning(tasks, vocabWeek)
    if (danger && !confirm(`${danger}\n\n仍要这样保存吗？`)) return
    try {
      await api.planWeekPut(ws, { tasks: tasksForSave(tasks), notes: week?.notes || '', user: student })
      close()
      if (onSaved) await onSaved()
    } catch (e) {
      alert('保存失败：' + (e.message || ''))
    }
  }

  paint()
}
