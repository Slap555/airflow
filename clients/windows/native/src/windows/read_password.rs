use ::windows::core::{IUnknown, Interface};
use ::windows::Win32::Foundation::{HWND, S_OK};
use ::windows::Win32::System::Variant::{VT_BOOL, VT_EMPTY, VT_UNKNOWN, VARIANT};
use ::windows::Win32::UI::Accessibility::{
    IUIAutomationElement, IUIAutomationValuePattern, UiaGetReservedNotSupportedValue,
    UIA_E_NOTSUPPORTED,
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

fn missing_property(variant_type: u16, matches_reserved: impl FnOnce() -> Read<bool>) -> Read<bool> {
    if variant_type == VT_EMPTY.0 {
        return Ok(true);
    }
    if variant_type != VT_UNKNOWN.0 {
        return Ok(false);
    }
    matches_reserved()
}

fn is_not_supported(value: &VARIANT, stage: &'static str) -> Read<bool> {
    missing_property(value.vt().0, || {
        let actual = IUnknown::try_from(value).map_err(|error| Failure::com(stage, error))?;
        let reserved = unsafe { UiaGetReservedNotSupportedValue() }.map_err(|error| Failure::com(stage, error))?;
        // Canonical IUnknown identity, not the VARIANT tag or a provider-supplied attribute.
        let actual = actual.cast::<IUnknown>().map_err(|error| Failure::com(stage, error))?;
        let reserved = reserved.cast::<IUnknown>().map_err(|error| Failure::com(stage, error))?;
        Ok(actual.as_raw() == reserved.as_raw())
    })
}

fn editable_pattern_when_availability_missing(element: &IUIAutomationElement) -> Read<bool> {
    // The generated COM wrapper conflates success with a null interface and E_POINTER.
    // Inspect the actual HRESULT so a failing call cannot be mistaken for absent ValuePattern.
    let mut pointer = std::ptr::null_mut();
    let status = unsafe {
        (element.vtable().GetCurrentPattern)(element.as_raw(), UIA_ValuePatternId, &mut pointer)
    };
    if status.0 as u32 == UIA_E_NOTSUPPORTED && pointer.is_null() {
        return Ok(false);
    }
    if status != S_OK {
        return Err(Failure::com("password_value_pattern", ::windows::core::Error::from_hresult(status)));
    }
    if pointer.is_null() {
        return Ok(false);
    }
    let unknown = unsafe { IUnknown::from_raw(pointer) };
    let pattern: IUIAutomationValuePattern = unknown.cast()
        .map_err(|error| Failure::com("password_value_pattern", error))?;
    is_pattern_editable(&pattern)
}

fn is_pattern_editable(pattern: &IUIAutomationValuePattern) -> Read<bool> {
    let readonly = unsafe { pattern.CurrentIsReadOnly() }
        .map_err(|error| Failure::com("password_value_readonly", error))?;
    Ok(!readonly.as_bool())
}

pub(super) fn is_editable_value(element: &IUIAutomationElement) -> Read<bool> {
    const AVAILABLE: &str = "password_value_pattern_available";
    let available = unsafe { element.GetCurrentPropertyValue(UIA_IsValuePatternAvailablePropertyId) }
        .map_err(|error| Failure::com(AVAILABLE, error))?;
    if available.vt() != VT_BOOL {
        if is_not_supported(&available, AVAILABLE)? {
            return editable_pattern_when_availability_missing(element);
        }
        return Err(Failure::new(AVAILABLE, "password_state_unknown"));
    }
    if !bool::try_from(&available).map_err(|_| Failure::new(AVAILABLE, "password_state_unknown"))? {
        return Ok(false);
    }
    let pattern: IUIAutomationValuePattern = unsafe { element.GetCurrentPatternAs(UIA_ValuePatternId) }
        .map_err(|error| Failure::com("password_value_pattern", error))?;
    is_pattern_editable(&pattern)
}

fn verify_unknown(
    control_type: i32, variant_type: u16, unsupported: bool, editability: impl FnOnce() -> Read<Option<&'static str>>,
) -> Read<()> {
    if unsupported && non_input_role(control_type) {
        let reason = editability().map_err(|failure| failure.password_metadata(Some(control_type), variant_type))?;
        if let Some(reason) = reason {
            return Err(Failure::new("password_editability", reason)
                .password_metadata(Some(control_type), variant_type));
        }
        return Ok(());
    }
    Err(Failure::new(STAGE, "password_state_unknown").password_metadata(Some(control_type), variant_type))
}

pub(super) fn verify(element: &IUIAutomationElement, hwnd: HWND) -> Read<()> {
    let password = unsafe { element.GetCurrentPropertyValueEx(UIA_IsPasswordPropertyId, true) }
        .map_err(|error| Failure::com(STAGE, error))?;
    if password.vt() == VT_BOOL {
        return explicit_password(&password);
    }
    let variant_type = password.vt().0;
    let control_type = unsafe { element.CurrentControlType() }
        .map_err(|error| Failure::com("password_control_type", error).password_metadata(None, variant_type))?.0;
    let unsupported = is_not_supported(&password, "password_not_supported_identity")
        .map_err(|failure| failure.password_metadata(Some(control_type), variant_type))?;
    verify_unknown(control_type, variant_type, unsupported, || {
        if is_native_input(hwnd)? {
            return Ok(Some("hwnd_input_class"));
        }
        Ok(is_editable_value(element)?.then_some("value_pattern_writable"))
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use ::windows::Win32::System::Variant::VT_I4;
    use ::windows::Win32::UI::Accessibility::{
        UIA_EditControlTypeId, UIA_DocumentControlTypeId, UIA_ComboBoxControlTypeId,
        UIA_TextControlTypeId, UIA_CustomControlTypeId,
    };

    #[test]
    fn missing_variant_requires_the_reserved_identity_for_vt_unknown() {
        assert!(missing_property(VT_EMPTY.0, || panic!("empty has no object")).unwrap());
        assert!(missing_property(VT_UNKNOWN.0, || Ok(true)).unwrap());
        assert!(!missing_property(VT_UNKNOWN.0, || Ok(false)).unwrap());
        assert!(!missing_property(VT_I4.0, || panic!("not an IUnknown")).unwrap());
    }

    #[test]
    fn actual_com_sentinel_matches_but_unrelated_iunknown_does_not() {
        let _apartment = focus::Apartment::enter_checked().unwrap();
        let sentinel = VARIANT::from(unsafe { UiaGetReservedNotSupportedValue() }.unwrap());
        let other = VARIANT::from(focus::automation_checked().unwrap().cast::<IUnknown>().unwrap());
        assert_eq!(sentinel.vt(), VT_UNKNOWN);
        assert_eq!(other.vt(), VT_UNKNOWN);
        assert!(is_not_supported(&sentinel, STAGE).unwrap());
        assert!(!is_not_supported(&other, STAGE).unwrap());
    }

    #[test]
    fn failure_to_verify_reserved_identity_is_not_equivalent_to_absence() {
        let failure = missing_property(VT_UNKNOWN.0,
            || Err(Failure::new("password_not_supported_identity", "provider_call_failed"))).unwrap_err();
        assert_eq!(failure.stage, "password_not_supported_identity");
    }

    #[test]
    fn non_reserved_iunknown_is_never_accepted_even_on_a_pane() {
        let unsupported = missing_property(VT_UNKNOWN.0, || Ok(false)).unwrap();
        let failure = verify_unknown(UIA_PaneControlTypeId.0, VT_UNKNOWN.0, unsupported,
            || panic!("arbitrary object cannot grant access")).unwrap_err();
        assert_eq!(failure.reason, "password_state_unknown");
        assert_eq!(failure.variant_type, Some(VT_UNKNOWN.0));
    }

    #[test]
    fn explicit_password_is_rejected_independently_of_role() {
        assert_eq!(explicit_password(&VARIANT::from(true)).unwrap_err().reason, "password_field");
        assert!(explicit_password(&VARIANT::from(false)).is_ok());
    }

    #[test]
    fn document_with_password_property_is_rejected() {
        assert_eq!(UIA_DocumentControlTypeId.0, 50030);
        assert_eq!(explicit_password(&VARIANT::from(true)).unwrap_err().reason, "password_field");
        let failure = verify_unknown(UIA_DocumentControlTypeId.0, VT_EMPTY.0, true,
            || panic!("document cannot bypass password verification")).unwrap_err();
        assert_eq!(failure.reason, "password_state_unknown");
    }

    #[test]
    fn absent_password_property_is_accepted_only_for_known_noneditable_roles() {
        for role in [UIA_WindowControlTypeId, UIA_PaneControlTypeId, UIA_ButtonControlTypeId,
                     UIA_TabControlTypeId, UIA_ToolBarControlTypeId, UIA_ListControlTypeId] {
            for variant in [VT_EMPTY, VT_UNKNOWN] {
                assert!(verify_unknown(role.0, variant.0, true, || Ok(None)).is_ok());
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
        let failure = verify_unknown(UIA_ButtonControlTypeId.0, VT_UNKNOWN.0, true, || Ok(Some("value_pattern_writable"))).unwrap_err();
        assert_eq!(failure.reason, "value_pattern_writable");
        assert_eq!(failure.variant_type, Some(VT_UNKNOWN.0));
        let native = verify_unknown(UIA_PaneControlTypeId.0, VT_UNKNOWN.0, true,
            || Ok(Some("hwnd_input_class"))).unwrap_err();
        assert_eq!(native.reason, "hwnd_input_class");
        assert_eq!(native.control_type, Some(UIA_PaneControlTypeId.0));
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
