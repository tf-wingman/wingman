//! Current-state stream and turn-targeted controls for the selected Conversation.

use crate::{App, Scope, WriteReply, direct::rejection};
use anyhow::{Result, ensure};
use crossterm::event::{KeyCode, KeyEvent};
use std::time::Duration;
use tokio::{sync::watch, task::JoinHandle, time::Instant};
use uuid::Uuid;
use wingman_client::{
    api::ServiceClient,
    coding::{CodingSnapshot, Decision, answer, control, events, work::WorkSummary},
};
use wingman_terminal::{
    form::{Form, FormAction},
    reader::Reader,
};

#[derive(Clone)]
pub enum Update {
    Snapshot(Box<CodingSnapshot>),
    Disconnected(String),
}

#[derive(Default)]
pub struct Live {
    task: Option<JoinHandle<()>>,
    pub updates: Option<watch::Receiver<Option<Update>>>,
    pub connected: bool,
    pub unavailable: Option<String>,
    pub text: String,
    pub work: Option<WorkSummary>,
    pub refresh_history: bool,
}

impl Live {
    pub fn open(&mut self, client: ServiceClient, instance: String) {
        self.close();
        let (sender, receiver) = watch::channel(None);
        self.updates = Some(receiver);
        self.task = Some(tokio::spawn(async move {
            let mut delay = 1;
            loop {
                let quit = sender.closed();
                let mut connected = false;
                let result = tokio::select! {
                    result = events(&client, &instance, |snapshot| {
                        connected = true;
                        let _ = sender.send(Some(Update::Snapshot(Box::new(snapshot))));
                    }) => result,
                    _ = quit => break,
                };
                if connected {
                    delay = 1;
                }
                if let Err(error) = result
                    && sender
                        .send(Some(Update::Disconnected(error.to_string())))
                        .is_err()
                {
                    break;
                }
                tokio::select! {
                    _ = tokio::time::sleep(Duration::from_secs(delay)) => {}
                    _ = sender.closed() => break,
                }
                delay = (delay * 2).min(20);
            }
        }));
    }

    pub fn close(&mut self) {
        if let Some(task) = self.task.take() {
            task.abort();
        }
        *self = Self::default();
    }
}

#[derive(Clone, Copy, Eq, PartialEq)]
pub enum Control {
    Interrupt,
    Steer,
}

impl Control {
    pub fn code(self) -> &'static str {
        match self {
            Self::Interrupt => "interrupt",
            Self::Steer => "steer",
        }
    }
}

#[derive(Clone)]
enum Operation {
    Control(Control, String, Option<String>),
    Answer(Decision, String),
}

#[derive(Clone)]
pub struct Pending {
    scope: Scope,
    key: Uuid,
    operation: Operation,
}

pub enum Receipt {
    Control(String, Option<String>),
    Answer(Box<Decision>),
}

impl Pending {
    async fn execute(&self, client: &ServiceClient) -> Result<Receipt> {
        let instance = self.scope.1.as_str();
        match &self.operation {
            Operation::Control(kind, request_id, text) => {
                let receipt =
                    control(client, instance, request_id, self.key, text.as_deref()).await?;
                ensure!(
                    receipt.instance_id == instance
                        && receipt.request_id == *request_id
                        && receipt.action == kind.code(),
                    "Hangar returned a different turn control"
                );
                Ok(Receipt::Control(
                    format!("{} · {}", kind.code(), receipt.state),
                    receipt.input_entry_id,
                ))
            }
            Operation::Answer(request, choice) => {
                let receipt = answer(client, instance, request, self.key, choice).await?;
                ensure!(
                    receipt.id == request.id
                        && receipt.request_id == request.request_id
                        && receipt.closed,
                    "Hangar returned a different decision"
                );
                Ok(Receipt::Answer(Box::new(receipt)))
            }
        }
    }
}

pub struct Dialog {
    scope: Scope,
    operation: DialogOperation,
    pub form: Form,
    pub details: Reader,
}

enum DialogOperation {
    Control(Control, String),
    Decisions {
        requests: Vec<Decision>,
        selected: usize,
        choice: usize,
        allow_answer: bool,
    },
}

impl Dialog {
    fn control(scope: Scope, kind: Control, request_id: String) -> Self {
        let (title, fields, submit) = match kind {
            Control::Interrupt => ("Interrupt this turn?", vec![], "Interrupt"),
            Control::Steer => (
                "Steer this turn",
                vec![("Message".into(), String::new())],
                "Send",
            ),
        };
        let mut details = Reader::default();
        details.set(&format!("Turn {request_id}"), 80);
        Self {
            scope,
            operation: DialogOperation::Control(kind, request_id),
            form: Form::new(title, fields, submit),
            details,
        }
    }

