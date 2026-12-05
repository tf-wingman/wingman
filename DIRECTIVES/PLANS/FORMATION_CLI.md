# Implement wingman-formation

Use the [Formation terminal contract](../CLI_SPECS/FORMATION.md) and [Formation web fixtures](FORMATION_WEB.md). Release a standalone board client capable of using a remote Formation API.

1. **Board and projects.** Implement project selection, lane tabs, wide and narrow layouts, stable card IDs and page cursors. Run the full lifecycle fixture through the six lanes. Resize while a late response for the previous project arrives. Check totals and focus with both keyboard and pointer.
2. **Task reader.** Deliver role-aware detail, single-pane history on narrow screens, scroll anchor, revision chooser and linked Task navigation. Verify original and corrected entries, repeat testing by the same agent, terminal Blocked, and a stop request followed by confirmation. Return to the same filtered board card.
3. **Reports and Commander.** Render numeric values and selectable bars using the web report fixture. Select a Done day with a mouse and with Enter, and compare resulting Task IDs. Exercise empty windows, median duration, unknown hosts and service-local profile totals.
4. **Config and release.** Add revision-bound dispatch setting edits and readback, including a conflict with a web edit. Exercise [terminal acceptance](INDEX.md) in tmux under delayed network updates, check suspended and restored terminal modes, and confirm the installed client works with the other clients absent. Record a trace showing that Task, project and report navigation uses read operations.
