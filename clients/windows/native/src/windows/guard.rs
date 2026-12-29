use std::sync::{Arc, Mutex, atomic::{AtomicBool, AtomicU8, AtomicU64, Ordering}, mpsc};
use std::thread::{self, JoinHandle};
use std::time::{Duration, Instant};

mod hook;
mod metrics;

use serde::Serialize;
use crate::policy::Target;
use metrics::{EscapeMetrics, EscapeCounts};
use super::{input, security::{verify_desktop, verify_process}};
use ::windows::Win32::System::Threading::GetCurrentProcessId;

const MAX_HEARTBEAT_AGE_MS: u64 = 250;
const START_TIMEOUT: Duration = Duration::from_secs(2);
const GUARD_ERROR: &str = "stop guard unavailable";
const RUNNING: u8 = 0;
const STOPPED: u8 = 1;
const ESCAPE_DETECTED: u8 = 2;
static WORKER: Mutex<Option<Worker>> = Mutex::new(None);
static NEXT_GENERATION: AtomicU64 = AtomicU64::new(1);

pub(super) struct Session {
    generation: u64,
    test_target: Option<Target>,
    metrics: Option<EscapeMetrics>,
    started: Instant,
    heartbeat: AtomicU64,
    installed: AtomicBool,
    stop_reason: AtomicU8,
    exit: AtomicBool,
}

impl Session {
    fn now(&self) -> u64 {
        self.started.elapsed().as_millis() as u64 + 1
    }

    fn pulse(&self) {
        self.heartbeat.store(self.now(), Ordering::Release);
    }

    fn heartbeat_age_ms(&self) -> Option<u64> {
        let last = self.heartbeat.load(Ordering::Acquire);
        (last != 0).then(|| self.now().saturating_sub(last))
    }

    fn recent(&self) -> bool {
        self.heartbeat_age_ms().is_some_and(|age| age <= MAX_HEARTBEAT_AGE_MS)
    }

    pub(super) fn stop(&self) {
        self.latch(STOPPED);
    }

    fn stop_from_escape(&self) {
        self.latch(ESCAPE_DETECTED);
    }

    fn latch(&self, reason: u8) {
        let _ = self.stop_reason.compare_exchange(RUNNING, reason, Ordering::AcqRel, Ordering::Acquire);
    }

    fn accepts_target(&self, target: &Target) -> bool {
        self.test_target.as_ref() == Some(target)
    }

    pub(super) fn armed(&self) -> bool {
        if !self.installed.load(Ordering::Acquire) || !self.recent() {
            self.stop();
            return false;
        }
        self.stop_reason.load(Ordering::Acquire) == RUNNING && !self.exit.load(Ordering::Acquire)
    }
}

struct Worker {
    session: Arc<Session>,
    thread: JoinHandle<Result<(), &'static str>>,
}

#[derive(Serialize)]
pub(super) struct Status {
    generation: Option<u64>,
    installed: bool,
    heartbeat_recent: bool,
    stopped: bool,
    escape_detected: bool,
    armed: bool,
}

impl Session {
    fn status(&self) -> Status {
        let installed = self.installed.load(Ordering::Acquire);
        let heartbeat_recent = self.recent();
        if !installed || !heartbeat_recent || self.exit.load(Ordering::Acquire) {
            self.stop();
        }
        let reason = self.stop_reason.load(Ordering::Acquire);
        Status {
            generation: Some(self.generation),
            installed,
            heartbeat_recent,
            stopped: reason != RUNNING,
            escape_detected: reason == ESCAPE_DETECTED,
            armed: installed && heartbeat_recent && reason == RUNNING,
        }
    }
}

pub(super) fn status() -> Result<Status, &'static str> {
    let worker = WORKER.lock().map_err(|_| GUARD_ERROR)?;
    Ok(match worker.as_ref() {
        Some(worker) => worker.session.status(),
        None => Status {
            generation: None, installed: false, heartbeat_recent: false,
            stopped: true, escape_detected: false, armed: false,
        },
    })
}

#[derive(Serialize)]
pub(super) struct DiagnosticStatus {
    status: Status,
    hook_thread_running: bool,
    heartbeat_age_ms: Option<u64>,
    counts: EscapeCounts,
}

