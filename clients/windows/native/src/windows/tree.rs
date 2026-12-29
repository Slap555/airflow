use std::collections::{HashMap, HashSet, VecDeque};

use serde::Serialize;
use ::windows::Win32::UI::Accessibility::{
    IUIAutomationElement, TreeScope_Children, UIA_DocumentControlTypeId, UIA_EditControlTypeId,
    UIA_TextControlTypeId, UIA_IsEnabledPropertyId, UIA_IsOffscreenPropertyId,
    UIA_IsKeyboardFocusablePropertyId, UIA_PROPERTY_ID,
};
use ::windows::Win32::System::Variant::VT_BOOL;

use crate::policy::Target;
use super::{focus, read_session::Session, read_error::{Failure, Read}};

const MAX_NODES: usize = 2048;
const MAX_DEPTH: usize = 32;
const MAX_NAME: usize = 512;
const MAX_WARNINGS: usize = 32;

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
    #[serde(skip)]
    handles: HashMap<Vec<i32>, IUIAutomationElement>,
}

struct Pending {
    element: IUIAutomationElement,
    index: usize,
    depth: usize,
}

fn name_allowed(control_type: i32) -> bool {
    ![UIA_EditControlTypeId.0, UIA_DocumentControlTypeId.0, UIA_TextControlTypeId.0].contains(&control_type)
}

fn cached_bool(element: &IUIAutomationElement, property: UIA_PROPERTY_ID, default: bool) -> bool {
    unsafe { element.GetCachedPropertyValueEx(property, true) }.ok()
        .filter(|value| value.vt() == VT_BOOL)
        .and_then(|value| bool::try_from(&value).ok()).unwrap_or(default)
}

fn node(session: &Session, element: &IUIAutomationElement, parent: Option<usize>,
        warnings: &mut Vec<Failure>, depth: usize, position: usize) -> Read<Node> {
    let pid = session.verify_element(element)?;
    let identity = focus::runtime_id(element).map_err(|reason| Failure::new("node_runtime_id", reason))?;
    let control_type = unsafe { element.CurrentControlType() }.map_err(|error| Failure::com("node_control_type", error))?.0;
    if control_type <= 0 {
        return Err(Failure::new("node_control_type", "control_type_unknown"));
    }
    let cached = match unsafe { element.BuildUpdatedCache(&session.cache) } {
        Ok(cached) => Some(cached),
        Err(error) => {
            warn(warnings, Failure::com("node_metadata_cache", error).at(depth, position));
            None
        }
    };
    // Security and role are current, never taken from a stale cache.
    let name = if name_allowed(control_type) {
        session.verify_element(element)?;
        match unsafe { element.CurrentName() } {
            Ok(value) => Some(value.to_string().chars().take(MAX_NAME).collect()),
            Err(error) => {
                warn(warnings, Failure::com("node_name", error).at(depth, position));
                None
            }
        }
    } else {
        None
    };
    let bounds_physical = cached.as_ref().and_then(|cached| unsafe { cached.CachedBoundingRectangle() }.ok())
        .filter(|rect| rect.left < rect.right && rect.top < rect.bottom)
        .map(|rect| [rect.left, rect.top, rect.right, rect.bottom]);
    if session.verify_element(element)? != pid
        || focus::runtime_id(element).map_err(|reason| Failure::new("node_recheck_id", reason))? != identity
        || unsafe { element.CurrentControlType() }.map_err(|error| Failure::com("node_recheck_role", error))?.0 != control_type
    {
        return Err(Failure::new("node_recheck", "element_identity_changed"));
    }
    Ok(Node { parent, runtime_id: identity, control_type, name, bounds_physical,
        enabled: cached.as_ref().is_some_and(|cached| cached_bool(cached, UIA_IsEnabledPropertyId, false)),
        focusable: cached.as_ref().is_some_and(|cached| cached_bool(cached, UIA_IsKeyboardFocusablePropertyId, false)),
        offscreen: cached.as_ref().is_none_or(|cached| cached_bool(cached, UIA_IsOffscreenPropertyId, true)) })
}

fn warn(warnings: &mut Vec<Failure>, failure: Failure) {
    if warnings.len() < MAX_WARNINGS {
        warnings.push(failure);
    }
}

