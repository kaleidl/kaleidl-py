//! kaleidl._native — the in-repo PyO3 extension of the `kaleidl`
//! Python distribution.
//!
//! A thin FFI shell over the [`kaleidl`] core crate (the Rust engine,
//! kaleidl/kaleidl-rs, pinned by rev in Cargo.toml): every behavior
//! (profile loading, tree walking, template rendering, sequence
//! evaluation) comes from the core — this module only converts between
//! Python objects and the core's data model, and raises the core's
//! typed errors as `RuntimeError`. The module exposes the same surface
//! the former external kaleidl-native distribution carried, now built
//! by maturin inside the `kaleidl` package itself:
//!
//! - `kaleidl._native.load_profile(path)` / `.load_yaml(source)` /
//!   `.load_lml(source)` → a dict `{"instances": [{"name": ...,
//!   "type": ..., "properties": ...}, ...]}` — the profile instance
//!   data the resolved style carries.
//! - `kaleidl._native.label(profile, tree, labels=None)` → a dict
//!   mapping element id → `{"value":, "reference":, "hierarchical":,
//!   "sequence_value":, "position":, "labeller_id":, "anchor":}`
//!   (nilable fields → None), where the tree is `{"id":, "type":,
//!   "context":, "number":, "target":, "children": [...]}` — an
//!   element's `number` is the explicit number the core consumes
//!   verbatim as its sequence value, and its `target` the id of
//!   another element of the same tree the `%target` placeholders read
//!   the label of. `anchor` is the labeller's rendered anchor pattern
//!   (kaleidl/kaleidl-rs#136), unique per document, or None when the
//!   labeller declares none or the pattern renders empty.
//! - `kaleidl._native.profile_to_lml(profile)` → the canonical LML
//!   document for a profile dict: `instance Name < Type { ... }`
//!   headers, `ref:(Name)` references, quoted strings, integers,
//!   arrays, inline blocks and prose `definition` blocks (the inverse
//!   of `load_lml`).
//! - `kaleidl._native.sequence_value(sequence_name_or_spec, position,
//!   lookup=None)` → the rendered sequence value; a str names a
//!   sequence (resolved through `lookup` — the profile-declared
//!   sequence specs — then the builtin MN 112 registry), a dict is the
//!   spec itself (`{"type":, "properties":}`).
//! - `kaleidl._native.lookup_sequence(name)` → the builtin MN 112
//!   sequence spec dict, or None.
//! - `kaleidl._native.Session(profile, tree, labels=None)` → a stateful
//!   relabel session (kaleidl/kaleidl-rs#91): the document is labeled
//!   once and the labeled tree stays owned by the core, so
//!   `relabel(path, subtree)` re-labels one replaced subtree and
//!   `labels_by_element_id()` reflects the edited document.
//! - `kaleidl._native.version()` → the extension's version string.

use pyo3::exceptions::PyRuntimeError;
use pyo3::prelude::*;
use pyo3::types::{PyAny, PyDict, PyList};
use serde_json::Value as Json;
use std::collections::HashMap;
use std::sync::Mutex;

use kaleidl::{
    builtin_sequence, sequence_value as core_sequence_value, Element, Engine, Instance,
    Label, Profile,
};

fn engine_error(message: impl std::fmt::Display) -> PyErr {
    PyRuntimeError::new_err(format!("kaleidl: {message}"))
}

// serde_json::Value → Python. Properties travel through this so
// profile instance data keeps its shape.
fn json_to_py<'py>(py: Python<'py>, value: &Json) -> PyResult<Bound<'py, PyAny>> {
    Ok(match value {
        Json::Null => py.None().into_bound(py),
        Json::Bool(b) => (*b).into_pyobject(py)?.to_owned().into_any(),
        Json::Number(number) => {
            if let Some(i) = number.as_i64() {
                i.into_pyobject(py)?.into_any()
            } else if let Some(u) = number.as_u64() {
                (u.min(i64::MAX as u64) as i64).into_pyobject(py)?.into_any()
            } else {
                number.as_f64().into_pyobject(py)?.into_any()
            }
        }
        Json::String(s) => s.into_pyobject(py)?.into_any(),
        Json::Array(items) => {
            let mut converted = Vec::with_capacity(items.len());
            for item in items {
                converted.push(json_to_py(py, item)?);
            }
            PyList::new(py, converted)?.into_any()
        }
        Json::Object(map) => {
            let out = PyDict::new(py);
            for (key, item) in map {
                out.set_item(key, json_to_py(py, item)?)?;
            }
            out.into_any()
        }
    })
}

