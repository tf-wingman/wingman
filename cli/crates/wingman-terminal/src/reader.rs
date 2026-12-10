//! A literal text viewport keeps a byte anchor while wrapping changes on resize.

use crate::text::inert;
use std::ops::Range;
use unicode_segmentation::UnicodeSegmentation;
use unicode_width::UnicodeWidthStr;

#[derive(Default)]
pub struct Reader {
    text: String,
    rows: Vec<Range<usize>>,
    width: usize,
    first: usize,
    word_wrap: bool,
}

impl Reader {
    pub fn set(&mut self, text: &str, width: usize) {
        let clean = inert(text);
        if clean != self.text {
            self.text = clean;
            self.first = 0;
            self.width = 0;
        }
        self.resize(width);
    }

    pub fn wrap_words(&mut self) {
        self.word_wrap = true;
    }

    pub fn resize(&mut self, width: usize) {
        let width = width.max(1);
        if self.width == width {
            return;
        }
        let anchor = self.anchor();
        self.width = width;
        self.rows.clear();
        let (mut start, mut cells) = (0, 0);
        let mut boundary = None;
        for (offset, grapheme) in self.text.grapheme_indices(true) {
            if grapheme == "\n" {
                self.rows.push(start..offset);
                start = offset + 1;
                cells = 0;
                boundary = None;
                continue;
            }
            let size = UnicodeWidthStr::width(grapheme);
            if self.word_wrap && grapheme == " " && cells == width {
                self.rows.push(start..offset);
                start = offset + 1;
                cells = 0;
                boundary = None;
                continue;
            }
            if cells + size > width && offset > start {
                if let Some((edge, width_at_edge)) = boundary
                    && cells - width_at_edge + size <= width
                {
                    self.rows.push(start..edge);
                    start = edge;
                    cells -= width_at_edge;
                } else {
                    self.rows.push(start..offset);
                    start = offset;
                    cells = 0;
                }
                boundary = None;
            }
            cells += size;
            if self.word_wrap && grapheme == " " && offset > start {
                boundary = Some((offset + 1, cells));
            }
        }
        self.rows.push(start..self.text.len());
        self.first = self
            .rows
            .partition_point(|row| row.start <= anchor)
            .saturating_sub(1);
    }

    pub fn anchor(&self) -> usize {
        self.rows.get(self.first).map_or(0, |row| row.start)
    }

    pub fn seek(&mut self, anchor: usize) {
        self.first = self
            .rows
            .partition_point(|row| row.start <= anchor)
            .saturating_sub(1);
    }

    pub fn visible_with_offsets(&self, height: usize) -> impl Iterator<Item = (usize, &str)> {
        self.rows
            .iter()
            .skip(self.first)
            .take(height)
            .map(|range| (range.start, &self.text[range.clone()]))
    }

    pub fn scroll(&mut self, delta: isize, height: usize) {
        self.first = self
            .first
            .saturating_add_signed(delta)
            .min(self.rows.len().saturating_sub(height.max(1)));
    }

    pub fn start(&mut self) {
        self.first = 0;
    }
    pub fn end(&mut self, height: usize) {
        self.first = self.rows.len().saturating_sub(height.max(1));
    }
    pub fn row_count(&self) -> usize {
        self.rows.len()
    }

    pub fn visible(&self, height: usize) -> impl Iterator<Item = &str> {
        self.rows
            .iter()
            .skip(self.first)
            .take(height)
            .map(|range| &self.text[range.clone()])
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn resize_keeps_the_same_text_position_without_splitting_graphemes() {
        let mut reader = Reader::default();
        reader.set("ab界e\u{301}🛰️cd efgh ijkl mnop qrst", 8);
        reader.scroll(2, 1);
        let anchor = reader.anchor();
        reader.resize(5);
        let row = &reader.rows[reader.first];
        assert!(row.start <= anchor && row.end >= anchor);
        for range in &reader.rows {
            assert!(reader.text.is_char_boundary(range.start));
            assert!(UnicodeWidthStr::width(&reader.text[range.clone()]) <= 5);
        }
    }

    #[test]
    fn terminal_controls_are_inert_and_blank_lines_remain_distinct() {
        let mut reader = Reader::default();
        reader.set("same\n\nsame\u{1b}[31m\u{7}\n", 40);
        assert_eq!(
            reader.visible(10).collect::<Vec<_>>(),
            vec!["same", "", "same", ""]
        );
    }

    #[test]
    fn word_wrap_keeps_a_word_that_fits_exactly_before_a_separator() {
        let mut reader = Reader::default();
        reader.wrap_words();
        reader.set("they fit here", 8);
        assert_eq!(reader.visible(10).collect::<Vec<_>>(), ["they fit", "here"]);
    }

    #[test]
    fn a_long_entry_can_scroll_beyond_terminal_coordinate_limits() {
        let text = (0..100_000)
            .map(|index| format!("line {index}\n"))
            .collect::<String>();
        let mut reader = Reader::default();
        reader.set(&text, 40);
        reader.end(10);
        assert!(reader.visible(10).any(|line| line == "line 99999"));
        reader.start();
        assert_eq!(reader.visible(1).next(), Some("line 0"));
    }
}
