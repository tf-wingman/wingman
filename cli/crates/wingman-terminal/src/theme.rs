//! Six shared themes with explicit terminal color-depth fallbacks.

use anyhow::{Result, bail};
use ratatui::style::{Color, Modifier, Style};

pub const THEMES: [&str; 6] = [
    "material-light",
    "material-dark",
    "monokai-light",
    "monokai-dark",
    "solarized-light",
    "solarized-dark",
];

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum ColorDepth {
    Rgb,
    Indexed,
    Ansi16,
    Monochrome,
}

impl ColorDepth {
    pub fn detect() -> Self {
        Self::from_environment(
            std::env::var("TERM").ok().as_deref(),
            std::env::var("COLORTERM").ok().as_deref(),
            std::env::var_os("NO_COLOR").is_some(),
        )
    }

    pub fn from_environment(term: Option<&str>, color_term: Option<&str>, no_color: bool) -> Self {
        if no_color || term == Some("dumb") {
            return Self::Monochrome;
        }
        if matches!(color_term, Some("truecolor" | "24bit")) {
            return Self::Rgb;
        }
        if term.is_some_and(|term| term.contains("256color")) {
            return Self::Indexed;
        }
        Self::Ansi16
    }
}

#[derive(Clone, Copy)]
pub struct Palette {
    pub background: Color,
    pub foreground: Color,
    pub muted: Color,
    pub border: Color,
    pub accent: Color,
    pub selection: Color,
    pub good: Color,
    pub bad: Color,
    pub monochrome: bool,
}

impl Palette {
    pub fn new(name: &str, depth: ColorDepth) -> Result<Self> {
        let colors = match name {
            "material-light" => [
                0xf5f6f9, 0x202737, 0x586376, 0xdce1e9, 0x3448a3, 0xe9edff, 0x156346, 0xac2339,
            ],
            "material-dark" => [
                0x141720, 0xedf1f9, 0xa7b1c4, 0x343c4d, 0xb2bfff, 0x2f3959, 0x9be0bf, 0xffacb8,
            ],
            "monokai-light" => [
                0xf8f5ec, 0x292b24, 0x666454, 0xded9ca, 0x7a255b, 0xf3e6ed, 0x156346, 0xac2339,
            ],
            "monokai-dark" => [
                0x1c1d18, 0xf8f8e9, 0xb4b5a4, 0x44463a, 0xe0b5d3, 0x40313c, 0xb4d787, 0xffacb8,
            ],
            "solarized-light" => [
                0xfdf6e3, 0x334b54, 0x526970, 0xd9d2bd, 0x006b9f, 0xe0edf0, 0x156346, 0xac2339,
            ],
            "solarized-dark" => [
                0x002b36, 0xeee8d5, 0xa9b9b8, 0x38606b, 0x78c6e8, 0x104b5d, 0xb4d787, 0xffacb8,
            ],
            _ => bail!("Choose one of the six supported themes"),
        };
        let [
            background,
            foreground,
            muted,
            border,
            accent,
            selection,
            good,
            bad,
        ] = colors.map(|color| convert(color, depth));
        Ok(Self {
            background,
            foreground,
            muted,
            border,
            accent,
            selection,
            good,
            bad,
            monochrome: depth == ColorDepth::Monochrome,
        })
    }

    pub fn base(self) -> Style {
        Style::new().fg(self.foreground).bg(self.background)
    }

    pub fn selected(self) -> Style {
        if self.monochrome {
            self.base()
                .add_modifier(Modifier::REVERSED | Modifier::BOLD)
        } else {
            self.base().bg(self.selection).add_modifier(Modifier::BOLD)
        }
    }
}

const BASIC: [u32; 16] = [
    0x000000, 0x800000, 0x008000, 0x808000, 0x000080, 0x800080, 0x008080, 0xc0c0c0, 0x808080,
    0xff0000, 0x00ff00, 0xffff00, 0x0000ff, 0xff00ff, 0x00ffff, 0xffffff,
];

fn components(color: u32) -> (u8, u8, u8) {
    ((color >> 16) as u8, (color >> 8) as u8, color as u8)
}

fn indexed_color(index: usize) -> u32 {
    if index < 16 {
        return BASIC[index];
    }
    if index >= 232 {
        let level = (8 + (index - 232) * 10) as u32;
        return (level << 16) | (level << 8) | level;
    }
    let levels = [0u32, 95, 135, 175, 215, 255];
    let index = index - 16;
    (levels[index / 36] << 16) | (levels[(index / 6) % 6] << 8) | levels[index % 6]
}

fn distance(left: u32, right: u32) -> u32 {
    let (lr, lg, lb) = components(left);
    let (rr, rg, rb) = components(right);
    (i32::from(lr) - i32::from(rr)).pow(2) as u32
        + (i32::from(lg) - i32::from(rg)).pow(2) as u32
        + (i32::from(lb) - i32::from(rb)).pow(2) as u32
}

pub fn convert(color: u32, depth: ColorDepth) -> Color {
    if depth == ColorDepth::Monochrome {
        return Color::Reset;
    }
    if depth == ColorDepth::Rgb {
        let (red, green, blue) = components(color);
        return Color::Rgb(red, green, blue);
    }
    let size = if depth == ColorDepth::Ansi16 { 16 } else { 256 };
    let index = (0..size)
        .min_by_key(|index| distance(color, indexed_color(*index)))
        .unwrap_or(0);
    if depth == ColorDepth::Indexed {
        return Color::Indexed(index as u8);
    }
    [
        Color::Black,
        Color::Red,
        Color::Green,
        Color::Yellow,
        Color::Blue,
        Color::Magenta,
        Color::Cyan,
        Color::Gray,
        Color::DarkGray,
        Color::LightRed,
        Color::LightGreen,
        Color::LightYellow,
        Color::LightBlue,
        Color::LightMagenta,
        Color::LightCyan,
        Color::White,
    ][index]
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn all_themes_have_each_supported_color_depth() {
        for theme in THEMES {
            for depth in [
                ColorDepth::Rgb,
                ColorDepth::Indexed,
                ColorDepth::Ansi16,
                ColorDepth::Monochrome,
            ] {
                let palette = Palette::new(theme, depth).unwrap();
                if depth == ColorDepth::Monochrome {
                    assert_eq!(palette.foreground, Color::Reset);
                    assert!(palette.selected().add_modifier.contains(Modifier::REVERSED));
                }
            }
        }
    }

    #[test]
    fn terminal_capabilities_select_the_expected_fallback() {
        assert_eq!(
            ColorDepth::from_environment(Some("xterm-256color"), None, false),
            ColorDepth::Indexed
        );
        assert_eq!(
            ColorDepth::from_environment(Some("linux"), None, false),
            ColorDepth::Ansi16
        );
        assert_eq!(
            ColorDepth::from_environment(None, Some("truecolor"), true),
            ColorDepth::Monochrome
        );
    }
}
