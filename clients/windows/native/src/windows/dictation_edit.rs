use ::windows::Win32::UI::Accessibility::{
    IUIAutomationElement, IUIAutomationTextPattern, UIA_DocumentControlTypeId,
    UIA_EditControlTypeId, UIA_IsReadOnlyAttributeId, UIA_TextPatternId,
};

use super::read_password;

fn accepts(role: i32, enabled: bool, focused: bool, editable: Option<bool>) -> bool {
    [UIA_EditControlTypeId.0, UIA_DocumentControlTypeId.0].contains(&role)
        && enabled && focused && editable == Some(true)
}

pub(super) fn verify(element: &IUIAutomationElement, role: i32) -> Result<(), &'static str> {
    let enabled = unsafe { element.CurrentIsEnabled() }
        .map_err(|_| "dictation enabled state unknown")?.as_bool();
    let focused = unsafe { element.CurrentHasKeyboardFocus() }
        .map_err(|_| "dictation keyboard focus unknown")?.as_bool();
    if !enabled || !focused {
        return Err("dictation control is not ready");
    }

    let editable = match role {
        role if role == UIA_EditControlTypeId.0 => read_password::is_editable_value(element)
            .map_err(|_| "dictation value editability unknown")?,
        role if role == UIA_DocumentControlTypeId.0 => document_editable(element)?,
        _ => return Err("dictation requires a text control"),
    };
    if !accepts(role, enabled, focused, Some(editable)) {
        return Err("dictation control is not editable");
    }
    Ok(())
}

fn document_editable(element: &IUIAutomationElement) -> Result<bool, &'static str> {
    let pattern: IUIAutomationTextPattern = unsafe { element.GetCurrentPatternAs(UIA_TextPatternId) }
        .map_err(|_| "dictation TextPattern unavailable")?;
    let range = unsafe { pattern.DocumentRange() }
        .map_err(|_| "dictation document range unavailable")?;
    let readonly = unsafe { range.GetAttributeValue(UIA_IsReadOnlyAttributeId) }
        .map_err(|_| "dictation read-only state unavailable")?;
    let readonly = bool::try_from(&readonly).map_err(|_| "dictation read-only state unknown")?;
    Ok(!readonly)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn editable_document_and_edit_are_accepted() {
        for role in [UIA_DocumentControlTypeId.0, UIA_EditControlTypeId.0] {
            assert!(accepts(role, true, true, Some(true)));
        }
    }

    #[test]
    fn readonly_unknown_disabled_or_unfocused_document_is_refused() {
        let role = UIA_DocumentControlTypeId.0;
        assert!(!accepts(role, true, true, Some(false)));
        assert!(!accepts(role, true, true, None));
        assert!(!accepts(role, false, true, Some(true)));
        assert!(!accepts(role, true, false, Some(true)));
        assert!(!accepts(50033, true, true, Some(true)));
    }
}
