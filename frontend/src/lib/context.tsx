import React, { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { api, type StatusPayload } from "./api";

type AppState = {
  status: StatusPayload | null;
  statusError: string | null;
  refreshKey: number;
  syncing: boolean;
  lastAction: string | null;
  reloadStatus: () => Promise<void>;
  triggerSync: (options?: {
    data_types?: string[];
    mode?: "incremental" | "backfill" | "full";
    start_date?: string;
    end_date?: string;
  }) => Promise<void>;
  bump: () => void;
};

const AppContext = createContext<AppState | null>(null);

export function AppProvider({ children }: { children: React.ReactNode }) {
  const [status, setStatus] = useState<StatusPayload | null>(null);
  const [statusError, setStatusError] = useState<string | null>(null);
  const [refreshKey, setRefreshKey] = useState(0);
  const [syncing, setSyncing] = useState(false);
  const [lastAction, setLastAction] = useState<string | null>(null);

  const reloadStatus = useCallback(async () => {
    try {
      const payload = await api.status();
      setStatus(payload.data);
      setStatusError(null);
    } catch (error) {
      setStatusError(error instanceof Error ? error.message : "无法读取同步状态");
    }
  }, []);

  const bump = useCallback(() => setRefreshKey((value) => value + 1), []);

  const triggerSync = useCallback(
    async (options?: {
      data_types?: string[];
      mode?: "incremental" | "backfill" | "full";
      start_date?: string;
      end_date?: string;
    }) => {
      setSyncing(true);
      setLastAction(null);
      try {
        const payload = await api.sync({ mode: "incremental", ...options });
        setLastAction(`已排队 ${payload.data.enqueued.length} 个同步任务`);
        // Give the worker a moment, then refresh the visible numbers.
        await new Promise((resolve) => setTimeout(resolve, 1200));
        await reloadStatus();
        bump();
      } catch (error) {
        setLastAction(error instanceof Error ? error.message : "同步请求失败");
      } finally {
        setSyncing(false);
      }
    },
    [bump, reloadStatus]
  );

  useEffect(() => {
    void reloadStatus();
    const timer = window.setInterval(() => {
      void reloadStatus();
    }, 20000);
    return () => window.clearInterval(timer);
  }, [reloadStatus]);

  const value = useMemo(
    () => ({ status, statusError, refreshKey, syncing, lastAction, reloadStatus, triggerSync, bump }),
    [status, statusError, refreshKey, syncing, lastAction, reloadStatus, triggerSync, bump]
  );

  return <AppContext.Provider value={value}>{children}</AppContext.Provider>;
}

export function useApp(): AppState {
  const context = useContext(AppContext);
  if (!context) throw new Error("useApp must be used inside AppProvider");
  return context;
}
