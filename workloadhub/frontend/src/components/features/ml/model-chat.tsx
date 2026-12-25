"use client";

// Feature ML — per-role model chat [extra feature, no owner in the team table]

import { Fragment, useEffect, useRef, useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { AnimatePresence, motion, useReducedMotion } from "framer-motion";
import { Bot, Cpu, Loader2, MessageCircleQuestion, RotateCcw, SendHorizontal, Sparkles, X } from "lucide-react";
import { api, errorMessage, type ModelChatAnswer, type ModelChatTurn } from "@/lib/api";
import type { Role } from "@/types";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { cn } from "@/lib/utils";
import { roleLabel } from "@/lib/constants";

// ============================================================
// Chat with your role's prediction model.
// - <FloatingModelChat> is the launcher in the bottom-right corner of every signed-in page.
// - <AskModelButton> (on the ML Prediction card) opens the same chat.
// Answers come from a local open-source model (served by Ollama) when it's running, otherwise from
// built-in rules over the same prediction data. The assistant only explains: it can't change anything.
// POST /api/v1/app/ml/{role}/chat
// ============================================================

interface Turn extends ModelChatTurn {
  source?: ModelChatAnswer["source"];
}

const KEYLIGHT = {
  background:
    "radial-gradient(120% 140% at 100% 0%, rgba(255,150,60,.32), transparent 55%), radial-gradient(120% 130% at 0% 100%, rgba(70,120,255,.34), transparent 62%), #0b0a1f",
};
const MAX_CHARS = 2000;
const MAX_TURNS = 20; // the API accepts up to 20 messages per request
const OPEN_EVENT = "workloadhub:open-model-chat";

/** Plain text with **bold** and line breaks; never renders HTML from the model. */
function Rich({ text }: { text: string }) {
  return (
    <>
      {text.split("\n").map((line, i) => (
        <Fragment key={i}>
          {i > 0 && <br />}
          {line.split(/(\*\*[^*]+\*\*)/g).map((part, j) =>
            part.startsWith("**") && part.endsWith("**") && part.length > 4 ? (
              <strong key={j} className="font-semibold text-foreground">{part.slice(2, -2)}</strong>
            ) : (
              <Fragment key={j}>{part.replace(/^#{1,6}\s+/, "")}</Fragment>
            ),
          )}
        </Fragment>
      ))}
    </>
  );
}

function EngineBadge({ available, model }: { available: boolean; model: string | null }) {
  return available ? (
    <span className="inline-flex items-center gap-1 text-[10px] font-medium text-white/80">
      <Cpu className="h-3 w-3" /> Open-source model · {model} (local)
    </span>
  ) : (
    <span className="inline-flex items-center gap-1 text-[10px] font-medium text-white/80" title="Start Ollama with the configured model to get free-form answers.">
      <Sparkles className="h-3 w-3" /> Built-in answers · local AI model not running
    </span>
  );
}

/** Opens the floating chat from anywhere on the page (used by the ML Prediction card). */
export function AskModelButton() {
  return (
    <Button
      type="button"
      variant="outline"
      size="sm"
      onClick={() => window.dispatchEvent(new Event(OPEN_EVENT))}
      className="h-8 gap-1.5 text-xs"
    >
      <MessageCircleQuestion className="h-3.5 w-3.5 text-purple" /> Ask this model
    </Button>
  );
}

export function FloatingModelChat({ role }: { role: Role }) {
  const [open, setOpen] = useState(false);
  const [turns, setTurns] = useState<Turn[]>([]);
  const [draft, setDraft] = useState("");
  const [error, setError] = useState<string | null>(null);
  const logRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const launcherRef = useRef<HTMLButtonElement>(null);
  const reducedMotion = useReducedMotion();

  const info = useQuery({
    queryKey: ["model-chat", role],
    queryFn: () => api.getModelChat(role),
    enabled: open,
    staleTime: 30_000,
    retry: 1,
  });
  const modelName = info.data?.model.replace(/ \(rule fallback\)$/, "") ?? "your forecast";

  const ask = useMutation({
    mutationFn: (history: ModelChatTurn[]) => api.askModel(role, history.slice(-MAX_TURNS)),
    onSuccess: (res) => setTurns((t) => [...t, { role: "assistant", content: res.answer, source: res.source }]),
    onError: (e) => setError(errorMessage(e, "The model couldn't answer. Try again.")),
  });

  // The card's "Ask this model" button opens this same chat.
  useEffect(() => {
    const onOpen = () => setOpen(true);
    window.addEventListener(OPEN_EVENT, onOpen);
    return () => window.removeEventListener(OPEN_EVENT, onOpen);
  }, []);

  useEffect(() => {
    if (!open) return;
    inputRef.current?.focus();
    // Esc closes the chat wherever the focus is, and hands focus back to the launcher.
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      setOpen(false);
      launcherRef.current?.focus();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [open]);

  useEffect(() => {
    logRef.current?.scrollTo({ top: logRef.current.scrollHeight, behavior: "smooth" });
  }, [turns, ask.isPending, open]);

  const close = () => {
    setOpen(false);
    launcherRef.current?.focus();
  };

  const send = (text: string) => {
    const q = text.trim();
    if (!q || ask.isPending) return;
    const history: Turn[] = [...turns, { role: "user", content: q.slice(0, MAX_CHARS) }];
    setTurns(history);
    setDraft("");
    setError(null);
    ask.mutate(history.map(({ role: r, content }) => ({ role: r, content })));
  };

  const reset = () => {
    setTurns([]);
    setError(null);
    inputRef.current?.focus();
  };

  return (
    <>
      <AnimatePresence>
        {open && (
          <motion.section
            role="dialog"
            aria-label={`Chat with the ${modelName} model`}
            initial={{ opacity: 0, y: reducedMotion ? 0 : 16, scale: reducedMotion ? 1 : 0.97 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, y: reducedMotion ? 0 : 12, scale: reducedMotion ? 1 : 0.97 }}
            transition={{ duration: 0.18, ease: "easeOut" }}
            className="chat-panel fixed inset-x-3 bottom-20 z-50 flex max-h-[min(34rem,calc(100dvh-7rem))] origin-bottom-right flex-col overflow-hidden rounded-2xl border border-border/70 bg-card shadow-2xl sm:inset-x-auto sm:right-5 sm:w-[24rem]"
          >
            <header className="flex items-start justify-between gap-2 px-4 py-3 text-white" style={KEYLIGHT}>
              <div className="flex min-w-0 items-center gap-2.5">
                <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-white/15">
                  <Bot className="h-5 w-5" />
                </span>
                <div className="min-w-0">
                  <p className="truncate text-sm font-semibold">WorkloadHub Assistant</p>
                  <p className="truncate text-[11px] text-white/75">About your {modelName}</p>
                </div>
              </div>
              <div className="flex shrink-0 items-center gap-0.5">
                {turns.length > 0 && (
                  <button type="button" onClick={reset} title="New chat" aria-label="New chat" className="flex h-7 w-7 items-center justify-center rounded-md text-white/80 transition-colors hover:bg-white/15 hover:text-white">
                    <RotateCcw className="h-3.5 w-3.5" />
                  </button>
                )}
                <button type="button" onClick={close} aria-label="Close chat" className="flex h-7 w-7 items-center justify-center rounded-md text-white/80 transition-colors hover:bg-white/15 hover:text-white">
                  <X className="h-4 w-4" />
                </button>
              </div>
            </header>
            {info.data && (
              <div className="bg-[#0b0a1f] px-4 pb-2">
                <EngineBadge available={info.data.engine.available} model={info.data.engine.model} />
              </div>
            )}

            <div ref={logRef} role="log" aria-live="polite" className="min-h-40 flex-1 space-y-2.5 overflow-y-auto px-3 py-3 scroll-slim">
              {turns.length === 0 && (
                <div className="space-y-2.5">
                  <div className="max-w-[88%] rounded-2xl rounded-bl-md border border-border/60 bg-muted/50 px-3 py-2 text-xs leading-relaxed text-foreground/85">
                    Hi! Ask me about your {modelName} forecast as {roleLabel(role).toLowerCase().startsWith("a") ? "an" : "a"} {roleLabel(role)}. I only use your own data.
                  </div>
                  {info.isError && <p role="alert" className="text-xs text-danger">{errorMessage(info.error, "The assistant isn't available right now.")}</p>}
                  <div className="flex flex-wrap gap-1.5">
                    {(info.data?.suggestions ?? []).map((s) => (
                      <button
                        key={s}
                        type="button"
                        onClick={() => send(s)}
                        className="rounded-full border border-border bg-card px-2.5 py-1 text-left text-[11px] font-medium text-foreground transition-colors hover:border-foreground"
                      >
                        {s}
                      </button>
                    ))}
                    {info.isLoading && <Loader2 className="h-3.5 w-3.5 animate-spin text-muted-foreground" />}
                  </div>
                </div>
              )}

              {turns.map((t, i) => (
                <div key={i} className={cn("flex", t.role === "user" ? "justify-end" : "justify-start")}>
                  <div
                    className={cn(
                      "max-w-[88%] rounded-2xl px-3 py-2 text-xs leading-relaxed",
                      t.role === "user" ? "rounded-br-md bg-foreground text-background" : "rounded-bl-md border border-border/60 bg-muted/50 text-foreground/85",
                    )}
                  >
                    {t.role === "assistant" ? <Rich text={t.content} /> : t.content}
                    {t.role === "assistant" && (
                      <p className="mt-1.5 text-[9px] uppercase tracking-wide text-muted-foreground">
                        {t.source === "open_source_model" ? "Open-source model" : "Built-in answer"}
                      </p>
                    )}
                  </div>
                </div>
              ))}

              {ask.isPending && (
                <div className="flex justify-start">
                  <div className="flex items-center gap-1 rounded-2xl rounded-bl-md border border-border/60 bg-muted/50 px-3 py-2.5" role="status" aria-label="Thinking">
                    <span className="chat-dot" /><span className="chat-dot [animation-delay:150ms]" /><span className="chat-dot [animation-delay:300ms]" />
                  </div>
                </div>
              )}
              {error && <p role="alert" className="text-xs text-danger">{error}</p>}
            </div>

            <form className="flex items-end gap-2 border-t border-border/60 p-2.5" onSubmit={(e) => { e.preventDefault(); send(draft); }}>
              <Textarea
                ref={inputRef}
                value={draft}
                onChange={(e) => setDraft(e.target.value.slice(0, MAX_CHARS))}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(draft); }
                }}
                rows={1}
                placeholder="Ask a question…"
                aria-label="Your question"
                className="max-h-28 min-h-9 resize-none rounded-lg bg-background text-xs"
              />
              <Button type="submit" size="icon" disabled={!draft.trim() || ask.isPending} className="h-9 w-9 shrink-0 rounded-lg" aria-label="Send">
                <SendHorizontal className="h-4 w-4" />
              </Button>
            </form>
            <p className="px-3 pb-2 text-center text-[10px] text-muted-foreground">
              Advisory only. It can&apos;t change grades, deadlines or any data.
            </p>
          </motion.section>
        )}
      </AnimatePresence>

      <button
        ref={launcherRef}
        type="button"
        onClick={() => (open ? close() : setOpen(true))}
        aria-label={open ? "Close the assistant" : "Open the assistant"}
        aria-expanded={open}
        className="chat-launcher fixed bottom-5 right-5 z-50 flex h-13 w-13 items-center justify-center rounded-full bg-foreground text-background shadow-lg shadow-black/25 transition-transform duration-200 hover:scale-105 active:scale-95"
      >
        {open ? <X className="h-5 w-5" /> : <Bot className="h-6 w-6" />}
        {!open && turns.length === 0 && <span className="absolute -right-0.5 -top-0.5 h-3 w-3 rounded-full border-2 border-background bg-success" aria-hidden="true" />}
      </button>
    </>
  );
}
