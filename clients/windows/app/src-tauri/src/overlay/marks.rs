use std::time::{Duration, Instant};

use airflow_wire::{Frame, Overlay};
use serde::Serialize;

const MAX_MARKS: usize = 64;
const MAX_TEXT: usize = 512;
const MAX_MS: f64 = 86_400_000.0;

fn internal_label(label: &str) -> bool {
    let lower = label.to_ascii_lowercase();
    ["refused:", "traceback", "nativecallerror", "windows_preview_", "0xc0000005"]
        .iter().any(|marker| lower.contains(marker))
}

#[derive(Clone, Debug, Serialize)]
pub struct Mark {
    pub shape: &'static str,
    pub frame: Option<[f64; 4]>,
    pub label: String,
    #[serde(skip)]
    until: Option<Instant>,
}

#[derive(Clone, Debug, Default)]
pub struct Marks(Vec<Mark>);

impl Marks {
    pub fn apply(&mut self, overlay: Overlay, now: Instant) {
        self.0.retain(|mark| mark.active(now));
        let (shape, frame, label, ms) = match overlay {
            Overlay::Clear => { self.0.clear(); return; }
            Overlay::Ring(ring) => ("box", Some(ring.frame), ring.label, Some(ring.ms)),
            Overlay::Draw(draw) => (draw.shape.as_str(), Some(draw.frame), draw.label, Some(draw.ms.unwrap_or(6000.0))),
            Overlay::Note(note) => ("note", note.frame, note.text, Some(note.ms.unwrap_or(5000.0))),
        };
        if internal_label(&label) { return; }
        if frame.is_some_and(|Frame([x, y, width, height])|
            ![x, y, width, height].iter().all(|value| value.is_finite()) || width <= 0.0 || height <= 0.0)
            || ms.is_some_and(|time| !time.is_finite() || time <= 0.0)
        {
            return;
        }
        if self.0.len() == MAX_MARKS {
            self.0.remove(0);
        }
        self.0.push(Mark {
            shape,
            frame: frame.map(|frame| frame.0),
            label: label.chars().take(MAX_TEXT).collect(),
            until: ms.map(|time| now + Duration::from_secs_f64(time.min(MAX_MS) / 1000.0)),
        });
    }

    pub fn active(&self, now: Instant) -> Vec<Mark> {
        self.0.iter().filter(|mark| mark.active(now)).cloned().collect()
    }
}

impl Mark {
    fn active(&self, now: Instant) -> bool {
        self.until.is_none_or(|until| now < until)
    }

    pub fn normalize(mut self, width: f64, height: f64) -> Option<Self> {
        if let Some([x, y, w, h]) = self.frame {
            if x < 0.0 || y < 0.0 || x + w > width || y + h > height {
                return None;
            }
            self.frame = Some([x / width, y / height, w / width, h / height]);
        }
        Some(self)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use airflow_wire::{Note, Ring, decode_event, Event};

    #[test]
    fn wire_marks_expire_and_clear() {
        let mut marks = Marks::default();
        let now = Instant::now();
        let Event::Overlay(ring) = decode_event(br#"{"v":1,"type":"overlay","op":"ring","frame":[80,80,160,40],"label":"demo","ms":1200}"#).unwrap() else { panic!("overlay expected") };
        marks.apply(ring, now);
        marks.apply(Overlay::Note(Note { text: "note".into(), frame: None, ms: None }), now);
        assert_eq!(marks.active(now).len(), 2);
        assert_eq!(marks.active(now + Duration::from_millis(1200)).len(), 1);
        marks.apply(Overlay::Clear, now);
        assert!(marks.active(now).is_empty());
    }

    #[test]
    fn normalization_uses_logical_dimensions_once_and_rejects_other_displays() {
        let now = Instant::now();
        for scale in [1.0, 1.25, 1.5] {
            let mut marks = Marks::default();
            marks.apply(Overlay::Ring(Ring { frame: Frame([320.0, 530.0, 120.0, 40.0]), label: "".into(), ms: 1200.0 }), now);
            let mark = marks.active(now).remove(0).normalize(1920.0 / scale, 1080.0 / scale).unwrap();
            let [x, y, ..] = mark.frame.unwrap();
            assert!((x * 1920.0 - 320.0 * scale).abs() < 0.001);
            assert!((y * 1080.0 - 530.0 * scale).abs() < 0.001);
        }
        let mut marks = Marks::default();
        marks.apply(Overlay::Ring(Ring { frame: Frame([-10.0, 0.0, 20.0, 20.0]), label: "".into(), ms: 1200.0 }), now);
        assert!(marks.active(now).remove(0).normalize(1920.0, 1080.0).is_none());
    }

    #[test]
    fn internal_diagnostics_never_become_overlay_labels() {
        let mut marks = Marks::default();
        let now = Instant::now();
        for message in ["refused:windows_preview_focus_changed", "Traceback (most recent call last)",
                        "NativeCallError: private", "0xC0000005"] {
            marks.apply(Overlay::Note(Note { text: message.into(), frame: None, ms: None }), now);
        }
        assert!(marks.active(now).is_empty());
        marks.apply(Overlay::Note(Note { text: "Viendo pantalla…".into(), frame: None, ms: None }), now);
        assert_eq!(marks.active(now)[0].label, "Viendo pantalla…");
    }
}
