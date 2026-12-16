import { Navigate, Outlet, useLocation } from 'react-router-dom'
import { useAuth } from '@/lib/AuthContext'
import PageLoader from './PageLoader'

export default function AdminRoute({ children }) {
  const location = useLocation()
  const { status, user } = useAuth()

  if (status === 'checking') return <PageLoader />

  if (status === 'anonymous') {
    return (
      <Navigate
        to="/login"
        replace
        state={{ from: location.pathname + location.search + location.hash }}
      />
    )
  }

  if (user?.role !== 'admin') {
    return <Navigate to="/dashboard" replace />
  }

  return children ?? <Outlet />
}
