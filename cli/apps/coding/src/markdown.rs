//! Ratatui spans from the same CommonMark parser used by the GTK client.

use pulldown_cmark::{Alignment, Event, Options, Parser, Tag, TagEnd};
use unicode_width::UnicodeWidthStr;
use wingman_terminal::{reader::Reader, text::inert};

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Accent {
    Strong,
    Code,
    Link,
    Marker,
    TableHeader,
    Rule,
}

pub type Mark = Option<Accent>;
pub type Fragments = Vec<(Mark, String)>;

struct Table {
    alignments: Vec<Alignment>,
    rows: Vec<Vec<Fragments>>,
    current: Vec<Fragments>,
}

#[derive(Default)]
struct Document {
    lines: Vec<Fragments>,
    line: Fragments,
    lists: Vec<Option<u64>>,
    links: Vec<String>,
    strong: usize,
    code: bool,
    table: Option<Table>,
}

pub fn render(text: &str, width: usize) -> Vec<Fragments> {
    let options =
        Options::ENABLE_TABLES | Options::ENABLE_TASKLISTS | Options::ENABLE_STRIKETHROUGH;
    let mut document = Document::default();
    for event in Parser::new_ext(text, options) {
        document.event(event, width);
    }
    document.end_line();
    while document.lines.last().is_some_and(Vec::is_empty) {
        document.lines.pop();
    }
    document.lines
}

impl Document {
    fn push(&mut self, mark: Mark, text: &str) {
        let clean = inert(text);
        let mut parts = clean.split('\n').peekable();
        while let Some(part) = parts.next() {
            if !part.is_empty() {
                self.line.push((mark, part.to_owned()));
            }
            if parts.peek().is_some() {
                self.end_line();
            }
        }
    }

    fn mark(&self) -> Mark {
        if self.code {
            Some(Accent::Code)
        } else if !self.links.is_empty() {
            Some(Accent::Link)
        } else if self.strong > 0 {
            Some(Accent::Strong)
        } else {
            None
        }
    }

    fn end_line(&mut self) {
        self.lines.push(std::mem::take(&mut self.line));
    }

    fn flush(&mut self) {
        if !self.line.is_empty() {
            self.end_line();
        }
    }

    fn gap(&mut self) {
        self.flush();
        if self.lines.last().is_some_and(|line| !line.is_empty()) {
            self.lines.push(vec![]);
        }
    }

    fn event(&mut self, event: Event<'_>, width: usize) {
        match event {
            Event::Start(Tag::Table(alignments)) => {
                self.gap();
                self.table = Some(Table {
                    alignments,
                    rows: vec![],
                    current: vec![],
                });
            }
            Event::End(TagEnd::TableCell) => {
                if let Some(table) = &mut self.table {
                    table.current.push(std::mem::take(&mut self.line));
                }
            }
            Event::End(TagEnd::TableHead | TagEnd::TableRow) => {
                if let Some(table) = &mut self.table {
                    table.rows.push(std::mem::take(&mut table.current));
                }
            }
            Event::End(TagEnd::Table) => {
                if let Some(table) = self.table.take() {
                    self.lines.extend(table.render(width));
                    self.gap();
                }
            }
            Event::Start(Tag::Strong | Tag::Heading { .. }) => self.strong += 1,
            Event::End(TagEnd::Strong | TagEnd::Heading(_)) => {
                self.strong = self.strong.saturating_sub(1);
                if matches!(event, Event::End(TagEnd::Heading(_))) {
                    self.gap();
                }
            }
            Event::Start(Tag::CodeBlock(_)) => {
                self.gap();
                self.code = true;
            }
            Event::End(TagEnd::CodeBlock) => {
                self.code = false;
                self.gap();
            }
            Event::Text(text) | Event::Html(text) | Event::InlineHtml(text) => {
                self.push(self.mark(), &text);
            }
            Event::Code(text) => self.push(Some(Accent::Code), &text),
            Event::Start(Tag::Link { dest_url, .. }) => self.links.push(dest_url.into_string()),
            Event::End(TagEnd::Link) => {
                if let Some(url) = self.links.pop()
                    && self.table.is_none()
                {
                    self.push(Some(Accent::Link), &format!(" ({url})"));
                }
            }
            Event::Start(Tag::List(start)) => self.lists.push(start),
            Event::End(TagEnd::List(_)) => {
                self.lists.pop();
                if self.lists.is_empty() {
                    self.gap();
                } else {
                    self.flush();
                }
            }
            Event::Start(Tag::Item) => {
                self.flush();
                self.push(None, &"  ".repeat(self.lists.len().saturating_sub(1)));
                let marker = match self.lists.last_mut() {
                    Some(Some(number)) => {
                        let marker = format!("{number}. ");
                        *number = number.saturating_add(1);
                        marker
                    }
                    _ => "- ".into(),
                };
                self.push(Some(Accent::Marker), &marker);
            }
            Event::Start(Tag::BlockQuote(_)) => {
                self.flush();
                self.push(Some(Accent::Marker), "│ ");
            }
            Event::End(TagEnd::Paragraph) if !self.lists.is_empty() => self.flush(),
            Event::End(TagEnd::Paragraph | TagEnd::BlockQuote(_)) => self.gap(),
            Event::SoftBreak => self.push(self.mark(), " "),
            Event::HardBreak => self.end_line(),
            Event::TaskListMarker(done) => {
                self.push(Some(Accent::Marker), if done { "☑ " } else { "☐ " })
            }
            Event::Rule => {
                self.gap();
                self.push(Some(Accent::Rule), "────");
                self.gap();
            }
            _ => {}
        }
    }
}

