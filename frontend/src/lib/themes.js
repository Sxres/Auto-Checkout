export const THEMES = [
  {
    id: 'sage',
    name: 'Sage',
    mode: 'light',
    swatches: ['#e2e5de', '#2a2a29', '#d4402b'],
  },
  {
    id: 'dracula',
    name: 'Dracula',
    mode: 'dark',
    swatches: ['#282a36', '#bd93f9', '#50fa7b'],
  },
  {
    id: 'tokyo',
    name: 'Tokyo Night',
    mode: 'dark',
    swatches: ['#1f2335', '#7aa2f7', '#9ece6a'],
  },
  {
    id: 'catppuccin',
    name: 'Catppuccin',
    mode: 'dark',
    swatches: ['#1e1e2e', '#cba6f7', '#a6e3a1'],
  },
  {
    id: 'nord',
    name: 'Nord',
    mode: 'dark',
    swatches: ['#2e3440', '#88c0d0', '#a3be8c'],
  },
  {
    id: 'gruvbox',
    name: 'Gruvbox',
    mode: 'dark',
    swatches: ['#282828', '#fe8019', '#b8bb26'],
  },
  {
    id: 'latte',
    name: 'Latte',
    mode: 'light',
    swatches: ['#f4f6fa', '#232634', '#1e66f5'],
  },
]

export const DEFAULT_THEME = 'sage'

export function isValidTheme(id) {
  return THEMES.some((t) => t.id === id)
}

export function getTheme(id) {
  return THEMES.find((t) => t.id === id) ?? THEMES[0]
}

export function applyTheme(id) {
  const valid = isValidTheme(id) ? id : DEFAULT_THEME
  if (typeof document !== 'undefined') {
    document.documentElement.dataset.theme = valid
    window.dispatchEvent(new CustomEvent('avc-theme-change', { detail: valid }))
  }
  return valid
}
