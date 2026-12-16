import { useEffect, useRef, useState } from 'react'
import {
  BTN,
  BTN_PRIMARY,
  BTN_QUIET,
  Panel,
  SendIcon,
  cx,
} from './ui.jsx'

const CHAT_FIELD =
  'min-w-0 flex-1 rounded-xl border border-line bg-canvas/60 px-3 py-2 text-[0.84rem] text-ink placeholder:text-dim outline-none transition focus:border-amber/60 focus:ring-4 focus:ring-amber/10'

const PLANNER_QUICK_PROMPTS = [
  'What should I focus on next?',
  'Which deadline is most at risk?',
  'Is my workload too heavy?',
  'Re-plan my week',
]

const DOCUMENT_QUICK_PROMPTS = [
  'Summarize my uploaded documents',
  'What deadlines or dates are mentioned?',
  'List the key topics to study',
  'What action items should I prioritize?',
]

function ImageIcon({ className = '' }) {
  return (
    <svg viewBox="0 0 16 16" aria-hidden="true" className={className} fill="none" stroke="currentColor" strokeLinecap="round" strokeLinejoin="round" strokeWidth="1.6">
      <rect x="2.5" y="3" width="11" height="10" rx="1.6" />
      <circle cx="6" cy="6.5" r="1" />
      <path d="m2.5 11 3-3 2.2 2.2 2.8-2.8 3 3" />
    </svg>
  )
}

function FileIcon({ className = '' }) {
  return (
    <svg viewBox="0 0 16 16" aria-hidden="true" className={className} fill="none" stroke="currentColor" strokeLinecap="round" strokeLinejoin="round" strokeWidth="1.6">
      <path d="M9 2H5a1 1 0 0 0-1 1v10a1 1 0 0 0 1 1h6a1 1 0 0 0 1-1V5Z" />
      <path d="M9 2v3h3" />
    </svg>
  )
}

function NoteIcon({ className = '' }) {
  return (
    <svg viewBox="0 0 16 16" aria-hidden="true" className={className} fill="none" stroke="currentColor" strokeLinecap="round" strokeLinejoin="round" strokeWidth="1.6">
      <path d="M3.5 3.5h9a1 1 0 0 1 1 1v7a1 1 0 0 1-1 1h-9a1 1 0 0 1-1-1v-7a1 1 0 0 1 1-1Z" />
      <path d="M5.5 6.5h5M5.5 9.5h3.5" />
    </svg>
  )
}

function PlusIcon({ className = '' }) {
  return (
    <svg viewBox="0 0 16 16" aria-hidden="true" className={className} fill="none" stroke="currentColor" strokeLinecap="round" strokeLinejoin="round" strokeWidth="1.8">
      <path d="M8 3v10M3 8h10" />
    </svg>
  )
}

function TrashIcon({ className = '' }) {
  return (
    <svg viewBox="0 0 16 16" aria-hidden="true" className={className} fill="none" stroke="currentColor" strokeLinecap="round" strokeLinejoin="round" strokeWidth="1.6">
      <path d="M3 4.5h10M6 4.5V3h4v1.5M5 4.5l.5 8.5h5l.5-8.5" />
    </svg>
  )
}

function UploadIcon({ className = '' }) {
  return (
    <svg viewBox="0 0 16 16" aria-hidden="true" className={className} fill="none" stroke="currentColor" strokeLinecap="round" strokeLinejoin="round" strokeWidth="1.6">
      <path d="M8 10.5V3M5 6l3-3 3 3M3 12.5h10" />
    </svg>
  )
}

function formatBytes(bytes) {
  if (typeof bytes !== 'number' || Number.isNaN(bytes) || bytes < 0) return ''
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}

function TypingBubble({ label = 'Assistant is thinking' }) {
  return (
    <div
      role="status"
      aria-label={label}
      className="mr-auto flex w-fit items-center gap-1.5 rounded-xl rounded-tl-sm border border-line bg-deck px-3.5 py-2.5"
    >
      <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-dim" />
      <span
        className="h-1.5 w-1.5 animate-bounce rounded-full bg-dim"
        style={{ animationDelay: '120ms' }}
      />
      <span
        className="h-1.5 w-1.5 animate-bounce rounded-full bg-dim"
        style={{ animationDelay: '240ms' }}
      />
    </div>
  )
}

