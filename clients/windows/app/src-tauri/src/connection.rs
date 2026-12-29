use std::io;
use std::path::Path;
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

use airflow_transport::Transport;
use airflow_wire::{Command, Hello};

use crate::status::{Phase, Status};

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
            status.clone()
        };

        if snapshot.phase == Phase::Failed {
            self.transport.take();
        }

        Ok(snapshot)
    }

    pub fn check_permissions(&mut self) -> Result<(), &'static str> {
        if self.snapshot()?.phase != Phase::Ready {
            return Err("Wait for the protocol handshake before checking permissions.");
        }
        self.send(Command::PermissionsCheck)
    }

    pub fn shutdown(&mut self) {
        if self.transport.is_some() {
            let _ = self.send(Command::Quit);
            self.transport.take();
        }
    }

    fn send(&self, command: Command) -> Result<(), &'static str> {
        let line = command.to_line().map_err(|_| "Could not encode the core command.")?;
        let transport = self.transport.as_ref().ok_or(UNAVAILABLE)?;
        transport.send(&line).map_err(|_| {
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
