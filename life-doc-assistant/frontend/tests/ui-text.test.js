// ==========================================
// 화면 문구 확인 테스트 (3-1차)
// ==========================================
// - 컴포넌트 테스트 도구를 새로 설치하지 않고, 소스 파일의 문구만 읽어서 확인합니다. (서버·네트워크 없음)
// 실행: frontend 폴더에서  node --test --test-concurrency=1 tests/

import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'

const src = (name) => readFileSync(new URL(`../src/components/${name}`, import.meta.url), 'utf8')

test('할 일 완료 문구가 화면마다 같다', () => {
  const item = src('TaskItem.jsx')
  const analysis = src('AnalysisView.jsx')
  assert.ok(item.includes('할 일 완료'))
  assert.ok(!item.includes('완료로 표시함'))
  assert.ok(analysis.includes('할 일 완료'))
  assert.ok(!analysis.includes('완료로 표시함'))
})

test('체크가 기관의 실제 처리 완료를 뜻하지 않는다는 안내가 유지된다', () => {
  assert.ok(src('TaskBoard.jsx').includes('체크는 내가 남긴 기록이에요. 기관에서 납부·접수를 확인한 것은 아니에요.'))
  const analysis = src('AnalysisView.jsx')
  assert.ok(analysis.includes('모든 할 일을 체크했어요.'))
  assert.ok(analysis.includes('실제 접수·납부 결과는 해당 기관에서 확인해 주세요.'))
})

// 3-1차 1단계: 합계는 '원문 항목 금액을 더한 값'임을 분명히 함 (최종 납부액으로 단정하지 않음)
test('합계 문구는 안내된 항목 합계와 설명을 함께 보여 준다', () => {
  const analysis = src('AnalysisView.jsx')
  assert.ok(analysis.includes('안내된 항목 합계 · {total.amount}'))
  assert.ok(analysis.includes('원문에 적힌 항목 금액을 더한 값이에요.'))
  assert.ok(!analysis.includes('납부 금액 합계 · '))
})

test('챗봇 입력창 예시는 공식 기한을 바꾸는 요청이 아닌 질문이다', () => {
  const chat = src('ChatPanel.jsx')
  assert.ok(chat.includes('placeholder="예: 이 서류는 언제까지 납부해야 하나요?"'))
  assert.ok(!chat.includes('납부 기한을 12월 18일로 바꿔줘'))
})