function SourcesList({ sources }) {
  const [expanded, setExpanded] = useState(false)
  if (!Array.isArray(sources) || sources.length === 0) return null

  return (
    <div className="mt-2.5 border-t border-line/70 pt-2">
      <button
        type="button"
        onClick={() => setExpanded((open) => !open)}
        aria-expanded={expanded}
        className="flex w-full items-center justify-between gap-2 text-left font-mono text-[0.58rem] tracking-[0.12em] text-amber uppercase transition hover:text-ink"
      >
        <span>
          Sources ({sources.length})
        </span>
        <span>{expanded ? 'Hide' : 'Show'}</span>
      </button>

      {expanded ? (
        <ul className="mt-2 space-y-1.5">
          {sources.map((source, idx) => (
            <li
              key={`${source.documentId}-${source.chunkIndex}-${idx}`}
              className="rounded-lg border border-line/70 bg-surface/75 px-2.5 py-2 text-[0.74rem]"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="font-semibold text-ink">
                  [{idx + 1}] {source.title}
                </span>
                <span className="font-mono text-[0.54rem] tracking-[0.08em] text-dim uppercase">
                  Chunk #{source.chunkIndex + 1}
                  {typeof source.score === 'number' && ` · ${Math.round(source.score * 100)}%`}
                </span>
              </div>
              {source.snippet && (
                <p className="mt-1 line-clamp-3 text-[0.72rem] leading-snug text-dim">
                  {source.snippet}
                </p>
              )}
            </li>
          ))}
        </ul>
      ) : (
        <div className="mt-1.5 flex flex-wrap gap-1">
          {sources.map((source, idx) => (
            <span
              key={`${source.documentId}-${source.chunkIndex}-${idx}`}
              className="inline-flex items-center gap-1 rounded-md border border-line/70 bg-surface/70 px-1.5 py-0.5 font-mono text-[0.56rem] text-dim"
            >
              <span className="text-amber">[{idx + 1}]</span>
              <span className="max-w-[160px] truncate">{source.title}</span>
            </span>
          ))}
        </div>
      )}
    </div>
  )
}

function MessageBubble({ message, compact = false }) {
  const isUser = message.role === 'user'
  return (
    <div
      className={cx(
        'rounded-xl px-3.5 py-2.5 leading-relaxed',
        compact ? 'max-w-[92%] text-[0.8rem]' : 'max-w-[92%] text-[0.84rem] sm:max-w-[82%]',
        isUser
          ? 'ml-auto rounded-tr-sm bg-amber text-white'
          : message.error
            ? 'mr-auto rounded-tl-sm border border-coral/35 bg-coral/10 text-ink'
            : 'mr-auto rounded-tl-sm border border-line bg-deck text-ink',
      )}
    >
      {!isUser && message.mode === 'documents' && !message.error && (
        <div className="mb-1 font-mono text-[0.54rem] tracking-[0.12em] text-amber uppercase">
          Grounded in documents
        </div>
      )}
      <div className="whitespace-pre-wrap break-words">{message.text}</div>
      {!isUser && <SourcesList sources={message.sources} />}
    </div>
  )
}

const STATUS_BADGE = {
  ready: 'border-cyan/30 bg-cyan/10 text-cyan',
  processing: 'border-amber/30 bg-amber/10 text-amber',
  failed: 'border-coral/30 bg-coral/10 text-coral',
}

