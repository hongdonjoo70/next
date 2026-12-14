import { useRef, useState } from 'react'
import { useDispatch, useSelector } from 'react-redux'
import { uploadDocument } from '../store/appSlice'

export default function UploadPanel() {
  const dispatch = useDispatch()
  const uploading = useSelector((s) => s.app.uploading)
  const [text, setText] = useState('')
  const fileRef = useRef(null)

  const onFile = (e) => {
    const file = e.target.files?.[0]
    if (file) dispatch(uploadDocument({ file }))
    e.target.value = ''
  }

  const onSubmitText = () => {
    if (!text.trim()) return
    dispatch(uploadDocument({ text })).unwrap().then(() => setText('')).catch(() => {})
  }

  return (
    <section className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
      <h2 className="mb-3 text-sm font-semibold text-slate-700">서류 올리기</h2>
      <input ref={fileRef} type="file" accept=".pdf,.txt" className="hidden" onChange={onFile} />
      <button
        type="button"
        disabled={uploading}
        onClick={() => fileRef.current?.click()}
        className="w-full rounded-lg border-2 border-dashed border-slate-300 px-3 py-5 text-sm text-slate-600 hover:border-blue-400 hover:text-blue-600 disabled:opacity-50"
      >
        PDF / 텍스트 파일 선택
      </button>
      <div className="my-3 text-center text-xs text-slate-400">또는 내용 붙여넣기</div>
      <textarea
        value={text}
        onChange={(e) => setText(e.target.value)}
        rows={6}
        placeholder="안내문, 고지서, 계약서 내용을 붙여넣으세요"
        className="w-full resize-y rounded-lg border border-slate-300 p-2 text-sm focus:border-blue-500 focus:outline-none"
      />
      <button
        type="button"
        disabled={uploading || !text.trim()}
        onClick={onSubmitText}
        className="mt-2 w-full rounded-lg bg-blue-600 px-3 py-2 text-sm font-semibold text-white hover:bg-blue-700 disabled:bg-slate-300"
      >
        {uploading ? '분석 중…' : '분석하기'}
      </button>
    </section>
  )
}
