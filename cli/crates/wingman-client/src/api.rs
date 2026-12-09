//! HTTPS calls preserving the selected service's API prefix and wire errors.

use crate::profile::Service;
use anyhow::{Context, Result, bail};
pub use reqwest::Method;
use reqwest::{Client, Response};
use serde::{Deserialize, de::DeserializeOwned};
use serde_json::Value;
use std::fmt;
use std::path::Path;
use std::time::Duration;
use url::Url;

#[derive(Clone, Debug, Deserialize)]
pub struct Reference {
    pub id: String,
    pub label: Option<String>,
}

#[derive(Clone, Debug, Deserialize)]
pub struct Meta {
    pub service: Service,
    pub deployment: Reference,
    pub api_major: u32,
    pub server_time: String,
    pub capabilities: Vec<String>,
    pub public_web_bases: std::collections::BTreeMap<String, Option<String>>,
    pub node: Option<Reference>,
    pub cluster: Option<Reference>,
}

pub fn web_link(
    meta: Option<&Meta>,
    service: &str,
    path: &[&str],
    query: &[(&str, &str)],
) -> Option<Url> {
    let base = meta?.public_web_bases.get(service)?.as_deref()?;
    let mut url = Url::parse(base).ok()?;
    if !matches!(url.scheme(), "https" | "http")
        || !url.username().is_empty()
        || url.password().is_some()
        || url.fragment().is_some()
        || url.query().is_some()
    {
        return None;
    }
    url.path_segments_mut().ok()?.pop_if_empty().extend(path);
    if !query.is_empty() {
        url.query_pairs_mut().extend_pairs(query);
    }
    Some(url)
}

#[derive(Clone, Debug, Deserialize)]
pub struct Page<T> {
    pub items: Vec<T>,
    pub next_cursor: Option<String>,
    pub as_of: String,
    pub snapshot: String,
}

#[derive(Clone, Debug, Deserialize)]
pub struct FieldError {
    pub path: String,
    pub reason: String,
}

#[derive(Debug, Deserialize)]
pub struct ApiFailure {
    #[serde(default)]
    pub code: String,
    pub message: String,
    #[serde(default)]
    pub fields: Vec<FieldError>,
    #[serde(default)]
    pub blockers: Vec<Value>,
    pub current_revision: Option<u64>,
    #[serde(default)]
    pub retryable: bool,
    #[serde(skip)]
    pub status: u16,
}

impl fmt::Display for ApiFailure {
    fn fmt(&self, formatter: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(formatter, "{} (HTTP {})", self.message, self.status)
    }
}

impl std::error::Error for ApiFailure {}

pub fn retryable_read(error: &anyhow::Error) -> bool {
    error
        .downcast_ref::<ApiFailure>()
        .is_some_and(|e| e.retryable || e.status >= 500)
        || error.downcast_ref::<reqwest::Error>().is_some_and(|e| {
            e.is_timeout() || e.is_connect() || e.is_body() || (e.is_request() && !e.is_builder())
        })
}

pub struct Versioned<T> {
    pub data: T,
    pub etag: Option<String>,
}

#[derive(Clone)]
pub struct ServiceClient {
    pub base: Url,
    pub http: Client,
    expected: Service,
}

impl ServiceClient {
    pub fn new(base: &str, expected: Service, ca_file: Option<&Path>) -> Result<Self> {
        let mut base = Url::parse(base).context("Invalid API URL")?;
        if base.scheme() != "https" {
            bail!("The service endpoint requires HTTPS");
        }
        if !base.username().is_empty() || base.password().is_some() {
            bail!("The service URL must omit credentials");
        }
        if base.query().is_some() || base.fragment().is_some() {
            bail!("The API base must omit query parameters and fragments");
        }
        let path = format!("{}/", base.path().trim_end_matches('/'));
        base.set_path(&path);
        let mut builder = Client::builder()
            .connect_timeout(Duration::from_secs(10))
            .read_timeout(Duration::from_secs(30))
            .redirect(reqwest::redirect::Policy::none());
        if let Some(path) = ca_file {
            let bytes = std::fs::read(path).context("Read the cluster CA certificate")?;
            let certificates = reqwest::Certificate::from_pem_bundle(&bytes)
                .context("Invalid cluster CA certificate")?;
            if certificates.is_empty() {
                bail!("The cluster CA file must contain a PEM certificate");
            }
            for certificate in certificates {
                builder = builder.add_root_certificate(certificate);
            }
        }
        Ok(Self {
            base,
            http: builder.build()?,
            expected,
        })
    }

