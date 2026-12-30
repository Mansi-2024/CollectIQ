import { MessageCircle } from "lucide-react";
import { lazy, Suspense, useEffect, useState } from "react";

const AskCollectIQPanel = lazy(() => import("@/features/assistant/AskCollectIQPanel"));

function hasBlockingModal(): boolean {
  if (typeof document === "undefined") return false;
  const dialogs = document.querySelectorAll('[role="dialog"], [aria-modal="true"]');
  for (const el of dialogs) {
    if (el.getAttribute("aria-label") === "Ask CollectIQ") continue;
    return true;
  }
  return false;
}

export function AskCollectIQWidget() {
  const [open, setOpen] = useState(false);
  const [modalOpen, setModalOpen] = useState(false);

  useEffect(() => {
    const check = () => setModalOpen(hasBlockingModal());
    check();
    const obs = new MutationObserver(check);
    obs.observe(document.body, { childList: true, subtree: true, attributes: true });
    return () => obs.disconnect();
  }, []);

  useEffect(() => {
    if (!open) return;
    function onKey(e: KeyboardEvent) {
      if (e.key === "Escape") setOpen(false);
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open]);

  useEffect(() => {
    if (modalOpen && open) setOpen(false);
  }, [modalOpen, open]);

  if (modalOpen) return null;

  return (
    <>
      {open && (
        <Suspense
          fallback={
            <div
              role="status"
              style={{
                right: "max(1rem, env(safe-area-inset-right, 0px))",
                bottom: "max(4.5rem, calc(env(safe-area-inset-bottom, 0px) + 4.25rem))",
              }}
              className="fixed z-50 rounded-lg border border-[#E2E8F0] bg-white px-4 py-3 text-xs text-[#64748B] shadow-lg"
            >
              Opening Ask CollectIQ…
            </div>
          }
        >
          <AskCollectIQPanel onClose={() => setOpen(false)} />
        </Suspense>
      )}
      <button
        type="button"
        title="Ask CollectIQ"
        aria-label="Ask CollectIQ"
        data-testid="ask-collectiq-launcher"
        style={{
          right: "max(1rem, env(safe-area-inset-right, 0px))",
          bottom: "max(1rem, env(safe-area-inset-bottom, 0px))",
        }}
        onClick={() => setOpen((v) => !v)}
        className="fixed z-40 flex h-[46px] w-[46px] items-center justify-center rounded-full bg-[#2563EB] text-white shadow-md transition-colors hover:bg-[#1D4ED8] focus-visible:ring-2 focus-visible:ring-[#2563EB] focus-visible:ring-offset-2 focus-visible:outline-none sm:h-[50px] sm:w-[50px]"
      >
        <MessageCircle className="h-5 w-5" aria-hidden="true" />
      </button>
    </>
  );
}
