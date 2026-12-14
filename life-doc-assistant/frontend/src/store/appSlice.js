import { createAsyncThunk, createSlice } from '@reduxjs/toolkit'
import { api } from '../api'

// =====================================================================
// 비동기 응답이 섞이지 않게 하는 규칙 (3-1차)
//  - selected      : 지금 화면에 '실제로 보이는' 서류
//  - selectingId   : 사용자가 눌러서 '불러오는 중'인 서류 (selected와 따로 관리)
//  - selectSeq     : 사용자가 서류를 고를 때마다 1씩 커지는 번호
//                    → 업로드 시작 뒤 이 번호가 바뀌었으면, 늦게 끝난 업로드가 화면을 바꾸지 않음
//  - deletedIds    : 삭제한 서류 번호 → 늦게 도착한 응답이 지운 서류를 다시 보여 주지 않음
//  - chatEpoch     : 대화창 '세대' 번호. 다른 서류로 옮기거나 대화를 지우면 1 증가
//                    → 이전 세대에서 보낸 질문의 답변은 지금 대화창에 넣지 않음
// =====================================================================

// ----- 마지막으로 선택한 서류 기억하기 (새로고침해도 다시 열기) -----
// localStorage를 쓸 수 없는 환경(테스트, 개인정보 보호 모드 등)에서도 오류가 나지 않게 try로 감쌈
const SELECTED_KEY = 'lifedoc.selectedId'
export const selectionStorage = {
  get() {
    try {
      const v = globalThis.localStorage?.getItem(SELECTED_KEY)
      const n = Number(v)
      return v && Number.isInteger(n) && n > 0 ? n : null
    } catch {
      return null
    }
  },
  set(id) {
    try {
      globalThis.localStorage?.setItem(SELECTED_KEY, String(id))
    } catch {
      /* 저장 실패는 무시 (기능에는 영향 없음) */
    }
  },
  clear() {
    try {
      globalThis.localStorage?.removeItem(SELECTED_KEY)
    } catch {
      /* 무시 */
    }
  },
}

export const fetchDocuments = createAsyncThunk('app/fetchDocuments', () => api.listDocuments())
export const fetchTasks = createAsyncThunk('app/fetchTasks', () => api.listTasks())

// 사용자가 서류를 고름: 가장 마지막 선택 요청의 응답만 화면에 반영하고 기억함
export const selectDocument = createAsyncThunk('app/selectDocument', async (id, { getState, requestId }) => {
  const doc = await api.getDocument(id)
  const s = getState().app
  if (s.selectReq === requestId && !s.deletedIds.includes(doc.id)) selectionStorage.set(doc.id)
  return doc
})

// 지금 보고 있는 서류의 내용만 다시 불러옴 (챗봇이 할 일을 바꾸거나 체크했을 때)
// 사용자의 '선택'이 아니므로, 그 사이 다른 서류를 골랐다면 아무것도 바꾸지 않음
export const refreshDocument = createAsyncThunk('app/refreshDocument', (id) => api.getDocument(id))

// 새로고침 후 마지막으로 보던 서류를 다시 열기 (서류함에 없으면 기억을 지움)
export const restoreSelection = createAsyncThunk('app/restoreSelection', async (_, { dispatch, getState }) => {
  const id = selectionStorage.get()
  if (id == null) return null
  const s = getState().app
  if (!s.documents.some((d) => d.id === id)) {
    selectionStorage.clear()
    return null
  }
  // 복원 전에 사용자가 이미 다른 서류를 골랐다면 덮어쓰지 않음
  if (s.selected || s.selectingId != null) return null
  dispatch(selectDocument(id))
  return id
})

export const uploadDocument = createAsyncThunk('app/uploadDocument', async (payload, { dispatch, getState }) => {
  const base = getState().app.selectSeq // 업로드 시작 시점의 선택 번호
  const doc = await api.uploadDocument(payload)
  // 업로드 중에 사용자가 다른 서류를 고르지 않았을 때만 새 서류를 기억
  if (getState().app.selectSeq === base) selectionStorage.set(doc.id)
  dispatch(fetchDocuments())
  dispatch(fetchTasks())
  return doc
})

export const removeDocument = createAsyncThunk('app/removeDocument', async (id, { dispatch }) => {
  await api.deleteDocument(id)
  // 지운 서류를 기억하고 있었다면 기억도 지움 (새로고침 때 없는 서류를 열지 않도록)
  if (selectionStorage.get() === id) selectionStorage.clear()
  dispatch(fetchDocuments())
  dispatch(fetchTasks())
  return id
})

export const fetchMessages = createAsyncThunk('app/fetchMessages', (docId) => api.listMessages(docId))

export const sendChat = createAsyncThunk('app/sendChat', async ({ docId, message }, { dispatch, getState }) => {
  const res = await api.sendChat(docId, message)
  if (res.changed) {
    // 챗봇이 할 일/기한을 바꿨으면 체크리스트와 서류함도 새로고침
    dispatch(fetchTasks())
    dispatch(fetchDocuments())
    // 지금 보고 있는 서류일 때만 내용 새로고침 (선택을 바꾸지는 않음)
    if (getState().app.selected?.id === docId) dispatch(refreshDocument(docId))
  }
  return res
})

