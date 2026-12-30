export const TEXT_COLORS = {
  black: { label: 'Black', value: '#1f2937' },
  purple: { label: 'Purple', value: '#5b21b6' },
  blue: { label: 'Blue', value: '#1d4ed8' },
  green: { label: 'Green', value: '#166534' },
  amber: { label: 'Amber', value: '#92400e' },
  red: { label: 'Red', value: '#b42318' },
} as const;

export type TextColor = keyof typeof TEXT_COLORS;

const colorTag = (color?: TextColor) => color ? `{{color:${color}}}` : '';
const wrapColor = (text: string, color?: TextColor) => text && color ? `${colorTag(color)}${text}{{/color}}` : text;
export const COLOR_SPAN = new RegExp(`\\{\\{color:(${Object.keys(TEXT_COLORS).join('|')})\\}\\}([^\\n]+?)\\{\\{/color\\}\\}`);

function recolorLine(line: string, start: number, end: number, color?: TextColor) {
  // Heading and list markers must stay at the start of the line.
  const prefix = /^\s*(?:(?:#{2,3}|[-*]|\d+[.)])\s+)?/.exec(line)![0];
  start = Math.max(prefix.length, start);
  let value = '';
  let selectionStart: number | undefined;
  let selectionEnd: number | undefined;

  const append = (text: string, offset: number, previous?: TextColor) => {
    const from = Math.max(0, start - offset);
    const to = Math.min(text.length, end - offset);
    if (from >= to || !text.slice(from, to).trim()) {
      value += wrapColor(text, previous);
      return;
    }
    if (previous === color) {
      const contentStart = value.length + colorTag(color).length;
      selectionStart ??= contentStart + from;
      selectionEnd = contentStart + to;
      value += wrapColor(text, color);
      return;
    }
    value += wrapColor(text.slice(0, from), previous);
    const contentStart = value.length + colorTag(color).length;
    selectionStart ??= contentStart;
    selectionEnd = contentStart + to - from;
    value += wrapColor(text.slice(from, to), color) + wrapColor(text.slice(to), previous);
  };

  let offset = 0;
  for (const span of line.matchAll(new RegExp(COLOR_SPAN, 'g'))) {
    const index = span.index;
    append(line.slice(offset, index), offset);
    const previous = span[1] as TextColor;
    append(span[2], index + colorTag(previous).length, previous);
    offset = index + span[0].length;
  }
  append(line.slice(offset), offset);
  return { value, selectionStart, selectionEnd };
}

/** Apply or clear colour in the selected text, retaining colours outside the selection. */
export function recolorSelection(source: string, start: number, end: number, color?: TextColor) {
  if (start === end) {
    if (!color) return { value: source, start, end };
    const placeholder = 'coloured text';
    source = source.slice(0, start) + placeholder + source.slice(end);
    end += placeholder.length;
  }

  const lines: string[] = [];
  let inputOffset = 0;
  let outputOffset = 0;
  let selectionStart: number | undefined;
  let selectionEnd: number | undefined;
  for (const line of source.split('\n')) {
    let next = line;
    if (start < inputOffset + line.length && end > inputOffset) {
      const updated = recolorLine(line, start - inputOffset, end - inputOffset, color);
      next = updated.value;
      if (updated.selectionStart !== undefined) selectionStart ??= outputOffset + updated.selectionStart;
      if (updated.selectionEnd !== undefined) selectionEnd = outputOffset + updated.selectionEnd;
    }
    lines.push(next);
    inputOffset += line.length + 1;
    outputOffset += next.length + 1;
  }
  return { value: lines.join('\n'), start: selectionStart ?? start, end: selectionEnd ?? end };
}