function DocumentsPanel({
  panelId = 'sec-documents',
  documents = [],
  selectedDocIds = [],
  onToggleSelectDoc,
  onClearSelectedDocs,
  onTriggerUpload,
  onCreateTextNote,
  onDeleteDocument,
  onRetryLoad,
  isLoading = false,
  isUploading = false,
  deletingId = null,
  error = null,
  uploadsEnabled = true,
  maxUploadMb = 10,
  noteFormOpen = false,
  onToggleNoteForm,
  className = '',
}) {
  const [noteTitle, setNoteTitle] = useState('')
  const [noteContent, setNoteContent] = useState('')
  const [noteError, setNoteError] = useState('')
  const titleInputRef = useRef(null)

  useEffect(() => {
    if (noteFormOpen) {
      titleInputRef.current?.focus()
    }
  }, [noteFormOpen])

  const readyCount = documents.filter((doc) => doc.status === 'ready').length

  async function handleSubmitNote(event) {
    event.preventDefault()
    const trimmedTitle = noteTitle.trim()
    const trimmedContent = noteContent.trim()
    if (!trimmedTitle) {
      setNoteError('Give this note a title.')
      titleInputRef.current?.focus()
      return
    }
    if (!trimmedContent) {
      setNoteError('Paste or type some study notes first.')
      return
    }
    setNoteError('')
    try {
      await onCreateTextNote?.({ title: trimmedTitle, content: trimmedContent })
      setNoteTitle('')
      setNoteContent('')
      onToggleNoteForm?.(false)
    } catch (err) {
      setNoteError(err?.message || 'Could not save the note.')
    }
  }

  return (
    <Panel
      id={panelId}
      title="Documents"
      hint={
        isLoading
          ? 'Loading…'
          : readyCount > 0
            ? `${readyCount} ready`
            : 'No documents'
      }
      action={
        uploadsEnabled ? (
          <div className="flex items-center gap-1.5">
            <button
              type="button"
              onClick={() => onTriggerUpload?.('all')}
              disabled={isUploading}
              className={cx(BTN, 'px-2.5 py-1 text-[0.72rem]')}
            >
              <UploadIcon className="h-3.5 w-3.5" />
              {isUploading ? 'Indexing…' : 'Upload'}
            </button>
            <button
              type="button"
              onClick={() => onToggleNoteForm?.(!noteFormOpen)}
              aria-expanded={noteFormOpen}
              className={cx(BTN_QUIET, 'border border-line px-2 py-1 text-[0.7rem]')}
            >
              {noteFormOpen ? 'Close' : 'Paste note'}
            </button>
          </div>
        ) : (
          <span className="rounded-md border border-line bg-deck/60 px-2 py-0.5 font-mono text-[0.54rem] tracking-[0.1em] text-dim uppercase">
            Uploads paused
          </span>
        )
      }
      className={cx('flex min-h-0 flex-1 flex-col', className)}
    >
      {!uploadsEnabled && (
        <p className="mb-3 rounded-xl border border-line/80 bg-deck/45 px-3 py-2 text-[0.72rem] leading-snug text-dim">
          Document uploads are disabled in this environment. You can still query or manage any existing documents below.
        </p>
      )}

      {uploadsEnabled && noteFormOpen && (
        <form
          onSubmit={handleSubmitNote}
          className="mb-3 space-y-2 rounded-xl border border-line/80 bg-deck/45 p-3"
        >
          <label className="grid gap-1 text-[0.74rem] text-ink">
            <span className="font-medium">Note title</span>
            <input
              ref={titleInputRef}
              value={noteTitle}
              onChange={(e) => {
                setNoteTitle(e.target.value)
                if (noteError) setNoteError('')
              }}
              placeholder="e.g. Week 6 Lecture Notes"
              maxLength={200}
              disabled={isUploading}
              className="h-8 rounded-lg border border-line bg-surface px-2.5 text-[0.78rem] text-ink outline-none focus:border-amber/60 focus:ring-2 focus:ring-amber/20"
            />
          </label>
          <label className="grid gap-1 text-[0.74rem] text-ink">
            <span className="font-medium">Content</span>
            <textarea
              value={noteContent}
              onChange={(e) => {
                setNoteContent(e.target.value)
                if (noteError) setNoteError('')
              }}
              rows={4}
              placeholder="Paste syllabus text, assignment brief, or study notes…"
              disabled={isUploading}
              className="rounded-lg border border-line bg-surface px-2.5 py-2 text-[0.78rem] text-ink outline-none focus:border-amber/60 focus:ring-2 focus:ring-amber/20"
            />
          </label>
          {noteError && (
            <p role="alert" className="text-[0.72rem] text-coral">
              {noteError}
            </p>
          )}
          <div className="flex items-center justify-end gap-2">
            <button
              type="button"
              onClick={() => onToggleNoteForm?.(false)}
              className={BTN_QUIET}
              disabled={isUploading}
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={isUploading}
              className={cx(BTN_PRIMARY, 'px-2.5 py-1 text-[0.72rem]')}
            >
              {isUploading ? 'Saving…' : 'Save & index'}
            </button>
          </div>
        </form>
      )}

      {error && (
        <div
          role="alert"
          className="mb-3 flex items-center justify-between gap-2 rounded-xl border border-coral/30 bg-coral/10 px-3 py-2 text-[0.74rem] text-coral"
        >
          <span className="min-w-0 flex-1">{error.message || 'Could not load documents.'}</span>
          {onRetryLoad && (
            <button
              type="button"
              onClick={onRetryLoad}
              className="shrink-0 font-mono text-[0.6rem] tracking-[0.1em] uppercase underline"
            >
              Retry
            </button>
          )}
        </div>
      )}

      {selectedDocIds.length > 0 && (
        <div className="mb-2.5 flex items-center justify-between gap-2 rounded-lg border border-amber/30 bg-amber/10 px-2.5 py-1.5 text-[0.72rem] text-ink">
          <span>
            Filtering Q&amp;A to <b>{selectedDocIds.length}</b> selected
          </span>
          <button
            type="button"
            onClick={onClearSelectedDocs}
            className="font-mono text-[0.58rem] tracking-[0.1em] text-amber uppercase hover:underline"
          >
            All docs
          </button>
        </div>
      )}

      <div className="ffd-chat-log min-h-0 flex-1 space-y-2 overflow-y-auto pr-1">
        {!isLoading && documents.length === 0 && !error && (
          <div className="rounded-xl border border-dashed border-line/80 bg-deck/25 px-3 py-4 text-center">
            <p className="text-[0.78rem] font-medium text-ink">No documents uploaded yet</p>
            <p className="mt-1 text-[0.72rem] leading-snug text-dim">
              {uploadsEnabled
                ? 'Upload a PDF, DOCX, TXT, MD, or PNG/JPG image (OCR), or paste study notes to ask grounded questions.'
                : 'Document uploads are temporarily unavailable in this environment.'}
            </p>
          </div>
        )}

        {documents.map((doc) => {
          const isReady = doc.status === 'ready'
          const isSelected = selectedDocIds.includes(doc.id)
          const isDeleting = deletingId === doc.id
          const sizeLabel = formatBytes(doc.sizeBytes)

          return (
            <div
              key={doc.id}
              className={cx(
                'flex items-start gap-2 rounded-xl border px-2.5 py-2 transition',
                isSelected
                  ? 'border-amber/50 bg-amber/10'
                  : 'border-line/70 bg-deck/35 hover:border-line',
              )}
            >
              <input
                type="checkbox"
                checked={isSelected}
                disabled={!isReady}
                onChange={() => onToggleSelectDoc?.(doc.id)}
                aria-label={`Scope document Q&A to ${doc.title}`}
                className="mt-1 h-3.5 w-3.5 shrink-0 accent-amber disabled:opacity-40"
              />
              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className="truncate text-[0.78rem] font-semibold text-ink">
                    {doc.title}
                  </span>
                  <span
                    className={cx(
                      'rounded-md border px-1.5 py-0.5 font-mono text-[0.52rem] tracking-[0.08em] uppercase',
                      STATUS_BADGE[doc.status] || 'border-line text-dim',
                    )}
                  >
                    {doc.status}
                  </span>
                </div>
                <div className="mt-0.5 flex flex-wrap items-center gap-x-2 gap-y-0.5 font-mono text-[0.56rem] text-dim">
                  {doc.filename && <span className="max-w-[140px] truncate">{doc.filename}</span>}
                  {sizeLabel && <span>{sizeLabel}</span>}
                  {typeof doc.chunkCount === 'number' && doc.chunkCount > 0 && (
                    <span>{doc.chunkCount} {doc.chunkCount === 1 ? 'chunk' : 'chunks'}</span>
                  )}
                </div>
                {doc.status === 'failed' && doc.error && (
                  <p className="mt-1 text-[0.68rem] text-coral">{doc.error}</p>
                )}
              </div>
              <button
                type="button"
                onClick={() => onDeleteDocument?.(doc.id, doc.title)}
                disabled={isDeleting}
                aria-label={`Delete ${doc.title}`}
                title="Delete document"
                className="grid h-7 w-7 shrink-0 place-items-center rounded-lg text-dim transition hover:bg-coral/10 hover:text-coral disabled:opacity-40"
              >
                <TrashIcon className="h-3.5 w-3.5" />
              </button>
            </div>
          )
        })}
      </div>

      <p className="mt-2.5 shrink-0 font-mono text-[0.54rem] tracking-[0.1em] text-dim uppercase">
        {uploadsEnabled
          ? `PDF · DOCX · TXT · MD · PNG/JPG (OCR) · Max ${maxUploadMb} MB`
          : 'Document uploads disabled · read-only mode'}
      </p>
    </Panel>
  )
}

