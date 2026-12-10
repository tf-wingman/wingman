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
    for block in reply_blocks(entry.content(), &paths) {
        match block {
            ReplyBlock::Text(markup) => panel.append(&label(&markup)),
            ReplyBlock::Table(rows) => {
                let grid = gtk::Grid::builder()
                    .column_spacing(16)
                    .row_spacing(5)
                    .hexpand(true)
                    .build();
                grid.set_margin_top(4);
                grid.set_margin_bottom(6);
                for (index, row) in rows.iter().enumerate() {
                    for (column, cell) in row.iter().enumerate() {
                        let cell = label(cell);
                        cell.set_valign(gtk::Align::Start);
                        cell.set_hexpand(column + 1 == row.len());
                        if index == 0 {
                            cell.add_css_class("row-title");
                        }
                        grid.attach(&cell, column as i32, 2 * index as i32, 1, 1);
                    }
                    grid.attach(
                        &gtk::Separator::new(gtk::Orientation::Horizontal),
                        0,
                        2 * index as i32 + 1,
                        row.len().max(1) as i32,
                        1,
                    );
                }
                let scroll = gtk::ScrolledWindow::builder()
                    .hscrollbar_policy(gtk::PolicyType::Automatic)
                    .vscrollbar_policy(gtk::PolicyType::Never)
                    .propagate_natural_height(true)
                    .child(&grid)
                    .build();
                panel.append(&scroll);
            }
        }
    }
}
