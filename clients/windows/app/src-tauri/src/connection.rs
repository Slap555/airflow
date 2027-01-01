use std::io;
use std::path::Path;
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

use airflow_transport::Transport;
use airflow_wire::{Command, Hello, KeySet, ModelsList, Ready, Say};
use serde_json::Value;

use crate::{preferences, status::{Phase, Request, Status}};

const HANDSHAKE_TIMEOUT: Duration = Duration::from_secs(20);
type SharedStatus = Arc<Mutex<Status>>;
const UNAVAILABLE: &str = "Core connection unavailable.";

pub struct Connection {
    transport: Option<Transport>,
    status: SharedStatus,
    deadline: Instant,
}

impl Connection {
    pub fn launch(payload: &Path) -> Result<Self, &'static str> {
        Self::open(|status| {
            let events = Arc::clone(&status);
            Transport::launch(payload, move |record| receive(&events, &record),
                              move |_| exited(&status))
        })
    }

    pub(crate) fn open(
        launch: impl FnOnce(SharedStatus) -> io::Result<Transport>,
    ) -> Result<Self, &'static str> {
        let status = Arc::new(Mutex::new(Status::new(Phase::Connecting)));
        let transport = launch(Arc::clone(&status))
            .map_err(|_| "Could not launch the staged Windows core.")?;
        let connection = Self {
            transport: Some(transport),
            status,
            deadline: Instant::now() + HANDSHAKE_TIMEOUT,
        };

        connection.send(Command::Hello(Hello {
            client: "windows".into(),
            client_version: env!("CARGO_PKG_VERSION").into(),
        }))?;

        Ok(connection)
    }

    pub fn snapshot(&mut self) -> Result<Status, &'static str> {
        let snapshot = {
            let mut status = self.status.lock().map_err(|_| UNAVAILABLE)?;
            if status.phase == Phase::Connecting && Instant::now() >= self.deadline {
                status.fail("The core did not answer hello in time.");
            }
            status.expire();
            status.clone()
        };

        if snapshot.phase == Phase::Failed {
            self.transport.take();
        }

        Ok(snapshot)
    }

    pub fn check_permissions(&mut self) -> Result<(), &'static str> {
        self.request(Request::Permissions, Command::PermissionsCheck.to_line().map_err(|_| UNAVAILABLE)?)
    }

    fn ready(&mut self) -> Result<Ready, &'static str> {
        let snapshot = self.snapshot()?;
        if snapshot.pending.is_some() || snapshot.voice_active {
            return Err("Wait for the current core request to finish.");
        }
        snapshot.ready.ok_or("Wait for the protocol handshake.")
    }

    pub fn settings_set(&mut self, changes: Value, consent: bool) -> Result<(), &'static str> {
        let ready = self.ready()?;
        let line = preferences::settings_line(&ready, changes, consent, preferences::offline_override())?;
        self.request(Request::Settings, line)
    }

    pub fn key_set(&mut self, vendor: String, value: String) -> Result<(), &'static str> {
        let ready = self.ready()?;
        if preferences::vendor(&ready, &vendor)?.key_env.is_none() || !preferences::valid_key(&value) {
            return Err("Invalid API key or provider.");
        }
        let line = Command::KeySet(KeySet { vendor, value }).to_line().map_err(|_| UNAVAILABLE)?;
        self.request(Request::Key, line)
    }

    pub fn models_list(&mut self, vendor: String, consent: bool) -> Result<(), &'static str> {
        let ready = self.ready()?;
        preferences::allow_models(&ready, &vendor, consent, preferences::offline_override())?;
        let request = Request::Models { vendor: vendor.clone() };
        let line = Command::ModelsList(ModelsList { vendor }).to_line().map_err(|_| UNAVAILABLE)?;
        self.request(request, line)
    }

    fn request(&mut self, request: Request, mut line: Vec<u8>) -> Result<(), &'static str> {
        let result = self.status.lock().map_err(|_| UNAVAILABLE)?.begin(request);
        let result = result.and_then(|_| self.send_line(&line));
        line.fill(0);
        result
    }

    pub fn start_voice(&mut self, dictation: bool) -> Result<(), &'static str> {
        self.status.lock().map_err(|_| UNAVAILABLE)?.begin_voice()?;
        self.send(if dictation { Command::Dictate } else { Command::Start })
    }

    pub fn stop_voice(&mut self) -> Result<(), &'static str> {
        let active = self.status.lock().map_err(|_| UNAVAILABLE)?.cancel_voice();
        if active {
            self.send(Command::Stop)?;
        }
        Ok(())
    }

    pub fn validate_text(&mut self, text: &str) -> Result<(), &'static str> {
        let status = self.snapshot()?;
        if !status.allows_text() {
            return Err("Start the actions session before typing.");
        }
        if text.trim().is_empty() || text.chars().count() > 512 || text.chars().any(char::is_control) {
            return Err("Enter one short line of text.");
        }
        Ok(())
    }

    pub fn submit_text(&mut self, text: String) -> Result<(), &'static str> {
        self.validate_text(&text)?;
        self.send(Command::Say(Say { text, lang: None }))
    }

    pub fn overlay_failed(&mut self) -> Result<(), &'static str> {
        let active = self.status.lock().map_err(|_| UNAVAILABLE)?.overlay_failed();
        if active { self.send(Command::Stop)?; }
        Ok(())
    }

    pub fn clear_marks(&self) -> Result<(), &'static str> {
        self.status.lock().map_err(|_| UNAVAILABLE)?.marks = crate::overlay::Marks::default();
        Ok(())
    }

    pub fn shutdown(&mut self) {
        if self.transport.is_some() {
            let _ = self.send(Command::Quit);
            self.transport.take();
        }
    }

    fn send(&self, command: Command) -> Result<(), &'static str> {
        let line = command.to_line().map_err(|_| "Could not encode the core command.")?;
        self.send_line(&line)
    }

    fn send_line(&self, line: &[u8]) -> Result<(), &'static str> {
        let transport = self.transport.as_ref().ok_or(UNAVAILABLE)?;
        transport.send(line).map_err(|_| {
            if let Ok(mut status) = self.status.lock() {
                status.fail("The core stopped accepting commands.");
            }
            UNAVAILABLE
        })
    }
}

pub(crate) fn receive(status: &SharedStatus, record: &[u8]) {
    if let Ok(mut status) = status.lock() {
        status.receive(record);
    }
}

pub(crate) fn exited(status: &SharedStatus) {
    if let Ok(mut status) = status.lock() {
        status.exited();
    }
}

#[cfg(test)]
mod tests;
