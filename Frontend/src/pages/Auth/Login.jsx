import { useState } from 'react'
import { useForm } from 'react-hook-form'
import { Link, useLocation, useNavigate } from 'react-router-dom'
import { emailRules } from '@/lib/validation'
import usePageTitle from '@/lib/usePageTitle'
import { useAuth } from '@/lib/AuthContext'
import { getPendingEmail } from '@/lib/authApi'
import AuthLayout from '@/components/AuthLayout'
import TextField from '@/components/TextField'
import SubmitButton from '@/components/SubmitButton'
import FormError from '@/components/FormError'

const AUTH_ROUTES = new Set([
  '/login',
  '/signup',
  '/verify-email',
  '/forgot-password',
  '/reset-password',
])

function resolveSafeRedirect(from) {
  if (typeof from !== 'string') return '/dashboard'
  const trimmed = from.trim()
  if (!trimmed.startsWith('/') || trimmed.startsWith('//')) return '/dashboard'
  if (/^\/[a-zA-Z][a-zA-Z\d+.-]*:/i.test(trimmed)) return '/dashboard'
  const pathname = trimmed.split(/[?#]/, 1)[0]
  if (AUTH_ROUTES.has(pathname)) return '/dashboard'
  return trimmed
}

export default function Login() {
  usePageTitle('Log in — FocusFlow')
  const [apiError, setApiError] = useState(null)
  const [pendingVerifyHint, setPendingVerifyHint] = useState(false)
  const navigate = useNavigate()
  const { state } = useLocation()
  const { login } = useAuth()

  const {
    register,
    handleSubmit,
    formState: { errors, isSubmitting },
  } = useForm({ defaultValues: { email: '', password: '' } })

  const onSubmit = async (data) => {
    setApiError(null)
    setPendingVerifyHint(false)

    try {
      await login(data)
      navigate(resolveSafeRedirect(state?.from), { replace: true })
    } catch (err) {
      const pending = getPendingEmail()
      if (pending && pending.toLowerCase() === data.email.trim().toLowerCase() && err?.status === 401) {
        setPendingVerifyHint(true)
      }
      setApiError(err.message || 'Login failed')
    }
  }

  return (
    <AuthLayout
      eyebrow="Account access"
      title="Welcome back"
      subtitle="Pick up where you left off."
      brandTitle="Your plan is waiting"
      brandLead="Log in to see what is due, what moved, and what to do next."
      footer={
        <>
          New here?{' '}
          <Link to="/signup" className="font-semibold text-cobalt underline underline-offset-4 hover:text-cobalt/80">
            Create an account
          </Link>
        </>
      }
    >
      {state?.reset && (
        <p
          role="status"
          className="mb-4 rounded-xl border border-[#2fa86a]/25 bg-[#2fa86a]/10 px-3.5 py-2.5 text-[0.82rem] font-medium text-[#1d7a4c]"
        >
          Password updated. Log in with your new password.
        </p>
      )}

      {state?.verified && (
        <p
          role="status"
          className="mb-4 rounded-xl border border-[#2fa86a]/25 bg-[#2fa86a]/10 px-3.5 py-2.5 text-[0.82rem] font-medium text-[#1d7a4c]"
        >
          Email verified. Log in to continue.
        </p>
      )}

      <form onSubmit={handleSubmit(onSubmit)} noValidate className="space-y-4">
        <TextField
          id="email"
          label="Email"
          type="email"
          placeholder="you@school.edu"
          autoComplete="email"
          error={errors.email}
          registration={register('email', emailRules)}
        />

        <TextField
          id="password"
          label="Password"
          type="password"
          placeholder="Your password"
          autoComplete="current-password"
          error={errors.password}
          registration={register('password', { required: 'Enter your password.' })}
        />

        <div className="flex justify-end">
          <Link
            to="/forgot-password"
            className="text-[0.84rem] font-semibold text-cobalt underline underline-offset-4 hover:text-cobalt/80"
          >
            Forgot password?
          </Link>
        </div>

        <FormError message={apiError} />

        {pendingVerifyHint && (
          <p className="rounded-xl border border-cobalt/15 bg-cobalt/5 px-3.5 py-2.5 text-[0.8rem] text-inkwell/80">
            Still waiting to verify this email?{' '}
            <Link to="/verify-email" className="font-semibold text-cobalt underline underline-offset-4">
              Enter your verification code
            </Link>
            .
          </p>
        )}

        <SubmitButton loading={isSubmitting} loadingText="Logging in...">
          Log in
        </SubmitButton>
      </form>
    </AuthLayout>
  )
}
