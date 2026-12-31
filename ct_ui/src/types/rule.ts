/** Something Beacon does when a condition is met. There is no rules API yet, so the AI
 *  rules page keeps these itself. */
export interface Rule {
  id: string
  /** The rule as a sentence. **bold** marks the measure and the value. */
  sentence: string
  mode: 'ask_first' | 'auto'
  enabled: boolean
  /** "last ran 8m ago for SKU-9402" */
  last_run_note?: string | null
  /** A rule Beacon proposes. Shown in the wash with "Turn on" and "Dismiss". */
  suggested?: boolean
  suggested_reason?: string | null
}
