use std::sync::mpsc::{self, Receiver, Sender};
use std::thread;

use airflow_transport::{RecordSink, RecordSource};
use airflow_wire::PROTOCOL_VERSION;
use serde_json::Value;

use super::*;

const WAIT: Duration = Duration::from_secs(5);

struct FakeSink(Sender<Vec<u8>>);

impl RecordSink for FakeSink {
    fn write_record(&self, line: &[u8]) -> io::Result<()> {
        self.0.send(line.to_vec()).map_err(io::Error::other)
    }
}

struct FakeSource(Receiver<Vec<u8>>);

impl RecordSource for FakeSource {
    fn read_record(&mut self, _limit: usize) -> io::Result<Option<Vec<u8>>> {
        Ok(self.0.recv().ok())
    }
}

fn fixture(kind: &str) -> Vec<u8> {
    let fixtures: Value = serde_json::from_str(include_str!(
        "../../../../../../protocol/fixtures/messages.json"
    )).unwrap();
    let record = fixtures["core_to_client"].as_array().unwrap().iter()
        .find(|record| record["type"] == kind).unwrap();
    serde_json::to_vec(record).unwrap()
}

fn wait_for(connection: &mut Connection, predicate: impl Fn(&Status) -> bool) -> Status {
    let deadline = Instant::now() + WAIT;
    loop {
        // Do not reap the fake transport until the source has been closed.
        let status = connection.status.lock().unwrap().clone();
        if predicate(&status) {
            return status;
        }

        assert!(Instant::now() < deadline, "core state did not change");
        thread::sleep(Duration::from_millis(5));
    }
}

fn fake_connection() -> (Connection, Receiver<Vec<u8>>, Sender<Vec<u8>>) {
    let (commands, sent) = mpsc::channel();
    let (events, received) = mpsc::channel();
    let connection = Connection::open(|status| {
        let event_status = Arc::clone(&status);
        Transport::from_channels(
            Box::new(FakeSink(commands)), Box::new(FakeSource(received)),
            move |record| receive(&event_status, &record),
            move |_| exited(&status),
        )
    }).unwrap();

    (connection, sent, events)
}

#[test]
fn handshake_and_permission_request_cross_the_real_wire_and_transport() {
    let (mut connection, sent, events) = fake_connection();
    let hello = sent.recv_timeout(WAIT).unwrap();
    assert!(hello.ends_with(b"\n"));
    let hello: Value = serde_json::from_slice(&hello).unwrap();
    assert_eq!(hello["type"], "hello");
    assert_eq!(hello["v"], PROTOCOL_VERSION);
    assert_eq!(hello["client"], "windows");
    assert!(connection.check_permissions().is_err());

    events.send(fixture("ready")).unwrap();
    let ready = wait_for(&mut connection, |status| status.phase == Phase::Ready);
    assert_eq!(ready.ready.unwrap().core_version, "0.2.0");
    connection.check_permissions().unwrap();
    let permissions: Value = serde_json::from_slice(&sent.recv_timeout(WAIT).unwrap()).unwrap();
    assert_eq!(permissions["type"], "permissions_check");

    events.send(fixture("permissions")).unwrap();
    let ready = wait_for(&mut connection, |status| status.permissions.is_some());
    assert_eq!(ready.permissions.unwrap().microphone.as_str(), "denied");
    drop(events);
    connection.shutdown();
    let quit: Value = serde_json::from_slice(&sent.recv_timeout(WAIT).unwrap()).unwrap();
    assert_eq!(quit["type"], "quit");
}

