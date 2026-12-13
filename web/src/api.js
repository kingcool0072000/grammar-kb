// grammar-kb 后端 API 封装。
// 开发期 /api 由 vite.config.js 代理到 http://127.0.0.1:8000
const BASE = '/api'

// ---- 登录态（学生/教师角色，token 存 localStorage）----
const LS_AUTH = 'gkb-auth-v1'

export function getAuth() {
  try {
    return JSON.parse(localStorage.getItem(LS_AUTH)) || null
  } catch {
    return null
  }
}

export function setAuth(auth) {
  if (auth) localStorage.setItem(LS_AUTH, JSON.stringify(auth))
  else localStorage.removeItem(LS_AUTH)
}

function authHeaders() {
  const a = getAuth()
  return a && a.token ? { Authorization: `Bearer ${a.token}` } : {}
}

// 401 时清掉本地登录态并回到登录页（token 过期/被重置）
function handle401() {
  setAuth(null)
  if (!location.hash.startsWith('#/login')) location.hash = '/login'
}

// 后端统一返回 { code, message, data }，这里解包出 data
async function req(path, { searchParams } = {}) {
  const url = new URL(BASE + path, location.origin)
  if (searchParams) {
    for (const [k, v] of Object.entries(searchParams)) {
      if (v !== undefined && v !== null && v !== '') url.searchParams.set(k, v)
    }
  }
  const res = await fetch(url, { headers: authHeaders() })
  if (res.status === 401) {
    handle401()
    throw new Error('登录已过期，请重新登录')
  }
  if (!res.ok) throw new Error(`HTTP ${res.status} ${res.statusText} @ ${path}`)
  const json = await res.json()
  if (json && typeof json === 'object' && 'code' in json) {
    if (json.code !== 0) throw new Error(json.message || `API code ${json.code}`)
    return json.data
  }
  return json
}

async function reqJson(path, method, body) {
  const res = await fetch(new URL(BASE + path, location.origin), {
    method,
    headers: { 'Content-Type': 'application/json', ...authHeaders() },
    body: body === undefined ? undefined : JSON.stringify(body),
  })
  if (res.status === 401) {
    handle401()
    throw new Error('登录已过期，请重新登录')
  }
  // 错误体可能是网关/代理返回的非 JSON（如 502 的 HTML 页），直接 res.json() 会抛
  // 难懂的 SyntaxError——对齐 reqBlob：先判 ok，再尝试按 JSON 取 detail/message
  if (!res.ok) {
    let msg = `HTTP ${res.status} ${res.statusText} @ ${path}`
    try {
      const j = await res.json()
      msg = j.detail || j.message || msg
    } catch { /* 非 JSON 错误体，保留上面的 HTTP 消息 */ }
    throw new Error(msg)
  }
  const j = await res.json()
  if (j.code !== 0) throw new Error(j.detail || j.message || `HTTP ${res.status}`)
  return j.data
}

// 二进制（音频等）：同样带登录态，返回 Blob
async function reqBlob(path) {
  const res = await fetch(new URL(BASE + path, location.origin), { headers: authHeaders() })
  if (res.status === 401) {
    handle401()
    throw new Error('登录已过期，请重新登录')
  }
  if (!res.ok) {
    let msg = `HTTP ${res.status}`
    try { msg = (await res.json()).message || msg } catch { /* 非 JSON 错误体 */ }
    throw new Error(msg)
  }
  return res.blob()
}

