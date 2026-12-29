use std::collections::HashSet;

use serde::Serialize;
use ::windows::Win32::UI::Accessibility::{
    IUIAutomationCondition, IUIAutomationElement, TreeScope_Children,
    UIA_DocumentControlTypeId, UIA_EditControlTypeId, UIA_TextControlTypeId,
    UIA_IsPasswordPropertyId, UIA_IsEnabledPropertyId, UIA_IsOffscreenPropertyId,
    UIA_IsKeyboardFocusablePropertyId,
};

use crate::policy::Target;
use super::focus;

const MAX_NODES: usize = 2048;
const MAX_DEPTH: usize = 32;
const MAX_NAME: usize = 512;
const ERROR: &str = "foreground UIA tree cannot be verified";

#[derive(Serialize)]
struct Node {
    parent: Option<usize>,
    runtime_id: Vec<i32>,
    control_type: i32,
    name: Option<String>,
    bounds_physical: Option<[i32; 4]>,
    enabled: bool,
    focusable: bool,
    offscreen: bool,
}

#[derive(Serialize)]
pub(super) struct Tree {
    target: Target,
    nodes: Vec<Node>,
    redacted_subtrees: usize,
}

pub(super) fn read() -> Result<Tree, &'static str> {
    let target = focus::read_observed()?.target;
    let _apartment = focus::Apartment::enter()?;
    let window = focus::foreground_observed()?;
    let automation = focus::automation()?;
    let root = unsafe { automation.ElementFromHandle(window.root) }.map_err(|_| ERROR)?;
    let condition = unsafe { automation.CreateTrueCondition() }.map_err(|_| ERROR)?;
    let mut tree = Tree { target, nodes: Vec::new(), redacted_subtrees: 0 };
    let mut visited = HashSet::new();
    if window.hwnd.0 as usize != tree.target.hwnd || window.focus.0 as usize != tree.target.focus_hwnd
        || window.pid != tree.target.pid
    {
        return Err(ERROR);
    }
    tree.walk(root, None, 0, &condition, &mut visited, window)?;
    if tree.nodes.is_empty() || !visited.contains(&tree.target.runtime_id)
        || focus::read_observed()?.target != tree.target || focus::foreground_observed()? != window
    {
        return Err(ERROR);
    }
    let current_root = unsafe { automation.ElementFromHandle(window.root) }.map_err(|_| ERROR)?;
    if focus::runtime_id(&current_root)? != tree.nodes[0].runtime_id {
        return Err(ERROR);
    }
    Ok(tree)
}

fn safe_branch(element: &IUIAutomationElement, pid: u32) -> bool {
    // Never ask a protected or unverified branch for its name, value or children.
    unsafe { element.CurrentProcessId() }.ok().and_then(|value| u32::try_from(value).ok()) == Some(pid)
        && focus::bool_property(element, UIA_IsPasswordPropertyId) == Ok(false)
}

fn name_allowed(control_type: i32) -> bool {
    ![UIA_EditControlTypeId.0, UIA_DocumentControlTypeId.0, UIA_TextControlTypeId.0].contains(&control_type)
}

fn node(element: &IUIAutomationElement, parent: Option<usize>) -> Result<Node, &'static str> {
    let control_type = unsafe { element.CurrentControlType() }.map_err(|_| ERROR)?.0;
    if control_type <= 0 {
        return Err(ERROR);
    }
    let name = if name_allowed(control_type) {
        let value = unsafe { element.CurrentName() }.map_err(|_| ERROR)?;
        Some(value.to_string().chars().take(MAX_NAME).collect())
    } else {
        None
    };
    let rect = unsafe { element.CurrentBoundingRectangle() }.map_err(|_| ERROR)?;
    let bounds_physical = (rect.left < rect.right && rect.top < rect.bottom)
        .then_some([rect.left, rect.top, rect.right, rect.bottom]);
    Ok(Node {
        parent, runtime_id: focus::runtime_id(element)?, control_type, name, bounds_physical,
        enabled: focus::bool_property(element, UIA_IsEnabledPropertyId)?,
        focusable: focus::bool_property(element, UIA_IsKeyboardFocusablePropertyId)?,
        offscreen: focus::bool_property(element, UIA_IsOffscreenPropertyId)?,
    })
}

impl Tree {
    fn walk(&mut self, element: IUIAutomationElement, parent: Option<usize>, depth: usize,
        condition: &IUIAutomationCondition, visited: &mut HashSet<Vec<i32>>, window: focus::Foreground,
    ) -> Result<(), &'static str> {
        if depth > MAX_DEPTH || self.nodes.len() + self.redacted_subtrees >= MAX_NODES {
            return Err("UIA tree limit exceeded");
        }
        if focus::foreground_observed()? != window {
            return Err(ERROR);
        }
        if !safe_branch(&element, self.target.pid) {
            self.redacted_subtrees += 1;
            return Ok(());
        }
        let node = node(&element, parent)?;
        if !visited.insert(node.runtime_id.clone()) || !safe_branch(&element, self.target.pid) {
            return Err(ERROR);
        }
        let index = self.nodes.len();
        self.nodes.push(node);
        let children = unsafe { element.FindAll(TreeScope_Children, condition) }.map_err(|_| ERROR)?;
        let count = unsafe { children.Length() }.map_err(|_| ERROR)?;
        if count < 0 || count as usize > MAX_NODES - self.nodes.len() - self.redacted_subtrees {
            return Err("UIA tree limit exceeded");
        }
        for child in 0..count {
            let child = unsafe { children.GetElement(child) }.map_err(|_| ERROR)?;
            self.walk(child, Some(index), depth + 1, condition, visited, window)?;
        }
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn editable_document_and_text_names_are_not_read() {
        for control in [UIA_EditControlTypeId, UIA_DocumentControlTypeId, UIA_TextControlTypeId] {
            assert!(!name_allowed(control.0));
        }
    }
}
