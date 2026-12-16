import { addDays, dayKey, fmtDate, fmtWeekday, riskLabel, riskLevel } from './data.js'

function minutesBetween(startAt, endAt) {
  return Math.max(1, Math.round((new Date(endAt) - new Date(startAt)) / 60000))
}

function clock(iso) {
  return new Date(iso).toLocaleTimeString('en-GB', {
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  })
}

export function blocksForDay(blocks = [], day = new Date()) {
  const key = dayKey(day)
  return blocks.filter(
    (block) => dayKey(new Date(block.startAt)) === key,
  )
}

export function toScheduleTasks(blocks = []) {
  return [...blocks]
    .map((block) => ({
      id: `block-${block.id}`,
      blockId: block.id,
      taskId: block.taskId,
      startAt: block.startAt,
      t: clock(block.startAt),
      dur: minutesBetween(block.startAt, block.endAt),
      title: block.title,
      meta:
        block.kind === 'break'
          ? 'Recovery break'
          : block.kind === 'rest'
            ? 'Rest and recovery'
            : block.reason ||
              (block.source === 'manual' ? 'Added by you' : 'Scheduled by FocusFlow'),
      type: block.kind === 'focus' ? 'focus' : block.kind === 'break' ? 'break' : 'rest',
      status: block.status,
      custom: block.source === 'manual',
      sub: block.kind === 'focus' ? block.reason || undefined : undefined,
    }))
    .sort((a, b) => new Date(a.startAt) - new Date(b.startAt))
}

export function doneMap(tasks = []) {
  return Object.fromEntries(
    tasks.filter((task) => task.status === 'completed').map((task) => [task.id, true]),
  )
}

export function toRisks(plan) {
  const now = Date.now()
  return [...(plan?.risks || [])]
    .map((risk) => {
      const due = risk.dueAt ? new Date(risk.dueAt) : null
      return {
        id: risk.taskId,
        n: risk.title,
        due: due ? fmtDate(due) : 'No due date',
        dueAt: risk.dueAt,
        p: risk.risk,
        why: risk.reason,
        off: due ? Math.max(0, Math.ceil((due.getTime() - now) / 86400000)) : 0,
        level: riskLevel(risk.risk),
        label: riskLabel(risk.risk),
      }
    })
    .sort((a, b) => b.p - a.p)
}

export function toChart(progress, today = new Date()) {
  const days = progress?.days || []
  if (days.length) {
    return days.map((day) => ({
      hours: day.hours,
      label: fmtWeekday(new Date(`${day.date}T12:00:00`)),
    }))
  }
  return Array.from({ length: 7 }, (_, index) => ({
    hours: 0,
    label: fmtWeekday(addDays(today, index - 6)),
  }))
}

export function toNotes(plan, risks) {
  const notes = []
  const highRisk = risks.filter((risk) => risk.p >= 60)
  highRisk.slice(0, 2).forEach((risk) => {
    notes.push({
      id: `risk-${risk.id}`,
      lead: `${risk.n} is high risk.`,
      text: 'Open suggestions to add an extra block.',
      when: 'Today',
    })
  })

  if (plan?.unscheduled?.length) {
    notes.push({
      id: 'unscheduled',
      text: `${plan.unscheduled.length} task${
        plan.unscheduled.length === 1 ? '' : 's'
      } could not be fully scheduled. Re-plan to fit them.`,
      when: 'Today',
    })
  }

  if (notes.length === 0) {
    notes.push({
      id: 'clear',
      text: 'Your plan fits before every deadline. Keep the momentum.',
      when: 'Today',
    })
  }

  return notes
}

export function toSuggestions(plan, risks) {
  const suggestions = []
  if (plan?.unscheduled?.length) {
    const first = plan.unscheduled[0]
    suggestions.push({
      id: 's-unscheduled',
      h: `Re-plan to fit ${first.title}`,
      p: `${first.remainingMinutes} min could not be placed before the deadline.`,
      yes: 'Re-plan now',
      ok: 'Plan regenerated with the latest availability.',
      action: 'generate',
    })
  }

  const highRisk = risks.find((risk) => risk.p >= 60)
  if (highRisk) {
    suggestions.push({
      id: `s-risk-${highRisk.id}`,
      h: `Protect ${highRisk.n}`,
      p: `${highRisk.p}% risk. Re-planning adds the earliest available block.`,
      yes: 'Re-plan now',
      ok: 'Plan regenerated.',
      action: 'generate',
    })
  }

  if (suggestions.length === 0) {
    suggestions.push({
      id: 's-clear',
      h: 'Your plan fits your deadlines',
      p: 'No action needed right now. Refresh the plan if your week changed.',
      yes: 'Refresh plan',
      ok: 'Plan refreshed.',
      action: 'generate',
    })
  }

  return suggestions
}

