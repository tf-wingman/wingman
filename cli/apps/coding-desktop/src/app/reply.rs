use super::{text, work::WorkRow};
use libadwaita::{gtk, prelude::*};
use std::rc::Rc;
use wingman_client::coding::transcript::{Entry, ReplyBlock, reply_blocks};

pub(super) fn append_entry_content(panel: &gtk::Box, entry: &Entry, work: Option<Rc<WorkRow>>) {
    if !entry.reply() {
        let label = text(entry.content());
        label.set_selectable(true);
        panel.append(&label);
        return;
    }
    let paths = entry.work.as_ref().map_or(&[][..], |w| w.paths.as_slice());
    append_reply(panel, entry.content(), paths, work);
}

pub(super) fn append_reply(
    panel: &gtk::Box,
    markdown: &str,
    paths: &[String],
    work: Option<Rc<WorkRow>>,
) {
    let paths: Rc<[String]> = paths.into();
    let work = work.as_ref().map(Rc::downgrade);
    let label = |markup: &str| {
        let label = text("");
        label.set_markup(markup);
        label.set_selectable(true);
        if let Some(work) = work.clone() {
            let paths = Rc::clone(&paths);
            label.connect_activate_link(move |_, uri| {
                if let Some(index) = uri
                    .strip_prefix("wingman-work:")
                    .and_then(|i| i.parse::<usize>().ok())
                    && let Some(path) = paths.get(index)
                    && let Some(work) = work.upgrade()
                {
                    work.reveal(path.clone());
                }
                gtk::glib::Propagation::Stop
            });
        }
        label
    };
    for block in reply_blocks(markdown, &paths) {
        match block {
            ReplyBlock::Text(markup) => panel.append(&label(&markup)),
            ReplyBlock::Table(rows) => {
                let grid = gtk::Grid::builder().hexpand(true).build();
                grid.add_css_class("coding-table");
                for (index, row) in rows.iter().enumerate() {
                    for (column, cell) in row.iter().enumerate() {
                        let cell = label(cell);
                        cell.add_css_class("table-cell");
                        cell.set_valign(gtk::Align::Fill);
                        cell.set_yalign(0.0);
                        cell.set_hexpand(column + 1 == row.len());
                        if index == 0 {
                            cell.add_css_class("table-heading");
                        }
                        grid.attach(&cell, column as i32, index as i32, 1, 1);
                    }
                }
                panel.append(&grid);
            }
        }
    }
}
