import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useEffect, useState, type ReactNode } from "react";
import { BrowserRouter } from "react-router-dom";

import { ErrorBoundary } from "@/components/shell/ErrorBoundary";
import { ConfirmProvider } from "@/components/ui/ConfirmDialog";
import { useAuthStore } from "@/stores/authStore";

interface ProvidersProps {
  children: ReactNode;
}

export function AppProviders({ children }: ProvidersProps) {
  const [queryClient] = useState(
    () =>
      new QueryClient({
        defaultOptions: {
          queries: {
            // v1.11 — bump default staleTime to 60s and re-enable
            // ``refetchOnWindowFocus``. Pre-fix the operator could
            // close their laptop at 5 PM, reopen at 8 AM the next
            // morning, and the dashboard would still show the
            // overnight cache because nothing invalidated it. The
            // 60s gate prevents focus-thrash (navigating between
            // panels doesn't re-fetch every shared query); the
            // focus refetch covers laptop wake / tab-switch
            // staleness.
            staleTime: 60_000,
            retry: 1,
            refetchOnWindowFocus: true,
            refetchOnReconnect: true,
          },
        },
      }),
  );

  // Block first paint until persisted auth state has rehydrated. Without
  // this, ``RequireAuth`` sees ``tokens === null`` for a frame and bounces
  // an authenticated user to /login on hard reload.
  const isHydrated = useAuthStore((s) => s.isHydrated);
  useEffect(() => {
    // ``persist`` triggers ``onRehydrateStorage`` synchronously when there is
    // nothing to load, so flag hydration immediately as a fallback.
    if (!useAuthStore.persist.hasHydrated()) return;
    useAuthStore.getState().hydrate();
  }, []);

  if (!isHydrated) {
    return <div className="min-h-screen flex items-center justify-center bg-bg" />;
  }

  return (
    <ErrorBoundary>
      <QueryClientProvider client={queryClient}>
        <BrowserRouter>
          <ConfirmProvider>{children}</ConfirmProvider>
        </BrowserRouter>
      </QueryClientProvider>
    </ErrorBoundary>
  );
}
