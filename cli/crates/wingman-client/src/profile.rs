//! Local connection preferences with atomic, serialized profile updates.

use anyhow::{Context, Result};
use serde::{Deserialize, Serialize};
use std::collections::BTreeMap;
use std::fs::{self, File, OpenOptions};
use std::io::Write;
use std::path::{Path, PathBuf};
use toml_edit::{DocumentMut, value};

#[derive(Clone, Copy, Debug, Deserialize, Eq, PartialEq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum Service {
    Hangar,
    Formation,
    FileStore,
}

impl Service {
    pub fn code(self) -> &'static str {
        match self {
            Self::Hangar => "hangar",
            Self::Formation => "formation",
            Self::FileStore => "file_store",
        }
    }

    pub fn environment_key(self) -> &'static str {
        match self {
            Self::Hangar => "WINGMAN_HANGAR_URL",
            Self::Formation => "WINGMAN_FORMATION_URL",
            Self::FileStore => "WINGMAN_FILE_STORE_URL",
        }
    }
}

#[derive(Clone, Debug, Deserialize, Serialize)]
#[serde(default)]
pub struct ConnectionSettings {
    pub url: Option<String>,
    pub ca_file: Option<PathBuf>,
    pub theme: String,
    pub mouse: bool,
    pub motion: bool,
}

impl Default for ConnectionSettings {
    fn default() -> Self {
        Self {
            url: None,
            ca_file: None,
            theme: "material-dark".into(),
            mouse: true,
            motion: true,
        }
    }
}

#[derive(Default, Deserialize)]
struct ClientConfig {
    #[serde(default)]
    profiles: BTreeMap<String, BTreeMap<String, ConnectionSettings>>,
}

pub fn default_path() -> Result<PathBuf> {
    Ok(dirs::config_dir()
        .context("Cannot determine the user's configuration directory")?
        .join("wingman/clients.toml"))
}

pub fn resolve_endpoint(
    explicit: Option<&str>,
    environment: Option<&str>,
    saved: Option<&str>,
) -> Option<String> {
    explicit.or(environment).or(saved).map(str::to_owned)
}

pub fn load(path: &Path, profile: &str, service: Service) -> Result<ConnectionSettings> {
    let text = match fs::read_to_string(path) {
        Ok(text) => text,
        Err(error) if error.kind() == std::io::ErrorKind::NotFound => return Ok(Default::default()),
        Err(error) => return Err(error).context("Read local connection profiles"),
    };
    let mut config: ClientConfig =
        toml_edit::de::from_str(&text).context("Invalid connection profile TOML")?;
    Ok(config
        .profiles
        .get_mut(profile)
        .and_then(|services| services.remove(service.code()))
        .unwrap_or_default())
}

pub fn save(
    path: &Path,
    profile: &str,
    service: Service,
    settings: &ConnectionSettings,
) -> Result<()> {
    let directory = path
        .parent()
        .filter(|parent| !parent.as_os_str().is_empty())
        .unwrap_or(Path::new("."));
    fs::create_dir_all(directory).context("Create local client configuration directory")?;
    let lock_path = path.with_extension("toml.lock");
    let lock = OpenOptions::new()
        .read(true)
        .write(true)
        .create(true)
        .truncate(false)
        .open(lock_path)
        .context("Open connection profile lock")?;
    lock.lock().context("Lock connection profiles")?;
    let source = match fs::read_to_string(path) {
        Ok(text) => text,
        Err(error) if error.kind() == std::io::ErrorKind::NotFound => String::new(),
        Err(error) => return Err(error).context("Read connection profile before saving"),
    };
    let mut document: DocumentMut = source.parse().context("Invalid connection profile TOML")?;
    let _: ClientConfig = toml_edit::de::from_str(&source)
        .context("Connection profiles have an invalid structure")?;
    let target = &mut document["profiles"][profile][service.code()];
    if target.is_none() {
        *target = toml_edit::Item::Table(toml_edit::Table::new());
    }
    let table = target
        .as_table_like_mut()
        .context("Service profile must be a TOML table")?;
    table.insert("theme", value(&settings.theme));
    table.insert("mouse", value(settings.mouse));
    table.insert("motion", value(settings.motion));
    if let Some(url) = &settings.url {
        table.insert("url", value(url));
    } else {
        table.remove("url");
    }
    if let Some(path) = &settings.ca_file {
        table.insert("ca_file", value(path.to_string_lossy().as_ref()));
    } else {
        table.remove("ca_file");
    }
    let mut temporary = tempfile::NamedTempFile::new_in(directory)?;
    if let Ok(metadata) = path.metadata() {
        temporary
            .as_file()
            .set_permissions(metadata.permissions())?;
    }
    temporary.write_all(document.to_string().as_bytes())?;
    temporary.as_file().sync_all()?;
    temporary
        .persist(path)
        .context("Publish connection profiles atomically")?;
    File::open(directory)?.sync_all()?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn endpoint_priority_preserves_the_explicit_override() {
        assert_eq!(
            resolve_endpoint(Some("explicit"), Some("environment"), Some("saved")),
            Some("explicit".into())
        );
        assert_eq!(
            resolve_endpoint(None, Some("environment"), Some("saved")),
            Some("environment".into())
        );
        assert_eq!(
            resolve_endpoint(None, None, Some("saved")),
            Some("saved".into())
        );
        assert_eq!(resolve_endpoint(None, None, None), None);
    }

    #[test]
    fn concurrent_service_saves_preserve_each_other_and_operator_comments() {
        let directory = tempfile::tempdir().unwrap();
        let path = directory.path().join("clients.toml");
        fs::write(&path, "# Operator comment\n[other]\nkeep = true\n").unwrap();
        let workers: Vec<_> = [Service::Hangar, Service::FileStore]
            .into_iter()
            .map(|service| {
                let path = path.clone();
                std::thread::spawn(move || {
                    save(
                        &path,
                        "default",
                        service,
                        &ConnectionSettings {
                            url: Some(format!("https://{}.example/prefix/api/v1", service.code())),
                            ..Default::default()
                        },
                    )
                    .unwrap();
                })
            })
            .collect();
        for worker in workers {
            worker.join().unwrap();
        }
        for service in [Service::Hangar, Service::FileStore] {
            assert!(
                load(&path, "default", service)
                    .unwrap()
                    .url
                    .unwrap()
                    .contains("/prefix/api/v1")
            );
        }
        let text = fs::read_to_string(path).unwrap();
        assert!(text.contains("# Operator comment"));
        assert!(text.contains("keep = true"));
    }

    #[test]
    fn invalid_profiles_survive_a_rejected_save() {
        let directory = tempfile::tempdir().unwrap();
        let path = directory.path().join("clients.toml");
        let original = "profiles = 'invalid'\n";
        fs::write(&path, original).unwrap();
        assert!(save(&path, "default", Service::FileStore, &Default::default()).is_err());
        assert_eq!(fs::read_to_string(path).unwrap(), original);
    }
}
