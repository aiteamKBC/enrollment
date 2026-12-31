import { useRef, type ReactNode } from 'react';
import { AppIcon } from '@/components/feature/AppIcon';
import { RichText } from '../wizard/layout/RichText';
import { recolorSelection, type TextColor } from '../wizard/layout/richTextColor';
import { FontColorPicker } from '../wizard-builder/FontColorPicker';
import { inputClass } from '../components/ui';

const tools = [
  { label: 'Heading', icon: 'ri-heading', marker: '## ' },
  { label: 'Bold', icon: 'ri-bold', before: '**', after: '**', placeholder: 'bold text' },
  { label: 'Italic', icon: 'ri-italic', before: '*', after: '*', placeholder: 'italic text' },
  { label: 'Bullet list', icon: 'ri-list-unordered', marker: '- ' },
  { label: 'Link', icon: 'ri-link', before: '[', after: '](https://)', placeholder: 'link text' },
] as const;

export function DescriptionEditor({ id, value, onChange, invalid, preview }: {
  id: string;
  value: string;
  onChange: (value: string) => void;
  invalid: boolean;
  preview?: ReactNode;
}) {
  const ref = useRef<HTMLTextAreaElement>(null);

  const apply = (tool: typeof tools[number]) => {
    const input = ref.current;
    if (!input) return;
    const start = input.selectionStart;
    const end = input.selectionEnd;
    let next: string;
    let selectionStart: number;
    let selectionEnd: number;

    if ('marker' in tool) {
      const lineStart = value.lastIndexOf('\n', start - 1) + 1;
      const selectedLines = value.slice(lineStart, end);
      const marked = selectedLines.split('\n').map(line => line.startsWith(tool.marker)
        ? line.slice(tool.marker.length) : `${tool.marker}${line}`).join('\n');
      next = value.slice(0, lineStart) + marked + value.slice(end);
      selectionStart = lineStart;
      selectionEnd = lineStart + marked.length;
    } else {
      const selected = value.slice(start, end) || tool.placeholder;
      next = value.slice(0, start) + tool.before + selected + tool.after + value.slice(end);
      selectionStart = start + tool.before.length;
      selectionEnd = selectionStart + selected.length;
    }

    changeSelection(input, next, selectionStart, selectionEnd);
  };

  const changeSelection = (input: HTMLTextAreaElement, next: string, start: number, end: number) => {
    if (next.length > 20_000) return;
    onChange(next);
    requestAnimationFrame(() => {
      input.focus();
      input.setSelectionRange(start, end);
    });
  };

  const applyColor = (color?: TextColor) => {
    const input = ref.current;
    if (!input) return;
    const next = recolorSelection(value, input.selectionStart, input.selectionEnd, color);
    changeSelection(input, next.value, next.start, next.end);
  };

  return (
    <div className="mt-1 space-y-2">
      <div role="toolbar" aria-label={preview === undefined ? 'Format description' : 'Format information text'} aria-controls={id} className="flex flex-wrap gap-1">
        {tools.map(tool => (
          <button key={tool.label} type="button" aria-label={tool.label} title={tool.label}
            className="flex h-7 w-7 cursor-pointer items-center justify-center rounded-md border border-foreground-200 text-foreground-600 hover:bg-background-100"
            onMouseDown={e => e.preventDefault()} onClick={() => apply(tool)}>
            <AppIcon className={tool.icon} />
          </button>
        ))}
        <FontColorPicker onChoose={applyColor} />
      </div>
      <textarea id={id} ref={ref} rows={6} maxLength={20_000} className={inputClass}
        value={value} onChange={e => onChange(e.target.value)} aria-invalid={invalid || undefined}
        placeholder="Enter information or instructions for applicants" />
      <p className="text-[11px] text-foreground-500">## heading · **bold** · *italic* · - bullet · [link text](https://example.com). Use a blank line between paragraphs.</p>
      <details open={preview === undefined ? undefined : true} className="rounded-lg border border-foreground-200 bg-background-50 px-3 py-2">
        <summary className="cursor-pointer text-[12px] font-medium text-foreground-700">Preview as applicants see it</summary>
        <div className="mt-2 border-t border-foreground-100 pt-2">
          {preview ?? <RichText source={value} classes={{ container: 'space-y-3 text-[13px] leading-relaxed text-foreground-700' }} />}
        </div>
      </details>
    </div>
  );
}