    fn decisions(scope: Scope, requests: Vec<Decision>, allow_answer: bool) -> Self {
        let initial = requests
            .iter()
            .position(|request| !request.closed)
            .unwrap_or(0);
        let mut dialog = Self {
            scope,
            operation: DialogOperation::Decisions {
                requests,
                selected: initial,
                choice: 0,
                allow_answer,
            },
            form: Form::new("Turn requests", [], "Answer"),
            details: Reader::default(),
        };
        dialog.refresh();
        dialog
    }

    fn refresh(&mut self) {
        let DialogOperation::Decisions {
            requests,
            selected,
            choice,
            allow_answer,
        } = &self.operation
        else {
            return;
        };
        let decision = &requests[*selected];
        let mut fields = vec![(
            format!("Request {} of {} · ← / →", *selected + 1, requests.len()),
            decision.prompt.title.clone(),
        )];
        let mut details = decision.prompt.detail.clone();
        let available = !decision.closed && *allow_answer;
        if decision.closed {
            details.push_str(&format!(
                "\nClosed · {}",
                decision.choice.as_deref().unwrap_or("No answer")
            ));
        } else if available {
            let selected_choice = decision.prompt.choices.get(*choice);
            if !decision.prompt.choices.is_empty() {
                fields.push((
                    "Answer choice · ← / →".into(),
                    selected_choice
                        .map_or("Type an answer", |item| item.label.as_str())
                        .into(),
                ));
            }
            if selected_choice.is_none() && decision.prompt.allow_text {
                fields.push(("Answer".into(), String::new()));
            }
        } else {
            details.push_str("\nAnswer unavailable");
        }
        let focus = self.form.focus;
        self.form = Form::new(
            "Turn requests",
            fields,
            if available { "Answer" } else { "Close" },
        );
        self.form.focus = focus.min(self.form.fields.len());
        self.details.set(&details, 80);
    }

    fn selector(&self, index: usize) -> bool {
        let DialogOperation::Decisions {
            requests,
            selected,
            allow_answer,
            ..
        } = &self.operation
        else {
            return false;
        };
        index == 0
            || (index == 1
                && *allow_answer
                && !requests[*selected].closed
                && !requests[*selected].prompt.choices.is_empty())
    }

    fn cycle(&mut self, delta: isize) {
        let index = self.form.focus;
        let DialogOperation::Decisions {
            requests,
            selected,
            choice,
            ..
        } = &mut self.operation
        else {
            return;
        };
        if index == 0 {
            *selected = (*selected as isize + delta).rem_euclid(requests.len() as isize) as usize;
            *choice = 0;
        } else {
            let prompt = &requests[*selected].prompt;
            let count = prompt.choices.len() + usize::from(prompt.allow_text);
            if count != 0 {
                *choice = (*choice as isize + delta).rem_euclid(count as isize) as usize;
            }
        }
        self.refresh();
    }

    pub fn key(&mut self, key: KeyEvent) -> Option<FormAction> {
        match key.code {
            KeyCode::PageUp => self.details.scroll(-3, 3),
            KeyCode::PageDown => self.details.scroll(3, 3),
            KeyCode::Left | KeyCode::Up if self.selector(self.form.focus) => self.cycle(-1),
            KeyCode::Right | KeyCode::Down if self.selector(self.form.focus) => self.cycle(1),
            KeyCode::Tab | KeyCode::BackTab | KeyCode::Enter | KeyCode::Esc => {
                return self.form.key(key);
            }
            _ if !self.selector(self.form.focus) => return self.form.key(key),
            _ => {}
        }
        None
    }

    pub fn paste(&mut self, text: &str) {
        if !self.selector(self.form.focus) {
            self.form.paste(text);
        }
    }

    fn command(&self) -> Result<Option<Pending>> {
        let operation = match &self.operation {
            DialogOperation::Control(kind, id) => {
                let text = if *kind == Control::Steer {
                    let text = self.form.fields[0].1.text();
                    ensure!(!text.trim().is_empty(), "Enter a steering message");
                    Some(text.to_owned())
                } else {
                    None
                };
                Operation::Control(*kind, id.clone(), text)
            }
            DialogOperation::Decisions {
                requests,
                selected,
                choice,
                allow_answer,
            } => {
                let decision = &requests[*selected];
                if !*allow_answer || decision.closed {
                    return Ok(None);
                }
                let answer = if let Some(item) = decision.prompt.choices.get(*choice) {
                    item.id.clone()
                } else {
                    let text = self.form.fields.last().map_or("", |field| field.1.text());
                    ensure!(
                        decision.prompt.allow_text && !text.trim().is_empty(),
                        "Enter an answer"
                    );
                    text.to_owned()
                };
                Operation::Answer(decision.clone(), answer)
            }
        };
        Ok(Some(Pending {
            scope: self.scope.clone(),
            key: Uuid::new_v4(),
            operation,
        }))
    }
}