#[test]
fn unknown_messages_are_skipped_but_invalid_versions_fail_closed() {
    let mut status = Status::new(Phase::Connecting);
    status.receive(br#"{"v":1,"type":"future_event"}"#);
    assert_eq!(status.phase, Phase::Connecting);
    status.receive(br#"{"v":2,"type":"ready"}"#);
    assert_eq!(status.phase, Phase::Failed);
    status.receive(&fixture("ready"));
    assert!(status.ready.is_none());
}

#[test]
fn child_exit_clears_previous_ready_data() {
    let mut status = Status::new(Phase::Connecting);
    status.receive(&fixture("ready"));
    assert_eq!(status.phase, Phase::Ready);
    status.exited();
    assert_eq!(status.phase, Phase::Failed);
    assert!(status.ready.is_none());
}

#[test]
fn settings_and_provider_replies_are_acknowledged_without_echoing_keys() {
    let (mut connection, sent, events) = fake_connection();
    sent.recv_timeout(WAIT).unwrap();
    events.send(fixture("ready")).unwrap();
    wait_for(&mut connection, |status| status.phase == Phase::Ready);
    connection.settings_set(serde_json::json!({"language": "es"}), false).unwrap();
    let command: Value = serde_json::from_slice(&sent.recv_timeout(WAIT).unwrap()).unwrap();
    assert_eq!(command["changes"], serde_json::json!({"language":"es"}));
    assert!(connection.key_set("key".into(), "dummy-key".into()).is_err());
    events.send(fixture("settings")).unwrap();
    let updated = wait_for(&mut connection, |status| status.pending.is_none());
    assert_eq!(updated.ready.unwrap().settings.language, "es");

    connection.key_set("key".into(), "dummy-key".into()).unwrap();
    let command: Value = serde_json::from_slice(&sent.recv_timeout(WAIT).unwrap()).unwrap();
    assert_eq!(command["type"], "key_set");
    events.send(fixture("accounts")).unwrap();
    let status = wait_for(&mut connection, |status| status.pending.is_none());
    assert!(!serde_json::to_string(&status).unwrap().contains("dummy-key"));
    assert!(connection.models_list("key".into(), true).is_err());
    connection.models_list("local".into(), true).unwrap();
    let command: Value = serde_json::from_slice(&sent.recv_timeout(WAIT).unwrap()).unwrap();
    assert_eq!(command["vendor"], "local");
    events.send(br#"{"v":1,"type":"models","vendor":"key","ids":["wrong"]}"#.to_vec()).unwrap();
    events.send(br#"{"v":1,"type":"models","vendor":"local","ids":["local-model"]}"#.to_vec()).unwrap();
    let status = wait_for(&mut connection, |status| status.pending.is_none());
    assert_eq!(status.models.unwrap().ids, vec!["local-model"]);
    drop(events);
    connection.shutdown();
}

#[test]
fn settings_reject_unknown_fields_and_keep_offline_account_selection_offline() {
    let mut status = Status::new(Phase::Connecting);
    status.receive(&fixture("ready"));
    status.receive(&fixture("settings"));
    let ready = status.ready.unwrap();
    for invalid in [
        serde_json::json!({"conversation_failed": true}),
        serde_json::json!({"speak_answers": true}),
        serde_json::json!({"cloud": "auto"}),
        serde_json::json!({"conversation": "openai"}),
    ] {
        assert!(preferences::settings_line(&ready, invalid, false, false).is_err());
    }
    let line = preferences::settings_line(&ready, serde_json::json!({"account": "key"}), false, false).unwrap();
    let command: Value = serde_json::from_slice(&line).unwrap();
    assert_eq!(command["changes"]["cloud"], "off");
    assert_eq!(command["changes"]["conversation"], "off");
    assert!(preferences::settings_line(&ready, serde_json::json!({"cloud":"auto"}), true, true).is_err());
}

#[test]
fn choosing_no_account_removes_cloud_and_conversation_without_consent() {
    let mut status = Status::new(Phase::Connecting);
    status.receive(&fixture("ready"));
    let ready = status.ready.unwrap();
    let line = preferences::settings_line(&ready, serde_json::json!({"account":"none"}), false, false).unwrap();
    let command: Value = serde_json::from_slice(&line).unwrap();
    assert_eq!(command["changes"]["cloud"], "off");
    assert_eq!(command["changes"]["conversation"], "off");
}

#[test]
fn voice_preview_uses_existing_start_stop_and_blocks_late_marks() {
    let (mut connection, sent, events) = fake_connection();
    sent.recv_timeout(WAIT).unwrap();
    assert!(connection.start_voice(false).is_err());
    events.send(fixture("ready")).unwrap();
    wait_for(&mut connection, |status| status.phase == Phase::Ready);

    connection.start_voice(false).unwrap();
    let command: Value = serde_json::from_slice(&sent.recv_timeout(WAIT).unwrap()).unwrap();
    assert_eq!(command["type"], "start");
    assert!(connection.start_voice(false).is_err());
    assert!(connection.check_permissions().is_err());

    events.send(br#"{"v":1,"type":"state","value":"listening"}"#.to_vec()).unwrap();
    wait_for(&mut connection, |status| status.voice.stage == crate::voice::Stage::Listening);
    let ring = br#"{"v":1,"type":"overlay","op":"ring","frame":[80,80,160,40],"label":"","ms":8000}"#;
    events.send(ring.to_vec()).unwrap();
    wait_for(&mut connection, |status| !status.marks.active(Instant::now()).is_empty());

    connection.stop_voice().unwrap();
    let command: Value = serde_json::from_slice(&sent.recv_timeout(WAIT).unwrap()).unwrap();
    assert_eq!(command["type"], "stop");
    events.send(ring.to_vec()).unwrap();
    events.send(br#"{"v":1,"type":"state","value":"stopped"}"#.to_vec()).unwrap();
    let stopped = wait_for(&mut connection, |status| !status.voice_active);
    assert!(stopped.marks.active(Instant::now()).is_empty());
    assert_eq!(stopped.voice.reason, Some(crate::voice::Reason::Manual));
    drop(events);
    connection.shutdown();
}

#[test]
fn selected_dictation_mode_uses_its_distinct_wire_command() {
    let (mut connection, sent, events) = fake_connection();
    sent.recv_timeout(WAIT).unwrap();
    events.send(fixture("ready")).unwrap();
    wait_for(&mut connection, |status| status.phase == Phase::Ready);

    connection.start_voice(true).unwrap();
    let command: Value = serde_json::from_slice(&sent.recv_timeout(WAIT).unwrap()).unwrap();

    assert_eq!(command["type"], "dictate");
    drop(events);
    connection.shutdown();
}

#[test]
fn typed_turn_requires_an_active_session_and_uses_say_without_echoing_in_status() {
    let (mut connection, sent, events) = fake_connection();
    sent.recv_timeout(WAIT).unwrap();
    assert!(connection.submit_text("hello".into()).is_err());
    events.send(fixture("ready")).unwrap();
    wait_for(&mut connection, |status| status.phase == Phase::Ready);
    assert!(connection.submit_text("hello".into()).is_err());
    connection.start_voice(false).unwrap();
    sent.recv_timeout(WAIT).unwrap();
    assert!(connection.submit_text("\u{0000}".into()).is_err());
    assert!(connection.submit_text("  ".into()).is_err());
    assert!(connection.submit_text("x".repeat(513)).is_err());
    assert!(sent.try_recv().is_err());
    connection.submit_text("¿Cómo estás?".into()).unwrap();
    let command: Value = serde_json::from_slice(&sent.recv_timeout(WAIT).unwrap()).unwrap();
    assert_eq!(command["type"], "say");
    assert_eq!(command["text"], "¿Cómo estás?");
    assert!(!serde_json::to_string(&connection.snapshot().unwrap()).unwrap().contains("¿Cómo estás?"));
    connection.stop_voice().unwrap();
    assert!(connection.submit_text("late text".into()).is_err());
    drop(events);
    connection.shutdown();
}

#[test]
fn preview_feedback_is_persistent_and_redacts_error_content() {
    use crate::voice::{Reason, Stage};

    let mut status = Status::new(Phase::Connecting);
    status.receive(&fixture("ready"));
    assert_eq!(status.voice.stage, Stage::Idle);
    status.begin_voice().unwrap();
    status.receive(br#"{"v":1,"type":"state","value":"listening"}"#);
    assert_eq!(status.voice.stage, Stage::Listening);
    status.receive(br#"{"v":1,"type":"state","value":"thinking"}"#);
    assert_eq!(status.voice.stage, Stage::Processing);
    status.receive(br#"{"v":1,"type":"overlay","op":"ring","frame":[80,80,160,40],"ms":8000}"#);
    status.receive(br#"{"v":1,"type":"state","value":"idle"}"#);
    assert_eq!(status.voice.stage, Stage::Success);
    assert!(!status.voice_active);

    status.begin_voice().unwrap();
    status.receive(br#"{"v":1,"type":"error","message":"private transcript","reason":"windows_preview_uia_rejected","fatal":false}"#);
    status.receive(br#"{"v":1,"type":"state","value":"idle","failed":true}"#);
    assert_eq!(status.voice.stage, Stage::Error);
    assert_eq!(status.voice.reason, Some(Reason::UiaRejected));
    assert!(!serde_json::to_string(&status).unwrap().contains("private transcript"));

    status.begin_voice().unwrap();
    status.receive(br#"{"v":1,"type":"state","value":"stopped"}"#);
    assert_eq!(status.voice.reason, Some(Reason::Escape));
}

#[test]
fn two_utterances_keep_one_wire_session_until_explicit_stop() {
    use crate::voice::{Reason, Stage};

    let mut status = Status::new(Phase::Connecting);
    status.receive(&fixture("ready"));
    status.begin_voice().unwrap();
    for _ in 0..2 {
        status.receive(br#"{"v":1,"type":"state","value":"listening"}"#);
        assert!(status.voice_active);
        assert_eq!(status.voice.stage, Stage::Listening);
        status.receive(br#"{"v":1,"type":"state","value":"thinking"}"#);
        status.receive(br#"{"v":1,"type":"overlay","op":"ring","frame":[80,80,160,40],"ms":8000}"#);
        assert_eq!(status.voice.stage, Stage::Success);
        assert!(status.voice_active);
    }
    status.cancel_voice();
    status.receive(br#"{"v":1,"type":"state","value":"stopped"}"#);
    assert!(!status.voice_active);
    assert_eq!(status.voice.reason, Some(Reason::Manual));
}

#[test]
fn recoverable_utterance_error_stays_active_and_next_listening_resets_feedback() {
    use crate::voice::{Reason, Stage};

    let mut status = Status::new(Phase::Connecting);
    status.receive(&fixture("ready"));
    status.begin_voice().unwrap();
    status.receive(br#"{"v":1,"type":"error","message":"private text","reason":"windows_preview_no_target","fatal":false}"#);
    assert!(status.voice_active);
    assert_eq!(status.voice.reason, Some(Reason::NoTarget));
    status.receive(br#"{"v":1,"type":"state","value":"listening"}"#);
    assert!(status.voice_active);
    assert_eq!(status.voice.stage, Stage::Listening);
    assert_eq!(status.voice.reason, None);
    assert!(!serde_json::to_string(&status).unwrap().contains("private text"));
}

#[test]
fn seeing_executing_answer_and_stop_keep_only_natural_overlay_text() {
    use crate::voice::Stage;

    let mut status = Status::new(Phase::Connecting);
    status.receive(&fixture("ready"));
    status.begin_voice().unwrap();
    status.receive(br#"{"v":1,"type":"state","value":"listening"}"#);
    assert_eq!(status.voice.stage, Stage::Listening);
    status.receive(br#"{"v":1,"type":"state","value":"thinking"}"#);
    status.receive(r#"{"v":1,"type":"overlay","op":"note","text":"Viendo pantalla…","ms":8000}"#.as_bytes());
    status.receive(r#"{"v":1,"type":"overlay","op":"note","text":"Ejecutando…","ms":8000}"#.as_bytes());
    status.receive(br#"{"v":1,"type":"overlay","op":"note","text":"refused:private","ms":8000}"#);
    assert_eq!(status.voice.stage, Stage::Processing);
    let labels: Vec<_> = status.marks.active(Instant::now()).into_iter().map(|mark| mark.label).collect();
    assert_eq!(labels, vec!["Viendo pantalla…".to_string(), "Ejecutando…".to_string()]);
    status.receive(br#"{"v":1,"type":"overlay","op":"ring","frame":[80,80,160,40],"ms":8000}"#);
    assert_eq!(status.voice.stage, Stage::Success);
    status.receive(br#"{"v":1,"type":"state","value":"listening"}"#);
    assert_eq!(status.voice.stage, Stage::Listening);
    status.cancel_voice();
    assert!(!status.allows_text());
    status.receive(br#"{"v":1,"type":"state","value":"stopped"}"#);
    assert!(status.marks.active(Instant::now()).is_empty());
}
