use airflow_wire::{Event, Permissions, Ready, WireError, decode_event};
use serde::Serialize;

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum Phase {
    Disconnected,
    Connecting,
    Ready,
    Failed,
}

#[derive(Clone, Debug, Serialize)]
pub struct Status {
    pub phase: Phase,
    pub ready: Option<Ready>,
    pub permissions: Option<Permissions>,
    pub error: Option<&'static str>,
}

impl Status {
    pub fn new(phase: Phase) -> Self {
        Self { phase, ready: None, permissions: None, error: None }
    }

    pub fn fail(&mut self, reason: &'static str) {
        *self = Self::new(Phase::Failed);
        self.error = Some(reason);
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
            }
            Event::Settings(settings) => {
                if let Some(ready) = &mut self.ready {
                    ready.settings = settings;
                }
            }
            Event::Accounts(accounts) => {
                if let Some(ready) = &mut self.ready {
                    ready.accounts = accounts;
                }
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
