import { useSelector } from 'react-redux'
import DdayBadge from './DdayBadge'
import ChatPanel from './ChatPanel'
import {
  cleanCautions,
  dateText,
  deadlineDone,
  friendlyWarning,
  groupFacts,
  progress,
  shownTotal,
  splitChecks,
} from '../utils/display'

// 분석 결과 화면 (3-1차)
// - '분석 결과'는 서류 내용을 이해하는 화면: 요약 · 핵심 정보 · 기한 · 필요 서류 · 절차 · 챗봇
// - 할 일 체크는 '할 일 관리' 탭에서 함 (이 화면에서는 진행 상황만 짧게 보여 줌)
// - 항목마다 반복되던 원문 근거는 맨 아래 '원본 서류 확인'에 모아 둠 (데이터·원문 검증은 그대로 유지)
// - 이 화면은 '보여 주는 방법'만 정함. 저장된 데이터는 바꾸지 않음
//   (6차 자동 알림에 쓸 날짜 역할(role)·공식 기한·마감 시각·검증 여부·확인 필요 여부·
//    할 일 완료 상태는 서버 데이터 그대로 유지. 역할 배지는 화면에서만 뺌)

function Section({ title, children }) {
  return (
    <section className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
      <h3 className="mb-3 text-sm font-semibold text-slate-700">{title}</h3>
      {children}
    </section>
  )
}

// 원문 근거 한 줄 ('원본 서류 확인' 안에서만 사용)
function Evidence({ label, text, verified }) {
  if (!text) return null
  return (
    <li className="text-xs text-slate-500">
      <span className="font-medium text-slate-600">{label}</span>{' '}
      <span className={verified ? 'text-emerald-600' : 'text-amber-600'}>
        {verified ? '원문 일치' : '원문과 일치하지 않음 · 직접 확인하세요'}
      </span>{' '}
      “{text}”
    </li>
  )
}

function CheckBadge({ show }) {
  if (!show) return null
  return <span className="rounded bg-amber-50 px-1.5 py-0.5 text-[11px] font-medium text-amber-700">확인 필요</span>
}

// 확정할 수 없는 기한: 연도를 추정했거나, 확인이 필요하거나, 원문과 일치하지 않음
const unsureDeadline = (d) => Boolean(d.year_inferred || d.needs_check || d.verified === false)

// 기한 오른쪽 배지
// - 확정할 수 없는 기한: 완료 여부와 관계없이 항상 '기한 확인 필요' (D-Day·기한 초과를 보여 주지 않음)
// - 이 기한과 '확실히' 연결된 할 일을 모두 체크: '할 일 완료' (D-Day 숨김, 체크를 풀면 다시 D-Day)
// - 그 밖: 서버가 한국 시간으로 계산한 기한 상태(D-Day·오늘까지·기한 초과)
function DeadlineBadge({ d, tasks, deadlines }) {
  if (unsureDeadline(d)) return <DdayBadge state="check" />
  if (deadlineDone(d, tasks, deadlines) === 'done') {
    return <span className="rounded-full bg-emerald-100 px-2 py-0.5 text-xs font-semibold text-emerald-700">할 일 완료</span>
  }
  return <DdayBadge days={d.days_left} state={d.due_state} />
}

// 금액·핵심 정보 한 줄
function FactItem({ f }) {
  return (
    <li className="text-sm">
      <span className="text-slate-500">{f.label}</span> · {f.value} <CheckBadge show={f.needs_check} />
    </li>
  )
}

// 예전 형식 분석 결과에 없는 칸은 빈 값으로 채워서 화면이 깨지지 않게 함
const list = (v) => (Array.isArray(v) ? v : [])

