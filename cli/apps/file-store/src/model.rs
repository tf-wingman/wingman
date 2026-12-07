//! Typed catalog records and query encoding shared by terminal views.

use serde::Deserialize;
use std::collections::BTreeMap;

#[derive(Clone, Debug, Deserialize)]
pub struct StoredFile {
    pub hash: String,
    pub display_name: String,
    pub alias_count: u64,
    pub media_type: String,
    pub bytes: u64,
    pub first_stored_at: String,
    pub availability: String,
}

impl StoredFile {
    pub fn available(&self) -> bool {
        self.availability == "available"
    }
}

#[derive(Clone, Debug, Deserialize)]
pub struct Alias {
    pub filename: String,
}

#[derive(Debug, Deserialize)]
pub struct Preview {
    pub kind: String,
    pub state: String,
    pub text: Option<String>,
    pub truncated: bool,
}

pub const FILTER_FIELDS: [(&str, &str); 7] = [
    ("name", "Filename"),
    ("hash_prefix", "Hash prefix"),
    ("media_type", "Media type"),
    ("availability", "Availability: available / unavailable"),
    ("stored_from", "Stored from: UTC date or timestamp"),
    ("stored_until", "Stored before: UTC date or timestamp"),
    (
        "sort",
        "Sort: -first_stored_at / first_stored_at / -bytes / bytes",
    ),
];

#[derive(Clone, Debug, Default)]
pub struct Filters(pub BTreeMap<String, String>);

impl Filters {
    pub fn path(&self, cursor: Option<&str>) -> String {
        let mut query = url::form_urlencoded::Serializer::new(String::new());
        query.append_pair("limit", "50");
        for (key, value) in &self.0 {
            if value.is_empty() {
                continue;
            }
            let value = if key.starts_with("stored_") && value.len() == 10 {
                format!("{value}T00:00:00Z")
            } else {
                value.clone()
            };
            query.append_pair(key, &value);
        }
        if let Some(cursor) = cursor {
            query.append_pair("cursor", cursor);
        }
        format!("files?{}", query.finish())
    }
}

pub fn download_name(name: &str, hash: &str) -> String {
    let basename = name.rsplit(['/', '\\']).next().unwrap_or_default();
    let clean: String = basename.chars().filter(|c| !c.is_control()).collect();
    if clean.is_empty() || clean == "." || clean == ".." {
        hash.to_owned()
    } else {
        clean
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn alias_search_and_opaque_cursor_remain_literal_query_values() {
        let filters = Filters(BTreeMap::from([
            ("name".into(), "a & b+界.txt".into()),
            ("stored_from".into(), "2026-12-01".into()),
        ]));
        let path = filters.path(Some("opaque+/=&"));
        let url = url::Url::parse(&format!("https://example.test/{path}")).unwrap();
        let pairs: BTreeMap<_, _> = url.query_pairs().collect();
        assert_eq!(pairs["name"], "a & b+界.txt");
        assert_eq!(pairs["cursor"], "opaque+/=&");
        assert_eq!(pairs["stored_from"], "2026-12-01T00:00:00Z");
    }

    #[test]
    fn suggested_names_cannot_escape_the_chosen_download_directory() {
        assert_eq!(download_name("../../contract.pdf", "hash"), "contract.pdf");
        assert_eq!(download_name("C:\\docs\\ledger.csv", "hash"), "ledger.csv");
        assert_eq!(download_name("..", "hash"), "hash");
    }
}
