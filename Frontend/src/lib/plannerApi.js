import { apiDelete, apiGet, apiPatch, apiPost, apiPut } from '@/lib/api'

export const plannerApi = {
  getSettings: () => apiGet('/ai/planner/settings'),
  updateSettings: (body) => apiPut('/ai/planner/settings', body),

  listTasks: () => apiGet('/ai/planner/tasks'),
  createTask: (body) => apiPost('/ai/planner/tasks', body),
  updateTask: (id, body) => apiPatch(`/ai/planner/tasks/${id}`, body),
  deleteTask: (id) => apiDelete(`/ai/planner/tasks/${id}`),
  completeTask: (id, body = {}) =>
    apiPost(`/ai/planner/tasks/${id}/complete`, body),

  getAvailability: () => apiGet('/ai/planner/availability'),
  updateAvailability: (windows) =>
    apiPut('/ai/planner/availability', { windows }),

  listEvents: () => apiGet('/ai/planner/events'),
  createEvent: (body) => apiPost('/ai/planner/events', body),
  updateEvent: (id, body) => apiPatch(`/ai/planner/events/${id}`, body),
  deleteEvent: (id) => apiDelete(`/ai/planner/events/${id}`),

  getSchedule: (start, end) => {
    const params = new URLSearchParams()
    if (start) params.set('start', start)
    if (end) params.set('end', end)
    const query = params.toString()
    return apiGet(`/ai/planner/schedule${query ? `?${query}` : ''}`)
  },
  createBlock: (body) => apiPost('/ai/planner/schedule/blocks', body),
  updateBlock: (id, body) =>
    apiPatch(`/ai/planner/schedule/blocks/${id}`, body),
  deleteBlock: (id) => apiDelete(`/ai/planner/schedule/blocks/${id}`),
  completeBlock: (id, body = {}) =>
    apiPost(`/ai/planner/schedule/blocks/${id}/complete`, body),

  getPlan: () => apiGet('/ai/planner/plan'),
  generate: () => apiPost('/ai/planner/generate', {}),
  getProgress: (days = 7) => apiGet(`/ai/planner/progress?days=${days}`),
}
