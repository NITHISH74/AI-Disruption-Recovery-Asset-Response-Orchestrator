use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use pyo3::types::{PyDict, PyList, PySet, PyString};
use std::collections::BTreeMap;

type Service = (f64, f64, u32, usize, usize, usize, bool, bool);
type Pool = (usize, usize, bool);
type Booking = (usize, Option<usize>);

#[pyclass]
struct SeatAllocator {
    services: Vec<Service>,
    routes: Vec<Vec<usize>>,
}

#[pymethods]
impl SeatAllocator {
    #[new]
    fn new(services: Vec<Service>, routes: Vec<Vec<usize>>) -> PyResult<Self> {
        if routes.iter().flatten().any(|&id| id >= services.len()) {
            return Err(PyValueError::new_err("Unknown route service"));
        }
        Ok(Self { services, routes })
    }

    #[allow(clippy::too_many_arguments)]
    fn allocate(
        &self,
        py: Python<'_>,
        bookings: Vec<Booking>,
        pools: Vec<Vec<Pool>>,
        canceled: Vec<bool>,
        delays: Vec<f64>,
        cursor_count: usize,
        max_wait: f64,
        transfer: f64,
        minimum_connection: f64,
        fastest: bool,
    ) -> PyResult<Vec<(usize, usize)>> {
        let count = self.services.len();
        if pools.len() != count || canceled.len() != count || delays.len() != count
            || pools.iter().flatten().any(|&(route, cursor, _)| {
                route >= self.routes.len() || cursor >= cursor_count
            })
            || bookings.iter().any(|&(source, onward)| {
                source >= count || onward.is_some_and(|id| id >= count)
            })
        {
            return Err(PyValueError::new_err("Invalid seat allocation input"));
        }
        Ok(py.allow_threads(|| {
            let mut seats: Vec<_> = self.services.iter().map(|service| service.2).collect();
            let mut cursors = vec![0; cursor_count];
            let mut assignments = Vec::new();
            let connects = |target: usize, onward: usize| {
                let (_, arrival, _, _, destination, mode, unknown_arrival, _) = self.services[target];
                let (departure, _, _, origin, _, next_mode, _, closed) = self.services[onward];
                let buffer = if mode != next_mode { minimum_connection.max(transfer) } else { minimum_connection };
                !unknown_arrival && !closed && !canceled[onward] && target != onward
                    && destination == origin && arrival + buffer <= departure + delays[onward]
            };

            for (index, (source, onward)) in bookings.into_iter().enumerate() {
                if !canceled[source] {
                    continue;
                }
                let mut selected: Option<usize> = None;
                for &(route, cursor, cross_mode) in &pools[source] {
                    while self.routes[route].get(cursors[cursor]).is_some_and(|&id| seats[id] == 0) {
                        cursors[cursor] += 1;
                    }
                    for &target in &self.routes[route][cursors[cursor]..] {
                        let wait = self.services[target].0 - self.services[source].0;
                        if wait > 0.0 && wait <= max_wait && (!cross_mode || wait >= transfer) && seats[target] > 0 {
                            if let Some(previous) = selected {
                                let earlier = fastest && self.services[target].1 < self.services[previous].1;
                                let prefer = match onward {
                                    Some(next) if connects(previous, next) != connects(target, next) => connects(target, next),
                                    _ => earlier,
                                };
                                if prefer {
                                    selected = Some(target);
                                }
                            } else {
                                selected = Some(target);
                            }
                            break;
                        }
                    }
                }
                if let Some(target) = selected {
                    seats[target] -= 1;
                    assignments.push((index, target));
                }
            }
            assignments
        }))
    }
}

type RouteRow = (String, f64, f64, bool, String, String, String);

/// Group eligible services and order each route by timetable reliability and arrival.
#[pyfunction]
fn index_routes(py: Python<'_>, rows: Vec<RouteRow>) -> BTreeMap<(String, String, String), Vec<String>> {
    py.allow_threads(|| {
        let mut groups = BTreeMap::<_, Vec<_>>::new();
        for (id, departure, arrival, unknown, origin, destination, mode) in rows {
            groups.entry((origin, destination, mode)).or_default()
                .push((unknown, arrival, departure, id));
        }
        groups.into_iter().map(|(route, mut services)| {
            services.sort_by(|a, b| a.0.cmp(&b.0)
                .then(a.1.total_cmp(&b.1)).then(a.2.total_cmp(&b.2))
                .then(a.3.cmp(&b.3)));
            (route, services.into_iter().map(|service| service.3).collect())
        }).collect()
    })
}

