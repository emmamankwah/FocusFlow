import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { plannerApi } from './plannerApi'

const KEY = ['planner']

export function usePlanner() {
  const queryClient = useQueryClient()
  const invalidate = () => queryClient.invalidateQueries({ queryKey: KEY })

  const tasks = useQuery({
    queryKey: [...KEY, 'tasks'],
    queryFn: plannerApi.listTasks,
  })
  const plan = useQuery({
    queryKey: [...KEY, 'plan'],
    queryFn: plannerApi.getPlan,
  })
  const schedule = useQuery({
    queryKey: [...KEY, 'schedule'],
    queryFn: () => plannerApi.getSchedule(),
  })
  const progress = useQuery({
    queryKey: [...KEY, 'progress'],
    queryFn: () => plannerApi.getProgress(7),
  })
  const settings = useQuery({
    queryKey: [...KEY, 'settings'],
    queryFn: plannerApi.getSettings,
  })
  const availability = useQuery({
    queryKey: [...KEY, 'availability'],
    queryFn: plannerApi.getAvailability,
  })
  const events = useQuery({
    queryKey: [...KEY, 'events'],
    queryFn: plannerApi.listEvents,
  })

  const createTask = useMutation({
    mutationFn: plannerApi.createTask,
    onSuccess: invalidate,
  })
  const updateTask = useMutation({
    mutationFn: ({ id, body }) => plannerApi.updateTask(id, body),
    onSuccess: invalidate,
  })
  const deleteTask = useMutation({
    mutationFn: ({ id }) => plannerApi.deleteTask(id),
    onSuccess: invalidate,
  })
  const completeTask = useMutation({
    mutationFn: ({ id, body }) => plannerApi.completeTask(id, body),
    onSuccess: invalidate,
  })
  const generate = useMutation({
    mutationFn: plannerApi.generate,
    onSuccess: invalidate,
  })
  const createBlock = useMutation({
    mutationFn: plannerApi.createBlock,
    onSuccess: invalidate,
  })
  const updateBlock = useMutation({
    mutationFn: ({ id, body }) => plannerApi.updateBlock(id, body),
    onSuccess: invalidate,
  })
  const deleteBlock = useMutation({
    mutationFn: ({ id }) => plannerApi.deleteBlock(id),
    onSuccess: invalidate,
  })
  const completeBlock = useMutation({
    mutationFn: ({ id, body }) => plannerApi.completeBlock(id, body),
    onSuccess: invalidate,
  })
  const updateSettings = useMutation({
    mutationFn: plannerApi.updateSettings,
    onSuccess: invalidate,
  })
  const updateAvailability = useMutation({
    mutationFn: plannerApi.updateAvailability,
    onSuccess: invalidate,
  })
  const createEvent = useMutation({
    mutationFn: plannerApi.createEvent,
    onSuccess: invalidate,
  })
  const deleteEvent = useMutation({
    mutationFn: ({ id }) => plannerApi.deleteEvent(id),
    onSuccess: invalidate,
  })

  const error =
    tasks.error ||
    plan.error ||
    schedule.error ||
    progress.error ||
    settings.error ||
    availability.error ||
    events.error

  return {
    tasks: tasks.data?.tasks ?? [],
    blocks: schedule.data?.blocks ?? [],
    events: events.data?.events ?? [],
    plan: plan.data ?? {
      blocks: [],
      unscheduled: [],
      risks: [],
      generatedAt: null,
    },
    progress: progress.data ?? { days: [], totalHours: 0, averageHours: 0 },
    settings: settings.data ?? null,
    availability: availability.data?.windows ?? [],
    isLoading: tasks.isLoading || plan.isLoading || schedule.isLoading,
    error: error ?? null,
    createTask: createTask.mutateAsync,
    updateTask: updateTask.mutateAsync,
    deleteTask: deleteTask.mutateAsync,
    completeTask: completeTask.mutateAsync,
    generate: generate.mutateAsync,
    createBlock: createBlock.mutateAsync,
    updateBlock: updateBlock.mutateAsync,
    deleteBlock: deleteBlock.mutateAsync,
    completeBlock: completeBlock.mutateAsync,
    updateSettings: updateSettings.mutateAsync,
    updateAvailability: updateAvailability.mutateAsync,
    createEvent: createEvent.mutateAsync,
    deleteEvent: deleteEvent.mutateAsync,
    refetch: invalidate,
  }
}