impl Tree {
    pub(super) fn element(&self, runtime_id: &[i32]) -> Option<&IUIAutomationElement> {
        self.nodes.iter().any(|node| node.runtime_id == runtime_id)
            .then(|| self.handles.get(runtime_id)).flatten()
    }

    fn has_room(&self) -> bool {
        self.nodes.len() + self.redacted_subtrees < MAX_NODES
    }

    fn omit(&mut self, warnings: &mut Vec<Failure>, failure: Failure) {
        if self.has_room() {
            self.redacted_subtrees += 1;
        }
        warn(warnings, failure);
    }

    fn append(&mut self, node: Node, element: IUIAutomationElement, depth: usize,
              seen: &mut HashMap<Vec<i32>, usize>, pending: &mut VecDeque<Pending>) {
        let index = self.nodes.len();
        seen.insert(node.runtime_id.clone(), index);
        self.handles.insert(node.runtime_id.clone(), element.clone());
        self.nodes.push(node);
        pending.push_back(Pending { element, index, depth });
    }

    fn children(&mut self, session: &Session, parent: Pending, seen: &mut HashMap<Vec<i32>, usize>,
                pending: &mut VecDeque<Pending>, warnings: &mut Vec<Failure>,
                focus_path_count: usize, removed: &mut HashSet<usize>, root: &IUIAutomationElement) -> Read<()> {
        session.scope.verify_current()?;
        if parent.depth == MAX_DEPTH {
            self.omit(warnings, Failure::new("tree_depth", "depth_limit").at(parent.depth, parent.index));
            return Ok(());
        }
        if let Err(failure) = session.verify_branch(&parent.element, root) {
            let failure = failure.at(parent.depth, parent.index);
            if failure.reason == "operation_budget_exhausted" {
                self.omit(warnings, failure);
                return Ok(());
            }
            if parent.index < focus_path_count {
                return Err(failure);
            }
            removed.insert(parent.index);
            self.omit(warnings, failure);
            return Ok(());
        }
        let condition = unsafe { session.automation.CreateTrueCondition() }
            .map_err(|error| Failure::com("children_condition", error))?;
        let children = match unsafe { parent.element.FindAll(TreeScope_Children, &condition) } {
            Ok(children) => children,
            Err(error) => {
                self.omit(warnings, Failure::com("enumerate_children", error).at(parent.depth, parent.index));
                return Ok(());
            }
        };
        let count = match unsafe { children.Length() } {
            Ok(count) if count >= 0 => count,
            _ => {
                self.omit(warnings, Failure::new("children_count", "invalid_children_count").at(parent.depth, parent.index));
                return Ok(());
            }
        };
        let depth = parent.depth + 1;
        for child_index in 0..count {
            if !self.has_room() || !session.has_budget() {
                self.omit(warnings, Failure::new("tree_budget", "scan_limit").at(depth, parent.index));
                break;
            }
            let read = (|| -> Read<Option<(Node, IUIAutomationElement)>> {
                let element = unsafe { children.GetElement(child_index) }.map_err(|error| Failure::com("child_element", error))?;
                let actual_parent = unsafe { session.walker.GetParentElement(&element) }
                    .map_err(|error| Failure::com("child_parent", error))?;
                if !session.equal(&actual_parent, &parent.element)? {
                    return Err(Failure::new("child_parent", "parent_changed"));
                }
                let identity = focus::runtime_id(&element).map_err(|reason| Failure::new("child_runtime_id", reason))?;
                if let Some(index) = seen.get(&identity) {
                    return if self.nodes[*index].parent == Some(parent.index) { Ok(None) }
                        else { Err(Failure::new("child_runtime_id", "duplicate_identity")) };
                }
                let node = node(session, &element, Some(parent.index), warnings, depth, self.nodes.len())?;
                let actual_parent = unsafe { session.walker.GetParentElement(&element) }
                    .map_err(|error| Failure::com("child_parent_recheck", error))?;
                if !session.equal(&actual_parent, &parent.element)? {
                    return Err(Failure::new("child_parent_recheck", "parent_changed"));
                }
                Ok(Some((node, element)))
            })();
            match read {
                Ok(Some((node, element))) => {
                    if seen.contains_key(&node.runtime_id) {
                        self.omit(warnings, Failure::new("child_runtime_id", "duplicate_identity").at(depth, parent.index));
                    } else {
                        self.append(node, element, depth, seen, pending);
                    }
                }
                Ok(None) => {}
                Err(failure) => self.omit(warnings, failure.at(depth, parent.index).child(child_index as usize)),
            }
        }
        Ok(())
    }
}

