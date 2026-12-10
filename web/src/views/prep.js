import { api } from '../api.js'
import { escapeHtml } from '../render.js'
import { vocabCalendarHtml } from './recite/calendar.js'
// 专题数从 topics-admin/list 接口取（v2 结构化专题；v1 静态手册已退役）。

const GROUP_STORAGE_KEY = 'gkb-prep-group'

const GROUPS = [
  { key: 'all', label: '全部板块' },
  { key: 'foundation', label: '基础与日闭环' },
  { key: 'fce', label: 'FCE 冲刺专项' },
  { key: 'literacy', label: '素养与听说' },
  { key: 'diagnosis', label: '诊断与复盘' },
]

const SKILLS = [
  { key: 'all', label: '全部技能' },
  { key: 'listen', label: '听' },
  { key: 'speak', label: '说' },
  { key: 'read', label: '读' },
  { key: 'write', label: '写/词法' },
]

const INBOX_QUEUES = [
  { key: 'think', badgeKey: 'think', label: '思维表达' },
  { key: 'retell', badgeKey: 'video', label: '视频/句型复述' },
  { key: 'nce2', badgeKey: 'nce2', label: 'NCE2 跟读' },
  { key: 'essay', badgeKey: 'fce', label: 'FCE 作文' },
]

// 教师版 · 备课中心（动静分离 + 4 大教学板块）：
//   1. 顶部「今日待批收件箱」：汇总 4 条待批队列（思维表达 / 视频与句型复述 / NCE2 跟读 / FCE 作文），
//      全部清零时自动折叠成一行绿态提示；点按队列标签可切换并支持查看已批成绩。
//   2. 主体 4 大教学板块：基础与日闭环 / FCE 冲刺专项 / 素养与听说 / 诊断与复盘，
//      支持顶部板块切换（sessionStorage 记忆）与按技能维（听/说/读/写词法）二次筛选。
export async function mountPrep(el, ctx) {
  await mountContent(el)
}

function readSavedGroup() {
  try {
    const saved = sessionStorage.getItem(GROUP_STORAGE_KEY)
    if (GROUPS.some((g) => g.key === saved)) return saved
  } catch { /* ignore */ }
  return 'all'
}

function saveGroup(key) {
  try { sessionStorage.setItem(GROUP_STORAGE_KEY, key) } catch { /* ignore */ }
}