export const api = {
  login: (user, password) => reqJson('/auth/login', 'POST', { user, password }),
  // 生日祝福：后端按北京时间判断。非生日 data.birthday === false
  birthday: () => req('/me/birthday'),
  stats: () => req('/stats'),
  // 学情聚合（教师端）：user 缺省=教师看板默认学生，month 缺省=北京当前月
  analyticsSummary: (user, month) =>
    req('/analytics/summary', { searchParams: { user, month } }),
  analyticsReports: (user) =>
    req('/analytics/reports', { searchParams: user ? { user } : {} }),
  lectures: () => req('/lectures'),
  lecture: (number, format = 'markdown') =>
    req(`/lectures/${number}`, { searchParams: { format } }),
  vocabulary: ({ limit = 2000, min_freq = 2 } = {}) =>
    req('/vocabulary', { searchParams: { limit, min_freq } }),
  // 全量词典（ECDICT）：任意单词可查，不限于讲义语料
  dict: (word) => req(`/dict/${encodeURIComponent(word)}`),
  taxonomy: () => req('/taxonomy'),
  // 作业卷题干（后端 grammar.db homework_question 表）
  homeworkBatch: (lectures) =>
    req('/homework', { searchParams: { lectures: lectures.join(',') } }),
  // 全量知识点（教师备课中心；替代旧的探测式 /search 聚合）
  points: () => req('/points'),
  // 错题题库（教师专属：含作业卷答案+解析）
  homeworkWrongBank: () => req('/homework-admin/wrong-bank'),
  // 哈一作业成绩（后端 exam.db 持久化；学生只可提交，管理需教师）
  examsList: (user) => req('/exams', { searchParams: user ? { user } : {} }),
  examsAdd: (rec) => reqJson('/exams', 'POST', rec),
  examsUpdate: (id, rec) => reqJson(`/exams/${id}`, 'PUT', rec),
  examsDelete: (id) => reqJson(`/exams/${id}`, 'DELETE'),
  // FCE 真题（后端 data/fce.db 只读；练习提交与批改可写）
  fcePapers: () => req('/fce-papers'),
  fcePaper: (testId) => req(`/fce-papers/${testId}`),
  fceSubmissions: ({ user, status, limit = 100 } = {}) =>
    req('/fce-submissions', { searchParams: { user, status, limit } }),
  fceSubmit: (rec) => reqJson('/fce-submissions', 'POST', rec),
  fceGrade: (id, rec) => reqJson(`/fce-submissions/${id}`, 'PUT', rec),
  fceSubmission: (id) => req(`/fce-submissions/${id}`),
  fceDeleteSubmission: (id) => reqJson(`/fce-submissions/${id}`, 'DELETE'),
  // 听力预习词表（按 Part 分组的当前学生未掌握词）
  fceListeningVocab: (testId) => req(`/fce-papers/${testId}/listening-vocab`),
  // 历史精读录音：学习日志旁的「已批录音」只读回看，不再提交或批改。
  readingRecordings: ({ user, status, limit = 100 } = {}) =>
    req('/reading/recordings', { searchParams: { user, status, limit } }),
  // 背单词成绩上报（学生自动上报；教师批改中心查看）
  reciteSubmit: (rec) => reqJson('/recite/sessions', 'POST', rec),
  reciteSessions: ({ user, limit = 100 } = {}) =>
    req('/recite/sessions', { searchParams: { user, limit } }),
  // 云端逐词进度（出题与看板数据源）+ 本地历史一次性合并上云 + 教师清空
  reciteProgress: ({ user, includeWords = false } = {}) =>
    req('/recite/progress', { searchParams: { user, include_words: includeWords } }),
  reciteProgressSync: (progress) => reqJson('/recite/progress/sync', 'POST', { progress }),
  reciteProgressClear: (user) =>
    req(`/recite/progress`, { method: 'DELETE', searchParams: { user } }),
  // 泛读馆：书架 / 阅读器 / 预习 / 设置 / 查词（library.db）
  libraryBooks: () => req('/library/books'),
  libraryUpload: (file) => {
    const fd = new FormData()
    fd.append('file', file, file.name)
    return reqUpload('/library/books', fd)
  },
  libraryFileBlob: (id) => reqBlob(`/library/books/${id}/file`),
  libraryCoverBlob: (id) => reqBlob(`/library/books/${id}/cover`),
  libraryChapters: (bookId) => req(`/library/books/${bookId}/chapters`),
  libraryDeleteBook: (id) => reqJson(`/library/books/${id}`, 'DELETE'),
  libraryBookUnlock: () => req('/library/book-unlock'),
  libraryBookUnlockPut: (unlock) =>
    reqJson('/library/book-unlock', 'PUT', { unlock }),
  libraryOpenBook: (bookId) => reqJson(`/library/books/${bookId}/open`, 'POST'),
  libraryGetProgress: (bookId) => req(`/library/books/${bookId}/progress`),
  libraryPutProgress: (bookId, rec) =>
    reqJson(`/library/books/${bookId}/progress`, 'PUT', rec),
  libraryPrep: (bookId, chapterIndex) =>
    req(`/library/prep/${bookId}/${chapterIndex}`),
  librarySettings: () => req('/library/settings'),
  librarySaveSettings: (patch) => reqJson('/library/settings', 'PUT', patch),
  libraryDict: (word, context) =>
    req(`/library/dict/${encodeURIComponent(word)}`, { searchParams: { context } }),
  // 专注力（泛读馆阅读器行为采集；学生上报，教师批改中心查看）
  focusSubmit: (rec) => reqJson('/focus/sessions', 'POST', rec),
  focusSessions: ({ user, limit = 50, offset = 0 } = {}) =>
    req('/focus/sessions', { searchParams: { user, limit, offset } }),
  focusSession: (id) => req(`/focus/sessions/${id}`),
  // 学习日志逐会话泛读词数（教师端；与计划表日卡片同一公式）
  focusWords: (ids) => req('/focus/words', { searchParams: { ids: ids.join(',') } }),
  // 阅读更多（杂志阅读器）会话列表（教师端学习日志；数据在独立 readingmore.db）
  rmSessions: ({ user, limit = 100 } = {}) =>
    req('/readingmore/api/sessions', { searchParams: { user, limit } }),
  // 分层词库（vocab_word 表；学生端受教师 vocabUnlock 解锁约束）
  vocabLevels: ({ maxLevel = 7, countsOnly = false, level = null } = {}) =>
    req('/vocab-levels', {
      searchParams: {
        max_level: maxLevel,
        ...(countsOnly ? { counts_only: 1 } : {}),
        ...(level != null ? { level } : {}),
      },
    }),
  // 词光词条（插画/录音/例句）。404 由调用方吞掉并退回浏览器 TTS。
  atlasEntry: (word) => req(`/atlas/${encodeURIComponent(word)}`),
  atlasInfo: () => req('/atlas-info'),
  conqueredPage: ({ user, page = 1, limit = 40, q = '' } = {}) =>
    req('/recite/conquered', { searchParams: { user, page, limit, q } }),
  reciteGloss: (words) =>
    req('/recite/gloss', { searchParams: { words: (words || []).join(',') } }),
  // 复习闭环摘要：到期 / 逾期 / 近 7 日攻克 / 新词额度 / 教师告警
  reviewSummary: ({ user } = {}) =>
    req('/recite/review-summary', { searchParams: { user } }),
  // 专题学习（学生自学手册进度；谁登录记谁的行，跨设备同步）
  topicsProgress: () => req('/topics/progress'),
  // v2 结构化专题：学生列表/详情（题库引用已展开）+ 教师管理
  topicsV2: () => req('/topics-v2'),
  topicsV2Get: (id) => req(`/topics-v2/${encodeURIComponent(id)}`),
  topicsAdminList: () => req('/topics-admin/list'),
  topicsAdminImport: (meta, content) =>
    reqJson('/topics-admin/import', 'POST', { meta, content }),
  topicsAdminGet: (id) => req(`/topics-admin/${encodeURIComponent(id)}`),
  topicsAdminPublish: (id, on) =>
    reqJson(`/topics-admin/${encodeURIComponent(id)}/published`, 'PUT', { on }),
  topicsAdminAssign: (id, assignedTo) =>
    reqJson(`/topics-admin/${encodeURIComponent(id)}/assigned`, 'PUT', { assigned_to: assignedTo }),
  topicsAdminDelete: (id) =>
    reqJson(`/topics-admin/${encodeURIComponent(id)}`, 'DELETE'),
  // 计划表（教师周计划：任务/实时完成度/上周回顾）
  planWeeks: ({ user } = {}) => req('/plan/weeks', { searchParams: { user } }),
  planWeekPut: (weekStart, payload) =>
    reqJson(`/plan/weeks/${weekStart}`, 'PUT', payload),
  // 计划表（学生侧）：week-todo 本周完成度 / my-week 我的本周（与 week_view 同源）
  planWeekTodo: () => req('/plan/week-todo'),
  planMyWeek: () => req('/plan/my-week'),

  // 周排行榜 + 周排位赛
  leagueBoard: ({ weekStart, user } = {}) =>
    req('/league/board', {
      searchParams: {
        ...(weekStart ? { week_start: weekStart } : {}),
        ...(user ? { user } : {}),
      },
    }),
  leagueHistory: ({ user, weeks = 4 } = {}) =>
    req('/league/history', {
      searchParams: {
        ...(user ? { user } : {}),
        weeks,
      },
    }),
  leagueExamStart: (weekStart) =>
    reqJson('/league/exam/start', 'POST', weekStart ? { week_start: weekStart } : {}),
  leagueExamSubmit: ({ weekStart, answers, durationSec }) =>
    reqJson('/league/exam/submit', 'POST', {
      ...(weekStart ? { week_start: weekStart } : {}),
      answers,
      duration_sec: durationSec || 0,
    }),
  leagueExamPreview: ({ user, weekStart } = {}) =>
    req('/league/exam/preview', {
      searchParams: {
        ...(user ? { user } : {}),
        ...(weekStart ? { week_start: weekStart } : {}),
      },
    }),
  leagueSettings: () => req('/league/settings'),
  leagueSettingsPut: (payload) => reqJson('/league/settings', 'PUT', payload),
  leagueScheduleRegenerate: ({ user, weekStart } = {}) =>
    reqJson('/league/schedule/regenerate', 'POST', {
      ...(user ? { user } : {}),
      ...(weekStart ? { week_start: weekStart } : {}),
    }),
  leagueSchedulePut: ({ user, weekStart, bots }) =>
    reqJson('/league/schedule', 'PUT', {
      ...(user ? { user } : {}),
      ...(weekStart ? { week_start: weekStart } : {}),
      bots,
    }),
  leagueScheduleSprint: ({ user, weekStart, botIds } = {}) =>
    reqJson('/league/schedule/sprint', 'POST', {
      ...(user ? { user } : {}),
      ...(weekStart ? { week_start: weekStart } : {}),
      ...(botIds ? { bot_ids: botIds } : {}),
    }),

  // Non-Fiction FCE 精读短文
  nonfictionList: ({ user } = {}) =>
    req('/nonfiction/articles', { searchParams: user ? { user } : {} }),
  nonfictionGet: (id, { user } = {}) =>
    req(`/nonfiction/articles/${encodeURIComponent(id)}`, { searchParams: user ? { user } : {} }),
  nonfictionSubmit: (id, { answers, durationSec }) =>
    reqJson(`/nonfiction/articles/${encodeURIComponent(id)}/submit`, 'POST', {
      answers,
      duration_sec: durationSec || 0,
    }),
  nonfictionRecordLookup: (id, word) =>
    reqJson(`/nonfiction/articles/${encodeURIComponent(id)}/lookup`, 'POST', { word }),
  nonfictionAdminLookups: ({ user } = {}) =>
    req('/nonfiction-admin/lookups', { searchParams: user ? { user } : {} }),
  nonfictionAdminLookupsToReview: ({ user, words }) =>
    reqJson('/nonfiction-admin/lookups/to-review', 'POST', { user, words }),
  nonfictionAdminCreate: (payload) => reqJson('/nonfiction-admin/articles', 'POST', payload),
  nonfictionAdminUpdate: (id, payload) =>
    reqJson(`/nonfiction-admin/articles/${encodeURIComponent(id)}`, 'PUT', payload),
  nonfictionAdminDelete: (id) =>
    reqJson(`/nonfiction-admin/articles/${encodeURIComponent(id)}`, 'DELETE'),

  // FCE 听力微精听（40~90 秒短切片拆坑）
  fceMicroListenList: ({ user } = {}) =>
    req('/fce-micro-listen/clips', { searchParams: user ? { user } : {} }),
  fceMicroListenGet: (id, { user } = {}) =>
    req(`/fce-micro-listen/clips/${encodeURIComponent(id)}`, { searchParams: user ? { user } : {} }),
  fceMicroListenAudioUrl: (id) => {
    const a = getAuth()
    const q = a && a.token ? `?token=${encodeURIComponent(a.token)}` : ''
    return `${BASE}/fce-micro-listen/clips/${encodeURIComponent(id)}/audio${q}`
  },
  fceMicroListenSubmit: (id, { answers, durationSec }) =>
    reqJson(`/fce-micro-listen/clips/${encodeURIComponent(id)}/submit`, 'POST', {
      answers,
      duration_sec: durationSec || 0,
    }),
  fceMicroListenRelisten: (id) =>
    reqJson(`/fce-micro-listen/clips/${encodeURIComponent(id)}/relisten`, 'POST', {}),
  fceMicroListenSubmitNoteAudio: (id, payload) =>
    reqJson(`/fce-micro-listen/clips/${encodeURIComponent(id)}/note/audio`, 'POST', payload),
  fceMicroListenNoteAudioUrl: (id, { user } = {}) => {
    const a = getAuth()
    const qs = new URLSearchParams()
    if (a && a.token) qs.set('token', a.token)
    if (user) qs.set('user', user)
    const q = qs.toString()
    return `${BASE}/fce-micro-listen/clips/${encodeURIComponent(id)}/note/audio${q ? `?${q}` : ''}`
  },
  fceMicroListenAdminNoteRecordings: ({ user } = {}) =>
    req('/fce-micro-listen-admin/note-recordings', { searchParams: user ? { user } : {} }),
  fceMicroListenAdminCreate: (payload) => reqJson('/fce-micro-listen-admin/clips', 'POST', payload),
  fceMicroListenAdminUpdate: (id, payload) =>
    reqJson(`/fce-micro-listen-admin/clips/${encodeURIComponent(id)}`, 'PUT', payload),
  fceMicroListenAdminDelete: (id) =>
    reqJson(`/fce-micro-listen-admin/clips/${encodeURIComponent(id)}`, 'DELETE'),

  // FCE 语用微操（固定搭配与短语动词 + 词形变形高频微训练）
  uoeDrillList: ({ user, category } = {}) =>
    req('/uoe-drills/sets', {
      searchParams: {
        ...(user ? { user } : {}),
        ...(category ? { category } : {}),
      },
    }),
  uoeDrillGet: (id, { user } = {}) =>
    req(`/uoe-drills/sets/${encodeURIComponent(id)}`, { searchParams: user ? { user } : {} }),
  uoeDrillSubmit: (id, { answers, durationSec }) =>
    reqJson(`/uoe-drills/sets/${encodeURIComponent(id)}/submit`, 'POST', {
      answers,
      duration_sec: durationSec || 0,
    }),
  uoeDrillAdminCreate: (payload) => reqJson('/uoe-drills-admin/sets', 'POST', payload),
  uoeDrillAdminUpdate: (id, payload) =>
    reqJson(`/uoe-drills-admin/sets/${encodeURIComponent(id)}`, 'PUT', payload),
  uoeDrillAdminDelete: (id) =>
    reqJson(`/uoe-drills-admin/sets/${encodeURIComponent(id)}`, 'DELETE'),

  // 做题 SOP 错题 10 秒断点贴标 + 教师端 5 大原子能力审计
  sopSaveErrorTag: (payload) => reqJson('/sop/error-tags', 'POST', payload),
  sopListErrorTags: ({ user, source, prefix } = {}) =>
    req('/sop/error-tags', {
      searchParams: {
        ...(user ? { user } : {}),
        ...(source ? { source } : {}),
        ...(prefix ? { prefix } : {}),
      },
    }),
  sopAudit: ({ user, days = 28 } = {}) =>
    req('/sop/audit', {
      searchParams: {
        ...(user ? { user } : {}),
        days,
      },
    }),
  feedbackRecent: ({ user, days = 7 } = {}) =>
    req('/feedback/recent', {
      searchParams: {
        ...(user ? { user } : {}),
        days,
      },
    }),

  // FCE 口写 · 思维表达（5 级爬坡 + 一题两练 + 按孩子定向开放 + 人工批改）
  fceThinkAccessMe: () => req('/fce-think/access/me'),
  fceThinkList: ({ user, level } = {}) =>
    req('/fce-think/items', {
      searchParams: {
        ...(user ? { user } : {}),
        ...(level != null && level !== '' ? { level } : {}),
      },
    }),
  fceThinkGet: (id, { user } = {}) =>
    req(`/fce-think/items/${encodeURIComponent(id)}`, {
      searchParams: user ? { user } : undefined,
    }),
  fceThinkSubmitSpeak: (id, payload) =>
    reqJson(`/fce-think/items/${encodeURIComponent(id)}/speak`, 'POST', payload),
  fceThinkSubmitEssay: (id, payload) =>
    reqJson(`/fce-think/items/${encodeURIComponent(id)}/essay`, 'POST', payload),
  fceThinkAudioUrl: (subId) => {
    const a = getAuth()
    const q = a && a.token ? `?token=${encodeURIComponent(a.token)}` : ''
    return `${BASE}/fce-think/submissions/${encodeURIComponent(subId)}/audio${q}`
  },
  fceThinkAdminAccessList: () => req('/fce-think-admin/access'),
  fceThinkAdminAccessSet: (student, { enabled, maxLevel }) =>
    reqJson(`/fce-think-admin/access/${encodeURIComponent(student)}`, 'PUT', {
      enabled: !!enabled,
      max_level: Number(maxLevel || 2),
    }),
  fceThinkAdminSubmissions: ({ user, pendingOnly = false, limit = 80 } = {}) =>
    req('/fce-think-admin/submissions', {
      searchParams: {
        ...(user ? { user } : {}),
        ...(pendingOnly ? { pending_only: 1 } : {}),
        limit,
      },
    }),
  fceThinkAdminGrade: (subId, payload) =>
    reqJson(`/fce-think-admin/submissions/${encodeURIComponent(subId)}/grade`, 'POST', payload),
  fceThinkAdminDiagnosis: ({ user } = {}) =>
    req('/fce-think-admin/diagnosis', { searchParams: user ? { user } : undefined }),
  fceThinkAdminCreate: (payload) => reqJson('/fce-think-admin/items', 'POST', payload),
  fceThinkAdminUpdate: (id, payload) =>
    reqJson(`/fce-think-admin/items/${encodeURIComponent(id)}`, 'PUT', payload),
  fceThinkAdminDelete: (id) =>
    reqJson(`/fce-think-admin/items/${encodeURIComponent(id)}`, 'DELETE'),

  // 作业卷管理（教师）：题目+答案
  hwPapers: () => req('/homework-admin/papers'),
  hwPaper: (lecture) => req(`/homework-admin/paper/${lecture}`),

  // 学生管理（教师）
  users: () => req('/users'),
  userAdd: (user, password) => reqJson('/users', 'POST', { user, password }),
  userDel: (name) => reqJson(`/users/${encodeURIComponent(name)}`, 'DELETE'),

  // 总目标（分学生冲刺目标）+ 周编辑器结构化选项源
  planGoalProgress: ({ user } = {}) =>
    req('/plan/goal-progress', { searchParams: { user } }),
  planGoals: ({ user } = {}) => req('/plan/goals', { searchParams: { user } }),
  planGoalsPut: (user, goals) => reqJson('/plan/goals', 'PUT', { user, goals }),
  planEditorData: ({ user, weekStart } = {}) =>
    req('/plan/editor-data', {
      searchParams: {
        ...(user ? { user } : {}),
        ...(weekStart ? { week_start: weekStart } : {}),
      },
    }),
  planWeekPreview: ({ week_start, user, tasks }) =>
    reqJson('/plan/week-preview', 'POST', { week_start, user, tasks }),
  planOverview: ({ user } = {}) => req('/plan/overview', { searchParams: user ? { user } : {} }),
  planWeekView: ({ weekStart, user } = {}) =>
    req('/plan/week-view', { searchParams: { ...(weekStart ? { week_start: weekStart } : {}), ...(user ? { user } : {}) } }),
  // 完成判定规则（RULES 注册表；教师可改，学生只读）
  planRules: ({ user } = {}) => req('/plan/rules', { searchParams: { user } }),
  planRuleSet: (ruleId, { value, user } = {}) =>
    reqJson(`/plan/rules/${encodeURIComponent(ruleId)}`, 'PUT', { value, user }),
  // scope: 'learned' 已学词混合卷（进度里出现过即可，含未掌握；须带 user）| 'level' 本级（仅历史接口兼容）
  // opts（全部可选）：preset 'standard'|'reinforce'|'recycle'（非 standard 须带 user）；
  //   ratios {form,spell,ctx,zh2en,en2zh} 五题型配比；total 题量；seed 复现同一卷
  vocabPaperGenerate: (level = 0, save = true, opts = {}) => {
    const { scope = 'learned', user = '', seed, preset, ratios, total } = opts
    return reqJson('/vocab-papers/generate', 'POST', {
      level: level ?? 0, save, scope, user,
      ...(seed !== undefined ? { seed } : {}),
      ...(preset ? { preset } : {}),
      ...(ratios ? { ratios } : {}),
      ...(total != null ? { total } : {}),
    })
  },
  vocabPaperSave: (paper) =>
    reqJson('/vocab-papers/save', 'POST', paper),
  vocabPaperGrading: ({ user } = {}) =>
    req('/vocab-papers/grading', { searchParams: user ? { user } : {} }),
  vocabPaperDelete: (paperId) =>
    reqJson(`/vocab-papers/${encodeURIComponent(paperId)}`, 'DELETE'),
  vocabPaperPreview: (paperId) =>
    req(`/vocab-papers/${encodeURIComponent(paperId)}/preview`),
  vocabPaperHistory: (level, { includeMix = false, limit } = {}) =>
    req('/vocab-papers/history', {
      searchParams: {
        ...(level != null ? { level } : {}),
        ...(includeMix ? { include_mix: 1 } : {}),
        ...(limit != null ? { limit } : {}),
      },
    }),
  // 词汇考试记录（登记 / 修改 / 删除；教师专属写）
  // 单词级别由 vocabUnlockPut 单独设定，不要求考试 80 分
  vocabUnlockPut: (user, level) =>
    reqJson('/vocab-exams/unlock', 'PUT', { user, level }),
  vocabExams: ({ user, includeAll } = {}) =>
    req('/vocab-exams', {
      searchParams: {
        ...(user ? { user } : {}),
        ...(includeAll ? { include_all: 1 } : {}),
      },
    }),
  vocabExamGet: (examId) => req(`/vocab-exams/${encodeURIComponent(examId)}`),
  vocabExamAdd: (rec) => reqJson('/vocab-exams', 'POST', rec),
  vocabExamUpdate: (id, rec) => reqJson(`/vocab-exams/${id}`, 'PUT', rec),
  vocabExamDel: (id) => reqJson(`/vocab-exams/${id}`, 'DELETE'),
  // FCE 听力音频（文件到位即生效；available=key 列表）
  fceAudioStatus: (testId) => req(`/fce-papers/${testId}/audio`),
  topicProgress: (topicId) => req(`/topics/${encodeURIComponent(topicId)}/progress`),
  topicPutProgress: (topicId, doneKeys, assignedUser = '') =>
    reqJson(`/topics/${encodeURIComponent(topicId)}/progress`, 'PUT', {
      done_keys: doneKeys,
      assigned_user: assignedUser,
    }),
  // 提升档 · 口诀卡翻面自评打卡（学生；记住了才算过关）
  topicMemoryPass: (topicId, nodeKey) =>
    reqJson(
      `/topics/${encodeURIComponent(topicId)}/nodes/${encodeURIComponent(nodeKey)}/memory-pass`,
      'PUT',
      {},
    ),
  // 提升档 · 句型库（lecture 缺省=全量；教师选任务、学生复述面板共用）
  patternsList: (lecture) =>
    req('/patterns', { searchParams: lecture != null ? { lecture } : {} }),
  // 服务端版本（免登录）。前端版本见 version.js，设置中心对照两边是否漂移。
  version: () => req('/version'),
  // 视频学习：清单/详情 + 复述录音提交与批改（教师）
  videoStudyList: ({ includeDisabled = false } = {}) =>
    req('/video-study', { searchParams: includeDisabled ? { include_disabled: 1 } : {} }),
  // 教师看某学生的视频进度：本周安排 / 未完成 / 已完成 / 计划外
  videoProgress: (user) =>
    req('/video-study/progress', { searchParams: { user } }),
  videoStudyItem: (vid) => req(`/video-study/items/${encodeURIComponent(vid)}`),
  videoItemAdd: (rec) => reqJson('/video-study/items', 'POST', rec),
  videoItemPut: (vid, rec) =>
    reqJson(`/video-study/items/${encodeURIComponent(vid)}`, 'PUT', rec),
  videoItemDelete: (vid) =>
    reqJson(`/video-study/items/${encodeURIComponent(vid)}`, 'DELETE'),
  // 复述提交/列表：rec 原样透传——视频复述 {vid,...}；提升档句型复述
  // 加 ref_kind:'pattern'、vid=patternId（后端按 ref_kind 区分来源）
  videoRetells: ({ user, status, limit = 100 } = {}) =>
    req('/video-study/retells', { searchParams: { user, status, limit } }),
  videoRetellSubmit: (rec) => reqJson('/video-study/retells', 'POST', rec),
  videoRetellGrade: (id, rec) =>
    reqJson(`/video-study/retells/${id}`, 'PUT', rec),
  videoRetellDelete: (id) => reqJson(`/video-study/retells/${id}`, 'DELETE'),
  // NCE2 听力跟读：课程清单（with_sentences=1 时每课带 sentences:[{t,en,zh}]
  // 逐句表，学生仍限宇宙内、教师全量）+ 提交（kind=listen 打卡 / shadow
  // 跟读录音）+ 提交队列与批改（教师=全部，学生=自己的）
  nce2Lessons: ({ withSentences = false } = {}) =>
    req('/nce2/lessons', { searchParams: withSentences ? { with_sentences: 1 } : {} }),
  nce2Submit: (rec) => reqJson('/nce2/submissions', 'POST', rec),
  nce2Queue: (status) => req('/nce2/submissions', { searchParams: { status } }),
  nce2Grade: (id, score, comment) =>
    reqJson(`/nce2/submissions/${id}`, 'PUT',
      { teacher_score: score, teacher_comment: comment }),
  nce2Delete: (id) => reqJson(`/nce2/submissions/${id}`, 'DELETE'),
  // 微练习（学生每日 3 题）：今日题目/提交作答（幂等可重复提交）/做题记录
  microToday: (day) => req('/micro/today', { searchParams: day ? { day } : {} }),
  microHistory: (limit = 14) =>
    req('/micro/history', { searchParams: { limit } }),
  microSubmit: (answers, day) =>
    reqJson('/micro/submit', 'POST', day ? { day, answers } : { answers }),
  // ⭐ 提升档案（boost_log 流水：句型复述带批改分/评语，口诀卡带标题）
  boostHistory: ({ user, limit = 50 } = {}) =>
    req('/boost/history', { searchParams: { user, limit } }),
  // 微练习题库（教师）：列表 / 新增 / 编辑 / 上下架与删除 / 分类统计
  microAdminList: (params) => req('/micro-admin/questions', { searchParams: params }),
  microAdminAdd: (q) => reqJson('/micro-admin/questions', 'POST', q),
  microAdminUpdate: (id, fields) =>
    reqJson(`/micro-admin/questions/${id}`, 'PUT', fields),
  microAdminDelete: (id) => reqJson(`/micro-admin/questions/${id}`, 'DELETE'),
  microAdminStats: () => req('/micro-admin/stats'),
  microAdminProgress: (user) =>
    req('/micro-admin/progress', { searchParams: user ? { user } : {} }),
  // 句型素材（教师编辑/删除；清单 GET /patterns 师生可读已在上面）
  patternsImport: (items) =>
    reqJson('/patterns-admin/import', 'POST', { items }),
  patternsUpdate: (id, fields) =>
    reqJson(`/patterns-admin/${id}`, 'PUT', fields),
  patternsDelete: (id) => reqJson(`/patterns-admin/${id}`, 'DELETE'),
}

