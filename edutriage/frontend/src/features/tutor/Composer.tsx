import * as React from "react";
import { ArrowUp } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Kbd } from "@/components/ui/misc";
import { cn } from "@/lib/utils";

export function Composer({
  onSubmit,
  disabled,
  loading,
  placeholder = "Ask a question about your textbook…",
  autoFocus,
  className,
  value: controlled,
  onValueChange,
}: {
  onSubmit: (text: string) => void;
  disabled?: boolean;
  loading?: boolean;
  placeholder?: string;
  autoFocus?: boolean;
  className?: string;
  value?: string;
  onValueChange?: (v: string) => void;
}) {
  const [inner, setInner] = React.useState("");
  const value = controlled ?? inner;
  const setValue = onValueChange ?? setInner;
  const ref = React.useRef<HTMLTextAreaElement>(null);
  const max = 500;

  React.useEffect(() => {
    const el = ref.current;
    if (!el) return;
    el.style.height = "0px";
    el.style.height = `${Math.min(180, el.scrollHeight)}px`;
  }, [value]);

  function submit() {
    const text = value.trim();
    if (!text || disabled || loading || text.length > max) return;
    onSubmit(text);
    setValue("");
  }

  return (
    <div
      className={cn(
        "rounded-xl border border-border-strong bg-background/70 transition-[border-color,box-shadow] focus-within:border-primary/50 focus-within:ring-[3px] focus-within:ring-primary/12 focus-within:shadow-[0_0_32px_-8px_color-mix(in_srgb,var(--primary)_60%,transparent)]",
        className,
      )}
    >
      <label htmlFor="composer" className="sr-only">
        Your question
      </label>
      <textarea
        id="composer"
        ref={ref}
        rows={1}
        autoFocus={autoFocus}
        value={value}
        disabled={disabled}
        placeholder={placeholder}
        onChange={(e) => setValue(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
            e.preventDefault();
            submit();
          }
        }}
        className="block max-h-[180px] min-h-[88px] w-full resize-none bg-transparent px-4 pt-4 text-[15px] leading-6 outline-none placeholder:text-faint disabled:opacity-60"
      />
      <div className="flex items-center gap-3 px-3 pb-3 pt-2">
        <span className="hidden items-center gap-1 text-xs text-faint sm:inline-flex">
          <Kbd>Enter</Kbd> to send · <Kbd>Shift</Kbd>+<Kbd>Enter</Kbd> new line
        </span>
        <span className={cn("tabular ml-auto text-xs", value.length > max ? "text-red" : "text-faint")}>
          {value.length > max * 0.8 ? `${value.length}/${max}` : ""}
        </span>
        <Button
          size="icon-sm"
          className="rounded-lg shadow-sm"
          onClick={submit}
          disabled={!value.trim() || disabled || value.length > max}
          loading={loading}
          aria-label="Send question"
        >
          {!loading && <ArrowUp />}
        </Button>
      </div>
    </div>
  );
}
