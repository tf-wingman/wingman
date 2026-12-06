//! Report filters and chart actions share the keyboard and pointer paths.

use super::*;

impl App {
    pub(super) fn open_report_filters(&mut self) {
        self.form_kind = FormKind::ReportFilter;
        self.form = Some(Form::new(
            "Report filters",
            analytics::FILTERS.map(|(key, label)| {
                let value = self
                    .analytics
                    .filters
                    .get(key)
                    .cloned()
                    .or_else(|| {
                        self.analytics.report.as_ref().and_then(|report| match key {
                            "from_date" => Some(report.from_date.clone()),
                            "until_date" => Some(report.until_date.clone()),
                            _ => None,
                        })
                    })
                    .unwrap_or_default();
                (label.into(), value)
            }),
            "Apply report filters",
        ));
    }
    pub(super) fn submit_report_filters(&mut self, values: Vec<String>) -> Result<()> {
        let filters = analytics::FILTERS
            .iter()
            .zip(values)
            .filter(|(_, value)| !value.trim().is_empty())
            .map(|((key, _), value)| ((*key).into(), value.trim().into()))
            .collect();
        self.analytics.set_filters(filters)?;
        self.action(Action::Navigate(Section::Reports));
        Ok(())
    }
    pub(super) fn open_chart(&mut self, key: &str, version: u64) -> Result<()> {
        if version != self.analytics.version
            || !matches!(self.section, Section::Reports | Section::Commander)
        {
            bail!("This chart changed; select its current row");
        }
        let destination = self
            .analytics
            .rows()
            .into_iter()
            .find(|row| row.key == key)
            .and_then(|row| row.destination)
            .ok_or_else(|| anyhow::anyhow!("This measurement has no supported drill-down"))?;
        let source = self.analytics.kind;
        self.analytics.selected = Some(key.into());
        match destination {
            analytics::Destination::Board(filters) => {
                let lane = filters
                    .get("status")
                    .and_then(|value| {
                        serde_json::from_value::<crate::model::Status>(serde_json::Value::String(
                            value.clone(),
                        ))
                        .ok()
                    })
                    .map(|status| status.lane())
                    .unwrap_or(if filters.contains_key("done_from") {
                        LaneCode::Closed
                    } else {
                        LaneCode::Queue
                    });
                self.board.set_filters(filters);
                self.board.select_lane(lane);
                self.action(Action::Navigate(Section::Board));
                self.analytics_return = Some(source);
            }
            analytics::Destination::Reports(filters) => {
                self.analytics.set_filters(filters)?;
                self.action(Action::Navigate(Section::Reports));
            }
            analytics::Destination::Projects => {
                self.projects.filter(String::new());
                self.action(Action::Navigate(Section::Projects));
            }
        }
        Ok(())
    }
}
