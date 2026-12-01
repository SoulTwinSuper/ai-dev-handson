import { useCallback, useEffect, useState } from "react";
import { describeError } from "./api";

export const ErrorNotice = ({ message }: { message: string | null }) =>
  message ? <div className="error" role="alert">{message}</div> : null;

/** 読み込み（取得して、状態に入れる。失敗は、文にして、持つ） */
export function useLoad<T>(load: () => Promise<T>, deps: unknown[]) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const reload = useCallback(async () => {
    setLoading(true);
    try {
      setData(await load());
      setError(null);
    } catch (e) {
      setError(describeError(e));
    } finally {
      setLoading(false);
    }
  }, deps);
  useEffect(() => { void reload(); }, [reload]);
  return { data, error, loading, reload };
}

/** 操作（実行して、失敗の文を、持つ） */
export function useAction() {
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const run = async (f: () => Promise<unknown>, after?: () => void | Promise<void>) => {
    setBusy(true);
    setError(null);
    try {
      await f();
      if (after) await after();
    } catch (e) {
      setError(describeError(e));
    } finally {
      setBusy(false);
    }
  };
  return { error, busy, run, clear: () => setError(null) };
}
