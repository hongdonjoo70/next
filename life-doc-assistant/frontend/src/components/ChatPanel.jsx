import { useEffect, useRef, useState } from 'react'
import { useDispatch, useSelector } from 'react-redux'
import { clearChat, fetchMessages, sendChat } from '../store/appSlice'

const SUGGESTIONS = ['이 서류에서 제일 급한 게 뭐야?', '이의신청은 어떻게 해?', '준비해야 할 서류 알려줘']

function Message({ m }) {
  const mine = m.role === 'user'
  return (
    <div className={`flex ${mine ? 'justify-end' : 'justify-start'}`}>
      <div
        className={`max-w-[85%] whitespace-pre-wrap rounded-2xl px-3 py-2 text-sm ${
          mine ? 'bg-blue-600 text-white' : 'bg-slate-100 text-slate-800'
        }`}
      >
        {m.content}
        {m.actions?.length > 0 && (
          <div className="mt-2 flex flex-wrap gap-1">
            {m.actions.map((a, i) => (
              <span
                key={i}
                className={`rounded-full px-2 py-0.5 text-xs ${
                  a.ok ? 'bg-emerald-100 text-emerald-700' : 'bg-red-100 text-red-700'
                }`}
              >
                {a.ok ? '✓' : '✗'} {a.label}
                {a.detail ? `: ${a.detail}` : ''}
              </span>
            ))}
          </div>
        )}
        {m.sources?.length > 0 && (
          <details className="mt-2 text-xs text-slate-500">
            <summary className="cursor-pointer">참고한 자료 {m.sources.length}곳</summary>
            <ul className="mt-1 space-y-1">
              {m.sources.map((s) => (
                <li key={`${s.kind}-${s.n}`} className="rounded bg-white p-2 text-slate-600">
                  <div className="mb-1 font-semibold">
                    [{s.kind === 'guide' ? '안내' : '서류'} {s.n}]
                    {/* 외부 안내 자료는 내 서류 내용이 아님을 분명히 표시 (예전 메시지에는 general 값이 없음) */}
                    {s.kind === 'guide' && (
                      <span className="ml-1 rounded bg-slate-100 px-1.5 py-0.5 text-[11px] font-normal text-slate-500">
                        일반 안내 · 내 서류 아님
                      </span>
                    )}
                    {s.kind === 'guide' && (
                      <span className="ml-1 font-normal text-slate-400">
                        {s.title}
                        {s.as_of ? ` · 기준일 ${s.as_of}` : ''}
                        {s.url?.startsWith('http') && (
                          <>
                            {' · '}
                            <a href={s.url} target="_blank" rel="noreferrer" className="text-blue-600 underline">
                              출처 보기
                            </a>
                          </>
                        )}
                      </span>
                    )}
                  </div>
                  {/* 예시 자료·기준일 없음·오래된 자료 등 주의 안내 (서버가 정한 문구, 있을 때만) */}
                  {s.kind === 'guide' && s.caution && <div className="mb-1 text-amber-700">{s.caution}</div>}
                  <div className="whitespace-pre-wrap">{s.text}</div>
                </li>
              ))}
            </ul>
          </details>
        )}
      </div>
    </div>
  )
}

export default function ChatPanel({ docId }) {
  const dispatch = useDispatch()
  const { messages, chatting, chatDocId } = useSelector((s) => s.app)
  const [input, setInput] = useState('')
  const endRef = useRef(null)

  useEffect(() => {
    dispatch(fetchMessages(docId))
  }, [dispatch, docId])

  useEffect(() => {
    endRef.current?.scrollIntoView({ block: 'nearest' })
  }, [messages, chatting])

  const visible = chatDocId === docId ? messages : []

  const send = (text) => {
    const message = (text ?? input).trim()
    if (!message || chatting) return
    setInput('')
    dispatch(sendChat({ docId, message }))
  }

  return (
    <section className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
      <div className="mb-3 flex items-center justify-between">
        <h3 className="text-sm font-semibold text-slate-700">이 서류에 대해 물어보기</h3>
        {visible.length > 0 && (
          <button type="button" className="text-xs text-slate-400 hover:text-red-600" onClick={() => dispatch(clearChat(docId))}>
            대화 지우기
          </button>
        )}
      </div>

      <div className="max-h-96 space-y-3 overflow-y-auto">
        {visible.length === 0 && (
          <div className="space-y-2">
            <p className="text-sm text-slate-400">서류 내용을 근거로 답하고, 할 일·기한도 대화로 바꿔 드려요.</p>
            <div className="flex flex-wrap gap-2">
              {SUGGESTIONS.map((q) => (
                <button
                  key={q}
                  type="button"
                  onClick={() => send(q)}
                  className="rounded-full border border-slate-200 px-3 py-1 text-xs text-slate-600 hover:border-blue-400 hover:text-blue-600"
                >
                  {q}
                </button>
              ))}
            </div>
          </div>
        )}
        {visible.map((m) => (
          <Message key={m.id} m={m} />
        ))}
        {chatting && <div className="text-sm text-slate-400">답변 만드는 중…</div>}
        <div ref={endRef} />
      </div>

      <form
        className="mt-3 flex gap-2"
        onSubmit={(e) => {
          e.preventDefault()
          send()
        }}
      >
        {/* 입력창 예시: 공식 기한을 바꾸는 요청처럼 보이지 않게 질문 예시 사용 */}
        <input
          value={input}
          onChange={(e) => setInput(e.target.value)}
          maxLength={1000}
          placeholder="예: 이 서류는 언제까지 납부해야 하나요?"
          className="min-w-0 flex-1 rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-blue-500 focus:outline-none"
        />
        <button
          type="submit"
          disabled={chatting || !input.trim()}
          className="rounded-lg bg-blue-600 px-4 py-2 text-sm font-semibold text-white hover:bg-blue-700 disabled:bg-slate-300"
        >
          보내기
        </button>
      </form>
    </section>
  )
}