export const clearChat = createAsyncThunk('app/clearChat', async (docId, { dispatch, getState }) => {
  try {
    await api.clearMessages(docId)
  } catch (e) {
    // 지우기에 실패하면 화면을 서버 기록과 다시 맞춤 (화면은 먼저 비워 두었으므로)
    if (getState().app.chatTarget === docId) dispatch(fetchMessages(docId))
    throw e
  }
  return docId
})

export const toggleTask = createAsyncThunk('app/toggleTask', async ({ id, done }, { dispatch, getState }) => {
  await api.updateTask(id, { done })
  dispatch(fetchTasks())
  dispatch(fetchDocuments())
  const selected = getState().app.selected
  if (selected) dispatch(refreshDocument(selected.id))
})

export const initialState = {
  documents: [],
  tasks: [],
  selected: null,
  selectingId: null, // 불러오는 중인 서류 번호
  selectReq: null, // 가장 마지막 '서류 선택' 요청 번호
  selectSeq: 0, // 사용자 선택 횟수 번호
  refreshReq: null, // 가장 마지막 '내용 새로고침' 요청 번호
  deletedIds: [],
  uploads: {}, // 진행 중인 업로드: { 요청번호: 시작할 때의 selectSeq }
  view: 'analysis', // 'analysis'(분석 결과) | 'tasks'(할 일 관리: 선택한 서류의 할 일)
  messages: [],
  chatDocId: null, // messages가 어느 서류의 대화인지
  chatTarget: null, // 대화창이 지금 보여 주려는 서류
  chatEpoch: 0,
  chatJobs: {}, // 답변을 기다리는 질문: { 요청번호: { docId, epoch } }
  msgReq: null, // 가장 마지막 '대화 기록' 요청 번호
  chatting: false,
  uploading: false,
  error: null,
}

const isDeleted = (s, id) => s.deletedIds.includes(id)

