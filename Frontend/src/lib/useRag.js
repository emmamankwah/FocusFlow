import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { RAG_MAX_UPLOAD_MB, isUploadsEnabledByEnv, ragApi } from './ragApi'

const DOCUMENTS_KEY = ['rag', 'documents']
const CONFIG_KEY = ['rag', 'config']

export function useRag() {
  const queryClient = useQueryClient()
  const invalidateDocuments = () =>
    queryClient.invalidateQueries({ queryKey: DOCUMENTS_KEY })

  const envFlag = isUploadsEnabledByEnv()

  const configQuery = useQuery({
    queryKey: CONFIG_KEY,
    queryFn: ragApi.getConfig,
    staleTime: 5 * 60_000,
    retry: false,
  })

  const documentsQuery = useQuery({
    queryKey: DOCUMENTS_KEY,
    queryFn: ragApi.listDocuments,
    retry: false,
    refetchInterval: (query) => {
      const docs = query.state.data?.documents
      return Array.isArray(docs) && docs.some((doc) => doc.status === 'processing')
        ? 3000
        : false
    },
  })

  const uploadMutation = useMutation({
    mutationFn: ragApi.uploadDocument,
    onSuccess: invalidateDocuments,
  })

  const createTextMutation = useMutation({
    mutationFn: ragApi.createTextDocument,
    onSuccess: invalidateDocuments,
  })

  const deleteMutation = useMutation({
    mutationFn: (id) => ragApi.deleteDocument(id),
    onSuccess: invalidateDocuments,
  })

  const queryMutation = useMutation({
    mutationFn: ragApi.queryDocuments,
  })

  const backendUploadsEnabled =
    typeof configQuery.data?.uploadsEnabled === 'boolean'
      ? configQuery.data.uploadsEnabled
      : typeof documentsQuery.data?.uploadsEnabled === 'boolean'
        ? documentsQuery.data.uploadsEnabled
        : true

  const uploadsEnabled =
    envFlag === false ? false : backendUploadsEnabled

  const maxUploadMb =
    typeof configQuery.data?.maxUploadMb === 'number' && configQuery.data.maxUploadMb > 0
      ? configQuery.data.maxUploadMb
      : RAG_MAX_UPLOAD_MB

  return {
    documents: documentsQuery.data?.documents ?? [],
    uploadsEnabled,
    maxUploadMb,
    isLoading: documentsQuery.isLoading,
    isFetching: documentsQuery.isFetching,
    error: documentsQuery.error ?? null,
    refetch: documentsQuery.refetch,

    uploadDocument: uploadMutation.mutateAsync,
    isUploading: uploadMutation.isPending || createTextMutation.isPending,

    createTextDocument: createTextMutation.mutateAsync,

    deleteDocument: deleteMutation.mutateAsync,
    deletingId: deleteMutation.isPending ? deleteMutation.variables : null,

    queryDocuments: queryMutation.mutateAsync,
    isQuerying: queryMutation.isPending,
  }
}
