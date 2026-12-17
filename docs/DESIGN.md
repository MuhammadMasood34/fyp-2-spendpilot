# Design

`design/prototype.html` is the reference. When this file and the prototype disagree, follow the prototype.

The look comes from studying Cursor's website and the app windows shown on it in December 2026. Colors were measured from screenshots, so they are close, not official. We borrow the approach: warm paper tones, one dark ink, quiet type, hairline borders, almost no shadow. We do not use Cursor's logo, its typeface, its artwork or its wording.

## Principles

1. **One statement per screen.** Open with a sentence that says what matters, then a gray sentence that says what to do. No row of statistic tiles.
2. **Ink carries the interface.** Orange marks the current month, links and things that need a check. If everything looks orange, something is wrong.
3. **Project color means project.** Never use the three project colors for anything else.
4. **Show the evidence.** Numbers link to charges. Matches say why.
5. **Quiet by default.** A finished state is calm and nearly empty.

## Tokens

Defined in `tokens.css`. Both themes are designed, and follow the system setting.

| Role | Light | Dark |
|---|---|---|
| Page | `#F7F7F4` | `#14120B` |
| Panel, sidebar | `#F2F1ED` | `#1B1913` |
| Hover | `#EBEAE5` | `#26241E` |
| Selected, track | `#E6E5E0` | `#2E2C25` |
| Document canvas | `#CDCCBA` | `#2B2A20` |
| Input, sheet | `#FDFDFB` | `#201E18` |
| Ink | `#26251E` | `#EDECEC` |
| Second ink | `#66645B` | `#A8A69D` |
| Third ink | `#6C6A61` | `#8F8D84` |
| Orange for marks | `#F54E00` | `#F54E00` |
| Orange for text | `#C03D00` | `#FF7A3D` |
| Good | `#1A7556` | `#5CC39B` |
| Problem | `#BF2650` | `#F2728F` |
| Project 1, 2, 3 | `#2F76B5` `#B07A1E` `#B0457F` | `#4F9BDA` `#C08A35` `#CF6BA0` |
| Internal | `#A3A198` | `#6F6D65` |

The three project colors were checked for common color blindness in both themes. An organization will have more than three projects, so assign these to its three pinned projects and use gray plus the name for the rest. Never generate extra colors, and never show a project by color alone.

## Type

Geist for everything, Geist Mono for receipt text. Both are open source and ship with Next.js. Two weights: 400 for nearly everything, 500 for small section headings.

| Use | Size |
|---|---|
| Page statement | 28px, line height 1.22, tracking -0.022em |
| Large figure | 24px |
| Card heading | 15px |
| Body | 14px |
| Secondary | 13px, the smallest size allowed |

Use tabular figures for every amount. Sentence case everywhere.

## Shape

Borders are one pixel of ink at about 10% opacity. Corners are 6px on cards, 10px on the question box and dialogs, full on buttons. Only the question box, the receipt and dialogs may cast a shadow. Spacing is a multiple of 2, and 10px separates neighboring cards.

## Layout

- Sidebar 216px, then content up to 1120px wide.
- Inbox uses the full width as three panes: list 248px, document, review 396px.
- Below 1100px the review pane moves under the document. Below 760px everything stacks and the sidebar becomes a scrolling top bar.

## Components

Button, Pill, Card, ListRow, Table, StatusDot, SplitBar, SplitEditor, QuestionBox, ReceiptViewer, StepTrace, Note, Drawer, Dialog, Toast with Undo, TrendChart, Toggle. Build them once in `apps/web/components/ui`. Use Radix primitives for dialog, menu and focus handling.

**StepTrace** is the signature piece: short past-tense lines that appear as work happens, such as "Read IMG_2041.jpg" and "Matched OpenAI, 13 Dec". Each line must come from a real job event. Never fake progress.

## Words

- Say what happened: "Total needs a check", not "Validation error".
- A button names its result, and the confirmation uses the same verb: Approve, then Approved.
- Errors say what went wrong and what to do next.
- Empty screens offer the next action.

## Accessibility

Keyboard access to everything, visible focus, 4.5:1 contrast for text, 40px touch targets on phones, labels on icon buttons, reduced motion respected, and a table behind every chart.
