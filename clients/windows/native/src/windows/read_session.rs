use std::time::{Duration, Instant};

use ::windows::core::Interface;
use ::windows::Win32::Foundation::{CLASS_E_CLASSNOTAVAILABLE, E_NOINTERFACE, HWND, REGDB_E_CLASSNOTREG};
use ::windows::Win32::System::Com::{CLSCTX_INPROC_SERVER, CoCreateInstance};
use ::windows::Win32::UI::Accessibility::{
    CUIAutomation8, IUIAutomation, IUIAutomation2, IUIAutomationElement, IUIAutomationCacheRequest, IUIAutomationTreeWalker,
    TreeScope_Element, UIA_BoundingRectanglePropertyId,
    UIA_IsEnabledPropertyId, UIA_IsKeyboardFocusablePropertyId, UIA_IsOffscreenPropertyId,
};

use crate::policy::Target;
use super::{focus, read_password, read_scope::{self, Scope}};
use super::read_error::{Failure, Read};

const PROVIDER_TIMEOUT_MS: u32 = 1000;
const SCAN_BUDGET: Duration = Duration::from_secs(8);
const MAX_ANCESTORS: usize = 32;
const FOCUS_BUDGET: Duration = Duration::from_secs(4);

fn prefer_modern_client<T>(
    modern: impl FnOnce() -> ::windows::core::Result<T>,
    legacy: impl FnOnce() -> ::windows::core::Result<T>,
    warnings: &mut Vec<Failure>,
) -> Read<T> {
    match modern() {
        Ok(client) => Ok(client),
        Err(error) if [REGDB_E_CLASSNOTREG, CLASS_E_CLASSNOTAVAILABLE, E_NOINTERFACE].contains(&error.code()) => {
            warnings.push(Failure { reason: "modern_client_unavailable", ..Failure::com("com_automation8", error) });
            legacy().map_err(|error| Failure::com("com_automation", error))
        }
        Err(error) => Err(Failure::com("com_automation8", error)),
    }
}

fn optional_timeout_interface<T>(
    query: ::windows::core::Result<T>, warnings: &mut Vec<Failure>,
) -> Read<Option<T>> {
    match query {
        Ok(interface) => Ok(Some(interface)),
        Err(error) if error.code() == E_NOINTERFACE => {
            warnings.push(Failure { reason: "interface_unavailable", ..Failure::com("provider_timeouts", error) });
            Ok(None)
        }
        Err(error) => Err(Failure::com("provider_timeouts", error)),
    }
}

fn record_timeout(setting: ::windows::core::Result<()>, stage: &'static str, warnings: &mut Vec<Failure>) {
    if let Err(error) = setting {
        warnings.push(Failure { reason: "timeout_setting_unavailable", ..Failure::com(stage, error) });
    }
}

fn configure_provider(automation: &IUIAutomation, warnings: &mut Vec<Failure>) -> Read<()> {
    let Some(automation2) = optional_timeout_interface(automation.cast::<IUIAutomation2>(), warnings)? else {
        return Ok(());
    };
    unsafe {
        record_timeout(automation2.SetConnectionTimeout(PROVIDER_TIMEOUT_MS), "connection_timeout", warnings);
        record_timeout(automation2.SetTransactionTimeout(PROVIDER_TIMEOUT_MS), "transaction_timeout", warnings);
        automation2.SetAutoSetFocus(false).map_err(|error| Failure::com("disable_auto_focus", error))?;
    }
    Ok(())
}

pub(super) struct Session {
    pub automation: IUIAutomation,
    pub walker: IUIAutomationTreeWalker,
    pub cache: IUIAutomationCacheRequest,
    pub scope: Scope,
    deadline: Instant,
}

impl Session {
    pub fn open(warnings: &mut Vec<Failure>) -> Read<IUIAutomation> {
        let automation = prefer_modern_client(
            || unsafe { CoCreateInstance(&CUIAutomation8, None, CLSCTX_INPROC_SERVER) },
            focus::automation_checked,
            warnings,
        )?;
        configure_provider(&automation, warnings)?;
        Ok(automation)
    }

    pub fn new(automation: &IUIAutomation) -> Read<Self> {
        Self::with_scope(automation, read_scope::capture()?)
    }

    pub fn pinned(automation: &IUIAutomation, frame: HWND, pid: u32) -> Read<Self> {
        Self::with_scope(automation, read_scope::capture_pinned(frame, pid)?)
    }

