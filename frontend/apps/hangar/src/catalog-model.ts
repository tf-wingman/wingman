import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { useConnection, type Page, type Reference } from "@wingman/ui";

export type Collection = "groups" | "harnesses";
export type BaseGroup = "wingman" | "coordinator" | "project_manager" | "drone" | "direct";
type Definition = {
  id: string;
  name: string;
  description: string;
  revision: number;
  origin: "built_in" | "custom";
  retired_at: string | null;
  compatible_template_ids: string[];
  source_id: string | null;
  source_revision: number | null;
  live_usage: number;
};
export type Group = Definition & {
  base_group: BaseGroup;
  cardinality: string;
  worker_eligible: boolean;
};
export type Harness = Definition & {
  connector: string;
  instructions: string;
  default_model: string;
  default_effort: string;
  supported_settings: { model: string; efforts: string[] }[];
  capabilities: object;
};
type CodingTool = {
  connector: string;
  name: string;
  models: Harness["supported_settings"];
};
export type CatalogRecord = Group | Harness;
export type Template = {
  id: string;
  name: string;
  compatible_groups: Reference[];
};
export type Draft = {
  name: string;
  description: string;
  compatible_template_ids: string[];
  base_group: BaseGroup;
  connector: string;
  instructions: string;
  default_model: string;
  default_effort: string;
};

export function draftFrom(source?: CatalogRecord, clone = false): Draft {
  return {
    name: source ? source.name + (clone ? " copy" : "") : "",
    description: source?.description || "",
    compatible_template_ids: source?.compatible_template_ids || [],
    base_group: source && "base_group" in source ? source.base_group : "drone",
    connector: source && "connector" in source ? source.connector : "opencode",
    instructions: source && "instructions" in source ? source.instructions : "",
    default_model:
      source && "default_model" in source ? source.default_model : "",
    default_effort:
      source && "default_effort" in source ? source.default_effort : "",
  };
}

export function definitionFields(collection: Collection, draft: Draft) {
  const {
    name,
    description,
    compatible_template_ids,
    base_group,
    connector,
    instructions,
    default_model,
    default_effort,
  } = draft;
  const common = { name, description, compatible_template_ids };
  return collection === "groups"
    ? { ...common, base_group }
    : { ...common, connector, instructions, default_model, default_effort };
}

export function definitionChanges(
  collection: Collection,
  draft: Draft,
  baseline: Draft,
) {
  const fields = definitionFields(collection, draft);
  const original = definitionFields(collection, baseline);
  return Object.fromEntries(
    Object.entries(fields).filter(
      ([key, value]) =>
        JSON.stringify(value) !==
        JSON.stringify(original[key as keyof typeof original]),
    ),
  );
}

export function useDefinition(collection: Collection, id?: string) {
  const { api } = useConnection();
  const path = `${collection}/${id}`;
  return useQuery({
    queryKey: [api.base, path, "representation"],
    enabled: !!id,
    queryFn: ({ signal }) => api.request<CatalogRecord>(path, { signal }),
  });
}

export function useChoices<T>(collection: string) {
  const { api } = useConnection();
  const query = useInfiniteQuery({
    queryKey: [api.base, collection, "choices"],
    initialPageParam: null as string | null,
    queryFn: ({ pageParam, signal }) =>
      api.get<Page<T>>(
        `${collection}?limit=100${pageParam ? `&cursor=${encodeURIComponent(pageParam)}` : ""}`,
        signal,
      ),
    getNextPageParam: (last) => last.next_cursor,
  });
  return {
    ...query,
    items: query.data?.pages.flatMap((page) => page.items) || [],
  };
}

export function useCodingTools(enabled: boolean) {
  const { api } = useConnection();
  return useQuery({
    queryKey: [api.base, "coding-tools"],
    queryFn: ({ signal }) => api.get<CodingTool[]>("coding-tools", signal),
    enabled,
  });
}
