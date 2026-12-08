import { routeSegs } from './dom.js'
import { mountCourses } from '../views/courses.js'
import { mountRecite } from '../views/recite.js'
import { mountTaxonomy } from '../views/taxonomy.js'
import { mountExams } from '../views/exams.js'
import { mountFcePapers } from '../views/fcePapers.js'
import { mountFceListen } from '../views/fceListen.js'
import { mountTimetable } from '../views/timetable.js'
import { mountConquered } from '../views/conquered.js'
import { mountLibraryShelf } from '../views/library/shelf.js'
import { mountLibraryReader } from '../views/library/reader.js'
import { mountLibrarySettings } from '../views/library/settings.js'
import { mountGrading } from '../views/grading.js'
import { mountPrep } from '../views/prep.js'
import { mountPlan } from '../views/plan.js'
import { mountStudents } from '../views/students.js'
import { mountPaperAdmin } from '../views/paperAdmin.js'
import { mountVocabLevel } from '../views/vocabLevel.js'
import { mountConfig } from '../views/config.js'
import { mountVocabExam } from '../views/vocabExam.js'

/** 按路由挂视图。教师壳 / 学生壳共用这一处，页签各自维护。 */
export function mountView(route, container, { role, state, ctx, pointsById }) {
  if (route === 'grading') return mountGrading(container)
  if (route === 'prep') return mountPrep(container, ctx)
  if (route === 'plan') return mountPlan(container)
  if (route === 'courses') {
    return mountCourses(container, { lectures: state.lectures, openLecture: ctx.openLecture })
  }
  // 词汇表走 Promise（启动时后台预取，见 main.js bootstrap）：recite 页自行 await
  if (route === 'recite') return mountRecite(container, { vocabPromise: state.vocabPromise, role })
  if (route === 'timetable') return mountTimetable(container)
  if (route === 'leaderboard') {
    return import('../views/leaderboard.js').then(({ mountLeaderboard }) =>
      mountLeaderboard(container, { role }))
  }
  if (route === 'nonfiction') {
    return import('../views/nonfiction.js').then(({ mountNonfiction }) =>
      mountNonfiction(container, { role }))
  }
  if (route === 'nonfictionAdmin') {
    return import('../views/nonfictionAdmin.js').then(({ mountNonfictionAdmin }) =>
      mountNonfictionAdmin(container))
  }
  if (route === 'microListen') {
    return import('../views/fceMicroListen.js').then(({ mountFceMicroListen }) =>
      mountFceMicroListen(container, { role }))
  }
  if (route === 'microListenAdmin') {
    return import('../views/fceMicroListenAdmin.js').then(({ mountFceMicroListenAdmin }) =>
      mountFceMicroListenAdmin(container))
  }
  if (route === 'uoeDrill') {
    const cat = new URLSearchParams(location.hash.split('?')[1] || '').get('cat') || 'all'
    return import('../views/uoeDrill.js').then(({ mountUoeDrill }) =>
      mountUoeDrill(container, { role, defaultCategory: cat }))
  }
  if (route === 'uoeDrillAdmin') {
    const cat = new URLSearchParams(location.hash.split('?')[1] || '').get('cat') || 'all'
    return import('../views/uoeDrillAdmin.js').then(({ mountUoeDrillAdmin }) =>
      mountUoeDrillAdmin(container, { defaultCategory: cat }))
  }
  if (route === 'fceThink') {
    return import('../views/fceThink.js').then(({ mountFceThink }) =>
      mountFceThink(container, { role }))
  }
  if (route === 'thinkAdmin') {
    return import('../views/fceThinkAdmin.js').then(({ mountFceThinkAdmin }) =>
      mountFceThinkAdmin(container))
  }
  if (route === 'sopAudit') {
    return import('../views/sopAudit.js').then(({ mountSopAudit }) =>
      mountSopAudit(container))
  }
  if (route === 'feedback') {
    return import('../views/feedback.js').then(({ mountFeedback }) =>
      mountFeedback(container, { role }))
  }
  if (route === 'conquered') return mountConquered(container, { role })
  if (route === 'topics') {
    return import('../views/topics.js').then(({ mountTopics }) =>
      mountTopics(container, { role }))
  }
  if (route === 'topicsAdmin') {
    return import('../views/topicsAdmin.js').then(({ mountTopicsAdmin }) =>
      mountTopicsAdmin(container))
  }
  // 微练习：学生答题页（课程表入口卡进）+ 教师题库管理
  if (route === 'micro') {
    return import('../views/micro.js').then(({ mountMicro }) =>
      mountMicro(container, { role }))
  }
  if (route === 'microAdmin') {
    return import('../views/microAdmin.js').then(({ mountMicroAdmin }) =>
      mountMicroAdmin(container, { role }))
  }
  // 微练习完成度（教师）：按学生汇总 + 逐天明细
  if (route === 'microProgress') {
    return import('../views/microProgress.js').then(({ mountMicroProgress }) =>
      mountMicroProgress(container))
  }
  // 句型素材管理（教师）：清单 / 编辑 / 删除 / 新增
  if (route === 'microPatterns') {
    return import('../views/microPatterns.js').then(({ mountMicroPatterns }) =>
      mountMicroPatterns(container))
  }
  if (route === 'config') return mountConfig(container)
  if (route === 'taxonomy') {
    return mountTaxonomy(container, { pointsById, openKp: ctx.openKp })
  }
  if (route === 'fcePapers') return mountFcePapers(container, { role })
  if (route === 'fceListen') return mountFceListen(container)
  if (route === 'videoAdmin') {
    return import('../views/videoAdmin.js').then(({ mountVideoAdmin }) =>
      mountVideoAdmin(container))
  }
  if (route === 'videoReview') {
    return import('../views/videoReview.js').then(({ mountVideoReview }) =>
      mountVideoReview(container))
  }
  if (route === 'nce2Review') {
    return import('../views/nce2Review.js').then(({ mountNce2Review }) =>
      mountNce2Review(container))
  }
  if (route === 'videoStudy') {
    return import('../views/videoStudy.js').then(({ mountVideoStudy }) =>
      mountVideoStudy(container, { role }))
  }
  // NCE2 听力跟读（学生任务制页；教师打开为只读预览）
  if (route === 'nce2') {
    return import('../views/nce2Study.js').then(({ mountNce2Study }) =>
      mountNce2Study(container, { role }))
  }
  if (route === 'library') return mountLibraryShelf(container, { role })
  if (route === 'libraryReader') {
    return mountLibraryReader(container, { role, bookId: Number(routeSegs()[1]) })
  }
  if (route === 'librarySettings') return mountLibrarySettings(container)
  if (route === 'vocabLevel') {
    const raw = routeSegs()[1]
    const lv = raw != null && raw !== '' && Number.isFinite(Number(raw)) ? Number(raw) : null
    return mountVocabLevel(container, { level: lv })
  }
  if (route === 'paperAdmin') return mountPaperAdmin(container)
  if (route === 'students') return mountStudents(container)
  if (route === 'vocabExam') return mountVocabExam(container)
  if (route === 'exams') return mountExams(container, { lectures: state.lectures })
  return undefined
}
