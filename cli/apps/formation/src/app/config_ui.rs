//! Explicit Config review and departure guard keep unsubmitted edits visible.

use super::*;

impl App {
    pub(super) fn guard_config_departure(&mut self, action: &Action) -> Result<bool> {
        let editing = self.form.is_some()
            && matches!(self.form_kind, FormKind::ConfigValue)
            && self.form.as_ref().unwrap().values()[0] != self.configuration.value();
        let leaving = matches!(action, Action::Navigate(section) if *section != Section::Config)
            || matches!(action, Action::Connection | Action::Quit)
            || editing && matches!(action, Action::Back);
        let confirming = self.form.is_some() && matches!(self.form_kind, FormKind::ConfigDeparture);
        if !leaving || !self.configuration.locked() && !editing && !confirming {
            return Ok(false);
        }
        if self.configuration.resolving() {
            bail!(
                "Resolve the original Config command or refresh its accepted readback before leaving"
            );
        }
        if self.form.is_some() && matches!(self.form_kind, FormKind::ConfigDeparture) {
            self.after_config = Some(action.clone());
            return Ok(true);
        }
        if let Some(form) = self.form.take() {
            self.suspended_form = Some((self.form_kind, form));
        }
        self.after_config = Some(action.clone());
        self.form_kind = FormKind::ConfigDeparture;
        self.form = Some(Form::new(
            "Return to Config or discard its unsubmitted edit?",
            [],
            "Discard draft",
        ));
        self.navigation = false;
        self.palette = None;
        Ok(true)
    }
    pub(super) fn open_config_edit(&mut self) -> Result<()> {
        if self.configuration.resolving() || self.configuration.loading {
            bail!("Finish the current Config operation before editing");
        }
        let setting = self
            .configuration
            .setting()
            .ok_or_else(|| anyhow::anyhow!("Load Config before editing"))?;
        if !setting.mutable || setting.kind == "secret" {
            bail!("This setting is read-only");
        }
        self.form_kind = FormKind::ConfigValue;
        self.form = Some(Form::new(
            "Dispatch concurrency",
            [("Concurrent turns".into(), self.configuration.value())],
            "Keep draft",
        ));
        Ok(())
    }
}
