use std::time::{Duration, Instant};

use ::windows::core::Interface;
use ::windows::Win32::Foundation::HWND;
use ::windows::Win32::System::Variant::VT_BOOL;
use ::windows::Win32::UI::Accessibility::{
    IUIAutomation, IUIAutomation2, IUIAutomationElement, IUIAutomationCacheRequest, IUIAutomationTreeWalker,
    TreeScope_Element, UIA_IsPasswordPropertyId, UIA_BoundingRectanglePropertyId,
    UIA_IsEnabledPropertyId, UIA_IsKeyboardFocusablePropertyId, UIA_IsOffscreenPropertyId,
};

use crate::policy::Target;
use super::{focus, read_scope::{self, Scope}};
use super::read_error::{Failure, Read};

const PROVIDER_TIMEOUT_MS: u32 = 1000;
const SCAN_BUDGET: Duration = Duration::from_secs(8);
const MAX_ANCESTORS: usize = 32;
const FOCUS_BUDGET: Duration = Duration::from_secs(4);

pub(super) struct Session {
    pub automation: IUIAutomation,
    pub walker: IUIAutomationTreeWalker,
    pub cache: IUIAutomationCacheRequest,
    pub scope: Scope,
    deadline: Instant,
    // COM objects must be released before leaving the apartment.
    _apartment: focus::Apartment,
}

impl Session {
    pub fn new() -> Read<Self> {
        let scope = read_scope::capture()?;
        let apartment = focus::Apartment::enter_checked().map_err(|error| Failure::com("com_apartment", error))?;
        let automation = focus::automation_checked().map_err(|error| Failure::com("com_automation", error))?;
        let automation2: IUIAutomation2 = automation.cast().map_err(|error| Failure::com("provider_timeouts", error))?;
        unsafe {
            automation2.SetConnectionTimeout(PROVIDER_TIMEOUT_MS).map_err(|error| Failure::com("connection_timeout", error))?;
            automation2.SetTransactionTimeout(PROVIDER_TIMEOUT_MS).map_err(|error| Failure::com("transaction_timeout", error))?;
            automation2.SetAutoSetFocus(false).map_err(|error| Failure::com("disable_auto_focus", error))?;
        }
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
        Ok(Self { automation, walker, cache, scope, deadline: Instant::now() + SCAN_BUDGET,
                  _apartment: apartment })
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
        let password = unsafe { element.GetCurrentPropertyValueEx(UIA_IsPasswordPropertyId, true) }
            .map_err(|error| Failure::com("element_password", error).window(hwnd.0 as usize, pid))?;
        if password.vt() != VT_BOOL {
            return Err(Failure::new("element_password", "password_state_unknown").window(hwnd.0 as usize, pid));
        }
        match bool::try_from(&password) {
            Ok(false) => Ok(pid),
            Ok(true) => Err(Failure::new("element_password", "password_field").window(hwnd.0 as usize, pid)),
            Err(_) => Err(Failure::new("element_password", "password_state_unknown").window(hwnd.0 as usize, pid)),
        }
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
