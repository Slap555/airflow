use serde::{Deserialize, Serialize};
use crate::policy::Target;
use crate::policy::MAX_RUNTIME_ID;

#[derive(Clone, Copy, Debug, Deserialize, Serialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub(crate) struct Rect {
    pub left: i32,
    pub top: i32,
    pub right: i32,
    pub bottom: i32,
}

impl Rect {
    pub fn contains(self, x: i32, y: i32) -> bool {
        x >= self.left && x < self.right && y >= self.top && y < self.bottom
    }

    pub fn valid(self) -> bool {
        self.left < self.right && self.top < self.bottom
    }
}

#[derive(Clone, Debug, Deserialize, Serialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub(crate) struct Geometry {
    pub target: Target,
    pub monitor: usize,
    pub monitor_physical: Rect,
    pub virtual_physical: Rect,
    pub focus_physical: Rect,
    pub scale_percent: u32,
}

#[derive(Debug, Clone, Copy, Deserialize)]
#[serde(rename_all = "snake_case")]
pub(crate) enum MouseAction {
    Move,
    LeftClick,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct MouseRequest {
    pub generation: u64,
    pub geometry: Geometry,
    pub x: i32,
    pub y: i32,
    pub action: MouseAction,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct TargetClick {
    pub generation: u64,
    pub focus: Target,
    pub runtime_id: Vec<i32>,
    pub bounds_physical: Rect,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct VisualClick {
    pub generation: u64,
    pub hwnd: usize,
    pub frame_pid: u32,
    pub root_runtime_id: Vec<i32>,
    pub window_bounds: Rect,
    pub x: i32,
    pub y: i32,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct VisualScroll {
    pub target: VisualClick,
    pub delta: i32,
}

impl VisualScroll {
    pub fn valid(&self) -> bool {
        self.target.valid() && matches!(self.delta, -120 | 120)
    }
}

impl VisualClick {
    pub fn valid(&self) -> bool {
        self.generation != 0 && self.hwnd != 0 && self.frame_pid != 0
            && (1..=MAX_RUNTIME_ID).contains(&self.root_runtime_id.len())
            && self.window_bounds.valid() && self.window_bounds.contains(self.x, self.y)
    }
}

#[derive(Clone, Debug, Deserialize, Serialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub(crate) struct PinnedWindow {
    pub hwnd: usize,
    pub frame_pid: u32,
    pub root_runtime_id: Vec<i32>,
}

impl PinnedWindow {
    pub fn valid(&self) -> bool {
        self.hwnd != 0 && self.frame_pid != 0
            && (1..=MAX_RUNTIME_ID).contains(&self.root_runtime_id.len())
    }
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct PinRequest {
    pub hwnd: usize,
    pub frame_pid: u32,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct TargetInvoke {
    pub generation: u64,
    pub window: PinnedWindow,
    pub runtime_id: Vec<i32>,
    pub bounds_physical: Rect,
}

impl TargetInvoke {
    pub fn valid(&self) -> bool {
        self.generation != 0 && self.window.valid()
            && (1..=MAX_RUNTIME_ID).contains(&self.runtime_id.len()) && self.bounds_physical.valid()
    }
}

impl TargetClick {
    pub fn validate(&self) -> Result<(i32, i32), &'static str> {
        if self.focus.hwnd == 0 || self.focus.pid == 0 || self.focus.focus_hwnd == 0
            || self.focus.runtime_id.is_empty() || self.runtime_id.is_empty()
            || self.runtime_id.len() > MAX_RUNTIME_ID || self.focus.runtime_id.len() > MAX_RUNTIME_ID
            || !self.bounds_physical.valid()
        {
            return Err("invalid action target");
        }
        let bounds = self.bounds_physical;
        let x = i32::try_from((i64::from(bounds.left) + i64::from(bounds.right)) / 2)
            .map_err(|_| "invalid action point")?;
        let y = i32::try_from((i64::from(bounds.top) + i64::from(bounds.bottom)) / 2)
            .map_err(|_| "invalid action point")?;
        if !bounds.contains(x, y) {
            return Err("invalid action point");
        }
        Ok((x, y))
    }
}

impl Geometry {
    pub fn physical_point(&self, x: i32, y: i32) -> Result<(i32, i32), &'static str> {
        if self.monitor == 0 || !(100..=500).contains(&self.scale_percent)
            || !self.monitor_physical.valid() || !self.virtual_physical.valid()
            || !self.focus_physical.valid() || x < 0 || y < 0
        {
            return Err("invalid pointer geometry");
        }
        let translate = |offset: i32, origin: i32| {
            i32::try_from(i64::from(origin) + (i64::from(offset) * i64::from(self.scale_percent) + 50) / 100)
                .map_err(|_| "pointer coordinate overflow")
        };
        let x = translate(x, self.monitor_physical.left)?;
        let y = translate(y, self.monitor_physical.top)?;
        if !self.monitor_physical.contains(x, y) || !self.virtual_physical.contains(x, y)
            || !self.focus_physical.contains(x, y)
        {
            return Err("pointer is outside the verified focused control");
        }
        Ok((x, y))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn action_target_refuses_missing_identity_or_invalid_bounds() {
        let mut request = TargetClick { generation: 1,
            focus: Target { hwnd: 1, pid: 2, focus_hwnd: 3, runtime_id: vec![4] },
            runtime_id: vec![5], bounds_physical: Rect { left: 10, top: 20, right: 30, bottom: 40 } };
        assert_eq!(request.validate(), Ok((20, 30)));
        request.runtime_id.clear();
        assert!(request.validate().is_err());
        request.runtime_id.push(5);
        request.bounds_physical.right = request.bounds_physical.left;
        assert!(request.validate().is_err());
    }

    #[test]
    fn pinned_invoke_rejects_missing_window_generation_identity_and_bounds() {
        let mut request = TargetInvoke { generation: 1,
            window: PinnedWindow { hwnd: 1, frame_pid: 2, root_runtime_id: vec![3] },
            runtime_id: vec![4], bounds_physical: Rect { left: 1, top: 2, right: 3, bottom: 4 } };
        assert!(request.valid());
        request.window.hwnd = 0;
        assert!(!request.valid());
        request.window.hwnd = 1;
        request.generation = 0;
        assert!(!request.valid());
        request.generation = 1;
        request.runtime_id.clear();
        assert!(!request.valid());
        request.runtime_id.push(4);
        request.bounds_physical.right = 1;
        assert!(!request.valid());
    }

    #[test]
    fn visual_click_requires_a_bounded_point_window_and_generation() {
        let mut request = VisualClick { generation: 1, hwnd: 10, frame_pid: 11, root_runtime_id: vec![42],
            window_bounds: Rect { left: 100, top: 200, right: 500, bottom: 600 }, x: 300, y: 400 };
        assert!(request.valid());
        request.x = 500;
        assert!(!request.valid());
        request.x = 300;
        request.root_runtime_id.clear();
        assert!(!request.valid());
        request.root_runtime_id.push(42);
        request.generation = 0;
        assert!(!request.valid());
        request.generation = 1;
        request.frame_pid = 0;
        assert!(!request.valid());
    }

    #[test]
    fn visual_scroll_rejects_unbounded_wheel_motion_or_invalid_target() {
        let target = VisualClick { generation: 1, hwnd: 10, frame_pid: 11, root_runtime_id: vec![42],
            window_bounds: Rect { left: 100, top: 200, right: 500, bottom: 600 }, x: 300, y: 400 };
        let mut request = VisualScroll { target, delta: -120 };
        assert!(request.valid());
        request.delta = 120;
        assert!(request.valid());
        request.delta = -240;
        assert!(!request.valid());
        request.delta = -120;
        request.target.x = 500;
        assert!(!request.valid());
    }

    fn geometry(scale_percent: u32, monitor_physical: Rect) -> Geometry {
        Geometry {
            target: Target { hwnd: 1, pid: 2, focus_hwnd: 3, runtime_id: vec![4] },
            monitor: 1, monitor_physical,
            virtual_physical: Rect { left: -1920, top: -500, right: 2560, bottom: 1440 },
            focus_physical: monitor_physical, scale_percent,
        }
    }

    #[test]
    fn mixed_dpi_monitor_local_points_keep_negative_physical_origins() {
        let left = geometry(150, Rect { left: -1920, top: -500, right: 0, bottom: 580 });
        let right = geometry(100, Rect { left: 0, top: 0, right: 2560, bottom: 1440 });
        assert_eq!(left.physical_point(100, 100), Ok((-1770, -350)));
        assert_eq!(right.physical_point(100, 100), Ok((100, 100)));
        assert!(left.physical_point(1280, 100).is_err());
        assert!(right.physical_point(-1, 0).is_err());
        assert_eq!(left.physical_point(0, 0), Ok((-1920, -500)));
        assert_eq!(right.physical_point(2559, 1439), Ok((2559, 1439)));
    }

    #[test]
    fn fractional_scale_converts_reported_logical_points_once() {
        let primary = Rect { left: 0, top: 0, right: 2560, bottom: 1440 };
        assert_eq!(geometry(125, primary).physical_point(256, 424), Ok((320, 530)));
        assert_eq!(geometry(150, primary).physical_point(213, 352), Ok((320, 528)));
    }

    #[test]
    fn unsafe_points_and_invalid_geometry_are_refused() {
        let mut geometry = geometry(125, Rect { left: 0, top: 0, right: 2560, bottom: 1440 });
        geometry.focus_physical = Rect { left: 100, top: 100, right: 200, bottom: 200 };
        assert!(geometry.physical_point(0, 0).is_err());
        assert!(geometry.physical_point(i32::MAX, 0).is_err());
        assert_eq!(geometry.physical_point(100, 100), Ok((125, 125)));
        geometry.scale_percent = 0;
        assert!(geometry.physical_point(100, 100).is_err());
    }
}