fn prune(nodes: Vec<Node>, removed: &HashSet<usize>) -> Vec<Node> {
    let mut indices: Vec<Option<usize>> = Vec::with_capacity(nodes.len());
    let mut kept = Vec::new();
    for (index, mut node) in nodes.into_iter().enumerate() {
        if removed.contains(&index) || node.parent.is_some_and(|parent| indices[parent].is_none()) {
            indices.push(None);
            continue;
        }
        node.parent = node.parent.and_then(|parent| indices[parent]);
        indices.push(Some(kept.len()));
        kept.push(node);
    }
    kept
}

pub(super) fn read(session: &Session, warnings: &mut Vec<Failure>) -> Read<Tree> {
    let (focused, path) = session.focused_path()?;
    let mut tree = Tree { target: focused.target, nodes: Vec::new(), redacted_subtrees: 0,
        handles: HashMap::new() };
    let mut seen = HashMap::new();
    let mut pending = VecDeque::new();
    // Preserve the verified focus path even when large sibling branches exhaust the budget.
    let root = path.first().ok_or_else(|| Failure::new("focus_path", "root_missing"))?.clone();
    for (depth, element) in path.into_iter().enumerate() {
        let parent = depth.checked_sub(1);
        let node = node(session, &element, parent, warnings, depth, depth).map_err(|failure| failure.at(depth, depth))?;
        if seen.contains_key(&node.runtime_id) {
            return Err(Failure::new("focus_path", "duplicate_identity").at(depth, depth));
        }
        tree.append(node, element, depth, &mut seen, &mut pending);
    }
    let focus_path_count = tree.nodes.len();
    let mut removed = HashSet::new();
    while let Some(parent) = pending.pop_front() {
        if !tree.has_room() || !session.has_budget() {
            tree.omit(warnings, Failure::new("tree_budget", "scan_limit").at(parent.depth, parent.index));
            break;
        }
        tree.children(session, parent, &mut seen, &mut pending, warnings, focus_path_count, &mut removed, &root)?;
    }
    tree.nodes = prune(tree.nodes, &removed);
    if !tree.nodes.iter().any(|node| node.runtime_id == tree.target.runtime_id) {
        return Err(Failure::new("focus_path", "focused_node_missing"));
    }
    session.verify_focus(&tree.target, &tree.nodes[0].runtime_id)?;
    Ok(tree)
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

    #[test]
    fn a_failed_branch_drops_its_descendants_but_keeps_and_reindexes_siblings() {
        fn fake(id: i32, parent: Option<usize>) -> Node {
            Node { parent, runtime_id: vec![id], control_type: 50000, name: None,
                bounds_physical: None, enabled: false, focusable: false, offscreen: true }
        }
        let nodes = vec![fake(1, None), fake(2, Some(0)), fake(3, Some(0)),
            fake(4, Some(1)), fake(5, Some(2))];
        let kept = prune(nodes, &HashSet::from([1]));
        assert_eq!(kept.iter().map(|node| (node.runtime_id[0], node.parent)).collect::<Vec<_>>(),
            vec![(1, None), (3, Some(0)), (5, Some(1))]);
    }

    #[test]
    fn branch_failures_are_counted_and_reports_bounded() {
        let mut tree = Tree { target: Target { hwnd: 1, focus_hwnd: 2, pid: 3, runtime_id: vec![4] },
            nodes: Vec::new(), redacted_subtrees: 0, handles: HashMap::new() };
        let mut warnings = Vec::new();
        for _ in 0..100 {
            tree.omit(&mut warnings, Failure::new("node_name", "provider_call_failed"));
        }
        assert_eq!(tree.redacted_subtrees, 100);
        assert_eq!(warnings.len(), MAX_WARNINGS);
        for _ in 0..MAX_NODES {
            tree.omit(&mut warnings, Failure::new("tree_budget", "scan_limit"));
        }
        assert!(!tree.has_room());
        assert_eq!(tree.redacted_subtrees, MAX_NODES);
    }
}
