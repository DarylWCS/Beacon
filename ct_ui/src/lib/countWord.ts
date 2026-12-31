const WORDS = ['No', 'One', 'Two', 'Three', 'Four', 'Five', 'Six', 'Seven', 'Eight', 'Nine', 'Ten']

/** A count at the start of a sentence: a word up to ten, then the number. */
export function countWord(n: number): string {
  return WORDS[n] ?? String(n)
}