export function ChatSection({
  messages,
  chatInput,
  onChatInput,
  onSend,
  onAsk,
  logRef,
  variant = 'panel',
  pending = false,
  chatMode = 'planner',
  onChatModeChange,
  onTriggerUpload,
  onOpenNoteForm,
  documentsProps,
}) {
  const [attachMenuOpen, setAttachMenuOpen] = useState(false)
  const [mobileDocsOpen, setMobileDocsOpen] = useState(false)
  const attachMenuRef = useRef(null)
  const attachButtonRef = useRef(null)

  useEffect(() => {
    if (typeof document === 'undefined') return undefined
    const onKeyDown = (event) => {
      if (event.key === 'Escape') {
        setAttachMenuOpen(false)
      }
    }
    const onPointerDown = (event) => {
      if (
        attachMenuRef.current &&
        !attachMenuRef.current.contains(event.target) &&
        attachButtonRef.current &&
        !attachButtonRef.current.contains(event.target)
      ) {
        setAttachMenuOpen(false)
      }
    }
    document.addEventListener('keydown', onKeyDown)
    document.addEventListener('pointerdown', onPointerDown)
    return () => {
      document.removeEventListener('keydown', onKeyDown)
      document.removeEventListener('pointerdown', onPointerDown)
    }
  }, [])

  if (variant === 'full') {
    const isDocsMode = chatMode === 'documents'
    const quickPrompts = isDocsMode ? DOCUMENT_QUICK_PROMPTS : PLANNER_QUICK_PROMPTS
    const readyDocs = (documentsProps?.documents ?? []).filter((d) => d.status === 'ready')
    const selectedIds = documentsProps?.selectedDocIds ?? []
    const isUploading = Boolean(documentsProps?.isUploading)
    const uploadsEnabled = documentsProps?.uploadsEnabled ?? true

    const modeSwitcher = onChatModeChange ? (
      <div
        role="tablist"
        aria-label="Assistant mode"
        className="inline-flex items-center rounded-lg border border-line bg-deck/70 p-0.5"
      >
        <button
          type="button"
          role="tab"
          aria-selected={!isDocsMode}
          onClick={() => onChatModeChange('planner')}
          className={cx(
            'rounded-md px-2.5 py-1 font-mono text-[0.58rem] font-semibold tracking-[0.1em] uppercase transition',
            !isDocsMode
              ? 'bg-amber text-white'
              : 'text-dim hover:text-ink',
          )}
        >
          Planner
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={isDocsMode}
          onClick={() => onChatModeChange('documents')}
          className={cx(
            'inline-flex items-center gap-1.5 rounded-md px-2.5 py-1 font-mono text-[0.58rem] font-semibold tracking-[0.1em] uppercase transition',
            isDocsMode
              ? 'bg-amber text-white'
              : 'text-dim hover:text-ink',
          )}
        >
          <span>Documents</span>
          {readyDocs.length > 0 && (
            <span
              className={cx(
                'rounded-full px-1.5 py-px text-[0.52rem]',
                isDocsMode ? 'bg-white/20 text-white' : 'bg-surface text-dim',
              )}
            >
              {readyDocs.length}
            </span>
          )}
        </button>
      </div>
    ) : null

    return (
      <div className="flex min-h-0 min-w-0 flex-1 flex-col gap-3">
        <div className="grid min-h-0 min-w-0 flex-1 grid-cols-1 gap-4 lg:grid-cols-[minmax(0,1.15fr)_minmax(0,0.85fr)]">
          <Panel
            id="sec-conversation"
            title={isDocsMode ? 'Ask your documents' : 'Conversation'}
            action={modeSwitcher}
            className="flex min-h-0 min-w-0 flex-col"
          >
            {isDocsMode && (
              <div className="mb-3 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-line/80 bg-deck/50 px-3 py-2 text-[0.74rem]">
                {readyDocs.length === 0 ? (
                  <>
                    <span className="text-dim">
                      {uploadsEnabled
                        ? 'Upload a document or paste notes to ask grounded questions.'
                        : 'Document uploads are disabled in this environment.'}
                    </span>
                    {uploadsEnabled && (
                      <button
                        type="button"
                        onClick={() => onTriggerUpload?.('all')}
                        disabled={isUploading}
                        className="font-mono text-[0.58rem] font-semibold tracking-[0.1em] text-amber uppercase hover:underline"
                      >
                        {isUploading ? 'Indexing…' : 'Upload now'}
                      </button>
                    )}
                  </>
                ) : selectedIds.length > 0 ? (
                  <>
                    <span className="text-ink">
                      Searching <b>{selectedIds.length}</b> selected{' '}
                      {selectedIds.length === 1 ? 'document' : 'documents'}
                    </span>
                    <button
                      type="button"
                      onClick={() => documentsProps?.onClearSelectedDocs?.()}
                      className="font-mono text-[0.58rem] font-semibold tracking-[0.1em] text-amber uppercase hover:underline"
                    >
                      Search all ({readyDocs.length})
                    </button>
                  </>
                ) : (
                  <span className="text-dim">
                    Searching all <b className="text-ink">{readyDocs.length}</b> ready{' '}
                    {readyDocs.length === 1 ? 'document' : 'documents'} · select checkboxes to narrow scope
                  </span>
                )}
              </div>
            )}

            <div
              ref={logRef}
              role="log"
              aria-live="polite"
              aria-label="Planner conversation"
              className="ffd-chat-log min-h-0 flex-1 space-y-2.5 overflow-y-auto pr-1"
            >
              {messages.map((message, index) => (
                <MessageBubble key={`${message.role}-${index}`} message={message} />
              ))}
              {pending && (
                <TypingBubble
                  label={
                    isDocsMode
                      ? 'Searching documents and drafting reply'
                      : 'Assistant is thinking'
                  }
                />
              )}
            </div>

            <form
              className="mt-3 flex shrink-0 flex-wrap items-center gap-2"
              onSubmit={onSend}
              aria-label={isDocsMode ? 'Ask your documents' : 'Ask the planner'}
            >
              <div className="flex min-w-0 flex-1 items-center gap-1 rounded-xl border border-line bg-canvas/60 px-1.5 py-1">
                {uploadsEnabled && (
                  <div className="relative">
                    <button
                      ref={attachButtonRef}
                      type="button"
                      onClick={() => setAttachMenuOpen((o) => !o)}
                      aria-expanded={attachMenuOpen}
                      aria-haspopup="menu"
                      aria-label="Upload document, image, or paste note"
                      disabled={isUploading}
                      className="grid h-8 w-8 place-items-center rounded-lg text-dim transition hover:bg-deck/60 hover:text-ink disabled:opacity-45"
                    >
                      <PlusIcon className="h-4 w-4" />
                    </button>
                    {attachMenuOpen && (
                      <div
                        ref={attachMenuRef}
                        role="menu"
                        aria-label="Document options"
                        className="absolute bottom-full left-0 z-40 mb-2 w-60 rounded-xl border border-line/80 bg-surface p-1 shadow-[0_24px_60px_-30px_rgba(16,27,59,0.35)]"
                      >
                        <button
                          type="button"
                          role="menuitem"
                          onClick={() => {
                            setAttachMenuOpen(false)
                            onTriggerUpload?.('document')
                          }}
                          className="flex w-full items-center gap-2 rounded-lg px-2.5 py-2 text-left text-[0.8rem] text-ink transition hover:bg-deck/60"
                        >
                          <FileIcon className="h-4 w-4 text-amber" />
                          <span>Upload document (PDF, DOCX, TXT)</span>
                        </button>
                        <button
                          type="button"
                          role="menuitem"
                          onClick={() => {
                            setAttachMenuOpen(false)
                            onTriggerUpload?.('image')
                          }}
                          className="flex w-full items-center gap-2 rounded-lg px-2.5 py-2 text-left text-[0.8rem] text-ink transition hover:bg-deck/60"
                        >
                          <ImageIcon className="h-4 w-4 text-amber" />
                          <span>Upload image (OCR)</span>
                        </button>
                        <button
                          type="button"
                          role="menuitem"
                          onClick={() => {
                            setAttachMenuOpen(false)
                            setMobileDocsOpen(true)
                            onOpenNoteForm?.()
                          }}
                          className="flex w-full items-center gap-2 rounded-lg px-2.5 py-2 text-left text-[0.8rem] text-ink transition hover:bg-deck/60"
                        >
                          <NoteIcon className="h-4 w-4 text-amber" />
                          <span>Paste text note</span>
                        </button>
                      </div>
                    )}
                  </div>
                )}
                <label htmlFor="ffd-chat-input-full" className="sr-only">
                  {isDocsMode ? 'Ask about your documents' : 'Message the planner'}
                </label>
                <input
                  id="ffd-chat-input-full"
                  value={chatInput}
                  onChange={(e) => onChatInput(e.target.value)}
                  placeholder={
                    pending
                      ? isDocsMode
                        ? 'Searching your documents…'
                        : 'Thinking…'
                      : isDocsMode
                        ? 'Ask a question grounded in your documents…'
                        : 'Ask about your week, deadlines, or workload…'
                  }
                  autoComplete="off"
                  maxLength={1000}
                  disabled={pending}
                  className="min-w-0 flex-1 border-0 bg-transparent px-2 py-1 text-[0.84rem] text-ink placeholder:text-dim outline-none disabled:cursor-not-allowed"
                />
              </div>
              <button
                type="submit"
                className={BTN_PRIMARY}
                aria-label="Send message"
                disabled={pending || !chatInput.trim()}
              >
                <SendIcon className="h-3.5 w-3.5" />
                <span className="hidden sm:inline">Send</span>
              </button>
            </form>
            <p className="mt-1.5 shrink-0 font-mono text-[0.54rem] tracking-[0.1em] text-dim uppercase">
              {isDocsMode
                ? 'Grounded in your uploaded documents · replies include source citations'
                : 'Grounded in your planner tasks, schedule, and deadline risks'}
            </p>
          </Panel>

          <div className="flex min-w-0 flex-col gap-2 lg:hidden">
            <div className="flex min-w-0 items-center justify-between gap-2">
              <div className="ffd-nav-scroll flex min-w-0 flex-1 gap-1.5 overflow-x-auto pb-1">
                {quickPrompts.map((prompt) => (
                  <button
                    key={prompt}
                    type="button"
                    onClick={() => onAsk(prompt)}
                    disabled={pending}
                    className="shrink-0 rounded-full border border-line px-3 py-1 text-[0.7rem] font-semibold text-dim transition hover:border-amber/50 hover:text-amber disabled:cursor-not-allowed disabled:opacity-50"
                  >
                    {prompt}
                  </button>
                ))}
              </div>
              {documentsProps && (
                <button
                  type="button"
                  onClick={() => setMobileDocsOpen((open) => !open)}
                  aria-expanded={mobileDocsOpen}
                  className={cx(BTN, 'shrink-0 px-2.5 py-1 text-[0.7rem]')}
                >
                  Docs ({readyDocs.length})
                </button>
              )}
            </div>

            {mobileDocsOpen && documentsProps && (
              <DocumentsPanel
                {...documentsProps}
                panelId="sec-documents-mobile"
                onTriggerUpload={onTriggerUpload}
                className="max-h-[42vh]"
              />
            )}
          </div>

          <div className="hidden min-h-0 flex-col gap-4 lg:flex">
            <Panel id="sec-quick-prompts" title="Quick prompts" hint={isDocsMode ? 'Documents' : 'Planner'} className="shrink-0">
              <div className="flex flex-wrap gap-1.5">
                {quickPrompts.map((prompt) => (
                  <button
                    key={prompt}
                    type="button"
                    onClick={() => onAsk(prompt)}
                    disabled={pending}
                    className="min-h-[28px] rounded-full border border-line px-3 py-1 text-[0.72rem] font-semibold text-dim transition hover:border-amber/50 hover:text-amber disabled:cursor-not-allowed disabled:opacity-50"
                  >
                    {prompt}
                  </button>
                ))}
              </div>
            </Panel>

            {documentsProps && (
              <DocumentsPanel
                {...documentsProps}
                panelId="sec-documents"
                onTriggerUpload={onTriggerUpload}
              />
            )}
          </div>
        </div>
      </div>
    )
  }

  return (
    <Panel id="sec-chat" title="Planner chat" hint="AI helper">
      <div
        ref={logRef}
        role="log"
        aria-live="polite"
        aria-label="Planner conversation"
        className="ffd-chat-log h-[250px] space-y-2.5 overflow-y-auto pr-1"
      >
        {messages.map((message, index) => (
          <MessageBubble key={`${message.role}-${index}`} message={message} compact />
        ))}
        {pending && <TypingBubble />}
      </div>

      <div className="mt-3 flex flex-wrap gap-1.5">
        {PLANNER_QUICK_PROMPTS.map((prompt) => (
          <button
            key={prompt}
            type="button"
            onClick={() => onAsk(prompt)}
            disabled={pending}
            className="min-h-[26px] rounded-full border border-line px-3 py-1 text-[0.68rem] font-semibold text-dim transition hover:border-amber/50 hover:text-amber disabled:cursor-not-allowed disabled:opacity-50"
          >
            {prompt}
          </button>
        ))}
      </div>

      <form className="mt-3 flex gap-2" onSubmit={onSend} aria-label="Ask the planner">
        <label htmlFor="ffd-chat-input" className="sr-only">
          Message the planner
        </label>
        <input
          id="ffd-chat-input"
          value={chatInput}
          onChange={(e) => onChatInput(e.target.value)}
          placeholder={pending ? 'Thinking…' : 'Ask about your week...'}
          autoComplete="off"
          maxLength={400}
          disabled={pending}
          className={`${CHAT_FIELD} disabled:cursor-not-allowed`}
        />
        <button
          type="submit"
          className={BTN_PRIMARY}
          aria-label="Send message"
          disabled={pending || !chatInput.trim()}
        >
          <SendIcon className="h-3.5 w-3.5" />
          <span className="hidden sm:inline">Send</span>
        </button>
      </form>

      <p className="mt-2 font-mono text-[0.56rem] tracking-[0.1em] text-dim uppercase">
        Replies use your planner context
      </p>
    </Panel>
  )
}

