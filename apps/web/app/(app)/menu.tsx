"use client";

import { useEffect, useId, useRef, useState, type KeyboardEvent, type ReactNode } from "react";

interface MenuProps {
  className: string;
  /** What the button shows. */
  trigger: ReactNode;
  busy?: boolean;
  children: ReactNode;
}

/**
 * A button with a floating panel (the "disclosure" pattern: Tab walks through it, as anywhere else).
 * Mark panel controls with `data-menu-item` for arrow keys, `data-menu-close` to close on click, and
 * `data-autofocus` to focus one on open.
 * The panel stays mounted and CSS transitions show it, so it can be closed while it is still opening.
 */
export function Menu({ className, trigger, busy, children }: MenuProps) {
  const [open, setOpen] = useState(false);
  // Keyboard users repeat this many times a day: for them it opens and closes without animation.
  const [instant, setInstant] = useState(false);
  const rootRef = useRef<HTMLDivElement>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const panelRef = useRef<HTMLDivElement>(null);
  const panelId = useId();

  useEffect(() => {
    if (!open) return;
    // Not on touch: focusing a text field there would open the on-screen keyboard over the list.
    if (window.matchMedia("(pointer: fine)").matches) {
      panelRef.current?.querySelector<HTMLElement>("[data-autofocus]")?.focus();
    }
    const onPointerDown = (event: PointerEvent) => {
      if (rootRef.current?.contains(event.target as Node)) return;
      setInstant(false);
      setOpen(false);
    };
    const onKeyDown = (event: globalThis.KeyboardEvent) => {
      if (event.key !== "Escape") return;
      event.stopPropagation(); // one Escape closes the menu, not also the mobile drawer around it
      setInstant(true);
      setOpen(false);
      triggerRef.current?.focus();
    };
    document.addEventListener("pointerdown", onPointerDown);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("pointerdown", onPointerDown);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [open]);

  const onArrowKeys = (event: KeyboardEvent) => {
    if (!open || !["ArrowDown", "ArrowUp", "Home", "End"].includes(event.key)) return;
    const typing = event.target instanceof HTMLInputElement;
    if (typing && (event.key === "Home" || event.key === "End")) return; // these move the text cursor
    const items = [...(panelRef.current?.querySelectorAll<HTMLElement>("[data-menu-item]") ?? [])];
    if (items.length === 0) return;
    event.preventDefault(); // no page scroll
    const index = items.indexOf(document.activeElement as HTMLElement); // -1 while on the button or the filter
    const target = {
      ArrowDown: Math.min(index + 1, items.length - 1),
      ArrowUp: index === -1 ? items.length - 1 : Math.max(index - 1, 0),
      Home: 0,
      End: items.length - 1,
    }[event.key]!;
    items[target]?.focus();
  };

  return (
    <div
      ref={rootRef}
      className={`menu ${className}`}
      data-open={open || undefined}
      data-instant={instant || undefined}
      onKeyDown={onArrowKeys}
      onBlur={(event) => {
        // Tabbing out closes it. relatedTarget is null when the whole window loses focus: stay open then.
        if (event.relatedTarget && !event.currentTarget.contains(event.relatedTarget)) setOpen(false);
      }}
    >
      <button
        ref={triggerRef}
        type="button"
        className="menu-trigger"
        aria-expanded={open}
        aria-controls={panelId}
        aria-busy={busy || undefined}
        onClick={(event) => {
          setInstant(event.detail === 0); // detail counts mouse clicks: 0 means Enter or Space
          setOpen(!open);
        }}
      >
        {trigger}
      </button>
      <div
        ref={panelRef}
        id={panelId}
        className="menu-panel"
        onClick={(event) => {
          if (!(event.target as Element).closest("[data-menu-close]")) return;
          setInstant(event.detail === 0);
          setOpen(false);
          triggerRef.current?.focus();
        }}
      >
        {children}
      </div>
    </div>
  );
}
