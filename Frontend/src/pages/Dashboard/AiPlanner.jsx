import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import usePageTitle from '@/lib/usePageTitle'
import '../Dashboard/dashboard.css'
import {
  loadBoard,
  saveBoard,
  userFirstName,
  userFullName,
  userInitials,
} from '../Dashboard/data.js'
import { useAuth } from '@/lib/AuthContext'
import { usePlanner } from '@/lib/usePlanner'
import { useRag } from '@/lib/useRag'
import {
  RAG_ALL_ACCEPT,
  RAG_DOCUMENT_ACCEPT,
  RAG_IMAGE_ACCEPT,
  validateRagFile,
} from '@/lib/ragApi'
import { toNotes, toRisks } from '../Dashboard/plannerView.js'
import { sendPlannerMessage } from '@/lib/ai'
import { useTheme } from '@/lib/theme'
import {
  BrandMark,
  LogoutButton,
  MenuIcon,
  ThemeSwitcher,
  cx,
} from '../Dashboard/ui.jsx'
import { ChatSection } from '../Dashboard/ChatNotes.jsx'

const initialChat = (name) => [
  {
    role: 'ai',
    mode: 'planner',
    text: `Hi ${name}. Ask me what to focus on next, why a deadline is risky, or switch to Documents to ask questions grounded in your uploaded notes.`,
  },
]

function AiPlannerNav({ open, onClose, active, unread, user }) {
  useEffect(() => {
    if (!open) return undefined

    const onKeyDown = (event) => {
      if (event.key === 'Escape') onClose()
    }
    document.addEventListener('keydown', onKeyDown)

    return () => {
      document.removeEventListener('keydown', onKeyDown)
    }
  }, [open, onClose])

  const nav = [
    { id: 'ai-top', label: 'AI Planner', to: '/ai-planner' },
    { id: 'dashboard', label: 'Dashboard', to: '/dashboard' },
    { id: 'focus', label: 'Focus', to: '/dashboard#sec-focus' },
    { id: 'work', label: 'Work Inbox', to: '/dashboard#sec-work' },
    { id: 'deadlines', label: 'Deadlines', to: '/dashboard#sec-deadlines' },
    { id: 'notes', label: 'Notifications', to: '/dashboard#sec-notes' },
    ...(user?.role === 'admin'
      ? [{ id: 'admin', label: 'Admin Analytics', to: '/admin' }]
      : []),
  ]

  return (
    <>
      {open && (
        <button
          type="button"
          aria-label="Close navigation menu"
          onClick={onClose}
          className="fixed inset-0 z-30 h-full w-full cursor-default bg-inkwell/35 backdrop-blur-sm lg:hidden"
        />
      )}

      <aside
        id="ff-ai-nav"
        aria-label="AI planner navigation"
        className={cx(
          'fixed top-14 bottom-0 left-0 z-40 flex w-[min(300px,86vw)] flex-col border-r border-line/80 bg-canvas p-5 shadow-[0_24px_60px_-25px_rgba(16,27,59,0.35)] lg:static lg:z-auto lg:w-[200px] lg:shrink-0 lg:border-r-0 lg:bg-transparent lg:p-0 lg:shadow-none',
          !open && 'hidden lg:flex',
        )}
      >
        <div className="flex items-center gap-3">
          <Link
            to="/"
            onClick={onClose}
            className="inline-flex min-w-0 items-center gap-2.5"
            aria-label="FocusFlow home"
          >
            <BrandMark />
            <span className="font-grotesk text-[1.05rem] font-bold tracking-[-0.02em] text-ink">
              Focus<span className="text-amber">Flow</span>
            </span>
          </Link>
        </div>

        <nav aria-label="AI planner navigation" className="mt-6 grid gap-1">
          {nav.map((item) => {
            const isActive = active === item.id
            return (
              <Link
                key={item.id}
                to={item.to}
                onClick={onClose}
                aria-current={isActive ? 'true' : undefined}
                className={cx(
                  'flex min-h-9 items-center justify-between gap-2 rounded-lg border-l-2 px-3 py-2 text-left font-mono text-[0.63rem] tracking-[0.13em] uppercase transition',
                  isActive
                    ? 'border-amber bg-amber/10 text-amber'
                    : 'border-transparent text-dim hover:bg-deck/60 hover:text-ink',
                )}
              >
                <span>{item.label}</span>
                {item.id === 'notes' && unread > 0 && (
                  <span
                    className="rounded-full bg-amber px-1.5 py-0.5 font-mono text-[0.56rem] font-semibold tracking-normal text-white"
                    aria-label={`${unread} unread notifications`}
                  >
                    {unread}
                  </span>
                )}
              </Link>
            )
          })}
        </nav>

        <div className="mt-auto border-t border-line/60 pt-4">
          <Link
            to="/dashboard"
            onClick={onClose}
            className="flex items-center gap-2.5 rounded-xl border border-line/80 bg-surface/70 p-2.5"
          >
            <span className="grid h-8 w-8 shrink-0 place-items-center rounded-full border border-amber/30 bg-amber/10 font-grotesk text-[0.7rem] font-bold text-amber">
              {userInitials(user)}
            </span>
            <span className="min-w-0">
              <span className="block truncate text-[0.78rem] font-semibold text-ink">
                {userFullName(user)}
              </span>
              <span className="block font-mono text-[0.54rem] tracking-[0.14em] text-dim uppercase">Back to dashboard</span>
            </span>
          </Link>
          <LogoutButton className="mt-2" onNavigate={onClose} />
        </div>
      </aside>
    </>
  )
}