    fn with_scope(automation: &IUIAutomation, scope: Scope) -> Read<Self> {
        let automation = automation.clone();
        let walker = unsafe { automation.RawViewWalker() }.map_err(|error| Failure::com("raw_walker", error))?;
        let cache = unsafe { automation.CreateCacheRequest() }.map_err(|error| Failure::com("metadata_cache", error))?;
        unsafe {
            cache.SetTreeScope(TreeScope_Element).map_err(|error| Failure::com("metadata_cache", error))?;
            let raw = automation.RawViewCondition().map_err(|error| Failure::com("metadata_cache", error))?;
            cache.SetTreeFilter(&raw).map_err(|error| Failure::com("metadata_cache", error))?;
            for property in [UIA_BoundingRectanglePropertyId, UIA_IsEnabledPropertyId,
                             UIA_IsKeyboardFocusablePropertyId, UIA_IsOffscreenPropertyId] {
                cache.AddProperty(property).map_err(|error| Failure::com("metadata_cache", error))?;
            }
        }
        Ok(Self { automation, walker, cache, scope, deadline: Instant::now() + SCAN_BUDGET })
    }

    pub fn has_budget(&self) -> bool {
        Instant::now() < self.deadline
    }

    pub fn equal(&self, left: &IUIAutomationElement, right: &IUIAutomationElement) -> Read<bool> {
        unsafe { self.automation.CompareElements(left, right) }.map(|equal| equal.as_bool())
            .map_err(|error| Failure::com("compare_elements", error))
    }

    pub fn verify_element(&self, element: &IUIAutomationElement) -> Read<u32> {
        let pid = unsafe { element.CurrentProcessId() }.map_err(|error| Failure::com("element_pid", error))?;
        let pid = u32::try_from(pid).ok().filter(|pid| *pid != 0)
            .ok_or_else(|| Failure::new("element_pid", "element_process_unknown"))?;
        read_scope::verify_token(pid, self.scope.frame)?;
        let hwnd = unsafe { element.CurrentNativeWindowHandle() }.map_err(|error| Failure::com("element_hwnd", error))?;
        if !hwnd.0.is_null() {
            read_scope::verify_handle(self.scope.frame, hwnd)?;
        }
        read_password::verify(element, hwnd)
            .map_err(|failure| failure.window(hwnd.0 as usize, pid))?;
        Ok(pid)
    }

    pub fn verify_branch(&self, element: &IUIAutomationElement, root: &IUIAutomationElement) -> Read<()> {
        let mut ancestor = element.clone();
        for depth in 0..=MAX_ANCESTORS {
            self.verify_element(&ancestor)?;
            if self.equal(&ancestor, root)? {
                return Ok(());
            }
            if !self.has_budget() {
                return Err(Failure::new("branch_ancestry", "operation_budget_exhausted"));
            }
            ancestor = unsafe { self.walker.GetParentElement(&ancestor) }
                .map_err(|error| Failure::com("branch_ancestry", error).at(depth, 0))?;
        }
        Err(Failure::new("branch_ancestry", "foreground_root_not_reached"))
    }

    pub fn focused_path(&self) -> Read<(focus::Focused, Vec<IUIAutomationElement>)> {
        if self.scope.pinned {
            let root = self.from_handle(self.scope.frame)?;
            let pid = self.verify_element(&root)?;
            let runtime_id = focus::runtime_id(&root).map_err(|reason| Failure::new("pinned_root_id", reason))?;
            let control_type = unsafe { root.CurrentControlType() }
                .map_err(|error| Failure::com("pinned_root_role", error))?.0;
            if control_type <= 0 {
                return Err(Failure::new("pinned_root_role", "control_type_unknown"));
            }
            let target = Target { hwnd: self.scope.frame.0 as usize, focus_hwnd: self.scope.frame.0 as usize,
                pid, runtime_id };
            self.scope.verify_current()?;
            return Ok((focus::Focused { target, control_type }, vec![root]));
        }
        let deadline = Instant::now() + FOCUS_BUDGET;
        let root = self.from_handle(self.scope.frame)?;
        self.verify_element(&root)?;
        let hosted_root = if self.scope.root != self.scope.frame {
            Some(self.from_handle(self.scope.root)?)
        } else { None };
        let element = unsafe { self.automation.GetFocusedElement() }.map_err(|error| Failure::com("focused_element", error))?;
        let pid = self.verify_element(&element)?;
        let runtime_id = focus::runtime_id(&element).map_err(|reason| Failure::new("focused_runtime_id", reason))?;
        let control_type = unsafe { element.CurrentControlType() }.map_err(|error| Failure::com("focused_control_type", error))?.0;
        if control_type <= 0 {
            return Err(Failure::new("focused_control_type", "control_type_unknown"));
        }
        let mut path = Vec::new();
        let mut ancestor = element;
        for depth in 0..=MAX_ANCESTORS {
            self.verify_element(&ancestor).map_err(|failure| failure.at(depth, 0))?;
            let at_root = self.equal(&ancestor, &root)? || match &hosted_root {
                Some(hosted) => self.equal(&ancestor, hosted)?,
                None => false,
            };
            path.push(ancestor.clone());
            if at_root {
                path.reverse();
                let target = Target { hwnd: self.scope.frame.0 as usize, focus_hwnd: self.scope.focus.0 as usize,
                    pid, runtime_id };
                return Ok((focus::Focused { target, control_type }, path));
            }
            if Instant::now() >= deadline {
                return Err(Failure::new("focus_ancestry", "operation_budget_exhausted"));
            }
            ancestor = unsafe { self.walker.GetParentElement(&ancestor) }
                .map_err(|error| Failure::com("focus_ancestry", error).at(depth, 0))?;
        }
        Err(Failure::new("focus_ancestry", "foreground_root_not_reached"))
    }

