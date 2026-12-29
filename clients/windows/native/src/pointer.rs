use serde::{Deserialize, Serialize};
use crate::policy::Target;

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

    pub fn absolute_point(&self, x: i32, y: i32) -> Result<(i32, i32), &'static str> {
        if !self.virtual_physical.contains(x, y) {
            return Err("pointer is outside virtual desktop");
        }
        let axis = |point: i32, start: i32, end: i32| {
            let size = i64::from(end) - i64::from(start);
            // Pixel-center mapping; reject dimensions that cannot represent every pixel.
            if !(1..=65536).contains(&size) {
                return Err("virtual desktop is too large");
            }
            let offset = i64::from(point) - i64::from(start);
            Ok(((offset * 65536 + 32768) / size).clamp(0, 65535) as i32)
        };
        Ok((axis(x, self.virtual_physical.left, self.virtual_physical.right)?,
            axis(y, self.virtual_physical.top, self.virtual_physical.bottom)?))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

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
        let (x, y) = left.absolute_point(-1920, -500).unwrap();
        assert!(x >= 0 && y >= 0);
        let (x, y) = right.absolute_point(2559, 1439).unwrap();
        assert!(x <= 65535 && y <= 65535);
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
