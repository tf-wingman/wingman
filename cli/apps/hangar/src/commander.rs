//! Reported tokens remain distinct from missing measurements and measured zero.

use crate::directory::Collection;
use anyhow::{Result, bail};
use std::collections::BTreeMap;
use wingman_terminal::operator::{Commander, DrillDown, Metric};

pub fn metric<'a>(view: &'a Commander, code: &str) -> Option<&'a Metric> {
    view.metrics.iter().find(|metric| metric.code == code)
}

pub fn absolute(value: Option<f64>) -> String {
    let Some(value) = value else {
        return "Unknown".into();
    };
    let number = format!("{value:.0}");
    let sign = if number.starts_with('-') { "-" } else { "" };
    let digits = number.trim_start_matches('-');
    let mut output = String::from(sign);
    for (index, digit) in digits.chars().enumerate() {
        if index > 0 && (digits.len() - index).is_multiple_of(3) {
            output.push(',');
        }
        output.push(digit);
    }
    output
}

pub fn coverage(metric: Option<&Metric>) -> String {
    let Some(metric) = metric else {
        return "measurement unavailable".into();
    };
    match (metric.reporting_count, metric.eligible_count) {
        (Some(reporting), Some(eligible)) => {
            format!("{} · {reporting}/{eligible} turns reporting", metric.state)
        }
        _ => format!("{} · coverage unknown", metric.state),
    }
}

pub fn sparkline(view: &Commander) -> String {
    let values = view.daily.iter().map(|day| {
        day.metrics
            .iter()
            .find(|metric| metric.code == "total_tokens")
            .and_then(|metric| metric.value)
    });
    let maximum = values.clone().flatten().fold(0.0, f64::max);
    let bars = ['▁', '▂', '▃', '▄', '▅', '▆', '▇', '█'];
    values
        .map(|value| match value {
            None => '?',
            Some(0.0) => '_',
            Some(value) => bars[((value / maximum.max(1.0) * 7.0).ceil() as usize).min(7)],
        })
        .collect()
}

pub fn details(view: &Commander) -> String {
    let mut text = "Reported tokens · 7 days\n".to_owned();
    for (code, label) in [
        ("input_tokens_7d", "Input"),
        ("output_tokens_7d", "Output"),
        ("total_tokens_7d", "Total"),
    ] {
        let item = metric(view, code);
        text.push_str(&format!(
            "{label}: {} · {}\n",
            absolute(item.and_then(|metric| metric.value)),
            coverage(item)
        ));
    }
    text.push_str("\nDaily tokens (UTC) · input / output / total\n");
    for day in &view.daily {
        text.push_str(&format!("\n{}\n", day.date));
        for (code, label) in [
            ("input_tokens", "Input"),
            ("output_tokens", "Output"),
            ("total_tokens", "Total"),
        ] {
            let item = day.metrics.iter().find(|metric| metric.code == code);
            text.push_str(&format!(
                "{label}: {} · {}\n",
                absolute(item.and_then(|metric| metric.value)),
                coverage(item)
            ));
        }
    }
    text
}

pub fn drilldown(view: &Commander, code: &str) -> Result<(Collection, BTreeMap<String, String>)> {
    let Some(DrillDown { route, query }) =
        metric(view, code).and_then(|metric| metric.drill_down.as_ref())
    else {
        bail!("This measurement has no published drill-down");
    };
    let collection = match route.as_str() {
        "/nodes" => Collection::Nodes,
        "/instances" => Collection::Instances,
        "/conversations" => Collection::Conversations,
        _ => bail!("This drill-down route is not supported by the installed Hangar client"),
    };
    if query.keys().any(|key| {
        !collection
            .filter_fields()
            .iter()
            .any(|(allowed, _)| key == allowed)
    }) {
        bail!("This drill-down filter is not supported by the installed Hangar client");
    }
    Ok((collection, query.clone()))
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn view() -> Commander {
        serde_json::from_value(json!({"as_of": "2026-12-07T08:00:00Z", "metrics": [
            {"code": "agent_count", "value": 32, "unit": "agents", "state": "measured", "drill_down": {"route": "/instances", "query": {"status": "idle"}}},
            {"code": "total_tokens_7d", "value": 1800000, "unit": "tokens", "state": "partial", "reporting_count": 1, "eligible_count": 3, "drill_down": null}],
            "daily": [{"date": "2026-12-01", "metrics": [{"code": "total_tokens", "value": 1800000, "unit": "tokens", "state": "partial", "reporting_count": 1, "eligible_count": 2}]},
            {"date": "2026-12-02", "metrics": [{"code": "total_tokens", "value": null, "unit": "tokens", "state": "missing", "reporting_count": 0, "eligible_count": 1}]},
            {"date": "2026-12-03", "metrics": [{"code": "total_tokens", "value": 0, "unit": "tokens", "state": "measured", "reporting_count": 0, "eligible_count": 0}]}]})).unwrap()
    }

    #[test]
    fn missing_measurements_never_become_measured_zero_or_estimated_totals() {
        let view = view();
        assert_eq!(
            absolute(metric(&view, "total_tokens_7d").unwrap().value),
            "1,800,000"
        );
        assert_eq!(
            coverage(metric(&view, "total_tokens_7d")),
            "partial · 1/3 turns reporting"
        );
        assert_eq!(sparkline(&view), "█?_");
        let details = details(&view);
        assert!(details.contains("Unknown · missing · 0/1 turns reporting"));
        assert!(details.contains("0 · measured · 0/0 turns reporting"));
    }

    #[test]
    fn only_published_local_drilldowns_and_supported_filters_are_activated() {
        let mut view = view();
        let (collection, filters) = drilldown(&view, "agent_count").unwrap();
        assert_eq!(collection, Collection::Instances);
        assert_eq!(filters["status"], "idle");
        assert!(drilldown(&view, "total_tokens_7d").is_err());
        view.metrics[0].drill_down.as_mut().unwrap().route = "https://foreign.example".into();
        assert!(drilldown(&view, "agent_count").is_err());
    }
}
