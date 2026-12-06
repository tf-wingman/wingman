//! Bounded transfers with checksum verification and exclusive publication.

use anyhow::{Context, Result, bail};
use sha2::{Digest, Sha256};
use std::path::{Path, PathBuf};
use tokio::io::AsyncWriteExt;
use tokio::sync::watch;
use tokio_util::sync::CancellationToken;
use wingman_terminal::api::ServiceClient;

pub const BUFFER_BYTES: usize = 65536;

pub struct DownloadRequest {
    pub hash: String,
    pub filename: String,
    pub expected_bytes: u64,
    pub destination: PathBuf,
}

#[derive(Clone, Debug, Default)]
pub struct Progress {
    pub received: u64,
    pub total: u64,
}

pub enum Outcome {
    Published(PathBuf),
    Cancelled,
}

struct Sink {
    temporary: tempfile::NamedTempFile,
    writer: tokio::fs::File,
    destination: PathBuf,
    digest: Sha256,
    bytes: u64,
    cancellation: CancellationToken,
}

impl Sink {
    fn new(destination: &Path, cancellation: CancellationToken) -> Result<Self> {
        if destination.file_name().is_none() {
            bail!("Choose a destination filename");
        }
        if destination.try_exists()? {
            bail!("Destination exists. Choose another filename.");
        }
        let directory = destination
            .parent()
            .filter(|parent| !parent.as_os_str().is_empty())
            .unwrap_or(Path::new("."));
        let temporary = tempfile::NamedTempFile::new_in(directory)
            .context("Create download beside the destination")?;
        let writer = tokio::fs::File::from_std(temporary.as_file().try_clone()?);
        Ok(Self {
            temporary,
            writer,
            destination: destination.to_owned(),
            digest: Sha256::new(),
            bytes: 0,
            cancellation,
        })
    }

    async fn write(&mut self, data: &[u8]) -> Result<()> {
        for chunk in data.chunks(BUFFER_BYTES) {
            self.writer.write_all(chunk).await?;
            self.digest.update(chunk);
            self.bytes += chunk.len() as u64;
        }
        Ok(())
    }

    async fn finish(mut self, expected_hash: &str, expected_bytes: u64) -> Result<Outcome> {
        if self.bytes != expected_bytes {
            bail!("Download length differs from the original");
        }
        if hex::encode(self.digest.finalize()) != expected_hash {
            bail!("Download checksum mismatch");
        }
        self.writer.flush().await?;
        self.writer.sync_all().await?;
        if self.cancellation.is_cancelled() {
            return Ok(Outcome::Cancelled);
        }
        drop(self.writer);
        if let Err(failure) = self.temporary.persist_noclobber(&self.destination) {
            let tempfile::PersistError { error, file } = failure;
            drop(file);
            return Err(error)
                .context("Publish download. Choose another filename if the destination exists.");
        }
        let directory = self
            .destination
            .parent()
            .filter(|parent| !parent.as_os_str().is_empty())
            .unwrap_or(Path::new("."));
        std::fs::File::open(directory)?.sync_all()?;
        Ok(Outcome::Published(self.destination))
    }
}

pub async fn download(
    client: &ServiceClient,
    request: DownloadRequest,
    cancellation: CancellationToken,
    progress: watch::Sender<Progress>,
) -> Result<Outcome> {
    let mut endpoint = client.endpoint(&format!("files/{}/content", request.hash))?;
    endpoint
        .query_pairs_mut()
        .append_pair("filename", &request.filename);
    let mut response = tokio::select! {
        _ = cancellation.cancelled() => return Ok(Outcome::Cancelled),
        response = client.response(endpoint.as_str()) => response?,
    };
    if response
        .headers()
        .get("x-hash-algorithm")
        .and_then(|value| value.to_str().ok())
        != Some("sha256")
    {
        bail!("The download requires a SHA-256 integrity header");
    }
    if response
        .headers()
        .get("x-content-hash")
        .and_then(|value| value.to_str().ok())
        != Some(request.hash.as_str())
    {
        bail!("The download identifies a different content hash");
    }
    let mut sink = Sink::new(&request.destination, cancellation.clone())?;
    loop {
        let chunk = tokio::select! {
            _ = cancellation.cancelled() => return Ok(Outcome::Cancelled),
            chunk = response.chunk() => chunk?,
        };
        let Some(chunk) = chunk else {
            break;
        };
        tokio::select! {
            _ = cancellation.cancelled() => return Ok(Outcome::Cancelled),
            result = sink.write(&chunk) => result?,
        }
        progress.send_replace(Progress {
            received: sink.bytes,
            total: request.expected_bytes,
        });
    }
    if cancellation.is_cancelled() {
        return Ok(Outcome::Cancelled);
    }
    sink.finish(&request.hash, request.expected_bytes).await
}

#[cfg(test)]
mod tests {
    use super::*;

    #[tokio::test]
    async fn verified_transfer_larger_than_the_buffer_is_published_exactly() {
        let directory = tempfile::tempdir().unwrap();
        let destination = directory.path().join("ledger.csv");
        let data = vec![b'x'; BUFFER_BYTES * 3 + 11];
        let hash = hex::encode(Sha256::digest(&data));
        let mut sink = Sink::new(&destination, CancellationToken::new()).unwrap();
        sink.write(&data).await.unwrap();
        assert!(!destination.exists());
        sink.finish(&hash, data.len() as u64).await.unwrap();
        assert_eq!(std::fs::read(destination).unwrap(), data);
        assert_eq!(directory.path().read_dir().unwrap().count(), 1);
    }

    #[tokio::test]
    async fn a_collision_at_publication_preserves_the_existing_destination() {
        let directory = tempfile::tempdir().unwrap();
        let destination = directory.path().join("ledger.csv");
        let mut sink = Sink::new(&destination, CancellationToken::new()).unwrap();
        sink.write(b"new").await.unwrap();
        std::fs::write(&destination, b"existing").unwrap();
        assert!(
            sink.finish(&hex::encode(Sha256::digest(b"new")), 3)
                .await
                .is_err()
        );
        assert_eq!(std::fs::read(destination).unwrap(), b"existing");
        assert_eq!(directory.path().read_dir().unwrap().count(), 1);
    }

    #[tokio::test]
    async fn bad_hash_and_cancelled_work_clean_up_temporary_bytes() {
        let directory = tempfile::tempdir().unwrap();
        let destination = directory.path().join("ledger.csv");
        let mut sink = Sink::new(&destination, CancellationToken::new()).unwrap();
        sink.write(b"bad").await.unwrap();
        assert!(sink.finish(&"0".repeat(64), 3).await.is_err());
        assert_eq!(directory.path().read_dir().unwrap().count(), 0);
        let mut cancelled = Sink::new(&destination, CancellationToken::new()).unwrap();
        cancelled.write(b"partial").await.unwrap();
        drop(cancelled);
        assert_eq!(directory.path().read_dir().unwrap().count(), 0);
    }

    #[tokio::test]
    async fn cancellation_before_publication_keeps_the_destination_absent() {
        let directory = tempfile::tempdir().unwrap();
        let destination = directory.path().join("ledger.csv");
        let cancellation = CancellationToken::new();
        let mut sink = Sink::new(&destination, cancellation.clone()).unwrap();
        sink.write(b"complete").await.unwrap();
        cancellation.cancel();
        let result = sink
            .finish(&hex::encode(Sha256::digest(b"complete")), 8)
            .await;
        assert!(matches!(result, Ok(Outcome::Cancelled)));
        assert!(!destination.exists());
        assert_eq!(directory.path().read_dir().unwrap().count(), 0);
    }
}
