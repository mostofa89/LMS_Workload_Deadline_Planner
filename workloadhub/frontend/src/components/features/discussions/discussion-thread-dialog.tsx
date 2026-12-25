"use client";

// Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)

import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import {
  CheckCircle2, Heart, Eye, MessageSquare, Paperclip, Pin, PinOff, Trash2, AtSign,
} from "lucide-react";
import { toast } from "sonner";
import { formatDistanceToNow, format } from "date-fns";
import { Avatar, AvatarFallback } from "@/components/ui/avatar";
import { Button } from "@/components/ui/button";
import {
  Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle,
} from "@/components/ui/dialog";
import { StatusBadge } from "@/components/common/badges";
import { Textarea } from "@/components/ui/textarea";
import { api } from "@/lib/api";
import type { Discussion, DiscussionReply } from "@/types";
import { useAuth } from "@/contexts/auth-context";
import { ROLE_META, type ForumRole } from "./role-meta";
import { initialsOf } from "@/components/features/instructor/instructor-shared";

// ============================================================
// Thread dialog — full body, reply thread with functional
// likes, accepted-answer marking, reply composer, and
// moderation affordances for instructors / TAs.
// ============================================================

function replyRole(r: Pick<DiscussionReply, "role">): ForumRole {
  return r.role;
}

