//! Keyboard and pointer editing shared by connection, filters and commands.

use crate::shell::HitTarget;
use crate::text::{TextInput, cell};
use crate::theme::Palette;
use crossterm::event::{KeyCode, KeyEvent};
use ratatui::{
    Frame,
    layout::Rect,
    widgets::{Block, Clear, Paragraph},
};

#[derive(Clone, Debug, Eq, PartialEq)]
pub enum FormAction {
    Focus(usize),
    Submit,
    Cancel,
}

pub struct Form {
    pub title: String,
    pub fields: Vec<(String, TextInput)>,
    pub focus: usize,
    pub submit: String,
}

impl Form {
    pub fn new(
        title: &str,
        fields: impl IntoIterator<Item = (String, String)>,
        submit: &str,
    ) -> Self {
        Self {
            title: title.into(),
            fields: fields
                .into_iter()
                .map(|(label, value)| (label, TextInput::new(value)))
                .collect(),
            focus: 0,
            submit: submit.into(),
        }
    }

    pub fn values(&self) -> Vec<String> {
        self.fields
            .iter()
            .map(|(_, input)| input.text().to_owned())
            .collect()
    }

    pub fn key(&mut self, event: KeyEvent) -> Option<FormAction> {
        match event.code {
            KeyCode::Esc => return Some(FormAction::Cancel),
            KeyCode::Tab => self.focus = (self.focus + 1) % (self.fields.len() + 2),
            KeyCode::BackTab => {
                self.focus = (self.focus + self.fields.len() + 1) % (self.fields.len() + 2)
            }
            KeyCode::Enter if self.focus == self.fields.len() => return Some(FormAction::Submit),
            KeyCode::Enter if self.focus > self.fields.len() => return Some(FormAction::Cancel),
            KeyCode::Enter => self.focus += 1,
            _ => {
                if let Some((_, input)) = self.fields.get_mut(self.focus) {
                    input.handle(event);
                }
            }
        }
        None
    }

    pub fn paste(&mut self, text: &str) {
        if let Some((_, input)) = self.fields.get_mut(self.focus) {
            input.insert(text);
        }
    }

    pub fn click(&mut self, index: usize, column: usize, width: usize) {
        if let Some((_, input)) = self.fields.get_mut(index) {
            let start = visible_start(input, width.saturating_sub(1));
            let offset = unicode_width::UnicodeWidthStr::width(&input.text()[..start]);
            input.cursor_at_column(offset + column);
            self.focus = index;
        }
    }

    pub fn draw(
        &self,
        frame: &mut Frame,
        area: Rect,
        palette: Palette,
    ) -> Vec<HitTarget<FormAction>> {
        frame.render_widget(Clear, area);
        frame.render_widget(
            Block::bordered()
                .title(cell(&self.title, area.width.saturating_sub(2).into()))
                .style(palette.base()),
            area,
        );
        let inner = Rect::new(
            area.x + 1,
            area.y + 1,
            area.width.saturating_sub(2),
            area.height.saturating_sub(2),
        );
        let visible = (inner.height.saturating_sub(2) / 2).max(1) as usize;
        let first = self
            .focus
            .min(self.fields.len().saturating_sub(1))
            .saturating_sub(visible - 1);
        let mut hits = vec![];
        for (index, (label, input)) in self.fields.iter().enumerate().skip(first).take(visible) {
            let y = inner.y + (index - first) as u16 * 2;
            frame.render_widget(
                Paragraph::new(cell(label, inner.width.into()))
                    .style(palette.base().fg(palette.muted)),
                Rect::new(inner.x, y, inner.width, 1),
            );
            let area = Rect::new(inner.x, y + 1, inner.width, 1);
            let width = inner.width.saturating_sub(1) as usize;
            let start = visible_start(input, width);
            frame.render_widget(
                Paragraph::new(cell(&input.text()[start..], inner.width.into())).style(
                    if self.focus == index {
                        palette.selected()
                    } else {
                        palette.base()
                    },
                ),
                area,
            );
            hits.push(HitTarget {
                area,
                action: FormAction::Focus(index),
            });
            if self.focus == index && inner.width > 1 {
                frame.set_cursor_position((
                    area.x
                        + input
                            .cursor_columns()
                            .saturating_sub(unicode_width::UnicodeWidthStr::width(
                                &input.text()[..start],
                            ))
                            .min(width) as u16,
                    area.y,
                ));
            }
        }
        let buttons_y = inner.y + inner.height.saturating_sub(1);
        for (index, label, action, x) in [
            (
                self.fields.len(),
                format!("[{}]", self.submit),
                FormAction::Submit,
                inner.x,
            ),
            (
                self.fields.len() + 1,
                "[Cancel]".into(),
                FormAction::Cancel,
                inner.x + inner.width / 2,
            ),
        ] {
            let area = Rect::new(x, buttons_y, inner.width / 2, 1);
            frame.render_widget(
                Paragraph::new(cell(&label, area.width.into())).style(if self.focus == index {
                    palette.selected()
                } else {
                    palette.base().fg(palette.accent)
                }),
                area,
            );
            hits.push(HitTarget { area, action });
        }
        hits
    }
}

fn visible_start(input: &TextInput, width: usize) -> usize {
    use unicode_segmentation::UnicodeSegmentation;
    use unicode_width::UnicodeWidthStr;
    let mut start = 0;
    while input
        .cursor_columns()
        .saturating_sub(UnicodeWidthStr::width(&input.text()[..start]))
        >= width
        && start < input.text().len()
    {
        start += input.text()[start..]
            .graphemes(true)
            .next()
            .map_or(0, str::len);
    }
    start
}

#[cfg(test)]
mod tests {
    use super::*;
    use crossterm::event::KeyModifiers;
    #[test]
    fn pointer_editing_accounts_for_horizontal_scroll_and_wide_characters() {
        let mut form = Form::new("File", [("Path".into(), "界e\u{301}Z".into())], "Save");
        form.click(0, 0, 4);
        form.paste("X");
        assert_eq!(form.values(), ["界Xe\u{301}Z"]);
    }

    #[test]
    fn printable_shortcuts_and_paste_stay_inside_the_focused_field() {
        let mut form = Form::new("Connection", [("URL".into(), "".into())], "Connect");
        form.key(KeyEvent::new(KeyCode::Char('q'), KeyModifiers::NONE));
        form.paste("?r\x1b[31m界");
        assert_eq!(form.values(), ["q?r界"]);
        assert_eq!(
            form.key(KeyEvent::new(KeyCode::Enter, KeyModifiers::NONE)),
            None
        );
        assert_eq!(
            form.key(KeyEvent::new(KeyCode::Enter, KeyModifiers::NONE)),
            Some(FormAction::Submit)
        );
    }
}
