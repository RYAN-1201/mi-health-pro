import { useEffect, useRef, useState } from "react";
import type { Envelope, Meta } from "./api";

export type AsyncState<T> = {
  loading: boolean;
  error: string | null;
  data: T | null;
  meta: Meta | null;
};

export function useApi<T>(
  fetcher: () => Promise<Envelope<T>>,
  deps: unknown[]
): AsyncState<T> & { reload: () => void } {
  const [state, setState] = useState<AsyncState<T>>({
    loading: true,
    error: null,
    data: null,
    meta: null,
  });
  const [nonce, setNonce] = useState(0);
  const fetcherRef = useRef(fetcher);
  fetcherRef.current = fetcher;

  useEffect(() => {
    let alive = true;
    setState((previous) => ({ ...previous, loading: true, error: null }));
    fetcherRef
      .current()
      .then((payload) => {
        if (!alive) return;
        setState({ loading: false, error: null, data: payload.data, meta: payload.meta });
      })
      .catch((error: unknown) => {
        if (!alive) return;
        setState((previous) => ({
          ...previous,
          loading: false,
          error: error instanceof Error ? error.message : "加载失败",
        }));
      });
    return () => {
      alive = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, nonce]);

  return { ...state, reload: () => setNonce((value) => value + 1) };
}
