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
    let surface = match name {
        "material-dark" => "#1b202c",
        "monokai-light" => "#fffdf6",
        "monokai-dark" => "#24251f",
        "solarized-light" => "#fffaf0",
        "solarized-dark" => "#073642",
        _ => "#ffffff",
    };
    provider.load_from_data(&format!(
        r#"
        @define-color window_bg_color {background};
        @define-color window_fg_color {foreground};
        @define-color view_bg_color {surface};
        @define-color view_fg_color {foreground};
        @define-color headerbar_bg_color {surface};
        @define-color headerbar_fg_color {foreground};
        @define-color accent_color {accent};
        @define-color accent_bg_color {accent};
        @define-color accent_fg_color {background};
        @define-color error_color {error};
        window.coding, .coding .navigation-sidebar {{ background: {background}; color: {foreground}; }}
        .coding .conversation {{ background: {surface}; color: {foreground}; }}
        .coding .row-title {{ font-weight: 600; }}
        .coding .muted {{ color: {muted}; }}
        .coding .coding-error {{ color: {error}; }}
        .coding .coding-added {{ color: {good}; }}
        .coding .coding-work {{ margin: 2px 0 8px 0; }}
        .coding .coding-work > box {{ padding: 4px 8px 4px 10px; }}
        .coding .coding-excerpt {{ padding: 8px 12px; background: {background}; }}
        .coding .conversation label {{ line-height: 1.25; }}
        .coding .conversation-entry {{ padding: 8px 4px; }}
        .coding .conversation-prompt {{ background: {background}; border-radius: 12px; padding: 10px 14px; margin: 8px 0 12px 30px; }}
        .coding .coding-input, .coding .coding-input textview {{ background: {background}; border-radius: 9px; }}
        .coding .conversation expander {{ padding: 3px 0; }}
        .coding .fleet-item {{ padding: 0; }}
        .coding .fleet-item .muted {{ font-weight: 400; font-size: 0.9em; }}
        .coding .current .fleet-item {{ background: {selection}; color: {foreground}; }}
        .coding .current .row-title {{ font-weight: 800; }}
        .coding :focus-visible {{ outline: 2px solid {accent}; outline-offset: -2px; }}
        "#,
        background = colors.background,
        foreground = colors.foreground,
        accent = colors.accent,
        muted = colors.muted,
        error = colors.bad,
        good = colors.good,
        selection = colors.selection,
    ));
}
