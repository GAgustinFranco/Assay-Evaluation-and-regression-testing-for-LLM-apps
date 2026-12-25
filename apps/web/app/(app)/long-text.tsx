"use client";
// Text written by users, which can be very long. It is cut to a few lines, with a button that shows the rest in place.
// It renders spans, so it can sit in a table cell or inside a paragraph.
import { useRef, useState, type CSSProperties } from "react";

import { formatCount } from "@/lib/format.ts";
import { isLongText } from "@/lib/versions.ts";

/** Below this, the number of characters says nothing about why the text was cut (it has many short lines). */
const WORTH_COUNTING = 320;

export function LongText({ text, label, lines }: { text: string; label: string; lines?: number }) {
  const [open, setOpen] = useState(false);
  const textRef = useRef<HTMLSpanElement>(null);
  if (!isLongText(text, lines)) {
    return (
      <span className="long-text" dir="auto">
        {text}
      </span>
    );
  }
  const showAll = text.length > WORTH_COUNTING ? `Show all ${formatCount(text.length)} characters` : "Show all";
  return (
    <>
      <span
        ref={textRef}
        className="long-text"
        data-cut={!open || undefined}
        style={lines ? ({ "--lines": lines } as CSSProperties) : undefined}
        dir="auto"
      >
        {text}
      </span>
      <button
        type="button"
        className="link-button small show-all"
        aria-expanded={open}
        onClick={() => {
          setOpen(!open);
          // Closing a text taller than the screen would leave the reader far below it.
          if (open) requestAnimationFrame(() => textRef.current?.scrollIntoView({ block: "nearest" }));
        }}
      >
        {open ? "Show less" : showAll}
        <span className="visually-hidden"> of {label}</span>
      </button>
    </>
  );
}