pub(super) fn diagnostic_status(generation: u64) -> Result<DiagnosticStatus, &'static str> {
    let worker = WORKER.lock().map_err(|_| GUARD_ERROR)?;
    let worker = worker.as_ref().ok_or(GUARD_ERROR)?;
    let session = &worker.session;
    if generation != session.generation {
        return Err("diagnostic generation changed");
    }
    let metrics = session.metrics.as_ref().ok_or("Escape diagnostic not enabled")?;
    let status = session.status();
    Ok(DiagnosticStatus {
        status,
        hook_thread_running: !worker.thread.is_finished(),
        heartbeat_age_ms: session.heartbeat_age_ms(),
        counts: metrics.snapshot()?,
    })
}

pub(super) fn start() -> Result<u64, &'static str> {
    start_session(None, false)
}

pub(super) fn start_diagnostic() -> Result<u64, &'static str> {
    if cfg!(feature = "desktop-input") {
        return Err("Escape diagnostics require a DLL without desktop input");
    }
    start_session(None, true)
}

pub(super) fn start_test(target: Target, enabled: bool) -> Result<u64, &'static str> {
    if !cfg!(feature = "desktop-input") || !enabled {
        return Err("native desktop input is disabled");
    }
    let focused = super::focus::read()?;
    if focused.target != target || ![50004, 50030].contains(&focused.control_type) {
        return Err("test target changed");
    }
    super::security::verify_test_process(target.pid)?;
    start_session(Some(target), false)
}

fn start_session(test_target: Option<Target>, diagnostic: bool) -> Result<u64, &'static str> {
    verify_desktop()?;
    verify_process(unsafe { GetCurrentProcessId() })?;
    let mut worker = WORKER.lock().map_err(|_| GUARD_ERROR)?;
    if worker.is_some() {
        return Err("stop previous guard before starting another");
    }

    let generation = NEXT_GENERATION.try_update(Ordering::Relaxed, Ordering::Relaxed,
        |value| value.checked_add(1)).map_err(|_| GUARD_ERROR)?;
    let session = Arc::new(Session {
        generation, test_target, metrics: diagnostic.then(EscapeMetrics::new), started: Instant::now(), heartbeat: AtomicU64::new(0),
        installed: AtomicBool::new(false), stop_reason: AtomicU8::new(RUNNING),
        exit: AtomicBool::new(false),
    });
    let (sender, receiver) = mpsc::sync_channel(1);
    let worker_session = Arc::clone(&session);
    let thread = thread::Builder::new().name("airflow-stop-hook".into())
        .spawn(move || hook::run(worker_session, sender)).map_err(|_| GUARD_ERROR)?;
    *worker = Some(Worker { session: Arc::clone(&session), thread });

    if receiver.recv_timeout(START_TIMEOUT) != Ok(true) || !session.armed() {
        session.stop();
        session.exit.store(true, Ordering::Release);
        // Retain the worker until stop joins it, including a timed-out installation.
        return Err(GUARD_ERROR);
    }
    Ok(generation)
}

pub(super) fn stop() -> Result<(), &'static str> {
    stop_for(None)
}

pub(super) fn stop_owned(generation: u64) -> Result<(), &'static str> {
    stop_for(Some(generation))
}

fn stop_for(generation: Option<u64>) -> Result<(), &'static str> {
    let mut worker = WORKER.lock().map_err(|_| GUARD_ERROR)?;
    if let Some(generation) = generation
        && worker.as_ref().map(|worker| worker.session.generation) != Some(generation)
    {
        return Err("stop generation changed");
    }
    let joined = if let Some(worker) = worker.take() {
        worker.session.stop();
        worker.session.exit.store(true, Ordering::Release);
        worker.thread.join().map_err(|_| GUARD_ERROR).and_then(|result| result)
    } else {
        Ok(())
    };
    input::drain()?;
    joined
}

pub(super) fn session(generation: u64, target: &Target) -> Result<Arc<Session>, &'static str> {
    let worker = WORKER.lock().map_err(|_| GUARD_ERROR)?;
    let worker = worker.as_ref().ok_or(GUARD_ERROR)?;
    if worker.session.generation != generation || !worker.session.armed() {
        return Err(GUARD_ERROR);
    }
    if !worker.session.accepts_target(target) {
        worker.session.stop();
        return Err("test session is not armed for this target");
    }
    Ok(Arc::clone(&worker.session))
}

#[cfg(test)]
#[path = "guard_tests.rs"]
mod tests;
