import { ErrorNotice } from "@wingman/ui";
import { words } from "./models";
import {
  useChoices,
  useCodingTools,
  type Collection,
  type Draft,
  type Template,
  type BaseGroup,
} from "./catalog-model";

export function CatalogFields({
  collection,
  draft,
  setDraft,
  disabled,
}: {
  collection: Collection;
  draft: Draft;
  setDraft: (value: Draft) => void;
  disabled: boolean;
}) {
  const templates = useChoices<Template>("templates");
  const codingTools = useCodingTools(collection === "harnesses");
  const tools = codingTools.data ?? [];
  const tool = tools.find(({ connector }) => connector === draft.connector);
  const models = tool?.models ?? [];
  const model = models.find(({ model }) => model === draft.default_model);
  const efforts = model?.efforts ?? [];
  const update = (key: keyof Draft, value: string | string[]) =>
    setDraft({ ...draft, [key]: value });
  const selectedTemplates = templates.items.filter(({ id }) =>
    draft.compatible_template_ids.includes(id),
  );
  const selection = selectedTemplates.map(({ name }) => name).join(", ");
  const templateOptions = (
    <div className="template-options">
      <ErrorNotice
        error={templates.error}
        retry={() => templates.refetch()}
      />
      {templates.items.map((template) => (
        <label key={template.id}>
          <input
            type="checkbox"
            checked={draft.compatible_template_ids.includes(template.id)}
            onChange={(event) =>
              update(
                "compatible_template_ids",
                event.target.checked
                  ? [...draft.compatible_template_ids, template.id]
                  : draft.compatible_template_ids.filter(
                      (id) => id !== template.id,
                    ),
              )
            }
          />
          {template.name}
        </label>
      ))}
      {templates.isLoading && <p>Loading templates…</p>}
      {templates.hasNextPage && (
        <button
          type="button"
          disabled={templates.isFetchingNextPage}
          onClick={() => templates.fetchNextPage()}
        >
          More templates
        </button>
      )}
    </div>
  );

  return (
    <fieldset className="membership-fields" disabled={disabled}>
      <label>
        Name
        <input
          required
          maxLength={200}
          value={draft.name}
          onChange={(event) => update("name", event.target.value)}
        />
      </label>
      <label>
        Description
        <textarea
          value={draft.description}
          onChange={(event) => update("description", event.target.value)}
        />
      </label>
      {collection === "groups" ? (
        <>
          <label>
            Base responsibility
            <select
              value={draft.base_group}
              onChange={(event) =>
                update("base_group", event.target.value as BaseGroup)
              }
            >
              {["wingman", "coordinator", "project_manager", "drone", "direct"].map(
                (value) => (
                  <option key={value} value={value}>
                    {words(value)}
                  </option>
                ),
              )}
            </select>
          </label>
          <p className="muted">
            The group inherits this responsibility's cardinality and Task-role
            eligibility. Creating a definition does not create an agent.
          </p>
        </>
      ) : (
        <>
          <label>
            Coding tool connector
            <select
              required
              value={draft.connector}
              disabled={!tools.length}
              onChange={(event) =>
                setDraft({
                  ...draft,
                  connector: event.target.value,
                  default_model: "",
                  default_effort: "",
                })
              }
            >
              {!tool && <option value={draft.connector}>{draft.connector}</option>}
              {tools.map(({ connector, name }) => (
                <option key={connector} value={connector}>{name}</option>
              ))}
            </select>
          </label>
          <label>
            Instructions
            <textarea
              value={draft.instructions}
              onChange={(event) => update("instructions", event.target.value)}
            />
          </label>
          <label>
            Default model
            <select
              required
              value={draft.default_model}
              onChange={(event) => {
                const next = models.find(({ model }) => model === event.target.value);
                setDraft({
                  ...draft,
                  default_model: event.target.value,
                  default_effort: next?.efforts.length === 1 ? next.efforts[0] : "",
                });
              }}
            >
              <option value="" disabled>Select a model</option>
              {!model && draft.default_model && (
                <option value={draft.default_model}>{draft.default_model} (saved)</option>
              )}
              {models.map(({ model }) => (
                <option key={model} value={model}>{model}</option>
              ))}
            </select>
          </label>
          <label>
            Reasoning effort
            <select
              required
              value={draft.default_effort}
              onChange={(event) => update("default_effort", event.target.value)}
            >
              <option value="" disabled>Select reasoning effort</option>
              {draft.default_effort && !efforts.includes(draft.default_effort) && (
                <option value={draft.default_effort}>{draft.default_effort} (saved)</option>
              )}
              {efforts.map((value) => (
                <option key={value} value={value}>{words(value)}</option>
              ))}
            </select>
          </label>
          {codingTools.isLoading && <p>Loading coding tools…</p>}
          <ErrorNotice
            error={codingTools.error}
            retry={() => codingTools.refetch()}
          />
        </>
      )}
      {collection === "harnesses" ? (
        <details className="template-picker">
          <summary>
            Compatible templates
            <span className="template-selection">
              {selection ||
                (draft.compatible_template_ids.length
                  ? `${draft.compatible_template_ids.length} selected`
                  : "Choose at least one template")}
            </span>
          </summary>
          {templateOptions}
        </details>
      ) : (
        <fieldset className="template-picker">
          <legend>Compatible templates</legend>
          {templateOptions}
        </fieldset>
      )}
    </fieldset>
  );
}
