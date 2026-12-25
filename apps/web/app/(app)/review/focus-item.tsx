"use client";
// After saving, the next output replaces the one on screen. Focus goes to its heading, so a screen reader reads
// it, Tab continues from there, and a long output starts at its top. Nothing moves on the first load.
import { useEffect, useRef } from "react";

export function FocusItem({ id, target }: { id: string; target: string }) {
  const shown = useRef(id);
  useEffect(() => {
    if (shown.current === id) return;
    shown.current = id;
    document.getElementById(target)?.focus();
  }, [id, target]);
  return null;
}
