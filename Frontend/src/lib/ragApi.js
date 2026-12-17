import { apiDelete, apiGet, apiPost } from '@/lib/api'

export const RAG_MAX_UPLOAD_MB = 10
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

const ALLOWED_MIMES_BY_EXT = {
  '.pdf': new Set(['application/pdf', 'application/octet-stream']),
  '.docx': new Set([
    'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
    'application/octet-stream',
  ]),
  '.txt': new Set(['text/plain', 'application/octet-stream']),
  '.md': new Set(['text/markdown', 'text/x-markdown', 'text/plain', 'application/octet-stream']),
  '.png': new Set(['image/png', 'application/octet-stream']),
  '.jpg': new Set(['image/jpeg', 'application/octet-stream']),
  '.jpeg': new Set(['image/jpeg', 'application/octet-stream']),
}

export function isUploadsEnabledByEnv() {
  const raw = String(import.meta.env.VITE_ENABLE_UPLOADS ?? '').trim().toLowerCase()
  if (raw === 'false' || raw === '0' || raw === 'no' || raw === 'off') return false
  if (raw === 'true' || raw === '1' || raw === 'yes' || raw === 'on') return true
  return null
}

export function validateRagFile(file, maxUploadMb = RAG_MAX_UPLOAD_MB) {
  if (!file) return 'Choose a file to upload.'
  if (file.size === 0) return 'File is empty.'

  const maxBytes = maxUploadMb * 1024 * 1024
  if (file.size > maxBytes) {
    return `File is larger than ${maxUploadMb} MB.`
  }

  const name = (file.name || '').trim().toLowerCase()
  const matchedExt = RAG_ALL_EXTENSIONS.find((ext) => name.endsWith(ext))
  if (!matchedExt) {
    return 'Unsupported file type. Upload a PDF, DOCX, TXT, MD, PNG, or JPG file.'
  }

  const mime = (file.type || '').split(';')[0].trim().toLowerCase()
  if (mime && !ALLOWED_MIMES_BY_EXT[matchedExt].has(mime)) {
    return 'File content type does not match its extension. Upload a valid PDF, DOCX, TXT, MD, PNG, or JPG file.'
  }

  return null
}

export const ragApi = {
  getConfig: () => apiGet('/ai/documents/config'),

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
