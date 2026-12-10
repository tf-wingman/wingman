use libadwaita::{ColorScheme, StyleManager, gtk};
use std::{io, path::Path};
use wingman_terminal::theme::{ColorDepth, Palette, THEMES};

pub const LABELS: [&str; 7] = [
    "System",
    "Material Light",
    "Material Dark",
    "Monokai Extended Light",
    "Monokai Extended Dark",
    "Solarized Light",
    "Solarized Dark",
];

pub fn load(path: Option<&Path>) -> io::Result<u32> {
    let Some(path) = path else { return Ok(0) };
    match std::fs::read_to_string(path) {
        Ok(value) => Ok(THEMES
            .iter()
            .position(|theme| *theme == value.trim())
            .map_or(0, |index| index as u32 + 1)),
        Err(error) if error.kind() == io::ErrorKind::NotFound => Ok(0),
        Err(error) => Err(error),
    }
}

pub fn save(path: Option<&Path>, index: u32) -> io::Result<()> {
    let Some(path) = path else { return Ok(()) };
    if let Some(parent) = path.parent().filter(|path| !path.as_os_str().is_empty()) {
        std::fs::create_dir_all(parent)?;
    }
    std::fs::write(path, theme_id(index).unwrap_or("system"))
}

fn theme_id(index: u32) -> Option<&'static str> {
    THEMES.get(index.checked_sub(1)? as usize).copied()
}

