import { useSyncExternalStore } from "react";
import { flushSync } from "react-dom";

const query = window.matchMedia("(prefers-reduced-motion: reduce)");

export const reducedMotion = (): boolean => query.matches;

export function useReducedMotion(): boolean {
  return useSyncExternalStore(
    (notify) => {
      query.addEventListener("change", notify);
      return () => query.removeEventListener("change", notify);
    },
    () => query.matches,
  );
}

/**
 * Runs a state change inside a view transition, so elements that share a `view-transition-name` travel
 * between the two screens. Without browser support, or with reduced motion, the change is immediate.
 */
export function withTransition(change: () => void): void {
  if (reducedMotion() || !document.startViewTransition) {
    change();
    return;
  }
  const transition = document.startViewTransition(() => flushSync(change));
  // A second click mid-transition skips the first one; that rejection is expected.
  transition.finished.catch(() => undefined);
  transition.ready.catch(() => undefined);
}
