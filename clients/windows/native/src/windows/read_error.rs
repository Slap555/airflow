use serde::Serialize;

#[derive(Clone, Debug, Serialize)]
pub(super) struct Failure {
    pub stage: &'static str,
    pub reason: &'static str,
    pub hwnd: Option<usize>,
    pub pid: Option<u32>,
    pub depth: Option<usize>,
    pub node: Option<usize>,
    pub child_index: Option<usize>,
    pub hresult: Option<i32>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub control_type: Option<i32>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub variant_type: Option<u16>,
}

impl Failure {
    pub fn new(stage: &'static str, reason: &'static str) -> Self {
        Self { stage, reason, hwnd: None, pid: None, depth: None, node: None, child_index: None, hresult: None, control_type: None, variant_type: None }
    }

    pub fn com(stage: &'static str, error: ::windows::core::Error) -> Self {
        Self { hresult: Some(error.code().0), ..Self::new(stage, "provider_call_failed") }
    }

    pub fn password_metadata(mut self, control_type: Option<i32>, variant_type: u16) -> Self {
        self.control_type = control_type;
        self.variant_type = Some(variant_type);
        self
    }

    pub fn window(mut self, hwnd: usize, pid: u32) -> Self {
        self.hwnd = Some(hwnd);
        self.pid = Some(pid);
        self
    }

    pub fn context(mut self, hwnd: usize, pid: u32) -> Self {
        self.hwnd.get_or_insert(hwnd);
        self.pid.get_or_insert(pid);
        self
    }

    pub fn child(mut self, index: usize) -> Self {
        self.child_index = Some(index);
        self
    }

    pub fn at(mut self, depth: usize, node: usize) -> Self {
        self.depth = Some(depth);
        self.node = Some(node);
        self
    }
}

pub(super) type Read<T> = Result<T, Failure>;
