import { apiClient } from '../lib/api'
import type { Card, MetricBinding, ReportBinding } from '../types/card'
import type { Board, BoardGroup, BoardVariable, LibraryGroup, Prefs, PrefsUpdate, ReorderItem } from '../types/board'
import type { Alert } from '../types/alert'
import type { AssistantResponse } from '../types/chat'

export const atlasApi = {
  // boards
  listBoards: () => apiClient.get<Board[]>('/boards'),
  createBoard: (name: string, icon = 'grid') => apiClient.post<Board>('/boards', { name, icon }),
  renameBoard: (id: string, name: string) => apiClient.patch<Board>(`/boards/${id}`, { name }),
  deleteBoard: (id: string) => apiClient.delete(`/boards/${id}`),
  moveBoard: (id: string, groupId: string | null) => apiClient.patch<Board>(`/boards/${id}/group`, { group_id: groupId }),
  examplesBoard: () => apiClient.post<Board>('/boards/examples'),
  questionsBoard: () => apiClient.post<Board>('/boards/questions'),
  setBoardVariables: (id: string, variables: BoardVariable[]) =>
    apiClient.put<Board>(`/boards/${id}/variables`, { variables }),
  // board groups
  listGroups: () => apiClient.get<BoardGroup[]>('/groups'),
  createGroup: (name: string) => apiClient.post<BoardGroup>('/groups', { name }),
  renameGroup: (id: string, name: string) => apiClient.patch<BoardGroup>(`/groups/${id}`, { name }),
  deleteGroup: (id: string) => apiClient.delete(`/groups/${id}`),
  // library
  getLibrary: () => apiClient.get<LibraryGroup[]>('/library'),
  // cards
  addCard: (boardId: string, key: string) => apiClient.post<Card>(`/boards/${boardId}/cards`, { key }),
  reorderCards: (boardId: string, items: ReorderItem[]) => apiClient.patch<Card[]>(`/boards/${boardId}/cards`, items),
  refreshCard: (cardId: string) => apiClient.patch<Card>(`/cards/${cardId}`, { refresh: true }),
  resizeCard: (cardId: string, span: Card['span']) => apiClient.patch<Card>(`/cards/${cardId}`, { span }),
  bindCard: (cardId: string, patch: { title?: string; type?: string; metric_binding: MetricBinding }) =>
    apiClient.patch<Card>(`/cards/${cardId}`, patch),
  unbindCard: (cardId: string) =>
    apiClient.patch<Card>(`/cards/${cardId}`, { metric_binding: null }),
  // A report card is a table: the other two bindings are cleared so they cannot win.
  bindReport: (cardId: string, { title, binding, span }: { title: string; binding: ReportBinding; span?: Card['span'] }) =>
    apiClient.patch<Card>(`/cards/${cardId}`, {
      type: 'table', title, report_binding: binding, metric_binding: null, query_binding: null,
      ...(span ? { span } : {}),
    }),
  unbindReport: (cardId: string) =>
    apiClient.patch<Card>(`/cards/${cardId}`, { report_binding: null }),
  duplicateCard: (cardId: string) => apiClient.post<Card>(`/cards/${cardId}/duplicate`),
  removeCard: (cardId: string) => apiClient.delete(`/cards/${cardId}`),
  // prefs
  getPrefs: () => apiClient.get<Prefs>('/prefs'),
  updatePrefs: (patch: PrefsUpdate) => apiClient.patch<Prefs>('/prefs', patch),
  // alerts
  listAlerts: () => apiClient.get<Alert[]>('/alerts'),
  markAllRead: () => apiClient.patch<{ status: string }>('/alerts/read-all'),
  markRead: (id: string) => apiClient.patch<{ status: string }>(`/alerts/${id}/read`),
  // assistant
  sendAssistantMessage: (text: string, boardId: string) =>
    apiClient.post<AssistantResponse>('/assistant/message', { text, board_id: boardId }),
}
