//! Inert terminal content and editing at Unicode grapheme boundaries.

use crossterm::event::{KeyCode, KeyEvent, KeyModifiers};
use unicode_segmentation::UnicodeSegmentation;
use unicode_width::UnicodeWidthStr;

pub fn inert(text: &str) -> String {
    let stripped = strip_ansi_escapes::strip(text.replace('\t', "    "));
    String::from_utf8_lossy(&stripped)
        .chars()
        .filter(|character| !character.is_control() || *character == '\n' || *character == '\t')
        .collect::<String>()
}

pub fn cell(text: &str, width: usize) -> String {
    let clean = inert(text).replace('\n', " ");
    let mut output = String::new();
    let mut occupied = 0;
    for grapheme in clean.graphemes(true) {
        occupied += UnicodeWidthStr::width(grapheme);
        if occupied > width {
            break;
        }
        output.push_str(grapheme);
    }
    output
}

#[derive(Clone, Debug, Default)]
pub struct TextInput {
    text: String,
    cursor: usize,
}

pub fn padded(text: &str, width: usize) -> String {
    let mut output = cell(text, width);
    output.push_str(&" ".repeat(width.saturating_sub(UnicodeWidthStr::width(output.as_str()))));
    output
}

impl TextInput {
    pub fn text(&self) -> &str {
        &self.text
    }
    pub fn new(text: impl Into<String>) -> Self {
        let text = inert(&text.into()).replace('\n', " ");
        Self {
            cursor: text.len(),
            text,
        }
    }

    pub fn insert(&mut self, text: &str) {
        let clean = inert(text).replace('\n', " ");
        self.text.insert_str(self.cursor, &clean);
        self.cursor += clean.len();
        // Insertion may join a combining mark to the surrounding grapheme.
        self.cursor = self
            .boundaries()
            .into_iter()
            .find(|position| *position >= self.cursor)
            .unwrap_or(self.text.len());
    }

    pub fn cursor_columns(&self) -> usize {
        UnicodeWidthStr::width(&self.text[..self.cursor])
    }

    pub fn handle(&mut self, event: KeyEvent) -> bool {
        if event.modifiers == KeyModifiers::CONTROL {
            match event.code {
                KeyCode::Char('a') => self.cursor = 0,
                KeyCode::Char('e') => self.cursor = self.text.len(),
                KeyCode::Char('u') => {
                    self.text.clear();
                    self.cursor = 0;
                }
                KeyCode::Char('k') => self.text.truncate(self.cursor),
                _ => return false,
            }
            return true;
        }
        match event.code {
            KeyCode::Char(character)
                if !event
                    .modifiers
                    .intersects(KeyModifiers::CONTROL | KeyModifiers::ALT) =>
            {
                self.insert(&character.to_string());
            }
            KeyCode::Left => {
                self.cursor = self.previous();
            }
            KeyCode::Right => {
                self.cursor = self.next();
            }
            KeyCode::Home => {
                self.cursor = 0;
            }
            KeyCode::End => {
                self.cursor = self.text.len();
            }
            KeyCode::Backspace => {
                let previous = self.previous();
                self.text.replace_range(previous..self.cursor, "");
                self.cursor = previous;
            }
            KeyCode::Delete => {
                let next = self.next();
                self.text.replace_range(self.cursor..next, "");
            }
            _ => return false,
        }
        true
    }

    pub fn cursor_at_column(&mut self, column: usize) {
        let mut occupied = 0;
        for (position, grapheme) in self.text.grapheme_indices(true) {
            if occupied + UnicodeWidthStr::width(grapheme) > column {
                self.cursor = position;
                return;
            }
            occupied += UnicodeWidthStr::width(grapheme);
        }
        self.cursor = self.text.len();
    }

    fn boundaries(&self) -> Vec<usize> {
        self.text
            .grapheme_indices(true)
            .map(|(position, _)| position)
            .chain(std::iter::once(self.text.len()))
            .collect()
    }

    fn previous(&self) -> usize {
        self.boundaries()
            .into_iter()
            .rev()
            .find(|position| *position < self.cursor)
            .unwrap_or(0)
    }

    fn next(&self) -> usize {
        self.boundaries()
            .into_iter()
            .find(|position| *position > self.cursor)
            .unwrap_or(self.text.len())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn remote_control_sequences_cannot_change_terminal_modes() {
        assert_eq!(inert("\x1b[31mred\x1b[0m\x1b]0;spoofed title\x07\0"), "red");
        assert_eq!(inert("line\nnext\tcolumn"), "line\nnext    column");
    }

    #[test]
    fn clipping_preserves_wide_and_combining_graphemes() {
        assert_eq!(cell("界e\u{301}x", 3), "界e\u{301}");
        assert_eq!(cell("界", 1), "");
        assert_eq!(padded("界e\u{301}", 5), "界e\u{301}  ");
    }

    #[test]
    fn editing_and_pointer_columns_preserve_utf8_boundaries() {
        let mut input = TextInput::new("界e\u{301}");
        assert_eq!(input.cursor_columns(), 3);
        input.handle(KeyEvent::new(KeyCode::Backspace, KeyModifiers::NONE));
        assert_eq!(input.text, "界");
        input.insert("🙂");
        input.cursor_at_column(1);
        input.insert("A");
        assert_eq!(input.text, "A界🙂");
        input.handle(KeyEvent::new(KeyCode::End, KeyModifiers::NONE));
        input.handle(KeyEvent::new(KeyCode::Backspace, KeyModifiers::NONE));
        assert_eq!(input.text, "A界");
        input.handle(KeyEvent::new(KeyCode::Char('a'), KeyModifiers::CONTROL));
        input.handle(KeyEvent::new(KeyCode::Char('k'), KeyModifiers::CONTROL));
        assert_eq!(input.text, "");
        input.insert("another path");
        input.handle(KeyEvent::new(KeyCode::Char('u'), KeyModifiers::CONTROL));
        assert_eq!(input.text, "");
    }
}
