export const INFORMATION_THEMES = {
  lavender: { label: 'Lavender', background: '#f2eefb', border: '#ded1f2', accent: '#632eb0' },
  sky: { label: 'Sky blue', background: '#eef6fc', border: '#ccdfef', accent: '#245c88' },
  mint: { label: 'Mint', background: '#eef8f2', border: '#cce5d6', accent: '#256447' },
  peach: { label: 'Peach', background: '#fff4e9', border: '#f1dcc4', accent: '#8a4c1d' },
  rose: { label: 'Rose', background: '#fdf1f4', border: '#efd2de', accent: '#8c3f64' },
} as const;

export type InformationTheme = keyof typeof INFORMATION_THEMES;
export const DEFAULT_INFORMATION_THEME: InformationTheme = 'lavender';

export function resolveInformationTheme(theme: unknown): InformationTheme {
  return typeof theme === 'string' && Object.hasOwn(INFORMATION_THEMES, theme)
    ? theme as InformationTheme : DEFAULT_INFORMATION_THEME;
}
