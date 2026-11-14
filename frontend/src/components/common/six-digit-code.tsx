"use client";

// Shared — used by several features (not tied to one of F1–F25)

import { InputOTP, InputOTPGroup, InputOTPSeparator, InputOTPSlot } from "@/components/ui/input-otp";

const SLOT = "h-12 w-11 rounded-lg border-border text-base font-semibold";

/** Six-box code input (3 + 3). `autoFill` lets the browser offer a one-time code from SMS/email. */
export function SixDigitCode({
  value, onChange, label, id, autoFill = false,
}: {
  value: string;
  onChange: (v: string) => void;
  label: string;
  id?: string;
  autoFill?: boolean;
}) {
  return (
    <InputOTP
      id={id}
      maxLength={6}
      value={value}
      onChange={onChange}
      aria-label={label}
      {...(autoFill ? { inputMode: "numeric" as const, autoComplete: "one-time-code" } : {})}
    >
      <InputOTPGroup>
        {[0, 1, 2].map((i) => <InputOTPSlot key={i} index={i} className={SLOT} />)}
      </InputOTPGroup>
      <InputOTPSeparator />
      <InputOTPGroup>
        {[3, 4, 5].map((i) => <InputOTPSlot key={i} index={i} className={SLOT} />)}
      </InputOTPGroup>
    </InputOTP>
  );
}
