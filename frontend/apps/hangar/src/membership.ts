export type Target = {
  user: string;
  host: string;
  port: string;
  identity_ref: string;
  https_base: string;
};
export type VerifiedProbe = {
  state: "verified";
  fingerprint: string;
  probe_id: string;
  expires_at: string;
  node_identity: {
    id: string;
    cluster_id: string;
    user: string;
    host: string;
    role: "secondary";
    api_major: number;
  };
  cluster_id: string;
  api_major: number;
  installed: true;
  https_reachable: true;
};
export type Probe =
  { state: "confirmation_required"; fingerprint: string } | VerifiedProbe;
export type Removal = {
  node_id: string;
  retired_at: string;
  retired_coordinator_id: string | null;
  membership_revision: number;
};