    pub fn endpoint(&self, path: &str) -> Result<Url> {
        let target = self.base.join(path.trim_start_matches('/'))?;
        if target.origin() != self.base.origin() {
            bail!("API operations must target the selected service");
        }
        Ok(target)
    }

    pub async fn connect(&self) -> Result<Meta> {
        let meta: Meta = self.get("meta").await?;
        if meta.service != self.expected || meta.api_major != 1 {
            bail!(
                "{} expects {} API 1, reported {} API {}",
                self.base,
                self.expected.code(),
                meta.service.code(),
                meta.api_major
            );
        }
        Ok(meta)
    }

    pub async fn response(&self, path: &str) -> Result<Response> {
        Self::check(self.http.get(self.endpoint(path)?).send().await?).await
    }

    pub async fn get<T: DeserializeOwned>(&self, path: &str) -> Result<T> {
        Ok(self.read(path).await?.data)
    }

    pub async fn read<T: DeserializeOwned>(&self, path: &str) -> Result<Versioned<T>> {
        let response = self.response(path).await?;
        let etag = response
            .headers()
            .get("etag")
            .and_then(|value| value.to_str().ok())
            .map(str::to_owned);
        Ok(Versioned {
            data: response.json().await.context("Invalid service response")?,
            etag,
        })
    }

    pub async fn command<T: DeserializeOwned>(
        &self,
        method: Method,
        path: &str,
        body: &Value,
        key: &str,
        etag: Option<&str>,
    ) -> Result<T> {
        let mut request = self
            .http
            .request(method, self.endpoint(path)?)
            .header("Idempotency-Key", key)
            .json(body);
        if let Some(etag) = etag {
            request = request.header("If-Match", etag);
        }
        let response = Self::check(request.send().await?).await?;
        response
            .json()
            .await
            .context("Invalid service command response")
    }

    pub(crate) async fn check(response: Response) -> Result<Response> {
        if response.status().is_success() {
            return Ok(response);
        }
        let status = response.status().as_u16();
        let mut error = response
            .json::<ApiFailure>()
            .await
            .unwrap_or_else(|_| ApiFailure {
                status,
                code: "http_error".into(),
                message: format!("Service returned HTTP {status}"),
                fields: vec![],
                blockers: vec![],
                current_revision: None,
                retryable: status >= 500,
            });
        error.status = status;
        Err(error.into())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn public_links_keep_the_configured_prefix_and_encode_references() {
        let meta: Meta = serde_json::from_value(serde_json::json!({
            "service": "hangar",
            "deployment": {"id": "fleet"},
            "api_major": 1,
            "server_time": "",
            "capabilities": [],
            "public_web_bases": {"file_store": "https://files.example/store/"}
        }))
        .unwrap();
        let link = web_link(
            Some(&meta),
            "file_store",
            &["files", "ref"],
            &[("filename", "two words #1.txt")],
        )
        .unwrap();
        assert_eq!(
            link.as_str(),
            "https://files.example/store/files/ref?filename=two+words+%231.txt"
        );
        assert!(web_link(Some(&meta), "formation", &["tasks", "id"], &[]).is_none());
    }

    #[test]
    fn api_paths_preserve_the_deployment_prefix() {
        let client = ServiceClient::new(
            "https://cluster.example/files/api/v1",
            Service::FileStore,
            None,
        )
        .unwrap();
        assert_eq!(
            client.endpoint("files?limit=50").unwrap().as_str(),
            "https://cluster.example/files/api/v1/files?limit=50"
        );
        assert_eq!(
            client.endpoint("/meta").unwrap().path(),
            "/files/api/v1/meta"
        );
        assert!(client.endpoint("https://other.example/meta").is_err());
    }

    #[test]
    fn invalid_connection_bases_fail_before_network_access() {
        for base in [
            "http://cluster.example",
            "https://user:password@cluster.example",
            "https://cluster.example?token=x",
        ] {
            assert!(ServiceClient::new(base, Service::FileStore, None).is_err());
        }
    }

    #[test]
    fn an_empty_ca_bundle_is_rejected() {
        let file = tempfile::NamedTempFile::new().unwrap();
        assert!(
            ServiceClient::new(
                "https://cluster.example/api/v1",
                Service::FileStore,
                Some(file.path())
            )
            .is_err()
        );
    }
}
