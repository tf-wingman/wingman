import type { Group, Harness } from "../../apps/hangar/src/catalog-model";
import { groupId, templateId } from "./fixture.ts";

const harnessId = "019b2a9e-c600-7000-8000-000000000203";

export const group: Group = {
  id: groupId,
  name: "Drone",
  description: "Perform project work",
  revision: 1,
  origin: "built_in",
  retired_at: null,
  compatible_template_ids: [templateId],
  source_id: null,
  source_revision: null,
  live_usage: 2,
  base_group: "drone",
  cardinality: "many",
  worker_eligible: true,
};
export const harness: Harness = {
  id: harnessId,
  name: "Backend profile",
  description: "Perform project work",
  revision: 1,
  origin: "built_in",
  retired_at: null,
  compatible_template_ids: [templateId],
  source_id: null,
  source_revision: null,
  live_usage: 2,
  connector: "opencode",
  instructions:
    "Work in the project workspace.\n\tKeep original indentation.\n\nReport the result.\n",
  default_model: "openai/gpt-6.1-sol",
  default_effort: "medium",
  supported_settings: [
    { model: "openai/gpt-6.1-sol", efforts: ["low", "medium"] },
  ],
  capabilities: {},
};
