import { useEffect, useState } from "react";

/** Zoho Books' own font stack. */
export const ZOHO_FONT = { fontFamily: 'Inter, "Source Sans Pro", Helvetica, Arial, sans-serif' };

/** A small choice kept in this browser (hidden columns, clipped text, hidden payables bar). */
export function useStored<T>(key: string, initial: T): [T, (v: T) => void] {
  const [value, setValue] = useState<T>(initial);
  useEffect(() => {
    try {
      const saved = window.localStorage.getItem(key);
      if (saved !== null) setValue(JSON.parse(saved) as T);
    } catch {
      // storage blocked or unreadable: keep the default
    }
  }, [key]);
  return [
    value,
    (v: T) => {
      setValue(v);
      try {
        window.localStorage.setItem(key, JSON.stringify(v));
      } catch {
        // not kept, still works for this visit
      }
    },
  ];
}
