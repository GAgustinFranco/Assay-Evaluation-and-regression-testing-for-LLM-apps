"use client";
// Whether single-key shortcuts are on. People who dictate or lean on the keyboard can trigger them by accident,
// so they can be turned off (WCAG 2.1.4). The choice is kept in this browser.
import { useSyncExternalStore } from "react";

const KEY = "assay.review.shortcuts";
const listeners = new Set<() => void>();
let fallback = true; // used when the browser blocks storage

function read(): boolean {
  try {
    return localStorage.getItem(KEY) !== "off";
  } catch {
    return fallback;
  }
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  window.addEventListener("storage", listener); // another tab changed it
  return () => {
    listeners.delete(listener);
    window.removeEventListener("storage", listener);
  };
}

function write(on: boolean) {
  fallback = on;
  try {
    localStorage.setItem(KEY, on ? "on" : "off");
  } catch {
    // Private mode: the choice lasts until the page is closed.
  }
  for (const listener of listeners) listener();
}

export function useShortcuts(): [boolean, (on: boolean) => void] {
  return [useSyncExternalStore(subscribe, read, () => true), write];
}
