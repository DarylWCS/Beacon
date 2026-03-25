import { create } from 'zustand';

export type Theme = 'light' | 'dark' | 'smart';

interface ThemeState {
  theme: Theme;
  setTheme: (theme: Theme) => void;
  cycleTheme: () => void;
}

const THEME_ORDER: Theme[] = ['light', 'dark', 'smart'];

function applyTheme(theme: Theme) {
  document.documentElement.setAttribute('data-theme', theme);
}

const storedTheme = (localStorage.getItem('theme') as Theme) || 'light';
applyTheme(storedTheme);

export const useThemeStore = create<ThemeState>((set) => ({
  theme: storedTheme,

  setTheme: (theme: Theme) => {
    localStorage.setItem('theme', theme);
    applyTheme(theme);
    set({ theme });
  },

  cycleTheme: () => {
    set((state) => {
      const idx = THEME_ORDER.indexOf(state.theme);
      const next = THEME_ORDER[(idx + 1) % THEME_ORDER.length];
      localStorage.setItem('theme', next);
      applyTheme(next);
      return { theme: next };
    });
  },
}));
