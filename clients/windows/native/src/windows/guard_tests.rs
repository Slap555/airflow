use super::*;

#[test]
fn missing_heartbeat_latches_stop_even_if_heartbeat_recovers() {
    let session = Session {
        generation: 1, test_target: None, metrics: None, started: Instant::now(), heartbeat: AtomicU64::new(0),
        installed: AtomicBool::new(true), stop_reason: AtomicU8::new(RUNNING),
        exit: AtomicBool::new(false),
    };
    assert!(!session.armed());
    session.pulse();
    assert!(!session.armed());
    session.stop_from_escape();
    assert_eq!(session.stop_reason.load(Ordering::Acquire), STOPPED);
}

#[test]
fn physical_escape_reason_is_latched_before_later_guard_loss() {
    let session = Session {
        generation: 1, test_target: None, metrics: None, started: Instant::now(), heartbeat: AtomicU64::new(0),
        installed: AtomicBool::new(true), stop_reason: AtomicU8::new(RUNNING),
        exit: AtomicBool::new(false),
    };
    session.pulse();
    assert!(session.armed());
    session.stop_from_escape();
    session.stop();
    assert!(!session.armed());
    assert_eq!(session.stop_reason.load(Ordering::Acquire), ESCAPE_DETECTED);
}

#[test]
fn listen_only_session_never_accepts_input_and_test_session_is_target_bound() {
    let target = Target { hwnd: 1, focus_hwnd: 2, pid: 3, runtime_id: vec![4] };
    let mut session = Session {
        generation: 1, test_target: None, metrics: None, started: Instant::now(), heartbeat: AtomicU64::new(0),
        installed: AtomicBool::new(true), stop_reason: AtomicU8::new(RUNNING),
        exit: AtomicBool::new(false),
    };
    assert!(!session.accepts_target(&target));
    session.test_target = Some(target.clone());
    assert!(session.accepts_target(&target));
    let mut changed = target;
    changed.runtime_id.push(5);
    assert!(!session.accepts_target(&changed));
}