// multipart 上传（epub 等大文件）：带登录态，返回解包后的 data
async function reqUpload(path, formData) {
  const res = await fetch(new URL(BASE + path, location.origin), {
    method: 'POST',
    headers: authHeaders(),
    body: formData,
  })
  if (res.status === 401) {
    handle401()
    throw new Error('登录已过期，请重新登录')
  }
  const j = await res.json()
  if (!res.ok || j.code !== 0) throw new Error(j.detail || j.message || `HTTP ${res.status}`)
  return j.data
}

// 规整单个知识点，保证集合字段为数组
function normalizePoint(p) {
  return {
    id: p.id,
    title: p.title || '（未命名）',
    lectureNumber: p.lecture_number,
    category: p.category || '其它',
    sectionPath: p.section_path || '',
    bodyMd: p.body_md || '',
    examplesMd: p.examples_md || '',
    tableMd: p.table_md || '',
    tableData: p.table_data || null,
    isTable: !!p.is_table,
    markers: Array.isArray(p.markers) ? p.markers : [],
    relations: Array.isArray(p.relations) ? p.relations : [],
    tags: Array.isArray(p.tags) ? p.tags : [],
    sourcePage: p.source_page ?? null,
    ord: p.ord ?? 0,
  }
}

export async function fetchAllPoints(onProgress) {
  // 全量知识点一次拉取（GET /points，教师专属端点）
  const items = (await api.points())?.items
  if (!Array.isArray(items) || !items.length) {
    throw new Error('知识点列表拉取失败，请确认后端 /points 可用')
  }
  if (onProgress) onProgress(1, 1)
  return items.map(normalizePoint).sort(
    (a, b) => a.lectureNumber - b.lectureNumber || a.ord - b.ord,
  )
}
