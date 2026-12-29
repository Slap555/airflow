use ::windows::Win32::Foundation::HWND;
use ::windows::Win32::System::Variant::{VT_BOOL, VT_EMPTY, VARIANT};
use ::windows::Win32::UI::Accessibility::{
    IUIAutomation, IUIAutomationElement, IUIAutomationValuePattern,
    UIA_IsPasswordPropertyId, UIA_IsValuePatternAvailablePropertyId, UIA_ValuePatternId,
    UIA_WindowControlTypeId, UIA_PaneControlTypeId, UIA_ButtonControlTypeId,
    UIA_TabControlTypeId, UIA_TabItemControlTypeId, UIA_ToolBarControlTypeId,
    UIA_ListControlTypeId, UIA_ListItemControlTypeId, UIA_GroupControlTypeId,
    UIA_MenuControlTypeId, UIA_MenuBarControlTypeId, UIA_MenuItemControlTypeId,
    UIA_TreeControlTypeId, UIA_TreeItemControlTypeId, UIA_HeaderControlTypeId,
    UIA_HeaderItemControlTypeId, UIA_TitleBarControlTypeId, UIA_SeparatorControlTypeId,
    UIA_StatusBarControlTypeId, UIA_CheckBoxControlTypeId, UIA_RadioButtonControlTypeId,
    UIA_HyperlinkControlTypeId, UIA_ImageControlTypeId, UIA_ProgressBarControlTypeId,
    UIA_ScrollBarControlTypeId, UIA_SliderControlTypeId, UIA_ThumbControlTypeId,
};

use super::{focus, read_error::{Failure, Read}};

const STAGE: &str = "element_password";

fn non_input_role(control_type: i32) -> bool {
    [UIA_WindowControlTypeId, UIA_PaneControlTypeId, UIA_ButtonControlTypeId,
     UIA_TabControlTypeId, UIA_TabItemControlTypeId, UIA_ToolBarControlTypeId,
     UIA_ListControlTypeId, UIA_ListItemControlTypeId, UIA_GroupControlTypeId,
     UIA_MenuControlTypeId, UIA_MenuBarControlTypeId, UIA_MenuItemControlTypeId,
     UIA_TreeControlTypeId, UIA_TreeItemControlTypeId, UIA_HeaderControlTypeId,
     UIA_HeaderItemControlTypeId, UIA_TitleBarControlTypeId, UIA_SeparatorControlTypeId,
     UIA_StatusBarControlTypeId, UIA_CheckBoxControlTypeId, UIA_RadioButtonControlTypeId,
     UIA_HyperlinkControlTypeId, UIA_ImageControlTypeId, UIA_ProgressBarControlTypeId,
     UIA_ScrollBarControlTypeId, UIA_SliderControlTypeId, UIA_ThumbControlTypeId]
        .iter().any(|role| role.0 == control_type)
}

fn explicit_password(value: &VARIANT) -> Read<()> {
    match bool::try_from(value) {
        Ok(false) => Ok(()),
        Ok(true) => Err(Failure::new(STAGE, "password_field")),
        Err(_) => Err(Failure::new(STAGE, "password_state_unknown").password_metadata(None, value.vt().0)),
    }
}

fn is_native_input(hwnd: HWND) -> Read<bool> {
    if hwnd.0.is_null() {
        return Ok(false);
    }
    let class = focus::window_class(hwnd).map_err(|reason| Failure::new(STAGE, reason))?.to_ascii_lowercase();
    Ok(class == "edit" || class.starts_with("richedit") || class.starts_with("combobox")
        || class.starts_with("windowsforms10.edit.") || class.starts_with("windowsforms10.combobox."))
}

fn is_editable_value(element: &IUIAutomationElement) -> Read<bool> {
    // Unlike IsPassword, the UIA pattern-availability property's documented default is false.
    let available = unsafe { element.GetCurrentPropertyValue(UIA_IsValuePatternAvailablePropertyId) }
        .map_err(|error| Failure::com("password_value_pattern_available", error))?;
    if available.vt() != VT_BOOL {
        return Err(Failure::new(STAGE, "password_state_unknown"));
    }
    if !bool::try_from(&available).map_err(|_| Failure::new(STAGE, "password_state_unknown"))? {
        return Ok(false);
    }
    let pattern: IUIAutomationValuePattern = unsafe { element.GetCurrentPatternAs(UIA_ValuePatternId) }
        .map_err(|error| Failure::com("password_value_pattern", error))?;
    let readonly = unsafe { pattern.CurrentIsReadOnly() }
        .map_err(|error| Failure::com("password_value_readonly", error))?;
    Ok(!readonly.as_bool())
}