    pub fn from_handle(&self, hwnd: HWND) -> Read<IUIAutomationElement> {
        unsafe { self.automation.ElementFromHandle(hwnd) }.map_err(|error| Failure::com("root_element", error))
    }

    pub fn verify_focus(&self, target: &Target, root_id: &[i32]) -> Read<()> {
        self.scope.verify_current()?;
        let (current, path) = self.focused_path()?;
        let root = path.first().ok_or_else(|| Failure::new("root_recheck", "root_missing"))?;
        let current_root = focus::runtime_id(root).map_err(|reason| Failure::new("root_recheck", reason))?;
        if current.target != *target || current_root != root_id {
            return Err(Failure::new("focus_recheck", "focused_element_changed"));
        }
        self.scope.verify_current()
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use ::windows::Win32::Foundation::E_ACCESSDENIED;
    use ::windows::core::Error;

    #[test]
    fn modern_client_is_preferred_without_querying_legacy() {
        let mut warnings = Vec::new();
        let client = prefer_modern_client(|| Ok("modern"), || panic!("legacy must not be created"), &mut warnings)
            .unwrap();
        assert_eq!(client, "modern");
        assert!(warnings.is_empty());
    }

    #[test]
    fn unavailable_modern_client_falls_back_and_retains_hresult() {
        for unavailable in [REGDB_E_CLASSNOTREG, CLASS_E_CLASSNOTAVAILABLE, E_NOINTERFACE] {
            let mut warnings = Vec::new();
            let client = prefer_modern_client(|| Err(Error::from_hresult(unavailable)), || Ok("legacy"), &mut warnings)
                .unwrap();
            assert_eq!(client, "legacy");
            assert_eq!(warnings.len(), 1);
            assert_eq!(warnings[0].reason, "modern_client_unavailable");
            assert_eq!(warnings[0].hresult, Some(unavailable.0));
        }
    }

    #[test]
    fn unexpected_modern_client_error_remains_fatal() {
        let mut warnings = Vec::new();
        let failure = prefer_modern_client::<()>(
            || Err(Error::from_hresult(E_ACCESSDENIED)), || panic!("legacy must not be created"), &mut warnings,
        ).unwrap_err();
        assert_eq!(failure.hresult, Some(E_ACCESSDENIED.0));
        assert!(warnings.is_empty());
    }

    #[test]
    fn missing_timeout_interface_is_only_a_warning() {
        let mut warnings = Vec::new();
        let interface = optional_timeout_interface::<()>(Err(Error::from_hresult(E_NOINTERFACE)), &mut warnings)
            .unwrap();
        assert_eq!(interface, None);
        assert_eq!(warnings.len(), 1);
        assert_eq!(warnings[0].stage, "provider_timeouts");
        assert_eq!(warnings[0].reason, "interface_unavailable");
        assert_eq!(warnings[0].hresult, Some(E_NOINTERFACE.0));
    }

    #[test]
    fn unexpected_interface_query_error_is_not_swallowed() {
        let mut warnings = Vec::new();
        let failure = optional_timeout_interface::<()>(Err(Error::from_hresult(E_ACCESSDENIED)), &mut warnings)
            .unwrap_err();
        assert_eq!(failure.hresult, Some(E_ACCESSDENIED.0));
        assert!(warnings.is_empty());
    }

    #[test]
    fn timeout_setter_failure_is_only_a_warning() {
        let mut warnings = Vec::new();
        record_timeout(Err(Error::from_hresult(E_ACCESSDENIED)), "connection_timeout", &mut warnings);
        record_timeout(Ok(()), "transaction_timeout", &mut warnings);
        assert_eq!(warnings.len(), 1);
        assert_eq!(warnings[0].stage, "connection_timeout");
        assert_eq!(warnings[0].reason, "timeout_setting_unavailable");
        assert_eq!(warnings[0].hresult, Some(E_ACCESSDENIED.0));
    }
}
