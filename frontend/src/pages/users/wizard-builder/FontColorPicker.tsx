import { useId, useRef, useState } from 'react';
import { Baseline } from 'lucide-react';
import { TEXT_COLORS, type TextColor } from '../wizard/layout/richTextColor';

const colors = Object.keys(TEXT_COLORS) as TextColor[];

export function FontColorPicker({ onChoose }: { onChoose: (color?: TextColor) => void }) {
  const id = useId();
  const trigger = useRef<HTMLButtonElement>(null);
  const [open, setOpen] = useState(false);

  const choose = (color?: TextColor) => {
    setOpen(false);
    onChoose(color);
  };

  return (
    <div
      className="relative"
      onBlur={event => { if (!event.currentTarget.contains(event.relatedTarget)) setOpen(false); }}
      onKeyDown={event => {
        if (!open || event.key !== 'Escape') return;
        event.stopPropagation();
        setOpen(false);
        trigger.current?.focus();
      }}
    >
      <button
        ref={trigger}
        type="button"
        aria-label="Font colour"
        aria-expanded={open}
        aria-controls={open ? id : undefined}
        title="Font colour"
        className="flex h-7 w-7 cursor-pointer items-center justify-center rounded-md border border-foreground-200 text-foreground-600 hover:bg-background-100"
        onClick={() => setOpen(current => !current)}
      >
        <Baseline size={16} aria-hidden="true" />
      </button>
      {open && (
        <div id={id} role="group" aria-label="Font colour options" className="absolute left-0 top-full z-20 mt-1 w-32 rounded-lg border border-foreground-200 bg-background-50 p-2 shadow-lg">
          <div className="grid grid-cols-3 gap-1">
            {colors.map(color => (
              <button
                key={color}
                type="button"
                aria-label={TEXT_COLORS[color].label}
                title={TEXT_COLORS[color].label}
                className="flex h-8 w-8 cursor-pointer items-center justify-center rounded-md border border-foreground-200 hover:bg-background-100"
                onClick={() => choose(color)}
              >
                <span aria-hidden="true" className="h-4 w-4 rounded-sm" style={{ backgroundColor: TEXT_COLORS[color].value }} />
              </button>
            ))}
          </div>
          <button type="button" className="mt-1 w-full cursor-pointer rounded-md px-1 py-1 text-xs text-foreground-700 hover:bg-background-100" onClick={() => choose()}>
            Default colour
          </button>
        </div>
      )}
    </div>
  );
}
