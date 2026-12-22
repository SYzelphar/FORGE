// Shared primitives. One button shape, one input vocabulary, one state-colour mapping for the whole app.
import { Check, Copy, LoaderCircle, TriangleExclamationPoint } from "lucide-react";
import { useEffect, useState, type ButtonHTMLAttributes, type ReactNode } from "react";
import { fileKind, kindBg, kindNoun } from "../lib/fileKind";

export function cx(...classes: (string | false | null | undefined)[]): string {
  return classes.filter(Boolean).join(" ");
}

/** State colours on the tempering scale: hot = working, cooling to sea green = done/verified. */
export type Temper = "hot" | "queued" | "verified" | "partial" | "unworked" | "failed" | "idle";

export const temperText: Record<Temper, string> = {
  hot: "text-forge",
  queued: "text-straw",
  verified: "text-sea",
  partial: "text-violet",
  unworked: "text-straw",
  failed: "text-crack",
  idle: "text-ash-500",
};

const temperDot: Record<Temper, string> = {
  hot: "bg-forge station-hot",
  queued: "bg-straw",
  verified: "bg-sea",
  partial: "bg-violet",
  unworked: "bg-straw",
  failed: "bg-crack",
  idle: "bg-iron-700",
};

export function StateDot({ state, label }: { state: Temper; label?: string }) {
  return <span role={label ? "img" : undefined} aria-label={label} className={cx("inline-block size-2 shrink-0 rounded-full", temperDot[state])} />;
}

/** A file, as a small ingot in the colour of its kind: the same mark the code map draws. */
export function FileMark({ path, className }: { path: string; className?: string }) {
  const kind = fileKind(path);
  return <span title={`${kindNoun[kind]} file`} className={cx("inline-block size-2 shrink-0 rounded-[2px]", kindBg[kind], className)} aria-hidden />;
}

type Variant = "primary" | "secondary" | "ghost" | "danger";

const variants: Record<Variant, string> = {
  primary: "bg-temper text-iron-950 hover:bg-steel font-semibold disabled:bg-iron-700 disabled:text-ash-500",
  secondary: "bg-iron-800 text-ash-100 border border-seam-strong hover:bg-iron-750 hover:border-ash-500 disabled:text-ash-500 disabled:hover:bg-iron-800",
  ghost: "text-ash-300 hover:text-ash-50 hover:bg-iron-800 disabled:text-ash-500",
  // Destructive actions are outline-only and never sit next to a primary action.
  danger: "border border-crack/60 text-crack hover:bg-crack/10 disabled:opacity-50",
};

export function Button({
  variant = "secondary",
  busy = false,
  icon,
  children,
  className,
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: Variant; busy?: boolean; icon?: ReactNode }) {
  return (
    <button
      {...props}
      disabled={props.disabled || busy}
      className={cx(
        "inline-flex h-8 items-center justify-center gap-1.5 rounded-md px-3 text-[13px] transition duration-150 enabled:active:scale-[0.97] disabled:cursor-not-allowed",
        variants[variant],
        className,
      )}
    >
      {busy ? <LoaderCircle className="size-3.5 animate-spin" aria-hidden /> : icon}
      {children}
    </button>
  );
}

export const inputClass =
  "w-full rounded-md border border-seam-strong bg-iron-950 px-3 py-2 text-[13px] text-ash-100 transition-colors duration-150 hover:border-ash-500 focus:border-steel focus:outline-none disabled:opacity-60";

export function Field({ label, hint, children, htmlFor }: { label: string; hint?: ReactNode; children: ReactNode; htmlFor?: string }) {
  return (
    <div className="flex flex-col gap-1.5">
      <label htmlFor={htmlFor} className="text-xs font-semibold text-ash-300">
        {label}
      </label>
      {children}
      {hint && <p className="text-xs text-ash-500">{hint}</p>}
    </div>
  );
}

export function ErrorBanner({ title, message, children }: { title?: string; message: string; children?: ReactNode }) {
  return (
    <div role="alert" className="flex gap-3 rounded-md border border-crack/40 bg-crack/8 p-3 text-[13px]">
      <TriangleExclamationPoint className="mt-0.5 size-4 shrink-0 text-crack" aria-hidden />
      <div className="min-w-0">
        {title && <p className="font-semibold text-ash-50">{title}</p>}
        <p className="text-ash-100">{message}</p>
        {children}
      </div>
    </div>
  );
}

