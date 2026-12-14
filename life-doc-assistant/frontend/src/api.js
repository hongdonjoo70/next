async function request(path, options) {
  const res = await fetch(`/api${path}`, options)
  if (!res.ok) {
    let message = res.statusText
    try {
      const body = await res.json()
      message = body.detail || message
    } catch {
      /* 본문이 JSON이 아니면 statusText 사용 */
    }
    throw new Error(message)
  }
  return res.status === 204 ? null : res.json()
}

export const api = {
  listDocuments: () => request('/documents'),
  getDocument: (id) => request(`/documents/${id}`),
  uploadDocument: ({ file, text }) => {
    const form = new FormData()
    if (file) form.append('file', file)
    else form.append('text', text)
    return request('/documents', { method: 'POST', body: form })
  },
  deleteDocument: (id) => request(`/documents/${id}`, { method: 'DELETE' }),
  listMessages: (id) => request(`/documents/${id}/messages`),
  sendChat: (id, message) =>
    request(`/documents/${id}/chat`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ message }),
    }),
  clearMessages: (id) => request(`/documents/${id}/messages`, { method: 'DELETE' }),
  listTasks: () => request('/tasks'),
  updateTask: (id, patch) =>
    request(`/tasks/${id}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(patch),
    }),
}
