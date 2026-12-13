# Match the OpenCode session screen and Desktop Inbox

> Historical Wingman client plan. Air Command owns current client development.
> The original client paths are available at Wingman revision `eb5a854`.
> https://github.com/tf-wingman/air-command

Wingman Coding should open into a conversation. Use OpenCode's in-session terminal as the CLI target and its Desktop **Inbox** layout as the web and native Linux targets. This plan takes precedence over the earlier [workspace redesign](CODING_CLIENTS_UX.md) for startup, sidebar, typography, composition and color. The [Coding client plan](CODING_CLIENTS.md) still defines the workflows and API contracts.

## Visual references

I inspected the supplied `~/dwnl/desktop.png` (5111×2811) and `~/dwnl/cli.png` (3840×2160). They establish the design target. I also reopened the same recorded Hello World turn in both installed OpenCode apps, selected Inbox on desktop, hid both CLI sidebars, and changed themes. These captures are from isolated preferences at 1440×900. The desktop was at 100% zoom. Kitty was 144×37 cells. The recorded model appears as unavailable in the isolated profile.

| Surface | Fresh captures |
| --- | --- |
| Desktop 2.5.1, Inbox | [Solarized Dark](references/opencode/desktop-inbox-solarized.png) · [Solarized Light](references/opencode/desktop-inbox-solarized-light.png) · [Monokai Dark](references/opencode/desktop-inbox-monokai.png) · [Open menu](references/opencode/desktop-inbox-menu.png) · [Menu and sidebar in motion](references/opencode/desktop-inbox-motion.mp4) |
| CLI 2.4.4, in session | [Solarized Dark](references/opencode/cli-solarized.png) · [Monokai Dark](references/opencode/cli-monokai.png) · [Live theme preview](references/opencode/cli-theme-picker.png) · [80×24](references/opencode/cli-80x24.png) |

The source checkout used for measurements is revision `7cfe71d1`. Under `packages/app/src`, see `shell/titlebar/inbox.tsx`, `shell/panel-motion.ts` and `session/session-frame.tsx`. Under `packages/ui/src`, see `styles/tailwind/index.css`, `navigation/menu/menu.css` and `theme/v2`. The terminal references are `packages/tui/src/routes/session/index.tsx`, `component/prompt/index.tsx`, `component/dialog-theme-list.tsx` and `theme/assets/{solarized,monokai}.json` under the same TUI source directory. https://github.com/anomalyco/opencode/tree/7cfe71d1c33f861f7819e6d691dc93f15b213f9d

## 1. Build the CLI session first

Wingman currently opens the fleet, enables the wide rail by default and enters reading mode when opening an existing thread. Its shared service header, second title line, action row and key legend consume the space that OpenCode gives to the exchange. Its transcript styles whole rows, which loses the distinctions inside the table in the supplied screenshot.

| Region | Implementation target |
| --- | --- |
| Top | One cell row with the current thread title on a quiet tab and a small `+` for New thread. Make the title open the thread switcher. Keep both sidebars closed at every startup width. |
| Transcript | Use two-cell outer gutters at ordinary widths. A user turn has a full-width tinted band, one left rule and two cells of inner padding. Align the assistant text and collapsed work summary with the prompt text. Start a short exchange near the top and leave the remaining space below the reply. Long exchanges scroll independently of the composer. |
| Reply | Render actual styled spans for strong text, inline code, links and lists. Render Markdown tables with aligned columns, quiet rules and wrapping cells. Test the two-column example from the supplied screenshot at 80 columns. Keep the existing work disclosure and file evidence. Put turn metadata on one muted line using recorded values. |
| Composer and footer | Pin a full-width tinted input band above one footer row. Match OpenCode's left rule, inset cursor, blank line and role/model/effort line. At 80×24 the captured one-line input occupies roughly four and a half cell rows including its half-block edge. Footer left shows workspace and node. Right shows `Ctrl-P commands` and any authoritative usage that fits. |
| Thread switching | `Ctrl-P → Threads` or clicking the title opens a collapsible left list with New thread, thread titles and owner/workspace. Use an overlay at 80 columns and a docked list when space permits. Arrows move, Enter selects, Escape closes. Return focus to the previous draft on cancellation or the selected thread's composer on selection. The right side stays available to the transcript. |

