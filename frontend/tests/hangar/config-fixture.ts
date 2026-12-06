import { nodes } from "./fixture.ts";

export function configView(
  target: string,
  value: {
    revision: number;
    heartbeat: number;
    handles?: Record<string, string>;
  },
) {
  return {
    target: { service: "hangar", id: target },
    revision: value.revision,
    observed_at: "2026-12-06T08:00:00Z",
    settings: [
      {
        key: "heartbeat_interval",
        label: "Heartbeat interval",
        type: "integer",
        unit: "seconds",
        min: 1,
        max: 300,
        choices: null,
        default: 10,
        effective: value.heartbeat,
        pending: null,
        mutable: true,
        restart_required: false,
      },
      {
        key: "commander_handles",
        label: "Commander chat handles",
        type: "object",
        unit: null,
        min: null,
        max: null,
        choices: null,
        default: {},
        effective: value.handles ?? {
          discord: target === nodes[0].id ? "commander" : "different-handle",
        },
        pending: null,
        mutable: true,
        restart_required: false,
      },
    ],
    drift: {
      different: true,
      observed_nodes: nodes.slice(0, 2).map((node, index) => ({
        node: { id: node.id, label: `owner@${node.ssh.host}` },
        handles: { discord: index ? "different-handle" : "commander" },
        observed_at: "2026-12-06T08:00:00Z",
      })),
      unknown_nodes: [
        {
          node: { id: nodes[2].id, label: "owner@endurance" },
          reason: "offline",
        },
      ],
    },
  };
}
