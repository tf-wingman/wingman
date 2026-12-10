//! A multiline field preserves stored whitespace and edits at grapheme boundaries.

use crate::theme::Palette;
use crossterm::event::{KeyCode, KeyEvent, KeyModifiers};
use ratatui::{Frame, layout::Rect, widgets::Paragraph};
use unicode_segmentation::UnicodeSegmentation;
use unicode_width::UnicodeWidthStr;

#[derive(Clone)]
pub struct TextArea {
    text: String,
    cursor: usize,
    first: usize,
}

struct Row {
    start: usize,
    end: usize,
    text: String,
}

// Controls are visible editing characters, never terminal instructions. Keep
// their original bytes in the field so an unrelated edit does not rewrite it.
fn displayed(text: &str) -> String {
    text.chars()
        .map(|ch| match ch {
            '\t' => "    ".into(),
            '\u{1b}' => "␛".into(),
            ch if ch.is_control() => "�".into(),
            ch => ch.to_string(),
        })
        .collect()
}

impl TextArea {
    pub fn new(text: String) -> Self {
        Self {
            cursor: text.len(),
            text,
            first: 0,
        }
    }

    pub fn text(&self) -> &str {
        &self.text
    }

    pub fn insert(&mut self, text: &str) {
        self.text.insert_str(self.cursor, text);
        self.cursor += text.len();
        // Pasted combining marks may join the next grapheme.
        self.cursor = self
            .boundaries()
            .into_iter()
            .find(|position| *position >= self.cursor)
            .unwrap_or(self.text.len());
    }

    fn boundaries(&self) -> Vec<usize> {
        self.text
            .grapheme_indices(true)
            .map(|(offset, _)| offset)
            .chain(std::iter::once(self.text.len()))
            .collect()
    }

    fn line_start(&self) -> usize {
        self.text[..self.cursor]
            .rfind('\n')
            .map_or(0, |offset| offset + 1)
    }

    fn line_end(&self) -> usize {
        self.text[self.cursor..]
            .find('\n')
            .map_or(self.text.len(), |offset| {
                let end = self.cursor + offset;
                if end > 0 && self.text.as_bytes()[end - 1] == b'\r' {
                    end - 1
                } else {
                    end
                }
            })
    }

    pub fn key(&mut self, event: KeyEvent) {
        if event.modifiers.contains(KeyModifiers::CONTROL) {
            match event.code {
                KeyCode::Char('a') => self.cursor = self.line_start(),
                KeyCode::Char('e') => self.cursor = self.line_end(),
                KeyCode::Char('u') => {
                    self.text.clear();
                    self.cursor = 0;
                }
                KeyCode::Char('k') => {
                    self.text.replace_range(self.cursor..self.line_end(), "");
                }
                KeyCode::Home => self.cursor = 0,
                KeyCode::End => self.cursor = self.text.len(),
                _ => {}
            }
            return;
        }
        match event.code {
            KeyCode::Char(ch) if !event.modifiers.contains(KeyModifiers::ALT) => {
                self.insert(&ch.to_string())
            }
            KeyCode::Enter => self.insert("\n"),
            KeyCode::Left => {
                self.cursor = self
                    .boundaries()
                    .into_iter()
                    .rev()
                    .find(|position| *position < self.cursor)
                    .unwrap_or(0)
            }
            KeyCode::Right => {
                self.cursor = self
                    .boundaries()
                    .into_iter()
                    .find(|position| *position > self.cursor)
                    .unwrap_or(self.text.len())
            }
            KeyCode::Home => self.cursor = self.line_start(),
            KeyCode::End => self.cursor = self.line_end(),
            KeyCode::Up | KeyCode::Down => {
                let start = self.line_start();
                let column =
                    UnicodeWidthStr::width(displayed(&self.text[start..self.cursor]).as_str());
                let target = if event.code == KeyCode::Up && start > 0 {
                    Some(
                        self.text[..start - 1]
                            .rfind('\n')
                            .map_or(0, |offset| offset + 1),
                    )
                } else if event.code == KeyCode::Down && self.line_end() < self.text.len() {
                    Some(self.line_end() + 1)
                } else {
                    None
                };
                if let Some(target) = target {
                    self.cursor = self.column_at(target, column);
                }
            }
            KeyCode::Backspace => {
                let previous = self
                    .boundaries()
                    .into_iter()
                    .rev()
                    .find(|position| *position < self.cursor)
                    .unwrap_or(0);
                self.text.replace_range(previous..self.cursor, "");
                self.cursor = previous;
            }
            KeyCode::Delete => {
                let next = self
                    .boundaries()
                    .into_iter()
                    .find(|position| *position > self.cursor)
                    .unwrap_or(self.text.len());
                self.text.replace_range(self.cursor..next, "");
            }
            _ => {}
        }
    }