// Python → serde_json::Value, exact types (bool is checked before
// int because bool is an int subclass in Python).
fn py_to_json(value: &Bound<'_, PyAny>) -> PyResult<Json> {
    if value.is_none() {
        return Ok(Json::Null);
    }
    if value.is_instance_of::<pyo3::types::PyBool>() {
        return Ok(Json::Bool(value.extract::<bool>()?));
    }
    if value.is_instance_of::<pyo3::types::PyInt>() {
        let n: i64 = value.extract()?;
        return Ok(Json::Number(n.into()));
    }
    if let Ok(s) = value.extract::<String>() {
        return Ok(Json::String(s));
    }
    if let Ok(list) = value.extract::<Vec<Bound<'_, PyAny>>>() {
        let items = list
            .iter()
            .map(py_to_json)
            .collect::<PyResult<Vec<_>>>()?;
        return Ok(Json::Array(items));
    }
    if let Ok(dict) = value.cast::<PyDict>() {
        let mut map = serde_json::Map::new();
        for (key, item) in dict.iter() {
            let key: String = key.extract()?;
            map.insert(key, py_to_json(&item)?);
        }
        return Ok(Json::Object(map));
    }
    Err(engine_error(
        "value is not representable as JSON profile data",
    ))
}

fn profile_to_py<'py>(py: Python<'py>, profile: &Profile) -> PyResult<Bound<'py, PyDict>> {
    let out = PyDict::new(py);
    let instances = PyList::empty(py);
    for instance in &profile.instances {
        let entry = PyDict::new(py);
        entry.set_item("name", &instance.name)?;
        entry.set_item("type", &instance.instance_type)?;
        entry.set_item("properties", json_to_py(py, &instance.properties)?)?;
        instances.append(entry)?;
    }
    out.set_item("instances", instances)?;
    Ok(out)
}

fn instance_from_py(value: &Bound<'_, PyAny>, what: &str) -> PyResult<Instance> {
    let dict = value
        .cast::<PyDict>()
        .map_err(|_| engine_error(format!("{what} must be a dict")))?;
    let field = |key: &str| -> PyResult<Option<String>> {
        match dict.get_item(key)? {
            Some(item) if !item.is_none() => item.extract::<String>().map(Some),
            _ => Ok(None),
        }
    };
    let instance_type = field("type")?
        .ok_or_else(|| engine_error(format!("{what} requires the \"type\" field")))?;
    let properties = match dict.get_item("properties")? {
        Some(item) if !item.is_none() => py_to_json(&item)?,
        _ => Json::Null,
    };
    Ok(Instance {
        name: field("name")?.unwrap_or_default(),
        instance_type,
        properties,
    })
}

fn profile_from_py(value: &Bound<'_, PyAny>) -> PyResult<Profile> {
    let dict = value
        .cast::<PyDict>()
        .map_err(|_| engine_error("profile must be a dict"))?;
    let instances = dict
        .get_item("instances")?
        .ok_or_else(|| engine_error("profile hash requires the \"instances\" field"))?;
    let list: Vec<Bound<'_, PyAny>> = instances
        .extract()
        .map_err(|_| engine_error("profile \"instances\" must be a list"))?;
    let mut parsed = Vec::with_capacity(list.len());
    for instance in &list {
        parsed.push(instance_from_py(instance, "profile instance")?);
    }
    Ok(Profile { instances: parsed })
}

fn element_from_py(value: &Bound<'_, PyAny>) -> PyResult<Element> {
    let dict = value
        .cast::<PyDict>()
        .map_err(|_| engine_error("tree elements must be dicts"))?;
    let field = |key: &str| -> PyResult<Option<String>> {
        match dict.get_item(key)? {
            Some(item) if !item.is_none() => item.extract::<String>().map(Some),
            _ => Ok(None),
        }
    };
    let children = match dict.get_item("children")? {
        Some(item) if !item.is_none() => {
            let list: Vec<Bound<'_, PyAny>> = item
                .extract()
                .map_err(|_| engine_error("element \"children\" must be a list"))?;
            list.iter()
                .map(element_from_py)
                .collect::<PyResult<Vec<_>>>()?
        }
        _ => Vec::new(),
    };
    Ok(Element {
        id: field("id")?.unwrap_or_default(),
        etype: field("type")?.unwrap_or_default(),
        context: field("context")?,
        definition: field("definition")?,
        number: field("number")?,
        target: field("target")?,
        children,
    })
}

