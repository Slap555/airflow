use std::sync::atomic::{AtomicBool, AtomicU64, Ordering::SeqCst};
use std::thread;
use std::time::Duration;

use serde::Serialize;

const ABSENT: u64 = u64::MAX;
const SNAPSHOT_ATTEMPTS: usize = 10;
const SNAPSHOT_RETRY: Duration = Duration::from_millis(1);

pub(super) struct EscapeMetrics {
    revision: AtomicU64,
    physical: Stream,
    injected: Stream,
}

struct Stream {
    down: AtomicU64,
    up: AtomicU64,
    distinct_down: AtomicU64,
    held: AtomicBool,
    previous_time: AtomicU64,
    last_interval: AtomicU64,
    minimum_interval: AtomicU64,
}

#[derive(Debug, PartialEq, Eq, Serialize)]
pub(super) struct StreamCounts {
    down: u64,
    up: u64,
    distinct_down: u64,
    repeat_down: u64,
    last_interval_ms: Option<u32>,
    minimum_interval_ms: Option<u32>,
}

#[derive(Debug, PartialEq, Eq, Serialize)]
pub(super) struct EscapeCounts {
    events_total: u64,
    physical: StreamCounts,
    injected: StreamCounts,
}

impl EscapeMetrics {
    pub(super) fn new() -> Self {
        Self { revision: AtomicU64::new(0), physical: Stream::new(), injected: Stream::new() }
    }

    pub(super) fn record(&self, down: bool, injected: bool, time_ms: u32) {
        // Single writer (hook thread); readers never lock or delay the callback.
        self.revision.fetch_add(1, SeqCst);
        let stream = if injected { &self.injected } else { &self.physical };
        stream.record(down, time_ms);
        self.revision.fetch_add(1, SeqCst);
    }

    pub(super) fn snapshot(&self) -> Result<EscapeCounts, &'static str> {
        for _ in 0..SNAPSHOT_ATTEMPTS {
            let revision = self.revision.load(SeqCst);
            if revision % 2 == 0 {
                let physical = self.physical.snapshot();
                let injected = self.injected.snapshot();
                if self.revision.load(SeqCst) == revision {
                    let events_total = physical.down + physical.up + injected.down + injected.up;
                    return Ok(EscapeCounts { events_total, physical, injected });
                }
            }
            thread::sleep(SNAPSHOT_RETRY);
        }
        Err("Escape diagnostic counters changed during snapshot")
    }
}

impl Stream {
    fn new() -> Self {
        Self {
            down: AtomicU64::new(0), up: AtomicU64::new(0), distinct_down: AtomicU64::new(0),
            held: AtomicBool::new(false), previous_time: AtomicU64::new(ABSENT),
            last_interval: AtomicU64::new(ABSENT), minimum_interval: AtomicU64::new(ABSENT),
        }
    }

    fn record(&self, down: bool, time_ms: u32) {
        if !down {
            self.up.fetch_add(1, SeqCst);
            self.held.store(false, SeqCst);
            return;
        }
        self.down.fetch_add(1, SeqCst);
        if self.held.swap(true, SeqCst) {
            return;
        }
        self.distinct_down.fetch_add(1, SeqCst);
        let previous = self.previous_time.swap(u64::from(time_ms), SeqCst);
        if previous != ABSENT {
            let interval = u64::from(time_ms.wrapping_sub(previous as u32));
            self.last_interval.store(interval, SeqCst);
            self.minimum_interval.fetch_min(interval, SeqCst);
        }
    }

    fn snapshot(&self) -> StreamCounts {
        let down = self.down.load(SeqCst);
        let distinct_down = self.distinct_down.load(SeqCst);
        StreamCounts {
            down, up: self.up.load(SeqCst), distinct_down,
            repeat_down: down.saturating_sub(distinct_down),
            last_interval_ms: u32::try_from(self.last_interval.load(SeqCst)).ok(),
            minimum_interval_ms: u32::try_from(self.minimum_interval.load(SeqCst)).ok(),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn physical_and_injected_streams_are_separate_and_repeats_do_not_change_intervals() {
        let metrics = EscapeMetrics::new();
        metrics.record(true, false, 100);
        metrics.record(true, false, 110);
        metrics.record(true, true, 120);
        metrics.record(false, true, 130);
        metrics.record(false, false, 140);
        metrics.record(true, false, 450);
        let snapshot = metrics.snapshot().unwrap();
        assert_eq!(snapshot.events_total, 6);
        assert_eq!(snapshot.physical, StreamCounts {
            down: 3, up: 1, distinct_down: 2, repeat_down: 1,
            last_interval_ms: Some(350), minimum_interval_ms: Some(350),
        });
        assert_eq!(snapshot.injected, StreamCounts {
            down: 1, up: 1, distinct_down: 1, repeat_down: 0,
            last_interval_ms: None, minimum_interval_ms: None,
        });
    }

    #[test]
    fn intervals_wrap_and_minimum_survives_slower_presses() {
        let metrics = EscapeMetrics::new();
        metrics.record(true, false, u32::MAX - 10);
        metrics.record(false, false, u32::MAX - 5);
        metrics.record(true, false, 20);
        metrics.record(false, false, 25);
        metrics.record(true, false, 800);
        let snapshot = metrics.snapshot().unwrap();
        assert_eq!(snapshot.physical.last_interval_ms, Some(780));
        assert_eq!(snapshot.physical.minimum_interval_ms, Some(31));
    }
}