pub fn apply(provider: &gtk::CssProvider, index: u32) {
    let manager = StyleManager::default();
    let choice = theme_id(index);
    manager.set_color_scheme(match choice {
        Some(name) if name.ends_with("-dark") => ColorScheme::ForceDark,
        Some(_) => ColorScheme::ForceLight,
        None => ColorScheme::Default,
    });
    let name = choice.unwrap_or(if manager.is_dark() {
        "material-dark"
    } else {
        "material-light"
    });
    let colors = Palette::new(name, ColorDepth::Rgb).expect("supported theme");
    // Graphical surface colors mirror the Coding web Inbox.
    let [
        rail,
        canvas,
        prompt,
        composer,
        popup,
        edge,
        foreground,
        muted,
        selection,
        accent,
    ] = match name {
        "material-dark" => [
            "#151820", "#1b1f29", "#2a3348", "#232936", "#272c39", "#343a49", "#e7ebf4", "#adb7ca",
            "#303951", "#b2bfff",
        ],
        "monokai-light" => [
            "#f4f0e6", "#faf7ef", "#eee6dc", "#f5f0e6", "#fbf7ee", "#ddd6c8", "#292b24", "#585849",
            "#ece3d8", "#7a255b",
        ],
        "monokai-dark" => [
            "#1b1c17", "#272822", "#3a3b35", "#31332c", "#35362f", "#43443a", "#f3f3e9", "#b8b8ac",
            "#31322c", "#d6c0f5",
        ],
        "solarized-light" => [
            "#f5eed9", "#faf4e2", "#eee5ce", "#fbf5e4", "#f9f1dc", "#ded7c1", "#334b54", "#4e636a",
            "#e2dbc6", "#006b9f",
        ],
        "solarized-dark" => [
            "#00232a", "#002f39", "#1d414c", "#153943", "#123b46", "#224752", "#aabcbc", "#90a8ac",
            "#18383e", "#a9b8ff",
        ],
        _ => [
            "#f0f2f6", "#fafbfe", "#e9edf7", "#f4f6fc", "#f9faff", "#d5dce7", "#283143", "#526076",
            "#e3e7f2", "#3448a3",
        ],
    };
    provider.load_from_data(&format!(
        r#"
        @define-color window_bg_color {rail};
        @define-color window_fg_color {foreground};
        @define-color view_bg_color {canvas};
        @define-color view_fg_color {foreground};
        @define-color headerbar_bg_color {canvas};
        @define-color headerbar_fg_color {foreground};
        @define-color accent_color {accent};
        @define-color accent_bg_color {accent};
        @define-color accent_fg_color {rail};
        @define-color error_color {error};
        window.coding {{ background: {rail}; color: {foreground}; }}
        .coding {{ font-family: Inter, "Noto Sans", sans-serif; font-size: 13px; color: {foreground}; }}
        .coding .conversation {{ background: {canvas}; border-radius: 10px; border: 1px solid {edge}; }}
        .coding .coding-inbox, .coding .coding-inbox scrolledwindow {{ background: {rail}; }}
        .coding .coding-inbox {{ padding: 8px 2px 8px 8px; }}
        .coding .session-header {{ min-height: 44px; padding: 0 11px; }}
        .coding .inbox-header {{ min-height: 43px; padding: 0 2px; }}
        .coding .session-header button, .coding .inbox-header button {{ min-width: 27px; min-height: 27px; padding: 0 3px; border-radius: 5px; }}
        .coding .session-title, .coding .row-title {{ font-weight: 500; }}
        .coding .session-details {{ padding: 8px; }}
        .coding .inbox-action {{ min-height: 30px; padding: 0 9px; border-radius: 5px; }}
        .coding .inbox-action label, .coding .inbox-action image {{ color: {muted}; font-weight: 400; }}
        .coding .fleet-item:hover, .coding .inbox-action:hover {{ background: {hover}; }}
        .coding .inbox-section {{ color: {muted}; font-weight: 500; margin: 16px 0 9px 11px; }}
        .coding .inbox-find, .coding .inbox-status {{ margin: 5px 7px; }}
        .coding .fleet-item {{ min-height: 52px; padding: 0 8px; margin: 0 1px; border-radius: 6px; }}
        .coding .fleet-item label, .coding .inbox-action label {{ line-height: 1; }}
        .coding .fleet-item .muted, .coding .composer-toolbar button label {{ font-weight: 400; }}
        .coding .current {{ background: {selection}; }}
        .coding .thread-glyph, .coding .thread-status {{ color: {muted}; margin-top: 1px; }}
        .coding .thread-status {{ color: {accent}; }}
        .coding .conversation .timeline {{ padding-top: 19px; }}
        .coding .timeline label {{ font-size: 14px; line-height: 1.12; }}
        .coding .coding-work {{ margin: 5px 0 8px 0; }}
        .coding .coding-work > box {{ padding: 4px 8px 4px 10px; }}
        .coding .coding-work label {{ font-size: 12px; color: {muted}; }}
        .coding .prepared-input > button {{ min-width: 18px; min-height: 19px; padding: 0; color: {muted}; }}
        .coding .coding-excerpt {{ padding: 8px 12px; background: {composer}; }}
        .coding .coding-excerpt label {{ font-family: monospace; }}
        .coding .muted {{ color: {muted}; }}
        .coding .coding-error {{ color: {error}; }}
        .coding .coding-added {{ color: {good}; }}
        .coding .conversation-entry {{ padding: 4px 0; margin: 0 0 13px 0; }}
        .coding .conversation-prompt {{ background: {prompt}; border-radius: 10px; padding: 8px 12px; margin-bottom: 18px; }}
        .coding .coding-composer {{ background: {composer}; border: 1px solid {edge}; border-radius: 10px; padding: 7px 8px; min-height: 73px; }}
        .coding .coding-input, .coding .coding-input textview, .coding .coding-input textview text {{ background: transparent; color: {foreground}; }}
        .coding .coding-input textview {{ font-size: 14px; }}
        .coding .coding-input textview:focus-visible {{ outline-offset: -1px; }}
        .coding .composer-toolbar > button {{ min-height: 27px; padding: 0 7px; border-radius: 5px; }}
        .coding .composer-toolbar .composer-role {{ color: {muted}; margin: 0 5px; }}
        .coding .composer-toolbar .coding-send {{ color: {rail}; background: {accent}; min-width: 26px; padding: 0 2px; }}
        .coding .composer-toolbar .coding-send:disabled {{ opacity: .55; }}
        .coding .coding-table {{ margin: 7px 0; }}
        .coding .coding-table .table-cell {{ padding: 5px 9px; border-bottom: 1px solid {edge}; }}
        .coding .coding-table .table-heading {{ font-weight: 600; background: {composer}; }}
        .coding .inbox-menu > contents {{ border-radius: 6px; padding: 2px; background: {popup}; color: {foreground}; border: 1px solid {edge}; box-shadow: 0 7px 20px rgba(0,0,0,0.26); }}
        .coding .inbox-menu button, .coding .inbox-menu expander title {{ min-height: 26px; border-radius: 4px; }}
        .coding .inbox-menu expander title {{ padding: 0 8px; }}
        .coding .inbox-menu expander {{ min-width: 142px; }}
        .coding .connection-menu entry {{ min-width: 280px; }}
        .coding :focus-visible {{ outline: 2px solid {accent}; outline-offset: -2px; }}
        "#,
        hover = selection,
        error = colors.bad,
        good = colors.good,
    ));
}
