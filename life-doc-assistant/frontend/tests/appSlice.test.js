// ==========================================
// 화면 상태(appSlice) 비동기 응답 충돌 테스트 (3-1차)
// ==========================================
// - 서버를 띄우지 않습니다. Vite는 모듈을 불러오는 용도로만 쓰고(middlewareMode, 포트 열지 않음)
//   fetch는 '가짜'로 바꿔서, 응답이 오는 순서를 테스트가 직접 정합니다. (실제 네트워크 요청 없음)
// - localStorage도 가짜(메모리)로 바꿉니다.
// 실행: frontend 폴더에서  node --test tests/

import { after, before, beforeEach, test } from 'node:test'
import assert from 'node:assert/strict'
import { fileURLToPath } from 'node:url'
import { createServer } from 'vite'
import { configureStore } from '@reduxjs/toolkit'

const root = fileURLToPath(new URL('..', import.meta.url))
let vite
let m // appSlice 모듈

before(async () => {
  vite = await createServer({
    root,
    configFile: false, // vite.config.js(개발 서버 설정)는 쓰지 않음
    logLevel: 'silent',
    appType: 'custom',
    server: { middlewareMode: true, hmr: false, ws: false },
    optimizeDeps: { noDiscovery: true, include: [] },
  })
  m = await vite.ssrLoadModule('/src/store/appSlice.js')
})

after(async () => {
  await vite?.close()
})

// ----- 가짜 fetch: 요청을 모아 두고, 테스트가 원하는 순서로 응답 -----
let calls
function installFetch() {
  calls = []
  globalThis.fetch = (url, opts = {}) =>
    new Promise((resolve) => {
      calls.push({
        url,
        method: opts.method || 'GET',
        done: false,
        reply(body, status = 200) {
          this.done = true
          resolve({ ok: status < 400, status, statusText: 'x', json: async () => body })
        },
      })
    })
}
// 아직 응답하지 않은 요청 중 가장 오래된 것
function pending(method, url) {
  const c = calls.find((x) => !x.done && x.method === method && x.url === url)
  assert.ok(c, `요청 없음: ${method} ${url}`)
  return c
}
function count(method, url) {
  return calls.filter((x) => x.method === method && x.url === url).length
}
const flush = async () => {
  for (let i = 0; i < 5; i++) await new Promise((r) => setTimeout(r, 0))
}

let store
beforeEach(() => {
  installFetch()
  const mem = new Map()
  globalThis.localStorage = {
    getItem: (k) => (mem.has(k) ? mem.get(k) : null),
    setItem: (k, v) => mem.set(k, String(v)),
    removeItem: (k) => mem.delete(k),
  }
  store = configureStore({ reducer: { app: m.default } })
})

const S = () => store.getState().app
const doc = (id, extra = {}) => ({ id, analysis: { doc_type: '안내문', deadlines: [] }, tasks: [], ...extra })
const msg = (id, role, content) => ({ id, role, content, sources: [], actions: [] })

// 서류 하나를 선택해 화면에 띄워 둠
async function open(id) {
  store.dispatch(m.selectDocument(id))
  await flush()
  pending('GET', `/api/documents/${id}`).reply(doc(id))
  await flush()
}

// ==========================================
// 1. 서류 전환: 선택 중인 서류와 실제 선택된 서류 구분, 늦은 응답 무시
// ==========================================
test('A를 누르고 바로 B를 누르면, A 응답이 늦게 와도 B가 보인다', async () => {
  store.dispatch(m.selectDocument(1))
  store.dispatch(m.selectDocument(2))
  await flush()
  assert.equal(S().selected, null) // 아직 아무것도 표시되지 않음
  assert.equal(S().selectingId, 2) // 불러오는 중인 서류는 B

  pending('GET', '/api/documents/2').reply(doc(2))
  await flush()
  pending('GET', '/api/documents/1').reply(doc(1)) // 늦게 도착한 A
  await flush()

  assert.equal(S().selected.id, 2)
  assert.equal(S().selectingId, null)
  assert.equal(localStorage.getItem('lifedoc.selectedId'), '2')
})

