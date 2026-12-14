import { useDispatch, useSelector } from 'react-redux'
import { removeDocument, selectDocument } from '../store/appSlice'
import DdayBadge from './DdayBadge'

export default function DocumentList() {
  const dispatch = useDispatch()
  const documents = useSelector((s) => s.app.documents)
  const selectedId = useSelector((s) => s.app.selected?.id)

  return (
    <section className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
      <h2 className="mb-3 text-sm font-semibold text-slate-700">내 서류함 ({documents.length})</h2>
      {documents.length === 0 && <p className="text-sm text-slate-400">아직 올린 서류가 없어요.</p>}
      <ul className="space-y-2">
        {documents.map((d) => {
          // 할 일이 1개 이상이고 모두 끝났을 때만 '처리 완료' (할 일이 없는 서류는 자동 완료로 보지 않음)
          const allDone = d.task_count > 0 && d.done_count === d.task_count
          return (
          <li
            key={d.id}
            className={`rounded-lg border p-3 text-sm ${
              d.id === selectedId ? 'border-blue-400 bg-blue-50' : 'border-slate-200'
            }`}
          >
            <button type="button" className="w-full text-left" onClick={() => dispatch(selectDocument(d.id))}>
              <div className="flex items-center justify-between gap-2">
                {/* 서류 제목: 원문에서 찾은 제목, 없으면(예전 데이터 등) 문서 종류 */}
                <span className="min-w-0 truncate font-medium">{d.title || d.doc_type || '문서'}</span>
                {/* 오른쪽 위 배지 (D-Day는 여기 한 곳에만 표시)
                    - 할 일을 모두 체크: '처리 완료' (D-Day 숨김, 체크를 풀면 서류함을 다시 불러와 D-Day 복원)
                    - 그 밖: 남은 할 일 중 가장 급한 '확정된' 기한 상태 (확정 못한 날짜만 남으면 '기한 확인 필요') */}
                {allDone ? (
                  <span className="shrink-0 rounded-full bg-emerald-100 px-2 py-0.5 text-xs font-semibold text-emerald-700">처리 완료</span>
                ) : (
                  <DdayBadge days={d.next_due_days_left} state={d.next_due_state} />
                )}
              </div>
              <div className="mt-1 truncate text-xs text-slate-500">
                {d.title && d.doc_type ? `${d.doc_type} · ` : ''}
                {d.filename}
              </div>
              <div className="mt-1 text-xs text-slate-500">
                {allDone ? '모든 할 일을 체크했어요' : `할 일 ${d.done_count}/${d.task_count} 완료`}
              </div>
              {/* 서류 자체의 공식 마감일: 날짜만 표시 (D-Day는 위 배지에만 있으므로 중복 표시하지 않음)
                  - 서버가 확인이 필요 없는 '마감' 날짜만 보내므로 불확실한 날짜는 여기에 나오지 않음
                  - 할 일을 모두 체크해도 원래 날짜는 '기존 마감일'로 계속 보여 줌 */}
              {d.doc_due && (
                <div className="mt-1 text-xs text-slate-500">
                  {allDone ? '기존 마감일' : '서류 마감'}: {d.doc_due}
                  {typeof d.doc_due_time === 'string' && d.doc_due_time ? ` ${d.doc_due_time}` : ''}
                </div>
              )}
            </button>
            <button
              type="button"
              className="mt-2 text-xs text-slate-400 hover:text-red-600"
              onClick={() => window.confirm('이 서류와 할 일을 삭제할까요?') && dispatch(removeDocument(d.id))}
            >
              삭제
            </button>
          </li>
          )
        })}
      </ul>
    </section>
  )
}