fn label_to_py<'py>(py: Python<'py>, label: &Label) -> PyResult<Bound<'py, PyDict>> {
    let out = PyDict::new(py);
    out.set_item("value", &label.value)?;
    out.set_item("reference", &label.reference)?;
    out.set_item("hierarchical", label.hierarchical.as_deref())?;
    out.set_item("sequence_value", label.sequence_value.as_deref())?;
    out.set_item("position", label.position)?;
    out.set_item("labeller_id", label.labeller_id.as_deref())?;
    out.set_item("anchor", label.anchor.as_deref())?;
    Ok(out)
}

// A sequence spec JSON (`{"type": ..., "properties": ...}` — as
// carried in the profile dict) back into the core's Instance model.
fn sequence_spec_to_instance(spec: &Json) -> PyResult<Instance> {
    let object = spec
        .as_object()
        .ok_or_else(|| engine_error("sequence spec must be a dict"))?;
    let instance_type = object
        .get("type")
        .and_then(Json::as_str)
        .ok_or_else(|| engine_error("sequence spec requires a \"type\""))?;
    Ok(Instance {
        name: object
            .get("name")
            .and_then(Json::as_str)
            .unwrap_or_default()
            .to_string(),
        instance_type: instance_type.to_string(),
        properties: object.get("properties").cloned().unwrap_or(Json::Null),
    })
}

// Resolve a sequence by name: the lookup map (the profile-declared
// sequence specs) first, then the builtin MN 112 registry.
fn resolve_sequence(
    name: &str,
    lookup: Option<&HashMap<String, Json>>,
) -> PyResult<Instance> {
    if let Some(map) = lookup {
        if let Some(spec) = map.get(name) {
            return sequence_spec_to_instance(spec);
        }
    }
    builtin_sequence(name)
        .ok_or_else(|| engine_error(format!("undefined sequence: {name:?}")))
}

fn lookup_map_from_py(lookup: Option<&Bound<'_, PyAny>>) -> PyResult<Option<HashMap<String, Json>>>
{
    let Some(lookup) = lookup else {
        return Ok(None);
    };
    let dict = lookup
        .cast::<PyDict>()
        .map_err(|_| engine_error("lookup must be a dict"))?;
    let mut map = HashMap::new();
    for (key, value) in dict.iter() {
        let key: String = key.extract()?;
        map.insert(key, py_to_json(&value)?);
    }
    Ok(Some(map))
}

#[pyfunction]
pub fn load_profile(py: Python<'_>, path: String) -> PyResult<Bound<'_, PyDict>> {
    let profile = kaleidl::load_profile(&path).map_err(engine_error)?;
    profile_to_py(py, &profile)
}

#[pyfunction]
pub fn load_yaml(py: Python<'_>, source: String) -> PyResult<Bound<'_, PyDict>> {
    let profile = kaleidl::load_yaml(&source).map_err(engine_error)?;
    profile_to_py(py, &profile)
}

#[pyfunction]
pub fn load_lml(py: Python<'_>, source: String) -> PyResult<Bound<'_, PyDict>> {
    let profile = kaleidl::load_lml(&source).map_err(engine_error)?;
    profile_to_py(py, &profile)
}

#[pyfunction]
pub fn profile_to_lml(profile: &Bound<'_, PyAny>) -> PyResult<String> {
    let profile = profile_from_py(profile)?;
    kaleidl::profile_to_lml(&profile).map_err(engine_error)
}

// The optional host label catalog: a str → str dict.
fn labels_map_from_py(labels: Option<&Bound<'_, PyAny>>) -> PyResult<HashMap<String, String>> {
    match labels {
        None => Ok(HashMap::new()),
        Some(dict) => dict
            .cast::<PyDict>()
            .map_err(|_| engine_error("labels must be a dict"))?
            .extract()
            .map_err(|_| engine_error("labels must map str to str")),
    }
}

// Element id → label dict for a core labels map.
fn labels_map_to_py<'py>(
    py: Python<'py>,
    labels: &HashMap<String, Label>,
) -> PyResult<Bound<'py, PyDict>> {
    let out = PyDict::new(py);
    for (id, label) in labels {
        out.set_item(id, label_to_py(py, label)?)?;
    }
    Ok(out)
}

#[pyfunction]
#[pyo3(signature = (profile, tree, labels = None))]
pub fn label<'py>(
    py: Python<'py>,
    profile: &Bound<'py, PyAny>,
    tree: &Bound<'py, PyAny>,
    labels: Option<&Bound<'py, PyAny>>,
) -> PyResult<Bound<'py, PyDict>> {
    let profile = profile_from_py(profile)?;
    let tree = element_from_py(tree)?;
    let labels_map = labels_map_from_py(labels)?;
    let mut engine = Engine::new(profile, labels_map).map_err(engine_error)?;
    engine.label(&tree).map_err(engine_error)?;
    labels_map_to_py(py, engine.result().labels_by_element_id())
}

