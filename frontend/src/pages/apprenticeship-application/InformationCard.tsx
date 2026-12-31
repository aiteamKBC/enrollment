import type { CSSProperties } from 'react';
import { Info } from 'lucide-react';
import { RichText } from '@/pages/users/wizard/layout/RichText';
import { INFORMATION_THEMES, resolveInformationTheme, type InformationTheme } from './informationThemes';
import styles from './application.module.css';

export function InformationCard({ title, text, theme }: {
  title: string;
  text: string;
  theme?: InformationTheme;
}) {
  const selected = resolveInformationTheme(theme);
  const { background, border, accent } = INFORMATION_THEMES[selected];
  const colors = { backgroundColor: background, borderColor: border, '--information-accent': accent } as CSSProperties;

  return (
    <div role="note" aria-label={title} data-information-theme={selected} className={`${styles.note} ${styles.informationCard}`} style={colors}>
      <div className={styles.noticeTitle}>
        <Info aria-hidden="true" />
        <strong>{title}</strong>
      </div>
      <RichText source={text} classes={{
        container: 'space-y-2',
        heading: 'text-base font-semibold',
        subheading: 'text-sm font-semibold',
        link: 'break-words underline',
      }} />
    </div>
  );
}
