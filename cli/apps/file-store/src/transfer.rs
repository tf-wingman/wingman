//! A single background transfer with coalesced progress and cooperative cancel.

use crate::{
    app::Message,
    download::{self, DownloadRequest, Progress},
};
use tokio::{
    sync::{mpsc, watch},
    task::JoinHandle,
};
use tokio_util::sync::CancellationToken;
use wingman_terminal::api::ServiceClient;

pub struct Transfer {
    pub cancellation: CancellationToken,
    pub progress: Progress,
    pub handle: JoinHandle<()>,
}

impl Transfer {
    pub fn start(
        client: ServiceClient,
        request: DownloadRequest,
        sender: mpsc::Sender<Message>,
    ) -> Self {
        let cancellation = CancellationToken::new();
        let token = cancellation.clone();
        let (progress_sender, mut progress_receiver) = watch::channel(Progress {
            received: 0,
            total: request.expected_bytes,
        });
        let progress = progress_receiver.borrow().clone();
        let handle = tokio::spawn(async move {
            let download = download::download(&client, request, token, progress_sender);
            tokio::pin!(download);
            loop {
                tokio::select! {
                    result = &mut download => { let _ = sender.send(Message::Downloaded(result)).await; break; },
                    Ok(()) = progress_receiver.changed() => { let _ = sender.try_send(Message::Progress(progress_receiver.borrow().clone())); },
                }
            }
        });
        Self {
            cancellation,
            progress,
            handle,
        }
    }
}
