import { useEffect } from 'react'
import { useDispatch, useSelector } from 'react-redux'
import { clearError, fetchDocuments, fetchTasks, restoreSelection, setView } from './store/appSlice'
import UploadPanel from './components/UploadPanel'
import DocumentList from './components/DocumentList'
import AnalysisView from './components/AnalysisView'
import TaskBoard from './components/TaskBoard'

export default function App() {
  const dispatch = useDispatch()
  const { view, error, uploading } = useSelector((s) => s.app)

  useEffect(() => {
    // 서류함을 먼저 불러온 뒤, 새로고침 전에 보던 서류가 아직 있으면 다시 열기
    dispatch(fetchDocuments())
      .unwrap()
      .then(() => dispatch(restoreSelection()))
      .catch(() => {})
    dispatch(fetchTasks())
  }, [dispatch])

  const tab = (id, label) => (
    <button
      type="button"
      onClick={() => dispatch(setView(id))}
      className={`rounded-lg px-3 py-1.5 text-sm font-medium ${
        view === id ? 'bg-blue-600 text-white' : 'bg-white text-slate-600 hover:bg-slate-100'
      }`}
    >
      {label}
    </button>
  )

  return (
    <div className="mx-auto max-w-6xl px-4 py-6">
      <header className="mb-6">
        <h1 className="text-xl font-bold">📄 생활 서류 처리 비서</h1>
        <p className="text-sm text-slate-500">서류를 올리면 기한, 필요 서류, 해야 할 일을 정리해 드려요.</p>
      </header>

      {error && (
        <div className="mb-4 flex items-center justify-between rounded-lg bg-red-50 p-3 text-sm text-red-700">
          <span>{error}</span>
          <button type="button" onClick={() => dispatch(clearError())} className="text-xs underline">
            닫기
          </button>
        </div>
      )}

      <div className="grid gap-6 md:grid-cols-[320px_1fr]">
        <aside className="space-y-4">
          <UploadPanel />
          <DocumentList />
        </aside>
        <main>
          <div className="mb-4 flex gap-2">
            {tab('analysis', '분석 결과')}
            {/* 선택한 서류의 할 일을 단계별로 관리하는 탭 (분석 결과와 역할 분리) */}
            {tab('tasks', '할 일 관리')}
            {uploading && <span className="self-center text-sm text-slate-500">분석 중…</span>}
          </div>
          {view === 'analysis' ? <AnalysisView /> : <TaskBoard />}
        </main>
      </div>

      <footer className="mt-8 text-center text-xs text-slate-400">
        법률·세무 자문이 아닌 참고용 정보입니다. 중요한 날짜와 금액은 원문과 발신 기관에서 확인하세요.
      </footer>
    </div>
  )
}