impl App {
    pub(super) fn control_dialog(&mut self, kind: Control, expected: Option<&str>) {
        let Some(scope) = self.scope() else { return };
        if self.write.is_some()
            || self.pending_control.contains_key(&scope)
            || !self.has_action(kind.code())
        {
            return;
        }
        let Some(id) = self
            .coding
            .as_ref()
            .and_then(|state| state.turn.as_ref())
            .map(|turn| turn.request_id.clone())
        else {
            return;
        };
        if expected.is_some_and(|expected| expected != id) {
            return;
        }
        self.composing = false;
        self.live_dialog = Some(Dialog::control(scope, kind, id));
    }

    pub(super) fn decisions_dialog(&mut self, expected: Option<&str>) {
        let Some(scope) = self.scope() else { return };
        if self.write.is_some() || self.pending_control.contains_key(&scope) {
            return;
        }
        if let Some(state) = &self.coding
            && !state.requests.is_empty()
            && expected.is_none_or(|expected| {
                state
                    .turn
                    .as_ref()
                    .is_some_and(|turn| turn.request_id == expected)
            })
        {
            self.composing = false;
            self.live_dialog = Some(Dialog::decisions(
                scope,
                state.requests.clone(),
                self.has_action("answer"),
            ));
        }
    }

    pub(super) fn live_form_action(&mut self, action: FormAction, column: usize, width: usize) {
        let Some(dialog) = &mut self.live_dialog else {
            return;
        };
        match action {
            FormAction::Focus(index) => {
                if dialog.selector(index) {
                    dialog.form.focus = index;
                    dialog.cycle(1);
                } else {
                    dialog.form.click(index, column, width);
                }
            }
            FormAction::Cancel => self.live_dialog = None,
            FormAction::Submit => match dialog.command() {
                Ok(command) => {
                    self.live_dialog = None;
                    if let Some(command) = command
                        && self.scope().as_ref() == Some(&command.scope)
                    {
                        self.pending_control.insert(command.scope.clone(), command);
                        self.retry_control();
                    }
                }
                Err(error) => self.error = Some(error.to_string()),
            },
        }
    }

    pub(super) fn retry_control(&mut self) {
        if !self.reading || self.write.is_some() {
            return;
        }
        let Some((client, scope)) = self.client.clone().zip(self.scope()) else {
            return;
        };
        let Some(command) = self.pending_control.get(&scope).cloned() else {
            return;
        };
        self.control_status = None;
        self.error = None;
        self.write = Some(tokio::spawn(async move {
            WriteReply::Live(scope, command.execute(&client).await)
        }));
    }

    pub(super) fn live_reply(&mut self, scope: Scope, result: Result<Receipt>) {
        if result.as_ref().err().is_none_or(rejection) {
            self.pending_control.remove(&scope);
        }
        if !self.reading || self.scope().as_ref() != Some(&scope) {
            return;
        }
        match result {
            Ok(Receipt::Control(status, input_entry)) => {
                self.control_status = Some(status);
                self.live.refresh_history |= input_entry.is_some();
            }
            Ok(Receipt::Answer(answer)) => {
                self.control_status = Some(format!(
                    "Request closed · {}",
                    answer.choice.as_deref().unwrap_or("No answer")
                ));
                if let Some(state) = &mut self.coding
                    && let Some(decision) = state
                        .requests
                        .iter_mut()
                        .find(|decision| decision.id == answer.id)
                {
                    *decision = *answer;
                }
                self.live.refresh_history = true;
            }
            Err(error) => {
                self.error = Some(if rejection(&error) {
                    error.to_string()
                } else {
                    format!("Control response unavailable · u Retry · {error}")
                });
            }
        }
        if !self.live.connected {
            self.poll_at = Some(Instant::now());
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use wingman_client::coding::{Choice, DecisionPrompt};

    #[test]
    fn a_decision_selection_binds_the_offered_choice_to_its_original_turn() {
        let decision = Decision {
            id: "approval-1".into(),
            request_id: "turn-1".into(),
            question_entry_id: "question-1".into(),
            prompt: DecisionPrompt {
                title: "Write access".into(),
                detail: "Edit the workspace".into(),
                choices: vec![
                    Choice {
                        id: "grant".into(),
                        label: "Grant write".into(),
                    },
                    Choice {
                        id: "deny".into(),
                        label: "Deny write".into(),
                    },
                ],
                allow_text: false,
            },
            choice: None,
            answer_entry_id: None,
            closed: false,
        };
        let scope = ("validated-cluster".into(), "instance-1".into());
        let mut dialog = Dialog::decisions(scope.clone(), vec![decision], true);
        dialog.form.focus = 1;
        dialog.cycle(1);
        let pending = dialog.command().unwrap().unwrap();
        assert_eq!(pending.scope, scope);
        match pending.operation {
            Operation::Answer(request, choice) => {
                assert_eq!(request.request_id, "turn-1");
                assert_eq!(request.id, "approval-1");
                assert_eq!(choice, "deny");
            }
            _ => panic!("Expected a decision answer"),
        }
    }
}
