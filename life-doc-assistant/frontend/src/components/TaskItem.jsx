import { useDispatch } from 'react-redux'
import { toggleTask } from '../store/appSlice'
import { displayTitle } from '../utils/display'
import DdayBadge from './DdayBadge'

// 할 일 한 줄 (3-1차): 해야 할 일과 진행 상황에 집중하도록 간결하게 표시
// - 원문 근거(evidence)는 화면에 반복해서 보여 주지 않음 (데이터와 원문 검증은 그대로 유지,
//   원문은 '분석 결과 > 원본 서류 확인'에서 볼 수 있음)
export default function TaskItem({ task, showDocument = false }) {
  const dispatch = useDispatch()
  return (
    <li className="flex items-start gap-3 rounded-lg border border-slate-200 bg-white p-3">
      <input
        type="checkbox"
        checked={task.done}
        onChange={(e) => dispatch(toggleTask({ id: task.id, done: e.target.checked }))}
        className="mt-1 h-4 w-4"
      />
      <div className="min-w-0 flex-1">
        {/* '(기한 확인 필요)'는 아래 배지로 보여 주므로 제목에서는 뺌 (저장된 제목은 그대로) */}
        <div className={`text-sm ${task.done ? 'text-slate-400 line-through' : 'text-slate-800'}`}>
          {displayTitle(task.title)}
        </div>
        <div className="mt-1 flex flex-wrap items-center gap-2 text-xs text-slate-500">
          {task.due_date && <span>기한 {task.due_date}</span>}
          {/* 완료한 할 일은 D-Day를 숨김 (체크를 해제하면 다시 보임)
              문구는 분석 결과의 기한 배지와 같은 '할 일 완료'로 통일 (기관 처리 완료를 뜻하지 않음 → 할 일 관리 상단 안내) */}
          {task.done ? (
            <span className="text-emerald-600">할 일 완료</span>
          ) : (
            <DdayBadge days={task.days_left} state={task.due_state} />
          )}
          {showDocument && <span className="truncate">· {task.doc_type}</span>}
          {/* 원문에서 확인되지 않은 할 일만 안내 (정상 검증된 할 일은 표시하지 않음) */}
          {!task.verified && task.evidence !== undefined && <span className="text-amber-600">원문 확인 필요</span>}
        </div>
      </div>
    </li>
  )
}