/// The stateful relabel session (kaleidl/kaleidl-rs#91): the core's
/// `Session` — an engine plus the tree it labeled, kept alive — so a
/// caller relabels a replaced subtree without re-walking the document.
#[pyclass(module = "kaleidl._native")]
struct Session {
    // A pyclass must be Sync; the engine runs under the lock.
    inner: Mutex<kaleidl::Session>,
}

#[pymethods]
impl Session {
    /// Labels `tree` with `profile` (and the optional host label
    /// catalog); `relabel` then edits that labeling.
    #[new]
    #[pyo3(signature = (profile, tree, labels = None))]
    fn new(
        profile: &Bound<'_, PyAny>,
        tree: &Bound<'_, PyAny>,
        labels: Option<&Bound<'_, PyAny>>,
    ) -> PyResult<Self> {
        let profile = profile_from_py(profile)?;
        let tree = element_from_py(tree)?;
        let labels_map = labels_map_from_py(labels)?;
        let session =
            kaleidl::Session::label(profile, labels_map, tree).map_err(engine_error)?;
        Ok(Session {
            inner: Mutex::new(session),
        })
    }

    /// Relabels the subtree at `path` (a child-index path from the tree
    /// root) with `subtree`; the result is the same as a full `label`
    /// of the edited tree.
    fn relabel(&mut self, path: Vec<usize>, subtree: &Bound<'_, PyAny>) -> PyResult<()> {
        let subtree = element_from_py(subtree)?;
        self.inner
            .lock()
            .map_err(|_| engine_error("relabel session poisoned"))?
            .relabel(&path, subtree)
            .map_err(engine_error)
    }

    /// Element id → label dict for the document as last labeled or
    /// relabeled.
    fn labels_by_element_id<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyDict>> {
        let inner = self
            .inner
            .lock()
            .map_err(|_| engine_error("relabel session poisoned"))?;
        labels_map_to_py(py, inner.result().labels_by_element_id())
    }
}

#[pyfunction]
#[pyo3(signature = (sequence, position, lookup = None))]
pub fn sequence_value(
    sequence: &Bound<'_, PyAny>,
    position: usize,
    lookup: Option<&Bound<'_, PyAny>>,
) -> PyResult<String> {
    let lookup_map = lookup_map_from_py(lookup)?;
    let instance = if let Ok(name) = sequence.extract::<String>() {
        resolve_sequence(&name, lookup_map.as_ref())?
    } else {
        let spec = py_to_json(sequence)?;
        sequence_spec_to_instance(&spec)?
    };
    let lookup_fn = |name: &str| -> Option<Instance> {
        lookup_map
            .as_ref()
            .and_then(|map| map.get(name))
            .and_then(|spec| sequence_spec_to_instance(spec).ok())
            .or_else(|| builtin_sequence(name))
    };
    core_sequence_value(&instance, position, Some(&lookup_fn)).map_err(engine_error)
}

#[pyfunction]
pub fn lookup_sequence(py: Python<'_>, name: String) -> PyResult<Option<Bound<'_, PyDict>>> {
    match builtin_sequence(&name) {
        None => Ok(None),
        Some(instance) => {
            let out = PyDict::new(py);
            out.set_item("name", &instance.name)?;
            out.set_item("type", &instance.instance_type)?;
            out.set_item("properties", json_to_py(py, &instance.properties)?)?;
            Ok(Some(out))
        }
    }
}

#[pyfunction]
pub fn version() -> &'static str {
    env!("CARGO_PKG_VERSION")
}

#[pymodule]
fn _native(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(load_profile, m)?)?;
    m.add_function(wrap_pyfunction!(load_yaml, m)?)?;
    m.add_function(wrap_pyfunction!(load_lml, m)?)?;
    m.add_function(wrap_pyfunction!(profile_to_lml, m)?)?;
    m.add_function(wrap_pyfunction!(label, m)?)?;
    m.add_function(wrap_pyfunction!(sequence_value, m)?)?;
    m.add_function(wrap_pyfunction!(lookup_sequence, m)?)?;
    m.add_function(wrap_pyfunction!(version, m)?)?;
    m.add_class::<Session>()?;
    Ok(())
}
