export interface AlertDetail {
  summary: string
  stats: [string, string][]
  series: number[]
  seriesLabel: string
  actions: string[]
}

export interface Alert {
  id: string
  sev: 'high' | 'med' | 'low'
  icon: string
  title: string
  meta: string
  time: string
  unread: boolean
  detail: AlertDetail
}