test('이전 선택 요청이 늦게 실패해도 오류를 표시하지 않는다', async () => {
  store.dispatch(m.selectDocument(1))
  store.dispatch(m.selectDocument(2))
  await flush()
  pending('GET', '/api/documents/2').reply(doc(2))
  await flush()
  pending('GET', '/api/documents/1').reply({ detail: '없음' }, 404)
  await flush()
  assert.equal(S().error, null)
  assert.equal(S().selected.id, 2)
})

test('마지막 선택 요청이 실패하면 오류를 표시하고 불러오는 중 상태를 푼다', async () => {
  store.dispatch(m.selectDocument(3))
  await flush()
  pending('GET', '/api/documents/3').reply({ detail: '문서를 찾을 수 없습니다' }, 404)
  await flush()
  assert.equal(S().error, '문서를 찾을 수 없습니다')
  assert.equal(S().selectingId, null)
})

// ==========================================
// 2. 챗봇·체크리스트 새로고침이 새 선택을 덮지 않음
// ==========================================
test('체크 후 새로고침 응답이 늦게 와도 사용자가 새로 고른 서류를 덮지 않는다', async () => {
  await open(1)
  store.dispatch(m.toggleTask({ id: 9, done: true }))
  await flush()
  pending('PATCH', '/api/tasks/9').reply({ id: 9, done: true })
  await flush() // 이제 서류 1 새로고침 요청이 나가 있음

  store.dispatch(m.selectDocument(2))
  await flush()
  pending('GET', '/api/documents/2').reply(doc(2))
  await flush()
  pending('GET', '/api/documents/1').reply(doc(1, { tasks: [{ id: 9, done: true }] })) // 늦은 새로고침
  await flush()

  assert.equal(S().selected.id, 2)
  assert.equal(localStorage.getItem('lifedoc.selectedId'), '2')
})

test('새 서류를 불러오는 중이면 이전 서류 새로고침 응답을 반영하지 않는다', async () => {
  await open(1)
  store.dispatch(m.refreshDocument(1))
  store.dispatch(m.selectDocument(2))
  await flush()
  pending('GET', '/api/documents/1').reply(doc(1, { filename: '새로고침됨' }))
  await flush()
  assert.equal(S().selected.filename, undefined) // 새로고침 결과가 들어가지 않음
  assert.equal(S().selectingId, 2)
})

test('같은 서류를 보고 있으면 새로고침 결과를 반영하고 보던 화면(전체 할 일)을 유지한다', async () => {
  await open(1)
  store.dispatch(m.setView('tasks'))
  store.dispatch(m.refreshDocument(1))
  await flush()
  pending('GET', '/api/documents/1').reply(doc(1, { filename: '새로고침됨' }))
  await flush()
  assert.equal(S().selected.filename, '새로고침됨')
  assert.equal(S().view, 'tasks')
})

test('챗봇 답변을 기다리는 사이 다른 서류로 옮기면 이전 서류로 되돌리지 않는다', async () => {
  await open(1)
  store.dispatch(m.sendChat({ docId: 1, message: '기한 바꿔줘' }))
  await flush()
  store.dispatch(m.selectDocument(2))
  await flush()
  pending('GET', '/api/documents/2').reply(doc(2))
  await flush()
  pending('POST', '/api/documents/1/chat').reply({
    user: msg(10, 'user', 'q'),
    assistant: msg(11, 'assistant', 'a'),
    changed: true,
  })
  await flush()
  assert.equal(S().selected.id, 2)
  assert.equal(count('GET', '/api/documents/1'), 1) // 서류 1을 다시 불러오지 않음
  assert.ok(count('GET', '/api/tasks') >= 1) // 전체 할 일 목록은 새로고침
})