export default function AiPlanner() {
  usePageTitle('AI Planner — FocusFlow')

  const today = useMemo(() => new Date(), [])
  const { user } = useAuth()
  const [theme, setTheme] = useTheme()
  const [board, setBoard] = useState(() => loadBoard(user?.id))
  const planner = usePlanner()
  const rag = useRag()
  const active = 'ai-top'
  const [navOpen, setNavOpen] = useState(false)
  const [toast, setToast] = useState('')
  const toastTimer = useRef(null)
  const fileInputRef = useRef(null)

  const openNav = useCallback(() => setNavOpen(true), [])
  const closeNav = useCallback(() => setNavOpen(false), [])

  const [chatMode, setChatMode] = useState('planner')
  const [selectedDocIds, setSelectedDocIds] = useState([])
  const [noteFormOpen, setNoteFormOpen] = useState(false)
  const [chat, setChat] = useState(() => initialChat(userFirstName(user)))
  const [chatInput, setChatInput] = useState('')
  const [chatPending, setChatPending] = useState(false)
  const chatLogRef = useRef(null)

  useEffect(() => {
    setBoard(loadBoard(user?.id))
  }, [user?.id])

  const readyDocuments = useMemo(
    () => rag.documents.filter((doc) => doc.status === 'ready'),
    [rag.documents],
  )
  const readyDocIds = useMemo(
    () => new Set(readyDocuments.map((doc) => doc.id)),
    [readyDocuments],
  )
  const activeSelectedDocIds = useMemo(
    () => selectedDocIds.filter((id) => readyDocIds.has(id)),
    [selectedDocIds, readyDocIds],
  )
  const isPending = chatPending || rag.isQuerying

  const plannerPlan = planner.plan
  const risks = useMemo(() => toRisks(plannerPlan), [plannerPlan])
  const notes = useMemo(() => toNotes(plannerPlan, risks), [plannerPlan, risks])
  const unread = notes.filter((note) => !board.read[note.id]).length

  const showToast = useCallback((message) => {
    setToast(message)
    clearTimeout(toastTimer.current)
    toastTimer.current = setTimeout(() => setToast(''), 2800)
  }, [])

  useEffect(() => {
    saveBoard(board, today, user?.id)
  }, [board, today, user?.id])

  useEffect(() => () => clearTimeout(toastTimer.current), [])

  useEffect(() => {
    const el = chatLogRef.current
    if (el) el.scrollTop = el.scrollHeight
  }, [chat, isPending])

  const handleToggleSelectDoc = useCallback((docId) => {
    setSelectedDocIds((prev) =>
      prev.includes(docId) ? prev.filter((id) => id !== docId) : [...prev, docId],
    )
  }, [])

  const handleClearSelectedDocs = useCallback(() => {
    setSelectedDocIds([])
  }, [])

  const handleTriggerUpload = useCallback(
    (kind = 'all') => {
      if (!rag.uploadsEnabled) {
        showToast('Document uploads are currently disabled.')
        return
      }
      const input = fileInputRef.current
      if (!input || rag.isUploading) return
      input.accept =
        kind === 'document'
          ? RAG_DOCUMENT_ACCEPT
          : kind === 'image'
            ? RAG_IMAGE_ACCEPT
            : RAG_ALL_ACCEPT
      input.click()
    },
    [rag.isUploading, rag.uploadsEnabled, showToast],
  )

  const handleFileChange = useCallback(
    async (event) => {
      const file = event.target.files?.[0]
      event.target.value = ''
      if (!file) return

      if (!rag.uploadsEnabled) {
        showToast('Document uploads are currently disabled.')
        return
      }

      const validationError = validateRagFile(file, rag.maxUploadMb)
      if (validationError) {
        showToast(validationError)
        return
      }

      try {
        const doc = await rag.uploadDocument({ file })
        const label = doc?.title || file.name
        if (doc?.status === 'processing') {
          showToast(`Queued "${label}" for indexing`)
        } else {
          const chunkSuffix =
            typeof doc?.chunkCount === 'number' && doc.chunkCount > 0
              ? ` (${doc.chunkCount} ${doc.chunkCount === 1 ? 'chunk' : 'chunks'})`
              : ''
          showToast(`Indexed "${label}"${chunkSuffix}`)
        }
        setChatMode('documents')
      } catch (err) {
        showToast(err?.message || 'Could not upload document.')
      }
    },
    [rag.maxUploadMb, rag.uploadDocument, rag.uploadsEnabled, showToast],
  )

  const handleOpenNoteForm = useCallback(() => {
    if (!rag.uploadsEnabled) {
      showToast('Document uploads are currently disabled.')
      return
    }
    setNoteFormOpen(true)
  }, [rag.uploadsEnabled, showToast])

  const handleCreateTextNote = useCallback(
    async ({ title, content }) => {
      const doc = await rag.createTextDocument({ title, content })
      showToast(`Saved & indexed "${doc?.title || title}"`)
      setChatMode('documents')
      return doc
    },
    [rag.createTextDocument, showToast],
  )

  const handleDeleteDocument = useCallback(
    async (docId, title) => {
      try {
        await rag.deleteDocument(docId)
        setSelectedDocIds((prev) => prev.filter((id) => id !== docId))
        showToast(`Deleted "${title || 'document'}"`)
      } catch (err) {
        showToast(err?.message || 'Could not delete document.')
      }
    },
    [rag.deleteDocument, showToast],
  )

  const ask = useCallback(
    async (raw) => {
      const question = raw.trim()
      if (!question || isPending) return

      if (chatMode === 'documents') {
        setChat((prev) => [
          ...prev,
          { role: 'user', mode: 'documents', text: question },
        ])

        if (!rag.isLoading && readyDocuments.length === 0) {
          setChat((prev) => [
            ...prev,
            {
              role: 'ai',
              mode: 'documents',
              text: rag.uploadsEnabled
                ? 'Upload a document or paste a note first, then ask a question grounded in your files.'
                : 'No indexed documents are available to search right now.',
            },
          ])
          return
        }

        setChatPending(true)
        try {
          const data = await rag.queryDocuments({
            query: question,
            documentIds:
              activeSelectedDocIds.length > 0 ? activeSelectedDocIds : undefined,
          })
          const reply =
            typeof data?.reply === 'string' && data.reply.trim()
              ? data.reply.trim()
              : "I couldn't find sufficient information in the available documents to answer this question accurately."
          setChat((prev) => [
            ...prev,
            {
              role: 'ai',
              mode: 'documents',
              text: reply,
              sources: Array.isArray(data?.sources) ? data.sources : [],
            },
          ])
        } catch (err) {
          setChat((prev) => [
            ...prev,
            {
              role: 'ai',
              mode: 'documents',
              error: true,
              text:
                err?.message ||
                'Could not search your documents. Check that the backend is running, then try again.',
            },
          ])
        } finally {
          setChatPending(false)
        }
        return
      }

      const nextMessages = [
        ...chat,
        { role: 'user', mode: 'planner', text: question },
      ]
      setChat(nextMessages)
      setChatPending(true)

      try {
        const plannerHistory = nextMessages.filter(
          (message) => message.mode !== 'documents',
        )
        const reply = await sendPlannerMessage(plannerHistory)
        setChat((prev) => [...prev, { role: 'ai', mode: 'planner', text: reply }])
      } catch (err) {
        setChat((prev) => [
          ...prev,
          {
            role: 'ai',
            mode: 'planner',
            error: true,
            text:
              err?.message ||
              'I could not reach the AI service. Check that the backend is running, then try again.',
          },
        ])
      } finally {
        setChatPending(false)
      }
    },
    [
      activeSelectedDocIds,
      chat,
      chatMode,
      isPending,
      rag.isLoading,
      rag.queryDocuments,
      rag.uploadsEnabled,
      readyDocuments.length,
    ],
  )

  function handleSend(event) {
    event.preventDefault()
    if (!chatInput.trim() || isPending) return
    ask(chatInput)
    setChatInput('')
  }

  const documentsProps = useMemo(
    () => ({
      documents: rag.documents,
      selectedDocIds: activeSelectedDocIds,
      onToggleSelectDoc: handleToggleSelectDoc,
      onClearSelectedDocs: handleClearSelectedDocs,
      onCreateTextNote: handleCreateTextNote,
      onDeleteDocument: handleDeleteDocument,
      onRetryLoad: rag.refetch,
      isLoading: rag.isLoading,
      isUploading: rag.isUploading,
      deletingId: rag.deletingId,
      error: rag.error,
      uploadsEnabled: rag.uploadsEnabled,
      maxUploadMb: rag.maxUploadMb,
      noteFormOpen,
      onToggleNoteForm: setNoteFormOpen,
    }),
    [
      activeSelectedDocIds,
      handleClearSelectedDocs,
      handleCreateTextNote,
      handleDeleteDocument,
      handleToggleSelectDoc,
      noteFormOpen,
      rag.deletingId,
      rag.documents,
      rag.error,
      rag.isLoading,
      rag.isUploading,
      rag.maxUploadMb,
      rag.refetch,
      rag.uploadsEnabled,
    ],
  )

  return (
    <div
      id="dashboard"
      data-theme={theme}
      className="ff-product ff-dashboard ff-app relative h-[100dvh] overflow-hidden bg-canvas font-sans text-ink"
    >
      <div aria-hidden="true" className="pointer-events-none fixed inset-0">
        <div className="absolute -top-40 -left-32 h-[520px] w-[520px] rounded-full bg-amber/[0.06] blur-3xl" />
        <div className="absolute top-1/4 -right-40 h-[420px] w-[420px] rounded-full bg-cyan/[0.04] blur-3xl" />
        <div className="absolute bottom-[-160px] left-1/3 h-[420px] w-[420px] rounded-full bg-coral/[0.04] blur-3xl" />
        <div className="ffd-grid-bg absolute inset-0" />
      </div>

      <div className="relative mx-auto flex h-full w-full max-w-[1320px] flex-col px-4 py-4 sm:px-6 lg:px-8 lg:py-6">
        <header className="relative z-50 flex h-10 shrink-0 items-center gap-3">
          <button
            type="button"
            onClick={navOpen ? closeNav : openNav}
            aria-expanded={navOpen}
            aria-controls="ff-ai-nav"
            aria-label={navOpen ? 'Close navigation menu' : 'Open navigation menu'}
            className="inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border border-line bg-surface text-ink transition duration-150 hover:border-dim focus-visible:ring-2 focus-visible:ring-amber/35 focus-visible:ring-offset-2 focus-visible:ring-offset-canvas focus-visible:outline-none lg:hidden"
          >
            <MenuIcon open={navOpen} className="h-4 w-4" />
          </button>

          <span className="font-mono text-[0.58rem] tracking-[0.16em] text-dim uppercase">
            AI Planner
          </span>

          <div className="ml-auto flex items-center gap-2">
            <ThemeSwitcher theme={theme} onChange={setTheme} compact />
          </div>
        </header>

        <div className="mt-2 flex min-h-0 w-full flex-1 gap-4 lg:mt-0 lg:gap-6">
          <AiPlannerNav
            open={navOpen}
            onClose={closeNav}
            active={active}
            unread={unread}
            user={user}
          />

          <main className="ff-main flex min-h-0 min-w-0 flex-1 flex-col">
            <input
              ref={fileInputRef}
              type="file"
              accept={RAG_ALL_ACCEPT}
              onChange={handleFileChange}
              tabIndex={-1}
              aria-hidden="true"
              className="sr-only"
            />
            <ChatSection
              messages={chat}
              chatInput={chatInput}
              onChatInput={setChatInput}
              onSend={handleSend}
              onAsk={ask}
              logRef={chatLogRef}
              pending={isPending}
              variant="full"
              chatMode={chatMode}
              onChatModeChange={setChatMode}
              onTriggerUpload={handleTriggerUpload}
              onOpenNoteForm={handleOpenNoteForm}
              documentsProps={documentsProps}
            />
          </main>
        </div>
      </div>

      <div
        role="status"
        aria-live="polite"
        className={cx(
          'ffd-toast fixed bottom-5 left-1/2 z-50 w-[92vw] max-w-[420px] -translate-x-1/2 rounded-xl border border-amber/30 bg-surface px-4 py-3 text-center text-[0.8rem] font-medium text-ink shadow-[0_22px_70px_-30px_rgba(16,27,59,0.35)]',
          toast ? 'translate-y-0 opacity-100' : 'pointer-events-none translate-y-2 opacity-0',
        )}
      >
        {toast}
      </div>
    </div>
  )
}