async function mountContent(el) {
  el.innerHTML = '<p class="muted">加载中…</p>'
  const stats = await api.stats().catch(() => null)
  let topicCount = '—'
  try { topicCount = (await api.topicsAdminList()).length } catch { /* 忽略 */ }
  let papers = null, lib = null, vlevels = null, nfData = null, mlData = null, uoeData = null, thinkData = null
  try {
    ;[papers, lib, vlevels, nfData, mlData, uoeData, thinkData] = await Promise.all([
      api.fcePapers().catch(() => null),
      api.libraryBooks().catch(() => null),
      api.vocabLevels({ maxLevel: 7, countsOnly: true }).catch(() => null),
      api.nonfictionList().catch(() => null),
      api.fceMicroListenList().catch(() => null),
      api.uoeDrillList().catch(() => null),
      api.fceThinkList().catch(() => null),
    ])
  } catch { /* FCE 数据不可用时仍展示基础板块 */ }

  const libCount = lib?.books?.length ?? 0
  const nfCount = nfData?.total ?? '—'
  const mlCount = mlData?.total ?? '—'
  const colCount = uoeData?.collocation_count ?? '—'
  const wfCount = uoeData?.wordform_count ?? '—'
  const thinkCount = thinkData?.total ?? '—'
  const vocabCounts = vlevels?.counts || {}
  const vocabTotal = [0, 1, 2, 3, 4, 5, 6, 7].reduce(
    (s, lv) => s + (Number(vocabCounts[String(lv)]) || 0), 0)

  const lecCount = stats ? stats.lectures : '—'
  const kpCount = stats ? stats.knowledge_points : '—'
  const fceTotal = papers?.reduce((s, t) => s + Object.values(t.papers).flat().reduce((x, p) => x + p.questions, 0), 0) || 0

  let students = []
  try {
    const r = await api.users()
    students = (r.users || []).filter((u) => u.role === 'student').map((u) => u.user)
  } catch { /* 单学生/接口不可用时筛选条隐藏，队列展示全部 */ }

  const qstate = { student: '' }
  const snapshots = new Map()
  const unmounts = []
  let mountSeq = 0

  // 页面筛选状态
  let activeGroup = readSavedGroup()
  let activeSkill = 'all'

  // 顶部待批收件箱状态
  const queueCounts = { think: null, retell: null, nce2: null, essay: null }
  let activeInbox = 'all' // 'all' | 'think' | 'retell' | 'nce2' | 'essay'
  let inboxExpanded = false // 待批全 0 时是否手动展开

  el.innerHTML = `
    <div class="view-head">
      <h1>备课中心</h1>
      <p>今日待批与 4 大教学板块分离，按教学主线管理备课资产与批改闭环。</p>
    </div>

    ${students.length > 1 ? `
    <div class="pw-stubar">
      <label class="pw-student">学生
        <select id="pp-user">
          <option value="" ${!qstate.student ? 'selected' : ''}>全部学生</option>
          ${students.map((x) => `<option value="${escapeHtml(x)}" ${qstate.student === x ? 'selected' : ''}>${escapeHtml(x)}</option>`).join('')}
        </select>
      </label>
      <span class="muted" style="font-size:12.5px">筛选今日待批队列、单词周看板与学情入口</span>
    </div>` : ''}

    <!-- ================= 顶部固定区：今日待批收件箱 ================= -->
    <section class="prep-inbox" id="pp-inbox">
      <header class="prep-inbox-head">
        <div class="prep-inbox-title">
          <h2>今日待批收件箱</h2>
          <span class="prep-inbox-summary" id="pp-inbox-summary">加载待批队列…</span>
        </div>
        <div class="prep-inbox-actions">
          <button type="button" class="chip" id="pp-inbox-toggle" hidden>展开全部队列</button>
        </div>
      </header>
      <div class="prep-inbox-tabs" id="pp-inbox-tabs">
        <button type="button" class="chip active" data-inbox="all">全部待批 <b class="prep-itab-n" data-in="all">0</b></button>
        ${INBOX_QUEUES.map((q) => `
          <button type="button" class="chip" data-inbox="${q.key}">${q.label} <b class="prep-itab-n" data-in="${q.key}">0</b></button>
        `).join('')}
      </div>
      <div class="prep-inbox-body" id="pp-inbox-body">
        <div class="prep-inbox-pane" data-qpane="think">
          <div class="prep-queue" data-q="think"><p class="muted">加载中…</p></div>
        </div>
        <div class="prep-inbox-pane" data-qpane="retell">
          <div class="prep-queue" data-q="retell"><p class="muted">加载中…</p></div>
        </div>
        <div class="prep-inbox-pane" data-qpane="nce2">
          <div class="prep-queue" data-q="nce2"><p class="muted">加载中…</p></div>
        </div>
        <div class="prep-inbox-pane" data-qpane="essay">
          <div class="prep-queue" data-q="essay"><p class="muted">加载中…</p></div>
        </div>
      </div>
    </section>

    <!-- ================= 4 大教学板块切换与技能筛选 ================= -->
    <div class="prep-filterbar">
      <nav class="prep-gtabs" aria-label="备课板块分类">
        ${GROUPS.map((g) => `
          <button type="button" class="prep-gtab ${g.key === activeGroup ? 'active' : ''}" data-gbtn="${g.key}">${g.label}</button>
        `).join('')}
      </nav>
      <div class="prep-skills" aria-label="按技能筛选">
        ${SKILLS.map((s) => `
          <button type="button" class="chip ${s.key === activeSkill ? 'active' : ''}" data-sbtn="${s.key}">${s.label}</button>
        `).join('')}
      </div>
    </div>

    <div class="gd-board" id="pp-board">
      <!-- ================= 板块一：基础与日闭环 ================= -->
      <div class="prep-group" data-group="foundation">
        <div class="prep-group-head">
          <h2>一、基础与日闭环</h2>
          <span>哈1 语法体系、分级背词、每日微练习与错题专题</span>
        </div>

        <section class="gd-section" data-skills="write">
          <header class="gd-section-head">
            <h2>
              哈1 语法
              <span class="skill-pill skill-write">写/词法</span>
              <span class="prep-mode-tag">计划表排课</span>
            </h2>
          </header>
          <div class="gd-subgroup">
            <h3>初中语法课 · 讲义、题库与成绩</h3>
            <div class="prep-cards">
              <button class="prep-card" data-go="courses">
                <b>${lecCount}</b><span>讲课程</span>
              </button>
              <button class="prep-card" data-go="taxonomy">
                <b>${kpCount}</b><span>知识点（体系树）</span>
              </button>
              <button class="prep-card" data-go="paperAdmin">
                <b>作业卷管理</b><span>题目 · 答案</span>
              </button>
              <button class="prep-card" data-go="exams">
                <b>成绩登记</b><span>哈一考试成绩 · 录入与修改</span>
              </button>
            </div>
            <p class="reading-hint">点开语法课查看整讲内容；知识点体系按「语法大类 → 主题」两级组织，可定位到讲义原文；哈一考试成绩在成绩登记卡维护。</p>
          </div>
        </section>

        <section class="gd-section" data-skills="write">
          <header class="gd-section-head">
            <h2>
              背单词
              <span class="skill-pill skill-write">词法</span>
              <span class="prep-mode-tag">每日闭环</span>
            </h2>
          </header>
          <div class="gd-subgroup">
            <h3>分级词库 · 已攻克 · 单词考试</h3>
            <div class="prep-cards">
              <button class="prep-card vocab-unified" data-go="vocabLevel">
                <b>${vocabTotal}</b><span>分级词库 · 单词级别设定</span>
                <span class="prep-lv-tags">${[0, 1, 2, 3, 4, 5, 6, 7].map((lv) => `<i class="vl-lv-tag">L${lv} · ${vocabCounts[String(lv)] ?? 0}</i>`).join('')}</span>
              </button>
              <button class="prep-card" data-go="conquered">
                <b>已攻克题本</b><span>按学生查看已掌握的单词</span>
              </button>
              <button class="prep-card" data-go="vocabExam">
                <b>单词考试</b><span>出卷 · 考试打分 · 成绩记录</span>
              </button>
            </div>
            <p class="reading-hint">词库带 L0–L7 级别标签；「单词考试」集中处理按学生已学词出卷、线下考完按卷打分标错词及历史成绩。</p>
          </div>
          <div id="pp-vocab-board"></div>
        </section>

        <section class="gd-section" data-skills="write">
          <header class="gd-section-head">
            <h2>
              微练习
              <span class="skill-pill skill-write">写/词法</span>
              <span class="prep-mode-tag">每日闭环</span>
            </h2>
          </header>
          <div class="gd-subgroup">
            <h3>每日 3 题 · 句型素材 · 完成度</h3>
            <div class="prep-cards">
              <button class="prep-card" data-go="microAdmin">
                <b>题库管理</b><span>审核 · 正确率 · 手动加题</span>
              </button>
              <button class="prep-card" data-go="microProgress">
                <b>学生完成度</b><span>按学生汇总 · 逐天明细</span>
              </button>
              <button class="prep-card" data-go="microPatterns">
                <b>句型素材</b><span>提升档复述原句 · 编辑与删除</span>
              </button>
            </div>
            <p class="reading-hint">学生每天自动抽 3 题（错题重练/变形/时态等）；句型素材是提升档「句型复述」的原句库，复述录音进入顶部收件箱批改。</p>
          </div>
        </section>

        <section class="gd-section" data-skills="write">
          <header class="gd-section-head">
            <h2>
              专题学习
              <span class="skill-pill skill-write">写/词法</span>
              <span class="prep-mode-tag">按学生开放</span>
            </h2>
          </header>
          <div class="gd-subgroup">
            <h3>自学专题手册与口诀卡</h3>
            <div class="prep-cards">
              <button class="prep-card" data-go="topicsAdmin">
                <b>制作 / 管理</b><span>JSON 导入 · 上架 · 开放学生</span>
              </button>
              <button class="prep-card" data-go="topics">
                <b>${topicCount}</b><span>已上架专题 · 预览与学生进度</span>
              </button>
            </div>
            <p class="reading-hint">专题为结构化内容（讲解 + 错题回顾 + 泛化题 + 提升档口诀卡）；上架后按学生开放，学生在「专题学习」自学并标记进度。</p>
          </div>
        </section>
      </div>

      <!-- ================= 板块二：FCE 冲刺专项 ================= -->
      <div class="prep-group" data-group="fce">
        <div class="prep-group-head">
          <h2>二、FCE 冲刺专项</h2>
          <span>真题模考、Non-Fiction、听力微精听、语用微操与思维表达</span>
        </div>

        <section class="gd-section" data-skills="listen read write">
          <header class="gd-section-head">
            <h2>
              FCE 真题
              <span class="skill-pill skill-listen">听</span>
              <span class="skill-pill skill-read">读</span>
              <span class="skill-pill skill-write">写</span>
              <span class="prep-mode-tag">计划表排课</span>
              <button type="button" class="prep-qbadge" data-qbadge="fce" data-jump-q="essay" hidden></button>
            </h2>
          </header>
          <div class="gd-subgroup">
            <h3>真题试卷与听力播放台</h3>
            <div class="prep-cards">
              <button class="prep-card" data-go="fcePapers">
                <b>${fceTotal}</b><span>FCE 真题（4 Test）</span>
              </button>
              <button class="prep-card" data-go="fceListen">
                <b>16 段</b><span>FCE 听力播放台</span>
              </button>
            </div>
            <p class="reading-hint">真题库查看四套试卷与练习明细；听力播放台带频谱进度条（平坦段=空白时间）；学生作文待批统一汇入顶部收件箱。</p>
          </div>
        </section>

        <section class="gd-section" data-skills="read">
          <header class="gd-section-head">
            <h2>
              Non-Fiction 阅读
              <span class="skill-pill skill-read">读</span>
              <span class="prep-mode-tag">计划表排课</span>
            </h2>
          </header>
          <div class="gd-subgroup">
            <h3>FCE 风格短文 · 排课后对学生开放</h3>
            <div class="prep-cards">
              <button class="prep-card" data-go="nonfictionAdmin">
                <b>${nfCount}</b><span>篇短文 · 内容管理（增删改）</span>
              </button>
              <button class="prep-card" data-go="nonfictionAdmin?tab=lookups">
                <b>查词与认真度</b><span>每篇耗时 · 查词明细 · 一键进错词本</span>
              </button>
              <button class="prep-card" data-go="nonfiction">
                <b>学生视角预览</b><span>正文划词查词 · 2 道 FCE 理解题</span>
              </button>
            </div>
            <p class="reading-hint">维护 Non-Fiction 短文与课后理解题；在「计划表 → 编辑本周」中排入篇目后，学生端开放对应文章。</p>
          </div>
        </section>

        <section class="gd-section" data-skills="listen">
          <header class="gd-section-head">
            <h2>
              FCE 听力微精听
              <span class="skill-pill skill-listen">听</span>
              <span class="prep-mode-tag">计划表排课</span>
            </h2>
          </header>
          <div class="gd-subgroup">
            <h3>每日 1~2 分钟真题短切片 · 拆坑与同义替换</h3>
            <div class="prep-cards">
              <button class="prep-card" data-go="microListenAdmin">
                <b>${mlCount}</b><span>段微切片 · 内容管理（试听 / 调秒 / 拆坑）</span>
              </button>
              <button class="prep-card" data-go="microListenAdmin?tab=recordings">
                <b>拆坑朗读记录</b><span>回听孩子朗读避坑解析与同义替换</span>
              </button>
              <button class="prep-card" data-go="microListen">
                <b>学生视角预览</b><span>盲听做题 · 原文拆坑 · 1.0x 复听</span>
              </button>
            </div>
            <p class="reading-hint">每周在「计划表 → 编辑本周」排入 3~5 段微切片后对学生开放；支持 0.85x/1.0x 变速、倒退 5 秒与原文双击查词。</p>
          </div>
        </section>

        <section class="gd-section" data-skills="write">
          <header class="gd-section-head">
            <h2>
              语用微操（搭配与词形）
              <span class="skill-pill skill-write">写/词法</span>
              <span class="prep-mode-tag">计划表排课</span>
            </h2>
          </header>
          <div class="gd-subgroup">
            <h3>FCE UOE Part 1 / 2 / 4 固定搭配与短语动词 · Part 3 词形变形</h3>
            <div class="prep-cards">
              <button class="prep-card" data-go="uoeDrillAdmin?cat=collocation">
                <b>${colCount}</b><span>组搭配题 · 内容管理（Part 1/2/4）</span>
              </button>
              <button class="prep-card" data-go="uoeDrill?cat=collocation">
                <b>搭配学生预览</b><span>排除干扰项 · QA 口诀 · 错题归因</span>
              </button>
              <button class="prep-card" data-go="uoeDrillAdmin?cat=wordform">
                <b>${wfCount}</b><span>组词形题 · 内容管理（Part 3）</span>
              </button>
              <button class="prep-card" data-go="uoeDrill?cat=wordform">
                <b>词形学生预览</b><span>词根词缀 · 否定前缀 · 单复数必查坑</span>
              </button>
            </div>
            <p class="reading-hint">合并管理固定搭配/短语动词与词形变形微训练；在「计划表 → 编辑本周」排入题组后开放，自动计入 5 大原子能力覆盖率。</p>
          </div>
        </section>

        <section class="gd-section" data-skills="speak write">
          <header class="gd-section-head">
            <h2>
              FCE 口写 · 思维表达
              <span class="skill-pill skill-speak">说</span>
              <span class="skill-pill skill-write">写</span>
              <span class="prep-mode-tag">按学生开放</span>
              <button type="button" class="prep-qbadge" data-qbadge="think" data-jump-q="think" hidden></button>
            </h2>
          </header>
          <div class="gd-subgroup">
            <h3>Lv.1→Lv.5 循序渐进 · 一题两练（口语录音 + 手写 OCR）</h3>
            <div class="prep-cards">
              <button class="prep-card" data-go="thinkAdmin">
                <b>${thinkCount}</b><span>道 5 级阶梯题 · 按孩子开放与题库管理</span>
              </button>
              <button class="prep-card" data-go="thinkAdmin?tab=grade">
                <b>批改与诊断</b><span>听录音 · 看 OCR 作文 · 思维/表达双维打分</span>
              </button>
              <button class="prep-card" data-go="fceThink">
                <b>学生视角预览</b><span>三档渐进脚手架 · 模拟口语 + OCR 录入</span>
              </button>
            </div>
            <p class="reading-hint">先在「按孩子开放与题库管理」勾选学生并设定最高开放档位（建议 Lv.1–Lv.2 起步）；孩子提交的待批录音与作文会汇总到顶部收件箱。</p>
          </div>
        </section>
      </div>

      <!-- ================= 板块三：素养输入与听说积累 ================= -->
      <div class="prep-group" data-group="literacy">
        <div class="prep-group-head">
          <h2>三、素养输入与听说积累</h2>
          <span>长篇原版泛读、视频看说复述与新概念二精听跟读</span>
        </div>

        <section class="gd-section" data-skills="read">
          <header class="gd-section-head">
            <h2>
              泛读馆
              <span class="skill-pill skill-read">读</span>
              <span class="prep-mode-tag">每日闭环</span>
            </h2>
          </header>
          <div class="gd-subgroup">
            <h3>原版书架与全馆设置</h3>
            <div class="prep-cards">
              <button class="prep-card" data-go="library">
                <b>${libCount}</b><span>书架 · 上传与管理</span>
              </button>
              <button class="prep-card" data-go="librarySettings">
                <b>全馆设置</b><span>学生主题 · 书籍解锁</span>
              </button>
            </div>
            <p class="reading-hint">书架里上传 epub、点开书籍进入阅读器；学生侧「泛读馆」计入每日泛读闭环额度。</p>
          </div>
        </section>

        <section class="gd-section" data-skills="listen speak">
          <header class="gd-section-head">
            <h2>
              视频学习
              <span class="skill-pill skill-listen">听</span>
              <span class="skill-pill skill-speak">说</span>
              <span class="prep-mode-tag">计划表排课</span>
              <button type="button" class="prep-qbadge" data-qbadge="video" data-jump-q="retell" hidden></button>
            </h2>
          </header>
          <div class="gd-subgroup">
            <h3>看视频 + 口语复述</h3>
            <div class="prep-cards">
              <button class="prep-card" data-go="videoAdmin">
                <b>视频管理</b><span>清单 · 生僻词 · 提示 · 上下架</span>
              </button>
              <button class="prep-card" data-go="videoReview">
                <b>复述成绩与批改</b><span>历次录音 · 打分改分 · 评语记录</span>
              </button>
              <button class="prep-card" data-go="videoAdmin?tab=progress">
                <b>学生视频进度</b><span>本周安排 · 最高分 · 完成情况</span>
              </button>
            </div>
            <p class="reading-hint">维护学生「视频学习」视频清单与生僻词提示；待批复述（含提升档句型复述）统一在顶部收件箱处理。</p>
          </div>
        </section>

        <section class="gd-section" data-skills="listen speak">
          <header class="gd-section-head">
            <h2>
              听力跟读（NCE2）
              <span class="skill-pill skill-listen">听</span>
              <span class="skill-pill skill-speak">说</span>
              <span class="prep-mode-tag">计划表排课</span>
              <button type="button" class="prep-qbadge" data-qbadge="nce2" data-jump-q="nce2" hidden></button>
            </h2>
          </header>
          <div class="gd-subgroup">
            <h3>新概念二 · 96 课精听 + 跟读</h3>
            <div class="prep-cards">
              <button class="prep-card" data-go="nce2">
                <b>96 课</b><span>听力跟读 · 学生视角预览</span>
              </button>
              <button class="prep-card" data-go="nce2Review">
                <b>听力成绩与批改</b><span>跟读成绩 · 录音回放 · 精听打卡记录</span>
              </button>
            </div>
            <p class="reading-hint">点击「听力成绩与批改」查看各生跟读打分、过关情况与精听打卡记录；待批跟读统一在顶部收件箱完成。</p>
          </div>
        </section>
      </div>

      <!-- ================= 板块四：诊断与学情复盘 ================= -->
      <div class="prep-group" data-group="diagnosis">
        <div class="prep-group-head">
          <h2>四、诊断与学情复盘</h2>
          <span>5 大原子能力审计、本周评语流、趋势周报与全量日志</span>
        </div>

        <section class="gd-section" data-skills="all">
          <header class="gd-section-head">
            <h2>
              做题 SOP 与批改反馈
              <span class="prep-mode-tag">跨学科复盘</span>
            </h2>
          </header>
          <div class="gd-subgroup">
            <h3>每 2~4 周盘点 5 大原子能力覆盖缺口与 3 类错题断点</h3>
            <div class="prep-cards">
              <button class="prep-card" data-go="sopAudit">
                <b>SOP 体检看板</b><span>5 大能力错题占比预警 · 流程/盲区/陷阱断点</span>
              </button>
              <button class="prep-card" data-go="feedback">
                <b>本周批改反馈流</b><span>瀑布流汇总本周全部评语与打分</span>
              </button>
            </div>
            <p class="reading-hint">自动聚合 FCE 真题、Non-Fiction、听力微精听与语用微操数据，错题超 30% 或零覆盖自动提示打补丁。</p>
          </div>
        </section>

        <section class="gd-section" data-skills="all">
          <header class="gd-section-head">
            <h2>
              学情与学习日志
              <span class="prep-mode-tag">跨学科复盘</span>
            </h2>
          </header>
          <div class="gd-subgroup">
            <h3>全量数据与最近已批记录</h3>
            <div class="prep-cards">
              <button class="prep-card" data-go="grading?tab=analytics">
                <b>学情分析</b><span>趋势 · 专注 · AI 周报</span>
              </button>
              <button class="prep-card" data-go="grading?tab=log">
                <b>学习日志</b><span>打卡记录 · 学习明细</span>
              </button>
            </div>
            <p class="reading-hint">跨学科长期趋势与全量日志在独立页查看；下方展示最近 3 条已批记录。历史精读录音仍在学习日志中保留。</p>
          </div>
          <div class="prep-queue" data-q="recentGraded"><p class="muted">加载中…</p></div>
        </section>
      </div>
    </div>
  `

  // ---------- 卡片跳转（保留按学生透传） ----------
  const USER_SCOPED_TARGETS = new Set([
    'conquered', 'videoReview', 'nce2Review', 'videoAdmin?tab=progress',
  ])
  el.querySelectorAll('[data-go]').forEach((b) => {
    b.addEventListener('click', () => {
      const target = b.dataset.go
      const stu = vocabStudent()
      if (stu && USER_SCOPED_TARGETS.has(target)) {
        const sep = target.includes('?') ? '&' : '?'
        location.hash = `#/${target}${sep}user=${encodeURIComponent(stu)}`
        return
      }
      location.hash = `#/${target}`
    })
  })

  // ---------- 分区头「待批 N」角标点击：平滑滚动到顶部收件箱并定位对应队列 ----------
  el.querySelectorAll('[data-jump-q]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const q = btn.dataset.jumpQ
      if (!q) return
      activeInbox = q
      inboxExpanded = true
      syncInboxUI()
      el.querySelector('#pp-inbox')?.scrollIntoView({ behavior: 'smooth', block: 'start' })
    })
  })

  // ---------- 板块切换 & 技能筛选 ----------
  function applyFilters() {
    el.querySelectorAll('[data-gbtn]').forEach((b) => {
      b.classList.toggle('active', b.dataset.gbtn === activeGroup)
    })
    el.querySelectorAll('[data-sbtn]').forEach((b) => {
      b.classList.toggle('active', b.dataset.sbtn === activeSkill)
    })
    el.querySelectorAll('.prep-group[data-group]').forEach((grp) => {
      const gKey = grp.dataset.group
      const groupMatch = activeGroup === 'all' || gKey === activeGroup
      if (!groupMatch) {
        grp.hidden = true
        return
      }
      let visibleSections = 0
      grp.querySelectorAll('.gd-section[data-skills]').forEach((sec) => {
        const sk = (sec.dataset.skills || '').split(/\s+/).filter(Boolean)
        const skillMatch = activeSkill === 'all' || sk.includes('all') || sk.includes(activeSkill)
        sec.hidden = !skillMatch
        if (skillMatch) visibleSections += 1
      })
      grp.hidden = visibleSections === 0
    })
  }

  el.querySelectorAll('[data-gbtn]').forEach((b) => {
    b.addEventListener('click', () => {
      activeGroup = b.dataset.gbtn
      saveGroup(activeGroup)
      applyFilters()
    })
  })
  el.querySelectorAll('[data-sbtn]').forEach((b) => {
    b.addEventListener('click', () => {
      activeSkill = b.dataset.sbtn
      applyFilters()
    })
  })
  applyFilters()

  // ---------- 顶部待批收件箱交互 ----------
  function syncInboxUI() {
    const inboxEl = el.querySelector('#pp-inbox')
    const sumEl = el.querySelector('#pp-inbox-summary')
    const toggleBtn = el.querySelector('#pp-inbox-toggle')
    const tabsEl = el.querySelector('#pp-inbox-tabs')
    const bodyEl = el.querySelector('#pp-inbox-body')
    if (!inboxEl || !sumEl || !toggleBtn || !tabsEl || !bodyEl) return

    const values = INBOX_QUEUES.map((q) => queueCounts[q.key])
    const allLoaded = values.every((v) => v !== null)
    const total = values.reduce((s, v) => s + (Number(v) || 0), 0)

    // 更新全部与各队列数字
    const allN = tabsEl.querySelector('[data-in="all"]')
    if (allN) {
      allN.textContent = String(total)
      allN.classList.toggle('has-n', total > 0)
    }
    INBOX_QUEUES.forEach((q) => {
      const n = Number(queueCounts[q.key]) || 0
      const elN = tabsEl.querySelector(`[data-in="${q.key}"]`)
      if (elN) {
        elN.textContent = String(n)
        elN.classList.toggle('has-n', n > 0)
      }
      // 同步下方对应板块的「待批 N」角标
      const badge = el.querySelector(`.prep-qbadge[data-qbadge="${q.badgeKey}"]`)
      if (badge) {
        badge.textContent = `待批 ${n}`
        badge.hidden = !n
      }
    })

    // 高亮当前选中 tab
    tabsEl.querySelectorAll('[data-inbox]').forEach((b) => {
      b.classList.toggle('active', b.dataset.inbox === activeInbox)
    })

    if (!allLoaded) {
      sumEl.textContent = total > 0 ? `已发现 ${total} 条待批，其余加载中…` : '加载待批队列…'
      inboxEl.classList.toggle('is-clear', false)
      inboxEl.classList.toggle('has-pend', total > 0)
      toggleBtn.hidden = true
      tabsEl.hidden = false
      bodyEl.hidden = false
    } else if (total === 0) {
      const detail = INBOX_QUEUES.map((q) => `${q.label} 0`).join(' · ')
      sumEl.textContent = `全部清零（${detail}）`
      inboxEl.classList.add('is-clear')
      inboxEl.classList.remove('has-pend')
      toggleBtn.hidden = false
      toggleBtn.textContent = inboxExpanded ? '收起队列' : '展开查看已批'
      tabsEl.hidden = !inboxExpanded
      bodyEl.hidden = !inboxExpanded
    } else {
      const parts = INBOX_QUEUES
        .filter((q) => (Number(queueCounts[q.key]) || 0) > 0)
        .map((q) => `${q.label} ${queueCounts[q.key]}`)
      sumEl.textContent = `共 ${total} 条待批：${parts.join(' · ')}`
      inboxEl.classList.remove('is-clear')
      inboxEl.classList.add('has-pend')
      toggleBtn.hidden = true
      tabsEl.hidden = false
      bodyEl.hidden = false
    }

    // 显隐每个队列面板：选「全部待批」时仅展示有待批（或仍在加载）的队列，全 0 展开时展示全部
    bodyEl.querySelectorAll('.prep-inbox-pane[data-qpane]').forEach((pane) => {
      const k = pane.dataset.qpane
      if (activeInbox !== 'all') {
        pane.hidden = k !== activeInbox
      } else if (total > 0) {
        const c = queueCounts[k]
        pane.hidden = c !== null && c === 0
      } else {
        pane.hidden = false
      }
    })
  }

  el.querySelector('#pp-inbox-toggle')?.addEventListener('click', () => {
    inboxExpanded = !inboxExpanded
    syncInboxUI()
  })

  el.querySelectorAll('#pp-inbox-tabs [data-inbox]').forEach((btn) => {
    btn.addEventListener('click', () => {
      activeInbox = btn.dataset.inbox
      inboxExpanded = true
      syncInboxUI()
    })
  })

  // ---------- 学生筛选联动 ----------
  const sel = el.querySelector('#pp-user')
  if (sel) {
    sel.addEventListener('change', (e) => {
      qstate.student = e.target.value
      activeInbox = 'all'
      inboxExpanded = false
      remountQueues()
      paintVocabBoard()
    })
  }

  function vocabStudent() {
    if (qstate.student) return qstate.student
    return students.length === 1 ? students[0] : ''
  }

  async function paintVocabBoard() {
    const host = el.querySelector('#pp-vocab-board')
    if (!host) return
    const student = vocabStudent()
    if (!student) {
      host.innerHTML = `<section class="pp-vocab-board">
        <h3>单词这一周</h3>
        <p class="reading-hint">先在上面选一个学生。这里看他本周新掌握、错词曲线里的到期和逾期。</p>
      </section>`
      return
    }
    host.innerHTML = `<section class="pp-vocab-board"><p class="muted">加载 ${escapeHtml(student)} 的单词进度…</p></section>`
    const [summary, week, vex] = await Promise.all([
      api.reviewSummary({ user: student }).catch(() => null),
      api.planWeekView({ user: student }).catch(() => null),
      api.vocabExams({ user: student }).catch(() => null),
    ])
    if (vocabStudent() !== student) return
    const tasks = (week && week.tasks) || {}
    const dim = ((week && week.goal_progress && week.goal_progress.dims) || [])
      .find((d) => d.name === '词汇')
    const lv = tasks.vocab_lv
    const papers = tasks.vocab_papers || []
    const unlocked = Number(vex && vex.unlocked_level)
    const configured = !!(vex && vex.level_configured)
    const due = Number(summary && summary.due_today) || 0
    const over = Number(summary && summary.overdue) || 0
    const inCycle = Number(summary && summary.in_cycle) || 0
    const masteredLine = dim
      ? `本周新掌握 ${dim.done}/${dim.total}${lv == null ? '' : `（记在 L${lv}，不管能不能看见这一级）`}`
      : '这周还没定新掌握目标'
    const levelLine = Number.isFinite(unlocked)
      ? (configured
        ? `能背到 L${unlocked} · 手动锁定，考试分数不再改级别`
        : `能背到 L${unlocked} · 考试自动解锁，某一级满 80 分才开下一级`)
      : '级别还没取到'
    const paperLine = papers.length
      ? `本周挂了 ${papers.length} 份试卷，线下做完再按编号登记`
      : '这周还没挂单词试卷'
    host.innerHTML = `<section class="pp-vocab-board">
      <h3>单词这一周 · ${escapeHtml(student)}</h3>
      <p>${escapeHtml(levelLine)}</p>
      <p>${escapeHtml(masteredLine)}</p>
      <p>错词曲线：在周期 ${inCycle} · 到期 ${due} · 逾期 ${over}</p>
      <p class="reading-hint">${escapeHtml(paperLine)}。掌握是练对累计达标，用来算本周新词；攻克是六个复习节点走完，才离开错词本。</p>
      ${vocabCalendarHtml(summary, { title: `${student} 近两周背词与复习`, compact: true })}
      <div class="chip-row" style="margin-top:8px">
        <button type="button" class="chip" data-cq-user="${escapeHtml(student)}">查看已攻克题本 ›</button>
      </div>
    </section>`
    const cqBtn = host.querySelector('[data-cq-user]')
    if (cqBtn) {
      cqBtn.addEventListener('click', () => {
        location.hash = `#/conquered?user=${encodeURIComponent(cqBtn.dataset.cqUser)}`
      })
    }
  }

  remountQueues()
  paintVocabBoard()

  /** 懒挂载/重挂全部待批队列（统一汇入顶部收件箱）与最近已批队列。 */
  function remountQueues() {
    for (const fn of unmounts.splice(0)) { try { fn() } catch { /* 忽略旧队列清理失败 */ } }
    queueCounts.think = null
    queueCounts.retell = null
    queueCounts.nce2 = null
    queueCounts.essay = null
    syncInboxUI()

    const hosts = [...el.querySelectorAll('.prep-queue[data-q]')]
    hosts.forEach((host) => { host.innerHTML = '<p class="muted">加载中…</p>' })
    const seq = ++mountSeq
    const hostOf = (q) => el.querySelector(`.prep-queue[data-q="${q}"]`)

    const reportCount = (qKey, n) => {
      if (seq !== mountSeq) return
      queueCounts[qKey] = Number(n) || 0
      syncInboxUI()
    }

    const go = (target) => {
      if (target === 'essay') {
        sessionStorage.setItem('gkb-open-essay', '1')
        location.hash = '#/fcePapers'
      } else if (target === 'fce-subs') {
        location.hash = '#/fcePapers'
      } else if (target === 'haya-exam') {
        location.hash = '#/exams'
      } else if (target === 'recite') {
        location.hash = '#/grading?tab=analytics'
      }
    }

    import('./grading/queues.js').then((queues) => {
      if (seq !== mountSeq) return
      const base = { state: qstate, snapshots, go }
      const mountOne = (q, fn, onErr) => {
        const host = hostOf(q)
        if (!host) return
        const fail = (e) => {
          host.innerHTML = `<p class="muted">队列加载失败：${escapeHtml(e.message)}</p>`
          onErr?.()
        }
        try {
          const r = fn(host)
          if (typeof r === 'function') unmounts.push(r)
          else if (r && typeof r.catch === 'function') r.catch(fail)
        } catch (e) { fail(e) }
      }
      mountOne('retell', (h) =>
        queues.mountRetellQueue(h, { ...base, onCount: (n) => reportCount('retell', n) }),
        () => reportCount('retell', 0))
      mountOne('essay', (h) =>
        queues.mountEssayQueue(h, { ...base, onCount: (n) => reportCount('essay', n) }),
        () => reportCount('essay', 0))
      mountOne('nce2', (h) =>
        queues.mountNce2Queue(h, { ...base, onCount: (n) => reportCount('nce2', n) }),
        () => reportCount('nce2', 0))
      mountOne('recentGraded', (h) =>
        queues.mountRecentGraded(h, { ...base, onCount: () => {} }))
    }).catch((e) => {
      if (seq !== mountSeq) return
      ;['retell', 'essay', 'nce2', 'recentGraded'].forEach((q) => {
        const host = hostOf(q)
        if (host) host.innerHTML = `<p class="muted">队列加载失败：${escapeHtml(e.message)}</p>`
      })
      reportCount('retell', 0)
      reportCount('essay', 0)
      reportCount('nce2', 0)
    })

    const thinkHost = hostOf('think')
    if (thinkHost) {
      import('./fceThinkAdmin.js').then(({ mountThinkGradeQueue }) => {
        if (seq !== mountSeq) return
        return mountThinkGradeQueue(thinkHost, {
          student: qstate.student,
          pendingOnly: true,
          onCount: (n) => reportCount('think', n),
        })
      }).catch((e) => {
        if (seq !== mountSeq) return
        thinkHost.innerHTML = `<p class="muted">队列加载失败：${escapeHtml(e.message)}</p>`
        reportCount('think', 0)
      })
    } else {
      reportCount('think', 0)
    }
  }
}
