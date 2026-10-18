import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { atlasApi } from '../api/atlas'
import type { Board, BoardVariable, ReorderItem } from '../types/board'
import type { Card } from '../types/card'

const BOARDS = 'boards'
const LIBRARY = 'library'

export function useBoards() {
  return useQuery({ queryKey: [BOARDS], queryFn: () => atlasApi.listBoards() })
}

export function useLibrary() {
  return useQuery({ queryKey: [LIBRARY], queryFn: () => atlasApi.getLibrary() })
}

function useBoardsMutation<V, D = unknown>(fn: (vars: V) => Promise<D>) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: fn,
    onSuccess: () => { qc.invalidateQueries({ queryKey: [BOARDS] }) },
  })
}

export const useCreateBoard = () => useBoardsMutation((name: string) => atlasApi.createBoard(name))
export const useExamplesBoard = () => useBoardsMutation(() => atlasApi.examplesBoard())
export const useQuestionsBoard = () => useBoardsMutation(() => atlasApi.questionsBoard())
export const useRenameBoard = () => useBoardsMutation(({ id, name }: { id: string; name: string }) => atlasApi.renameBoard(id, name))
export const useDeleteBoard = () => useBoardsMutation((id: string) => atlasApi.deleteBoard(id))
export const useMoveBoard = () => useBoardsMutation(({ id, groupId }: { id: string; groupId: string | null }) => atlasApi.moveBoard(id, groupId))
export const useAddCard = () => useBoardsMutation(({ boardId, key }: { boardId: string; key: string }) => atlasApi.addCard(boardId, key))
export const useRemoveCard = () => useBoardsMutation((cardId: string) => atlasApi.removeCard(cardId))
export const useDuplicateCard = () => useBoardsMutation((cardId: string) => atlasApi.duplicateCard(cardId))
export const useRefreshCard = () => useBoardsMutation((cardId: string) => atlasApi.refreshCard(cardId))
export const useResizeCard = () =>
  useBoardsMutation(({ cardId, span }: { cardId: string; span: Card['span'] }) => atlasApi.resizeCard(cardId, span))
export const useReorderCards = () => useBoardsMutation(({ boardId, items }: { boardId: string; items: ReorderItem[] }) => atlasApi.reorderCards(boardId, items))

/** Saves a board's variables, showing the new values at once: the cards reload on the
 *  change, not when the save comes back. */
export function useSetBoardVariables() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ boardId, variables }: { boardId: string; variables: BoardVariable[] }) =>
      atlasApi.setBoardVariables(boardId, variables),
    onMutate: ({ boardId, variables }) => {
      qc.setQueryData<Board[]>([BOARDS], (prev) => prev?.map((b) => (b.id === boardId ? { ...b, variables } : b)))
    },
    onSettled: () => { qc.invalidateQueries({ queryKey: [BOARDS] }) },
  })
}