/// Preserve Python booking order and references. Parse timestamps only for relevant links.
#[pyfunction]
fn scan_cascade<'py>(
    py: Python<'py>,
    passengers: &Bound<'py, PyList>,
    affected_ids: &Bound<'py, PySet>,
    services: &Bound<'py, PyDict>,
    delays: &Bound<'py, PyDict>,
    transfer: f64,
    instant: &Bound<'py, PyAny>,
) -> PyResult<(Bound<'py, PyList>, Bound<'py, PyList>, usize)> {
    let affected = PyList::empty(py);
    let inbound = PyList::empty(py);
    let mut missed = 0;
    let status = PyString::intern(py, "status");
    let source_key = PyString::intern(py, "vehicle_id");
    let connection_key = PyString::intern(py, "connecting_vehicle_id");
    let canceled = PyString::intern(py, "canceled");
    for passenger in passengers.iter() {
        let row = passenger.downcast::<PyDict>()?;
        if let Some(value) = row.get_item(&status)? {
            if value.eq(&canceled)? { continue; }
        }
        let source = passenger.get_item(&source_key)?;
        let source_affected = affected_ids.contains(&source)?;
        if source_affected { affected.append(&passenger)?; }
        let Some(connection) = row.get_item(&connection_key)? else { continue };
        if !connection.is_truthy()? || (!source_affected && !affected_ids.contains(&connection)?) {
            continue;
        }
        let origin = services.get_item(&source)?;
        if !source_affected && origin.is_some() {
            inbound.append((&source, &connection))?;
        }
        let (Some(origin), Some(onward)) = (origin, services.get_item(&connection)?) else {
            missed += 1;
            continue;
        };
        let arrival = origin.downcast::<PyDict>()?.get_item("arrival")?;
        let closed = onward.downcast::<PyDict>()?.get_item(&status)?
            .map(|value| value.eq(&canceled)).transpose()?.unwrap_or(false);
        if closed || !arrival.as_ref().map(|value| value.is_truthy()).transpose()?.unwrap_or(false) {
            missed += 1;
            continue;
        }
        let delay = |key: &Bound<'py, PyAny>| -> PyResult<f64> {
            Ok(delays.get_item(key)?.map(|value| value.extract()).transpose()?.unwrap_or(0.0))
        };
        let arrival: f64 = instant.call1((arrival.unwrap(),))?.extract()?;
        if origin.get_item("destination")?.ne(onward.get_item("origin")?)? {
            missed += 1;
        } else {
            let departure: f64 = instant.call1((onward.get_item("departure")?,))?.extract()?;
            if arrival + delay(&source)? + transfer > departure + delay(&connection)? {
                missed += 1;
            }
        }
    }
    Ok((affected, inbound, missed))
}