Use the configured endpoint. An explicit thread selection wins, followed by the last open thread for that deployment, then the first open directory entry. An empty fleet uses the same frame with one **New thread** action. Creation still requires the user to choose its target. Focus a writable composer immediately. A pending decision exposes its existing controls, and a read-only thread can be inspected. Keep Wingman's Ctrl-S send, Enter newline and literal paste. Recognize `/theme` as an exact local command on explicit activation, so pasted text and ordinary slash-containing messages remain drafts. Implement keyboard selection in the existing command menu and expose the sidebar and theme commands there.

Start in [terminal layout](../../cli/apps/coding/src/view.rs), [input and startup](../../cli/apps/coding/src/main.rs) and [timeline](../../cli/apps/coding/src/timeline.rs). Use a Coding-specific session frame. Retain the shared reader's anchors, Unicode cell handling, textarea, pointer targets and color-depth conversion. Reuse the native clients' existing Markdown parser for the required spans and table cells.

## 2. Build one graphical composition in React and GTK

In the 1440×900 capture, the panel starts at **x=248**, the **720 px** composer starts at **x=480**, and its lower edge sits about **20 px** above the window bottom. The entire conversation is centered in the area to the right of the Inbox. Centering it in the whole window visibly misaligns the screen.

| Region | Implementation target at 100% |
| --- | --- |
| Inbox | Start with a 240 px rail, 8 px shell inset and a top row with menu and collapse controls. Follow with compact icon-and-label rows for Threads, Find thread and New thread. Show Drafts when local drafts exist, then Open threads. Use 54 px thread rows, 8 px padding, a 16 px identifying glyph, a 13 px title and a muted second line for workspace and node. Use a quiet selected fill and 6 px corners. Give waiting or offline threads a small legible indicator. |
| Fleet data | Keep the full paged fleet reachable. Render local drafts once. Use the directory's creation order for Open threads. Its `observed_at` measures node reachability, so leave the reference's relative activity age empty. Find matches title, workspace and node on loaded results. Offer “Search next page” while a cursor remains and declare an exhausted search only after the last page. Place ended history and connection settings behind existing actions. |
| Session | Inset the main panel 8 px with 10 px corners and one subtle edge. Use one shallow header with workspace / thread and an overflow button. Center a 744 px conversation container with 12 px composer gutters. Right-align the tinted user bubble. Left-align the work line and unboxed reply, with generous space between turns. Give source links and inline code distinct treatments. |
| Type | The desktop reference uses Inter for UI and prose. Start at 14 px / 21 px for conversation text and 13 px / 16 px for Inbox rows and menu labels. Use regular body weight, medium titles, and monospace for paths and code. Compare at the same scale before adjusting widths. The terminal inherits the user's font. |
| Composer | Use one rounded surface, about 88 px high for a one-line idle draft in the reference. Place the input above a single toolbar with attachment, role, provider/model, supported effort and send. A fixed role is a label. Use the existing actions for editable settings. Align the composer to the reading column and preserve its bottom inset as it grows. |
| Resize and focus | On a narrow window the conversation fills the width. Show the same Inbox as a drawer and restore its selection and scroll when reopened. Keep window controls and native text selection in GTK. Keep deep links, Back, zoom and keyboard focus in the webapp. Present approvals beside the composer and retain the draft through thread switches and failed sends. |

Build React first in [the workspace route](../../frontend/apps/coding/src/main.tsx), [Coding CSS](../../frontend/apps/coding/src/coding.css) and [the thread](../../frontend/apps/coding/src/thread.tsx). Then use the same dimensions in [GTK composition](../../cli/apps/coding-desktop/src/app.rs), [native composer](../../cli/apps/coding-desktop/src/app/coding.rs) and [GTK styling](../../cli/apps/coding-desktop/src/theme.rs). Both clients open with the Inbox visible at desktop width and use the same thread-selection order as the CLI. Reuse native navigation, popovers, file picking and existing API actions. The first pass covers the session, Inbox, composer and the visible surfaces of their menus. Product differentiation and deeper menu design follow visual review.

## 3. Match rendered color, corners and motion

