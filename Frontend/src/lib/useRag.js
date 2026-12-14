import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ragApi } from './ragApi'

const DOCUMENTS_KEY = ['rag', 'documents']

export function useRag() {
  const queryClient = useQueryClient()
  const invalidateDocuments = () =>
    queryClient.invalidateQueries({ queryKey: DOCUMENTS_KEY })

  const documentsQuery = useQuery({
    queryKey: DOCUMENTS_KEY,
    queryFn: ragApi.listDocuments,
    retry: false,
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

  return {
    documents: documentsQuery.data?.documents ?? [],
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
