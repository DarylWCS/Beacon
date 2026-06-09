import { describe, it, expect, vi, beforeEach } from 'vitest'
import { atlasApi } from './atlas'
import { apiClient } from '../lib/api'

beforeEach(() => vi.restoreAllMocks())

describe('atlasApi', () => {
  it('listBoards GETs /boards', async () => {
    const spy = vi.spyOn(apiClient, 'get').mockResolvedValue([])
    await atlasApi.listBoards()
    expect(spy).toHaveBeenCalledWith('/boards')
  })
  it('addCard POSTs the key to the board cards path', async () => {
    const spy = vi.spyOn(apiClient, 'post').mockResolvedValue({})
    await atlasApi.addCard('b1', 'otd')
    expect(spy).toHaveBeenCalledWith('/boards/b1/cards', { key: 'otd' })
  })
  it('reorderCards PATCHes the board cards path with the order array', async () => {
    const spy = vi.spyOn(apiClient, 'patch').mockResolvedValue([])
    await atlasApi.reorderCards('b1', [{ id: 'c1', position: 0 }])
    expect(spy).toHaveBeenCalledWith('/boards/b1/cards', [{ id: 'c1', position: 0 }])
  })
  it('refreshCard PATCHes /cards/:id with refresh:true', async () => {
    const spy = vi.spyOn(apiClient, 'patch').mockResolvedValue({})
    await atlasApi.refreshCard('c1')
    expect(spy).toHaveBeenCalledWith('/cards/c1', { refresh: true })
  })
  it('duplicateCard POSTs /cards/:id/duplicate', async () => {
    const spy = vi.spyOn(apiClient, 'post').mockResolvedValue({})
    await atlasApi.duplicateCard('c1')
    expect(spy).toHaveBeenCalledWith('/cards/c1/duplicate')
  })
  it('listAlerts GETs /alerts', async () => {
    const spy = vi.spyOn(apiClient, 'get').mockResolvedValue([])
    await atlasApi.listAlerts()
    expect(spy).toHaveBeenCalledWith('/alerts')
  })
  it('markAllRead PATCHes /alerts/read-all', async () => {
    const spy = vi.spyOn(apiClient, 'patch').mockResolvedValue({ status: 'ok' })
    await atlasApi.markAllRead()
    expect(spy).toHaveBeenCalledWith('/alerts/read-all')
  })
  it('markRead PATCHes /alerts/:id/read', async () => {
    const spy = vi.spyOn(apiClient, 'patch').mockResolvedValue({ status: 'ok' })
    await atlasApi.markRead('a1')
    expect(spy).toHaveBeenCalledWith('/alerts/a1/read')
  })
  it('sendAssistantMessage POSTs text + board_id to /assistant/message', async () => {
    const spy = vi.spyOn(apiClient, 'post').mockResolvedValue({ trace: [], reply: '', card: null, chips: null })
    await atlasApi.sendAssistantMessage('on-time delivery', 'b1')
    expect(spy).toHaveBeenCalledWith('/assistant/message', { text: 'on-time delivery', board_id: 'b1' })
  })
})
