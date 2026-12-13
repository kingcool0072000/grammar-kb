import { routeSegs } from './dom.js'
import { mountTimetable } from '../views/timetable.js'

/**
 * 按路由动态按需挂载视图（仅保留学生默认首页 timetable 静态首屏，其余按需懒加载，
 * 彻底剥离 epubjs 与教师重型后台视图出首屏主包）。
 */
export function mountView(route, container, { role, state, ctx, pointsById }) {
  if (route === 'timetable') return mountTimetable(container)

  if (route === 'grading') {
    return import('../views/grading.js').then(({ mountGrading }) => mountGrading(container))
  }
  if (route === 'prep') {
    return import('../views/prep.js').then(({ mountPrep }) => mountPrep(container, ctx))
  }
  if (route === 'plan') {
    return import('../views/plan.js').then(({ mountPlan }) => mountPlan(container))
  }
  if (route === 'courses') {
    return import('../views/courses.js').then(({ mountCourses }) =>
      mountCourses(container, { lectures: state.lectures, openLecture: ctx.openLecture }))
  }
  if (route === 'recite') {
    return import('../views/recite.js').then(({ mountRecite }) =>
      mountRecite(container, { vocabPromise: state.vocabPromise, role }))
  }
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
  if (route === 'conquered') {
    return import('../views/conquered.js').then(({ mountConquered }) =>
      mountConquered(container, { role }))
  }
  if (route === 'topics') {
    return import('../views/topics.js').then(({ mountTopics }) =>
      mountTopics(container, { role }))
  }
  if (route === 'topicsAdmin') {
    return import('../views/topicsAdmin.js').then(({ mountTopicsAdmin }) =>
      mountTopicsAdmin(container))
  }
  if (route === 'micro') {
    return import('../views/micro.js').then(({ mountMicro }) =>
      mountMicro(container, { role }))
  }
  if (route === 'microAdmin') {
    return import('../views/microAdmin.js').then(({ mountMicroAdmin }) =>
      mountMicroAdmin(container, { role }))
  }
  if (route === 'microProgress') {
    return import('../views/microProgress.js').then(({ mountMicroProgress }) =>
      mountMicroProgress(container))
  }
  if (route === 'microPatterns') {
    return import('../views/microPatterns.js').then(({ mountMicroPatterns }) =>
      mountMicroPatterns(container))
  }
  if (route === 'config') {
    return import('../views/config.js').then(({ mountConfig }) => mountConfig(container))
  }
  if (route === 'taxonomy') {
    return import('../views/taxonomy.js').then(({ mountTaxonomy }) =>
      mountTaxonomy(container, { pointsById, openKp: ctx.openKp }))
  }
  if (route === 'fcePapers') {
    return import('../views/fcePapers.js').then(({ mountFcePapers }) =>
      mountFcePapers(container, { role }))
  }
  if (route === 'fceListen') {
    return import('../views/fceListen.js').then(({ mountFceListen }) =>
      mountFceListen(container))
  }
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
  if (route === 'nce2') {
    return import('../views/nce2Study.js').then(({ mountNce2Study }) =>
      mountNce2Study(container, { role }))
  }
  if (route === 'library') {
    return import('../views/library/shelf.js').then(({ mountLibraryShelf }) =>
      mountLibraryShelf(container, { role }))
  }
  if (route === 'libraryReader') {
    return import('../views/library/reader.js').then(({ mountLibraryReader }) =>
      mountLibraryReader(container, { role, bookId: Number(routeSegs()[1]) }))
  }
  if (route === 'librarySettings') {
    return import('../views/library/settings.js').then(({ mountLibrarySettings }) =>
      mountLibrarySettings(container))
  }
  if (route === 'vocabLevel') {
    const raw = routeSegs()[1]
    const lv = raw != null && raw !== '' && Number.isFinite(Number(raw)) ? Number(raw) : null
    return import('../views/vocabLevel.js').then(({ mountVocabLevel }) =>
      mountVocabLevel(container, { level: lv }))
  }
  if (route === 'paperAdmin') {
    return import('../views/paperAdmin.js').then(({ mountPaperAdmin }) =>
      mountPaperAdmin(container))
  }
  if (route === 'students') {
    return import('../views/students.js').then(({ mountStudents }) =>
      mountStudents(container))
  }
  if (route === 'vocabExam') {
    return import('../views/vocabExam.js').then(({ mountVocabExam }) =>
      mountVocabExam(container))
  }
  if (route === 'exams') {
    return import('../views/exams.js').then(({ mountExams }) =>
      mountExams(container, { lectures: state.lectures }))
  }
  return undefined
}