// ==========================================
// 3. 업로드 중 다른 서류 선택
// ==========================================
test('업로드 중 다른 서류를 고르면, 늦게 끝난 업로드가 화면을 바꾸지 않는다', async () => {
  store.dispatch(m.uploadDocument({ text: '원문' }))
  await flush()
  store.dispatch(m.selectDocument(2))
  await flush()
  pending('GET', '/api/documents/2').reply(doc(2))
  await flush()
  store.dispatch(m.setView('tasks')) // 사용자가 전체 할 일 화면을 보는 중
  pending('POST', '/api/documents').reply(doc(7))
  await flush()

  assert.equal(S().selected.id, 2)
  assert.equal(S().view, 'tasks')
  assert.equal(S().uploading, false)
  assert.equal(localStorage.getItem('lifedoc.selectedId'), '2')
  assert.ok(count('GET', '/api/documents') >= 1) // 서류함 목록은 새로고침
})

test('업로드 중 아무것도 고르지 않았으면 새 서류를 보여 준다', async () => {
  store.dispatch(m.uploadDocument({ text: '원문' }))
  await flush()
  pending('POST', '/api/documents').reply(doc(7))
  await flush()
  assert.equal(S().selected.id, 7)
  assert.equal(S().view, 'analysis')
  assert.equal(localStorage.getItem('lifedoc.selectedId'), '7')
})

test('업로드보다 먼저 시작한 선택 응답이 늦게 와도 업로드한 새 서류를 덮지 않는다', async () => {
  // 순서: 서류 1 선택 요청 → 업로드 시작 → 업로드 응답 → (늦게) 서류 1 응답
  store.dispatch(m.selectDocument(1))
  await flush()
  store.dispatch(m.uploadDocument({ text: '원문' }))
  await flush()
  pending('POST', '/api/documents').reply(doc(7))
  await flush()
  assert.equal(S().selected.id, 7)
  assert.equal(S().selectingId, null)
  pending('GET', '/api/documents/1').reply(doc(1)) // 업로드 전에 보낸 선택의 늦은 응답
  await flush()
  assert.equal(S().selected.id, 7) // 새 서류를 덮지 않음
  assert.equal(localStorage.getItem('lifedoc.selectedId'), '7')
})

test('업로드 → 선택 → 업로드 응답 → 선택 응답 순서면 사용자가 고른 서류가 보인다', async () => {
  store.dispatch(m.uploadDocument({ text: '원문' }))
  await flush()
  store.dispatch(m.selectDocument(2)) // 업로드 중 사용자가 다른 서류를 고름
  await flush()
  pending('POST', '/api/documents').reply(doc(7)) // 업로드가 먼저 끝나도 화면을 바꾸지 않음
  await flush()
  assert.equal(S().selected, null)
  assert.equal(S().selectingId, 2)
  pending('GET', '/api/documents/2').reply(doc(2))
  await flush()
  assert.equal(S().selected.id, 2)
  assert.equal(S().uploading, false)
  assert.equal(localStorage.getItem('lifedoc.selectedId'), '2')
})

test('할 일 관리 탭에서 다른 서류를 골라도 탭이 유지된다', async () => {
  await open(1)
  store.dispatch(m.setView('tasks'))
  store.dispatch(m.selectDocument(2))
  await flush()
  pending('GET', '/api/documents/2').reply(doc(2))
  await flush()
  assert.equal(S().selected.id, 2)
  assert.equal(S().view, 'tasks')
})

test('업로드가 실패하면 오류를 표시하고 업로드 중 상태를 푼다', async () => {
  store.dispatch(m.uploadDocument({ text: '원문' }))
  await flush()
  assert.equal(S().uploading, true)
  pending('POST', '/api/documents').reply({ detail: '파일이 너무 큽니다' }, 413)
  await flush()
  assert.equal(S().uploading, false)
  assert.equal(S().error, '파일이 너무 큽니다')
})

// ==========================================
// 4. 삭제된 서류가 늦은 응답으로 다시 나타나지 않음
// ==========================================
test('불러오는 중에 삭제된 서류는 늦은 응답이 와도 표시되지 않는다', async () => {
  localStorage.setItem('lifedoc.selectedId', '1')
  store.dispatch(m.fetchDocuments())
  store.dispatch(m.selectDocument(1))
  await flush()
  store.dispatch(m.removeDocument(1))
  await flush()
  pending('DELETE', '/api/documents/1').reply(null, 204)
  await flush()
  pending('GET', '/api/documents/1').reply(doc(1)) // 늦은 선택 응답
  pending('GET', '/api/documents').reply([{ id: 1 }, { id: 2 }]) // 삭제 전에 보낸 목록 응답
  await flush()

  assert.equal(S().selected, null)
  assert.equal(S().selectingId, null)
  assert.deepEqual(S().documents.map((d) => d.id), [2])
  assert.equal(localStorage.getItem('lifedoc.selectedId'), null)
})

