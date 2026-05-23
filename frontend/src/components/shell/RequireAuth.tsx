import { Navigate, useLocation } from "react-router-dom";
import type { ReactElement } from "react";

import { useAuthStore } from "@/stores/authStore";

interface RequireAuthProps {
  children: ReactElement;
}

export function RequireAuth({ children }: RequireAuthProps) {
  const tokens = useAuthStore((s) => s.tokens);
  const user = useAuthStore((s) => s.user);
  const isHydrated = useAuthStore((s) => s.isHydrated);
  const location = useLocation();

  if (!isHydrated) return null;

  if (!tokens?.accessToken) {
    return <Navigate to="/login" replace state={{ from: location }} />;
  }
  // Users flagged for forced password change cannot reach the app
  // until they complete the reset. Without this gate they could
  // deep-link to any route and skip the prompt.
  if (user?.must_change_password && location.pathname !== "/change-password") {
    return <Navigate to="/change-password" replace />;
  }
  return children;
}
