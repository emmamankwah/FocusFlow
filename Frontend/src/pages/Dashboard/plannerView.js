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
      type: block.kind === 'focus' ? 'focus' : 'rest',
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
    label: fmtWeekday(addDays(today, index - 7)),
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
  const blockByTask = new Map(
    blocks.filter((block) => block.taskId).map((block) => [block.taskId, block]),
  )

  return tasks
    .filter((task) => task.status !== 'done' && task.status !== 'archived')
    .map((task) => {
      const block = blockByTask.get(task.id)
      return {
        id: task.id,
        title: task.title,
        course: task.course || '',
        due: task.dueAt ? new Date(task.dueAt).toISOString().slice(0, 10) : '',
        est: task.estimatedMinutes,
        notes: '',
        type: 'focus',
        status: block ? 'scheduled' : 'inbox',
        scheduledAt: block ? clock(block.startAt) : '',
      }
    })
    .sort((a, b) => (a.status === b.status ? 0 : a.status === 'inbox' ? -1 : 1))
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