test('보고 있던 서류를 삭제하면 선택과 대화창이 비워진다', async () => {
  await open(1)
  store.dispatch(m.fetchMessages(1))
  await flush()
  pending('GET', '/api/documents/1/messages').reply([msg(1, 'user', 'q')])
  await flush()
  store.dispatch(m.removeDocument(1))
  await flush()
  pending('DELETE', '/api/documents/1').reply(null, 204)
  await flush()
  assert.equal(S().selected, null)
  assert.deepEqual(S().messages, [])
  assert.equal(S().chatDocId, null)
})

test('삭제 후 늦게 도착한 할 일 목록에서도 그 서류의 할 일은 빠진다', async () => {
  store.dispatch(m.fetchTasks())
  await flush()
  store.dispatch(m.removeDocument(1))
  await flush()
  pending('DELETE', '/api/documents/1').reply(null, 204)
  await flush()
  pending('GET', '/api/tasks').reply([
    { id: 1, document_id: 1 },
    { id: 2, document_id: 2 },
  ])
  await flush()
  assert.deepEqual(S().tasks.map((t) => t.id), [2])
})

// ==========================================
// 5. 대화 기록 조회·챗봇 답변·대화 삭제 동시 진행
// ==========================================
test('대화 기록: 다른 서류로 옮긴 뒤 도착한 이전 서류의 기록은 무시한다', async () => {
  store.dispatch(m.fetchMessages(1))
  store.dispatch(m.fetchMessages(2))
  await flush()
  pending('GET', '/api/documents/2/messages').reply([msg(20, 'user', 'B')])
  await flush()
  pending('GET', '/api/documents/1/messages').reply([msg(10, 'user', 'A')])
  await flush()
  assert.equal(S().chatDocId, 2)
  assert.deepEqual(S().messages.map((x) => x.id), [20])
})

test('챗봇: 질문 후 다른 서류로 옮기면 이전 서류의 답변이 섞이지 않는다', async () => {
  store.dispatch(m.fetchMessages(1))
  await flush()
  pending('GET', '/api/documents/1/messages').reply([])
  await flush()
  store.dispatch(m.sendChat({ docId: 1, message: 'A 질문' }))
  await flush()
  store.dispatch(m.fetchMessages(2))
  await flush()
  pending('GET', '/api/documents/2/messages').reply([msg(20, 'user', 'B')])
  await flush()
  pending('POST', '/api/documents/1/chat').reply({
    user: msg(11, 'user', 'A 질문'),
    assistant: msg(12, 'assistant', 'A 답'),
    changed: false,
  })
  await flush()
  assert.deepEqual(S().messages.map((x) => x.id), [20])
  assert.equal(S().chatting, false)
})

test('챗봇: 답변을 기다리는 중 대화를 지우면 늦은 답변이 다시 나타나지 않는다', async () => {
  store.dispatch(m.fetchMessages(1))
  await flush()
  pending('GET', '/api/documents/1/messages').reply([msg(1, 'user', '예전')])
  await flush()
  store.dispatch(m.sendChat({ docId: 1, message: '새 질문' }))
  await flush()
  store.dispatch(m.clearChat(1))
  await flush()
  assert.deepEqual(S().messages, []) // 바로 비워짐
  pending('DELETE', '/api/documents/1/messages').reply(null, 204)
  await flush()
  pending('POST', '/api/documents/1/chat').reply({
    user: msg(2, 'user', '새 질문'),
    assistant: msg(3, 'assistant', '답'),
    changed: false,
  })
  await flush()
  assert.deepEqual(S().messages, [])
})

