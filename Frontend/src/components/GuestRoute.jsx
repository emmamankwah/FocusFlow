import { Navigate, Outlet } from 'react-router-dom'
import { useAuth } from '@/lib/AuthContext'
import PageLoader from './PageLoader'

// Auth pages stay public, but a signed-in visitor is sent to the dashboard.
export default function GuestRoute({ children }) {
  const { status } = useAuth()

  if (status === 'checking') return <PageLoader />
  if (status === 'authenticated') return <Navigate to="/dashboard" replace />

  return children ?? <Outlet />
}
