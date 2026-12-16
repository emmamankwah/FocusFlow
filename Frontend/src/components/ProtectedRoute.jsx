import { Navigate, Outlet, useLocation } from 'react-router-dom'
import { useAuth } from '@/lib/AuthContext'
import PageLoader from './PageLoader'

export default function ProtectedRoute({ children }) {
  const location = useLocation()
  const { status } = useAuth()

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

  return children ?? <Outlet />
}
