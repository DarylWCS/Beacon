import { Icon } from '../ui/Icon'

/** The search box in a page header. Beacon has no search of its own: the assistant
 *  answers, so this opens the chat with the cursor in its box. */
export function SearchButton({ onClick }: { onClick: () => void }) {
  return (
    <button type="button" className="search-btn" onClick={onClick}>
      <Icon name="search" size={16} />
      <span>Search or ask Beacon</span>
    </button>
  )
}