test('대화 삭제 전에 보낸 기록 조회가 늦게 와도 지운 대화가 되살아나지 않는다', async () => {
  store.dispatch(m.fetchMessages(1))
  await flush()
  store.dispatch(m.clearChat(1))
  await flush()
  pending('DELETE', '/api/documents/1/messages').reply(null, 204)
  await flush()
  pending('GET', '/api/documents/1/messages').reply([msg(1, 'user', '지우기 전 기록')])
  await flush()
  assert.deepEqual(S().messages, [])
})

test('대화 지우기가 실패하면 서버 기록을 다시 불러와 화면을 맞춘다', async () => {
  store.dispatch(m.fetchMessages(1))
  await flush()
  pending('GET', '/api/documents/1/messages').reply([msg(1, 'user', '남아 있는 기록')])
  await flush()
  store.dispatch(m.clearChat(1))
  await flush()
  pending('DELETE', '/api/documents/1/messages').reply({ detail: '실패' }, 500)
  await flush()
  pending('GET', '/api/documents/1/messages').reply([msg(1, 'user', '남아 있는 기록')])
  await flush()
  assert.deepEqual(S().messages.map((x) => x.id), [1])
  assert.equal(S().error, '실패')
})

test('기록 조회가 답변보다 먼저 같은 메시지를 가져와도 중복으로 넣지 않는다', async () => {
  store.dispatch(m.fetchMessages(1))
  await flush()
  pending('GET', '/api/documents/1/messages').reply([])
  await flush()
  store.dispatch(m.sendChat({ docId: 1, message: 'q' }))
  await flush()
  assert.equal(S().messages.length, 1) // 임시 질문 표시
  store.dispatch(m.fetchMessages(1)) // 같은 서류 다시 조회
  await flush()
  pending('GET', '/api/documents/1/messages').reply([msg(2, 'user', 'q'), msg(3, 'assistant', 'a')])
  await flush()
  pending('POST', '/api/documents/1/chat').reply({
    user: msg(2, 'user', 'q'),
    assistant: msg(3, 'assistant', 'a'),
    changed: false,
  })
  await flush()
  assert.deepEqual(S().messages.map((x) => x.id), [2, 3])
})

// ==========================================
// 6. 새로고침 후 선택 복원
// ==========================================
test('새로고침 후 서류함에 있는 서류면 다시 연다', async () => {
  localStorage.setItem('lifedoc.selectedId', '5')
  store.dispatch(m.fetchDocuments())
  await flush()
  pending('GET', '/api/documents').reply([{ id: 5 }])
  await flush()
  store.dispatch(m.restoreSelection())
  await flush()
  pending('GET', '/api/documents/5').reply(doc(5))
  await flush()
  assert.equal(S().selected.id, 5)
})

test('기억한 서류가 서류함에 없으면 기억을 지우고 아무것도 열지 않는다', async () => {
  localStorage.setItem('lifedoc.selectedId', '5')
  store.dispatch(m.fetchDocuments())
  await flush()
  pending('GET', '/api/documents').reply([{ id: 6 }])
  await flush()
  store.dispatch(m.restoreSelection())
  await flush()
  assert.equal(S().selected, null)
  assert.equal(localStorage.getItem('lifedoc.selectedId'), null)
  assert.equal(count('GET', '/api/documents/5'), 0)
})

test('복원 전에 사용자가 이미 다른 서류를 골랐으면 복원하지 않는다', async () => {
  localStorage.setItem('lifedoc.selectedId', '5')
  store.dispatch(m.fetchDocuments())
  await flush()
  pending('GET', '/api/documents').reply([{ id: 5 }, { id: 6 }])
  await flush()
  store.dispatch(m.selectDocument(6))
  store.dispatch(m.restoreSelection())
  await flush()
  assert.equal(count('GET', '/api/documents/5'), 0)
})

test('localStorage를 쓸 수 없어도 오류가 나지 않는다', async () => {
  const fail = () => {
    throw new Error('차단')
  }
  globalThis.localStorage = { getItem: fail, setItem: fail, removeItem: fail }
  await open(3)
  assert.equal(S().selected.id, 3)
  assert.equal(m.selectionStorage.get(), null)
})