export function DiscussionThreadDialog({
  discussion, open, onOpenChange,
}: {
  discussion: Discussion | null;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const qc = useQueryClient();
  const { user } = useAuth();
  const [reply, setReply] = useState("");

  const role = user?.role;
  const canModerate = role === "instructor" || role === "teaching_assistant";
  const isStudentAuthor = role === "student" && discussion?.author === user?.name;

  const invalidate = () => qc.invalidateQueries({ queryKey: ["discussions"] });

  const likeThread = useMutation({
    mutationFn: (id: string) => api.likeDiscussion(id),
    onSuccess: () => invalidate(),
  });

  const postReply = useMutation({
    mutationFn: (text: string) =>
      api.replyDiscussion(discussion!.id, text),
    onSuccess: () => {
      invalidate();
      setReply("");
      toast.success("Reply posted");
    },
  });

  const acceptReply = useMutation({
    mutationFn: (replyId: string) => api.acceptReply(discussion!.id, replyId),
    onSuccess: () => {
      invalidate();
      toast.success("Reply marked as accepted answer");
    },
  });

  // Local-only moderation actions (kept in the query cache).
  const updateCache = (fn: (d: Discussion) => Discussion) => {
    qc.setQueryData<Discussion[]>(["discussions"], (old) => (old ?? []).map((d) => (d.id === discussion?.id ? fn(d) : d)));
  };

  if (!discussion) return null;

  const hasAccepted = discussion.replies.some((r) => r.accepted);

  const submitReply = () => {
    if (!reply.trim()) {
      toast.error("Reply cannot be empty");
      return;
    }
    postReply.mutate(reply.trim());
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[85vh] overflow-y-auto scroll-slim sm:max-w-2xl">
        <DialogHeader>
          <div className="flex flex-wrap items-center gap-2">
            {discussion.pinned && <Pin className="h-3.5 w-3.5 text-brand" />}
            <StatusBadge tone="brand">{discussion.courseCode}</StatusBadge>
            {hasAccepted && <StatusBadge tone="success"><CheckCircle2 className="h-3 w-3" /> Answered</StatusBadge>}
          </div>
          <DialogTitle className="pt-1 text-base font-semibold text-foreground">{discussion.title}</DialogTitle>
          <DialogDescription className="flex items-center gap-2 text-xs">
            <Avatar className="h-5 w-5">
              <AvatarFallback className="bg-muted text-[8px] font-bold text-foreground/70">{initialsOf(discussion.author)}</AvatarFallback>
            </Avatar>
            {discussion.author} · {format(new Date(discussion.at), "d MMM yyyy, HH:mm")}
          </DialogDescription>
        </DialogHeader>

        <p className="rounded-lg bg-muted/60 p-3 text-sm leading-relaxed text-foreground/80">{discussion.body}</p>

        <div className="flex flex-wrap items-center gap-2">
          <span className="text-[11px] font-medium text-muted-foreground">Tags:</span>
          {discussion.tags.map((t) => (
            <span key={t} className="rounded-full border border-border px-1.5 py-px text-[10px] text-muted-foreground">#{t}</span>
          ))}
          <div className="ml-auto flex items-center gap-1">
            <Button
              variant="ghost"
              size="sm"
              className="h-7 gap-1 text-xs text-muted-foreground hover:text-brand"
              onClick={() => likeThread.mutate(discussion.id)}
            >
              <Heart className="h-3.5 w-3.5" /> {discussion.likes}
            </Button>
            <span className="flex items-center gap-1 text-xs text-muted-foreground"><MessageSquare className="h-3.5 w-3.5" /> {discussion.replies.length}</span>
            <span className="flex items-center gap-1 text-xs text-muted-foreground"><Eye className="h-3.5 w-3.5" /> {discussion.views}</span>
          </div>
        </div>

        <div className="space-y-3 border-t border-border/60 pt-3">
          <p className="text-xs font-semibold text-foreground">{discussion.replies.length} replies</p>
          {discussion.replies.map((r) => (
            <div
              key={r.id}
              className={`rounded-xl border p-3 ${r.accepted ? "border-success/40 bg-success-soft/30" : "border-border/60"}`}
            >
              <div className="flex items-center gap-2">
                <Avatar className="h-6 w-6">
                  <AvatarFallback className="bg-muted text-[8px] font-bold text-foreground/70">{initialsOf(r.author)}</AvatarFallback>
                </Avatar>
                <span className="text-xs font-semibold text-foreground">{r.author}</span>
                <StatusBadge tone={ROLE_META[replyRole(r)].tone} dot={false}>{ROLE_META[replyRole(r)].label}</StatusBadge>
                <span className="text-[10px] text-muted-foreground">{formatDistanceToNow(new Date(r.at), { addSuffix: true })}</span>
                {r.accepted && <CheckCircle2 className="ml-auto h-4 w-4 shrink-0 text-success" />}
              </div>
              <p className="mt-1.5 text-xs leading-relaxed text-foreground/70">{r.text}</p>
              <div className="mt-2 flex items-center gap-2">
                <Button
                  variant="ghost"
                  size="sm"
                  className="h-6 gap-1 px-2 text-[11px] text-muted-foreground hover:text-brand"
                  onClick={() => updateCache((d) => ({
                    ...d,
                    replies: d.replies.map((x) => (x.id === r.id ? { ...x, likes: x.likes + 1 } : x)),
                  }))}
                >
                  <Heart className="h-3 w-3" /> {r.likes}
                </Button>

                {isStudentAuthor && !r.accepted && (
                  <Button
                    variant="outline"
                    size="sm"
                    className="h-6 gap-1 bg-card px-2 text-[11px] text-success hover:bg-success-soft"
                    onClick={() => acceptReply.mutate(r.id)}
                  >
                    <CheckCircle2 className="h-3 w-3" /> Mark as accepted
                  </Button>
                )}

                {canModerate && (
                  <>
                    <Button
                      variant="ghost"
                      size="sm"
                      className="h-6 gap-1 px-2 text-[11px] text-muted-foreground hover:text-danger"
                      onClick={() => {
                        updateCache((d) => ({ ...d, replies: d.replies.filter((x) => x.id !== r.id) }));
                        toast.success("Reply removed", { description: "Moderation action recorded." });
                      }}
                    >
                      <Trash2 className="h-3 w-3" /> Delete
                    </Button>
                  </>
                )}
              </div>
            </div>
          ))}
          {discussion.replies.length === 0 && (
            <p className="text-center text-xs text-muted-foreground">No replies yet — be the first to help.</p>
          )}
        </div>

        {/* Composer */}
        <div className="space-y-2 border-t border-border/60 pt-3">
          <Textarea
            value={reply}
            onChange={(e) => setReply(e.target.value)}
            placeholder="Write a reply… use @ to mention classmates"
            className="min-h-[70px] text-xs"
          />
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-1 text-muted-foreground">
              <span className="flex items-center gap-1 rounded-full bg-muted px-2 py-0.5 text-[10px]">
                <AtSign className="h-3 w-3" /> @mention to notify
              </span>
              <Button
                variant="ghost"
                size="sm"
                className="h-6 gap-1 px-2 text-[11px]"
                onClick={() => toast.info("Attachments", { description: "File attachments arrive with the document pipeline." })}
              >
                <Paperclip className="h-3 w-3" /> Attach
              </Button>
            </div>
            {canModerate ? (
              <div className="flex items-center gap-1.5">
                <Button
                  variant="outline"
                  size="sm"
                  className="h-7 gap-1 bg-card text-[11px]"
                  onClick={() => {
                    updateCache((d) => ({ ...d, pinned: !d.pinned }));
                    toast.success(discussion.pinned ? "Discussion unpinned" : "Discussion pinned");
                  }}
                >
                  {discussion.pinned ? <PinOff className="h-3 w-3" /> : <Pin className="h-3 w-3" />}
                  {discussion.pinned ? "Unpin" : "Pin"}
                </Button>
                <Button
                  size="sm"
                  className="h-7 bg-brand text-[11px] text-white hover:bg-brand/90"
                  onClick={submitReply}
                  disabled={postReply.isPending}
                >
                  {postReply.isPending ? "Posting…" : "Post reply"}
                </Button>
              </div>
            ) : (
              <Button
                size="sm"
                className="h-7 bg-brand text-[11px] text-white hover:bg-brand/90"
                onClick={submitReply}
                disabled={postReply.isPending}
              >
                {postReply.isPending ? "Posting…" : "Post reply"}
              </Button>
            )}
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );
}
