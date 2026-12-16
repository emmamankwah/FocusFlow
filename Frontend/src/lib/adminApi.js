import { apiGet, apiPatch } from '@/lib/api'

export const adminApi = {
  getAnalytics: (days = 14) => apiGet(`/api/admin/analytics?days=${days}`),
  updateUserRole: (userId, role) =>
    apiPatch(`/api/admin/users/${userId}/role`, { role }),
}
