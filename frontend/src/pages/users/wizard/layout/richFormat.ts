import { COLOR_SPAN, type TextColor } from './richTextColor';

/**
 * The small formatting language of the wizard's editable text — a Markdown
 * subset, chosen so the builder's toolbar can write it and a person can still
 * read it in the box:
 *
 *   ## Heading            ### Smaller heading
 *   **bold**   *italic*   [link text](https://… or mailto:…)
 *   - bullet item         1. numbered item
 *
 * A blank line starts a new paragraph; a single line break stays a line break.
 * Links only ever point at http(s) or mailto addresses — anything else is shown
 * as plain text — and nothing here produces HTML.
 */

export type RichInline =
  | { type: 'text'; text: string }
  | { type: 'break' }
  | { type: 'bold'; children: RichInline[] }
  | { type: 'italic'; children: RichInline[] }
  | { type: 'color'; color: TextColor; children: RichInline[] }
  | { type: 'link'; href: string; children: RichInline[] };

export type RichBlock =
  | { type: 'heading'; level: 2 | 3; children: RichInline[] }
  | { type: 'paragraph'; children: RichInline[] }
  | { type: 'list'; ordered: boolean; items: RichInline[][] };

const SAFE_HREF = /^(https?:\/\/|mailto:)[^\s]+$/i;

type ParseChildren = (text: string, offset: number) => RichInline[];

const PATTERNS: { re: RegExp; make: (m: RegExpExecArray, parse: ParseChildren, start: number) => RichInline }[] = [
  {
    re: /\[([^\]]+)\]\(([^)\s]+)\)/,
    make: (m, parse, start) => (SAFE_HREF.test(m[2])
      ? { type: 'link', href: m[2], children: parse(m[1], start + 1) }
      : { type: 'text', text: m[1] }),
  },
  { re: /\*\*([^*]+(?:\*(?!\*)[^*]*)*)\*\*/, make: (m, parse, start) => ({ type: 'bold', children: parse(m[1], start + 2) }) },
  { re: /\*([^*\s][^*]*?)\*/, make: (m, parse, start) => ({ type: 'italic', children: parse(m[1], start + 1) }) },
];

export function parseInline(source: string): RichInline[] {
  // Colours can start or end inside another format. Remove the colour markers
  // before reading Markdown and apply their ranges only when emitting text.
  const colors: { start: number; end: number; color: TextColor }[] = [];
  let text = '';
  let previousEnd = 0;
  for (const span of source.matchAll(new RegExp(COLOR_SPAN, 'g'))) {
    text += source.slice(previousEnd, span.index);
    const start = text.length;
    text += span[2];
    colors.push({ start, end: text.length, color: span[1] as TextColor });
    previousEnd = span.index + span[0].length;
  }
  text += source.slice(previousEnd);

  const plainNodes = (start: number, end: number): RichInline[] => {
    const nodes: RichInline[] = [];
    for (const range of colors) {
      if (range.end <= start) continue;
      if (range.start >= end) break;
      const from = Math.max(start, range.start);
      const to = Math.min(end, range.end);
      nodes.push(...textWithBreaks(text.slice(start, from)));
      nodes.push({ type: 'color', color: range.color, children: textWithBreaks(text.slice(from, to)) });
      start = to;
    }
    nodes.push(...textWithBreaks(text.slice(start, end)));
    return nodes;
  };

  const parse: ParseChildren = (rest, offset) => {
    const nodes: RichInline[] = [];
    while (rest) {
      let best: { match: RegExpExecArray; make: (typeof PATTERNS)[number]['make'] } | undefined;
      for (const { re, make } of PATTERNS) {
        const match = re.exec(rest);
        if (match && (!best || match.index < best.match.index)) best = { match, make };
      }
      if (!best) {
        nodes.push(...plainNodes(offset, offset + rest.length));
        break;
      }
      const { match, make } = best;
      const start = offset + match.index;
      if (offset < start) nodes.push(...plainNodes(offset, start));
      nodes.push(make(match, parse, start));
      const length = match.index + match[0].length;
      rest = rest.slice(length);
      offset += length;
    }
    return nodes;
  };
  return parse(text, 0);
}

function textWithBreaks(text: string): RichInline[] {
  const out: RichInline[] = [];
  text.split('\n').forEach((part, i) => {
    if (i > 0) out.push({ type: 'break' });
    if (part) out.push({ type: 'text', text: part });
  });
  return out;
}

const BULLET = /^\s*[-*]\s+/;
const NUMBERED = /^\s*\d+[.)]\s+/;

export function parseRich(source: string): RichBlock[] {
  const blocks: RichBlock[] = [];
  const chunks = source.replace(/\r\n?/g, '\n').split(/\n\s*\n/);
  for (const chunk of chunks) {
    const lines = chunk.split('\n').filter((l) => l.trim() !== '');
    if (lines.length === 0) continue;
    let paragraph: string[] = [];
    const flush = () => {
      if (paragraph.length) blocks.push({ type: 'paragraph', children: parseInline(paragraph.join('\n')) });
      paragraph = [];
    };
    let i = 0;
    while (i < lines.length) {
      const line = lines[i];
      const heading = /^(#{2,3})\s+(.*)$/.exec(line.trim());
      if (heading) {
        flush();
        blocks.push({ type: 'heading', level: heading[1].length === 2 ? 2 : 3, children: parseInline(heading[2]) });
        i += 1;
        continue;
      }
      if (BULLET.test(line) || NUMBERED.test(line)) {
        flush();
        const ordered = NUMBERED.test(line);
        const marker = ordered ? NUMBERED : BULLET;
        const items: RichInline[][] = [];
        while (i < lines.length && marker.test(lines[i])) {
          items.push(parseInline(lines[i].replace(marker, '')));
          i += 1;
        }
        blocks.push({ type: 'list', ordered, items });
        continue;
      }
      paragraph.push(line.trim());
      i += 1;
    }
    flush();
  }
  return blocks;
}

/** The text with its formatting removed — for the PDF, which prints plain text. */
export function plainText(source: string): string {
  const flatten = (nodes: RichInline[]): string =>
    nodes.map((n) => (n.type === 'text' ? n.text : n.type === 'break' ? '\n' : flatten(n.children))).join('');
  return parseRich(source)
    .map((b) => (b.type === 'list' ? b.items.map((it) => `• ${flatten(it)}`).join('\n') : flatten(b.children)))
    .join('\n\n');
}
