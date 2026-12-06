use reqwest::Method;
use serde_json::{Value, json};
use wingman_hangar::{
    catalog::{Catalog, Mode, Reply, Snapshot},
    directory::Collection,
    model::Definition,
};
use wingman_terminal::{
    api::{ServiceClient, Versioned},
    profile::Service,
};

fn fixture() -> Value {
    serde_json::from_str(include_str!("fixtures/directory.json")).unwrap()
}
fn source(collection: Collection) -> Definition {
    serde_json::from_value(fixture()[collection.path()]["items"][0].clone()).unwrap()
}
fn client() -> ServiceClient {
    ServiceClient::new("https://hangar.example/api/v1", Service::Hangar, None).unwrap()
}
fn snapshot(current: Option<Definition>) -> Snapshot {
    let value = fixture();
    Snapshot {
        current: current.map(|data| Versioned {
            etag: Some(format!("\"definition-{}\"", data.revision)),
            data,
        }),
        templates: serde_json::from_value(value["templates"].clone()).unwrap(),
        harnesses: serde_json::from_value(value["harnesses"].clone()).unwrap(),
    }
}
fn load(dialog: &mut Catalog, current: Option<Definition>) {
    assert!(dialog.accept(Reply {
        serial: dialog.serial,
        generation: 0,
        result: Ok(snapshot(current))
    }));
}

#[test]
fn cloning_retains_multiline_instructions_and_source_revision_without_privilege_fields() {
    let source = source(Collection::Harnesses);
    let mut dialog =
        Catalog::new(1, Collection::Harnesses, Mode::Clone, Some(source.clone())).unwrap();
    assert!(dialog.request(client()).is_err());
    load(&mut dialog, Some(source.clone()));
    let request = dialog.request(client()).unwrap();
    assert_eq!(request.method, Method::POST);
    assert_eq!(request.path, format!("harnesses/{}/clones", source.id));
    assert_eq!(request.body["source_revision"], source.revision);
    assert_eq!(
        request.body["overrides"]["instructions"],
        source.fields["instructions"]
    );
    assert!(
        request.body["overrides"]["instructions"]
            .as_str()
            .unwrap()
            .contains("\n\t")
    );
    assert_eq!(
        request.body["overrides"]["name"],
        format!("{} copy", source.name)
    );
    assert!(request.body["overrides"].get("origin").is_none());
    assert!(
        request.body["overrides"]
            .get("supported_settings")
            .is_none()
    );
}

#[test]
fn a_conflict_refresh_retains_the_draft_and_shows_the_current_server_version() {
    let mut current = source(Collection::Groups);
    current.origin = "custom".into();
    let mut dialog =
        Catalog::new(2, Collection::Groups, Mode::Edit, Some(current.clone())).unwrap();
    load(&mut dialog, Some(current.clone()));
    dialog.set(0, "My retained name".into());
    current.description = "Unrelated server change".into();
    current.name = "Another edit on server".into();
    current.revision = 2;
    load(&mut dialog, Some(current));
    assert_eq!(dialog.draft["name"], "My retained name");
    assert!(dialog.review().contains("Another edit on server"));
    assert!(dialog.review().contains("My retained name"));
    let request = dialog.request(client()).unwrap();
    assert_eq!(request.etag.as_deref(), Some("\"definition-2\""));
    assert_eq!(request.method, Method::PATCH);
    assert_eq!(request.body["changes"], json!({"name": "My retained name"}));
}

#[test]
fn builtin_definitions_and_live_references_remain_protected() {
    let mut source = source(Collection::Groups);
    assert!(Catalog::new(3, Collection::Groups, Mode::Edit, Some(source.clone())).is_err());
    assert!(Catalog::new(3, Collection::Groups, Mode::Remove, Some(source.clone())).is_err());
    source.origin = "custom".into();
    let mut dialog =
        Catalog::new(3, Collection::Groups, Mode::Remove, Some(source.clone())).unwrap();
    load(&mut dialog, Some(source.clone()));
    assert!(dialog.request(client()).is_err());
    source.live_usage = 0;
    load(&mut dialog, Some(source.clone()));
    let removal = dialog.request(client()).unwrap();
    assert_eq!(removal.method, Method::DELETE);
    assert_eq!(removal.path, format!("groups/{}", source.id));
    assert_eq!(removal.body, json!({"actor": {"kind": "commander"}}));
}

#[test]
fn new_definitions_require_a_template_and_suggestions_follow_connector_and_model() {
    let mut dialog = Catalog::new(4, Collection::Harnesses, Mode::Add, None).unwrap();
    load(&mut dialog, None);
    dialog.set(0, "Independent profile".into());
    dialog.set(4, "openai/gpt-6.1-sol".into());
    dialog.set(5, "medium".into());
    assert!(dialog.request(client()).is_err());
    assert_eq!(dialog.choices(2), ["opencode"]);
    assert_eq!(dialog.choices(4), ["openai/gpt-6.1-sol"]);
    assert_eq!(dialog.choices(5), ["low", "medium"]);
    let id = fixture()["templates"]["items"][0]["id"]
        .as_str()
        .unwrap()
        .to_owned();
    dialog.toggle_template(id.clone());
    let request = dialog.request(client()).unwrap();
    assert_eq!(request.path, "harnesses");
    assert_eq!(
        request.body["definition"]["compatible_template_ids"],
        json!([id])
    );
    dialog.toggle_template(id);
    assert!(dialog.request(client()).is_err());
}

#[test]
fn a_delayed_read_from_a_closed_catalog_cannot_overwrite_another_draft() {
    let mut dialog = Catalog::new(9, Collection::Groups, Mode::Add, None).unwrap();
    assert!(!dialog.accept(Reply {
        serial: 8,
        generation: 0,
        result: Ok(snapshot(None))
    }));
    assert!(!dialog.initialized);
}