    fn column_at(&self, start: usize, column: usize) -> usize {
        let mut cells = 0;
        for (offset, grapheme) in self.text[start..].grapheme_indices(true) {
            if matches!(grapheme, "\n" | "\r\n") {
                return start + offset;
            }
            let width = UnicodeWidthStr::width(displayed(grapheme).as_str());
            if cells + width > column {
                return start + offset;
            }
            cells += width;
        }
        self.text.len()
    }

    fn rows(&self, width: usize) -> Vec<Row> {
        let width = width.max(1);
        let (mut start, mut cells, mut text) = (0, 0, String::new());
        let mut rows = vec![];
        for (offset, grapheme) in self.text.grapheme_indices(true) {
            if matches!(grapheme, "\n" | "\r\n") {
                rows.push(Row {
                    start,
                    end: offset,
                    text,
                });
                start = offset + grapheme.len();
                cells = 0;
                text = String::new();
                continue;
            }
            let visible = displayed(grapheme);
            let size = UnicodeWidthStr::width(visible.as_str());
            if cells + size > width && offset > start {
                rows.push(Row {
                    start,
                    end: offset,
                    text,
                });
                start = offset;
                cells = 0;
                text = String::new();
            }
            text.push_str(&visible);
            cells += size;
        }
        rows.push(Row {
            start,
            end: self.text.len(),
            text,
        });
        rows
    }

    pub fn row_count(&self, width: usize) -> usize {
        self.rows(width).len()
    }

    pub fn click(&mut self, column: usize, row: usize, width: usize) {
        let rows = self.rows(width);
        if let Some(row) = rows.get(self.first + row) {
            self.cursor = self.column_at(row.start, column).min(row.end);
        }
    }

    pub fn draw(&mut self, frame: &mut Frame, area: Rect, palette: Palette, focused: bool) {
        let rows = self.rows(area.width.into());
        let selected = rows
            .partition_point(|row| row.start <= self.cursor)
            .saturating_sub(1);
        let height = usize::from(area.height).max(1);
        if selected < self.first {
            self.first = selected;
        }
        if selected >= self.first + height {
            self.first = selected + 1 - height;
        }
        frame.render_widget(
            Paragraph::new(
                rows.iter()
                    .skip(self.first)
                    .take(height)
                    .map(|row| row.text.as_str())
                    .collect::<Vec<_>>()
                    .join("\n"),
            )
            .style(palette.base()),
            area,
        );
        if focused && area.width > 0 && area.height > 0 {
            let column = UnicodeWidthStr::width(
                displayed(&self.text[rows[selected].start..self.cursor]).as_str(),
            );
            frame.set_cursor_position((
                area.x + column.min(usize::from(area.width - 1)) as u16,
                area.y + (selected - self.first) as u16,
            ));
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn multiline_editing_retains_original_whitespace_and_removes_whole_graphemes() {
        let source = "First line\n\t界e\u{301}\n\nLast line\n";
        let mut input = TextArea::new(source.into());
        assert_eq!(input.text(), source);
        input.key(KeyEvent::new(KeyCode::Home, KeyModifiers::CONTROL));
        input.key(KeyEvent::new(KeyCode::Down, KeyModifiers::NONE));
        input.key(KeyEvent::new(KeyCode::End, KeyModifiers::NONE));
        input.key(KeyEvent::new(KeyCode::Backspace, KeyModifiers::NONE));
        assert_eq!(input.text(), "First line\n\t界\n\nLast line\n");
        input.insert("🙂\n  new line");
        assert!(input.text().contains("\t界🙂\n  new line\n\nLast line\n"));
    }

    #[test]
    fn windows_line_breaks_are_preserved_as_one_editable_grapheme() {
        let mut input = TextArea::new("first\r\nlast".into());
        input.key(KeyEvent::new(KeyCode::Home, KeyModifiers::CONTROL));
        input.key(KeyEvent::new(KeyCode::End, KeyModifiers::NONE));
        input.key(KeyEvent::new(KeyCode::Delete, KeyModifiers::NONE));
        assert_eq!(input.text(), "firstlast");
        let input = TextArea::new("a\r\nb".into());
        assert_eq!(
            input
                .rows(20)
                .iter()
                .map(|row| row.text.as_str())
                .collect::<Vec<_>>(),
            ["a", "b"]
        );
    }

    #[test]
    fn wrapped_pointer_positions_and_controls_cannot_split_utf8_or_execute_escapes() {
        let mut input = TextArea::new("界e\u{301}ab\n\x1b[31mtext".into());
        input.click(1, 0, 4);
        input.insert("X");
        assert!(input.text().starts_with("X界e\u{301}"));
        let rows = input.rows(10);
        assert!(rows.iter().all(|row| !row.text.contains('\x1b')));
        assert!(input.text().contains("\x1b[31m"));
    }
}