export function Notice({ children, tone = "info" }: { children: ReactNode; tone?: "info" | "caution" }) {
  return (
    <div className={cx("rounded-md border p-3 text-[13px]", tone === "caution" ? "border-straw/40 bg-straw/8 text-ash-100" : "border-seam-strong bg-iron-850 text-ash-300")}>
      {children}
    </div>
  );
}

export function EmptyState({ icon, title, children }: { icon?: ReactNode; title: string; children?: ReactNode }) {
  return (
    <div className="flex flex-col items-start gap-2 rounded-md border border-dashed border-seam-strong p-6">
      {icon && <div className="text-ash-500">{icon}</div>}
      <p className="font-semibold text-ash-50">{title}</p>
      {children && <div className="max-w-prose text-[13px] text-ash-300">{children}</div>}
    </div>
  );
}

export function Skeleton({ className }: { className?: string }) {
  return <div className={cx("skeleton rounded", className)} aria-hidden />;
}

export function PanelHeader({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="flex h-10 shrink-0 items-center justify-between gap-2 border-b border-seam px-4">
      <h2 className="text-xs font-semibold tracking-wide text-ash-300 uppercase">{title}</h2>
      {children}
    </div>
  );
}

export function SectionHeading({ children, aside }: { children: ReactNode; aside?: ReactNode }) {
  return (
    <div className="mt-6 mb-2 flex items-baseline justify-between gap-3 first:mt-0">
      <h3 className="text-[15px] font-semibold text-ash-50">{children}</h3>
      {aside}
    </div>
  );
}

export function Tag({ children, className }: { children: ReactNode; className?: string }) {
  return <span className={cx("inline-flex items-center rounded border border-seam-strong px-1.5 text-2xs font-semibold tracking-wide uppercase", className)}>{children}</span>;
}

/** Copies text to the clipboard and says so for a moment (announced to screen readers). */
export function CopyButton({ text, label = "Copy", className }: { text: string; label?: string; className?: string }) {
  const [state, setState] = useState<"idle" | "copied" | "failed">("idle");
  useEffect(() => {
    if (state === "idle") return;
    const timer = window.setTimeout(() => setState("idle"), 1600);
    return () => window.clearTimeout(timer);
  }, [state]);
  // WHY the fallback: some embedded browsers refuse the async Clipboard API (permission denied) while
  // still allowing the older copy command during a click.
  const legacyCopy = () => {
    const area = document.createElement("textarea");
    area.value = text;
    area.setAttribute("readonly", "");
    area.style.position = "fixed";
    area.style.opacity = "0";
    document.body.appendChild(area);
    area.select();
    const ok = document.execCommand("copy");
    area.remove();
    return ok;
  };
  const copy = () =>
    (navigator.clipboard?.writeText(text) ?? Promise.reject()).then(
      () => setState("copied"),
      () => setState(legacyCopy() ? "copied" : "failed"),
    );
  return (
    <Button variant="ghost" onClick={() => void copy()} className={cx("h-7 px-2 text-xs", className)} icon={state === "copied" ? <Check className="size-3.5 text-sea" aria-hidden /> : <Copy className="size-3.5" aria-hidden />}>
      <span aria-live="polite">{state === "copied" ? "Copied" : state === "failed" ? "Copy failed" : label}</span>
    </Button>
  );
}

/** "Ctrl+Enter" style shortcut hint next to a submit button. */
export function ShortcutHint({ keys }: { keys: string[] }) {
  return (
    <span className="hidden items-center gap-1 text-xs text-ash-500 sm:inline-flex">
      {keys.map((k, i) => (
        <span key={k} className="inline-flex items-center gap-1">
          {i > 0 && "+"}
          <kbd className="rounded border border-seam-strong bg-iron-900 px-1 font-mono text-2xs leading-4 text-ash-300">{k}</kbd>
        </span>
      ))}
    </span>
  );
}