const slice = createSlice({
  name: 'app',
  initialState,
  reducers: {
    setView(state, action) {
      state.view = action.payload
    },
    clearError(state) {
      state.error = null
    },
  },
  extraReducers: (b) => {
    // ----- 목록 -----
    b.addCase(fetchDocuments.fulfilled, (s, a) => {
      // 삭제 전에 보낸 목록 요청이 늦게 와도 지운 서류는 보이지 않게
      s.documents = a.payload.filter((d) => !isDeleted(s, d.id))
    })
    b.addCase(fetchTasks.fulfilled, (s, a) => {
      s.tasks = a.payload.filter((t) => t.document_id == null || !isDeleted(s, t.document_id))
    })

    // ----- 서류 선택 -----
    b.addCase(selectDocument.pending, (s, a) => {
      s.selectReq = a.meta.requestId
      s.selectingId = a.meta.arg
      s.selectSeq += 1
    })
    b.addCase(selectDocument.fulfilled, (s, a) => {
      if (a.meta.requestId !== s.selectReq) return // 이전 선택의 늦은 응답은 무시
      s.selectingId = null
      s.selectReq = null
      if (isDeleted(s, a.payload.id)) return // 그 사이 삭제된 서류
      // 서류를 바꿔도 보던 탭(분석 결과 / 할 일 관리)을 그대로 유지
      // → '할 일 관리'에서 왼쪽 서류를 눌러 가며 서류별 할 일을 볼 수 있음
      s.selected = a.payload
    })
    b.addCase(selectDocument.rejected, (s, a) => {
      if (a.meta.requestId !== s.selectReq) return // 이미 다른 서류를 고른 뒤의 실패는 조용히 무시
      s.selectingId = null
      s.selectReq = null
      s.error = a.error.message
    })

    // ----- 보고 있는 서류 새로고침 -----
    b.addCase(refreshDocument.pending, (s, a) => {
      s.refreshReq = a.meta.requestId
    })
    b.addCase(refreshDocument.fulfilled, (s, a) => {
      const ok =
        a.meta.requestId === s.refreshReq &&
        s.selected?.id === a.payload.id && // 아직 같은 서류를 보고 있고
        s.selectingId == null && // 새 서류를 불러오는 중이 아니며
        !isDeleted(s, a.payload.id) // 삭제되지 않았을 때만
      if (ok) s.selected = a.payload
    })

    // ----- 업로드 -----
    b.addCase(uploadDocument.pending, (s, a) => {
      s.uploads[a.meta.requestId] = s.selectSeq
      s.uploading = true
      s.error = null
    })
    b.addCase(uploadDocument.fulfilled, (s, a) => {
      const base = s.uploads[a.meta.requestId]
      delete s.uploads[a.meta.requestId]
      s.uploading = Object.keys(s.uploads).length > 0
      // 업로드 중에 사용자가 다른 서류를 골랐다면 화면을 강제로 바꾸지 않음 (서류함에는 추가됨)
      if (base !== s.selectSeq || isDeleted(s, a.payload.id)) return
      s.selected = a.payload
      s.selectingId = null
      s.selectReq = null // 업로드 전부터 진행 중이던 선택 응답이 새 서류를 덮지 않도록
      s.selectSeq += 1
      s.view = 'analysis'
    })
    b.addCase(uploadDocument.rejected, (s, a) => {
      delete s.uploads[a.meta.requestId]
      s.uploading = Object.keys(s.uploads).length > 0
      s.error = a.error.message
    })

    // ----- 삭제 -----
    b.addCase(removeDocument.fulfilled, (s, a) => {
      const id = a.payload
      if (!s.deletedIds.includes(id)) s.deletedIds.push(id)
      s.documents = s.documents.filter((d) => d.id !== id)
      if (s.selected?.id === id) {
        s.selected = null
        s.selectSeq += 1
      }
      if (s.selectingId === id) {
        s.selectingId = null
        s.selectReq = null
      }
      if (s.chatTarget === id || s.chatDocId === id) {
        s.messages = []
        s.chatDocId = null
        s.chatTarget = null
        s.msgReq = null
        s.chatEpoch += 1
      }
    })

    // ----- 대화 기록 -----
    b.addCase(fetchMessages.pending, (s, a) => {
      if (s.chatTarget !== a.meta.arg) s.chatEpoch += 1 // 다른 서류로 대화창이 바뀜
      s.chatTarget = a.meta.arg
      s.msgReq = a.meta.requestId
    })
    b.addCase(fetchMessages.fulfilled, (s, a) => {
      // 가장 마지막 요청이고, 그 사이 삭제되지 않은 서류일 때만 반영
      if (a.meta.requestId !== s.msgReq || isDeleted(s, a.meta.arg)) return
      s.msgReq = null
      // 아직 답변을 기다리는 질문의 임시 메시지는 남겨 둠
      const temps = s.chatDocId === a.meta.arg ? s.messages.filter((m) => String(m.id).startsWith('tmp-')) : []
      s.messages = [...a.payload, ...temps]
      s.chatDocId = a.meta.arg
    })
    b.addCase(fetchMessages.rejected, (s, a) => {
      if (a.meta.requestId !== s.msgReq) return // 이전 서류의 대화 기록 실패는 무시
      s.msgReq = null
      s.error = a.error.message
    })

    // ----- 챗봇 질문 -----
    b.addCase(sendChat.pending, (s, a) => {
      const { docId, message } = a.meta.arg
      s.chatJobs[a.meta.requestId] = { docId, epoch: s.chatEpoch }
      s.chatting = true
      if (s.chatDocId === docId) {
        s.messages.push({ id: `tmp-${a.meta.requestId}`, role: 'user', content: message, sources: [], actions: [] })
      }
    })
    b.addCase(sendChat.fulfilled, (s, a) => {
      const job = s.chatJobs[a.meta.requestId]
      delete s.chatJobs[a.meta.requestId]
      s.chatting = Object.keys(s.chatJobs).length > 0
      s.messages = s.messages.filter((m) => m.id !== `tmp-${a.meta.requestId}`)
      // 질문을 보낸 뒤 다른 서류로 옮겼거나, 대화를 지웠거나, 서류를 삭제했다면 넣지 않음
      const same = job && job.epoch === s.chatEpoch && s.chatDocId === job.docId && !isDeleted(s, job.docId)
      if (!same) return
      // 대화 기록 조회가 먼저 이 메시지를 가져왔다면 중복으로 넣지 않음
      for (const m of [a.payload.user, a.payload.assistant]) {
        if (m && !s.messages.some((x) => x.id === m.id)) s.messages.push(m)
      }
    })
    b.addCase(sendChat.rejected, (s, a) => {
      delete s.chatJobs[a.meta.requestId]
      s.chatting = Object.keys(s.chatJobs).length > 0
      s.messages = s.messages.filter((m) => m.id !== `tmp-${a.meta.requestId}`)
      s.error = a.error.message
    })

    // ----- 대화 지우기 -----
    b.addCase(clearChat.pending, (s, a) => {
      if (s.chatTarget !== a.meta.arg) return
      // 화면을 먼저 비우고 세대 번호를 올려, 지우기 전에 보낸 질문 답변·기록 조회가 다시 나타나지 않게
      s.chatEpoch += 1
      s.messages = []
      s.chatDocId = a.meta.arg
      s.msgReq = null
    })

    // ----- 공통 오류 -----
    // 위에서 따로 처리하는 요청(업로드·챗봇·선택·대화 기록·새로고침)을 뺀 나머지 실패는 오류로 표시
    // (새로고침 실패는 화면이 그대로 유지되므로 표시하지 않음)
    const OWN_ERROR = ['app/uploadDocument', 'app/sendChat', 'app/selectDocument', 'app/fetchMessages', 'app/refreshDocument']
    b.addMatcher(
      (a) => a.type.endsWith('/rejected') && !OWN_ERROR.some((p) => a.type.startsWith(p + '/')),
      (s, a) => {
        s.error = a.error.message
      }
    )
  },
})

export const { setView, clearError } = slice.actions
export default slice.reducer