These are sampled **flat fills**, away from borders, shadows and glyphs. Desktop and terminal OpenCode resolve the same named theme differently. Use the supplied desktop image for its Solarized finish and the 100% desktop captures for geometry. The two independent CLI Solarized captures agree on all three surfaces.

| Dark reference | Inbox | Conversation canvas | User prompt | Composer |
| --- | --- | --- | --- | --- |
| Supplied desktop, Solarized | `#00232a` | `#002f39` | `#1d414c` | `#153943` |
| Fresh desktop, Solarized | `#001d26` | `#002b36` | `#173f4b` | `#0d3641` |
| Fresh desktop, Monokai | `#1b1c17` | `#272822` | `#3a3b35` | `#31332c` |
| CLI, Solarized | — | `#002b36` | `#04313c` | `#0b3642` |
| CLI, Monokai | — | `#272822` | `#2d2e29` | `#36372e` |

- Define the small set of Coding colors used by these screens. Give the canvas, rail, prompt, composer, popup, selection, body, secondary text and focus their own roles. In the Solarized CLI, the rule is blue, body text is `#839496`, strong emphasis is orange and inline code is green. In Monokai the rule is violet, body text is warm white and inline code is lime. Keep the six existing theme IDs and saved preferences. Use the existing 4.5:1 text contrast requirement when choosing legible secondary labels. Keep shared admin themes scoped to their apps.
- In the CLI, `/theme` opens a searchable picker over the current session. Filtering or moving previews the **whole screen**. Enter saves the choice once. Escape restores the original. Test the same flow with a draft, including indexed color and monochrome. Widths, bold text and selection markers continue to carry meaning there.
- On web and GTK, give menus a 6 px outer radius, 2 px inset, 28 px rows, 4 px item corners and one soft floating shadow. Anchor to the invoking control, flip near a viewport edge, and restore focus on dismissal. Reserve the larger 10 px radius for the conversation panel and composer. Keep a single keyboard focus indicator on the active control.
- The recorded Inbox menu appears promptly. The sidebar and reading column move together with a short, non-bouncing settle. OpenCode's source bounds panel motion at 150–300 ms. Start around 200 ms using CSS and native GTK transitions. Preserve the reader's position while the column changes width. With reduced motion, switch immediately. In the terminal, change the layout in one redraw.

## 4. Accept the layout before expanding the scope

1. **CLI proof.** Capture the installed Wingman binary in the same Kitty font and grid as the 144×37 and 80×24 references, with both sidebars closed. Compare a short turn and a table. Overlay the title strip, prompt rule, text starts, composer edges and footer. Require matching row/column positions on the same fixture. Open the left list, switch threads, type immediately and cancel a theme preview with a multiline draft intact.
2. **Graphical proof.** Capture the systemd-served webapp and the installed GTK app at 1440×900, 100% scale, on the same turn. Overlay each with Desktop Inbox. Target the panel, rail, composer and reading-column edges within 4 logical px. Compare row height, menu corners, selected fill and flat color samples. Mask variable text, cursor blink and OS decorations. Also check a narrow GTK window and 390 px web view for clipping.
3. **Short workflow check.** Use two identically named threads on different nodes, a pending approval, and a long reply scrolled away from the bottom. Switching, resizing or opening a menu must preserve the correct owner, draft and reading position. Run one live turn each with Codex and OpenCode. Smoke-test all six themes. Deliver before/after captures and a short menu/sidebar recording for the Commander's visual review.

Implement this pass entirely in the three existing clients using their current Wingman APIs and configuration.

## Ownership and handback

Use one owner per surface. The [CLI checklist](coding-inbox/cli.md), [web checklist](coding-inbox/web.md) and [GTK checklist](coding-inbox/desktop.md) specify their files, interactions, captures and acceptance checks. Each owner works through their brief and reports once on completion or when a decision is needed.

The integration owner maintains the shared transcript behavior, runs one real Codex and one real OpenCode turn, checks the installed clients and systemd-served webapp, and publishes the [acceptance evidence](../AUDITS/CODING_CLIENTS_ACCEPTANCE.md). New visual findings go into the owning checklist. Final captures and measured exceptions belong in the acceptance record.
