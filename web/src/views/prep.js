import { api } from '../api.js'
import { escapeHtml } from '../render.js'
import { vocabCalendarHtml } from './recite/calendar.js'
// 专题数从 topics-admin/list 接口取（v2 结构化专题；v1 静态手册已退役）。

// 教师版 · 备课中心：按学科闭环重组——
//   每个学科分区 = 内容入口卡 + 待批队列（内嵌批改）+ 成绩入口。
//   批改中心不再单独占顶栏 Tab；待批队列懒挂载自 grading/queues.js，
//   背单词的出题/打分/成绩合并到 vocabExam 页，学情分析/学习日志仍跳独立批改页。
export async function mountPrep(el, ctx) {
  await mountContent(el)
}

async function mountContent(el) {
  el.innerHTML = '<p class="muted">加载中…</p>'
  const stats = await api.stats().catch(() => null)
  // 已上架专题数（topics-admin/list；失败显示 — 不阻塞备课中心）
  let topicCount = '—'
  try { topicCount = (await api.topicsAdminList()).length } catch { /* 忽略 */ }
  let papers = null, lib = null, vlevels = null, topicsProg = null, nfData = null, mlData = null, uoeData = null, thinkData = null
  try {
    ;[papers, lib, vlevels, topicsProg, nfData, mlData, uoeData, thinkData] = await Promise.all([
      api.fcePapers().catch(() => null),
      api.libraryBooks().catch(() => null),
      api.vocabLevels({ maxLevel: 7, countsOnly: true }).catch(() => null),
      api.topicsProgress().catch(() => null),
      api.nonfictionList().catch(() => null),
      api.fceMicroListenList().catch(() => null),
      api.uoeDrillList().catch(() => null),
      api.fceThinkList().catch(() => null),
    ])
  } catch { /* FCE 数据不可用时仍展示哈1板块 */ }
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
  // 专题手册数（上方动态 import 已取）+ 已完成进度
  const topicsDone = (topicsProg || []).filter((r) => r.done).length

  // 共享「学生」筛选（模式照抄批改中心 #gd-user）：单学生 / 接口失败时整条隐藏。
  // 队列始终按 qstate.student 过滤（与批改看板一致，默认第一个学生）。
  let students = []
  try {
    const r = await api.users()
    students = (r.users || []).filter((u) => u.role === 'student').map((u) => u.user)
  } catch { /* 单学生/接口不可用时筛选条隐藏，队列展示全部 */ }
  // 默认空串 = 聚合全部学生待批（教师打开即见所有孩子的队列）；选具体学生才过滤
  const qstate = { student: '' }
  const snapshots = new Map() // 队列数据快照按学生分键，切回学生时免重拉
  const unmounts = []
  let mountSeq = 0

  el.innerHTML = `
    <div class="view-head">
      <h1>备课中心</h1>
    </div>
    ${students.length > 1 ? `
    <div class="pw-stubar">
      <label class="pw-student">学生
        <select id="pp-user">
          <option value="" ${!qstate.student ? 'selected' : ''}>全部学生</option>
          ${students.map((x) => `<option value="${escapeHtml(x)}" ${qstate.student === x ? 'selected' : ''}>${escapeHtml(x)}</option>`).join('')}
        </select>
      </label>
      <span class="muted" style="font-size:12.5px">筛选各学科分区的待批队列与成绩</span>
    </div>` : ''}

    <div class="gd-board">
      <!-- ================= 1 · 哈1 语法 ================= -->
      <section class="gd-section">
        <header class="gd-section-head">
          <h2>哈1 语法 <span class="skill-pill skill-write">写/词法</span></h2>
        </header>
        <div class="gd-subgroup">
          <h3>📖 初中语法课</h3>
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
              <b>📝 成绩登记</b><span>哈一考试成绩 · 录入与修改</span>
            </button>
          </div>
          <p class="reading-hint">点开语法课查看整讲内容；知识点体系按「语法大类 → 主题」两级组织，可定位到讲义原文；哈一考试成绩在本区成绩卡登记。</p>
        </div>
      </section>

      <!-- ================= 2 · 背单词（词库级别 + 已攻克 + 单词考试） ================= -->
      <section class="gd-section">
        <header class="gd-section-head">
          <h2>背单词 <span class="skill-pill skill-write">词法</span> <span class="prep-qbadge" data-qbadge="vocab" hidden></span></h2>
        </header>
        <div class="gd-subgroup">
          <h3>📚 分级词库 · 已攻克 · 单词考试</h3>
          <div class="prep-cards">
            <button class="prep-card vocab-unified" data-go="vocabLevel">
              <b>${vocabTotal}</b><span>分级词库 · 单词级别设定</span>
              <span class="prep-lv-tags">${[0, 1, 2, 3, 4, 5, 6, 7].map((lv) => `<i class="vl-lv-tag">L${lv} · ${vocabCounts[String(lv)] ?? 0}</i>`).join('')}</span>
            </button>
            <button class="prep-card" data-go="conquered">
              <b>✅ 已攻克题本</b><span>按学生查看已学掌握的单词</span>
            </button>
            <button class="prep-card" data-go="vocabExam">
              <b>📝 单词考试</b><span>出卷 · 考试打分 · 成绩记录</span>
            </button>
          </div>
          <p class="reading-hint">词库带 L0–L7 级别标签；「单词考试」集中处理按学生已学词出卷、线下考完按卷打分标错词及历史成绩。</p>
        </div>
        <div id="pp-vocab-board"></div>
      </section>

      <!-- ================= 4c · Non-Fiction 阅读（FCE 短文素材管理） ================= -->
      <section class="gd-section">
        <header class="gd-section-head">
          <h2>Non-Fiction 阅读 <span class="skill-pill skill-read">读</span></h2>
        </header>
        <div class="gd-subgroup">
          <h3>FCE 风格短文 · 排课后对学生开放</h3>
          <div class="prep-cards">
            <button class="prep-card" data-go="nonfictionAdmin">
              <b>${nfCount}</b><span>篇短文 · 内容管理（增删改）</span>
            </button>
            <button class="prep-card" data-go="nonfictionAdmin?tab=lookups">
              <b>🔍 查词与认真度</b><span>每篇耗时 · 查词明细 · 一键进错词本</span>
            </button>
            <button class="prep-card" data-go="nonfiction">
              <b>学生视角预览</b><span>正文划词查词 · 2 道 FCE 理解题</span>
            </button>
          </div>
          <p class="reading-hint">维护 Non-Fiction 短文与课后理解题；在「计划表 → 编辑本周」中排入篇目后，学生端才会开放对应文章。</p>
        </div>
      </section>

      <!-- ================= 4d · FCE 听力微精听（40~90 秒片段拆坑） ================= -->
      <section class="gd-section">
        <header class="gd-section-head">
          <h2>FCE 听力微精听 <span class="skill-pill skill-listen">听</span></h2>
        </header>
        <div class="gd-subgroup">
          <h3>每日 1~2 分钟真题短切片 · 排课后对学生开放</h3>
          <div class="prep-cards">
            <button class="prep-card" data-go="microListenAdmin">
              <b>${mlCount}</b><span>段微切片 · 内容管理（试听 / 调秒 / 拆坑）</span>
            </button>
            <button class="prep-card" data-go="microListenAdmin?tab=recordings">
              <b>🎙️ 拆坑朗读记录</b><span>回听孩子朗读避坑解析与同义替换</span>
            </button>
            <button class="prep-card" data-go="microListen">
              <b>学生视角预览</b><span>盲听做题 · 原文拆坑与同义替换 · 1.0x 复听</span>
            </button>
          </div>
          <p class="reading-hint">每周在「计划表 → 编辑本周」排入 3~5 段微切片后，学生端自动开放；支持 0.85x/1.0x 变速、倒退 5 秒与原文双击查词。</p>
        </div>
      </section>

      <!-- ================= 4e · FCE 固定搭配与短语动词 ================= -->
      <section class="gd-section">
        <header class="gd-section-head">
          <h2>固定搭配与短语动词 <span class="skill-pill skill-write">写/词法</span></h2>
        </header>
        <div class="gd-subgroup">
          <h3>专攻 FCE UOE Part 1 / 2 / 4 高频动词搭配、介词与短语动词</h3>
          <div class="prep-cards">
            <button class="prep-card" data-go="uoeDrillAdmin?cat=collocation">
              <b>${colCount}</b><span>组搭配题 · 内容管理（增删改）</span>
            </button>
            <button class="prep-card" data-go="uoeDrill?cat=collocation">
              <b>学生视角预览</b><span>排除干扰项 · QA 口诀 · 错题 10 秒归因</span>
            </button>
          </div>
          <p class="reading-hint">在「计划表 → 编辑本周」排入对应题组后对学生开放，自动计入 5 大原子能力覆盖率。</p>
        </div>
      </section>

      <!-- ================= 4f · 词形变形高频微训练 ================= -->
      <section class="gd-section">
        <header class="gd-section-head">
          <h2>词形变形高频微训练 <span class="skill-pill skill-write">写/词法</span></h2>
        </header>
        <div class="gd-subgroup">
          <h3>专攻词根词缀、否定前缀（un-/im-/dis-/ir-）与单复数必查坑</h3>
          <div class="prep-cards">
            <button class="prep-card" data-go="uoeDrillAdmin?cat=wordform">
              <b>${wfCount}</b><span>组词形题 · 内容管理（增删改）</span>
            </button>
            <button class="prep-card" data-go="uoeDrill?cat=wordform">
              <b>学生视角预览</b><span>FCE Part 3 词根变形填空 · 错题归因</span>
            </button>
          </div>
          <p class="reading-hint">直接对应 FCE Use of English Part 3，高频强化词性判断、否定前缀与复数结尾。</p>
        </div>
      </section>

      <!-- ================= 4h · FCE 口写 · 思维表达（5 级爬坡 + 一题两练） ================= -->
      <section class="gd-section">
        <header class="gd-section-head">
          <h2>FCE 口写 · 思维表达 <span class="skill-pill skill-speak">说</span> <span class="skill-pill skill-write">写</span> <span class="prep-qbadge" data-qbadge="think" hidden></span></h2>
        </header>
        <div class="gd-subgroup">
          <h3>Lv.1→Lv.5 循序渐进 · 一题两练（口语录音 + 手写 OCR 录入）· 按孩子定向开放</h3>
          <div class="prep-cards">
            <button class="prep-card" data-go="thinkAdmin">
              <b>${thinkCount}</b><span>道 5 级阶梯题 · 按孩子开放与题库管理</span>
            </button>
            <button class="prep-card" data-go="thinkAdmin?tab=grade">
              <b>📝 批改与诊断</b><span>听录音 · 看 OCR 作文 · 思维/表达双维打分</span>
            </button>
            <button class="prep-card" data-go="fceThink">
              <b>学生视角预览</b><span>三档渐进脚手架 · 模拟口语 + OCR 录入</span>
            </button>
          </div>
          <p class="reading-hint">先在「按孩子开放与题库管理」勾选学生并设定最高开放档位（建议 Lv.1–Lv.2 起步）；孩子提交的录音与作文待批队列会直接列在下方。</p>
        </div>
        <div class="prep-queue" data-q="think"><p class="muted">加载中…</p></div>
      </section>

      <!-- ================= 4g · 做题 SOP 与 5 大原子能力审计 ================= -->
      <section class="gd-section">
        <header class="gd-section-head">
          <h2>做题 SOP 体检与覆盖率审计</h2>
        </header>
        <div class="gd-subgroup">
          <h3>每 2~4 周自动盘点 5 大原子能力覆盖缺口与 3 类错题断点</h3>
          <div class="prep-cards">
            <button class="prep-card" data-go="sopAudit">
              <b>SOP 体检看板</b><span>5 大能力错题占比预警 · 流程/盲区/陷阱三类断点</span>
            </button>
            <button class="prep-card" data-go="feedback">
              <b>本周批改反馈流</b><span>瀑布流汇总本周全部评语与打分</span>
            </button>
          </div>
          <p class="reading-hint">自动聚合 FCE 真题、Non-Fiction、听力微精听与语用微操数据，哪项错题超 30% 或零覆盖自动提示打补丁。</p>
        </div>
      </section>

      <!-- ================= 4 · 视频学习（清单 · 复述成绩 · 学生进度 + 待批复述队列） ================= -->
      <section class="gd-section">
        <header class="gd-section-head">
          <h2>视频学习 <span class="skill-pill skill-listen">听</span> <span class="skill-pill skill-speak">说</span> <span class="prep-qbadge" data-qbadge="video" hidden></span></h2>
        </header>
        <div class="gd-subgroup">
          <h3>🎞 看视频 + 复述</h3>
          <div class="prep-cards">
            <button class="prep-card" data-go="videoAdmin">
              <b>视频管理</b><span>清单 · 生僻词 · 提示 · 上下架</span>
            </button>
            <button class="prep-card" data-go="videoReview">
              <b>📝 复述成绩与批改</b><span>历次录音 · 打分改分 · 评语记录</span>
            </button>
            <button class="prep-card" data-go="videoAdmin?tab=progress">
              <b>📊 学生视频进度</b><span>本周安排 · 最高分 · 完成情况</span>
            </button>
          </div>
          <p class="reading-hint">维护学生「视频学习」Tab 的视频清单（新增/编辑/上下架）；点击「复述成绩与批改」或「学生视频进度」可查看各生得分与评语，待批复述也会列在下方队列。</p>
        </div>
        <div class="prep-queue" data-q="retell"><p class="muted">加载中…</p></div>
      </section>

      <!-- ================= 4b · NCE2 听力跟读（课程预览 · 成绩记录 + 待批听力队列） ================= -->
      <section class="gd-section">
        <header class="gd-section-head">
          <h2>听力跟读（NCE2） <span class="skill-pill skill-listen">听</span> <span class="skill-pill skill-speak">说</span> <span class="prep-qbadge" data-qbadge="nce2" hidden></span></h2>
        </header>
        <div class="gd-subgroup">
          <h3>📻 新概念二 · 96 课精听 + 跟读</h3>
          <div class="prep-cards">
            <button class="prep-card" data-go="nce2">
              <b>96 课</b><span>听力跟读 · 学生视角预览</span>
            </button>
            <button class="prep-card" data-go="nce2Review">
              <b>📝 听力成绩与批改</b><span>跟读成绩 · 录音回放 · 精听打卡记录</span>
            </button>
          </div>
          <p class="reading-hint">点击「听力成绩与批改」查看全部学生或单生的跟读打分、过关情况与精听打卡记录；待批跟读可直接在下方队列完成，点「96 课」打开学生视角预览。</p>
        </div>
        <div class="prep-queue" data-q="nce2"><p class="muted">加载中…</p></div>
      </section>

      <!-- ================= 5 · FCE 听说读写（真题听力 + 待批作文队列） ================= -->
      <section class="gd-section">
        <header class="gd-section-head">
          <h2>FCE 真题 <span class="skill-pill skill-listen">听</span> <span class="skill-pill skill-read">读</span> <span class="skill-pill skill-write">写</span> <span class="prep-qbadge" data-qbadge="fce" hidden></span></h2>
        </header>
        <div class="gd-subgroup">
          <h3>🧬 真题与知识</h3>
          <div class="prep-cards">
            <button class="prep-card" data-go="fcePapers">
              <b>${fceTotal}</b><span>FCE 真题（4 Test）</span>
            </button>
            <button class="prep-card" data-go="fceListen">
              <b>🎧 16 段</b><span>FCE 听力播放台</span>
            </button>
          </div>
          <p class="reading-hint">真题库查看四套试卷与练习明细；听力播放台带频谱进度条（平坦段=空白时间）；学生作文提交的批改在本区下方队列。</p>
        </div>
        <div class="prep-queue" data-q="essay"><p class="muted">加载中…</p></div>
      </section>

      <!-- ================= 6 · 微练习（每日3题 + 提升档素材 + 完成度） ================= -->
      <section class="gd-section">
        <header class="gd-section-head">
          <h2>微练习 <span class="skill-pill skill-write">写/词法</span></h2>
        </header>
        <div class="gd-subgroup">
          <h3>📝 题库 · 句型 · 完成度</h3>
          <div class="prep-cards">
            <button class="prep-card" data-go="microAdmin">
              <b>题库管理</b><span>审核 · 正确率 · 手动加题</span>
            </button>
            <button class="prep-card" data-go="microProgress">
              <b>学生完成度</b><span>按学生汇总 · 逐天明细</span>
            </button>
            <button class="prep-card" data-go="microPatterns">
              <b>句型素材</b><span>复述原句 · 编辑 · 删除</span>
            </button>
          </div>
          <p class="reading-hint">学生每天自动抽 3 题（错题重练/变形/时态等）；句型素材是提升档「句型复述」的原句库；学生端「微练习」Tab 里可回看做题记录与提升回顾。</p>
        </div>
      </section>

      <!-- ================= 7 · 专题学习（错题歼灭手册等自学专题） ================= -->
      <section class="gd-section">
        <header class="gd-section-head">
          <h2>专题学习 <span class="skill-pill skill-write">写/词法</span></h2>
        </header>
        <div class="gd-subgroup">
          <h3>🎯 自学专题手册</h3>
          <div class="prep-cards">
            <button class="prep-card" data-go="topicsAdmin">
              <b>制作 / 管理</b><span>JSON 导入 · 上架 · 开放学生</span>
            </button>
            <button class="prep-card" data-go="topics">
              <b>${topicCount}</b><span>已上架专题 · 预览与学生进度</span>
            </button>
          </div>
          <p class="reading-hint">专题是结构化内容：子知识点{讲解+错题回顾+泛化题}，题目引用题库或自含；制作后上架、配置给特定学生；学生在学生版「专题学习」自学并标记进度。</p>
        </div>
      </section>

      <!-- ================= 8 · 泛读馆（整体收进备课中心） ================= -->
      <section class="gd-section">
        <header class="gd-section-head">
          <h2>泛读馆 <span class="skill-pill skill-read">读</span></h2>
        </header>
        <div class="gd-subgroup">
          <h3>📖 书架与管理</h3>
          <div class="prep-cards">
            <button class="prep-card" data-go="library">
              <b>${libCount}</b><span>书架 · 上传与管理</span>
            </button>
            <button class="prep-card" data-go="librarySettings">
              <b>全馆设置</b><span>学生主题 · 书籍解锁</span>
            </button>
          </div>
          <p class="reading-hint">书架里上传 epub、点开书籍进入阅读器；学生侧的「泛读馆」Tab 不变。</p>
        </div>
      </section>

      <!-- ================= 9 · 学情与日志（独立批改页两个子 Tab） ================= -->
      <section class="gd-section">
        <header class="gd-section-head">
          <h2>📊 学情与日志</h2>
        </header>
        <div class="gd-subgroup">
          <h3>📈 全量数据（独立页）</h3>
          <div class="prep-cards">
            <button class="prep-card" data-go="grading?tab=analytics">
              <b>📊 学情分析</b><span>趋势 · 专注 · AI 周报</span>
            </button>
            <button class="prep-card" data-go="grading?tab=log">
              <b>📚 学习日志</b><span>打卡记录 · 学习明细</span>
            </button>
          </div>
          <p class="reading-hint">跨学科的长期趋势与全量日志在独立页查看，这里只放入口；日常待批在上方各学科分区完成。以前的精读录音还在学习日志里，课表不再排新的精读。</p>
        </div>
        <div class="prep-queue" data-q="recentGraded"><p class="muted">加载中…</p></div>
      </section>
    </div>
  `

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

  const sel = el.querySelector('#pp-user')
  if (sel) {
    sel.addEventListener('change', (e) => {
      qstate.student = e.target.value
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
      ${vocabCalendarHtml(summary, { title: `📅 ${student} 近两周背词与复习`, compact: true })}
      <div class="chip-row" style="margin-top:8px">
        <button type="button" class="chip" data-cq-user="${escapeHtml(student)}">✅ 查看已攻克题本 ›</button>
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

  /** 懒挂载/重挂各学科待批队列。学生切换时整体重挂；动态 import 失败给出可见错误。 */
  function remountQueues() {
    for (const fn of unmounts.splice(0)) { try { fn() } catch { /* 忽略旧队列清理失败 */ } }
    const hosts = [...el.querySelectorAll('.prep-queue[data-q]')]
    hosts.forEach((host) => { host.innerHTML = '<p class="muted">加载中…</p>' })
    const seq = ++mountSeq
    const hostOf = (q) => el.querySelector(`.prep-queue[data-q="${q}"]`)
    // 分区头待批角标：队列 onCount(n) 驱动，n=0 隐藏
    const setBadge = (key, n) => {
      const b = el.querySelector(`.prep-qbadge[data-qbadge="${key}"]`)
      if (!b) return
      b.textContent = `待批 ${n}`
      b.hidden = !n
    }
    // 与批改中心 go() 同映射：队列内「去批改」跳独立批改页（sessionStorage 联动自动展开对应视图）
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
      if (seq !== mountSeq) return // 学生已再次切换，本轮作废
      const base = { state: qstate, snapshots, go }
      // 单个队列挂载失败只标记自己的宿主，不连坐其它队列；
      // 异步挂载（返回 Promise）reject 时同样落到宿主上。
      const mountOne = (q, fn) => {
        const host = hostOf(q)
        if (!host) return
        const fail = (e) => { host.innerHTML = `<p class="muted">队列加载失败：${escapeHtml(e.message)}</p>` }
        try {
          const r = fn(host)
          if (typeof r === 'function') unmounts.push(r)
          else if (r && typeof r.catch === 'function') r.catch(fail)
        } catch (e) { fail(e) }
      }
      mountOne('retell', (h) =>
        queues.mountRetellQueue(h, { ...base, onCount: (n) => setBadge('video', n) }))
      mountOne('essay', (h) =>
        queues.mountEssayQueue(h, { ...base, onCount: (n) => setBadge('fce', n) }))
      mountOne('nce2', (h) =>
        queues.mountNce2Queue(h, { ...base, onCount: (n) => setBadge('nce2', n) }))
      // 最近已批（录音/复述/作文 前3条）：非待办，不驱动待批角标
      mountOne('recentGraded', (h) =>
        queues.mountRecentGraded(h, { ...base, onCount: () => {} }))
    }).catch((e) => {
      if (seq !== mountSeq) return
      hosts.forEach((host) => {
        host.innerHTML = `<p class="muted">队列加载失败：${escapeHtml(e.message)}</p>`
      })
    })
    // FCE 口写 · 思维表达待批队列（独立按需加载，不连坐旧队列）
    const thinkHost = hostOf('think')
    if (thinkHost) {
      import('./fceThinkAdmin.js').then(({ mountThinkGradeQueue }) => {
        if (seq !== mountSeq) return
        return mountThinkGradeQueue(thinkHost, {
          student: qstate.student,
          pendingOnly: true,
          onCount: (n) => setBadge('think', n),
        })
      }).catch((e) => {
        if (seq !== mountSeq) return
        thinkHost.innerHTML = `<p class="muted">队列加载失败：${escapeHtml(e.message)}</p>`
      })
    }
  }
}
