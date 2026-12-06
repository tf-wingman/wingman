//! Shared service frame and stable pointer activation.

use crate::text::cell;
use crate::theme::Palette;
use ratatui::Frame;
use ratatui::layout::{Constraint, Layout, Position, Rect};
use ratatui::style::Modifier;
use ratatui::text::Line;
use ratatui::widgets::{Block, Borders, Clear, List, ListItem, ListState, Paragraph};

pub struct FrameAreas {
    pub body: Rect,
    pub navigation: Rect,
    pub menu: Rect,
    pub footer: Rect,
}

pub struct Shell<'a> {
    pub title: &'a str,
    pub deployment: &'a str,
    pub navigation: &'a [&'a str],
    pub selected: usize,
    pub navigation_open: bool,
    pub status: &'a str,
}

impl Shell<'_> {
    pub fn draw(&self, frame: &mut Frame, palette: Palette) -> FrameAreas {
        let area = frame.area();
        frame.render_widget(Block::new().style(palette.base()), area);
        let rows = Layout::vertical([
            Constraint::Length(1),
            Constraint::Min(0),
            Constraint::Length(1),
        ])
        .split(area);
        let header = Layout::horizontal([
            Constraint::Length(8),
            Constraint::Min(10),
            Constraint::Percentage(45),
        ])
        .split(rows[0]);
        frame.render_widget(
            Paragraph::new("[Menu]").style(palette.base().fg(palette.accent)),
            header[0],
        );
        frame.render_widget(
            Paragraph::new(cell(self.title, header[1].width.into()))
                .style(palette.base().add_modifier(Modifier::BOLD)),
            header[1],
        );
        frame.render_widget(
            Paragraph::new(cell(self.deployment, header[2].width.into()))
                .right_aligned()
                .style(palette.base().fg(palette.muted)),
            header[2],
        );
        frame.render_widget(
            Paragraph::new(cell(self.status, rows[2].width.into()))
                .style(palette.base().fg(palette.muted)),
            rows[2],
        );
        let docked = area.width >= 120 && self.navigation_open;
        let columns = Layout::horizontal([
            Constraint::Length(if docked { 21 } else { 0 }),
            Constraint::Min(0),
        ])
        .split(rows[1]);
        let navigation = if self.navigation_open && !docked {
            Rect::new(rows[1].x, rows[1].y, rows[1].width.min(24), rows[1].height)
        } else {
            columns[0]
        };
        FrameAreas {
            body: columns[1],
            navigation,
            menu: header[0],
            footer: rows[2],
        }
    }

    pub fn draw_navigation(&self, frame: &mut Frame, area: Rect, palette: Palette) {
        if area.width == 0 {
            return;
        }
        frame.render_widget(Clear, area);
        let items = self
            .navigation
            .iter()
            .map(|item| ListItem::new(Line::raw(*item)));
        let list = List::new(items)
            .block(
                Block::new()
                    .borders(Borders::RIGHT)
                    .border_style(palette.base().fg(palette.border)),
            )
            .style(palette.base())
            .highlight_style(palette.selected())
            .highlight_symbol("› ");
        let mut selected = ListState::default().with_selected(Some(self.selected));
        frame.render_stateful_widget(list, area, &mut selected);
    }
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct HitTarget<A> {
    pub area: Rect,
    pub action: A,
}

pub struct Pointer<A> {
    pressed: Option<HitTarget<A>>,
}

impl<A> Default for Pointer<A> {
    fn default() -> Self {
        Self { pressed: None }
    }
}

impl<A: Clone + Eq> Pointer<A> {
    pub fn press(&mut self, position: Position, targets: &[HitTarget<A>]) {
        self.pressed = targets
            .iter()
            .find(|target| target.area.contains(position))
            .cloned();
    }

    pub fn release(&mut self, position: Position, targets: &[HitTarget<A>]) -> Option<A> {
        let pressed = self.pressed.take()?;
        targets
            .iter()
            .find(|target| target.area.contains(position) && **target == pressed)
            .map(|target| target.action.clone())
    }

    pub fn clear(&mut self) {
        self.pressed = None;
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_refreshed_or_moved_row_cannot_receive_an_old_pointer_release() {
        let mut pointer = Pointer::default();
        let original = HitTarget {
            area: Rect::new(2, 2, 20, 1),
            action: "first-file",
        };
        pointer.press(Position::new(3, 2), std::slice::from_ref(&original));
        let replacement = HitTarget {
            action: "second-file",
            ..original.clone()
        };
        assert_eq!(pointer.release(Position::new(3, 2), &[replacement]), None);
        pointer.press(Position::new(3, 2), std::slice::from_ref(&original));
        assert_eq!(
            pointer.release(Position::new(3, 2), &[original]),
            Some("first-file")
        );
    }
}
