# UI design plan (section 9.2)

## 1. Grounding

- **Product:** academic workload planning. It turns deadlines into hours and shows when hours pile up.
- **Audiences:** students who are juggling 4–6 courses; instructors who set deadlines; coordinators and department heads who look across courses; advisors and guardians who support a student; admins and helpdesk who run the system.
- **Primary job per dashboard**
  - Student: *decide what to work on next.*
  - Instructor: *see whether my deadline lands on an overloaded week.*
  - Coordinator / Department head: *see where load is concentrated.*
  - Advisor: *see who may need a conversation, and why.*
  - Guardian: *see what's coming up (read-only).*
  - Admin: *change a policy safely and see who changed what.*
  - Helpdesk: *find the account and the minimal facts to resolve a ticket.*

## 2. Plan

### Color (verified with WCAG relative luminance; script output in docs/evidence/contrast.txt)

| Token | Hex | Use | Contrast |
|---|---|---|---|
| `--surface` | `#F2F4F1` | Workspace (cool chalk, not cream) | – |
| `--panel` | `#FFFFFF` | Cards and panels | – |
| `--ink` | `#1B2320` | Text | 16.1:1 on panel, 14.5:1 on surface |
| `--muted` | `#56625C` | Secondary text | 6.4:1 / 5.8:1 |
| `--border` | `#D5DBD6` | Decorative dividers only | – |
| `--control` | `#7C8983` | Input and control outlines | 3.6:1 (UI 3:1) |
| `--accent` | `#2D4FA0` | Links, primary buttons, focus | 7.7:1 |
| `--light` | `#2E7A57` | Workload: Light | 5.2:1 |
| `--moderate` | `#8F6B0E` | Workload: Moderate | 4.9:1 (only on white) |
| `--heavy` | `#B04A26` | Workload: Heavy | 5.5:1 |
| `--overloaded` | `#8A2C5C` | Workload: Overloaded | 8.1:1 |

Heatmap cells use light tints of each level (ink text stays 12–14:1). Levels are never color alone: each
has a glyph (○ ◔ ◕ ●), a word, and the hours number.

### Type

**Atkinson Hyperlegible Next** (variable, self-hosted via `@fontsource-variable`), one family for everything.
Chosen because this product is read under deadline stress and is full of easily confused characters:
course codes (CSE470 vs CSE47O), section numbers, dates and hours. Atkinson was designed by the Braille
Institute to separate 1/l/I and 0/O. It ships `tnum`, used for every number column, the heatmap and
the timer. Scale (1.2 minor third on a 16 px base): 13.3 / 16 / 19.2 / 23 / 27.6 px; weights 400, 600,
760. Prose max width 68ch.

### Layout concept

Persistent left sidebar, compact 56 px top bar, and a content column where **the weekly heatmap is the
first thing a student sees**. Everything else sits beneath it at lower visual weight. Radii vary by role:
shell 0, panels 12 px, inner list rows 8 px, chips fully round, heatmap cells 6 px.

```
Student                                       Instructor (section)
┌────────┬──────────────────────────────┐     ┌────────┬──────────────────────────────┐
│ side   │ topbar: search · bell · me   │     │ side   │ topbar                        │
│ nav    ├──────────────────────────────┤     │        ├──────────────────────────────┤
│        │ "Your week is heavy." 1 line │     │        │ Section picker   [New assess.]│
│        │ ┌──────────────────────────┐ │     │        │ ┌──────────────────────────┐ │
│        │ │ HEATMAP 6 weeks × 7 days │ │     │        │ │ Cohort heatmap (median h, │ │
│        │ │ + details panel          │ │     │        │ │ share overloaded)         │ │
│        │ └──────────────────────────┘ │     │        │ └──────────────────────────┘ │
│        │ Next 7 days (2/3) │ Progress │     │        │ Upcoming │ Extension queue    │
│        │ Overdue           │ Courses  │     │        │ (clash flags)                 │
│ Help   │                   │ Actions  │     │ Help   │                               │
└────────┴──────────────────────────────┘     └────────┴──────────────────────────────┘

Department head                                Calendar
┌────────┬──────────────────────────────┐     ┌────────┬──────────────────────────────┐
│        │ Filters (shared w/ exports)  │     │        │ [Month|Week|Agenda] filters   │
│        │ Department heatmap           │     │        │ grid; mobile => agenda list    │
│        │ Rates table: n / d / cohort  │     │        │ each deadline shows its zone   │
│        │ By course table   [Export]   │     │        │ keyboard: buttons per event    │
└────────┴──────────────────────────────┘     └────────┴──────────────────────────────┘
```

Alignment: left-aligned text everywhere; numbers right-aligned in tables; heatmap columns align to
weekday headers. Mobile (< 720 px): sidebar becomes a top menu button; the heatmap switches to a
**one-week strip with a week stepper** (purpose-built, not shrunk); calendar defaults to Agenda.

### Principles

1. Hours are the unit. Every load number is hours, with the available hours next to it.
2. A verdict before a number: "Your week is heavy" leads; the ratio supports it.
3. Explain every flag: each alert and suggestion has a "Why you're seeing this" line.
4. Quiet chrome, one loud element (the heatmap).

## 3. Review against the brief (what changed and why)

- *First draft used Inter + an indigo primary + four equal KPI tiles on top.* That is the generic SaaS
  dashboard. Changed to Atkinson Hyperlegible Next (legibility of codes and numbers is a real
  requirement here) and replaced the KPI tiles with a one-line verdict sentence above the heatmap.
- *First draft used a red/amber/green traffic light for levels.* Red/green alone fails color-vision
  deficiencies and reads as alarmist. Changed to a warming ramp (green → ochre → rust → plum) plus
  glyphs and words.
- *First draft gave every card the same radius and shadow.* Changed to radius by role, and shadows only
  on overlays (menus, dialogs). Panels use a 1 px border.
- The reference's promotional panel and sample people/numbers are not reproduced.

## 4. Critique log (after screenshots)

See docs/evidence/screenshots/ and docs/evidence/a11y.json. Removed per screen: a decorative divider
under the welcome line (student), duplicate section title (instructor), chart gridline labels at
quarter steps (department), legend border (calendar).