fn verify_unknown(
    control_type: i32, variant_type: u16, unsupported: bool, editable: impl FnOnce() -> Read<bool>,
) -> Read<()> {
    if unsupported && non_input_role(control_type) {
        let editable = editable().map_err(|failure| failure.password_metadata(Some(control_type), variant_type))?;
        if !editable {
            return Ok(());
        }
    }
    Err(Failure::new(STAGE, "password_state_unknown").password_metadata(Some(control_type), variant_type))
}

pub(super) fn verify(automation: &IUIAutomation, element: &IUIAutomationElement, hwnd: HWND) -> Read<()> {
    let password = unsafe { element.GetCurrentPropertyValueEx(UIA_IsPasswordPropertyId, true) }
        .map_err(|error| Failure::com(STAGE, error))?;
    if password.vt() == VT_BOOL {
        return explicit_password(&password);
    }
    let variant_type = password.vt().0;
    let control_type = unsafe { element.CurrentControlType() }
        .map_err(|error| Failure::com("password_control_type", error).password_metadata(None, variant_type))?.0;
    let unsupported = password.vt() == VT_EMPTY || unsafe { automation.CheckNotSupported(&password) }
        .map_err(|error| Failure::com(STAGE, error).password_metadata(Some(control_type), variant_type))?.as_bool();
    verify_unknown(control_type, variant_type, unsupported, || {
        if is_native_input(hwnd)? {
            return Ok(true);
        }
        is_editable_value(element)
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use ::windows::Win32::System::Variant::{VT_UNKNOWN, VT_I4};
    use ::windows::Win32::UI::Accessibility::{
        UIA_EditControlTypeId, UIA_DocumentControlTypeId, UIA_ComboBoxControlTypeId,
        UIA_TextControlTypeId, UIA_CustomControlTypeId,
    };

    #[test]
    fn explicit_password_is_rejected_independently_of_role() {
        assert_eq!(explicit_password(&VARIANT::from(true)).unwrap_err().reason, "password_field");
        assert!(explicit_password(&VARIANT::from(false)).is_ok());
    }

    #[test]
    fn absent_password_property_is_accepted_only_for_known_noneditable_roles() {
        for role in [UIA_WindowControlTypeId, UIA_PaneControlTypeId, UIA_ButtonControlTypeId,
                     UIA_TabControlTypeId, UIA_ToolBarControlTypeId, UIA_ListControlTypeId] {
            for variant in [VT_EMPTY, VT_UNKNOWN] {
                assert!(verify_unknown(role.0, variant.0, true, || Ok(false)).is_ok());
            }
        }
    }

    #[test]
    fn missing_password_on_text_or_unknown_roles_is_rejected_without_reading_patterns() {
        for role in [UIA_EditControlTypeId, UIA_DocumentControlTypeId, UIA_ComboBoxControlTypeId,
                     UIA_TextControlTypeId, UIA_CustomControlTypeId] {
            let failure = verify_unknown(role.0, VT_EMPTY.0, true, || panic!("must not allow text role"))
                .unwrap_err();
            assert_eq!(failure.reason, "password_state_unknown");
            assert_eq!(failure.control_type, Some(role.0));
            assert_eq!(failure.variant_type, Some(VT_EMPTY.0));
        }
    }

    #[test]
    fn an_editable_value_or_native_edit_window_is_refused_even_for_a_non_input_role() {
        let failure = verify_unknown(UIA_ButtonControlTypeId.0, VT_UNKNOWN.0, true, || Ok(true)).unwrap_err();
        assert_eq!(failure.reason, "password_state_unknown");
        assert_eq!(failure.variant_type, Some(VT_UNKNOWN.0));
    }

    #[test]
    fn an_unrecognized_variant_is_not_equivalent_to_not_supported() {
        let failure = verify_unknown(UIA_PaneControlTypeId.0, VT_I4.0, false, || panic!("invalid variant"))
            .unwrap_err();
        assert_eq!(failure.variant_type, Some(VT_I4.0));
    }

    #[test]
    fn a_failed_editability_probe_remains_fatal_with_password_metadata() {
        let failure = verify_unknown(UIA_PaneControlTypeId.0, VT_EMPTY.0, true,
            || Err(Failure::new("password_value_pattern", "provider_call_failed"))).unwrap_err();
        assert_eq!(failure.stage, "password_value_pattern");
        assert_eq!(failure.control_type, Some(UIA_PaneControlTypeId.0));
        assert_eq!(failure.variant_type, Some(VT_EMPTY.0));
    }
}