export default function AnalysisView() {
  const doc = useSelector((s) => s.app.selected)

  if (!doc) {
    return (
      <div className="rounded-xl border border-dashed border-slate-300 p-10 text-center text-sm text-slate-400">
        서류를 올리거나 서류함에서 선택하면 분석 결과가 여기에 나와요.
      </div>
    )
  }

  const a = doc.analysis && typeof doc.analysis === 'object' ? doc.analysis : {}
  const deadlines = list(a.deadlines).filter((d) => d && typeof d === 'object')
  const facts = list(a.key_facts).filter((f) => f && typeof f === 'object')
  const docs = list(a.required_documents).filter((d) => d && typeof d === 'object')
  const excluded = list(a.excluded_documents)
  const procedure = list(a.procedure)
  const tasks = list(doc.tasks)
  const { important, notes } = splitChecks(a.checks)
  const cautions = cleanCautions(a.cautions)
  const money = groupFacts(facts)
  const total = shownTotal(a)
  const p = progress(tasks)
  // 기존(공식) 마감일: 할 일을 다 체크해도 원래 날짜는 그대로 보여 줌 (연도 추정이면 연도 없이)
  const mainDue = a.main_deadline
    ? dateText(deadlines.find((d) => d.date === a.main_deadline) || { date: a.main_deadline })
    : ''

  return (
    <div className="space-y-4">
      <Section title={a.title || a.doc_type || '문서'}>
        {(a.title || a.issuer) && (
          <p className="-mt-2 mb-2 text-xs text-slate-500">
            {[a.title ? a.doc_type : '', a.issuer].filter(Boolean).join(' · ')}
          </p>
        )}
        <p className="text-sm leading-relaxed text-slate-700">{a.summary || '요약이 없습니다.'}</p>
        {a.warning && <p className="mt-2 rounded bg-amber-50 p-2 text-xs text-amber-700">{friendlyWarning(a.warning)}</p>}
        {important.length > 0 && (
          <div className="mt-2 rounded bg-amber-50 p-2 text-xs text-amber-700">
            <p className="font-medium">직접 확인이 필요한 내용</p>
            <ul className="mt-1 space-y-0.5">
              {important.map((c, i) => (
                <li key={i}>• {c}</li>
              ))}
            </ul>
          </div>
        )}
        {/* 할 일이 1개 이상이고 모두 체크했을 때만 (할 일이 없는 서류에는 표시하지 않음) */}
        {p.allDone && (
          <div className="mt-2 rounded bg-emerald-50 p-2 text-xs text-emerald-700">
            <p className="font-medium">모든 할 일을 체크했어요.</p>
            <p>실제 접수·납부 결과는 해당 기관에서 확인해 주세요.</p>
            {mainDue && <p className="mt-0.5 text-emerald-600">기존 마감일: {mainDue}</p>}
          </div>
        )}
        {tasks.length > 0 && !p.allDone && (
          <p className="mt-2 text-xs text-slate-500">
            할 일 {p.done}/{p.total} 완료 · 체크는 '할 일 관리' 탭에서 할 수 있어요.
          </p>
        )}
      </Section>

      {money.receive.length > 0 && (
        <Section title="받을 수 있는 지원금·환급금">
          <ul className="space-y-2">
            {money.receive.map((f, i) => (
              <FactItem key={i} f={f} />
            ))}
          </ul>
        </Section>
      )}

      {money.pay.length > 0 && (
        <Section title="서류에 안내된 납부 금액">
          <ul className="space-y-2">
            {money.pay.map((f, i) => (
              <FactItem key={i} f={f} />
            ))}
          </ul>
          {/* 합계는 서버가 확실할 때만 만든 값을 그대로 보여 줌 (화면에서 더하거나 지원금을 빼지 않음) */}
          {/* '안내된 항목 합계': 원문에 적힌 항목 금액을 더한 값임을 분명히 알림 (최종 납부액으로 단정하지 않음) */}
          {total && (
            <div className="mt-3">
              <p className="text-sm font-semibold text-slate-800">안내된 항목 합계 · {total.amount}</p>
              <p className="text-xs text-slate-500">원문에 적힌 항목 금액을 더한 값이에요.</p>
            </div>
          )}
          {!total && money.receive.length > 0 && (
            <p className="mt-3 text-xs text-slate-500">지원금이 함께 안내되어 있어 납부 금액 합계는 표시하지 않아요.</p>
          )}
        </Section>
      )}

      {money.other.length > 0 && (
        <Section title="핵심 정보">
          <ul className="space-y-2">
            {money.other.map((f, i) => (
              <FactItem key={i} f={f} />
            ))}
          </ul>
        </Section>
      )}

      <Section title="신청·납부 기한">
        {deadlines.length === 0 && <p className="text-sm text-slate-400">찾은 기한이 없어요.</p>}
        <ul className="space-y-3">
          {deadlines.map((d, i) => (
            <li key={i} className="flex items-center justify-between gap-2 text-sm">
              <span className="flex items-center gap-1.5">
                {d.label}
                <CheckBadge show={unsureDeadline(d)} />
              </span>
              <span className="flex items-center gap-2">
                <span className="text-xs text-slate-500">{dateText(d)}</span>
                {/* 마감(또는 예전 형식) 날짜에만 기한 배지: 시작일·발표일은 기한이 아님 (role은 내부 판단에만 사용) */}
                {(!d.role || d.role === 'deadline') && <DeadlineBadge d={d} tasks={tasks} deadlines={deadlines} />}
              </span>
            </li>
          ))}
        </ul>
      </Section>

      <Section title="필요 서류">
        {docs.length === 0 && (
          <p className="text-sm text-slate-400">{a.required_documents_note || '찾은 서류가 없어요.'}</p>
        )}
        <ul className="space-y-2">
          {docs.map((d, i) => (
            <li key={i} className="text-sm">
              {d.name}
              {d.requirement === 'optional' && <span className="ml-1 text-xs text-slate-500">(해당 시 제출)</span>}
              {d.requirement === 'check' && (
                <span className="ml-1 rounded bg-amber-50 px-1.5 py-0.5 text-[11px] font-medium text-amber-700">
                  제출 여부 확인 필요
                </span>
              )}
              {d.note && <p className="mt-1 text-xs text-amber-700">원문: “{d.note}”</p>}
            </li>
          ))}
        </ul>
        {excluded.length > 0 && (
          <p className="mt-3 text-xs text-slate-500">
            제출하지 않아도 되는 서류: {excluded.map((d) => d.name).join(', ')}
          </p>
        )}
      </Section>

      <Section title="처리 절차">
        {procedure.length === 0 && <p className="text-sm text-slate-400">원문에 처리 절차가 적혀 있지 않아요.</p>}
        {a.procedure_source === 'derived' && procedure.length > 0 && (
          <p className="mb-2 text-xs text-slate-500">원문에 절차가 없어 할 일을 기한 순서로 정리했어요.</p>
        )}
        <ol className="list-decimal space-y-1 pl-5 text-sm text-slate-700">
          {procedure.map((s, i) => (
            <li key={i}>{s}</li>
          ))}
        </ol>
      </Section>

      <ChatPanel docId={doc.id} />

      {cautions.length > 0 && (
        <Section title="주의할 점">
          <ul className="space-y-1 text-xs text-slate-500">
            {cautions.map((c, i) => (
              <li key={i}>• {c}</li>
            ))}
          </ul>
        </Section>
      )}

      {/* 원문·분석 근거는 평소에는 접어 두고, 필요할 때 펼쳐서 확인 */}
      <details className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
        <summary className="cursor-pointer text-sm font-semibold text-slate-700">원본 서류 확인</summary>
        <div className="mt-3 space-y-4">
          <div>
            <p className="mb-1 text-xs font-medium text-slate-600">분석 근거 (원문에서 찾은 문장)</p>
            <ul className="space-y-1">
              {facts.map((f, i) => (
                <Evidence key={`f${i}`} label={f.label} text={f.evidence} verified={f.verified !== false} />
              ))}
              {deadlines.map((d, i) => (
                <Evidence key={`d${i}`} label={d.label} text={d.evidence} verified={d.verified} />
              ))}
              {docs.map((d, i) => (
                <Evidence key={`r${i}`} label={d.name} text={d.evidence} verified={d.verified} />
              ))}
            </ul>
          </div>
          {notes.length > 0 && (
            <div>
              <p className="mb-1 text-xs font-medium text-slate-600">원문과 대조해 고친 내용</p>
              <ul className="space-y-0.5 text-xs text-slate-500">
                {notes.map((c, i) => (
                  <li key={i}>• {c}</li>
                ))}
              </ul>
            </div>
          )}
          {doc.text && (
            <div>
              <p className="mb-1 text-xs font-medium text-slate-600">원문</p>
              <pre className="max-h-80 overflow-auto whitespace-pre-wrap rounded bg-slate-50 p-3 text-xs leading-relaxed text-slate-700">
                {doc.text}
              </pre>
            </div>
          )}
        </div>
      </details>
    </div>
  )
}
