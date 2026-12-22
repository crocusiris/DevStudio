import React from "react";

export interface SlidingTabItem<T extends string> {
  id: T;
  label: string;
  description?: string;
  badge?: string | number;
}

interface SlidingTabsProps<T extends string> {
  items: SlidingTabItem<T>[];
  value: T;
  onChange: (id: T) => void;
  className?: string;
}

export function SlidingTabs<T extends string>({
  items,
  value,
  onChange,
  className = "",
}: SlidingTabsProps<T>) {
  const activeIdx = Math.max(
    0,
    items.findIndex((item) => item.id === value)
  );
  const pct = 100 / Math.max(1, items.length);

  return (
    <div
      className={`relative grid rounded-xl bg-zinc-100/90 p-1 border border-zinc-200/70 ${className}`}
      style={{ gridTemplateColumns: `repeat(${items.length}, minmax(0, 1fr))` }}
      role="tablist"
    >
      {/* Sliding active pill */}
      <div
        aria-hidden="true"
        className="pointer-events-none absolute top-1 bottom-1 left-1 rounded-lg bg-white shadow-sm ring-1 ring-zinc-900/5 transition-transform duration-200 ease-out"
        style={{
          width: `calc(${pct}% - 4px)`,
          transform: `translateX(${activeIdx * 100}%)`,
        }}
      />
      {items.map((item, index) => {
        const active = item.id === value;
        return (
          <button
            key={item.id}
            type="button"
            role="tab"
            aria-selected={active}
            tabIndex={active ? 0 : -1}
            onKeyDown={(event) => {
              if (event.key !== "ArrowRight" && event.key !== "ArrowLeft") return;
              event.preventDefault();
              const delta = event.key === "ArrowRight" ? 1 : -1;
              const next = items[(index + delta + items.length) % items.length];
              onChange(next.id);
            }}
            onClick={() => onChange(item.id)}
            className={`relative z-10 flex items-center justify-center gap-1.5 rounded-lg px-3 py-2 text-sm font-medium transition-colors pressable ${
              active ? "text-zinc-950" : "text-zinc-500 hover:text-zinc-800"
            }`}
          >
            <span className="truncate">{item.label}</span>
            {item.badge !== undefined && (
              <span
                className={`rounded-full px-1.5 py-0.5 text-[11px] font-semibold ${
                  active ? "bg-brand-100 text-brand-700" : "bg-zinc-200/80 text-zinc-600"
                }`}
              >
                {item.badge}
              </span>
            )}
          </button>
        );
      })}
    </div>
  );
}
