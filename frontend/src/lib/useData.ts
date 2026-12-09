"use client";

import { useCallback, useEffect, useRef, useState } from "react";

/** Load data on mount (and when depKey changes) and expose reload(); errors go to onError. */
export function useData<T>(load: () => Promise<T>, onError?: (e: unknown) => void, depKey?: string | number) {
  const [data, setData] = useState<T | null>(null);
  const loadRef = useRef(load);
  const errRef = useRef(onError);
  loadRef.current = load;
  errRef.current = onError;

  const reload = useCallback(async () => {
    try {
      setData(await loadRef.current());
    } catch (e) {
      errRef.current?.(e);
    }
  }, []);

  useEffect(() => {
    void reload();
  }, [reload, depKey]);

  return { data, reload, setData };
}

/** Run an action with a busy key so buttons can show progress. */
export function useBusy() {
  const [busy, setBusy] = useState<string | null>(null);
  const run = useCallback(async (key: string, fn: () => Promise<void>) => {
    setBusy(key);
    try {
      await fn();
    } finally {
      setBusy(null);
    }
  }, []);
  return { busy, run };
}
