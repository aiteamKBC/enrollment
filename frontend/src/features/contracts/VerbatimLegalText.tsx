import { memo, type ReactNode } from 'react';

/** Format only Markdown markers in the supplied source; never alter stored wording. */
function inline(text: string): ReactNode[] {
  const tokens: ReactNode[] = [];
  const pattern = /(\[[^\]]+\]\(https:\/\/[^)\s]+\)|\*\*\*[^*]+\*\*\*|\*\*[^*]+\*\*)/g;
  let last = 0;
  for (const match of text.matchAll(pattern)) {
    const index = match.index;
    if (index > last) tokens.push(text.slice(last, index));
    const value = match[0];
    const link = /^\[([^\]]+)\]\((https:\/\/[^)\s]+)\)$/.exec(value);
    if (link) {
      tokens.push(<a key={index} href={link[2]} target="_blank" rel="noopener noreferrer">
        {link[1].replace(/^\*{1,3}|\*{1,3}$/g, '')}</a>);
    } else {
      const marker = value.startsWith('***') ? 3 : 2;
      tokens.push(<strong key={index}>{value.slice(marker, -marker)}</strong>);
    }
    last = index + value.length;
  }
  if (last < text.length) tokens.push(text.slice(last));
  return tokens;
}

export const VerbatimLegalText = memo(function VerbatimLegalText({ text, className }: { text: string; className?: string }) {
  return <div className={className}>{text.split(/\n{2,}/).map((block, index) => {
    const heading = /^\*\*([^*]+)\*\*$/.exec(block);
    return heading ? <h4 key={index}>{heading[1]}</h4> : <p key={index}>{inline(block)}</p>;
  })}</div>;
});
