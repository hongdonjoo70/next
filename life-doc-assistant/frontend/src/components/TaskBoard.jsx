import { useSelector } from 'react-redux'
import { groupTasks, progress } from '../utils/display'
import TaskItem from './TaskItem'

// 할 일 관리 (3-1차)
// - 왼쪽 서류함에서 선택한 서류의 할 일만 보여 줌
// - 서류 준비 / 신청 / 납부 / 결과 확인 / 기타 단계로 묶고, 진행률을 표시
// - 체크·해제·저장은 기존 기능(toggleTask) 그대로 사용, 전체 할 일 API(/api/tasks)도 그대로 유지
export default function TaskBoard() {
  const doc = useSelector((s) => s.app.selected)
  const selectingId = useSelector((s) => s.app.selectingId)

  if (!doc) {
    return (
      <div className="rounded-xl border border-dashed border-slate-300 p-10 text-center text-sm text-slate-400">
        {selectingId != null ? '서류를 불러오는 중이에요…' : '왼쪽 서류함에서 서류를 선택하면 그 서류의 할 일이 여기에 나와요.'}
      </div>
    )
  }

  const tasks = Array.isArray(doc.tasks) ? doc.tasks : []
  const p = progress(tasks)
  const title = doc.analysis?.title || doc.analysis?.doc_type || '문서'

  return (
    <div className="space-y-4">
      <section className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
        <div className="flex items-center justify-between gap-2">
          <h3 className="text-sm font-semibold text-slate-700">{title}</h3>
          {p.allDone && (
            <span className="rounded-full bg-emerald-100 px-2 py-0.5 text-xs font-semibold text-emerald-700">처리 완료</span>
          )}
        </div>
        <p className="mt-1 text-xs text-slate-500">
          할 일 {p.done}/{p.total} 완료{p.total > 0 ? ` (${p.percent}%)` : ''}
        </p>
        <div className="mt-2 h-2 rounded-full bg-slate-100">
          <div className="h-2 rounded-full bg-emerald-500" style={{ width: `${p.percent}%` }} />
        </div>
        {/* 체크는 사용자가 남긴 기록일 뿐, 기관이 실제로 확인한 것이 아님을 알림 */}
        <p className="mt-2 text-xs text-slate-400">
          체크는 내가 남긴 기록이에요. 기관에서 납부·접수를 확인한 것은 아니에요.
        </p>
      </section>

      {tasks.length === 0 && <p className="text-sm text-slate-400">이 서류에는 할 일이 없어요.</p>}

      {groupTasks(tasks).map((g) => (
        <section key={g.id}>
          <h4 className="mb-2 text-sm font-semibold text-slate-700">
            {g.label} ({g.tasks.filter((t) => t.done).length}/{g.tasks.length})
          </h4>
          <ul className="space-y-2">
            {g.tasks.map((t) => (
              <TaskItem key={t.id} task={t} />
            ))}
          </ul>
        </section>
      ))}
    </div>
  )
}
