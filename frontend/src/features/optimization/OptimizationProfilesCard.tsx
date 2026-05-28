/**
 * Stage 5 — Optimization profiles card.
 *
 * Extracted from the inline Profiles section of ``OptimizationPage``.
 * Renders the card chrome + the four-way loading / error / empty /
 * data branch. Row rendering is delegated to ``OptimizationProfileRow``.
 *
 * State and mutation handlers stay in the parent (via props) so this
 * card has no React Query coupling — keeps it easy to drop into a
 * future combined operations dashboard or run inside Storybook.
 */

import { Card, CardBodyFlush, CardHead } from "@/components/ui/Card";
import { useConfirm } from "@/components/ui/ConfirmDialog";
import {
  EmptyState,
  ErrorState,
  LoadingState,
} from "@/components/ui/States";
import type {
  useDeleteProfile,
  useOptimizationProfiles,
  useUpdateProfile,
  OptimizationProfile,
} from "@/hooks/useOptimization";
import { ApiError } from "@/services/apiClient";
import { toast } from "@/lib/toast";

import { OptimizationProfileRow } from "./OptimizationProfileRow";

export interface OptimizationProfilesCardProps {
  profiles: ReturnType<typeof useOptimizationProfiles>;
  update: ReturnType<typeof useUpdateProfile>;
  remove: ReturnType<typeof useDeleteProfile>;
  onEdit: (profile: OptimizationProfile) => void;
}

export function OptimizationProfilesCard({
  profiles,
  update,
  remove,
  onEdit,
}: OptimizationProfilesCardProps) {
  const confirm = useConfirm();
  return (
    <Card>
      <CardHead
        title="Profiles"
        subtitle={
          profiles.data ? `${profiles.data.length} configured` : undefined
        }
      />
      <CardBodyFlush>
        {profiles.isLoading ? (
          <div className="px-4 py-6">
            <LoadingState label="Loading…" />
          </div>
        ) : profiles.isError ? (
          <div className="px-4 py-6">
            <ErrorState
              title="Failed to load profiles"
              description={(profiles.error as Error)?.message}
            />
          </div>
        ) : !profiles.data || profiles.data.length === 0 ? (
          <div className="px-4 py-6">
            <EmptyState
              icon="optimize"
              title="No profiles yet"
              description="Create a profile to start running optimizations from rules."
            />
          </div>
        ) : (
          profiles.data.map((p) => (
            <OptimizationProfileRow
              key={p.id}
              profile={p}
              onEdit={() => onEdit(p)}
              onToggle={() =>
                update.mutate({
                  id: p.id,
                  patch: { enabled: !p.enabled },
                })
              }
              onDelete={async () => {
                if (
                  !(await confirm({
                    title: `Delete profile "${p.name}"?`,
                    confirmLabel: "Delete",
                  }))
                )
                  return;
                // v1.9.x — surface backend errors. Pre-fix the
                // mutation had no onError handler at the call
                // site, so a 409 ("active queue items still
                // reference this profile") looked to the
                // operator like the Delete button did nothing.
                remove.mutate(
                  { id: p.id, force: false },
                  {
                    onSuccess: () => {
                      toast(`Deleted profile "${p.name}"`, "ok");
                    },
                    onError: async (err) => {
                      if (err instanceof ApiError && err.status === 409) {
                        // The backend's 409 payload explains the
                        // stuck queue. Offer the force-delete
                        // path the backend already supports
                        // (?force=true) so the operator can
                        // confirm and proceed.
                        const active =
                          (err.details?.active_item_count as number | undefined) ??
                          "some";
                        if (
                          await confirm({
                            title:
                              `Cannot delete "${p.name}": ${active} active queue item(s) still reference it.\n\n` +
                              "Delete anyway? Orphaned items will keep failing " +
                              "until you cancel or re-queue them against another " +
                              "profile.",
                            confirmLabel: "Delete",
                          })
                        ) {
                          remove.mutate(
                            { id: p.id, force: true },
                            {
                              onSuccess: () => {
                                toast(
                                  `Force-deleted profile "${p.name}"`,
                                  "ok",
                                );
                              },
                              onError: (err2) => {
                                toast(
                                  `Failed to delete: ${(err2 as Error).message}`,
                                  "error",
                                );
                              },
                            },
                          );
                        }
                      } else {
                        toast(
                          `Failed to delete profile: ${err.message}`,
                          "error",
                        );
                      }
                    },
                  },
                );
              }}
            />
          ))
        )}
      </CardBodyFlush>
    </Card>
  );
}
