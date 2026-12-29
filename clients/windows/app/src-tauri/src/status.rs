use std::time::{Duration, Instant};

use airflow_wire::{Event, Models, Permissions, Ready, WireError, decode_event};
use serde::Serialize;

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum Phase {
    Disconnected,
    Connecting,
    Ready,
    Failed,
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize)]
#[serde(tag = "kind", rename_all = "snake_case")]
pub enum Request {
    Settings,
    Key,
    Models { vendor: String },
    Permissions,
}

#[derive(Clone, Debug, Serialize)]
pub struct Status {
    pub phase: Phase,
    pub ready: Option<Ready>,
    pub permissions: Option<Permissions>,
    pub error: Option<&'static str>,
    pub models: Option<Models>,
    #[serde(skip)]
    pub marks: crate::overlay::Marks,
    pub pending: Option<Request>,
    #[serde(skip)]
    request_deadline: Option<Instant>,
}

impl Status {
    pub fn new(phase: Phase) -> Self {
        Self { phase, ready: None, permissions: None, error: None, models: None, pending: None, request_deadline: None, marks: crate::overlay::Marks::default() }
    }

    pub fn fail(&mut self, reason: &'static str) {
        *self = Self::new(Phase::Failed);
        self.error = Some(reason);
    }

    pub fn begin(&mut self, request: Request) -> Result<(), &'static str> {
        if self.phase != Phase::Ready || self.pending.is_some() {
            return Err("Wait for the current core request to finish.");
        }
        if matches!(&request, Request::Models { .. }) {
            self.models = None;
        }
        self.error = None;
        self.pending = Some(request);
        self.request_deadline = Some(Instant::now() + Duration::from_secs(20));
        Ok(())
    }

    pub fn expire(&mut self) {
        if self.request_deadline.is_some_and(|deadline| Instant::now() >= deadline) {
            self.fail("The core did not acknowledge the request in time.");
        }
    }

    fn complete(&mut self, request: Request) {
        if self.pending.as_ref() == Some(&request) {
            self.pending = None;
            self.request_deadline = None;
        }
    }

    pub fn receive(&mut self, record: &[u8]) {
        if !matches!(self.phase, Phase::Connecting | Phase::Ready) {
            return;
        }

        match decode_event(record) {
            Ok(event) => self.apply(event),
            Err(WireError::UnknownType) => {}
            Err(_) => self.fail("The core sent an invalid protocol v1 record."),
        }
    }

    fn apply(&mut self, event: Event) {
        match event {
            Event::Ready(ready) if self.phase == Phase::Connecting => {
                self.ready = Some(ready);
                self.phase = Phase::Ready;
            }
            Event::Ready(_) => self.fail("The core repeated the startup handshake."),
            Event::Permissions(permissions) if self.phase == Phase::Ready => {
                self.permissions = Some(permissions);
                self.complete(Request::Permissions);
            }
            Event::Settings(settings) => {
                if let Some(ready) = &mut self.ready {
                    ready.settings = settings;
                    self.complete(Request::Settings);
                }
            }
            Event::Accounts(accounts) => {
                if let Some(ready) = &mut self.ready {
                    ready.accounts = accounts;
                    self.models = None;
                    self.complete(Request::Key);
                }
            }
            Event::Models(models) if self.phase == Phase::Ready => {
                let request = Request::Models { vendor: models.vendor.clone() };
                if self.pending.as_ref() == Some(&request) {
                    self.models = Some(models);
                    self.complete(request);
                }
            }
            Event::Overlay(overlay) if self.phase == Phase::Ready => self.marks.apply(overlay, Instant::now()),
            Event::Error(failure) if !failure.fatal && self.phase == Phase::Ready => {
                self.pending = None;
                self.request_deadline = None;
                self.error = Some("The core refused or could not finish the request.");
            }
            Event::Error(_) => self.fail("The core reported an error."),
            Event::Bye => self.fail("The core closed the connection."),
            _ => {}
        }
    }

    pub fn exited(&mut self) {
        if matches!(self.phase, Phase::Connecting | Phase::Ready) {
            self.fail("The core process ended.");
        }
    }
}