export function toWorkQueue(tasks = [], blocks = []) {
  // Choose the earliest planned block per task so "Scheduled" displays the
  // next real session rather than the last block returned by the API.
  const blockByTask = new Map()
  const sortedBlocks = [...blocks]
    .filter((block) => block.taskId && block.status === 'planned')
    .sort((a, b) => new Date(a.startAt) - new Date(b.startAt))

  for (const block of sortedBlocks) {
    if (!blockByTask.has(block.taskId)) {
      blockByTask.set(block.taskId, block)
    }
  }

  return tasks
    .filter((task) => task.status !== 'done' && task.status !== 'archived')
    .map((task) => {
      const block = blockByTask.get(task.id)
      const dueDate = task.dueAt ? new Date(task.dueAt) : null
      return {
        id: task.id,
        title: task.title,
        course: task.course || '',
        due: dueDate ? dayKey(dueDate) : '',
        dueMs: dueDate ? dueDate.getTime() : Number.POSITIVE_INFINITY,
        est: task.estimatedMinutes,
        remaining: task.remainingMinutes ?? task.estimatedMinutes,
        priority: task.priority ?? 3,
        status: block ? 'scheduled' : 'inbox',
        scheduledAt: block ? `${fmtDate(new Date(block.startAt))} · ${clock(block.startAt)}` : '',
      }
    })
    .sort((a, b) => {
      if (a.status !== b.status) return a.status === 'inbox' ? -1 : 1
      if (a.dueMs !== b.dueMs) return a.dueMs - b.dueMs
      if (a.priority !== b.priority) return b.priority - a.priority
      return a.title.localeCompare(b.title)
    })
}

export function todayFocusMinutes(blocks = [], today = new Date()) {
  const key = dayKey(today)
  return blocks
    .filter(
      (block) =>
        block.kind === 'focus' &&
        block.status === 'completed' &&
        dayKey(new Date(block.startAt)) === key,
    )
    .reduce(
      (total, block) => total + minutesBetween(block.startAt, block.endAt),
      0,
    )
}

export function deriveWellbeingSignals(blocks = [], plan = null, progress = null, settings = null) {
  const hasRestBlock = blocks.some(
    (block) => (block.kind === 'rest' || block.kind === 'break') && block.status !== 'skipped',
  )
  const days = progress?.days || []
  const activeDays = days.filter((day) => day.hours > 0).length
  const restPlanned = hasRestBlock || (days.length > 0 && activeDays < days.length)

  const lateBlocks = blocks.filter((block) => {
    if (block.kind !== 'focus' || block.status === 'skipped') return false
    const startHour = new Date(block.startAt).getHours()
    const endHour = new Date(block.endAt).getHours()
    return startHour >= 22 || endHour >= 23 || endHour < 4
  }).length

  const dailyGoalHours = ((settings?.dailyGoalMinutes ?? 240) / 60)
  const avgHours = Number(progress?.averageHours ?? 0)
  const unscheduledCount = plan?.unscheduled?.length ?? 0

  const signals = [
    {
      tone: restPlanned ? 'cyan' : 'amber',
      text: hasRestBlock
        ? 'Recovery blocks are built into your current schedule'
        : activeDays === 0
          ? 'No study load logged in the last 7 days yet'
          : activeDays < days.length
            ? `${days.length - activeDays} lighter recovery day${days.length - activeDays === 1 ? '' : 's'} in the past week`
            : 'Focus logged every day for the past 7 days — schedule a rest block',
    },
    {
      tone: lateBlocks === 0 ? 'cyan' : 'amber',
      text:
        lateBlocks === 0
          ? 'No late-night focus sessions (after 22:00) on your schedule'
          : `${lateBlocks} late-night focus block${lateBlocks === 1 ? '' : 's'} scheduled after 22:00`,
    },
    {
      tone: unscheduledCount > 0 ? 'coral' : avgHours > dailyGoalHours * 1.25 ? 'amber' : 'cyan',
      text:
        unscheduledCount > 0
          ? `${unscheduledCount} task${unscheduledCount === 1 ? '' : 's'} currently overflow your available hours`
          : dailyGoalHours > 0
            ? `Averaging ${avgHours.toFixed(1)} h/day against your ${dailyGoalHours.toFixed(1)} h daily goal`
            : `Averaging ${avgHours.toFixed(1)} h/day of completed focus`,
    },
  ]

  return { restPlanned, signals }
}