export function NotificationsSection({ notes, read, unread, onRead, onMarkAll }) {
  return (
    <Panel
      id="sec-notes"
      title="Notifications"
      hint={unread === 0 ? 'All read' : `${unread} unread`}
      action={
        <button
          type="button"
          className={BTN_QUIET}
          onClick={onMarkAll}
          disabled={unread === 0}
        >
          Mark all read
        </button>
      }
    >
      <ul>
        {notes.map((note) => {
          const isRead = Boolean(read[note.id])
          const label = `${note.lead ? `${note.lead} ` : ''}${note.text}`
          return (
            <li
              key={note.id}
              className="border-t border-line/60 py-1 first:border-t-0 first:pt-0 last:pb-0"
            >
              <button
                type="button"
                onClick={() => onRead(note.id)}
                aria-label={`${isRead ? 'Read' : 'Unread, mark as read'}: ${label}`}
                className="grid min-h-6 w-full grid-cols-[8px_minmax(0,1fr)] items-start gap-2.5 rounded py-1 text-left transition hover:bg-deck/35"
              >
                <span
                  aria-hidden="true"
                  className={cx(
                    'mt-1.5 h-2 w-2 rounded-full',
                    isRead ? 'border border-line bg-transparent' : 'bg-amber',
                  )}
                />
                <span className="min-w-0">
                  <span
                    className={cx(
                      'block text-[0.76rem] leading-snug',
                      isRead ? 'text-dim' : 'text-ink',
                    )}
                  >
                    {note.lead && (
                      <b className={cx('font-semibold', isRead ? 'text-dim' : 'text-ink')}>
                        {note.lead}{' '}
                      </b>
                    )}
                    {note.text}
                  </span>
                  <span className="mt-1 block font-mono text-[0.58rem] tracking-[0.1em] text-dim uppercase">
                    {note.when}
                  </span>
                </span>
              </button>
            </li>
          )
        })}
      </ul>
    </Panel>
  )
}