impl Table {
    fn render(self, width: usize) -> Vec<Fragments> {
        let count = self.alignments.len();
        let space = width.saturating_sub(count * 3 + 1);
        if count == 0 || space < 4 * count {
            return self
                .rows
                .into_iter()
                .flat_map(|row| row.into_iter())
                .collect();
        }
        let mut columns = vec![4; count];
        for row in &self.rows {
            for (index, cell) in row.iter().take(count).enumerate() {
                columns[index] = columns[index].max(cells(cell)).min(space);
            }
        }
        let mut occupied = columns.iter().sum::<usize>();
        while occupied > space {
            let widest = columns.iter_mut().max().expect("at least one column");
            *widest -= 1;
            occupied -= 1;
        }
        let extra = space - occupied;
        for (index, width) in columns.iter_mut().enumerate() {
            *width += extra / count + usize::from(index < extra % count);
        }
        let rule = |left, middle, right| {
            let interior = columns
                .iter()
                .map(|size| "─".repeat(size + 2))
                .collect::<Vec<_>>()
                .join(middle);
            vec![(Some(Accent::Rule), format!("{left}{interior}{right}"))]
        };
        let mut output = vec![rule('┌', "┬", '┐')];
        let rows = self.rows.len();
        for (index, row) in self.rows.into_iter().enumerate() {
            let wrapped = columns
                .iter()
                .enumerate()
                .map(|(column, size)| {
                    row.get(column)
                        .map_or_else(Vec::new, |cell| wrap_cell(cell, *size))
                })
                .collect::<Vec<_>>();
            let height = wrapped.iter().map(Vec::len).max().unwrap_or(1).max(1);
            for line in 0..height {
                let mut out = vec![(Some(Accent::Rule), "│".into())];
                for (column, size) in columns.iter().enumerate() {
                    let cell = wrapped[column].get(line).map_or(&[][..], Vec::as_slice);
                    let extra = size.saturating_sub(cells(cell));
                    let left = match self.alignments[column] {
                        Alignment::Right => extra,
                        Alignment::Center => extra / 2,
                        _ => 0,
                    };
                    out.push((None, " ".repeat(left + 1)));
                    out.extend(cell.iter().cloned().map(|(mark, part)| {
                        (
                            if index == 0 {
                                mark.or(Some(Accent::TableHeader))
                            } else {
                                mark
                            },
                            part,
                        )
                    }));
                    out.push((None, " ".repeat(extra - left + 1)));
                    out.push((Some(Accent::Rule), "│".into()));
                }
                output.push(out);
            }
            if index + 1 < rows {
                output.push(rule('├', "┼", '┤'));
            }
        }
        output.push(rule('└', "┴", '┘'));
        output
    }
}

fn cells(parts: &[(Mark, String)]) -> usize {
    parts.iter().map(|(_, text)| text.width()).sum()
}

fn wrap_cell(parts: &Fragments, width: usize) -> Vec<Fragments> {
    let text = parts
        .iter()
        .map(|(_, text)| text.as_str())
        .collect::<String>();
    let mut reader = Reader::default();
    reader.wrap_words();
    reader.set(&text, width);
    reader
        .visible_with_offsets(reader.row_count())
        .map(|(offset, line)| {
            let end = offset + line.trim_end().len();
            let mut at = 0;
            parts
                .iter()
                .filter_map(|(mark, part)| {
                    let start = at;
                    at += part.len();
                    let low = offset.max(start);
                    let high = end.min(at);
                    (low < high).then(|| (*mark, part[low - start..high - start].to_owned()))
                })
                .collect()
        })
        .collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn marks_keep_inline_code_strong_text_links_and_list_bullets_distinct() {
        let result = render(
            "- **Edited** `hello.py` · [review](https://example.org/review)",
            80,
        );
        let parts = &result[0];
        for expected in [
            (Some(Accent::Marker), "- "),
            (Some(Accent::Strong), "Edited"),
            (Some(Accent::Code), "hello.py"),
            (Some(Accent::Link), "review"),
        ] {
            assert!(
                parts
                    .iter()
                    .any(|(mark, text)| (*mark, text.as_str()) == expected)
            );
        }
    }

    #[test]
    fn two_column_table_wraps_styled_unicode_inside_aligned_rules() {
        let result = render(
            "| Tool | What it offers |\n| --- | --- |\n| **Zellij** | A modern multiplexer with panes, tabs, and several workspaces 界 |",
            52,
        );
        let widths = result.iter().map(|line| cells(line)).collect::<Vec<_>>();
        assert!(widths.len() > 5);
        assert!(
            widths
                .iter()
                .all(|width| *width == widths[0] && *width <= 52)
        );
        assert!(
            result
                .iter()
                .flatten()
                .any(|(mark, text)| *mark == Some(Accent::Strong) && text == "Zellij")
        );
    }
}