#[pyfunction]
fn rank_passengers(py: Python<'_>, rows: Vec<(String, String, bool, bool)>)
    -> Vec<(usize, i32)> {
    py.allow_threads(|| {
        let mut ranked: Vec<_> = rows.into_iter().enumerate().map(|(index, (id, tier, tight, support))| {
            let base = match tier.as_str() { "medic" => 100, "gold" => 80, "silver" => 60, _ => 40 };
            (index, id, base + 20 * tight as i32 + 10 * support as i32)
        }).collect();
        ranked.sort_unstable_by(|a,b| b.2.cmp(&a.2).then(a.1.cmp(&b.1)).then(a.0.cmp(&b.0)));
        ranked.into_iter().map(|(index, _, score)| (index, score)).collect()
    })
}

type MetricBooking = (usize, Option<usize>, bool, f64, f64);
type Metrics = (Vec<usize>, usize, usize, usize, usize, usize, f64, f64, f64);

#[pyfunction]
#[allow(clippy::too_many_arguments)]
fn measure_option(
    py: Python<'_>, services: Vec<Service>, bookings: Vec<MetricBooking>,
    assignments: Vec<Option<usize>>, canceled: Vec<bool>, delays: Vec<f64>,
    inbound: Vec<(Option<usize>, Option<usize>)>, minimum: f64, transfer: f64,
) -> PyResult<Metrics> {
    let size = services.len();
    if size != canceled.len() || size != delays.len() || bookings.len() != assignments.len()
        || bookings.iter().any(|b| b.0 >= size || b.1.is_some_and(|i| i > size))
        || assignments.iter().flatten().any(|&i| i >= size)
        || inbound.iter().any(|&(a,b)| [a,b].into_iter().flatten().any(|i| i >= size))
    {
        return Err(PyValueError::new_err("Invalid option metrics input"));
    }
    Ok(py.allow_threads(|| {
        let connects = |target: usize, arrival: f64, next: usize| {
            let (_, _, _, _, destination, mode, unknown, _) = services[target];
            let (departure, _, _, origin, _, next_mode, _, closed) = services[next];
            let buffer = if mode != next_mode { minimum.max(transfer) } else { minimum };
            !unknown && !closed && !canceled[next] && target != next && destination == origin
                && arrival + buffer <= departure + delays[next]
        };
        let mut counts = vec![0; size];
        let (mut switches, mut missed, mut priority_missed, mut unassigned, mut seated) = (0,0,0,0,0);
        let (mut hours, mut weighted, mut compensation) = (0.0,0.0,0.0);
        for ((source, next, priority, fare, weight), assigned) in bookings.into_iter().zip(assignments) {
            let target = if canceled[source] {
                counts[source] += 1;
                compensation += fare * if assigned.is_some() { 0.1 } else { 1.0 };
                if let Some(index) = assigned {
                    switches += usize::from(services[source].5 != services[index].5);
                    seated += usize::from(priority);
                } else {
                    unassigned += usize::from(priority);
                }
                assigned
            } else {
                Some(source)
            };
            if let Some(index) = target {
                let arrival = services[index].1 + delays[index];
                let delay = (arrival - services[source].1).max(0.0) / 3600.0;
                hours += delay;
                weighted += delay * weight;
            }
            if let Some(next) = next {
                if next == size || !target.is_some_and(|index| connects(index, services[index].1 + delays[index], next)) {
                    missed += 1;
                    priority_missed += usize::from(priority);
                }
            }
        }
        for (source, next) in inbound {
            if !matches!((source, next), (Some(a), Some(b)) if connects(a, services[a].1 + delays[a], b)) {
                missed += 1;
            }
        }
        (counts, switches, missed, priority_missed, unassigned, seated, hours, weighted, compensation)
    }))
}

#[pyfunction]
#[pyo3(signature = (affected, crew_driven, forced, reliable))]
fn recovery_candidates(
    affected: Vec<String>, crew_driven: Vec<String>, forced: Option<String>, reliable: bool,
) -> Vec<(Vec<String>, bool)> {
    let half = (affected.len() / 2).max(1).min(affected.len());
    let groups = if let Some(service) = forced {
        vec![vec![service]]
    } else {
        vec![crew_driven, affected.iter().take(1).cloned().collect(),
             affected[..half].to_vec(), affected]
    };
    let mut unique = Vec::new();
    for group in groups {
        if !group.is_empty() && !unique.contains(&group) {
            unique.push(group);
        }
    }
    if unique.is_empty() {
        unique.push(Vec::new());
    }
    let mut choices = Vec::new();
    for group in unique {
        if reliable {
            choices.push((group.clone(), false));
            choices.push((group, true));
        } else {
            choices.push((group, false));
        }
    }
    choices
}

#[pymodule]
fn _syncria_native(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add_class::<SeatAllocator>()?;
    module.add_function(wrap_pyfunction!(scan_cascade, module)?)?;
    module.add_function(wrap_pyfunction!(index_routes, module)?)?;
    module.add_function(wrap_pyfunction!(rank_passengers, module)?)?;
    module.add_function(wrap_pyfunction!(measure_option, module)?)?;
    module.add_function(wrap_pyfunction!(recovery_candidates, module)?)
}
