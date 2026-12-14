import { apiDelete, apiGet, apiPost } from '@/lib/api'

export const RAG_MAX_UPLOAD_MB = 20
export const RAG_DOCUMENT_EXTENSIONS = ['.pdf', '.docx', '.txt', '.md']
export const RAG_IMAGE_EXTENSIONS = ['.png', '.jpg', '.jpeg']
export const RAG_ALL_EXTENSIONS = [
  ...RAG_DOCUMENT_EXTENSIONS,
  ...RAG_IMAGE_EXTENSIONS,
]

export const RAG_DOCUMENT_ACCEPT =
  '.pdf,.docx,.txt,.md,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document,text/plain,text/markdown'
export const RAG_IMAGE_ACCEPT = '.png,.jpg,.jpeg,image/png,image/jpeg'
export const RAG_ALL_ACCEPT = `${RAG_DOCUMENT_ACCEPT},${RAG_IMAGE_ACCEPT}`

export function validateRagFile(file) {
  if (!file) return 'Choose a file to upload.'

  const maxBytes = RAG_MAX_UPLOAD_MB * 1024 * 1024
  if (file.size > maxBytes) {
    return `File is larger than ${RAG_MAX_UPLOAD_MB} MB.`
  }

  const name = (file.name || '').toLowerCase()
  const hasSupportedExt = RAG_ALL_EXTENSIONS.some((ext) => name.endsWith(ext))
  const isSupportedMime =
    (file.type || '').startsWith('text/') ||
    (file.type || '').startsWith('image/')

  if (!hasSupportedExt && !isSupportedMime) {
    return 'Unsupported file type. Upload a PDF, DOCX, TXT, MD, PNG, or JPG file.'
  }

  return null
}

export const ragApi = {
  listDocuments: () => apiGet('/ai/documents'),

  getDocument: (id) => apiGet(`/ai/documents/${id}`),

  uploadDocument: ({ file, title } = {}) => {
    const formData = new FormData()
    formData.append('file', file)
    if (typeof title === 'string' && title.trim()) {
      formData.append('title', title.trim())
    }
    return apiPost('/ai/documents', formData)
  },

  createTextDocument: ({ title, content }) =>
    apiPost('/ai/documents/text', { title, content }),

  deleteDocument: (id) => apiDelete(`/ai/documents/${id}`),

  queryDocuments: ({ query, topK, documentIds }) => {
    const payload = { query }
    if (typeof topK === 'number') payload.topK = topK
    if (Array.isArray(documentIds) && documentIds.length > 0) {
      payload.documentIds = documentIds
    }
    return apiPost('/ai/rag/query', payload)
  },
}
